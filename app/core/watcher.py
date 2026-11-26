# -*- coding: utf-8 -*-
"""
watcher.py —— 实时监控目录自动归档
新文件落盘 → 按 分类规则.json 规则自动移动到分类目录。

关键设计（避免踩坑）：
1. 防抖：文件创建事件触发时文件可能还在写（浏览器/微信先写 .tmp 再改名），
   先记录候选，等 size 连续两次采样不变 + settle 秒后才处理。
2. 临时文件过滤：.tmp/.crdownload/.part/.partial/~ 开头、.~ 开头一律跳过。
3. 启动扫描：启动先全量扫一遍目录，把监控关闭期间落下的文件补齐。
4. 只处理文件，忽略目录事件；移动事件以 dest_path 为准。
5. 归档动作完全复用 FolderManager._safe_move，所以同样受冲突策略约束、同样记快照可撤销。
6. 无 watchdog 时给出明确提示并退出，不装假监控。

用法：
    from watcher import DirectoryWatcher
    w = DirectoryWatcher(folder_manager, engine, logger=fm.logger)
    w.start(["D:\\下载", "D:\\微信文件"], dry_run=True)
    ...
    w.stop()

命令行：
    python -m app.core.watcher            # 交互式
    python -m app.core.watcher D:\\下载    # 直接监控该目录（正式移动）
"""

import os
import sys
import time
import json
import threading
from typing import List, Optional, Callable, Dict, Tuple

try:
    from watchdog.observers import Observer
    from watchdog.events import FileSystemEventHandler, FileMovedEvent
    WATCHDOG_AVAILABLE = True
    WATCHDOG_ERR = ""
except Exception as _e:                                    # pragma: no cover
    Observer = object                                      # type: ignore
    FileSystemEventHandler = object                        # type: ignore
    FileMovedEvent = object                                # type: ignore
    WATCHDOG_AVAILABLE = False
    WATCHDOG_ERR = str(_e)

from app.core.core import RuleEngine, Rule, DEFAULT_RULES, format_size

try:
    from app.common.resource_path import data_path as _data_path
except Exception:                                        # pragma: no cover
    _ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

    def _data_path(name: str) -> str:
        return os.path.join(_ROOT, name)

RULES_FILE = _data_path("分类规则.json")

# 视为「还没写完」的后缀
TEMP_SUFFIX = (".tmp", ".crdownload", ".part", ".partial", ".download", ".~tmp", ".bak~")
# 默认忽略的目录名（监控时不下钻）
DEFAULT_IGNORE_DIRS = {".fm_logs", ".fm_backup", "归档", "$RECYCLE.BIN",
                       "System Volume Information", "node_modules", ".git"}


def load_rules(path: Optional[str] = None) -> RuleEngine:
    """载入规则；文件不存在则用内置默认，并顺手落一份到磁盘方便用户改"""
    p = path or RULES_FILE
    if os.path.exists(p):
        try:
            # 保留 enabled=False 的规则：Rule.match 本来就会跳过，
            # 若在这里过滤，编辑器保存时会把停用规则永久删掉
            return RuleEngine.from_json_file(p)
        except Exception as e:
            print(f"[watcher] ⚠ 规则文件解析失败（{e}），改用内置默认规则")
    return RuleEngine.from_dicts(DEFAULT_RULES)


def is_temp_file(path: str) -> bool:
    name = os.path.basename(path)
    if name.startswith("~$") or name.startswith(".~"):        # Office 锁文件
        return True
    low = name.lower()
    return low.endswith(TEMP_SUFFIX)


def stable_size(path: str, interval: float = 0.6, checks: int = 2) -> bool:
    """连续 checks 次采样大小一致，认为写入完成"""
    try:
        prev = -1
        for _ in range(checks):
            cur = os.path.getsize(path)
            if cur == prev:
                return True
            prev = cur
            time.sleep(interval)
        return os.path.getsize(path) == prev
    except OSError:
        return False


# ==================== 事件处理器 ====================
class ArchiveHandler(FileSystemEventHandler):
    def __init__(self, watcher: "DirectoryWatcher", base_dir: str):
        super().__init__()
        self.watcher = watcher
        self.base_dir = os.path.normpath(base_dir)

    def on_created(self, event):
        if event.is_directory:
            return
        self.watcher.submit(event.src_path)

    def on_moved(self, event):
        if event.is_directory:
            return
        # 下载器常见写法：先建 xxx.tmp 写完再改名成 xxx.pdf，以最终名为准
        self.watcher.submit(event.dest_path)

    def on_modified(self, event):
        # 不用 modified：大文件写入期间会刷屏，created+moved 已覆盖需求
        return


# ==================== 监控管理器 ====================
class DirectoryWatcher:
    def __init__(self, fm=None, engine: Optional[RuleEngine] = None,
                 log: Optional[Callable[[str], None]] = None,
                 settle: float = 2.0, ignore_dirs: Optional[set] = None):
        """
        fm     : FolderManager 实例；为 None 时只用内置 shutil 移动（不记快照、不可撤销）
        engine : 规则引擎；None 则自动从 分类规则.json 载入
        log    : 日志回调，默认 print
        settle : 判定「写完了」的静默秒数
        """
        self.fm = fm
        self.engine = engine or load_rules()
        self.log = log or (lambda m: print(m))
        self.settle = settle
        self.ignore_dirs = set(ignore_dirs or DEFAULT_IGNORE_DIRS)

        self._observer = None
        self._handlers: Dict[str, ArchiveHandler] = {}
        self._pending: Dict[str, float] = {}      # path -> 首次发现时间
        self._seen: set = set()                   # 已处理过的路径，防重复
        self._lock = threading.Lock()
        self._timer: Optional[threading.Timer] = None
        self._running = False
        self.dry_run = True
        self.date_subdir = True
        self.processed = 0
        self.skipped = 0
        self.started_at: Optional[float] = None

    # ---------- 状态 ----------
    @property
    def running(self) -> bool:
        return self._running

    @property
    def watched_dirs(self) -> List[str]:
        return sorted(self._handlers.keys())

    def status(self) -> str:
        if not self._running:
            return "监控：未启动"
        dur = int(time.time() - (self.started_at or time.time()))
        return (f"监控：运行中 ｜ 目录 {len(self._handlers)} 个 ｜ 规则 {len(self.engine.rules)} 条 ｜ "
                f"模式 {'试运行' if self.dry_run else '正式移动'} ｜ 已归档 {self.processed} ｜ "
                f"跳过 {self.skipped} ｜ 时长 {dur // 60}分{dur % 60}秒")

    # ---------- 启停 ----------
    def start(self, dirs: List[str], dry_run: bool = True,
              date_subdir: bool = True, scan_existing: bool = True) -> Tuple[bool, str]:
        if not WATCHDOG_AVAILABLE:
            return False, f"未安装 watchdog：{WATCHDOG_ERR}\n请执行：pip install watchdog"
        dirs = [os.path.normpath(d) for d in dirs if d and os.path.isdir(d)]
        if not dirs:
            return False, "没有可用的监控目录（路径不存在）"
        if not self.engine.rules or not any(r.enabled for r in self.engine.rules):
            return False, "规则为空或全部被停用，请先在规则编辑器中配置规则"

        self.dry_run = dry_run
        self.date_subdir = date_subdir

        if self._running:
            self.stop()

        self._observer = Observer()
        for d in dirs:
            h = ArchiveHandler(self, d)
            self._observer.schedule(h, d, recursive=True)
            self._handlers[d] = h

        # 启动先扫存量，补上监控关闭期间落下的文件
        if scan_existing:
            n = self.scan_now(dirs)
            self.log(f"[监控] 启动扫描完成，处理存量 {n} 个文件")

        self._observer.start()
        self._running = True
        self.started_at = time.time()
        self._arm()
        return True, f"已启动监控 {len(dirs)} 个目录，规则 {len(self.engine.rules)} 条，" \
                    f"模式={'试运行' if dry_run else '正式移动'}"

    def stop(self, timeout: float = 5.0) -> str:
        if not self._running and self._observer is None:
            return "监控本来就没启动"
        try:
            if self._timer:
                self._timer.cancel()
        except Exception:
            pass
        try:
            if self._observer:
                self._observer.stop()
                self._observer.join(timeout=timeout)
        except Exception as e:
            self.log(f"[监控] 停止异常：{e}")
        finally:
            self._observer = None
            self._handlers.clear()
            self._pending.clear()
            self._running = False
        return f"监控已停止（本次共归档 {self.processed} 个，跳过 {self.skipped} 个）"

    # ---------- 存量扫描 ----------
    def scan_now(self, dirs: Optional[List[str]] = None) -> int:
        """立即遍历一遍目录并按规则归档（不依赖事件）"""
        targets = dirs or self.watched_dirs
        n = 0
        for base in targets:
            base_norm = os.path.normpath(base)
            for root, dirnames, filenames in os.walk(base, topdown=True):
                dirnames[:] = [d for d in dirnames if d not in self.ignore_dirs]
                for fn in filenames:
                    fp = os.path.join(root, fn)
                    # 显式传入基准目录，这样没启动监控时也能单独扫描
                    if self._dispatch(fp, base=base_norm):
                        n += 1
        return n

    # ---------- 事件入口 ----------
    def submit(self, path: str):
        if is_temp_file(path):
            return
        with self._lock:
            if path in self._seen:
                return
            self._seen.add(path)
            self._pending[path] = time.time()
        self.log(f"[监控] 发现新文件：{os.path.basename(path)}（等待写入完成…）")
        self._arm()

    def _arm(self):
        if self._timer:
            self._timer.cancel()
        self._timer = threading.Timer(1.0, self._flush)
        self._timer.daemon = True
        self._timer.start()

    def _flush(self):
        """检查候选文件是否写完并归类"""
        now = time.time()
        with self._lock:
            candidates = list(self._pending.items())

        ready: List[str] = []
        wait: List[str] = []
        for p, t0 in candidates:
            if now - t0 < self.settle:
                wait.append(p)
                continue
            if not os.path.exists(p):
                with self._lock:
                    self._pending.pop(p, None)
                    self._seen.discard(p)
                continue
            # stable_size 里有 sleep，必须放在锁外，否则会卡住 watchdog 事件线程
            if stable_size(p):
                with self._lock:
                    self._pending.pop(p, None)
                ready.append(p)
            else:
                wait.append(p)

        for p in ready:
            self._dispatch(p)
            with self._lock:
                self._seen.discard(p)     # 允许同名文件再次落盘时重新处理
        if wait:
            self._arm()

    # ---------- 归档 ----------
    def _dispatch(self, file_path: str, base: Optional[str] = None) -> bool:
        if not os.path.isfile(file_path) or is_temp_file(file_path):
            return False
        base = base or self._base_of(file_path)
        if not base:
            return False
        # 已经在分类目录里了，不再搬
        rel = os.path.relpath(file_path, base)
        if rel.split(os.sep)[0] in self.ignore_dirs:
            return False

        rule: Optional[Rule] = self.engine.match(file_path)
        if not rule:
            self.skipped += 1
            self.log(f"[监控] 未匹配规则，保留原位：{os.path.basename(file_path)}")
            return False

        target = os.path.join(base, "归档", rule.target_subdir)
        if self.date_subdir:
            try:
                mt = time.localtime(os.path.getmtime(file_path))
                target = os.path.join(target, f"{mt.tm_year:04d}-{mt.tm_mon:02d}")
            except OSError:
                pass

        if self.dry_run:
            self.log(f"[监控][试运行] {os.path.basename(file_path)}  →  归档{os.sep}"
                     f"{rule.target_subdir}{os.sep}…   （规则：{rule.name}）")
            self.processed += 1
            return True

        try:
            if self.fm is not None:
                ok, info = self.fm._safe_move(file_path, target)
            else:
                os.makedirs(target, exist_ok=True)
                import shutil
                from app.core.core import unique_path
                dst = os.path.join(target, os.path.basename(file_path))
                if os.path.exists(dst):
                    dst = unique_path(dst)
                shutil.move(file_path, dst)
                ok, info = True, dst
            if ok:
                self.processed += 1
                self.log(f"[监控][已归档] {os.path.basename(file_path)}  →  {info}   （规则：{rule.name}）")
            else:
                self.skipped += 1
                self.log(f"[监控][失败] {os.path.basename(file_path)}：{info}")
            return ok
        except Exception as e:
            self.skipped += 1
            self.log(f"[监控][异常] {os.path.basename(file_path)}：{type(e).__name__}: {e}")
            return False

    def _base_of(self, path: str) -> Optional[str]:
        """判断文件属于哪个监控根；不在任何监控根下就返回 None"""
        p = os.path.normpath(path)
        for d in self._handlers:
            if p == d or p.startswith(d + os.sep):
                return d
        return None


# ==================== 独立运行 ====================
def run_standalone():
    if not WATCHDOG_AVAILABLE:
        print("❌ 需要 watchdog：pip install watchdog")
        print(f"   详情：{WATCHDOG_ERR}")
        input("按回车退出…")
        return

    print(r"""
  ┌────────────────────────────────────────┐
  │   目录实时监控 · 自动归档（无界面）     │
  └────────────────────────────────────────┘""")

    if len(sys.argv) > 1:
        dirs = [a for a in sys.argv[1:] if os.path.isdir(a)]
        dry = False
    else:
        raw = input("  要监控的目录（多个用英文逗号分隔）：").strip()
        dirs = [d.strip().strip('"') for d in raw.replace("，", ",").split(",") if d.strip()]
        dirs = [d for d in dirs if os.path.isdir(d)]
        dry = input("  试运行模式？（y/n，默认 y）：").strip().lower() != "n"

    if not dirs:
        print("  ⚠ 没有有效目录")
        return

    engine = load_rules()
    print(f"  规则：{len(engine.rules)} 条（来自 {os.path.basename(RULES_FILE)}"
          f"{'，文件不存在用内置默认' if not os.path.exists(RULES_FILE) else ''}）")
    if not engine.rules:
        print("  ⚠ 规则为空，先去图形界面用「规则可视化编辑器」配好规则")
        return

    w = DirectoryWatcher(engine=engine, log=lambda m: print(f"  {m}"))
    ok, msg = w.start(dirs, dry_run=dry)
    print(f"  {'✅' if ok else '❌'} {msg}")
    if not ok:
        return
    print("  按 Ctrl+C 停止监控并退出\n")

    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print()
        print("  " + w.stop())
        print("  日志已实时打印在上方（独立监控模式不写 .fm_logs，需要落盘请用 GUI/控制台）")


if __name__ == "__main__":
    run_standalone()
