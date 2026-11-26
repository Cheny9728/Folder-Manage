# -*- coding: utf-8 -*-
"""
ext_selector.py —— 规则编辑器「扩展名」列的专用选择器

替代原来的手工输入：
  · 常见扩展名：分好组的勾选清单，勾选即用
  · 自定义扩展名：手输新增，落盘到 自定义扩展名.json，下次启动还在
  · 已选区：标签式展示，点 × 移除，也可一键清空
  · 手输兜底：输入框里支持逗号/空格/分号一次贴一串，自动归一成 .xxx
对外接口和 QLineEdit 一样好读：
    w = ExtSelector(parent)
    w.set_extensions([".pdf", ".doc"])
    w.text()          # ".doc, .pdf"  —— 直接塞回表格单元格
    w.extensions()    # [".doc", ".pdf"]
"""
from typing import List

from PyQt5.QtCore import Qt, pyqtSignal, QTimer
from PyQt5.QtWidgets import (
    QWidget, QHBoxLayout, QVBoxLayout, QPushButton, QLabel, QLineEdit,
    QCheckBox, QScrollArea, QGridLayout, QFrame, QMenu, QAction,
    QInputDialog, QApplication,
)

from app.core import ext_library as lib

PLACEHOLDER = "点「选择扩展名」勾选常用项，或直接粘贴一串（逗号/空格分隔）"
_BTN = ("QPushButton{border:1px solid #b8c4d4;border-radius:3px;padding:2px 8px;"
        "background:#fff;color:#22405f;}"
        "QPushButton:hover{background:#eaf2fb;border-color:#2d7dd2;}")
_TAG = ("QPushButton{border:1px solid #9db8d8;border-radius:9px;padding:1px 8px;"
        "background:#eaf2fb;color:#1a4a7a;}"
        "QPushButton:hover{background:#d3e4f7;}")
_TAG_CUSTOM = ("QPushButton{border:1px solid #d8b99d;border-radius:9px;padding:1px 8px;"
               "background:#fdf1e3;color:#8a4b12;}"
               "QPushButton:hover{background:#f9e0c8;}")

# 勾选面板每行放几个扩展名。列数太多会把面板撑出横向滚动条，
# 用户很难拖动；固定 4 列后内容宽度能落在面板内，只保留纵向滚动。
_COLS = 4

# 单元格里最多显示几个标签，其余折叠成「＋N 项…」。
# 不折叠的话，已选扩展名越多，表格列会被撑到几千像素，横向滚动条只能整列跳。
_MAX_TAGS = 4


class _PickerPopup(QFrame):
    """勾选面板：常用分组 + 自定义分区"""

    def __init__(self, owner: "ExtSelector"):
        super().__init__(owner, Qt.Popup)
        self.owner = owner
        self.setObjectName("picker")
        self.setStyleSheet(
            "#picker{background:#fff;border:1px solid #8fa8c6;}"
            "QScrollArea{border:none;}"
            "QLabel{color:#445;}"
            "QLineEdit{border:1px solid #b8c4d4;padding:3px;}")
        self.setMinimumWidth(620)
        self.resize(620, 560)
        self._boxes = {}
        self._custom_boxes = {}
        self._group_labels = []
        self._build()

    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(6)

        # 顶部：搜索 + 批量勾选
        bar = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索扩展名（如 dwg）")
        self.search.textChanged.connect(self._filter)
        bar.addWidget(self.search, stretch=1)
        for text, slot in (("全选可见", self._select_visible),
                           ("取消可见", self._unselect_visible)):
            b = QPushButton(text)
            b.setStyleSheet(_BTN)
            b.clicked.connect(slot)
            bar.addWidget(b)
        root.addLayout(bar)

        self.area = QScrollArea()
        self.area.setWidgetResizable(True)
        # _COLS 列排布后常规内容不会超宽；极端长的自定义扩展名仍可横向滚动
        holder = QWidget()
        self.grid = QGridLayout(holder)
        self.grid.setSpacing(4)
        self.grid.setAlignment(Qt.AlignTop)
        self.area.setWidget(holder)
        root.addWidget(self.area, stretch=1)

        row = 0
        for group in lib.GROUP_ORDER:
            exts = lib.COMMON_EXTS.get(group, [])
            if not exts:
                continue
            lab = QLabel(f"<b>{group}</b>（{len(exts)}）")
            lab.setStyleSheet("color:#2d7dd2;")
            self.grid.addWidget(lab, row, 0, 1, _COLS)
            self._group_labels.append((group, lab))
            row += 1
            for i, e in enumerate(exts):
                cb = QCheckBox(e)
                cb.setToolTip(f"常用扩展名 · {group}")
                cb.setStyleSheet("QCheckBox{margin-left:6px;}")
                cb.toggled.connect(lambda _c, ext=e: self.owner.toggle(ext))
                self._boxes[e] = cb
                self.grid.addWidget(cb, row, i % _COLS)
                if i % _COLS == _COLS - 1:
                    row += 1
            row += 1

        self._custom_header = QLabel("<b>自定义</b>（0）")
        self._custom_header.setStyleSheet("color:#8a4b12;")
        self.grid.addWidget(self._custom_header, row, 0, 1, _COLS)
        row += 1
        self._custom_row = row
        add = QPushButton("＋ 新增自定义扩展名…")
        add.setStyleSheet(_BTN)
        add.clicked.connect(self.owner.add_custom_dialog)
        self.grid.addWidget(add, row, 0, 1, 2)
        tip = QLabel("自定义项存进 自定义扩展名.json，下次启动仍在；右键可删除")
        tip.setStyleSheet("color:#8896a8;font-size:11px;")
        tip.setWordWrap(True)
        self.grid.addWidget(tip, row, 2, 1, 2)
        row += 1
        self._custom_start = row
        self._rebuild_custom()

        bottom = QHBoxLayout()
        info = QLabel("勾选即加入，取消即移除；关掉面板即可继续")
        info.setStyleSheet("color:#8896a8;font-size:11px;")
        bottom.addWidget(info, stretch=1)
        close = QPushButton("关闭")
        close.setStyleSheet(_BTN)
        close.clicked.connect(self.hide)
        bottom.addWidget(close)
        root.addLayout(bottom)

    # ---------- 自定义区 ----------
    def _rebuild_custom(self):
        for cb in self._custom_boxes.values():
            self.grid.removeWidget(cb)
            cb.deleteLater()
        self._custom_boxes = {}
        customs = lib.load_custom()
        self._custom_header.setText(f"<b>自定义</b>（{len(customs)}）")
        r = self._custom_start
        for i, e in enumerate(customs):
            cb = QCheckBox(e)
            cb.setToolTip("右键可删除该自定义扩展名")
            cb.setContextMenuPolicy(Qt.CustomContextMenu)
            cb.customContextMenuRequested.connect(
                lambda _p, ext=e: self._custom_menu(ext))
            cb.setStyleSheet("QCheckBox{margin-left:6px;color:#8a4b12;}")
            cb.toggled.connect(lambda _c, ext=e: self.owner.toggle(ext))
            self.grid.addWidget(cb, r + i // _COLS, i % _COLS)
            self._custom_boxes[e] = cb
        self._sync_checks()
        self._schedule_scroll_update()

    def _schedule_scroll_update(self):
        """内容尺寸是延迟到事件循环才更新的，延后一拍再刷新滚动范围"""
        QTimer.singleShot(0, self._update_scrollbars)

    def _update_scrollbars(self):
        try:
            self.area.widget().adjustSize()
        except RuntimeError:          # 面板已销毁
            pass

    def _custom_menu(self, ext: str):
        m = QMenu(self)
        act = QAction(f"从自定义库删除 {ext}", self)
        act.triggered.connect(lambda: self._del_custom(ext))
        m.addAction(act)
        m.exec_(self.cursor().pos())

    def _del_custom(self, ext: str):
        lib.remove_custom([ext])
        self.owner.remove(ext)
        self._rebuild_custom()
        self.owner.note(f"已删除自定义扩展名 {ext}")

    # ---------- 同步 ----------
    def _sync_checks(self):
        chosen = set(self.owner.extensions())
        for boxes in (self._boxes, self._custom_boxes):
            for e, cb in boxes.items():
                cb.blockSignals(True)
                cb.setChecked(e in chosen)
                cb.blockSignals(False)

    def refresh(self):
        self._rebuild_custom()
        self._sync_checks()

    def _filter(self, kw: str):
        kw = kw.strip().lower()
        for group, lab in self._group_labels:
            exts = lib.COMMON_EXTS.get(group, [])
            hit = [e for e in exts if not kw or kw in e]
            lab.setVisible(not kw or bool(hit))
            for e in exts:
                self._boxes[e].setVisible(e in hit)
        for e, cb in self._custom_boxes.items():
            cb.setVisible(not kw or kw in e)
        self._schedule_scroll_update()

    def _visible_boxes(self):
        return [cb for cb in self._boxes.values() if cb.isVisible()] + \
               [cb for cb in self._custom_boxes.values() if cb.isVisible()]

    def _select_visible(self):
        for cb in self._visible_boxes():
            cb.setChecked(True)

    def _unselect_visible(self):
        for cb in self._visible_boxes():
            cb.setChecked(False)


class ExtSelector(QWidget):
    """表格单元格里放的扩展名选择器"""

    changed = pyqtSignal()

    def __init__(self, parent=None, note_sink=None):
        super().__init__(parent)
        self._exts: List[str] = []
        self._note = note_sink or (lambda m: None)
        self._popup = None
        self._tags: List[QPushButton] = []
        self._build()

    # ---------- UI ----------
    def _build(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.frame = QFrame()
        self.frame.setObjectName("frame")
        self.frame.setStyleSheet(
            "#frame{background:#fff;border:1px solid #b8c4d4;border-radius:3px;}")
        outer.addWidget(self.frame)

        col = QVBoxLayout(self.frame)
        col.setContentsMargins(4, 2, 4, 2)
        col.setSpacing(2)

        top = QHBoxLayout()
        top.setSpacing(3)
        self.edit = QLineEdit()
        self.edit.setPlaceholderText(PLACEHOLDER)
        self.edit.setStyleSheet("border:none;padding:2px 0;font-size:12px;")
        self.edit.returnPressed.connect(self._commit_edit)
        self.edit.editingFinished.connect(self._commit_edit)
        top.addWidget(self.edit, stretch=1)

        self.pick_btn = QPushButton("选择扩展名 ▾")
        self.pick_btn.setStyleSheet(_BTN)
        self.pick_btn.clicked.connect(self.open_picker)
        top.addWidget(self.pick_btn)

        clear = QPushButton("清空")
        clear.setStyleSheet(_BTN)
        clear.setToolTip("清空本条规则的扩展名（留空 = 不限扩展名）")
        clear.clicked.connect(self.clear_all)
        top.addWidget(clear)
        col.addLayout(top)

        self.tag_wrap = QWidget()
        self.tag_wrap.setStyleSheet("background:transparent;")
        self.tag_layout = QHBoxLayout(self.tag_wrap)
        self.tag_layout.setContentsMargins(0, 0, 0, 0)
        self.tag_layout.setSpacing(3)
        self.tag_layout.addStretch(1)
        self.tag_wrap.setVisible(False)
        col.addWidget(self.tag_wrap)

    # ---------- 对外接口 ----------
    def set_extensions(self, exts: List[str]):
        self._exts = []
        for e in exts or []:
            n = lib.normalize(e)
            if n and n not in self._exts:
                self._exts.append(n)
        self._render()

    def extensions(self) -> List[str]:
        return list(self._exts)

    def text(self) -> str:
        return ", ".join(self._exts)

    def set_text(self, text: str):
        self.set_extensions(lib.split_input(text or ""))

    def clear_all(self):
        if self._exts:
            self._exts = []
            self._render()
            self.changed.emit()

    def note(self, msg: str):
        self._note(msg)

    # ---------- 内部 ----------
    def _render(self):
        for b in self._tags:
            self.tag_layout.removeWidget(b)
            b.deleteLater()
        self._tags = []
        self.edit.blockSignals(True)
        self.edit.clear()
        self.edit.setPlaceholderText(
            "未选扩展名 = 本条规则不限扩展名" if self._exts else PLACEHOLDER)
        self.edit.blockSignals(False)
        for e in self._exts[:_MAX_TAGS]:
            custom = not lib.is_common(e)
            b = QPushButton(f"{e} ×")
            b.setToolTip("点一下移除" + ("（自定义扩展名）" if custom else "（常用扩展名）"))
            b.setStyleSheet(_TAG_CUSTOM if custom else _TAG)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _c, ext=e: self.remove(ext))
            self.tag_layout.insertWidget(self.tag_layout.count() - 1, b)
            self._tags.append(b)
        rest = len(self._exts) - _MAX_TAGS
        if rest > 0:
            more = QPushButton(f"＋{rest} 项…")
            more.setToolTip(f"还有 {rest} 个扩展名未显示，点「选择扩展名」查看或取消")
            more.setStyleSheet(_BTN)
            more.setCursor(Qt.PointingHandCursor)
            more.clicked.connect(self.open_picker)
            self.tag_layout.insertWidget(self.tag_layout.count() - 1, more)
            self._tags.append(more)
        self.tag_wrap.setVisible(bool(self._exts))
        if self._popup is not None:
            self._popup.refresh()

    def _commit_edit(self):
        raw = self.edit.text().strip()
        if not raw:
            return
        added, bad = [], []
        for p in lib.split_input(raw):
            n = lib.normalize(p)
            if lib.is_valid_ext(n):
                if n not in self._exts:
                    self._exts.append(n)
                    added.append(n)
            else:
                bad.append(p)
        self._render()
        if added:
            self.note(f"已加入：{' '.join(added)}")
            self.changed.emit()
        if bad:
            self.note(f"⚠ 无法识别的写法已忽略：{' '.join(bad)}（正确形如 .dwg）")

    def toggle(self, ext: str, on=None):
        e = lib.normalize(ext)
        want = (e not in self._exts) if on is None else on
        if want and e not in self._exts:
            self._exts.append(e)
        elif not want and e in self._exts:
            self._exts.remove(e)
        else:
            return
        self._render()
        self.changed.emit()

    def remove(self, ext: str):
        self.toggle(ext, False)

    def open_picker(self):
        if self._popup is None:
            self._popup = _PickerPopup(self)
        self._popup.refresh()
        b = self.pick_btn
        pos = b.mapToGlobal(b.rect().bottomLeft())
        screen = QApplication.desktop().availableGeometry(b)
        w, h = self._popup.width(), self._popup.height()
        # 别让面板跑到屏幕外：右侧超出就贴右，下方放不下就向上弹
        x = min(pos.x(), screen.right() - w + 1)
        x = max(x, screen.left())
        y = pos.y()
        if y + h > screen.bottom() + 1:
            y = pos.y() - b.height() - h
        y = max(y, screen.top())
        self._popup.move(x, y)
        self._popup.show()
        self._popup.search.setFocus()

    def add_custom_dialog(self):
        text, ok = QInputDialog.getText(
            self, "新增自定义扩展名",
            "输入扩展名，多个用逗号或空格分隔（自动补 . 并转小写）：\n例如：.dwf  .prt  step")
        if not ok:
            return
        good, bad = [], []
        for p in lib.split_input(text):
            n = lib.normalize(p)
            if lib.is_valid_ext(n):
                good.append(n)
            else:
                bad.append(p)
        if bad:
            self.note(f"⚠ 这些写法不合法，已忽略：{' '.join(bad)}")
        if not good:
            return
        lib.add_custom(good)
        for e in good:
            if e not in self._exts:
                self._exts.append(e)
        self._render()
        self.note(f"已新增自定义扩展名：{' '.join(good)}（已存入 自定义扩展名.json）")
        self.changed.emit()
