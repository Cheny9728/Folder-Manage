# -*- coding: utf-8 -*-
"""
safe_regex.py —— 带超时保护的正则匹配
为什么需要：分类规则允许用户自己填正则，类似 ^(a+)+$ 这种灾难性回溯
的表达式遇到长文件名会让 re.search 跑上几分钟甚至更久，把监控线程彻底卡死。
策略：
  - 主线程用 signal.SIGALRM 精确限时（Windows 没有 SIGALRM，走不到这条）
  - 非主线程 / Windows：起一个守护线程跑匹配，主逻辑最多等 timeout 秒，
    超时就判「不命中」并记警告；那个线程会一直跑下去但它是 daemon，
    不会阻止进程退出（这是 CPython 无法强杀线程下的标准妥协方案）
"""
import re
import time
import threading
from typing import Optional

try:
    import signal
    HAS_ALARM = hasattr(signal, "SIGALRM")
except Exception:                                    # pragma: no cover
    signal = None                                    # type: ignore
    HAS_ALARM = False

_WARNED = set()
_WARN_LOCK = threading.Lock()
_CACHE: "dict[str, re.Pattern]" = {}
_CACHE_LOCK = threading.Lock()

# 判定为「可疑回溯」的表达式片段：嵌套量词。命中就直接拒绝编译，
# 因为这类写法几乎都是误写，而且是最主要的线程卡死来源。
_SUSPECT = re.compile(r"\([^)]*[+*][^)]*\)\s*[+*]")


def _compile(pattern: str):
    """带缓存的编译；同时拦掉明显的灾难性回溯写法"""
    with _CACHE_LOCK:
        hit = _CACHE.get(pattern)
        if hit is not None:
            return hit
    if _SUSPECT.search(pattern):
        raise re.error("检测到嵌套量词（如 (a+)+），可能导致灾难性回溯，已拒绝。请改写表达式")
    compiled = re.compile(pattern)
    with _CACHE_LOCK:
        _CACHE[pattern] = compiled
    return compiled


def _warn_once(pattern: str, msg: str, log=None):
    with _WARN_LOCK:
        if pattern in _WARNED:
            return
        _WARNED.add(pattern)
    text = f"⚠ 正则「{pattern}」{msg}，该条规则按不命中处理"
    if log:
        log(text)
    else:
        print(text)


def search(pattern: str, text: str, timeout: float = 2.0,
           log: Optional[object] = None) -> bool:
    """安全版 re.search，返回是否命中。语法错误/超时都返回 False。"""
    if not pattern:
        return False
    try:
        compiled = _compile(pattern)
    except re.error as e:
        _warn_once(pattern, f"语法错误（{e}）", log)
        return False

    # ---- 主线程且有 SIGALRM：最干净的方案 ----
    if HAS_ALARM and threading.current_thread() is threading.main_thread():
        def _on_alarm(signum, frame):
            raise TimeoutError()
        old = signal.signal(signal.SIGALRM, _on_alarm)
        signal.setitimer(signal.ITIMER_REAL, timeout)
        try:
            return compiled.search(text) is not None
        except TimeoutError:
            _warn_once(pattern, f"匹配超时（>{timeout}s）", log)
            return False
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, old)

    # ---- 其他情况：守护线程 + 限时等待 ----
    box = {}

    def _run():
        try:
            box["hit"] = compiled.search(text) is not None
        except Exception:
            box["hit"] = False
        box["done"] = True

    t = threading.Thread(target=_run, daemon=True)
    t.start()
    t.join(timeout)
    if box.get("done"):
        return bool(box.get("hit"))
    _warn_once(pattern, f"匹配超时（>{timeout}s，表达式可能存在灾难性回溯）", log)
    return False
