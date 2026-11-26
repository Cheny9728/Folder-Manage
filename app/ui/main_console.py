# -*- coding: utf-8 -*-
"""
main_console.py —— 控制台终端版
改进点：
1. import 完整，修复原版 NameError
2. 复用 core.OpResult，统一展示逻辑
3. 规则分类、重复扫描、搜索全部接入菜单
4. 无需 msvcrt 也能跑（纯 input），Windows 下可选启用彩色标题
"""

import os
import sys
import time
import json

from app.core.core import (
    FolderManager, RuleEngine, OpResult, Logger,
    DEFAULT_EXTS, CONFLICT_RENAME, CONFLICT_ERROR, CONFLICT_SKIP,
)

# 预设路径（可自行修改）
PRESET_DIRS = [
    r"\\192.168.3.101\公共空间\01-机组照片",
]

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


def clear_screen():
    os.system("cls" if os.name == "nt" else "clear")


def pause(msg: str = "按回车继续…"):
    try:
        input(f"\n{msg}")
    except (EOFError, KeyboardInterrupt):
        pass


def ask(prompt: str, default: str = "") -> str:
    try:
        v = input(prompt).strip()
    except (EOFError, KeyboardInterrupt):
        return default
    return v if v else default


def ask_int(prompt: str, default: int, lo: int = None, hi: int = None) -> int:
    while True:
        raw = ask(prompt, str(default))
        try:
            v = int(raw)
        except ValueError:
            print("  ⚠ 请输入整数")
            continue
        if lo is not None and v < lo:
            print(f"  ⚠ 不能小于 {lo}")
            continue
        if hi is not None and v > hi:
            print(f"  ⚠ 不能大于 {hi}")
            continue
        return v


def ask_exts(prompt: str, default: str = "") -> list:
    raw = ask(prompt, default)
    if not raw:
        return None
    return [e.strip() for e in raw.replace("，", ",").split(",") if e.strip()]


def print_result(res: OpResult, max_detail: int = 100):
    if not isinstance(res, OpResult):
        print(res)
        return
    icon = "✅" if res.success else "❌"
    for d in res.details[:max_detail]:
        print("   " + d)
    if len(res.details) > max_detail:
        print(f"   …（其余 {len(res.details)-max_detail} 条略，详见日志）")
    for e in res.errors:
        print(f"   ❌ {e}")
    print(f"{icon} {res.message}")


def select_dir():
    while True:
        print("\n========== 选择工作目录 ==========")
        for i, p in enumerate(PRESET_DIRS, 1):
            mark = "✓" if os.path.exists(p) else "✗不可达"
            print(f"  {i}. [{mark}] {p}")
        print(f"  {len(PRESET_DIRS)+1}. 自定义本地目录")
        print("  0. 退出程序")
        choice = ask("请选择：", "0")
        if choice == "0":
            return None
        if choice.isdigit() and 1 <= int(choice) <= len(PRESET_DIRS):
            path = PRESET_DIRS[int(choice) - 1]
            if os.path.exists(path):
                return path
            print("  ⚠ 网络目录无法访问，请检查连接")
            pause()
            continue
        path = ask("输入目录完整路径：")
        if path and os.path.isdir(path):
            return path
        print("  ⚠ 目录不存在")
        pause()


def show_menu():
    print("""
============ 文件夹管理工具 · 控制台 v2.4 ============
  【目录与结构】
   1. 删除空文件夹
   2. 创建编号文件夹
   3. 删除空目录 + 新建编号目录
   4. 查看目录结构（树+统计+导出）
  【自动归类】
   5. 按文件名数字归入编号目录
   6. 合并 #号目录 到 XX号
   7. ⭐ 规则自动分类（试运行/正式）
  【批量操作】
   8. 复制文件（按后缀）
   9. 单个文件重命名
  10. 批量序号重命名
  11. 批量字符串替换重命名
  【分析工具】
  12. 查找重复文件（MD5）
  13. 关键词/通配符搜索
  14. 查看/切换冲突策略
  15. 撤销上一步操作
  【规则与监控】
  16. ⭐ 规则可视化编辑（启动图形编辑器，需 PyQt5）
  17. 从 JSON 载入规则 / 查看当前规则
  18. 导出当前规则为 JSON
  19. ⭐ 实时监控：新文件自动归档（需 watchdog）
  20. 立即扫描一次（按现有规则归档存量）
  21. 📖 使用说明（分页查看）
  【数据处理】
  22. 故障系统映射（Excel → 所属系统）
  ----------------------------------------------------
   0. 切换目录 / 退出
""")
    return ask("输入功能编号：", "0")


# ==================== 规则与监控（v2.4 新增） ====================
def ensure_rules_file():
    """确保磁盘上有规则文件；没有就用内置默认写一份，方便用户直接改"""
    from app.core.watcher import RULES_FILE
    if not os.path.exists(RULES_FILE):
        try:
            with open(RULES_FILE, "w", encoding="utf-8") as f:
                json.dump({"rules": DEFAULT_RULES}, f, ensure_ascii=False, indent=2)
            print(f"  已生成默认规则文件：{RULES_FILE}")
        except Exception as e:
            print(f"  ⚠ 规则文件生成失败：{e}")
    return RULES_FILE


def console_rule_editor():
    """从控制台拉起图形化规则编辑器（阻塞到关闭）"""
    try:
        from PyQt5.QtWidgets import QApplication
        from app.ui.base_qt import app_icon
        from app.ui.rule_editor_qt import RuleEditorDialog
    except Exception as e:
        print("  ✗ 图形编辑器需要 PyQt5，当前不可用：", e)
        print("    可直接用记事本编辑 JSON：" + ensure_rules_file())
        pause()
        return None
    app = QApplication.instance() or QApplication(sys.argv)
    app.setWindowIcon(app_icon())
    ensure_rules_file()
    dlg = RuleEditorDialog()
    if dlg.exec_() == 1:      # QDialog.Accepted
        from app.core.watcher import load_rules
        return load_rules()
    return None


def console_watch(fm, engine):
    from app.core.watcher import DirectoryWatcher, WATCHDOG_AVAILABLE, RULES_FILE, load_rules
    if not WATCHDOG_AVAILABLE:
        print("  ✗ 未安装 watchdog，请执行：pip install watchdog")
        pause()
        return
    if not os.path.exists(RULES_FILE):
        ensure_rules_file()
    dirs_raw = ask("  监控目录（多个用英文逗号分隔，留空=当前工作目录）：", fm.target_dir)
    dirs = [d.strip().strip('"') for d in dirs_raw.replace("，", ",").split(",") if d.strip()]
    if not dirs:
        dirs = [fm.target_dir]
    bad = [d for d in dirs if not os.path.isdir(d)]
    if bad:
        print("  ⚠ 目录不存在：", "、".join(bad))
        pause()
        return
    dry = ask("  试运行模式？（y/n，默认 y）", "y").lower() != "n"
    eng = load_rules()
    if not eng.rules:
        print("  ⚠ 规则为空，先去编辑器配规则")
        pause()
        return
    w = DirectoryWatcher(fm=fm, engine=eng, log=lambda m: print("  " + m))
    ok, msg = w.start(dirs, dry_run=dry, date_subdir=True, scan_existing=True)
    print("  " + ("✅ " if ok else "❌ ") + msg)
    if not ok:
        pause()
        return
    print("  监控中… 输入 stop 后回车停止；直接回车=查看状态；q=退出监控")
    while True:
        try:
            cmd = input("  watch> ").strip().lower()
        except (KeyboardInterrupt, EOFError):
            cmd = "stop"
        if cmd in ("stop", "q", "quit", "exit"):
            break
        if cmd == "":
            print("  " + w.status())
        elif cmd == "scan":
            print(f"  立即扫描，处理 {w.scan_now()} 个文件")
        else:
            print("  未知命令（可用：stop / scan / 回车看状态）")
    print("  " + w.stop())
    pause()


# ==================== 故障系统映射 ====================
def console_fault_map(fm):
    """故障/告警总表 → 按描述或代码匹配点表，得到所属系统并导出 Excel"""
    try:
        from app.core import fault_mapper_core as fmap
    except Exception as e:
        print("  ✗ 故障映射需要 pandas 和 openpyxl：")
        print("    pip install pandas openpyxl")
        print(f"    {type(e).__name__}: {e}")
        return

    def _path(prompt, default=""):
        return ask(prompt, default).strip().strip('"').strip("'")

    fault = _path("  故障/告警总表路径：")
    if not fault or not os.path.isfile(fault):
        print("  ✗ 故障总表不存在")
        return
    point = _path("  点表路径：")
    if not point or not os.path.isfile(point):
        print("  ✗ 点表不存在")
        return

    mode = ask("  比对方式（1=按故障描述  2=按代码列）：", "1")
    stats = ask("  生成统计信息表？(Y/n)：", "y").lower() != "n"
    out = _path("  结果保存为：", os.path.join(fm.target_dir, "故障映射结果.xlsx"))
    if not out:
        out = os.path.join(fm.target_dir, "故障映射结果.xlsx")

    cfg = fmap.MapperConfig(use_code_column=(mode == "2"), enable_stats=stats)
    try:
        res = fmap.run_mapping(fault, point, cfg)
        os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
        fmap.save_result(res, out)
    except Exception as e:
        print(f"  ✗ 映射失败：{type(e).__name__}: {e}")
        return
    print("\n" + fmap.build_summary(res))
    print(f"  结果文件：{out}")


def main():
    if os.name == "nt":
        try:
            os.system("title 文件夹管理工具 v2.4")
        except Exception:
            pass

    conflict = CONFLICT_RENAME
    engine = RuleEngine.from_dicts(DEFAULT_RULES)

    while True:
        clear_screen()
        target = select_dir()
        if not target:
            print("已退出。")
            return

        logger = Logger(log_dir=os.path.join(target, ".fm_logs"))
        logger.sink = lambda m: print(m)   # 控制台实时打印
        fm = FolderManager(target, conflict=conflict, logger=logger)
        print(f"\n✅ 已加载：{target}")
        print(f"   冲突策略：{conflict}｜规则数：{len(engine.rules)} 条｜日志：.fm_logs/")

        while True:
            choice = show_menu()
            try:
                if choice == "0":
                    break
                elif choice == "1":
                    print_result(fm.remove_empty_folders())
                elif choice == "2":
                    fmt = ask("格式（含{}，如 {:02d}号）：", "{:02d}号")
                    cnt = ask_int("数量：", 10, 1)
                    st = ask_int("起始编号：", 1, 1)
                    print_result(fm.create_folders(fmt, cnt, st))
                elif choice == "3":
                    fmt = ask("格式（含{}）：", "{:02d}号")
                    cnt = ask_int("数量：", 10, 1)
                    st = ask_int("起始编号：", 1, 1)
                    print_result(fm.remove_and_create(fmt, cnt, st))
                elif choice == "4":
                    depth = ask_int("展示层级(1~10)：", 3, 1, 10)
                    lines, _ = fm.directory_tree(max_depth=depth)
                    print("\n" + "\n".join(lines))
                    if ask("是否导出 TXT？(y/N)：", "n").lower() == "y":
                        ts = time.strftime("%Y%m%d_%H%M%S")
                        out = os.path.join(target, f"目录结构_{ts}.txt")
                        with open(out, "w", encoding="utf-8") as f:
                            f.write("\n".join(lines))
                        print(f"✅ 已导出：{out}")
                elif choice == "5":
                    exts = ask_exts("后缀过滤（逗号，留空=默认）：")
                    print_result(fm.move_files_by_number(exts))
                elif choice == "6":
                    print_result(fm.merge_hash_folders())
                elif choice == "7":
                    dst = ask("归档根目录（留空=工作目录/归档）：")
                    date_sub = ask("是否按修改年月建子层？(y/N)：", "n").lower() == "y"
                    dry = ask("试运行（只预览不移动）？(Y/n)：", "y").lower() != "n"
                    print(f"\n--- 规则预览（共 {len(engine.rules)} 条）---")
                    for i, r in enumerate(engine.rules, 1):
                        print(f"  {i}. {r.name} → {r.target_subdir}/  ext={r.extensions} kw={r.keywords}")
                    res = fm.classify_by_rules(
                        engine,
                        dst_root=(dst or None),
                        date_subdir=date_sub,
                        dry_run=dry,
                        progress=lambda c, t, m: print(f"  [{c}/{t}] {m}", end="\r"),
                    )
                    print()
                    print_result(res)
                    if dry and res.count and ask("\n预览无误，是否正式执行？(y/N)：", "n").lower() == "y":
                        r2 = fm.classify_by_rules(engine, dst_root=(dst or None),
                                                  date_subdir=date_sub, dry_run=False)
                        print_result(r2)
                elif choice == "8":
                    exts = ask_exts("后缀（逗号，留空=默认）：")
                    dst = ask("目标目录：")
                    if not dst:
                        print("⚠ 目标目录不能为空")
                    else:
                        print_result(fm.copy_files(exts, dst))
                elif choice == "9":
                    old = ask("原文件名：")
                    new = ask("新文件名：")
                    print_result(fm.rename_single(old, new))
                elif choice == "10":
                    pre = ask("前缀：", "IMG_")
                    st = ask_int("起始序号：", 1, 0)
                    pad = ask_int("补零位数(0=不补)：", 3, 0, 10)
                    exts = ask_exts("后缀过滤（留空=全部）：")
                    print_result(fm.batch_rename_serial(pre, st, exts, zero_pad=pad))
                elif choice == "11":
                    o = ask("被替换文字：")
                    n = ask("替换为：")
                    exts = ask_exts("后缀过滤（留空=全部）：")
                    print_result(fm.batch_rename_replace(o, n, exts))
                elif choice == "12":
                    print("扫描中（大目录请耐心等待）…")
                    dup, wasted = fm.find_duplicates()
                    if not dup:
                        print("✅ 未发现重复文件")
                    else:
                        print(f"共 {len(dup)} 组重复，冗余约 {wasted/1024/1024:.1f} MB")
                        for i, (h, paths) in enumerate(sorted(dup.items(), key=lambda x: -len(x[1]))[:30], 1):
                            print(f"【组{i}】{os.path.basename(paths[0])} × {len(paths)}")
                            for p in paths:
                                print("    " + p)
                        if ask("是否删除重复副本（保留每组第一个，删除不可撤销）？(y/N)：", "n").lower() == "y":
                            print_result(fm.delete_duplicate_files())
                elif choice == "13":
                    kw = ask("关键词：")
                    pat = ask("通配符（如 *.pdf，留空=不用）：")
                    exts = ask_exts("后缀过滤（留空=全部）：")
                    hits = fm.search_files(keyword=kw, pattern=pat, ext_filter=exts)
                    print(f"命中 {len(hits)} 个：")
                    for h in hits[:200]:
                        print("  " + h)
                elif choice == "14":
                    print("  1. 自动改名(rename)  2. 报错中断(error)  3. 跳过(skip)")
                    m = ask("选择：", "1")
                    conflict = {"1": CONFLICT_RENAME, "2": CONFLICT_ERROR, "3": CONFLICT_SKIP}.get(m, CONFLICT_RENAME)
                    fm.conflict = conflict
                    print(f"已切换为：{conflict}")
                elif choice == "15":
                    print_result(fm.undo_last())
                elif choice == "16":
                    new_eng = console_rule_editor()
                    if new_eng is not None:
                        engine = new_eng
                        print(f"  ✅ 规则已更新：{len(engine.rules)} 条")
                elif choice == "17":
                    from app.core.watcher import RULES_FILE, load_rules
                    ensure_rules_file()
                    engine = load_rules()
                    print(f"  规则文件：{RULES_FILE}（已载入 {len(engine.rules)} 条）")
                    for i, r in enumerate(engine.rules, 1):
                        print(f"   {i}. {r.name} → {r.target_subdir}/ "
                              f"扩展名={r.extensions} 关键词={r.keywords} 正则={r.regex} "
                              f"大小={r.min_size}~{r.max_size}")
                elif choice == "18":
                    out = ask("  导出到（留空=工作目录下 分类规则_导出.json）：",
                              os.path.join(target, "分类规则_导出.json"))
                    with open(out, "w", encoding="utf-8") as f:
                        json.dump({"rules": engine.to_dicts()}, f, ensure_ascii=False, indent=2)
                    print(f"  ✅ 已导出 {len(engine.rules)} 条 → {out}")
                elif choice == "19":
                    console_watch(fm, engine)
                elif choice == "21":
                    from app.common.help_doc import print_help_paged
                    print_help_paged(page_size=26)
                elif choice == "20":
                    from app.core.watcher import DirectoryWatcher
                    w = DirectoryWatcher(fm=fm, engine=engine, log=lambda m: print("  " + m))
                    w.dry_run = False       # 该菜单的语义是真正归档存量，不是试运行
                    n = w.scan_now([fm.target_dir])
                    print(f"  扫描完成，本次处理 {n} 个文件")
                elif choice == "22":
                    console_fault_map(fm)
                else:
                    print("⚠ 无效编号")
            except Exception as e:
                print(f"❌ 执行异常：{type(e).__name__}: {e}")
            pause()

        # 切目录时保留 conflict / engine 设置


if __name__ == "__main__":
    main()
