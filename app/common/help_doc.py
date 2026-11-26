# -*- coding: utf-8 -*-
"""
help_doc.py —— 内置帮助文档模块（GUI 与控制台共用）

设计要点：
1. 文档内容随程序内置，不依赖任何外部文件，整个目录拷走照样能看
2. 同时提供「纯文本版」（控制台分页打印）和「Markdown 版」（GUI 渲染 / 导出）
3. 支持导出为 .md / .html，单文件 HTML 自带样式，可直接发给同事
"""

import os
import html
from typing import List

APP_NAME = "文件夹管理工具"
APP_VERSION = "v2.4"

# ==================== 正文（Markdown 源） ====================
DOC_MD = r"""
# {APP_NAME} v2.4 使用说明

> 本手册内置于程序中，GUI 点【📖 使用说明】、控制台选【21】随时打开，
> 也可以点「导出 HTML」发给同事，对方不用装 Python 也能看。

---

## 0. 三十秒上手

1. 双击 `启动.bat`（或运行 `python main.py`），选 **1 图形界面** 或 **2 控制台**
2. **第一步必须先选工作目录**，不选目录所有功能都是禁用的
3. 点【✎ 规则可视化编辑】把分类规则改成你现场的目录名，**保存**
4. 点【按规则分类文件】，**先勾试运行看预览**，路径对了再正式执行
5. 想让以后新下载的文件自动归位，点【▶ 启动监控】

---

## 1. 启动方式

| 命令 | 进入 | 需要依赖 |
|---|---|---|
| `python main.py` | 启动器，先选模式 | PyQt5 + watchdog |
| `python main.py --gui` / `-g` | 直接进图形界面 | PyQt5 |
| `python main.py --console` / `-c` | 直接进控制台 | 无 |
| `python main.py --watch` / `-w` | 只跑后台监控 | watchdog |
| `python -m app.ui.main_qt` | 直接进 GUI | PyQt5 |
| `python -m app.ui.main_console` | 直接进控制台 | 无 |
| `python -m app.core.watcher` | 只跑后台监控 | watchdog |
| 双击 `启动.bat` | 等同 `python main.py` | 同上 |

启动器记住上次选择后，直接回车就进上次的模式。

---

## 2. 图形界面（GUI）

### 2.1 顶部「工作目录」栏

| 按钮 | 作用 |
|---|---|
| 📂 选择目录 | 选本地文件夹或局域网共享路径（`\\\\192.168.x.x\\共享名\\...`），选完功能按钮才解锁 |
| ✎ 规则可视化编辑 | 打开规则表格窗口，见第 4 节 |
| ⚙ 规则管理 | 快速切换/载入整套规则文件 |
| 冲突策略 | 遇到同名文件怎么办：自动改名 / 报错中断 / 跳过 |

### 2.2 实时监控条

| 按钮 | 作用 |
|---|---|
| ▶ 启动监控 | 监听选中目录，新文件落盘自动按规则归档 |
| 立即扫描一次 | 把当前已存在的存量文件按规则跑一遍 |
| ■ 停止监控 | 停掉后台监听线程 |

### 2.3 功能按钮区

按钮由代码里的注册机制自动生成，分六组（组名即界面上的分区标题）：

**目录清理**
- 删除空文件夹 —— 自底向上遍历，清掉所有空目录

**目录创建**
- 创建编号文件夹 —— `01号` / `01#` / 自定义 `图纸{:03d}批次`，可设起始号与数量
- 删除空目录并新建编号目录 —— 两步合一，定期归档用

**自动归类**
- 按文件名数字归入编号目录 —— 从 `20250901-08#`、`零件56.png` 里抽数字进 `08号`/`56号`
- 合并 #号目录到 XX号 —— 把 `08#` 里的文件并进 `08号`，再删掉 `#` 目录
- ⭐ 规则自动分类（支持试运行） —— **核心功能**，按规则表归类

**查看分析**
- 查看目录结构（树+统计） —— 文件夹数/文件数/总大小/各后缀统计，可导出 TXT
- 查找重复文件（MD5） —— 先按大小分组再算哈希；可一键删除所有副本，或逐项勾选并全选/取消全选（每组首个文件保留）
- 按关键词/通配符搜索文件 —— `*` `?` 通配，可限定后缀

**批量操作**
- 复制文件（按后缀） / 重命名单个文件
- 批量序号重命名 —— 前缀 + 自增序号 + 后缀过滤
- 批量字符串替换重命名 —— 如 `旧图纸` → `新版图纸`

**故障映射**
- 故障系统映射（Excel） —— 故障/告警总表按描述或代码匹配点表，导出所属系统和统计表

日志区另有 **↩ 撤销上一步**，读快照把上次移动/改名倒回去。

### 2.4 日志区

右侧实时滚动，可「清空日志」「导出日志」到本地 TXT。所有操作同时落盘到
`工作目录/.fm_logs/时间戳_fm_operation.log`，关掉程序也还在。

### 2.5 故障系统映射（Excel）

功能按钮区有「故障映射」分类，选择故障/告警总表和点表后：

- **按故障描述**：点表需要 `中文变量名`、`所属系统`；先精确匹配，再做包含匹配（优先最长关键字，如「线路过流保护」优先于「线路过流」），最后标为未找到。
- **按代码列**：点表需要 `故障代码`、`所属系统`，适合点表里已有代码的场景。
- 可同时生成「统计信息表」，结果保存为 `故障映射结果.xlsx`。

故障总表需有 `故障描述`（或 `告警描述`）；按代码模式另需 `代码`。该功能需要
`pandas` 和 `openpyxl`，未安装时其他功能不受影响。

---

## 3. 控制台（Console）

主菜单分组如下：

```
【目录与结构】 1 删除空文件夹   2 创建编号文件夹
               3 删除空目录+新建  4 查看目录结构
【自动归类】   5 按文件名数字归入编号目录
               6 合并 #号目录     7 ⭐ 规则自动分类
【批量操作】   8 复制文件        9 单个重命名
               10 批量序号重命名  11 批量字符串替换
【分析工具】   12 查找重复文件   13 关键词搜索
               14 冲突策略       15 撤销上一步
【规则与监控】 16 ⭐ 规则可视化编辑（图形窗口）
               17 从 JSON 载入规则 / 查看当前规则
               18 导出当前规则为 JSON
               19 ⭐ 实时监控：新文件自动归档
               20 立即扫描一次（归档存量）
               21 📖 使用说明（可导出 HTML / Markdown）
【数据处理】   22 故障系统映射（Excel → 所属系统）
   0 切换目录 / 退出
```

实时监控启动后进入交互模式，可直接输入：

- `stop` —— 停止监控
- `scan` —— 立刻按现有规则扫一遍存量
- 回车 —— 查看当前状态（已归档数 / 跳过数 / 运行时长）

---

## 4. 规则配置（最重要的一节）

### 4.1 字段含义

| 字段 | 说明 | 例 |
|---|---|---|
| 规则名 | 分类名，同时作为默认子目录名 | `合同资料` |
| 扩展名 | 逗号分隔，自动补 `.`、转小写；空 = 不限 | `.pdf,.docx` |
| 关键词 | 文件名包含即命中；空 = 不限 | `合同,协议,报价` |
| 正则 | 高级匹配，支持分组；空 = 不用 | `^SC\d{8}` |
| 最小/最大 MB | 大小区间，0 或留空 = 不限 | `5` ~ `200` |
| 目标子目录 | 命中后放进哪个文件夹，空则用规则名 | `合同资料/2026-11` |
| 按年月分子目录 | 勾选后自动再套一层 `2026-11` | ✅ |
| 启用 | 取消勾选 = 该规则不参与匹配 | ✅ |
| 优先级 | 数字越小越靠前，界面上用上移下移调整 | `10` |

### 4.2 三条铁律

1. **从上到下匹配，命中即停**。一个文件只会被归到第一个命中的规则里。
2. **精确规则放前面，兜底规则放最后**。带关键词/正则的排前面，只有扩展名或
   完全无条件的排后面，否则会把本该细分的文件全吞掉。
3. **保存后三处同时生效**：GUI 分类、控制台分类、实时监控共用同一份
   `分类规则.json`，正在跑的监控不用重启。

### 4.3 编辑器里的实用功能

- **➕ 新增 / ⧉ 复制行**：复制行适合做「同一批扩展名、不同关键词」的类似规则
- **▲ ▼ 上移下移**：调优先级，比改数字直观
- **🔍 校验规则**：一次查出四类坑——无条件规则会吞全盘、正则语法错、
  大小区间写反、与前一条条件完全重复（永远命中不到）
- **📂 导入 / 💾 导出**：同事的规则直接拿来用，或把自己调好的发给别人
- **↺ 恢复默认**：规则改乱了一键回到内置模板

### 4.4 正则写法提醒

程序对正则做了**超时保护**，写错的贪婪嵌套（如 `^(a+)+$`）会被直接拒绝编译
并提示改写，不会把界面卡死。常见可用写法：

```
^SC\d{8}          以 SC 加 8 位数字开头
(报告|总结|纪要)   含这三个词之一
\d{4}-\d{2}-\d{2} 日期格式
```

---


### 扩展名怎么填（不用手打）

「扩展名」一列点开 **选择扩展名 ▾** 面板：
- **常用扩展名**：按文档/表格/图纸/图片等分组，勾选即用；
- **自定义扩展名**：在面板底部「＋ 新增」，支持一次输入多个（逗号或空格分隔），
  保存到 `自定义扩展名.json`，下次启动仍在，右键可删除；
- **直接粘贴**：也能在输入框里贴一串，自动补 `.`、转小写、按逗号/空格/分号拆分；
- **留空** = 本条规则不限扩展名（配合关键词或大小条件使用）；
- 已选的扩展名以蓝色标签显示（自定义为橙色），点标签上的 × 即移除。

## 5. 实时监控工作原理

| 环节 | 做了什么 | 解决什么问题 |
|---|---|---|
| 防抖 | 文件大小连续两次采样不变 + 静默 2 秒才处理 | 不搬走还没写完的半成品 |
| 临时文件过滤 | 忽略 `.tmp` `.crdownload` `.part` `~$` 开头 | 浏览器/Office 中间文件不误触发 |
| moved 事件 | 同时监听重命名事件，以最终文件名为准 | 浏览器「先写 tmp 再改名」不漏 |
| 启动时全量扫 | 开启监控先扫一遍目录 | 补上监控关闭期间落下的文件 |
| 归档目录排除 | 不处理自己刚搬进去的目标目录 | 文件不会被反复搬、无限循环 |
| 后台线程 | 监控跑在子线程，界面不卡 | 十万级文件也不假死 |
| 退出清理 | 关窗先停线程再排空事件队列 | 关掉后不再冒出归档日志 |

**注意**：监控随程序退出而停止。要开机常驻，用 `python main.py --watch`
挂后台，或做成 Windows 计划任务 / 服务。

---

## 6. 安全机制（重要）

1. **默认试运行**。分类、规则移动这类操作先出预览清单，确认后才真动文件。
2. **绝不静默覆盖**。同名文件按冲突策略处理，默认自动改名 `_1` `_2`，
   不会把老文件冲掉。
3. **快照可撤销**。每次移动/改名记录源路径与目标路径，落盘到
   `.fm_snapshots.json`，**程序重启后仍能撤销上一步**。
4. **只碰你选的目录**。程序不会读取或修改工作目录以外的任何路径。
5. **异常不中断全局**。单个文件权限不足/被占用会记日志跳过，整批继续跑。

> ⚠️ 删除空文件夹是不可逆操作（只删空目录，不碰文件）。重要资料首次整理
> 建议先用「复制文件」而不是移动，跑通了再改回移动。

---

## 7. 常见问题

**Q：规则保存了但分类没生效？**
A：三个原因——规则没勾「启用」；目标子目录为空；被前面一条更宽泛的规则先命中了。
用「🔍 校验规则」能查出前两种。

**Q：监控启动了但文件没动？**
A：看日志。常见是没有启用规则（`分类规则.json` 不存在或全被停用），
程序会明确报错；再就是文件后缀不在任何规则的扩展名里。

**Q：文件被搬了两次？**
A：归档目录已在排除列表，正常不会。若你手动把文件又拖回监听根目录，会被再次归类，
这是预期行为。

**Q：中文乱码？**
A：`分类规则.json` 是 UTF-8。别用 Windows 记事本改（老版本会存成 GBK），
用 VS Code / Notepad++ 编辑。

**Q：想恢复默认规则？**
A：编辑器点「↺ 恢复默认」，或删掉 `分类规则.json` 后重启程序。

**Q：网络共享目录连不上？**
A：确认局域网通、已登录共享账号（资源管理器里先能打开 `\\\\192.168.x.x\\...`），
程序本身不额外做认证。

**Q：按钮全是灰的？**
A：没选工作目录。先点【📂 选择目录】。

**Q：十万级文件跑得很慢？**
A：正常。首次建索引 + 遍历本身耗时，GUI 有进度条，别强关。可以先缩小范围分批处理。

---

## 8. 依赖与安装

```bash
pip install -r requirements.txt
# 或
pip install PyQt5 watchdog
# 故障映射（可选）
pip install pandas openpyxl
# 国内镜像
pip install PyQt5 watchdog -i https://pypi.tuna.tsinghua.edu.cn/simple
```

| 功能 | 依赖 |
|---|---|
| 图形界面 / 规则编辑器 | PyQt5 |
| 实时监控 | watchdog |
| 故障系统映射 | pandas、openpyxl（读老 .xls 另需 xlrd） |
| 控制台、核心整理、规则引擎 | 无（纯 Python 标准库） |

验证：

```bash
python -c "from PyQt5.QtWidgets import QApplication; print('PyQt5 OK')"
python -c "from watchdog.observers import Observer; print('watchdog OK')"
python -c "import pandas, openpyxl; print('Excel OK')"
```

---

## 9. 文件构成

| 文件 | 作用 |
|---|---|
| `main.py` | 统一启动器（根目录），选 GUI / 控制台 / 监控 |
| `app/ui/main_qt.py` | 图形界面主程序 |
| `app/ui/main_console.py` | 控制台主程序 |
| `app/core/core.py` | 核心业务层：文件操作 + 规则引擎 + 快照 |
| `app/ui/rule_editor_qt.py` | 规则可视化编辑器（表格） |
| `app/core/watcher.py` | 实时监控 + 规则的磁盘读写 |
| `app/core/safe_regex.py` | 正则安全编译（超时保护 + 缓存） |
| `app/core/fault_mapper_core.py` | 故障/告警总表 ↔ 点表系统映射（pandas + openpyxl） |
| `app/ui/base_qt.py` | Qt 基础设施：线程、弹窗输入、功能注册（**随包自带，勿删**） |
| `app/ui/ext_selector.py` | 扩展名选择器控件 |
| `app/core/ext_library.py` | 常用扩展名库 + 自定义扩展名 |
| `app/common/help_doc.py` | 本帮助文档 |
| `app/common/resource_path.py` | 开发/打包资源路径 |
| `assets/icons/folder-ico_*.ico` | 多尺寸应用图标（16/24/48/64） |
| `分类规则.json` | 规则文件，首次运行自动生成 |
| `启动.bat` | 双击启动 |

---

## 10. 给开发者：新增一个功能按钮

只需两步，不用改任何 UI 布局代码：

**第一步**，在 `app/core/core.py` 的 `FolderManager` 里写方法，返回 `OpResult`：

```python
def pack_by_ext(self, ext: str) -> OpResult:
    ...
```

**第二步**，在 `app/ui/main_qt.py` 里用装饰器注册，重启程序按钮自动出现：

```python
@register_func("按后缀打包压缩", "批量操作")
def task_pack(fm: FolderManager, ui=None):
    r = ask_values(ui, "按后缀打包", [
        {"key": "ext", "label": "要打包的后缀", "default": ".pdf"},
    ])
    if not r:
        return OpResult(message="已取消")
    return fm.pack_by_ext(r["ext"])
```

控制台若也要，在 `app/ui/main_console.py` 菜单加一行编号、加一个 `elif` 分支调用
`fm.pack_by_ext(...)` 即可。最后别忘了在 `app/common/help_doc.py` 的 `DOC_MD` 里补说明，
否则新功能不会出现在【📖 使用说明】里。

---

*{APP_NAME} v2.4 · 本手册随程序内置，可用界面上的「导出 HTML」单独分发*
"""


# ==================== 纯文本版（控制台） ====================
def get_plain_text(width: int = 78) -> str:
    """把 Markdown 转成控制台友好的纯文本（剥掉 markdown 记号，表格降级为对齐文本）"""
    out: List[str] = []
    for raw in DOC_MD.split("\n"):
        line = raw.rstrip()
        if line.startswith("|") and line.endswith("|"):
            cells = [c.strip() for c in line.strip("|").split("|")]
            if all(set(c) <= set("-: ") for c in cells):      # 分隔行，丢掉
                continue
            out.append("  " + "  │  ".join(cells))
        elif line.startswith("```"):
            out.append("  " + "─" * (width - 4))
        elif line.startswith("# "):
            out.append("=" * width)
            out.append(line[2:].center(width - 4))
            out.append("=" * width)
        elif line.startswith("## "):
            out.append("")
            out.append("━" * width)
            out.append("  " + line[3:])
            out.append("━" * width)
        elif line.startswith("### "):
            out.append("")
            out.append("  ── " + line[4:])
        elif line.startswith("> "):
            out.append("  │ " + line[2:])
        elif line.startswith("- ") or line.startswith("* "):
            out.append("    • " + line[2:])
        elif line[:2].strip().rstrip(".").isdigit() and ". " in line[:5]:
            out.append("    " + line)
        else:
            out.append(line)
    return "\n".join(out)


def print_help_paged(page_size: int = 28):
    """控制台分页打印，每页 page_size 行，回车翻页，q 直接退出"""
    lines = get_plain_text().split("\n")
    total_pages = (len(lines) + page_size - 1) // page_size
    page = 0
    while True:
        seg = lines[page * page_size:(page + 1) * page_size]
        print("\n".join(seg))
        if (page + 1) >= total_pages:
            print("\n  —— 手册结束 ——")
            break
        try:
            key = input(f"\n  [第 {page + 1}/{total_pages} 页] 回车=下一页  q=退出：").strip().lower()
        except (KeyboardInterrupt, EOFError):
            print()
            break
        if key == "q":
            break
        page += 1


# ==================== HTML 导出（单文件自带样式） ====================
_CSS = """
:root{--fg:#24292f;--mut:#57606a;--bd:#d0d7de;--bg:#fff;--code:#f6f8fa;--acc:#0969da}
*{box-sizing:border-box}
body{margin:0;padding:0;background:#fff;color:var(--fg);
 font:15px/1.75 -apple-system,"Segoe UI","Microsoft YaHei","PingFang SC",sans-serif}
.wrap{max-width:900px;margin:0 auto;padding:48px 32px 80px}
h1{font-size:28px;border-bottom:2px solid var(--bd);padding-bottom:.4em}
h2{font-size:21px;margin-top:2.2em;padding-bottom:.35em;border-bottom:1px solid var(--bd)}
h3{font-size:17px;margin-top:1.8em}
table{border-collapse:collapse;width:100%;margin:1em 0;font-size:14px}
th,td{border:1px solid var(--bd);padding:8px 12px;text-align:left;vertical-align:top}
th{background:var(--code);font-weight:600}
tr:nth-child(even) td{background:#fafbfc}
code{background:var(--code);border:1px solid var(--bd);border-radius:4px;
 padding:.15em .4em;font:13px/1.5 Consolas,"Cascadia Mono",monospace}
pre{background:var(--code);border:1px solid var(--bd);border-radius:6px;
 padding:14px 16px;overflow:auto;font:13px/1.6 Consolas,monospace}
pre code{background:none;border:none;padding:0}
blockquote{margin:1em 0;padding:.6em 1em;border-left:4px solid var(--acc);
 background:#f0f6ff;color:var(--mut)}
hr{border:none;border-top:1px solid var(--bd);margin:2em 0}
ul,ol{padding-left:1.6em}
li{margin:.3em 0}
strong{font-weight:600}
em{color:var(--mut)}
.tip{position:fixed;right:24px;bottom:24px;background:var(--acc);color:#fff;
 border:none;border-radius:20px;padding:9px 18px;font-size:13px;cursor:pointer;
 box-shadow:0 3px 10px rgba(9,105,218,.35)}
@media print{.tip{display:none}body{font-size:12px}.wrap{padding:0}}
"""

def _inline(text: str) -> str:
    """行内 markdown → HTML"""
    import re
    text = html.escape(text)
    text = re.sub(r"`([^`]+)`", r"<code>\1</code>", text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<![\w*])\*([^*]+)\*(?![\w*])", r"<em>\1</em>", text)
    return text


def export_html(path: str) -> str:
    """导出单文件 HTML（内嵌 CSS，离线可读、可直接打印）"""
    body: List[str] = []
    in_code = False
    in_table = False
    list_tag = None          # 当前打开的列表标签：ul / ol / None
    for raw in DOC_MD.split("\n"):
        line = raw.rstrip()
        if line.startswith("```"):
            if list_tag:
                body.append(f"</{list_tag}>")
                list_tag = None
            if in_code:
                body.append("</code></pre>")
                in_code = False
            else:
                body.append("<pre><code>")
                in_code = True
            continue
        if in_code:
            body.append(html.escape(raw) if raw.strip() else "")
            continue
        if line.startswith("|") and line.endswith("|"):
            if list_tag:
                body.append(f"</{list_tag}>")
                list_tag = None
            cells = [c.strip() for c in line.strip("|").split("|")]
            if all(set(c) <= set("-: ") for c in cells):
                continue
            if not in_table:
                body.append("<table>")
                in_table = True
                body.append("<tr>" + "".join(f"<th>{_inline(c)}</th>" for c in cells) + "</tr>")
            else:
                body.append("<tr>" + "".join(f"<td>{_inline(c)}</td>" for c in cells) + "</tr>")
            continue
        if in_table:
            body.append("</table>")
            in_table = False
        if not line.strip():
            if list_tag:
                body.append(f"</{list_tag}>")
                list_tag = None
            continue

        is_ul = line.startswith("- ") or line.startswith("* ")
        is_ol = line[:2].strip().rstrip(".").isdigit() and ". " in line[:5]
        if is_ul or is_ol:
            want = "ul" if is_ul else "ol"
            if list_tag != want:
                if list_tag:
                    body.append(f"</{list_tag}>")
                body.append(f"<{want}>")
                list_tag = want
            text = line[2:] if is_ul else line.split(". ", 1)[1]
            body.append(f"<li>{_inline(text)}</li>")
            continue

        if list_tag:
            body.append(f"</{list_tag}>")
            list_tag = None

        if line.startswith("### "):
            body.append(f"<h3>{_inline(line[4:])}</h3>")
        elif line.startswith("## "):
            body.append(f"<h2>{_inline(line[3:])}</h2>")
        elif line.startswith("# "):
            body.append(f"<h1>{_inline(line[2:])}</h1>")
        elif line.startswith("> "):
            body.append(f"<blockquote>{_inline(line[2:])}</blockquote>")
        elif line.startswith("---"):
            body.append("<hr>")
        else:
            body.append(f"<p>{_inline(line)}</p>")
    if in_table:
        body.append("</table>")
    if list_tag:
        body.append(f"</{list_tag}>")
    if in_code:
        body.append("</code></pre>")

    doc = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{APP_NAME} {APP_VERSION} 使用说明</title>
<style>{_CSS}</style>
</head>
<body>
<div class="wrap">
{chr(10).join(body)}
</div>
<button class="tip" onclick="window.print()">打印 / 存为 PDF</button>
</body>
</html>"""
    with open(path, "w", encoding="utf-8") as f:
        f.write(doc)
    return path


def export_markdown(path: str) -> str:
    """导出原始 Markdown"""
    with open(path, "w", encoding="utf-8") as f:
        f.write(DOC_MD)
    return path


def default_export_path(ext: str) -> str:
    try:
        from app.common.resource_path import data_path
        folder = os.path.dirname(data_path("_"))
    except Exception:                                    # pragma: no cover
        folder = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(folder, f"{APP_NAME}{APP_VERSION}_使用说明.{ext}")

# 把正文里的占位符替换为实际名称/版本（正文用原始字符串书写，避免正则里的 \d 被转义）
DOC_MD = DOC_MD.replace("{APP_NAME}", APP_NAME).replace("v2.4", APP_VERSION)
