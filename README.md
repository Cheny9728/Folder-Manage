# 文件夹管理工具 v2.4

Windows 平台通用的批量文件 / 文件夹治理工具。一套底层逻辑，图形界面与控制台双端共用，
支持规则驱动自动分类、实时监控归档、目录树分析、批量复制重命名、重复文件清理、操作可撤销。

## 快速开始

```bash
pip install -r requirements.txt     # 或：pip install PyQt5 watchdog
python main.py                      # 启动器：选 GUI / 控制台 / 纯监控
```

Windows 用户直接双击 `启动.bat`。

快速启动参数：`python main.py --gui` / `--console` / `--watch`（简写 `-g` / `-c` / `-w`）。

**首次使用三件事**：选工作目录 → 配置分类规则 → 用试运行模式跑一次看预览。

## 依赖

| 功能 | 依赖 |
|---|---|
| 图形界面、规则可视化编辑器 | PyQt5 |
| 实时监控 | watchdog |
| 故障系统映射 | pandas、openpyxl（读老 .xls 另需 xlrd） |
| 控制台、核心文件操作、规则引擎 | 无（Python 3.8+ 标准库） |

## 文件构成

```
main.py                        统一启动器（保留在根目录）
app/
  core/
    core.py                    核心业务层：文件操作 + 规则引擎 + 快照撤销
    safe_regex.py              正则安全编译（超时保护 + 缓存）
    watcher.py                 实时监控 + 规则文件读写
    ext_library.py             常用扩展名库 + 自定义扩展名
    fault_mapper_core.py       故障/告警总表 ↔ 点表系统映射（pandas + openpyxl）
  ui/
    main_qt.py                 PyQt5 图形界面
    main_console.py            控制台交互版
    base_qt.py                 Qt 基础设施：后台线程、弹窗、功能注册、应用图标
    rule_editor_qt.py          规则可视化编辑器（表格增删改）
    ext_selector.py            扩展名选择器控件
  common/
    resource_path.py           开发/打包资源路径
    help_doc.py                内置使用说明（可导出 HTML/Markdown）
assets/
  icons/
    folder-ico_16x16.ico
    folder-ico_24x24.ico
    folder-ico_48x48.ico
    folder-ico_64x64.ico
分类规则.json                  规则文件，首次运行自动生成
启动.bat                       双击启动
requirements.txt               依赖清单
```

> 打包 exe 时把图标目录一起带上：`pyinstaller -F -w main.py --icon=assets/icons/folder-ico_64x64.ico --add-data "assets;assets"`
> 打包后双击 exe 默认进入 GUI；命令行仍可用 `--console` / `--watch`。

## 核心特性

- **规则驱动分类**：扩展名 + 关键词 + 正则 + 文件大小区间，命中即停，优先级可调
- **规则可视化编辑**：表格增删改、复制行、上下移、导入导出、一键校验、恢复默认
- **实时监控归档**：watchdog 监听，2 秒防抖、临时文件过滤、启动补扫、归档目录不递归
- **安全机制**：默认试运行、绝不静默覆盖（改名/中断/跳过三策略）、快照落盘可撤销
- **双端共用**：GUI 与控制台调用同一套 core 逻辑，行为完全一致
- **故障系统映射**：故障/告警总表按描述或代码匹配点表，导出所属系统与统计信息表（GUI「故障映射」分类 / 控制台菜单 22）
- **功能注册机制**：新增功能只写一个装饰器函数，按钮自动生成，不用改 UI 布局

## 查看帮助

- GUI：顶部栏【📖 使用说明】按钮 —— 左侧章节跳转、关键词过滤、导出 HTML / Markdown
- 控制台：主菜单第 21 项，分页打印
- 离线分发：`python -c "from help_doc import export_html; export_html('手册.html')"`

完整操作手册见《使用说明》界面，或本目录下的 `README_帮助手册.md`。

## 注意事项

1. 规则从上到下命中即停：精确规则（关键词/正则）放前面，兜底规则放最后
2. 首次整理重要资料建议先用「复制」而不是「移动」，跑通了再改
3. 删除空文件夹不可逆（只删空目录，不碰文件）
4. `分类规则.json` 是 UTF-8，别用老旧记事本编辑，用 VS Code / Notepad++
5. 监控随程序退出而停止；要常驻用 `python main.py --watch` 配 Windows 计划任务

## v2.4 更新

- 规则编辑器「扩展名」列改为点选：内置常用扩展名分组勾选 + 自定义扩展名新增（存入 自定义扩展名.json），也支持粘贴一串自动规范化
- 新增「故障映射」分类：故障/告警总表按描述或代码匹配点表，输出所属系统与统计信息表
- 新增多尺寸应用图标：`assets/icons` 下 16/24/48/64 四个 ico，主窗口、对话框、任务栏自动选用
- 代码按功能分层：`app/core`（业务）、`app/ui`（界面）、`app/common`（公共）；原 `python main_qt.py` 等入口改为 `python -m app.ui.main_qt`
- 修复：扩展名列过长导致规则表格横向滚动条只能整列跳动、难以拖动
- 修复：规则编辑器因日志控件初始化顺序错误无法打开的问题
