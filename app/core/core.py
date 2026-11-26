# -*- coding: utf-8 -*-
"""
core.py —— 核心业务层
设计原则：
1. 所有业务方法【只接收参数、只返回结果】，绝不调用 input/prompt，
   彻底与交互方式（控制台 / GUI / API / 定时任务）解耦。
2. 所有破坏性操作（移动 / 复制 / 重命名 / 删除）统一经过 _safe_* 系列方法：
   - 同名冲突检测（可配置：报错 / 自动改名 / 跳过）
   - 操作快照记录（支持撤销）
   - 全异常捕获，返回结构化结果
3. 纯 Python 标准库实现，无第三方依赖。
"""

import os
import re
import threading
import json
import shutil
import time
import fnmatch
from dataclasses import dataclass, field, asdict
from typing import List, Dict, Optional, Tuple, Callable, Any
from datetime import datetime

# ============================ 常量 ============================
# ============================ 默认分类规则 ============================
# 兜底模板：扩展名 + 关键词双条件，顺序即优先级（命中即停，越靠前越具体）
DEFAULT_RULES = [
    # 有关键词的精确规则放前面（命中即停，越靠前越具体）
    {"name": "证书报告", "extensions": [".pdf", ".doc", ".docx"],
     "keywords": ["校准", "检定", "证书", "报告", "检验", "验收", "检测"], "target_subdir": "证书报告"},
    {"name": "合同与商务", "extensions": [".pdf", ".doc", ".docx", ".wps"],
     "keywords": ["合同", "协议", "报价", "订单", "招标", "投标", "意向书"], "target_subdir": "合同与商务"},
    {"name": "表格台账", "extensions": [".xls", ".xlsx", ".csv", ".et"],
     "keywords": ["台账", "清单", "明细", "统计", "汇总", "记录表"], "target_subdir": "表格台账"},
    # 纯扩展名规则居中
    {"name": "图纸CAD", "extensions": [".dwg", ".dxf", ".step", ".stp", ".igs", ".sat"],
     "keywords": [], "target_subdir": "图纸CAD"},
    {"name": "图片影像", "extensions": [".jpg", ".jpeg", ".png", ".bmp", ".gif", ".webp", ".heic"],
     "keywords": [], "target_subdir": "图片影像"},
    {"name": "音视频", "extensions": [".mp4", ".avi", ".mkv", ".mov", ".wmv", ".mp3", ".wav"],
     "keywords": [], "target_subdir": "音视频"},
    {"name": "压缩包安装包", "extensions": [".zip", ".rar", ".7z", ".exe", ".msi", ".iso"],
     "keywords": [], "target_subdir": "压缩包安装包"},
    # 兜底最后：兜住所有 PDF/Word，避免散落根目录
    {"name": "文档其他", "extensions": [".pdf", ".doc", ".docx", ".txt", ".ppt", ".pptx"],
     "keywords": [], "target_subdir": "文档其他"},
]
DEFAULT_EXTS = ['.pdf', '.doc', '.docx', '.jpg', '.jpeg', '.png', '.gif', '.bmp']
SNAPSHOT_FILE = ".fm_snapshots.json"
LOG_FILE = "fm_operation.log"

# 冲突处理策略
CONFLICT_ERROR = "error"      # 报错中断
CONFLICT_RENAME = "rename"    # 自动加 _1 _2 后缀
CONFLICT_SKIP = "skip"        # 跳过


# ============================ 工具函数 ============================
def format_size(size: float) -> str:
    """文件大小人性化格式化"""
    units = ["B", "KB", "MB", "GB", "TB"]
    for unit in units:
        if size < 1024:
            return f"{size:.1f}{unit}"
        size /= 1024
    return f"{size:.1f}TB"


def ensure_dir(path: str) -> str:
    """确保目录存在，不存在则创建"""
    os.makedirs(path, exist_ok=True)
    return path


def unique_path(dst: str) -> str:
    """为已存在的目标路径生成唯一名称：a.pdf -> a_1.pdf"""
    if not os.path.exists(dst):
        return dst
    root, ext = os.path.splitext(dst)
    i = 1
    while True:
        new_dst = f"{root}_{i}{ext}"
        if not os.path.exists(new_dst):
            return new_dst
        i += 1


# ============================ 数据结构 ============================
@dataclass
class FileSnapshot:
    """操作快照，支持撤销"""
    op_type: str          # move / copy / rename / rmdir / mkdir
    src_path: Optional[str]
    dst_path: Optional[str]
    timestamp: float = field(default_factory=time.time)

    def to_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict) -> "FileSnapshot":
        return FileSnapshot(**d)


@dataclass
class OpResult:
    """统一操作结果，供上层展示，不在业务层抛异常给 UI"""
    success: bool = True
    message: str = ""
    count: int = 0
    details: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)

    def add_detail(self, line: str):
        self.details.append(line)

    def add_error(self, line: str):
        self.errors.append(line)
        self.success = False


# ============================ 规则引擎 ============================
from app.core.safe_regex import search as _safe_regex_search  # noqa: E402

class _SR:
    @staticmethod
    def search(p, t, timeout=2.0):
        return _safe_regex_search(p, t, timeout)

safe_regex = _SR()
@dataclass
class Rule:
    """单条分类规则：命中即归类"""
    name: str                              # 分类名（同时也是子目录名）
    extensions: List[str] = field(default_factory=list)   # 扩展名白名单，空=不限
    keywords: List[str] = field(default_factory=list)     # 文件名关键词，空=不限
    regex: Optional[str] = None            # 文件名正则，空=不限
    min_size: Optional[int] = None         # 最小字节
    max_size: Optional[int] = None         # 最大字节
    target_subdir: str = ""                # 目标子目录，空则用 name
    enabled: bool = True                   # 界面上停用该规则（False=不参与匹配）

    def match(self, file_path: str) -> bool:
        if not self.enabled:
            return False
        fname = os.path.basename(file_path)
        name_low = fname.lower()
        ext = os.path.splitext(fname)[1].lower()

        # 扩展名
        if self.extensions:
            if not any(ext == e.lower() for e in self.extensions):
                return False
        # 关键词
        if self.keywords:
            if not any(k.lower() in name_low for k in self.keywords):
                return False
        # 正则（限时保护，防灾难性回溯卡死监控线程）
        if self.regex:
            if not safe_regex.search(self.regex, fname, timeout=2.0):
                return False
        # 大小（没配区间就不做多余的磁盘 IO）
        if self.min_size is not None or self.max_size is not None:
            try:
                size = os.path.getsize(file_path)
            except OSError:
                size = 0
            if self.min_size is not None and size < self.min_size:
                return False
            if self.max_size is not None and size > self.max_size:
                return False
        # 全部条件都满足才算命中（AND 逻辑）
        return True


class RuleEngine:
    """规则引擎：从 JSON 加载、按顺序匹配、命中即停"""

    def __init__(self, rules: Optional[List[Rule]] = None):
        self.rules: List[Rule] = rules or []

    @classmethod
    def from_dicts(cls, data: List[dict]) -> "RuleEngine":
        """逐字段拷贝，未知字段忽略；兼容老版 min_size_mb / 无点扩展名"""
        def _norm_exts(vals) -> List[str]:
            out = []
            for e in vals or []:
                e = str(e).strip().lower()
                if not e:
                    continue
                if not e.startswith("."):
                    e = "." + e
                out.append(e)
            return out

        def _size(d: dict, key: str):
            v = d.get(key)
            if v is None and d.get(key + "_mb"):
                v = int(float(d[key + "_mb"]) * 1024 * 1024)
            return v

        rules = []
        for d in data:
            rules.append(Rule(
                name=d.get("name", "未命名"),
                extensions=_norm_exts(d.get("extensions")),
                keywords=list(d.get("keywords", []) or []),
                regex=d.get("regex") or None,
                min_size=_size(d, "min_size"),
                max_size=_size(d, "max_size"),
                target_subdir=d.get("target_subdir") or d.get("name", "未命名"),
                enabled=bool(d.get("enabled", True)),
            ))
        return cls(rules)

    @classmethod
    def from_json_file(cls, path: str) -> "RuleEngine":
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return cls.from_dicts(data.get("rules", data))

    def match(self, file_path: str) -> Optional[Rule]:
        for rule in self.rules:
            if rule.match(file_path):
                return rule
        return None

    def to_dicts(self) -> List[dict]:
        return [asdict(r) for r in self.rules]


# ============================ 日志器 ============================
class Logger:
    """线程安全的日志器：同时输出到内存、控制台回调、文件"""

    def __init__(self, log_dir: Optional[str] = None, sink: Optional[Callable[[str], None]] = None):
        self.records: List[str] = []
        self.sink = sink
        self.log_path: Optional[str] = None
        if log_dir:
            ensure_dir(log_dir)
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            self.log_path = os.path.join(log_dir, f"{ts}_{LOG_FILE}")

    def log(self, msg: str):
        line = f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
        self.records.append(line)
        if self.sink:
            try:
                self.sink(line)
            except Exception:
                pass
        if self.log_path:
            try:
                with open(self.log_path, "a", encoding="utf-8") as f:
                    f.write(line + "\n")
            except Exception:
                pass

    def clear(self):
        self.records.clear()

    def export(self, path: str) -> str:
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(self.records))
        return path

    def tail(self, n: int = 50) -> str:
        return "\n".join(self.records[-n:])


# ============================ 核心管理器 ============================
class FolderManager:
    """
    核心业务类：所有方法均为【纯逻辑 + 参数化】，不依赖任何交互方式。
    """

    def __init__(self, target_dir: str,
                 conflict: str = CONFLICT_RENAME,
                 logger: Optional[Logger] = None):
        self.target_dir = os.path.normpath(target_dir)
        self.conflict = conflict
        self.logger = logger or Logger()
        self.snapshots: List[FileSnapshot] = []
        self._snapshot_path = os.path.join(self.target_dir, SNAPSHOT_FILE)
        self._snap_dirty = False
        self._last_snap_save = 0.0
        self._load_snapshots()

    # ---------- 快照持久化 ----------
    def _load_snapshots(self):
        try:
            if os.path.exists(self._snapshot_path):
                with open(self._snapshot_path, "r", encoding="utf-8") as f:
                    self.snapshots = [FileSnapshot.from_dict(d) for d in json.load(f)]
        except Exception as e:
            self.logger.log(f"快照加载失败：{e}")

    def _save_snapshots(self):
        try:
            with open(self._snapshot_path, "w", encoding="utf-8") as f:
                json.dump([s.to_dict() for s in self.snapshots], f, ensure_ascii=False, indent=2)
            self._snap_dirty = False
            self._last_snap_save = time.time()
        except Exception as e:
            self.logger.log(f"快照保存失败：{e}")

    def _record(self, op_type: str, src: Optional[str], dst: Optional[str]):
        self.snapshots.append(FileSnapshot(op_type=op_type, src_path=src, dst_path=dst,
                                           timestamp=time.time()))
        # 批量移动时逐条全量写盘会退化成 O(n²)，这里做 0.5 秒节流
        self._snap_dirty = True
        if time.time() - self._last_snap_save >= 0.5:
            self._save_snapshots()

    # ---------- 安全底层操作 ----------
    def _safe_move(self, src: str, dst_dir: str, new_name: Optional[str] = None) -> Tuple[bool, str]:
        """安全移动：冲突策略生效，返回 (是否成功, 最终路径或错误信息)"""
        try:
            ensure_dir(dst_dir)
            name = new_name or os.path.basename(src)
            dst = os.path.join(dst_dir, name)
            if os.path.normpath(dst) == os.path.normpath(src):
                return True, src          # 已经在目标位置，不做无意义的改名
            if os.path.exists(dst) or os.path.islink(dst):
                if self.conflict == CONFLICT_ERROR:
                    return False, f"目标已存在：{dst}"
                elif self.conflict == CONFLICT_SKIP:
                    return False, f"已跳过（存在）：{dst}"
                else:  # rename
                    dst = unique_path(dst)
            shutil.move(src, dst)
            self._record("move", src, dst)
            return True, dst
        except Exception as e:
            return False, f"{type(e).__name__}: {e}"

    def _safe_copy(self, src: str, dst_dir: str, new_name: Optional[str] = None) -> Tuple[bool, str]:
        try:
            ensure_dir(dst_dir)
            name = new_name or os.path.basename(src)
            dst = os.path.join(dst_dir, name)
            if os.path.exists(dst):
                if self.conflict == CONFLICT_ERROR:
                    return False, f"目标已存在：{dst}"
                elif self.conflict == CONFLICT_SKIP:
                    return False, f"已跳过（存在）：{dst}"
                else:
                    dst = unique_path(dst)
            shutil.copy2(src, dst)
            self._record("copy", src, dst)
            return True, dst
        except Exception as e:
            return False, f"{type(e).__name__}: {e}"

    def _safe_rename(self, src: str, new_name: str) -> Tuple[bool, str]:
        try:
            dst = os.path.join(os.path.dirname(src), new_name)
            if os.path.normpath(dst) == os.path.normpath(src):
                return True, src          # 新名与原名相同，直接视为成功
            if os.path.exists(dst):
                if self.conflict == CONFLICT_ERROR:
                    return False, f"目标已存在：{dst}"
                elif self.conflict == CONFLICT_SKIP:
                    return False, f"已跳过（存在）：{dst}"
                else:
                    dst = unique_path(dst)
            os.rename(src, dst)
            self._record("rename", src, dst)
            return True, dst
        except Exception as e:
            return False, f"{type(e).__name__}: {e}"

    def _safe_rmdir(self, path: str) -> Tuple[bool, str]:
        try:
            os.rmdir(path)
            self._record("rmdir", path, None)
            return True, path
        except Exception as e:
            return False, f"{type(e).__name__}: {e}"

    # ---------- 工具方法 ----------
    def iter_files(self, exts: Optional[List[str]] = None,
                   sub_dir: Optional[str] = None,
                   recursive: bool = True) -> List[str]:
        """遍历文件，支持扩展名过滤、指定子目录、是否递归"""
        base = sub_dir if sub_dir else self.target_dir
        if not os.path.isdir(base):
            return []
        result = []
        ext_set = None
        if exts:
            # 容忍用户写 "pdf" / "PDF" / ".pdf" 三种写法
            ext_set = set()
            for e in exts:
                e = str(e).strip().lower()
                if not e:
                    continue
                if not e.startswith("."):
                    e = "." + e
                ext_set.add(e)
        if recursive:
            for root, _, files in os.walk(base):
                for f in files:
                    if ext_set and os.path.splitext(f)[1].lower() not in ext_set:
                        continue
                    result.append(os.path.join(root, f))
        else:
            for f in os.listdir(base):
                fp = os.path.join(base, f)
                if not os.path.isfile(fp):
                    continue
                if ext_set and os.path.splitext(f)[1].lower() not in ext_set:
                    continue
                result.append(fp)
        return result

    # ==================== 功能 1：删除空文件夹 ====================
    def remove_empty_folders(self, sub_dir: Optional[str] = None) -> OpResult:
        res = OpResult()
        base = sub_dir or self.target_dir
        if not os.path.isdir(base):
            return OpResult(success=False, message=f"目录不存在：{base}")
        removed = 0
        # topdown=False 保证自底向上，父目录最后处理
        for root, dirs, files in os.walk(base, topdown=False):
            for d in dirs:
                dp = os.path.join(root, d)
                try:
                    if not os.listdir(dp):  # 真空
                        ok, info = self._safe_rmdir(dp)
                        if ok:
                            removed += 1
                            res.add_detail(f"已删除空目录：{dp}")
                        else:
                            res.add_error(info)
                except Exception as e:
                    res.add_error(f"{dp}: {e}")
        res.count = removed
        res.message = f"共删除 {removed} 个空文件夹"
        self.logger.log(res.message)
        return res

    # ==================== 功能 2：创建编号文件夹 ====================
    def create_folders(self, folder_format: str, count: int,
                       start_num: int = 1,
                       sub_dir: Optional[str] = None) -> OpResult:
        """
        folder_format: 含 {} 占位符，如 "{:02d}号" / "{:02d}#" / "图纸{}批次"
        """
        res = OpResult()
        if '{}' not in folder_format and '{:' not in folder_format:
            return OpResult(success=False, message="格式必须包含 {} 数字占位符")
        if count <= 0:
            return OpResult(success=False, message="数量必须大于 0")
        base = sub_dir or self.target_dir
        ensure_dir(base)
        created = skipped = 0
        for i in range(start_num, start_num + count):
            # 兼容 {:02d} 与 {}
            try:
                name = folder_format.format(i)
            except Exception as e:
                return OpResult(success=False, message=f"格式化错误：{e}")
            fp = os.path.join(base, name)
            if os.path.exists(fp):
                skipped += 1
                res.add_detail(f"已存在，跳过：{name}")
                continue
            try:
                os.makedirs(fp)
                self._record("mkdir", None, fp)
                created += 1
                res.add_detail(f"已创建：{name}")
            except Exception as e:
                res.add_error(f"{name}: {e}")
        res.count = created
        res.message = f"创建 {created} 个，跳过 {skipped} 个"
        self.logger.log(res.message)
        return res

    # ==================== 功能 3：组合（删空+建新） ====================
    def remove_and_create(self, folder_format: str, count: int,
                          start_num: int = 1,
                          sub_dir: Optional[str] = None) -> OpResult:
        r1 = self.remove_empty_folders(sub_dir)
        r2 = self.create_folders(folder_format, count, start_num, sub_dir)
        res = OpResult(
            success=r1.success and r2.success,
            message=f"删除 {r1.count} 个空目录；创建 {r2.count} 个新目录",
            count=r1.count + r2.count,
        )
        res.details = r1.details + r2.details
        res.errors = r1.errors + r2.errors
        return res

    # ==================== 功能 4：按文件名数字归入编号文件夹 ====================
    def move_files_by_number(self, ext_filter: Optional[List[str]] = None,
                             sub_dir: Optional[str] = None) -> OpResult:
        """
        规则优先级：
        1. "12号"        -> 12
        2. "20250901-08#" -> 08
        3. 文件名任意数字 -> 第一个数字
        归入 "{num:02d}号" 文件夹
        """
        res = OpResult()
        patterns = [r'(\d+)号', r'(?:\d{8}-)?(\d+)#', r'(\d+)']
        exts = ext_filter or DEFAULT_EXTS
        files = self.iter_files(exts, sub_dir)
        moved = no_match = 0
        for fp in files:
            fname = os.path.basename(fp)
            num = None
            for pat in patterns:
                m = re.search(pat, fname)
                if m:
                    num = int(m.group(1))
                    break
            if num is None:
                no_match += 1
                res.add_detail(f"未匹配数字，跳过：{fname}")
                continue
            target_dir = os.path.join(self.target_dir, f"{num:02d}号")
            ok, info = self._safe_move(fp, target_dir)
            if ok:
                moved += 1
                res.add_detail(f"{fname} -> {num:02d}号/")
            else:
                res.add_error(info)
        res.count = moved
        res.message = f"移动 {moved} 个，未匹配 {no_match} 个"
        self.logger.log(res.message)
        return res

    # ==================== 功能 5：合并 #号 文件夹到 XX号 ====================
    def merge_hash_folders(self, sub_dir: Optional[str] = None) -> OpResult:
        res = OpResult()
        base = sub_dir or self.target_dir
        if not os.path.isdir(base):
            return OpResult(success=False, message=f"目录不存在：{base}")
        patterns = [r'(?:\d{8}-)?(\d+)#', r'(\d+)号']
        handled = 0
        # 先快照出目录列表，避免边遍历边改
        candidates = []
        for root, dirs, _ in os.walk(base):
            for d in dirs:
                candidates.append(os.path.join(root, d))
        for dp in candidates:
            if not os.path.isdir(dp):
                continue
            dname = os.path.basename(dp)
            m = None
            for pat in patterns:
                r = re.search(pat, dname)
                if r:
                    m = r
                    break
            if not m:
                continue
            num = int(m.group(1))
            target = os.path.join(self.target_dir, f"{num:02d}号")
            if os.path.normpath(dp) == os.path.normpath(target):
                continue
            ensure_dir(target)
            moved_here = 0
            for item in list(os.listdir(dp)):
                s = os.path.join(dp, item)
                ok, info = self._safe_move(s, target)
                if ok:
                    moved_here += 1
                else:
                    res.add_error(info)
            # 源目录空了才删
            try:
                if not os.listdir(dp):
                    ok, info = self._safe_rmdir(dp)
                    if ok:
                        handled += 1
                        res.add_detail(f"合并并删除：{dname} -> {num:02d}号（{moved_here}个文件）")
                    else:
                        res.add_error(info)
                else:
                    res.add_error(f"{dname} 仍有残留文件，未删除")
            except Exception as e:
                res.add_error(f"{dp}: {e}")
        res.count = handled
        res.message = f"处理 {handled} 个 #/编号 目录"
        self.logger.log(res.message)
        return res

    # ==================== 功能 6：目录树 + 统计 ====================
    def directory_tree(self, scan_dir: Optional[str] = None,
                       max_depth: int = 10) -> Tuple[List[str], Dict[str, Any]]:
        scan_path = scan_dir or self.target_dir
        lines: List[str] = []
        stats = {'total_dirs': 0, 'total_files': 0, 'file_types': {}, 'total_size': 0}

        def walk(path: str, depth: int, prefix: str):
            if depth > max_depth:
                return
            try:
                items = sorted(os.listdir(path), key=lambda x: (not os.path.isdir(os.path.join(path, x)), x.lower()))
            except PermissionError:
                lines.append(f"{prefix}└── [无权限] {os.path.basename(path)}")
                return
            dirs = [i for i in items if os.path.isdir(os.path.join(path, i))]
            files = [i for i in items if os.path.isfile(os.path.join(path, i))]
            stats['total_dirs'] += len(dirs)
            stats['total_files'] += len(files)
            all_items = dirs + files
            for idx, name in enumerate(all_items):
                is_last = idx == len(all_items) - 1
                branch = "└── " if is_last else "├── "
                nxt = "    " if is_last else "│   "
                ip = os.path.join(path, name)
                if name in dirs:
                    lines.append(f"{prefix}{branch}📁 {name}/")
                    walk(ip, depth + 1, prefix + nxt)
                else:
                    try:
                        sz = format_size(os.path.getsize(ip))
                    except OSError:
                        sz = "?"
                    lines.append(f"{prefix}{branch}📄 {name}  ({sz})")
                    ext = os.path.splitext(name)[1].lower() or "(无后缀)"
                    stats['file_types'][ext] = stats['file_types'].get(ext, 0) + 1
                    try:
                        stats['total_size'] += os.path.getsize(ip)
                    except OSError:
                        pass

        lines.append(f"📌 根目录：{scan_path}")
        lines.append(f"📌 最大层级：{max_depth}\n")
        walk(scan_path, 1, "")
        lines.append("\n================ 统计信息 ================")
        lines.append(f"文件夹总数：{stats['total_dirs']}")
        lines.append(f"文件总数　：{stats['total_files']}")
        lines.append(f"总占用　　：{format_size(stats['total_size'])}")
        lines.append("文件类型分布：")
        for ext, cnt in sorted(stats['file_types'].items(), key=lambda x: -x[1]):
            lines.append(f"  {ext:<10} {cnt} 个")
        return lines, stats

    # ==================== 功能 7：复制文件 ====================
    def copy_files(self, ext_filter: Optional[List[str]], dst_dir: str,
                   sub_dir: Optional[str] = None) -> OpResult:
        res = OpResult()
        exts = ext_filter or DEFAULT_EXTS
        files = self.iter_files(exts, sub_dir)
        copied = 0
        for fp in files:
            ok, info = self._safe_copy(fp, dst_dir)
            if ok:
                copied += 1
                res.add_detail(f"复制：{os.path.basename(fp)}")
            else:
                res.add_error(info)
        res.count = copied
        res.message = f"复制 {copied} 个文件到 {dst_dir}"
        self.logger.log(res.message)
        return res

    # ==================== 功能 8：单文件重命名 ====================
    def rename_single(self, old_name: str, new_name: str,
                      sub_dir: Optional[str] = None) -> OpResult:
        base = sub_dir or self.target_dir
        src = os.path.join(base, old_name)
        if not os.path.isfile(src):
            return OpResult(success=False, message=f"文件不存在：{old_name}")
        ok, info = self._safe_rename(src, new_name)
        if ok:
            return OpResult(message=f"已重命名：{old_name} -> {new_name}", count=1,
                            details=[f"{old_name} -> {new_name}"])
        return OpResult(success=False, message=info)

    # ==================== 功能 9：批量序号重命名 ====================
    def batch_rename_serial(self, prefix: str, start_num: int = 1,
                            ext_filter: Optional[List[str]] = None,
                            sub_dir: Optional[str] = None,
                            zero_pad: int = 0) -> OpResult:
        res = OpResult()
        files = sorted(self.iter_files(ext_filter, sub_dir))
        renamed = 0
        for idx, fp in enumerate(files):
            ext = os.path.splitext(fp)[1]
            num_str = str(start_num + idx).zfill(zero_pad) if zero_pad else str(start_num + idx)
            new_name = f"{prefix}{num_str}{ext}"
            ok, info = self._safe_rename(fp, new_name)
            if ok:
                renamed += 1
                res.add_detail(f"{os.path.basename(fp)} -> {new_name}")
            else:
                res.add_error(info)
        res.count = renamed
        res.message = f"序号重命名 {renamed} 个文件"
        self.logger.log(res.message)
        return res

    # ==================== 功能 10：字符串替换重命名 ====================
    def batch_rename_replace(self, old_str: str, new_str: str,
                             ext_filter: Optional[List[str]] = None,
                             sub_dir: Optional[str] = None) -> OpResult:
        res = OpResult()
        if not old_str:
            return OpResult(success=False, message="被替换字符串不能为空")
        files = self.iter_files(ext_filter, sub_dir)
        renamed = 0
        for fp in files:
            name = os.path.basename(fp)
            if old_str not in name:
                continue
            ok, info = self._safe_rename(fp, name.replace(old_str, new_str))
            if ok:
                renamed += 1
                res.add_detail(f"{name} -> {os.path.basename(info)}")
            else:
                res.add_error(info)
        res.count = renamed
        res.message = f"替换重命名 {renamed} 个文件"
        self.logger.log(res.message)
        return res

    # ==================== 功能 11：规则引擎自动分类（核心新增） ====================
    def classify_by_rules(self, engine: RuleEngine,
                          dst_root: Optional[str] = None,
                          date_subdir: bool = False,
                          dry_run: bool = True,
                          sub_dir: Optional[str] = None,
                          progress: Optional[Callable[[int, int, str], None]] = None) -> OpResult:
        """
        按规则引擎自动分类移动：
        - dst_root：归档根，默认 target_dir/归档
        - date_subdir：是否再按 修改年份/月份 建子层
        - dry_run：True 只生成计划不实际动文件
        - progress(cur, total, msg) 进度回调
        """
        res = OpResult()
        root = dst_root or os.path.join(self.target_dir, "归档")
        root_norm = os.path.normpath(root)

        def _in_archive(p: str) -> bool:
            pn = os.path.normpath(p)
            return pn == root_norm or pn.startswith(root_norm + os.sep)

        # 归档目录里的文件已经归好类，重复执行时不再扫描，避免被反复改名/跨月搬运
        files = [p for p in self.iter_files(None, sub_dir) if not _in_archive(p)]
        total = len(files)
        plan: List[Dict[str, str]] = []
        moved = unmatched = in_place = 0

        for i, fp in enumerate(files, 1):
            rule = engine.match(fp)
            if not rule:
                unmatched += 1
                if progress:
                    progress(i, total, f"未匹配：{os.path.basename(fp)}")
                continue
            # 目标目录
            target = os.path.join(root, rule.target_subdir)
            if date_subdir:
                try:
                    mt = datetime.fromtimestamp(os.path.getmtime(fp))
                    target = os.path.join(target, f"{mt.year:04d}-{mt.month:02d}")
                except OSError:
                    pass
            # 已经在该目标目录里，不再重复移动
            if os.path.normpath(os.path.dirname(fp)) == os.path.normpath(target):
                in_place += 1
                if progress:
                    progress(i, total, f"已就位：{os.path.basename(fp)}")
                continue
            dst = os.path.join(target, os.path.basename(fp))
            if os.path.exists(dst):
                dst = unique_path(dst)
            plan.append({"src": fp, "dst": dst, "rule": rule.name})

            if not dry_run:
                ok, info = self._safe_move(fp, target, os.path.basename(dst))
                if ok:
                    moved += 1
                else:
                    res.add_error(info)
            if progress:
                progress(i, total, f"{'[试运行] ' if dry_run else ''}{os.path.basename(fp)} -> {rule.target_subdir}/")

        for p in plan:
            res.add_detail(f"{'[试运行] ' if dry_run else ''}{os.path.basename(p['src'])}  →  {p['dst']}   （规则：{p['rule']}）")

        res.count = moved if not dry_run else len(plan)
        res.message = (f"[{'试运行' if dry_run else '执行'}] 匹配 {len(plan)} 个，"
                       f"未匹配 {unmatched} 个" +
                       (f"，已在目标位置 {in_place} 个" if in_place else "") +
                       ("" if dry_run else f"，成功移动 {moved} 个"))
        self.logger.log(res.message)
        return res

    # ==================== 功能 12：查找重复文件（MD5） ====================
    def find_duplicates(self, sub_dir: Optional[str] = None,
                        ext_filter: Optional[List[str]] = None) -> Tuple[Dict[str, List[str]], int]:
        """返回 {hash: [路径...]} 与重复文件占用空间"""
        import hashlib
        files = sorted(self.iter_files(ext_filter, sub_dir), key=str.lower)
        buckets: Dict[int, List[str]] = {}
        # 先按大小分组，大小相同才算哈希候选
        for fp in files:
            try:
                sz = os.path.getsize(fp)
            except OSError:
                continue
            buckets.setdefault(sz, []).append(fp)
        dup_map: Dict[str, List[str]] = {}
        wasted = 0
        for sz, group in buckets.items():
            if len(group) < 2:
                continue
            h_map: Dict[str, List[str]] = {}
            for fp in group:
                try:
                    h = hashlib.md5()
                    with open(fp, 'rb') as f:
                        for chunk in iter(lambda: f.read(1024 * 1024), b''):
                            h.update(chunk)
                    h_map.setdefault(h.hexdigest(), []).append(fp)
                except Exception:
                    continue
            for h, paths in h_map.items():
                if len(paths) > 1:
                    dup_map[h] = paths
                    wasted += sz * (len(paths) - 1)
        return dup_map, wasted

    # ==================== 删除重复文件 ====================
    def delete_duplicate_files(self, sub_dir: Optional[str] = None,
                               ext_filter: Optional[List[str]] = None,
                               duplicate_map: Optional[Dict[str, List[str]]] = None,
                               files_to_delete: Optional[List[str]] = None) -> OpResult:
        """删除重复文件，每个 MD5 分组保留排序后的第一个文件"""
        skipped_changed = 0
        if files_to_delete is not None:
            current_map, _ = self.find_duplicates(sub_dir, ext_filter)
            eligible = {
                os.path.normcase(os.path.abspath(path))
                for paths in current_map.values()
                for path in sorted(paths, key=str.lower)[1:]
            }
            candidates = []
            seen = set()
            for path in files_to_delete:
                normalized = os.path.normcase(os.path.abspath(path))
                if normalized in eligible and normalized not in seen:
                    candidates.append(path)
                    seen.add(normalized)
                else:
                    skipped_changed += 1
        else:
            dup_map = duplicate_map if duplicate_map is not None else self.find_duplicates(sub_dir, ext_filter)[0]
            candidates = [
                path
                for paths in dup_map.values()
                for path in sorted(paths, key=str.lower)[1:]
            ]

        res = OpResult()
        deleted = 0
        freed = 0
        for fp in candidates:
            try:
                size = os.path.getsize(fp)
                os.remove(fp)
                deleted += 1
                freed += size
                res.add_detail(f"已删除重复文件：{fp}")
            except Exception as e:
                res.add_error(f"{fp}: {type(e).__name__}: {e}")
        res.count = deleted
        res.message = (
            f"删除 {deleted} 个重复文件，"
            f"释放约 {freed / 1024 / 1024:.1f} MB"
            + (f"，{skipped_changed} 个文件已变化或不再重复，已跳过" if skipped_changed else "")
        )
        self.logger.log(res.message)
        return res

    # ==================== 功能 13：文件名搜索 ====================
    def search_files(self, keyword: str = "", pattern: str = "",
                     ext_filter: Optional[List[str]] = None,
                     sub_dir: Optional[str] = None,
                     use_regex: bool = False) -> List[str]:
        files = self.iter_files(ext_filter, sub_dir)
        result = []
        for fp in files:
            name = os.path.basename(fp)
            if use_regex and pattern:
                if re.search(pattern, name):
                    result.append(fp)
            elif pattern:
                if fnmatch.fnmatch(name, pattern):
                    result.append(fp)
            elif keyword and keyword.lower() in name.lower():
                result.append(fp)
        return result

    # ==================== 功能 14：撤销最后一步 ====================
    def undo_last(self) -> OpResult:
        if not self.snapshots:
            return OpResult(success=False, message="无操作记录可撤销")
        # 倒序找一条可逆的操作（copy 的撤销 = 删除新建的副本）
        for snap in reversed(self.snapshots):
            try:
                if snap.op_type == "copy" and snap.dst_path and os.path.isfile(snap.dst_path):
                    os.remove(snap.dst_path)
                    self.snapshots.remove(snap)
                    self._save_snapshots()
                    return OpResult(message=f"已撤销复制：删除副本 {os.path.basename(snap.dst_path)}", count=1)
                if snap.op_type == "move" and snap.src_path and snap.dst_path and os.path.exists(snap.dst_path):
                    ensure_dir(os.path.dirname(snap.src_path))
                    shutil.move(snap.dst_path, snap.src_path)
                    self.snapshots.remove(snap)
                    self._save_snapshots()
                    return OpResult(message=f"已撤销移动：{os.path.basename(snap.dst_path)} 回到原位置", count=1)
                elif snap.op_type == "rename" and snap.src_path and snap.dst_path and os.path.exists(snap.dst_path):
                    os.rename(snap.dst_path, snap.src_path)
                    self.snapshots.remove(snap)
                    self._save_snapshots()
                    return OpResult(message=f"已撤销重命名：{os.path.basename(snap.dst_path)}", count=1)
                elif snap.op_type == "mkdir" and snap.dst_path and os.path.isdir(snap.dst_path):
                    if not os.listdir(snap.dst_path):
                        os.rmdir(snap.dst_path)
                        self.snapshots.remove(snap)
                        self._save_snapshots()
                        return OpResult(message=f"已撤销创建目录：{os.path.basename(snap.dst_path)}", count=1)
            except Exception as e:
                return OpResult(success=False, message=f"撤销失败：{e}")
        return OpResult(success=False, message="最近的操作已不可撤销（文件可能已被改动）")
