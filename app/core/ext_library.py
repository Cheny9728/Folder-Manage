# -*- coding: utf-8 -*-
"""
ext_library.py —— 常用扩展名库

用途：规则可视化编辑器的「扩展名」一列不再靠手打。
  · 常用扩展名：内置分类清单，勾选即用
  · 自定义扩展名：用户手动新增，落盘到 自定义扩展名.json，下次启动仍在
  · 别名字典：把用户可能写错的写法（句点、大写、全角逗号、常见后缀变体）
    归一到标准写法，减少误配
"""
import os
import re
import json
from typing import List, Dict

try:
    from app.common.resource_path import data_path as _data_path
except Exception:                                        # pragma: no cover
    _ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

    def _data_path(name: str) -> str:
        return os.path.join(_ROOT, name)

CUSTOM_FILE = _data_path("自定义扩展名.json")

# ==================== 常用扩展名（内置） ====================
# 按用途分组，编辑器里按分组展示，避免一长串找不到
COMMON_EXTS: Dict[str, List[str]] = {
    "文档": [".doc", ".docx", ".wps", ".pdf", ".txt", ".rtf", ".odt", ".md"],
    "表格": [".xls", ".xlsx", ".xlsm", ".csv", ".et", ".ods", ".tsv"],
    "演示": [".ppt", ".pptx", ".pps", ".dps", ".odp"],
    "图纸与CAD": [".dwg", ".dxf", ".step", ".stp", ".igs", ".iges", ".sat", ".stl", ".3ds", ".skp"],
    "图片": [".jpg", ".jpeg", ".png", ".bmp", ".gif", ".webp", ".tif", ".tiff", ".heic", ".psd", ".ai", ".eps", ".svg"],
    "音视频": [".mp4", ".avi", ".mkv", ".mov", ".wmv", ".flv", ".rmvb", ".mp3", ".wav", ".aac", ".flac", ".m4a"],
    "压缩包": [".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz", ".cab"],
    "安装与程序": [".exe", ".msi", ".bat", ".cmd", ".ps1", ".apk", ".iso"],
    "工程与代码": [".py", ".java", ".c", ".cpp", ".h", ".cs", ".js", ".ts", ".go", ".sql", ".sh", ".json", ".xml", ".yaml", ".ini", ".log", ".config"],
    "票据与传真": [".ofd", ".xml", ".pdf", ".tif", ".jpg"],
    "字体": [".ttf", ".otf", ".woff", ".woff2"],
    "数据库": [".mdb", ".accdb", ".db", ".sqlite", ".sqlite3", ".dbf"],
}

# 编辑器里展示用的分组顺序
GROUP_ORDER = list(COMMON_EXTS.keys())

# ==================== 常见误写 → 标准写法 ====================
# 用户手打时最容易出现的变体，归一后避免"规则写了 .JPG 却匹配不到"这类问题
ALIAS: Dict[str, str] = {
    "jpeg": ".jpeg", "jpg": ".jpg", "tiff": ".tiff", "tif": ".tif",
    "doc": ".doc", "docx": ".docx", "xls": ".xls", "xlsx": ".xlsx",
    "ppt": ".ppt", "pptx": ".pptx", "pdf": ".pdf", "txt": ".txt",
    "dwg": ".dwg", "dxf": ".dxf", "png": ".png", "bmp": ".bmp",
    "gif": ".gif", "zip": ".zip", "rar": ".rar", "7z": ".7z",
    "exe": ".exe", "msi": ".msi", "csv": ".csv", "log": ".log",
}

_EXT_RE = re.compile(r"^[A-Za-z0-9_\-]{1,12}$")


def normalize(raw: str) -> str:
    """
    把用户输入的写法归一成标准扩展名：
      'JPG' -> '.jpg'   '。pdf' -> '.pdf'   '..docx' -> '.docx'   'tar.gz' -> '.tar.gz'
    无法识别时原样返回小写去空格的结果（交给校验提示）
    """
    if raw is None:
        return ""
    s = str(raw).strip().lower()
    if not s:
        return ""
    s = s.replace("。", ".").replace("．", ".")
    while s.startswith("."):
        s = s[1:]
    s = s.strip(".")
    if not s:
        return ""
    if s in ALIAS:
        return ALIAS[s]
    if _EXT_RE.match(s):
        return "." + s
    # 形如 tar.gz / tar.bz2 这类双段扩展名，逐段校验
    parts = [p for p in s.split(".") if p]
    if parts and all(_EXT_RE.match(p) for p in parts) and len(parts) <= 3:
        return "." + ".".join(parts)
    return "." + s


def is_valid_ext(ext: str) -> bool:
    """校验归一后的扩展名，允许 .tar.gz 这类 1~3 段写法"""
    e = normalize(ext)
    if not e.startswith("."):
        return False
    parts = e.lstrip(".").split(".")
    return 1 <= len(parts) <= 3 and all(_EXT_RE.match(p) for p in parts)


def split_input(text: str) -> List[str]:
    """把一行输入拆成扩展名列表：中英文逗号、空格、分号、顿号都能当分隔符"""
    if not text:
        return []
    for ch in ("，", "；", ";", "、", "\n", "\t", "|", " "):
        text = text.replace(ch, ",")
    return [p for p in (x.strip() for x in text.split(",")) if p]


def all_common() -> List[str]:
    """所有内置常用扩展名（去重，保持分组顺序）"""
    seen, out = set(), []
    for g in GROUP_ORDER:
        for e in COMMON_EXTS.get(g, []):
            if e not in seen:
                seen.add(e)
                out.append(e)
    return out


def is_common(ext: str) -> bool:
    return ext.lower() in set(all_common())


# ==================== 自定义扩展名（持久化） ====================
def load_custom() -> List[str]:
    """读取用户自定义扩展名；文件损坏时返回空表而不是抛异常"""
    if not os.path.exists(CUSTOM_FILE):
        return []
    try:
        with open(CUSTOM_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        return []
    items = data.get("exts", data) if isinstance(data, dict) else data
    if not isinstance(items, list):
        return []
    out, seen = [], set()
    for it in items:
        e = normalize(it)
        if e and e not in seen:
            seen.add(e)
            out.append(e)
    return out


def save_custom(exts: List[str]) -> bool:
    """整表覆盖写入自定义扩展名"""
    clean, seen = [], set()
    for it in exts:
        e = normalize(it)
        if e and e not in seen:
            seen.add(e)
            clean.append(e)
    try:
        with open(CUSTOM_FILE, "w", encoding="utf-8") as f:
            json.dump({"exts": clean}, f, ensure_ascii=False, indent=2)
        return True
    except OSError:
        return False


def add_custom(exts: List[str]) -> List[str]:
    """追加自定义扩展名，返回追加后的完整列表；常用库里已有的不重复收录"""
    cur = load_custom()
    common = set(all_common())
    for it in exts:
        e = normalize(it)
        if e and e not in cur and e not in common:
            cur.append(e)
    save_custom(cur)
    return cur


def remove_custom(exts: List[str]) -> List[str]:
    """删除自定义扩展名（只影响自定义表，内置常用库不动）"""
    bad = {normalize(e) for e in exts}
    cur = [e for e in load_custom() if e not in bad]
    save_custom(cur)
    return cur


def guess_group(ext: str) -> str:
    """猜一个扩展名属于哪一组，用于给自定义扩展名找归类；猜不出返回 '自定义'"""
    e = normalize(ext)
    for g in GROUP_ORDER:
        if e in COMMON_EXTS.get(g, []):
            return g
    return "自定义"
