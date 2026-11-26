# -*- coding: utf-8 -*-
"""
main_qt.py —— PyQt5 图形界面主程序
改进点：
1. 业务函数通过 @register_func 注册，自动分组生成按钮，新增功能无需改布局
2. 所有参数通过 ask_values 弹窗收集后【传给业务方法】，core 层完全不依赖交互
3. 耗时操作走 BaseWorker 子线程，支持进度条，界面不卡死
4. 增加：试运行预览、日志清空/导出、撤销、规则管理入口
"""

import os
import sys
import json
import inspect
import time
from typing import Optional

from PyQt5.QtWidgets import (
    QListWidget, QListWidgetItem,
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QPushButton, QTextEdit, QGroupBox, QProgressBar,
    QFileDialog, QScrollArea, QGridLayout, QTabWidget, QSplitter,
    QPlainTextEdit, QStyleFactory, QLineEdit, QDialog, QSizePolicy,
    QTreeWidget, QTreeWidgetItem,
)
from PyQt5.QtCore import Qt, pyqtSignal, QTimer
from PyQt5.QtGui import QFont, QTextCursor

from app.core.core import (
    FolderManager, RuleEngine, OpResult,
    CONFLICT_RENAME, CONFLICT_ERROR, CONFLICT_SKIP, DEFAULT_EXTS,
)
from app.ui.base_qt import (
    BaseWorker, msg_box, ask_values, ask_one,
    FUNC_REGISTRY, get_categories, register_func, app_icon,
)
from app.ui.rule_editor_qt import RuleEditorDialog, RULES_FILE as EDITOR_RULES_FILE
from app.core.watcher import DirectoryWatcher, load_rules as load_watch_rules, WATCHDOG_AVAILABLE
from app.common.help_doc import APP_NAME, APP_VERSION


# 功能按钮的紧凑文案；完整名称仍作为 tooltip 和注册键
BUTTON_LABELS = {
    "删除空目录并新建编号目录": "清空并新建编号目录",
    "按文件名数字归入编号目录": "按数字归入编号目录",
    "合并 #号目录到 XX号": "合并 #号目录",
    "⭐ 规则自动分类（支持试运行）": "⭐ 规则自动分类",
    "查看目录结构（树+统计）": "查看目录结构",
    "批量字符串替换重命名": "批量替换重命名",
    "查找重复文件（MD5）": "查找重复文件",
    "按关键词/通配符搜索文件": "关键词搜索文件",
    "故障系统映射（Excel）": "故障系统映射",
}


# ==================== 默认规则模板 ====================
DEFAULT_RULES = [
    {"name": "合同资料", "extensions": [".pdf", ".doc", ".docx"],
     "keywords": ["合同", "协议", "报价", "订单"], "target_subdir": "合同资料"},
    {"name": "图纸CAD", "extensions": [".dwg", ".dxf", ".step", ".stp", ".igs"],
     "keywords": [], "target_subdir": "图纸CAD"},
    {"name": "图片影像", "extensions": [".jpg", ".jpeg", ".png", ".bmp", ".gif"],
     "keywords": [], "target_subdir": "图片影像"},
    {"name": "表格数据", "extensions": [".xls", ".xlsx", ".csv"],
     "keywords": ["台账", "清单", "明细"], "target_subdir": "表格数据"},
    {"name": "压缩包安装包", "extensions": [".zip", ".rar", ".7z", ".exe", ".msi"],
     "keywords": [], "target_subdir": "压缩包安装包"},
]


class FolderManagerQT(QMainWindow):
    # 后台线程不能直接改 Qt 控件，统一经这个信号排队到 GUI 线程
    log_signal = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self.setWindowTitle("文件夹管理工具 · v2.4")
        self.setWindowIcon(app_icon())
        self.resize(1100, 760)
        self.setMinimumSize(860, 620)
        self.target_dir = ""
        self.fm: Optional[FolderManager] = None
        self.rule_engine = RuleEngine.from_dicts(DEFAULT_RULES)
        self.watcher = DirectoryWatcher(fm=None, engine=self.rule_engine, log=self.queue_log)
        self.init_ui()
        self.log_signal.connect(self.print_log)
        self.refresh_func_buttons()
        # 若磁盘上已有规则文件，直接沿用（编辑器与监控共用同一份）
        if os.path.exists(EDITOR_RULES_FILE):
            try:
                self.rule_engine = load_watch_rules(EDITOR_RULES_FILE)
                self.watcher.engine = self.rule_engine
                self.print_log(f"✅ 已载入规则文件：{EDITOR_RULES_FILE}（{len(self.rule_engine.rules)} 条）")
            except Exception as e:
                self.print_log(f"⚠ 规则文件载入失败，使用内置默认：{e}")
        if not WATCHDOG_AVAILABLE:
            self.print_log("⚠ 未安装 watchdog，实时监控不可用。安装命令：pip install watchdog")

    # ==================== UI 构建 ====================
    def init_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)

        # ---------- 顶部目录栏 ----------
        top = QGroupBox("工作目录")
        top_layout = QHBoxLayout(top)
        self.dir_label = QLabel("未选择（请先选择目录以解锁功能）")
        self.dir_label.setStyleSheet("color:#888;")
        select_btn = QPushButton("📂 选择目录")
        select_btn.clicked.connect(self.select_directory)
        rule_btn = QPushButton("⚙ 规则管理")
        rule_btn.clicked.connect(self.manage_rules)
        conflict_btn = QPushButton("冲突策略")
        conflict_btn.clicked.connect(self.choose_conflict)
        editor_btn = QPushButton("✎ 规则可视化编辑")
        editor_btn.clicked.connect(self.open_rule_editor)
        help_btn = QPushButton("📖 使用说明")
        help_btn.clicked.connect(self.open_help)
        top_layout.addWidget(self.dir_label, stretch=1)
        top_layout.addWidget(select_btn)
        top_layout.addWidget(editor_btn)
        top_layout.addWidget(rule_btn)
        top_layout.addWidget(conflict_btn)
        top_layout.addWidget(help_btn)
        root.addWidget(top)

        # ---------- 实时监控条 ----------
        watch_box = QGroupBox("实时监控（新文件落盘自动归档）")
        watch_layout = QHBoxLayout(watch_box)
        self.watch_label = QLabel("监控：未启动")
        self.watch_label.setStyleSheet("color:#888;")
        start_btn = QPushButton("▶ 启动监控")
        start_btn.setStyleSheet("background:#2d7dd2;color:white;")
        start_btn.clicked.connect(self.start_watch)
        stop_btn = QPushButton("■ 停止监控")
        stop_btn.clicked.connect(self.stop_watch)
        scan_btn = QPushButton("立即扫描一次")
        scan_btn.clicked.connect(self.scan_once)
        watch_layout.addWidget(self.watch_label, stretch=1)
        watch_layout.addWidget(start_btn)
        watch_layout.addWidget(scan_btn)
        watch_layout.addWidget(stop_btn)
        root.addWidget(watch_box)

        # ---------- 中部：功能按钮 + 日志 ----------
        splitter = QSplitter(Qt.Horizontal)
        splitter.setChildrenCollapsible(False)
        splitter.setHandleWidth(6)
        self.splitter = splitter

        # 左侧功能按钮（滚动）
        left_box = QGroupBox("功能菜单")
        left_box.setMinimumWidth(400)
        self.func_area = QScrollArea()
        self.func_area.setWidgetResizable(True)
        self.func_area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.func_container = QWidget()
        self.func_grid = QGridLayout(self.func_container)
        self.func_grid.setHorizontalSpacing(6)
        self.func_grid.setVerticalSpacing(6)
        self.func_grid.setColumnStretch(0, 1)
        self.func_grid.setColumnStretch(1, 1)
        self.func_area.setWidget(self.func_container)
        lv = QVBoxLayout(left_box)
        lv.addWidget(self.func_area)
        splitter.addWidget(left_box)

        # 右侧日志
        right_box = QGroupBox("操作日志")
        right_box.setMinimumWidth(360)
        self.log_view = QTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setStyleSheet("font-family:Consolas,'Microsoft YaHei';font-size:12px;")
        log_btn_row = QHBoxLayout()
        clear_btn = QPushButton("清空日志")
        clear_btn.clicked.connect(lambda: self.log_view.clear())
        export_btn = QPushButton("导出日志")
        export_btn.clicked.connect(self.export_log)
        undo_btn = QPushButton("↩ 撤销上一步")
        undo_btn.clicked.connect(self.undo_last)
        log_btn_row.addWidget(clear_btn)
        log_btn_row.addWidget(export_btn)
        log_btn_row.addWidget(undo_btn)
        log_btn_row.addStretch(1)
        rv = QVBoxLayout(right_box)
        rv.addWidget(self.log_view, stretch=1)
        rv.addLayout(log_btn_row)
        splitter.addWidget(right_box)
        # 默认左 43% / 右 57%；窗口变大时新增空间主要给日志区
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 2)
        splitter.setSizes([470, 630])
        root.addWidget(splitter, stretch=1)

        # ---------- 进度条 ----------
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setFormat("%p%")
        root.addWidget(self.progress)

        self.statusBar().showMessage("就绪 · 请先选择工作目录")

    def refresh_func_buttons(self):
        """读取注册表，按分类自动排布按钮"""
        # 清空
        while self.func_grid.count():
            item = self.func_grid.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        cats = get_categories()
        row = 0
        for cat, names in cats.items():
            lbl = QLabel(f"【{cat}】")
            lbl.setStyleSheet("font-weight:bold;color:#3366cc;margin-top:6px;")
            self.func_grid.addWidget(lbl, row, 0, 1, 2)
            row += 1
            col = 0
            for name in names:
                btn = QPushButton(BUTTON_LABELS.get(name, name))
                btn.setEnabled(self.fm is not None)
                btn.setMinimumHeight(34)
                btn.setMinimumWidth(120)
                btn.setToolTip(name)
                btn.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
                # 注册表存的是 (函数, 分类)，这里只把函数交给 run_task
                btn.clicked.connect(
                    lambda checked, f=FUNC_REGISTRY[name][0], n=name: self.run_task(f, n))
                self.func_grid.addWidget(btn, row, col)
                col += 1
                if col >= 2:
                    col = 0
                    row += 1
            if col != 0:
                row += 1
        self._func_buttons = [self.func_grid.itemAt(i).widget()
                              for i in range(self.func_grid.count())
                              if isinstance(self.func_grid.itemAt(i).widget(), QPushButton)]

    # ==================== 目录 / 规则 ====================
    def select_directory(self):
        path = QFileDialog.getExistingDirectory(self, "选择工作目录")
        if not path:
            return
        # 换目录前先停掉旧目录的监控，否则后台仍在旧目录搬文件
        if self.watcher.running:
            self.print_log("[监控] " + self.watcher.stop())
            self.watch_label.setText("监控：未启动")
            self.watch_label.setStyleSheet("color:#888;")
            self.watcher.fm = None
        self.target_dir = path
        self.dir_label.setText(path)
        self.dir_label.setStyleSheet("color:#222;font-weight:bold;")
        # 每次换目录重建 FM，日志落盘到目录下
        from app.core.core import Logger
        logger = Logger(log_dir=os.path.join(path, ".fm_logs"))
        logger.sink = self.queue_log
        self.fm = FolderManager(path, conflict=CONFLICT_RENAME, logger=logger)
        self.print_log(f"✅ 已加载工作目录：{path}")
        self.print_log(f"   冲突策略：自动改名（rename）｜快照文件：{os.path.join(path, '.fm_snapshots.json')}")
        self.refresh_func_buttons()
        self.statusBar().showMessage(f"已就绪：{path}")

    def choose_conflict(self):
        r = ask_values(self, "冲突策略", [{
            "key": "mode", "label": "遇到同名文件如何处理：", "type": "combo",
            "options": ["自动改名(rename)", "报错中断(error)", "跳过(skip)"],
            "default": "自动改名(rename)"
        }])
        if not r:
            return
        mapping = {"自动改名(rename)": CONFLICT_RENAME,
                   "报错中断(error)": CONFLICT_ERROR,
                   "跳过(skip)": CONFLICT_SKIP}
        if self.fm:
            self.fm.conflict = mapping[r["mode"]]
            self.print_log(f"冲突策略已切换为：{r['mode']}")

    def manage_rules(self):
        """规则管理：查看 / 重置默认 / 从 JSON 载入 / 导出当前"""
        r = ask_values(self, "规则管理", [
            {"key": "act", "label": "操作", "type": "combo",
             "options": ["查看当前规则", "恢复默认规则", "从 JSON 文件载入", "导出当前规则为 JSON"],
             "default": "查看当前规则"},
            {"key": "path", "label": "JSON 文件路径（载入/导出时填写）", "default": ""}
        ])
        if not r:
            return
        act, path = r["act"], r["path"]
        if act == "查看当前规则":
            self.print_log("==== 当前分类规则 ====")
            for i, rule in enumerate(self.rule_engine.rules, 1):
                self.print_log(f"{i}. {rule.name} → {rule.target_subdir}/  "
                               f"扩展名={rule.extensions} 关键词={rule.keywords} "
                               f"正则={rule.regex} 大小={rule.min_size}~{rule.max_size}")
        elif act == "恢复默认规则":
            self.rule_engine = RuleEngine.from_dicts(DEFAULT_RULES)
            self.print_log("已恢复默认规则")
        elif act == "从 JSON 文件载入":
            if not path or not os.path.isfile(path):
                msg_box(self, "提示", "文件不存在", "warn")
                return
            try:
                self.rule_engine = RuleEngine.from_json_file(path)
                self.print_log(f"✅ 已载入 {len(self.rule_engine.rules)} 条规则")
            except Exception as e:
                msg_box(self, "错误", f"载入失败：{e}", "error")
        else:
            if not path:
                path = os.path.join(self.target_dir or os.getcwd(), "分类规则.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"rules": self.rule_engine.to_dicts()}, f, ensure_ascii=False, indent=2)
            self.print_log(f"规则已导出：{path}")

    # ==================== 规则可视化编辑器 ====================
    # ---------------- 内置帮助文档 ----------------
    def open_help(self):
        """打开内置使用说明窗口：左侧目录跳转，右侧正文，可导出 HTML / Markdown"""
        from app.common.help_doc import DOC_MD, export_html, export_markdown, default_export_path

        if getattr(self, '_help_dlg', None) is not None:
            self._help_dlg.raise_()
            self._help_dlg.activateWindow()
            return
        dlg = QDialog(self)
        self._help_dlg = dlg
        dlg.setWindowTitle(f"📖 {APP_NAME} {APP_VERSION} 使用说明")
        dlg.setWindowIcon(app_icon())
        dlg.resize(960, 700)

        root = QVBoxLayout(dlg)

        bar = QHBoxLayout()
        filter_edit = QLineEdit()
        filter_edit.setPlaceholderText("🔍 输入关键词过滤（如：正则、监控、撤销）")
        bar.addWidget(filter_edit, stretch=1)
        btn_html = QPushButton("导出 HTML")
        btn_md = QPushButton("导出 Markdown")
        btn_close = QPushButton("关闭")
        bar.addWidget(btn_html)
        bar.addWidget(btn_md)
        bar.addWidget(btn_close)
        root.addLayout(bar)

        splitter = QSplitter(Qt.Horizontal)

        toc = QListWidget()
        toc.setFixedWidth(190)
        sections = []          # [(标题, 起始行号)]
        for i, line in enumerate(DOC_MD.split("\n")):
            if line.startswith("## "):
                sections.append((line[3:], i))
        for title, _ in sections:
            toc.addItem(QListWidgetItem(title))
        splitter.addWidget(toc)

        view = QPlainTextEdit()
        view.setReadOnly(True)
        view.setLineWrapMode(QPlainTextEdit.NoWrap)
        view.setFont(QFont("Consolas", 10))
        view.setPlainText(DOC_MD)
        splitter.addWidget(view)
        splitter.setStretchFactor(1, 1)
        root.addWidget(splitter, stretch=1)

        def goto(item):
            idx = sections[toc.row(item)][1]
            cur = view.textCursor()
            cur.setPosition(0)
            cur.movePosition(QTextCursor.Down, QTextCursor.MoveAnchor, idx)
            view.setTextCursor(cur)
            view.centerCursor()

        toc.itemClicked.connect(goto)

        def do_filter():
            kw = filter_edit.text().strip().lower()
            if not kw:
                view.setPlainText(DOC_MD)
                return
            lines = DOC_MD.split("\n")
            hits = [i for i, l in enumerate(lines) if kw in l.lower()]
            if not hits:
                view.setPlainText("未找到包含该关键词的段落。")
                return
            out = [f"找到 {len(hits)} 处匹配「{filter_edit.text().strip()}」：", ""]
            for i in hits:
                out.append(f"─── 第 {i + 1} 行 ───")
                out.extend(lines[max(0, i - 2):i + 3])
                out.append("")
            view.setPlainText("\n".join(out))

        filter_edit.returnPressed.connect(do_filter)
        filter_edit.textChanged.connect(lambda t: (not t.strip()) and view.setPlainText(DOC_MD))

        def do_export(kind):
            if kind == "html":
                path, _ = QFileDialog.getSaveFileName(
                    dlg, "导出 HTML", default_export_path("html"), "HTML 网页 (*.html)")
                if not path:
                    return
                export_html(path)
            else:
                path, _ = QFileDialog.getSaveFileName(
                    dlg, "导出 Markdown", default_export_path("md"), "Markdown (*.md)")
                if not path:
                    return
                export_markdown(path)
            self.print_log(f"✅ 帮助文档已导出：{path}")
            msg_box(self, "导出成功", f"已保存到：\n{path}", "info")

        btn_html.clicked.connect(lambda: do_export("html"))
        btn_md.clicked.connect(lambda: do_export("md"))
        btn_close.clicked.connect(dlg.accept)

        dlg.exec_()
        self._help_dlg = None

    def open_rule_editor(self):
        dlg = RuleEditorDialog(self, initial=self.rule_engine.to_dicts())
        if dlg.exec_() != QDialog.Accepted:
            return
        # 编辑器保存后重新载入，GUI 分类与监控同时生效
        try:
            self.rule_engine = load_watch_rules(EDITOR_RULES_FILE)
            self.watcher.engine = self.rule_engine
            self.print_log(f"✅ 规则已更新：{len(self.rule_engine.rules)} 条 → " +
                           "、".join(r.name for r in self.rule_engine.rules))
            if self.watcher.running:
                self.print_log("   监控正在运行，新规则已对后续文件生效")
        except Exception as e:
            msg_box(self, "错误", f"规则重新载入失败：{e}", "error")

    # ==================== 实时监控 ====================
    def _watch_dirs_from_input(self):
        r = ask_values(self, "实时监控设置", [
            {"key": "dirs", "label": "监控目录（多个用英文逗号分隔）", "type": "text",
             "default": self.target_dir or "", "hint": "留空=使用当前工作目录"},
            {"key": "mode", "label": "运行模式", "type": "combo",
             "options": ["试运行（只打印计划，不动文件）", "正式移动"],
             "default": "试运行（只打印计划，不动文件）"},
            {"key": "date", "label": "再按 年-月 建子层", "type": "check",
             "default": True, "check_text": "归档/分类/2026-11/"},
        ])
        if not r:
            return None
        raw = r["dirs"].replace("，", ",")
        dirs = [d.strip().strip('"') for d in raw.split(",") if d.strip()]
        if not dirs:
            dirs = [self.target_dir]
        bad = [d for d in dirs if not os.path.isdir(d)]
        if bad:
            msg_box(self, "提示", "以下目录不存在：\n" + "\n".join(bad), "warn")
            return None
        return dirs, r["mode"].startswith("试运行"), bool(r["date"])

    def start_watch(self):
        if not WATCHDOG_AVAILABLE:
            msg_box(self, "提示", "未安装 watchdog。请执行：pip install watchdog", "warn")
            return
        if not os.path.exists(EDITOR_RULES_FILE):
            msg_box(self, "提示",
                    "还没有规则文件：\n" + EDITOR_RULES_FILE +
                    "\n\n请先点「✎ 规则可视化编辑」配置并保存规则。", "warn")
            return
        cfg = self._watch_dirs_from_input()
        if not cfg:
            return
        dirs, dry, date = cfg
        self.watcher.engine = self.rule_engine
        self.watcher.fm = self.fm          # 有 fm 才能记快照、支持撤销
        ok, msg = self.watcher.start(dirs, dry_run=dry, date_subdir=date, scan_existing=True)
        self.watch_label.setText("监控：" + ("运行中 · " + ("试运行" if dry else "正式移动")) if ok else "监控：启动失败")
        self.watch_label.setStyleSheet("color:" + ("#1a7f37" if ok else "#c0392b") + ";font-weight:bold;")
        self.print_log("[监控] " + msg)
        if ok:
            self.statusBar().showMessage("实时监控运行中（关闭程序前请先停止监控）")

    def stop_watch(self):
        msg = self.watcher.stop()
        self.print_log("[监控] " + msg)
        self.watch_label.setText("监控：未启动")
        self.watch_label.setStyleSheet("color:#888;")
        self.statusBar().showMessage("实时监控已停止")

    def scan_once(self):
        if not self.fm:
            msg_box(self, "提示", "请先选择工作目录，再执行立即扫描。", "warn")
            return
        self.watcher.engine = self.rule_engine
        self.watcher.fm = self.fm
        if not self.watcher.running:
            self.watcher.dry_run = False    # 未启动监控时按“真正归档”处理
        dirs = self.watcher.watched_dirs or [self.target_dir]
        self.print_log(f"[监控] 立即扫描 {len(dirs)} 个目录 …")
        n = self.watcher.scan_now(dirs)
        self.print_log(f"[监控] 扫描结束，本次处理 {n} 个文件")

    # ==================== 执行任务 ====================
    def run_task(self, task_func, name: str):
        if not self.fm:
            msg_box(self, "警告", "请先选择工作目录", "warn")
            return
        running = getattr(self, "_worker", None)
        if running is not None and running.isRunning():
            msg_box(self, "提示", "上一个任务还在执行，请稍候再试。", "warn")
            return
        self.log_view.append(f"\n===== 开始执行：{name} =====")
        self.statusBar().showMessage(f"执行中：{name} …")
        self.progress.setValue(0)
        worker = BaseWorker(task_func, self.fm, ui=self)
        # 只有任务函数声明了 progress 参数才注入，避免 TypeError
        if "progress" in inspect.signature(task_func).parameters:
            worker.kwargs["progress"] = (
                lambda cur, total, msg="": worker.progress_signal.emit(int(cur), int(total), str(msg))
            )
        worker.msg_signal.connect(self.print_log)
        worker.progress_signal.connect(self.on_progress)
        worker.finish_signal.connect(lambda ok: self.on_finish(ok, name, worker))
        worker.start()
        self._worker = worker  # 防止被 GC

    def on_progress(self, cur: int, total: int, msg: str):
        if total > 0:
            self.progress.setValue(int(cur * 100 / total))
        if msg:
            self.print_log(f"  · {msg}")

    def on_finish(self, success: bool, name: str, worker: BaseWorker):
        res = worker.result if success else None
        ok = res.success if isinstance(res, OpResult) else success
        self.progress.setValue(100 if ok else self.progress.value())
        if res is not None:
            if isinstance(res, OpResult):
                for d in res.details[:200]:
                    self.print_log("    " + d)
                if len(res.details) > 200:
                    self.print_log(f"    …（其余 {len(res.details)-200} 条略，详见日志文件）")
                for e in res.errors:
                    self.print_log(f"    ❌ {e}")
                self.print_log(f"📋 {res.message}")
            else:
                self.print_log(str(res))
        self.statusBar().showMessage(f"{'✅ 完成' if ok else '❌ 失败'}：{name}")
        if ok and name == "查看目录结构（树+统计）" and isinstance(res, OpResult):
            self.offer_directory_tree_export(res.message)
        if ok and name == "删除重复文件" and isinstance(res, OpResult):
            duplicate_map = getattr(res, "duplicate_map", None)
            if not duplicate_map:
                return
            selected = self.select_duplicate_files(
                duplicate_map, getattr(res, "duplicate_wasted", 0)
            )
            if not selected:
                return
            self._duplicate_delete_paths = selected
            QTimer.singleShot(
                0,
                lambda: self.run_task(task_delete_duplicate_confirmed, "删除重复文件（执行）"),
            )

    def select_duplicate_files(self, duplicate_map, wasted: int):
        """展示重复文件并允许一键删除全部副本或逐项选择删除"""
        dlg = QDialog(self)
        dlg.setWindowTitle("选择要删除的重复文件")
        dlg.setWindowIcon(app_icon())
        dlg.resize(900, 600)
        layout = QVBoxLayout(dlg)

        duplicate_count = sum(max(0, len(paths) - 1) for paths in duplicate_map.values())
        tip = QLabel(
            f"共发现 {len(duplicate_map)} 组重复文件，{duplicate_count} 个可删除副本，"
            f"预计释放 {wasted / 1024 / 1024:.1f} MB。每组首个文件作为保留项。"
            "\n副本默认全部勾选；可取消勾选后逐项删除。"
        )
        tip.setWordWrap(True)
        layout.addWidget(tip)

        tree = QTreeWidget()
        tree.setHeaderLabels(["重复文件（完整路径）"])
        layout.addWidget(tree, stretch=1)
        for index, paths in enumerate(duplicate_map.values(), 1):
            ordered = sorted(paths, key=str.lower)
            if len(ordered) < 2:
                continue
            group = QTreeWidgetItem(
                tree, [f"第 {index} 组 · 保留：{ordered[0]}"]
            )
            group.setExpanded(True)
            for path in ordered[1:]:
                item = QTreeWidgetItem(group, [path])
                item.setData(0, Qt.UserRole, path)
                item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
                item.setCheckState(0, Qt.Checked)
        tree.header().setStretchLastSection(True)

        buttons = QHBoxLayout()
        select_all = QPushButton("全选")
        deselect_all = QPushButton("取消全选")
        buttons.addStretch(1)
        delete_all = QPushButton("一键删除全部副本")
        delete_selected = QPushButton("删除选中项")
        cancel = QPushButton("取消")
        delete_all.setDefault(True)
        buttons.addWidget(select_all)
        buttons.addWidget(deselect_all)
        buttons.addWidget(delete_all)
        buttons.addWidget(delete_selected)
        buttons.addWidget(cancel)
        layout.addLayout(buttons)

        result = {"paths": []}

        def set_all_checked(checked):
            state = Qt.Checked if checked else Qt.Unchecked
            for i in range(tree.topLevelItemCount()):
                group = tree.topLevelItem(i)
                for j in range(group.childCount()):
                    group.child(j).setCheckState(0, state)

        def finish_delete(paths, label):
            if not paths:
                msg_box(dlg, "没有选择文件", "请至少勾选一个要删除的副本。", "warn")
                return
            if not msg_box(
                dlg, "确认删除",
                f"将{label} {len(paths)} 个重复文件。删除不可撤销，是否继续？",
                "confirm",
            ):
                return
            result["paths"] = paths
            dlg.accept()

        def delete_all_selected():
            paths = [
                tree.topLevelItem(i).child(j).data(0, Qt.UserRole)
                for i in range(tree.topLevelItemCount())
                for j in range(tree.topLevelItem(i).childCount())
            ]
            finish_delete(paths, "一键删除")

        def delete_checked():
            paths = [
                tree.topLevelItem(i).child(j).data(0, Qt.UserRole)
                for i in range(tree.topLevelItemCount())
                for j in range(tree.topLevelItem(i).childCount())
                if tree.topLevelItem(i).child(j).checkState(0) == Qt.Checked
            ]
            finish_delete(paths, "删除选中的")

        select_all.clicked.connect(lambda: set_all_checked(True))
        deselect_all.clicked.connect(lambda: set_all_checked(False))
        delete_all.clicked.connect(delete_all_selected)
        delete_selected.clicked.connect(delete_checked)
        cancel.clicked.connect(dlg.reject)
        if dlg.exec_() != QDialog.Accepted:
            return []
        return result["paths"]

    def offer_directory_tree_export(self, text: str):
        """目录结构查看完成后，再询问并通过保存框选择导出位置"""
        if not msg_box(self, "导出目录结构", "是否将刚才查看的目录结构导出为 TXT 文件？", "confirm"):
            return
        default_name = f"目录结构_{time.strftime('%Y%m%d_%H%M%S')}.txt"
        default_path = os.path.join(self.target_dir or os.getcwd(), default_name)
        path, _ = QFileDialog.getSaveFileName(
            self, "导出目录结构", default_path, "Text (*.txt)"
        )
        if not path:
            return
        if not path.lower().endswith(".txt"):
            path += ".txt"
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
            self.print_log(f"✅ 目录结构已导出：{path}")
            msg_box(self, "导出成功", f"目录结构已保存到：\n{path}", "info")
        except Exception as e:
            msg_box(self, "导出失败", f"{type(e).__name__}: {e}", "error")

    def closeEvent(self, event):
        """关窗前先停监控、等工作线程收尾，避免后台还在搬文件"""
        try:
            if self.watcher and self.watcher.running:
                self.print_log("[监控] " + self.watcher.stop())
        except Exception:
            pass
        worker = getattr(self, "_worker", None)
        if worker is not None and worker.isRunning():
            worker.wait(5000)
        event.accept()

    def queue_log(self, msg: str):
        """线程安全地写日志：后台线程调用它，由信号排队到 GUI 线程"""
        try:
            self.log_signal.emit(str(msg))
        except Exception:
            pass

    def print_log(self, msg: str):
        self.log_view.append(str(msg))
        self.log_view.ensureCursorVisible()

    def export_log(self):
        path, _ = QFileDialog.getSaveFileName(self, "导出日志", "操作日志.txt", "Text (*.txt)")
        if not path:
            return
        with open(path, "w", encoding="utf-8") as f:
            f.write(self.log_view.toPlainText())
        msg_box(self, "提示", f"日志已导出：{path}", "info")

    def undo_last(self):
        if not self.fm:
            return
        if not msg_box(self, "确认", "撤销最近一次可撤销的操作？", "confirm"):
            return
        res = self.fm.undo_last()
        self.print_log(("✅ " if res.success else "❌ ") + res.message)


# ==================== 功能注册区 ====================
# 约定：每个注册函数签名 (fm, ui) -> OpResult | str
# ui 参数由 run_task 自动注入，业务方可以完全忽略

@register_func("删除空文件夹", "目录清理")
def task_remove_empty(fm: FolderManager, ui=None) -> OpResult:
    return fm.remove_empty_folders()


@register_func("创建编号文件夹", "目录创建")
def task_create(fm: FolderManager, ui=None) -> OpResult:
    r = ask_values(ui, "创建编号文件夹", [
        {"key": "fmt", "label": "命名格式（必须含 {} 占位符）", "type": "combo",
         "options": ["{:02d}号", "{:02d}#", "图纸{}批次", "自定义…"], "default": "{:02d}号"},
        {"key": "custom", "label": "自定义格式（选“自定义…”时生效）", "default": ""},
        {"key": "count", "label": "创建数量", "default": "10"},
        {"key": "start", "label": "起始编号", "default": "1"},
    ])
    if not r:
        return OpResult(message="已取消")
    fmt = r["custom"] if r["fmt"] == "自定义…" else r["fmt"]
    try:
        count = int(r["count"]); start = int(r["start"])
    except ValueError:
        return OpResult(success=False, message="数量/起始编号必须是整数")
    return fm.create_folders(fmt, count, start)


@register_func("删除空目录并新建编号目录", "目录创建")
def task_remove_create(fm: FolderManager, ui=None) -> OpResult:
    r = ask_values(ui, "清理并新建", [
        {"key": "fmt", "label": "命名格式（含{}）", "default": "{:02d}号"},
        {"key": "count", "label": "创建数量", "default": "10"},
        {"key": "start", "label": "起始编号", "default": "1"},
    ])
    if not r:
        return OpResult(message="已取消")
    return fm.remove_and_create(r["fmt"], int(r["count"] or 0), int(r["start"] or 1))


@register_func("按文件名数字归入编号目录", "自动归类")
def task_move_by_number(fm: FolderManager, ui=None) -> OpResult:
    r = ask_values(ui, "按数字归类", [
        {"key": "exts", "label": "后缀过滤（逗号分隔，留空=默认 PDF/Word/图片）",
         "default": ",".join(DEFAULT_EXTS)},
    ])
    if not r:
        return OpResult(message="已取消")
    exts = [e.strip() for e in r["exts"].split(",") if e.strip()] or None
    return fm.move_files_by_number(exts)


@register_func("合并 #号目录到 XX号", "自动归类")
def task_merge_hash(fm: FolderManager, ui=None) -> OpResult:
    return fm.merge_hash_folders()


@register_func("⭐ 规则自动分类（支持试运行）", "自动归类")
def task_classify(fm: FolderManager, ui=None, progress=None) -> OpResult:
    r = ask_values(ui, "规则自动分类", [
        {"key": "dst", "label": "归档根目录（留空 = 工作目录下“归档”）", "default": ""},
        {"key": "date", "label": "是否按 修改年月 再建子层", "type": "check",
         "check_text": "按 年-月 分子目录", "default": False},
        {"key": "dry", "label": "试运行（只预览不真正移动）", "type": "check",
         "check_text": "先试运行预览", "default": True},
    ])
    if not r:
        return OpResult(message="已取消")
    dst = r["dst"] or None
    if dst and not os.path.isabs(dst):
        dst = os.path.join(fm.target_dir, dst)
    return fm.classify_by_rules(
        ui.rule_engine, dst_root=dst,
        date_subdir=bool(r["date"]),
        dry_run=bool(r["dry"]),
        progress=progress,
    )


@register_func("查看目录结构（树+统计）", "查看分析")
def task_tree(fm: FolderManager, ui=None) -> OpResult:
    r = ask_values(ui, "目录结构", [
        {"key": "depth", "label": "展示层级（1~10）", "default": "3"},
    ])
    if not r:
        return OpResult(message="已取消")
    try:
        depth = max(1, min(10, int(r["depth"] or 3)))
    except ValueError:
        depth = 3
    lines, _stats = fm.directory_tree(max_depth=depth)
    return OpResult(message="\n".join(lines), count=_stats.get("total_files", 0))


@register_func("复制文件（按后缀）", "批量操作")
def task_copy(fm: FolderManager, ui=None) -> OpResult:
    r = ask_values(ui, "批量复制", [
        {"key": "exts", "label": "后缀（逗号分隔，留空=默认）", "default": ",".join(DEFAULT_EXTS)},
        {"key": "dst", "label": "目标目录（不存在自动创建）", "type": "dir", "default": ""},
    ])
    if not r:
        return OpResult(message="已取消")
    if not r["dst"]:
        return OpResult(success=False, message="请填写目标目录")
    exts = [e.strip() for e in r["exts"].split(",") if e.strip()] or None
    return fm.copy_files(exts, r["dst"])


@register_func("重命名单个文件", "批量操作")
def task_rename_one(fm: FolderManager, ui=None) -> OpResult:
    r = ask_values(ui, "单文件重命名", [
        {"key": "old", "label": "原文件名（含后缀）", "default": ""},
        {"key": "new", "label": "新文件名（含后缀）", "default": ""},
    ])
    if not r:
        return OpResult(message="已取消")
    return fm.rename_single(r["old"], r["new"])


@register_func("批量序号重命名", "批量操作")
def task_batch_serial(fm: FolderManager, ui=None) -> OpResult:
    r = ask_values(ui, "批量序号重命名", [
        {"key": "prefix", "label": "前缀", "default": "IMG_"},
        {"key": "start", "label": "起始序号", "default": "1"},
        {"key": "pad", "label": "补零位数（0=不补）", "default": "3"},
        {"key": "exts", "label": "后缀过滤（逗号，留空=全部）", "default": ""},
    ])
    if not r:
        return OpResult(message="已取消")
    exts = [e.strip() for e in r["exts"].split(",") if e.strip()] or None
    return fm.batch_rename_serial(
        r["prefix"], int(r["start"] or 1), exts, zero_pad=int(r["pad"] or 0)
    )


@register_func("批量字符串替换重命名", "批量操作")
def task_batch_replace(fm: FolderManager, ui=None) -> OpResult:
    r = ask_values(ui, "字符串替换重命名", [
        {"key": "old", "label": "被替换的文字", "default": ""},
        {"key": "new", "label": "替换为", "default": ""},
        {"key": "exts", "label": "后缀过滤（逗号，留空=全部）", "default": ""},
    ])
    if not r:
        return OpResult(message="已取消")
    exts = [e.strip() for e in r["exts"].split(",") if e.strip()] or None
    return fm.batch_rename_replace(r["old"], r["new"], exts)


@register_func("查找重复文件（MD5）", "查看分析")
def task_dup(fm: FolderManager, ui=None, progress=None) -> OpResult:
    dup_map, wasted = fm.find_duplicates()
    res = OpResult(count=len(dup_map))
    if not dup_map:
        return OpResult(message="✅ 未发现重复文件")
    res.add_detail(f"共发现 {len(dup_map)} 组重复，冗余占用约 {wasted / 1024 / 1024:.1f} MB\n")
    for i, (h, paths) in enumerate(sorted(dup_map.items(), key=lambda x: -len(x[1]))[:50], 1):
        res.add_detail(f"【组{i}】{os.path.basename(paths[0])} × {len(paths)} 份")
        for p in paths:
            res.add_detail(f"     {p}")
    res.message = f"发现 {len(dup_map)} 组重复文件（重复内容 {wasted/1024/1024:.1f} MB）"
    return res


@register_func("删除重复文件", "查看分析")
def task_delete_duplicates(fm: FolderManager, ui=None) -> OpResult:
    dup_map, wasted = fm.find_duplicates()
    if not dup_map:
        return OpResult(message="✅ 未发现重复文件，无需删除")
    res = OpResult(count=len(dup_map), message=f"重复文件扫描完成：发现 {len(dup_map)} 组")
    res.duplicate_map = dup_map
    res.duplicate_wasted = wasted
    return res


def task_delete_duplicate_confirmed(fm: FolderManager, ui=None) -> OpResult:
    paths = getattr(ui, "_duplicate_delete_paths", None)
    if not paths:
        return OpResult(success=False, message="重复文件列表已失效，请重新扫描")
    return fm.delete_duplicate_files(files_to_delete=paths)


@register_func("按关键词/通配符搜索文件", "查看分析")
def task_search(fm: FolderManager, ui=None) -> OpResult:
    r = ask_values(ui, "文件搜索", [
        {"key": "kw", "label": "关键词（模糊包含）", "default": ""},
        {"key": "pat", "label": "通配符（如 *.pdf、2025*）", "default": ""},
        {"key": "exts", "label": "后缀过滤（逗号，留空=全部）", "default": ""},
    ])
    if not r:
        return OpResult(message="已取消")
    exts = [e.strip() for e in r["exts"].split(",") if e.strip()] or None
    hits = fm.search_files(keyword=r["kw"], pattern=r["pat"], ext_filter=exts)
    res = OpResult(count=len(hits), message=f"命中 {len(hits)} 个文件")
    for h in hits[:300]:
        res.add_detail(h)
    if len(hits) > 300:
        res.add_detail(f"…其余 {len(hits)-300} 个略")
    return res


@register_func("故障系统映射（Excel）", "故障映射")
def task_fault_map(fm: FolderManager, ui=None) -> OpResult:
    """故障/告警总表 → 按描述或代码匹配点表，得到所属系统并导出 Excel"""
    try:
        from app.core import fault_mapper_core as fmap
    except Exception as e:
        return OpResult(success=False, message="缺少故障映射依赖",
                        errors=[f"{type(e).__name__}: {e}",
                                "请先安装：pip install pandas openpyxl"])

    base = fm.target_dir if fm else os.getcwd()
    default_out = os.path.join(base, "故障映射结果.xlsx")
    r = ask_values(ui, "故障系统映射", [
        {"key": "fault", "label": "故障/告警总表", "type": "file", "default": ""},
        {"key": "point", "label": "点表（布尔量）", "type": "file", "default": ""},
        {"key": "mode", "label": "比对方式", "type": "combo",
         "options": ["按故障描述（中文变量名）", "按代码列"],
         "default": "按故障描述（中文变量名）"},
        {"key": "stats", "label": "统计表", "type": "check",
         "check_text": "同时生成统计信息表", "default": True},
        {"key": "out", "label": "结果保存为", "type": "save", "default": default_out},
    ])
    if not r:
        return OpResult(message="已取消")

    fault = (r.get("fault") or "").strip().strip('"')
    point = (r.get("point") or "").strip().strip('"')
    out = (r.get("out") or "").strip().strip('"') or default_out

    errs = []
    if not os.path.isfile(fault):
        errs.append(f"故障总表不存在：{fault or '（空）'}")
    if not os.path.isfile(point):
        errs.append(f"点表不存在：{point or '（空）'}")
    if errs:
        return OpResult(success=False, message="参数不完整", errors=errs)

    cfg = fmap.MapperConfig(
        use_code_column=(r.get("mode") == "按代码列"),
        enable_stats=bool(r.get("stats")),
    )
    try:
        result = fmap.run_mapping(fault, point, cfg)
    except Exception as e:
        return OpResult(success=False, message="映射失败",
                        errors=[f"{type(e).__name__}: {e}"])

    try:
        os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
        fmap.save_result(result, out)
    except Exception as e:
        return OpResult(success=False, message="结果保存失败",
                        errors=[f"{type(e).__name__}: {e}"])

    res = OpResult(
        success=True,
        count=result.matched,
        message=(f"映射完成：{result.matched}/{len(result.df)} 条命中，"
                 f"未命中 {result.unmatched} 条，耗时 {result.elapsed:.2f}s"),
    )
    res.add_detail(f"结果文件：{out}")
    for w in result.warnings:
        res.add_detail("提示：" + w)
    return res


# ==================== 入口 ====================
def main():
    app = QApplication(sys.argv)
    app.setStyle(QStyleFactory.create("Fusion"))
    app.setWindowIcon(app_icon())
    window = FolderManagerQT()
    window.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
