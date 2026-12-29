# 美的平台自动填质检报告

面向 Windows 的 GSC「送货单打印及质检录入」辅助工具，包含 **Tk 启动界面 / 规格编辑器 / 自动填表主程序**，并提供一键构建单文件 exe 的完整源码。

> 本项目仅用于在已授权的账号与业务范围内减少重复录入工作；请遵守所在单位及平台的使用规定。

## 功能特性

- **自动填表**：连接本机 Chrome（CDP 9222），按 `material_specs.json` 的脚本集与物料规格自动完成筛选、填值、校验与提交。
- **挂机模式**：正式模式可勾选「挂机模式」，复用同一组标签页循环处理直到手动停止（`Ctrl+C` 或关闭日志窗口）；无单/异常按 `--loop-interval` 等待后重试。命令行可用 `--loop-rounds N` 指定最多运行 N 轮后自动正常结束（默认 0=不限轮数，便于巡检与受控测试）；单个标签页恢复会话失败或异常只跳过自身本轮，不影响其它标签页继续处理剩余组织。
- **多标签并行填表**：启动界面可选「并行标签页」1–10（默认 1 串行），同一 Chrome 内多个独立专用标签页按「库存组织 + 物料」共享认领任务并行填表，每组织 `--max` 名额共享且不超限；多标签共用一次预登录（会话就绪标记 + 引导锁，其余标签页直接复用登录态），解析页面改用短轮询条件就绪，避免固定等待。
- **规格编辑器**：管理脚本集、物料与行规格，支持：
  - 复制 / 粘贴 / 剪切 / 全选与右键菜单，支持从 Excel 粘贴多行行规格；
  - 撤销 / 重做（30 步快照）；
  - 平台计量校验项目拉取、单物料导出 Excel、本组批量导出 Excel、批量「刷新过期」与「拉取未存档」（「拉取未存档」只补当前脚本集/拉取组织下还没有成功本地存档的物料，已有档案的跳过；两者均可取消）；批量拉取支持右栏「并行标签页」1–10（默认 1，1=串行；不记忆，每次打开默认 1）：同一个 Chrome 内多个独立专用标签页并行 + 每个通道复用单个 `midea_inspection.exe` 进程；全部任务放入共享队列（`jobs_all.json` + `claims` 原子认领锁），各通道先做自己的轮转分片，做完后自动认领其它通道尚未开始的物料——先跑完的标签页会继续分担剩余任务，不提前空闲退出，且同一物料不会被重复拉取；结果延迟合并写回存档并节流刷新界面，取消/超时/异常统一收尾；Chrome 历史索引进程内缓存、检验表条件就绪短轮询、存档只读缓存减少重复解析；查询页筛选条件按需增量更新（首次进入同一标签页文档整体清除一次建立基线，之后包括逐个物料拉取在内只修改有差异的筛选项）；同一物料对应多个库存组织时先查当前组织，明确没找到再依次查其余关联组织，全部没找到才继续下一个物料（登录/网络/页面等真实错误不触发回退）；
  - **「生成行规格」**：按平台项目顺序一键生成 / 覆盖当前物料行规格；
  - 平台账号与全局设置入口统一在启动界面（顶部「平台账号」条状输入条、右上角「全局设置」），编辑器内不再有账号输入条与「全局设置…」按钮；
  - 平台存档 TTL / 旧格式提示与「刷新过期」批量刷新。
- **启动界面**：三种运行模式（干跑 / 调试填表 / 正式提交）、组织勾选、挂机模式、并行标签页数（1–10，默认 1；调试填表固定 1）、平台账号条、关于 / 诊断入口。
- **单文件交付**：`build.bat` 一键构建单文件 exe（GSC 图标、首次释放到本机用户目录）；单文件版把物料填表数据 `material_specs.json` 外置到 exe 同目录，外置规格表的定位、首次生成、旧版迁移和不可写回退统一由 `midea_core/paths.py` 处理（启动器只传单文件 exe 所在目录），异机迁移只需拷贝「exe + material_specs.json」，编辑保存直接写外部文件，升级不覆盖已有外部规格。
- **页面自检 `--doctor`**：只读校验查询页（及 `--doctor-item` 指定检验表）关键元素，输出 JSON 报告，平台改版时快速定位失效项。
- **失败清单与重跑**：失败项写入 `failed_items.json` 并自动截屏到 `logs/shots/`；`--retry-failed` 只重跑失败项、`--clear-failed` 清空；启动界面可勾选「仅重跑上次失败项」。
- **并行进度面板**：并行填表时独立窗口按标签页显示状态、组织、物料与完成单数；串行/并行一次性运行结束提示音。
- **台账查看与导出**：启动界面「台账查看」筛选 `ledger.csv`、导出 Excel/CSV。
- **全局设置入口**：启动界面「全局设置」编辑检验员 / 批次后缀 / 更新源。
- **更新检查**：`--check-update <共享目录|update.json|URL>` 比对版本，只提示不覆盖。
- **开发目录构建**：`build.ps1 -OneDir` 输出可直接运行的 payload 目录（冷启动更快、改脚本即生效）。
- **日志与诊断**：本地轮转日志（2MB × 3，自动脱敏密码），一键导出诊断 zip（不含 `credentials.json`）。
- **单实例保护**：避免多个实例同时写台账或操作浏览器配置。
- **凭据安全**：支持环境变量、明文 `credentials.json` 或 Windows DPAPI 加密；仓库不包含任何真实账号。

## 目录结构

```text
代码版/
├─ build.bat                    # Windows 一键编译入口（双击运行）
├─ scripts/build.ps1            # 一键编译脚本：自检 → PyInstaller 运行引擎 → 打包 payload → 编译单文件 exe
├─ tools/runtime_entry.py       # PyInstaller 运行时入口（只打包解释器 / tkinter / playwright 驱动）
├─ tools/Launcher.cs            # 单文件启动器源码（自动释放 payload 到本机用户目录）
├─ midea_core/                  # 主程序核心包（登录会话、查询、填表、挂机循环、界面、日志等；含 picker_ui.py 启动界面窗口类、ui_common.py 界面公共工具）
├─ spec_editor.py               # 规格编辑器入口/兼容层（统一导出下列编辑器模块）
├─ editor_core.py               # 编辑器核心：常量、校验、配置读写、存档接口与公共小工具
├─ editor_core_validate.py      # 编辑器校验（从 editor_core 拆出）：字段/配置校验与序列化
├─ editor_core_config.py        # 编辑器配置（从 editor_core 拆出）：配置读写、历史备份、UI 偏好与窗口几何
├─ editor_batch.py              # 编辑器后台任务：midea_inspection 调用、并行批次拉取与进程清理
├─ editor_dialogs.py            # 编辑器弹窗：物料/组织/脚本集/平台组织管理（兼容导出层）
├─ editor_dialogs_base.py       # 编辑器弹窗公共部分：BaseDialog 与表单/按钮辅助
├─ editor_dialogs_material.py   # 编辑器弹窗：新增/编辑物料
├─ editor_dialogs_org.py        # 编辑器弹窗：组织编辑/平台组织/组织管理/打开检验表组织选择
├─ editor_dialogs_set.py        # 编辑器弹窗：脚本集编辑与管理
├─ editor_items_panel.py        # 编辑器右栏：平台计量校验项目面板与批量存档（入口与公共方法）
├─ editor_items_panel_ui.py     # 编辑器右栏 mixin：界面构建、状态与详情显示
├─ editor_items_panel_fetch.py  # 编辑器右栏 mixin：数据访问、单条拉取与上下文同步
├─ editor_items_panel_batch.py  # 编辑器右栏 mixin：批量拉取调度
├─ editor_items_panel_tools.py  # 编辑器右栏 mixin：导出、生成行规格与行数核对
├─ editor_app.py                # 编辑器主界面入口：SpecEditorApp（继承下列 mixin）、open_embedded 与 main
├─ editor_app_ui.py             # 编辑器界面 mixin：窗口/顶栏/状态栏/快捷键等
├─ editor_app_left.py           # 编辑器左栏 mixin：组织/脚本集/物料列表
├─ editor_app_materials.py      # 编辑器物料 mixin：物料增删改与规格编辑
├─ editor_app_rows.py           # 编辑器行规格 mixin：行表增删改/排序/校验
├─ editor_app_io.py             # 编辑器读写 mixin：加载/保存/导入导出/撤销重做
├─ midea_inspection.py          # 入口与旧接口兼容层
├─ gsc_common.py                # 共用常量
├─ picker_test_hooks.py         # 启动界面自动化测试钩子
├─ selftest.py / selftest_parts/# 自检与 UI 冒烟测试（605 项检查）
├─ material_specs.json          # 规格表（不入库，已被 .gitignore 忽略；首次运行自动生成默认配置，可在编辑器中修改）
├─ user_data_rules.txt          # 单文件升级时保留本机用户数据的规则
├─ config/credentials.example.json
├─ assets/gsc_icon.ico
├─ docs/使用说明.txt
├─ docs/先看我-新手三步.txt
├─ VERSION                      # 版本号（x.y.z.w，写入单文件 exe 版本信息）
├─ requirements.txt             # 构建依赖（playwright、pyinstaller）
├─ requirements-dev.txt         # 开发/自检附加依赖（openpyxl）
└─ .github/workflows/           # GitHub Actions：自检与手动构建
```

## 环境要求

- Windows 10 / 11（x64）
- **Google Chrome**（运行程序时使用；无需安装 Playwright 浏览器）
- **Python 3.10 及以上**（推荐 3.11–3.14，安装时勾选 `Add Python to PATH` 与 `tcl/tk`）
- **.NET Framework 4.x**（Windows 自带 `csc.exe`，用于编译单文件启动器）
- 首次一键构建需联网安装 Python 依赖（`playwright`、`pyinstaller`）

## 一键编译

在 Windows 上双击仓库根目录的 **`build.bat`**，或在终端执行：

```bat
build.bat
```

脚本会自动完成：

1. 查找 Python 3，创建 `.venv` 并安装 `requirements.txt`；
2. 运行 `selftest.py` 自检；
3. 用 PyInstaller 构建运行引擎 `midea_inspection.exe`（onedir，内含 tkinter / sqlite3 / playwright 驱动）；
4. 整理 payload（业务 `.py`、配置、图标、说明文档、运行引擎）；
5. 生成 `payload.zip`，计算 payload 版本号并写入 `Launcher.cs` 临时副本；
6. 用 Windows 自带 `csc.exe` 编译单文件启动器。

成功后输出位于：

```text
dist\美的平台自动填质检报告-单文件.exe
```

双击该 exe 即可运行：首次运行会释放到 `%LOCALAPPDATA%\MideaInspection`，升级时按 `user_data_rules.txt` 保留本机凭据、规格、平台存档与台账等用户数据。

### 构建参数

`build.bat` 支持透传以下参数：

| 参数 | 说明 |
| --- | --- |
| `-SkipTests` | 跳过自检（仅调试构建脚本时使用） |
| `-NoVenv` | 不创建 `.venv`，直接使用当前 Python（需已安装 `requirements.txt` 依赖） |
| `-Python <路径>` | 指定 Python 解释器路径 |

示例：

```bat
build.bat -SkipTests
```

环境变量：

- `MIDEA_BUILD_PYTHON`：指定构建用 Python 路径；
- `MIDEA_NO_PAUSE=1`：构建结束不等待按键（适合 CI）。

### 平台账号 / 凭据

仓库**不包含**真实 `credentials.json`。

- 直接构建：使用空模板 `config/credentials.example.json`，启动程序后在启动界面顶部「平台账号」输入条录入即可；
- 希望打包时内置账号：在仓库根目录创建 `credentials.json`（已被 `.gitignore` 忽略），再执行 `build.bat`，脚本会将其打入 payload；请勿提交到 Git；
- 启动界面录入账号时，Windows 上新保存默认 DPAPI 加密（仅本机当前用户可解），界面勾选「加密保存」可切换；已有明文文件保存时沿用明文，便于随文件夹拷贝分发后再在本机加密；
- 也可用环境变量 `MIDEA_GSC_USER` / `MIDEA_GSC_PASS`，或执行 `midea_inspection.exe --encrypt-credentials` 使用 Windows DPAPI 加密保存；命令行 `--password` 已弱化，推荐 `--password-stdin` 从标准输入读取密码。

## 源码运行与自检

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
python selftest.py
python midea_inspection.py --gui
```

- 源码模式同样需要本机已安装 Chrome 与 `playwright` Python 包。
- 自检不需要联网、不修改真实配置；存在 `openpyxl` 时会额外做真实 xlsx 加载校验。
- 设置 `MIDEA_SELFTEST_COM=1` 时，在装有 Excel/WPS 的 Windows 上会额外用 COM 打开导出的 xlsx 验证；没有 Excel/WPS 或未设置该变量时自动跳过。
- 在无 Tk 环境（如部分 Linux 容器）下，UI 冒烟测试会自动跳过。

## 配置说明

| 路径 | 说明 |
| --- | --- |
| `material_specs.json` | 脚本集、库存组织映射、物料与行规格配置（不入库，已被 `.gitignore` 忽略）；编辑器保存前会自动备份。顶层可选 `settings`（`inspector` 检验员、`batch_suffix` 批次后缀，默认 张三 / 01P06），可在启动界面「全局设置」维护 |
| `credentials.json` | 平台账号密码（明文或 DPAPI 加密），已被 `.gitignore` 忽略 |
| `platform_items.json` | 平台计量校验项目本地存档（运行后生成，已被忽略） |
| `ledger.csv` | 提交台账（运行后生成，已被忽略） |
| `.chrome-bot/` | Chrome 登录态目录（运行后生成，已被忽略） |
| `logs/midea.log` | 运行日志（自动轮转与脱敏，已被忽略） |

单文件升级时保留本机数据的规则在 `user_data_rules.txt`，每行一条，支持 `*` 与 `?` 通配符。

## 版本与诊断

- 版本号维护在 `VERSION`，构建时写入单文件 exe 的 `FileVersion` / `AssemblyVersion`；
- payload 版本由 `payload.zip` 的 SHA-256 前 12 位生成，写入启动器 `.payload_version`；
- 程序启动界面右上角「关于 / 诊断」可查看版本、配置与存档摘要，并导出不含凭据的诊断 zip。

## GitHub Actions

- `.github/workflows/ci.yml`：推送与 PR 时在 `windows-latest` 运行 `python selftest.py`；
- `.github/workflows/build.yml`：手动触发（`workflow_dispatch`），执行 `build.bat` 并上传单文件 exe 构建产物。

## 常见问题

- **提示找不到 Python / tkinter**：安装 [python.org](https://www.python.org/downloads/windows/) 官方 Python 3.10+，安装时保持勾选 `tcl/tk and IDLE` 与 `Add python.exe to PATH`。
- **pip 安装慢或失败**：可先配置国内镜像，例如 `pip config set global.index-url https://pypi.tuna.tsinghua.edu.cn/simple`，再重新运行 `build.bat`。
- **提示找不到 csc.exe**：确认系统为 Windows 10/11 且存在 `C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe`；精简版系统可能需要安装 .NET Framework 4.x。
- **首次构建约 1–3 分钟**：PyInstaller 需要打包 playwright 驱动（`node.exe`），属于正常耗时。
- **杀毒软件拦截**：单文件启动器会释放并运行 Python 运行时，首次运行如被拦截请添加信任。

## 许可证

[MIT License](LICENSE)