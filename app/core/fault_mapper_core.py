"""
故障系统映射工具 —— 高性能数据处理核心模块
=================================================
设计原则：
  1. 业务逻辑与 GUI 彻底解耦（纯函数 / 无 PyQt 依赖）
  2. 全向量化操作，杜绝 apply(axis=1) 逐行遍历
  3. 列名可配置、缺失列友好报错
  4. 一次性 ExcelWriter 多表写入，避免重复读写磁盘
  5. 完整类型注解 + 细粒度日志 + 自定义异常

作者：元宝
版本：V1.0.0（高性能重构版）
"""

from __future__ import annotations

import os
import re
import logging
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import pandas as pd

# ----------------------------------------------------------------------
# 日志
# ----------------------------------------------------------------------
logger = logging.getLogger("fault_mapper")


# ----------------------------------------------------------------------
# 常量：列名集中管理，改一处即可
# ----------------------------------------------------------------------
class Col:
    """列名常量 —— 若上游表格列名变化，只改这里"""
    # 故障总表（表1）
    FAULT_DESC = "故障描述"
    ALARM_DESC = "告警描述"          # 会被重命名为 FAULT_DESC
    CODE = "代码"                    # 代码列比对模式使用

    # 点表（表2）
    POINT_FAULT_CODE = "故障代码"
    POINT_SYSTEM = "所属系统"
    POINT_CN_NAME = "中文变量名"

    # 输出
    SYSTEM = "所属系统"
    NOT_FOUND = "未找到所属系统"

    # 点表工作表名
    POINT_SHEET = "布尔量"


# ----------------------------------------------------------------------
# 自定义异常
# ----------------------------------------------------------------------
class MapperError(Exception):
    """映射过程基础异常"""


class MissingColumnError(MapperError):
    def __init__(self, file: str, cols: List[str]):
        self.file = file
        self.cols = cols
        super().__init__(f"文件 [{file}] 缺少必要列: {cols}")


class EmptyFileError(MapperError):
    def __init__(self, file: str):
        super().__init__(f"文件 [{file}] 为空或无有效数据")


# ----------------------------------------------------------------------
# 配置
# ----------------------------------------------------------------------
@dataclass
class MapperConfig:
    """映射配置 —— 由 GUI 层填充后传入"""
    use_code_column: bool = False     # True=按代码列比对，False=按故障描述比对
    enable_stats: bool = False        # 是否生成统计工作表
    point_sheet_name: str = Col.POINT_SHEET
    not_found_label: str = Col.NOT_FOUND


# ----------------------------------------------------------------------
# 结果
# ----------------------------------------------------------------------
@dataclass
class MapResult:
    df: pd.DataFrame                                   # 映射后的数据
    stats: Optional[pd.DataFrame] = None              # 统计表（未开启为 None）
    matched: int = 0                                   # 命中条数
    unmatched: int = 0                                 # 未命中条数
    elapsed: float = 0.0                               # 耗时（秒）
    warnings: List[str] = field(default_factory=list)  # 非致命警告


# ======================================================================
# 1. 读取层
# ======================================================================

def read_excel_smart(path: str, sheet_name: Optional[str] = None) -> pd.DataFrame:
    """
    健壮读取 Excel：
      - 自动尝试指定 sheet，不存在则读第一个 sheet
      - .xls / .xlsx 自动选择引擎
      - 空文件抛 EmptyFileError
    """
    if not os.path.exists(path):
        raise FileNotFoundError(path)

    engine = "xlrd" if path.lower().endswith(".xls") else "openpyxl"

    try:
        if sheet_name:
            try:
                df = pd.read_excel(path, sheet_name=sheet_name, engine=engine, dtype=object)
            except ValueError:
                logger.warning("工作表 [%s] 不存在于 %s，回退到第一个工作表", sheet_name, path)
                df = pd.read_excel(path, sheet_name=0, engine=engine, dtype=object)
        else:
            df = pd.read_excel(path, sheet_name=0, engine=engine, dtype=object)
    except Exception as e:
        raise MapperError(f"读取文件失败: {path}") from e

    if df is None or df.empty:
        raise EmptyFileError(path)

    logger.info("读取完成: %s  形状=%s", os.path.basename(path), df.shape)
    return df


def _require_columns(df: pd.DataFrame, cols: List[str], file_label: str) -> None:
    """校验必要列，缺失则一次性报出（而非逐列报错）"""
    missing = [c for c in cols if c not in df.columns]
    if missing:
        raise MissingColumnError(file_label, missing)


# ======================================================================
# 2. 文本归一化（向量化）
# ======================================================================

# 预编译正则：非字母数字汉字字符
_RE_NON_ALNUM = re.compile(r"[^0-9A-Za-z\u4e00-\u9fa5]+")
_RE_UNDERSCORE_SUFFIX = re.compile(r"_[A-Za-z0-9]+$")  # 结尾 _xxx 后缀

# 描述包含匹配时，单个正则里最多塞多少个关键字。
# 点表很大时一次性拼几万个分支会非常慢甚至编译失败，分片更稳。
_REGEX_CHUNK = 400


def _normalize_text(s: pd.Series) -> pd.Series:
    """
    向量化文本归一化：
      去空格 → 转大写 → 去除所有非字母数字汉字字符
    用于故障描述模糊匹配
    """
    return (
        s.fillna("")
        .astype(str)
        .str.strip()
        .str.upper()
        .str.replace(_RE_NON_ALNUM, "", regex=True)
    )


def _normalize_code(s: pd.Series) -> pd.Series:
    """
    向量化代码归一化：
      - 去掉 '_' 及其后缀（如 '1001_A' -> '1001'）
      - 尝试转 float，失败则保留清洗后的字符串
    返回 pandas StringArray（统一为字符串键，避免 float/int 混用导致匹配失败）
    """
    cleaned = (
        s.fillna("")
        .astype(str)
        .str.strip()
        .str.replace(_RE_UNDERSCORE_SUFFIX, "", regex=True)  # 去 _后缀
    )
    # 尝试数值化：能转成数字的统一去掉小数尾零（'1001.0' -> '1001'）
    def _to_key(v: str) -> str:
        if v == "":
            return ""
        try:
            f = float(v)
            if f.is_integer():
                return str(int(f))
            return repr(f)
        except ValueError:
            return v.upper()

    return cleaned.map(_to_key)


# ======================================================================
# 3. 字典构建（点表侧，只做一次）
# ======================================================================

def _build_code_map(df2: pd.DataFrame, not_found: str) -> Dict[str, str]:
    """
    构建 代码 -> 系统 映射字典。
    同一代码对应多个系统时保留首次出现并记录告警。
    """
    keys = _normalize_code(df2[Col.POINT_FAULT_CODE])
    vals = df2[Col.POINT_SYSTEM].fillna(not_found).astype(str)

    # 空代码不参与匹配，否则空值会错误命中“空代码 -> 某系统”
    tmp = pd.DataFrame({"k": keys, "v": vals})
    tmp = tmp[tmp["k"] != ""]

    # 去重：保留第一次出现
    dup_mask = tmp.duplicated(subset="k", keep="first")
    dup_count = int(dup_mask.sum())
    if dup_count:
        dup_keys = tmp.loc[dup_mask, "k"].unique()[:10].tolist()
        logger.warning("点表存在 %d 条重复代码，已保留首次出现。示例: %s", dup_count, dup_keys)

    tmp = tmp[~dup_mask]
    return dict(zip(tmp["k"], tmp["v"]))


def _build_name_map(df2: pd.DataFrame, not_found: str) -> Dict[str, str]:
    """构建 归一化中文变量名 -> 系统 映射字典（描述比对用）"""
    keys = _normalize_text(df2[Col.POINT_CN_NAME])
    vals = df2[Col.POINT_SYSTEM].fillna(not_found).astype(str)

    tmp = pd.DataFrame({"k": keys, "v": vals})
    tmp = tmp[tmp["k"] != ""]
    dup_mask = tmp.duplicated(subset="k", keep="first")
    if int(dup_mask.sum()):
        logger.warning("点表中文变量名归一化后有 %d 条重复，保留首次", int(dup_mask.sum()))
    tmp = tmp[~dup_mask]
    return dict(zip(tmp["k"], tmp["v"]))


# ======================================================================
# 4. 核心映射（全向量化）
# ======================================================================

def _map_by_code(df1: pd.DataFrame, df2: pd.DataFrame, cfg: MapperConfig) -> Tuple[pd.Series, List[str]]:
    """代码列比对：O(n) 哈希查表，向量化 map"""
    warnings: List[str] = []

    if Col.CODE not in df1.columns:
        raise MissingColumnError("故障总表", [Col.CODE])

    code_map = _build_code_map(df2, cfg.not_found_label)
    keys = _normalize_code(df1[Col.CODE])

    # 核心一行：向量化查表，未命中填默认值
    result = keys.map(code_map).fillna(cfg.not_found_label)

    # 未命中的原始代码样例（便于排查）
    miss = result[result == cfg.not_found_label]
    if len(miss):
        samples = df1.loc[miss.index, Col.CODE].dropna().astype(str).unique()[:5].tolist()
        warnings.append(f"有 {len(miss)} 条记录未匹配到系统，示例代码: {samples}")

    return result, warnings


def _map_by_desc(df1: pd.DataFrame, df2: pd.DataFrame, cfg: MapperConfig) -> Tuple[pd.Series, List[str]]:
    """
    故障描述比对（三级瀑布，全部向量化）：
      ① 精确匹配：归一化描述 == 归一化中文变量名
      ② 包含匹配：归一化中文变量名 是 归一化描述的子串（取最长命中，更精确）
      ③ 兜底    ：未找到所属系统
    """
    warnings: List[str] = []

    if Col.FAULT_DESC not in df1.columns:
        raise MissingColumnError("故障总表", [Col.FAULT_DESC])

    name_map = _build_name_map(df2, cfg.not_found_label)
    if not name_map:
        return pd.Series(cfg.not_found_label, index=df1.index), ["点表中文变量名为空，无法描述匹配"]

    desc_norm = _normalize_text(df1[Col.FAULT_DESC])

    # ① 精确匹配
    result = desc_norm.map(name_map)

    # ② 未命中部分做包含匹配
    #    思路：把所有关键字拼成一个"最长优先"的大正则，一次 str.extract 拿到首个命中关键字，
    #    再 map 回系统名。相比逐关键字 str.contains 循环，复杂度从 O(N×K) 降到 O(N+K)。
    unmatched_mask = result.isna()
    if unmatched_mask.any() and len(name_map) > 0:
        # 按长度降序，再分片做包含匹配；每片单独 compile，避免超长正则
        sorted_items = sorted(name_map.items(), key=lambda kv: len(kv[0]), reverse=True)
        keys = [k for k, _ in sorted_items]
        vals = [v for _, v in sorted_items]
        key_map = dict(zip(keys, vals))
        sub = desc_norm[unmatched_mask]

        # 记录每条描述命中的最长关键字（跨分片比较长度）
        best = pd.Series("", index=sub.index, dtype=object)
        for start in range(0, len(keys), _REGEX_CHUNK):
            chunk = keys[start:start + _REGEX_CHUNK]
            pattern = "(" + "|".join(re.escape(k) for k in chunk) + ")"
            got = sub.str.extract(pattern, expand=False).fillna("")
            better = got.str.len() > best.str.len()
            if better.any():
                best.loc[better] = got.loc[better]

        hit_system = best[best != ""].map(key_map)
        result.loc[hit_system.index] = hit_system

    result = result.fillna(cfg.not_found_label)

    miss = int((result == cfg.not_found_label).sum())
    if miss:
        warnings.append(f"有 {miss} 条记录通过描述未匹配到系统")

    return result, warnings


# ======================================================================
# 5. 对外主入口
# ======================================================================

def run_mapping(
    fault_table_path: str,
    point_table_path: str,
    cfg: Optional[MapperConfig] = None,
) -> MapResult:
    """
    高性能映射主流程。

    参数
    ----
    fault_table_path : 故障/告警总表路径
    point_table_path : 点表路径
    cfg              : MapperConfig，None 则用默认配置（描述比对、不统计）

    返回
    ----
    MapResult(df, stats, matched, unmatched, elapsed, warnings)
    """
    import time
    t0 = time.perf_counter()
    cfg = cfg or MapperConfig()

    # --- 读取 ---
    df1 = read_excel_smart(fault_table_path, sheet_name=None)
    df2 = read_excel_smart(point_table_path, sheet_name=cfg.point_sheet_name)

    # 别名列统一
    if Col.ALARM_DESC in df1.columns and Col.FAULT_DESC not in df1.columns:
        df1 = df1.rename(columns={Col.ALARM_DESC: Col.FAULT_DESC})

    # --- 校验点表必要列（按比对方式只要求真正会用到的列） ---
    need_point = [Col.POINT_SYSTEM,
                  Col.POINT_FAULT_CODE if cfg.use_code_column else Col.POINT_CN_NAME]
    _require_columns(df2, need_point, os.path.basename(point_table_path))
    if cfg.use_code_column:
        _require_columns(df1, [Col.CODE], os.path.basename(fault_table_path))
    else:
        _require_columns(df1, [Col.FAULT_DESC], os.path.basename(fault_table_path))

    # --- 映射 ---
    if cfg.use_code_column:
        system_series, warnings = _map_by_code(df1, df2, cfg)
    else:
        system_series, warnings = _map_by_desc(df1, df2, cfg)

    df1 = df1.copy()
    df1[Col.SYSTEM] = system_series

    matched = int((df1[Col.SYSTEM] != cfg.not_found_label).sum())
    unmatched = len(df1) - matched

    # --- 统计 ---
    stats: Optional[pd.DataFrame] = None
    if cfg.enable_stats:
        stats = (
            df1[Col.SYSTEM]
            .value_counts(dropna=False)
            .rename_axis(Col.SYSTEM)
            .reset_index(name="数量")
        )

    elapsed = time.perf_counter() - t0
    logger.info(
        "映射完成: 总 %d 条 | 命中 %d | 未命中 %d | 耗时 %.2fs",
        len(df1), matched, unmatched, elapsed,
    )

    return MapResult(
        df=df1,
        stats=stats,
        matched=matched,
        unmatched=unmatched,
        elapsed=elapsed,
        warnings=warnings,
    )


# ======================================================================
# 6. 写出层（单次 ExcelWriter，多表）
# ======================================================================

def save_result(result: MapResult, save_path: str, data_sheet: str = "故障数据") -> None:
    """
    一次性写出：工作表1=故障数据，工作表2=统计信息表（可选）
    避免先 to_excel 再 load_workbook 的重复 IO。
    """
    from openpyxl.utils import get_column_letter
    from openpyxl.styles import Font, PatternFill, Alignment

    with pd.ExcelWriter(save_path, engine="openpyxl") as writer:
        result.df.to_excel(writer, index=False, sheet_name=data_sheet)

        if result.stats is not None:
            result.stats.to_excel(writer, index=False, sheet_name="统计信息表")

        # --- 简单美化：表头加粗底色 + 自适应列宽 ---
        wb = writer.book
        header_fill = PatternFill("solid", fgColor="4472C4")
        header_font = Font(bold=True, color="FFFFFF")

        for ws in wb.worksheets:
            # 表头样式
            for cell in ws[1]:
                cell.fill = header_fill
                cell.font = header_font
                cell.alignment = Alignment(horizontal="center", vertical="center")

            # 列宽自适应（按前 200 行采样，大文件不扫全表）
            for col_idx, col_cells in enumerate(ws.columns, start=1):
                max_len = 0
                for c in col_cells[:200]:
                    try:
                        max_len = max(max_len, len(str(c.value)) if c.value is not None else 0)
                    except Exception:
                        pass
                # 中文按 2 倍宽度估算
                ws.column_dimensions[get_column_letter(col_idx)].width = min(max(max_len * 1.6 + 2, 8), 50)

            ws.freeze_panes = "A2"  # 冻结表头

    logger.info("结果已保存: %s", save_path)


# ======================================================================
# 7. 便捷函数：供 GUI 层以字符串形式获取摘要
# ======================================================================

def build_summary(result: MapResult) -> str:
    """生成一段可直接在 QMessageBox / 状态栏展示的文本摘要"""
    lines = [
        f"处理完成，耗时 {result.elapsed:.2f} 秒",
        f"总记录数：{len(result.df)}",
        f"已匹配：{result.matched} 条",
        f"未匹配：{result.unmatched} 条",
    ]
    if result.stats is not None:
        lines.append(f"涉及系统数：{len(result.stats)}")
    if result.warnings:
        lines.append("")
        lines.append("提示：")
        lines.extend(f"  · {w}" for w in result.warnings)
    return "\n".join(lines)


# ======================================================================
# 自测
# ======================================================================
if __name__ == "__main__":
    import tempfile

    logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
    tmpdir = tempfile.mkdtemp(prefix="fault_mapper_")
    point_path = os.path.join(tmpdir, "point.xlsx")
    fault_path = os.path.join(tmpdir, "fault.xlsx")
    out_path = os.path.join(tmpdir, "out.xlsx")

    # 造样例数据验证流程
    point_df = pd.DataFrame({
        "故障代码": [1001, "1002_A", "1003.0", 1004, 1004],
        "中文变量名": ["  主变过温  ", "线路过流", "刀闸拒动", "PT断线", "PT断线"],
        "所属系统": ["主变保护", "线路保护", "刀闸控制", "计量系统", "计量系统"],
    })
    fault_df = pd.DataFrame({
        "代码": ["1001", "1002", 1003.0, "9999", None],
        "故障描述": ["主变过温告警", "线路过流", "未知故障", "PT断线报警", ""],
    })
    point_df.to_excel(point_path, index=False, sheet_name="布尔量")
    fault_df.to_excel(fault_path, index=False)

    cfg_code = MapperConfig(use_code_column=True, enable_stats=True)
    r1 = run_mapping(fault_path, point_path, cfg_code)
    print("=== 代码列比对 ===")
    print(build_summary(r1))
    print(r1.df[["代码", "所属系统"]].to_string(index=False))
    print(r1.stats.to_string(index=False))

    cfg_desc = MapperConfig(use_code_column=False, enable_stats=True)
    r2 = run_mapping(fault_path, point_path, cfg_desc)
    print("\n=== 描述比对 ===")
    print(build_summary(r2))
    print(r2.df[["故障描述", "所属系统"]].to_string(index=False))

    save_result(r2, out_path)
    print(f"\n已输出 {out_path}")
