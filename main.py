# -*- coding: utf-8 -*-
"""
main.py —— 统一启动器
运行 `python main.py` 后先显示模式选择菜单：
    1 = 图形界面 (GUI)
    2 = 控制台终端
    0 = 退出
也支持命令行直连（跳过菜单）：
    python main.py --gui     / -g
    python main.py --console / -c
首次运行写入 launcher.json 记住选择；设置「固定为默认」后下次直接进该模式。
"""

import os
import sys
import json

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
try:
    from app.common.resource_path import data_path as _data_path
    CFG_PATH = _data_path("launcher.json")
except Exception:                                        # pragma: no cover
    CFG_PATH = os.path.join(BASE_DIR, "launcher.json")

BANNER = r"""
  ┌──────────────────────────────────────────────┐
  │      文件夹管理工具  v2.4   统一启动器        │
  └──────────────────────────────────────────────┘
"""

MENU = """  【请选择运行模式】
    1. 图形界面 (GUI)      —— 可视化操作，功能按钮 + 日志面板
    2. 控制台终端 (Console) —— 纯键盘操作，无需 PyQt5，适合服务器/远程
    3. 实时监控（无界面）   —— 后台监听目录自动归档
    ------------------------------------------------
    0. 退出
"""


# ==================== 配置读写 ====================
def load_cfg() -> dict:
    try:
        with open(CFG_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_cfg(cfg: dict):
    try:
        with open(CFG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception:
        pass  # 配置写不进去不影响主流程


# ==================== 环境自检 ====================
def check_gui() -> tuple:
    """返回 (是否可用, 说明文字)"""
    try:
        import PyQt5  # noqa: F401
        from PyQt5.QtWidgets import QApplication  # noqa: F401
        return True, "PyQt5 已安装"
    except Exception as e:
        return False, f"PyQt5 不可用（{e}）\n     安装命令：pip install pyqt5"


def check_watchdog() -> tuple:
    try:
        import watchdog  # noqa: F401
        return True, "watchdog 已安装"
    except Exception as e:
        return False, f"watchdog 不可用（{e}）\n     安装命令：pip install watchdog"


def check_files() -> list:
    """检查同目录必备源文件，返回缺失列表（打包成 exe 后没有 .py，跳过检查）"""
    if getattr(sys, "frozen", False):
        return []
    need = [
        "app/core/core.py", "app/core/safe_regex.py", "app/core/watcher.py",
        "app/core/ext_library.py", "app/core/fault_mapper_core.py",
        "app/ui/base_qt.py", "app/ui/main_qt.py", "app/ui/main_console.py",
        "app/ui/rule_editor_qt.py", "app/ui/ext_selector.py",
        "app/common/help_doc.py", "app/common/resource_path.py",
    ]
    return [f for f in need if not os.path.exists(os.path.join(BASE_DIR, f))]


# ==================== 各模式启动 ====================
def launch_gui() -> int:
    missing = check_files()
    if missing:
        print("  ✗ 缺少源文件：" + "、".join(missing))
        print("    请确认 app 目录完整（app/core、app/ui、app/common）。")
        input("\n按回车返回…")
        return 1
    ok, info = check_gui()
    if not ok:
        print("  ✗ " + info)
        print("    可改用模式 2（控制台），无需 PyQt5。")
        input("\n按回车返回…")
        return 1

    from PyQt5.QtWidgets import QApplication, QStyleFactory
    from app.ui.base_qt import app_icon
    from app.ui.main_qt import FolderManagerQT

    app = QApplication(sys.argv)
    app.setStyle(QStyleFactory.create("Fusion"))
    app.setWindowIcon(app_icon())
    window = FolderManagerQT()
    window.show()
    # GUI 关闭后回到启动器，而不是直接杀掉进程
    app.exec_()
    return 0


def launch_console() -> int:
    missing = check_files()
    if missing:
        print("  ✗ 缺少源文件：" + "、".join(missing))
        input("\n按回车返回…")
        return 1
    from app.ui.main_console import main as console_main
    console_main()          # 控制台版自带目录选择与主循环，返回即代表退出
    return 0


def launch_watcher() -> int:
    ok, info = check_watchdog()
    if not ok:
        print("  ✗ " + info)
        input("\n按回车返回…")
        return 1
    from app.core.watcher import run_standalone
    run_standalone()
    return 0


# ==================== 交互 ====================
def print_env():
    gui_ok, gui_info = check_gui()
    wd_ok, wd_info = check_watchdog()
    print(f"  环境：{gui_info}")
    print(f"        {wd_info}")
    print(f"        Python {sys.version.split()[0]} ｜ 目录 {BASE_DIR}")


def ask(prompt: str, default: str = "") -> str:
    try:
        return input(prompt).strip()
    except (KeyboardInterrupt, EOFError):
        return "0"


def run_once(mode: str) -> int:
    if mode == "gui":
        return launch_gui()
    if mode == "console":
        return launch_console()
    if mode == "watch":
        return launch_watcher()
    return 0


def main() -> int:
    # 命令行直连
    if len(sys.argv) > 1:
        arg = sys.argv[1].lower()
        if arg in ("--gui", "-g", "gui"):
            return run_once("gui")
        if arg in ("--console", "-c", "console"):
            return run_once("console")
        if arg in ("--watch", "-w", "watch"):
            return run_once("watch")
        if arg in ("--help", "-h", "/?"):
            print(BANNER)
            print("""  用法：
    python main.py              显示模式选择菜单
    python main.py --gui        直接启动图形界面
    python main.py --console    直接启动控制台终端
    python main.py --watch      直接启动无界面实时监控
    python -m app.ui.main_qt        绕过启动器，直接进 GUI
    python -m app.ui.main_console   绕过启动器，直接进终端
    python -m app.core.watcher      绕过启动器，直接进监控""")
            return 0

    # 打包成 -w 窗口版后没有控制台，双击（无参数）应直接进 GUI
    if getattr(sys, "frozen", False):
        return run_once("gui")

    cfg = load_cfg()
    default = cfg.get("default")          # 可能为 None / gui / console / watch
    last = cfg.get("last")

    while True:
        if os.name == "nt":
            try:
                os.system("title 文件夹管理工具 v2.4 · 启动器")
            except Exception:
                pass
        print(BANNER)
        print_env()
        if default:
            label = {"gui": "图形界面", "console": "控制台", "watch": "实时监控"}.get(default, default)
            print(f"\n  ★ 默认模式：{label}（直接回车即进入；输入 m 进入菜单）")
            choice = ask("\n  回车启动 / 输入编号：", "")
            if choice == "":
                choice = {"gui": "1", "console": "2", "watch": "3"}.get(default, "")
            elif choice.lower() == "m":
                print()
                print(MENU)
                choice = ask("  请选择 [1/2/3/0]：", "")
        else:
            print()
            print(MENU)
            choice = ask("  请选择 [1/2/3/0]：", "")

        if choice == "1":
            run_once("gui")
        elif choice == "2":
            run_once("console")
        elif choice == "3":
            run_once("watch")
        elif choice == "0":
            print("\n  再见！\n")
            return 0
        else:
            print("  ⚠ 无效选择")
            input("  按回车继续…")
            continue

        # 从子模式返回后询问是否固定为默认
        if choice in ("1", "2", "3"):
            mode = {"1": "gui", "2": "console", "3": "watch"}[choice]
            cfg["last"] = mode
            if cfg.get("default") != mode:
                y = ask("\n  是否把该模式设为默认启动？（y/N）：", "n")
                if y.lower() == "y":
                    cfg["default"] = mode
                    print("  ★ 已记住，下次直接回车即可进入该模式。")
            save_cfg(cfg)
            if cfg.get("default") == mode:
                input("\n  按回车返回启动器…")


if __name__ == "__main__":
    sys.exit(main())
