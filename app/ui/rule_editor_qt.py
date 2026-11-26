# -*- coding: utf-8 -*-
"""
rule_editor_qt.py —— 规则可视化编辑器（PyQt5）
用表格增删改分类规则，不需要手改 JSON。
字段与 core.Rule 完全一致：
    name / extensions / keywords / regex / min_size / max_size / target_subdir
落盘格式与 RuleEngine.from_json_file 兼容：{"rules": [ {...}, ... ]}
"""

import os
import json
from typing import List, Dict, Optional

from PyQt5.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QTableWidget,
    QTableWidgetItem, QHeaderView, QMessageBox, QFileDialog, QPlainTextEdit,
    QAbstractItemView, QApplication
)
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QKeySequence, QBrush, QColor

from app.ui.ext_selector import ExtSelector
from app.core import ext_library as extlib

from app.core.core import RuleEngine, DEFAULT_RULES
from app.ui.base_qt import app_icon

# 规则文件固定放这里，GUI 的「规则管理」可用「从 JSON 载入」读取它
try:
    from app.common.resource_path import data_path as _data_path
except Exception:                                        # pragma: no cover
    _ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

    def _data_path(name: str) -> str:
        return os.path.join(_ROOT, name)

RULES_FILE = _data_path("分类规则.json")

COLUMNS = ["规则名", "扩展名(点选/新增)", "关键词(逗号分隔)", "正则",
           "最小(MB)", "最大(MB)", "目标子目录", "启用", "操作"]

# 新行默认值
BLANK = {"name": "新规则", "extensions": "", "keywords": "", "regex": "",
         "min_size_mb": 0, "max_size_mb": 0, "target_subdir": "", "enabled": True}


def _size_mb(r: dict, key: str) -> int:
    """字节字段优先；老格式/磁盘加载后的 xxx_mb 字段作为兜底，避免显示成 0"""
    if r.get(key):
        return int(r[key]) // (1024 * 1024)
    return int(r.get(key + "_mb") or 0)


def _rule_to_row(r: dict) -> List[str]:
    return [
        str(r.get("name", "")),
        ", ".join(r.get("extensions", []) or []),
        ", ".join(r.get("keywords", []) or []),
        str(r.get("regex") or ""),
        str(_size_mb(r, "min_size")),
        str(_size_mb(r, "max_size")),
        str(r.get("target_subdir") or ""),
    ]


def _to_mb(v) -> float:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return 0.0
    return max(0.0, x)


class RuleEditorDialog(QDialog):
    """规则可视化编辑对话框"""

    def __init__(self, parent=None, initial: Optional[List[dict]] = None):
        super().__init__(parent)
        self.setWindowTitle("规则可视化编辑器")
        self.setWindowIcon(app_icon())
        self.setMinimumSize(940, 560)
        self._dirty = False
        self.rows: List[dict] = []
        if initial is not None:
            self.rows = [dict(r) for r in initial]
        else:
            self.rows = self._load_from_disk()
        self._build_ui()
        self._fill_table()

    # ==================== 数据读写 ====================
    def _load_from_disk(self) -> List[dict]:
        if os.path.exists(RULES_FILE):
            try:
                with open(RULES_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                rules = data.get("rules", data) if isinstance(data, dict) else data
                out = []
                for r in rules:
                    d = dict(r)
                    # 字节 → MB 便于编辑
                    d["min_size_mb"] = (d.pop("min_size", 0) or 0) // (1024 * 1024)
                    d["max_size_mb"] = (d.pop("max_size", 0) or 0) // (1024 * 1024)
                    d.setdefault("enabled", True)
                    out.append(d)
                return out
            except Exception as e:
                QMessageBox.warning(self, "读取失败",
                                    f"规则文件解析失败：{e}\n已改用内置默认规则。")
        return [dict(r) for r in DEFAULT_RULES]

    def collect(self) -> List[dict]:
        """从表格回收规则数据（按表格顺序，即优先级从上到下）"""
        out: List[dict] = []
        for row in range(self.table.rowCount()):
            name = self._text(row, 0)
            if not name:
                continue
            w = self.table.cellWidget(row, 1)
            exts = w.extensions() if isinstance(w, ExtSelector) \
                else [e for e in extlib.split_input(self._text(row, 1))]
            kws = [k.strip() for k in self._text(row, 2).replace("，", ",").split(",") if k.strip()]
            rx = self._text(row, 3)
            mn = _to_mb(self._text(row, 4))
            mx = _to_mb(self._text(row, 5))
            sub = self._text(row, 6) or name
            enabled = True
            w = self.table.cellWidget(row, 7)
            if w is not None:
                enabled = w.isChecked()
            out.append({
                "name": name,
                "extensions": exts,
                "keywords": kws,
                "regex": rx or None,
                "min_size": int(mn * 1024 * 1024) if mn > 0 else None,
                "max_size": int(mx * 1024 * 1024) if mx > 0 else None,
                "target_subdir": sub,
                "enabled": enabled,
            })
        return out

    def save(self, path: str = RULES_FILE) -> bool:
        rules = self.collect()
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"rules": rules}, f, ensure_ascii=False, indent=2)
            self._dirty = False
            self.note(f"✅ 已保存 {len(rules)} 条规则 → {path}")
            return True
        except Exception as e:
            QMessageBox.critical(self, "保存失败", str(e))
            return False

    # ==================== UI ====================
    def note(self, msg: str):
        """往底部日志区追加一行（QPlainTextEdit 用 appendPlainText，不是 append）"""
        try:
            self.log.appendPlainText(str(msg))
        except Exception:
            pass

    def _build_ui(self):
        root = QVBoxLayout(self)

        tip = QLabel("规则自上而下逐条匹配，<b>命中即停</b>，所以把更具体的规则放上面，兜底规则放最后。"
                     "扩展名这一列不用手打：点「选择扩展名」勾选常用项，或在面板里新增自定义扩展名；"
                     "也能直接粘贴一串（逗号/空格分隔，自动补点号转小写）。留空 = 不限扩展名。关键词留空表示不限；大小为 0 表示不限。")
        tip.setWordWrap(True)
        tip.setStyleSheet("color:#555; background:#f4f6f9; padding:8px; border-radius:4px;")
        root.addWidget(tip)

        # 日志控件要最先建好：后面的选择器/按钮构建过程就会往里写提示
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumHeight(110)
        self.log.setStyleSheet("font-family:Consolas,'Microsoft YaHei';font-size:12px;color:#333;")
        root.addWidget(self.log)

        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        # 扩展名列内嵌选择器（可能两行标签），行高要留够，否则控件被裁切
        self.table.verticalHeader().setDefaultSectionSize(46)
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        h.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        h.setSectionResizeMode(2, QHeaderView.Stretch)
        h.setSectionResizeMode(3, QHeaderView.Stretch)
        for c in (4, 5, 6, 7, 8):
            h.setSectionResizeMode(c, QHeaderView.ResizeToContents)
        # 按像素滚动，避免遇到超宽列时横向滚动条只能整列跳动
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.table.itemChanged.connect(self._on_item_changed)
        root.addWidget(self.table, stretch=1)

        # 行操作按钮
        row_btn = QHBoxLayout()
        for text, slot, style in [
            ("＋ 新增规则", self._add_row, "background:#4CAF50;color:white;"),
            ("⧉ 复制选中行", self._dup_row, ""),
            ("↑ 上移", lambda: self._move(-1), ""),
            ("↓ 下移", lambda: self._move(1), ""),
            ("✕ 删除选中行", self._del_rows, "color:#c0392b;"),
        ]:
            b = QPushButton(text)
            b.clicked.connect(slot)
            if style:
                b.setStyleSheet(style)
            row_btn.addWidget(b)
        row_btn.addStretch(1)
        root.addLayout(row_btn)

        # 文件与校验
        file_btn = QHBoxLayout()
        for text, slot in [
            ("📂 从 JSON 载入", self._import_json),
            ("💾 另存为 JSON…", self._export_json),
            ("🔄 恢复内置默认", self._reset_default),
            ("🔍 校验规则", self._validate),
        ]:
            b = QPushButton(text)
            b.clicked.connect(slot)
            file_btn.addWidget(b)
        file_btn.addStretch(1)
        root.addLayout(file_btn)

        self.note(f"规则文件：{RULES_FILE}")
        self.note(f"当前 {len(self.rows)} 条规则。修改后记得点「保存并应用」。")

        bottom = QHBoxLayout()
        bottom.addStretch(1)
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        save = QPushButton("保存并应用")
        save.setStyleSheet("background:#2d7dd2;color:white;font-weight:bold;padding:6px 18px;")
        save.clicked.connect(self._on_save)
        bottom.addWidget(cancel)
        bottom.addWidget(save)
        root.addLayout(bottom)

        self.table.setFocus()

    # ==================== 表格填充 ====================
    def _fill_table(self):
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        for r in self.rows:
            self._append_row(_rule_to_row(r), bool(r.get("enabled", True)))
        self.table.blockSignals(False)
        self._dirty = False

    def _append_row(self, vals: List[str], enabled: bool = True):
        row = self.table.rowCount()
        self.table.insertRow(row)
        for col, v in enumerate(vals):
            item = QTableWidgetItem(v)
            if col in (4, 5):
                item.setToolTip("数字，单位 MB；0 = 不限制")
            if col == 1:
                # 扩展名列：只读文本 + 选择器控件，值以控件为准
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                item.setForeground(QBrush(QColor("#1a4a7a")))
                item.setToolTip("点开选择器勾选扩展名；留空 = 不限扩展名")
            self.table.setItem(row, col, item)
        sel = ExtSelector(self, note_sink=self.note)
        sel.set_extensions(extlib.split_input(vals[1]))
        # 按控件本身定位行号：删过前面的行后，捕获的 row 会失效
        sel.changed.connect(lambda w=sel: self._on_ext_changed_widget(w))
        self.table.setCellWidget(row, 1, sel)
        self._sync_ext_item(row, sel)
        from PyQt5.QtWidgets import QCheckBox
        cb = QCheckBox()
        cb.setChecked(enabled)
        cb.setToolTip("取消勾选则该条规则不参与匹配")
        cb.stateChanged.connect(lambda _s: self._mark_dirty())
        self.table.setCellWidget(row, 7, cb)
        btn = QPushButton("删除")
        btn.setStyleSheet("color:#c0392b;")
        btn.clicked.connect(lambda _c, b=btn: self._del_row_widget(b))
        self.table.setCellWidget(row, 8, btn)

    def _text(self, row: int, col: int) -> str:
        it = self.table.item(row, col)
        return it.text().strip() if it else ""

    def _mark_dirty(self):
        self._dirty = True

    def _find_row_by_widget(self, col: int, widget) -> int:
        for row in range(self.table.rowCount()):
            if self.table.cellWidget(row, col) is widget:
                return row
        return -1

    def _sync_ext_item(self, row: int, w):
        """扩展名列的文本留空，避免长列表把列撑到几千像素；
        真实值以控件为准，完整列表放 tooltip。"""
        it = self.table.item(row, 1)
        if it is not None:
            it.setText("")
            it.setToolTip("已选：" + (w.text() or "未选（不限扩展名）"))

    def _on_ext_changed_widget(self, w):
        """选择器变化 → 同步回单元格，保证显示与 collect 一致"""
        row = self._find_row_by_widget(1, w)
        if row >= 0:
            self._sync_ext_item(row, w)
        self._dirty = True

    def _del_row_widget(self, btn):
        row = self._find_row_by_widget(8, btn)
        if row >= 0:
            self._del_index(row)

    def _on_item_changed(self, _item):
        self._dirty = True

    # ==================== 行操作 ====================
    def _add_row(self):
        self._append_row(_rule_to_row(BLANK), True)
        self.table.scrollToBottom()
        self.table.editItem(self.table.item(self.table.rowCount() - 1, 0))
        self._dirty = True

    def _dup_row(self):
        r = self.table.currentRow()
        if r < 0:
            self.note("⚠ 请先选中一行")
            return
        cur = self.collect()
        vals = _rule_to_row(cur[r])[:7] if r < len(cur) else [self._text(r, c) for c in range(7)]
        vals[0] = vals[0] + "_副本"
        self._append_row(vals, True)
        self.note(f"已复制第 {r + 1} 行")
        self._dirty = True

    def _del_rows(self):
        rows = sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True)
        if not rows:
            self.note("⚠ 请先选中要删除的行（可多选）")
            return
        for r in rows:
            self.table.removeRow(r)
        self.note(f"已删除 {len(rows)} 行")
        self._dirty = True

    def _del_index(self, r: int):
        if r < 0 or r >= self.table.rowCount():
            return
        name = self._text(r, 0) or f"第{r+1}行"
        self.table.removeRow(r)
        self.note(f"已删除规则：{name}")
        self._dirty = True

    def _move(self, delta: int):
        r = self.table.currentRow()
        if r < 0:
            self.note("⚠ 请先选中一行")
            return
        if delta < 0 and r == 0:
            return
        if delta > 0 and r >= self.table.rowCount() - 1:
            return
        # 取出整行内容（含控件状态）
        src = r + delta
        vals = [self._text(r, c) for c in range(7)]
        chk = self.table.cellWidget(r, 7).isChecked()
        sel_r = self.table.cellWidget(r, 1).extensions()
        sel_s = self.table.cellWidget(src, 1).extensions()
        for c in range(7):
            self.table.setItem(r, c, QTableWidgetItem(self._text(src, c)))
        self.table.cellWidget(r, 7).setChecked(self.table.cellWidget(src, 7).isChecked())
        self.table.cellWidget(r, 1).set_extensions(sel_s)
        self._sync_ext_item(r, self.table.cellWidget(r, 1))
        for c in range(7):
            self.table.setItem(src, c, QTableWidgetItem(vals[c]))
        self.table.cellWidget(src, 7).setChecked(chk)
        self.table.cellWidget(src, 1).set_extensions(sel_r)
        self._sync_ext_item(src, self.table.cellWidget(src, 1))
        self.table.setCurrentCell(src, self.table.currentColumn())
        self.note(f"已移动，当前顺序第 {src + 1} 行：{self._text(src, 0)}")
        self._dirty = True

    # ==================== 文件操作 ====================
    def _import_json(self):
        path, _ = QFileDialog.getOpenFileName(self, "载入规则 JSON", RULES_FILE, "JSON (*.json)")
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            rules = data.get("rules", data) if isinstance(data, dict) else data
            if not isinstance(rules, list):
                raise ValueError("顶层必须是规则数组，或 {\"rules\": [...]} 结构")
            self.rows = rules
            self._fill_table()
            self.note(f"📂 已载入 {len(rules)} 条规则（来自 {os.path.basename(path)}），尚未落盘")
        except Exception as e:
            QMessageBox.critical(self, "载入失败", str(e))

    def _export_json(self):
        path, _ = QFileDialog.getSaveFileName(self, "另存规则 JSON", RULES_FILE, "JSON (*.json)")
        if not path:
            return
        self.save(path)

    def _reset_default(self):
        if QMessageBox.question(self, "确认", "恢复为程序内置默认规则？当前编辑内容将丢失。",
                                QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes:
            return
        self.rows = [dict(r) for r in DEFAULT_RULES]
        self._fill_table()
        self.note("已恢复内置默认规则，尚未落盘")

    def _validate(self):
        rules = self.collect()
        problems: List[str] = []
        seen = set()
        for i, r in enumerate(rules, 1):
            if not r["extensions"] and not r["keywords"] and not r["regex"] \
               and r["min_size"] is None and r["max_size"] is None:
                problems.append(f"第{i}条「{r['name']}」：没有任何匹配条件，会吞掉所有文件")
            if r["regex"]:
                import re
                try:
                    re.compile(r["regex"])
                except re.error as e:
                    problems.append(f"第{i}条「{r['name']}」：正则错误 → {e}")
            if r["min_size"] and r["max_size"] and r["min_size"] > r["max_size"]:
                problems.append(f"第{i}条「{r['name']}」：最小大小大于最大大小")
            key = (tuple(r["extensions"]), tuple(r["keywords"]), r["regex"])
            if key in seen:
                problems.append(f"第{i}条「{r['name']}」：与前面的规则条件重复，永远不会命中")
            seen.add(key)
            for e in r["extensions"]:
                if not e.startswith("."):
                    problems.append(f"第{i}条「{r['name']}」：扩展名「{e}」应以 . 开头")
        self.note("—— 规则校验 ——")
        if problems:
            for p in problems:
                self.note("  ⚠ " + p)
            self.note(f"共 {len(problems)} 个问题（不影响保存，建议修正）")
        else:
            self.note(f"  ✅ {len(rules)} 条规则检查通过，无冲突")

    def _on_save(self):
        rules = self.collect()
        if not rules:
            if QMessageBox.question(self, "确认", "规则表为空，确定清空规则文件？",
                                    QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes:
                return
        if self.save(RULES_FILE):
            QMessageBox.information(self, "已保存",
                                    f"已写入 {len(rules)} 条规则：\n{RULES_FILE}\n\n"
                                    f"回到主界面点「规则管理 → 从 JSON 文件载入」即可生效。")
            self.accept()


# 允许单独调试：python -m app.ui.rule_editor_qt
if __name__ == "__main__":
    import sys
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setWindowIcon(app_icon())
    dlg = RuleEditorDialog()
    dlg.exec_()
