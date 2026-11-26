"""
resource_path.py - 资源路径适配
开发环境和PyInstaller打包后都能正确找到文件
"""
import os
import sys

# app/common/resource_path.py → app/common → app → 项目根目录
_DEV_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def resource_path(relative_path: str) -> str:
    """程序内部资源（帮助文档、代码文件等）"""
    if hasattr(sys, '_MEIPASS'):
        base_path = sys._MEIPASS
    else:
        base_path = _DEV_ROOT
    return os.path.join(base_path, relative_path)


def data_path(filename: str) -> str:
    """用户数据文件（规则json、日志等）——始终在exe同级目录"""
    if hasattr(sys, '_MEIPASS'):
        base_path = os.path.dirname(sys.executable)
    else:
        base_path = _DEV_ROOT
    return os.path.join(base_path, filename)