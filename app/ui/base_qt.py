"""
base_qt.py - Qt 基础设施（随包自带，勿删）
提供 BaseWorker 后台线程、msg_box 弹窗、ask_values/ask_one 输入表单、
功能注册机制 register_func / FUNC_REGISTRY / get_categories。
"""
import os
from typing import Callable, Dict, List, Optional

from PyQt5.QtCore import QThread, pyqtSignal
from PyQt5.QtGui import QIcon
from PyQt5.QtWidgets import (
    QMessageBox, QDialog, QVBoxLayout, QHBoxLayout, QLabel,
    QLineEdit, QCheckBox, QComboBox, QPushButton, QFileDialog,
)

try:
    from app.common.resource_path import resource_path as _resource_path, data_path as _data_path
except Exception:                                        # pragma: no cover
    _ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

    def _resource_path(name: str) -> str:
        return os.path.join(_ROOT, name)

    _data_path = _resource_path

FUNC_REGISTRY: Dict[str, tuple] = {}   # {功能名: (函数, 分类)}

# 图标统一放在 assets/icons 下。打包时把整个 assets 目录带上，Qt 会按窗口/任务栏尺寸自动挑；
# PyInstaller 生成 exe 时可用 --icon=assets/icons/folder-ico_64x64.ico。
ICON_SIZES = ("16x16", "24x24", "48x48", "64x64")
_ICON_DIR = os.path.join("assets", "icons")


def app_icon() -> QIcon:
    """构建多尺寸应用图标；优先包内资源，其次 exe 同级目录，缺少某个尺寸时跳过"""
    icon = QIcon()
    for size in ICON_SIZES:
        name = f"folder-ico_{size}.ico"
        # 新位置 assets/icons；同时兼容旧版直接放根目录的布局
        for rel in (os.path.join(_ICON_DIR, name), name):
            path = _resource_path(rel)
            if not os.path.exists(path):
                path = _data_path(rel)
            if os.path.exists(path):
                icon.addFile(path)
                break
    return icon


def register_func(name: str, category: str = "常用操作"):
    """功能注册装饰器，界面按钮自动生成"""
    def wrapper(fn):
        FUNC_REGISTRY[name] = (fn, category)
        return fn
    return wrapper


def get_categories() -> Dict[str, List[str]]:
    """按注册顺序返回 {分类名: [功能名, ...]}"""
    cats: Dict[str, List[str]] = {}
    for name, (_, category) in FUNC_REGISTRY.items():
        cats.setdefault(category, []).append(name)
    return cats


class BaseWorker(QThread):
    """通用后台工作线程，避免 GUI 卡顿"""
    msg_signal = pyqtSignal(str)
    finish_signal = pyqtSignal(bool)
    progress_signal = pyqtSignal(int, int, str)

    def __init__(self, task: Callable, *args, **kwargs):
        super().__init__()
        self.task = task
        self.args = args
        self.kwargs = kwargs
        self.result = None
        self.err_msg = ""

    def run(self):
        try:
            self.result = self.task(*self.args, **self.kwargs)
            self.finish_signal.emit(True)
        except Exception as e:
            self.err_msg = str(e)
            self.msg_signal.emit(f"错误：{self.err_msg}")
            self.finish_signal.emit(False)


def msg_box(parent, title, text, mode="info"):
    if mode == "info":
        QMessageBox.information(parent, title, text)
        return True
    if mode == "warn":
        QMessageBox.warning(parent, title, text)
        return True
    if mode == "error":
        QMessageBox.critical(parent, title, text)
        return True
    if mode == "confirm":
        return QMessageBox.question(parent, title, text,
                                    QMessageBox.Yes | QMessageBox.No) == QMessageBox.Yes
    return True


def ask_values(parent, title: str, fields: List[tuple]):
    """多字段输入弹窗，取消返回 None。

    兼容两种字段写法：
      · 元组：(提示, 默认值) 或 (提示, 默认值, 'check'/'combo'/'file'/'dir'/'save')
      · 字典：{"key","label","type","default","options","check_text"}
    元组写法返回 list，字典写法返回 {key: value}。
    """
    dlg = QDialog(parent)
    dlg.setWindowTitle(title)
    dlg.setWindowIcon(app_icon())
    dlg.setMinimumWidth(420)
    layout = QVBoxLayout(dlg)
    use_dict = any(isinstance(f, dict) for f in fields)
    widgets = []          # [(控件, 类型, key)]

    for f in fields:
        if isinstance(f, dict):
            label = f.get("label") or f.get("key", "")
            default = f.get("default", "")
            kind = f.get("type", "text")
            key = f.get("key") or label
            options = f.get("options")
            check_text = f.get("check_text")
        else:
            label, default = f[0], f[1]
            kind = f[2] if len(f) > 2 else "text"
            key = None
            options = None
            check_text = None

        row = QHBoxLayout()
        row.addWidget(QLabel(str(label)))
        if kind == "check":
            w = QCheckBox()
            if check_text:
                w.setText(str(check_text))
            w.setChecked(bool(default))
            row.addWidget(w, stretch=1)
        elif kind == "combo":
            w = QComboBox()
            if options is not None:
                items = [str(x) for x in options]
                selected = "" if isinstance(default, (list, tuple)) else str(default)
            else:
                items = [str(x) for x in default] if isinstance(default, (list, tuple)) \
                    else [str(default)]
                selected = ""
            w.addItems(items)
            if selected:
                idx = w.findText(selected)
                if idx >= 0:
                    w.setCurrentIndex(idx)
            row.addWidget(w, stretch=1)
        elif kind in ("file", "dir", "save"):
            w = QLineEdit(str(default or ""))
            btn = QPushButton("浏览…")

            def pick(_=None, line=w, k=kind):
                if k == "file":
                    path, _ = QFileDialog.getOpenFileName(dlg, "选择文件")
                elif k == "dir":
                    path = QFileDialog.getExistingDirectory(dlg, "选择目录")
                else:
                    path, _ = QFileDialog.getSaveFileName(dlg, "保存为")
                if path:
                    line.setText(path)
            btn.clicked.connect(pick)
            row.addWidget(w, stretch=1)
            row.addWidget(btn)
        else:
            w = QLineEdit(str(default or ""))
            row.addWidget(w, stretch=1)
        layout.addLayout(row)
        widgets.append((w, kind, key))

    holder = {"values": None}

    def _value(w, kind):
        if kind == "check":
            return w.isChecked()
        if kind == "combo":
            return w.currentText()
        return w.text().strip()

    def on_ok():
        if use_dict:
            holder["values"] = {key: _value(w, kind) for w, kind, key in widgets}
        else:
            holder["values"] = [_value(w, kind) for w, kind, _ in widgets]
        dlg.accept()

    btn_row = QHBoxLayout()
    ok_btn = QPushButton("确定")
    ok_btn.clicked.connect(on_ok)
    cancel_btn = QPushButton("取消")
    cancel_btn.clicked.connect(dlg.reject)
    btn_row.addStretch()
    btn_row.addWidget(ok_btn)
    btn_row.addWidget(cancel_btn)
    layout.addLayout(btn_row)
    dlg.exec_()
    return holder["values"]


def ask_one(parent, tip: str, default: str = "", title: str = "输入") -> Optional[str]:
    vals = ask_values(parent, title, [(tip, default)])
    return vals[0] if vals is not None else None
