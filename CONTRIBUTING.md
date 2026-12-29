# 贡献指南

感谢参与改进。提交代码前请确认：

1. 先创建 Issue 描述需求或问题，较大改动请先讨论方案；
2. 不要提交任何真实凭据、Cookie、登录态、平台存档、台账或业务敏感数据；
3. 保持现有模块结构：业务逻辑放在 `midea_core/`，启动界面逻辑放在 `midea_core/picker.py`，规格编辑器按职责放在 `editor_core.py`（+ `editor_core_validate.py` / `editor_core_config.py`） / `editor_batch.py` / `editor_dialogs.py`（+ `editor_dialogs_base.py` / `editor_dialogs_material.py` / `editor_dialogs_org.py` / `editor_dialogs_set.py`） / `editor_items_panel.py`（+ `editor_items_panel_ui.py` / `editor_items_panel_fetch.py` / `editor_items_panel_batch.py` / `editor_items_panel_tools.py`） / `editor_app.py`（主界面入口）与 `editor_app_ui.py` / `editor_app_left.py` / `editor_app_materials.py` / `editor_app_rows.py` / `editor_app_io.py`（主界面 mixin）（`spec_editor.py` 仅作入口与兼容导出，改动时这些文件须保持同一目录）；新增依赖请同步到 `requirements.txt` / `requirements-dev.txt`；
4. 修改后先在本地运行自检：

   ```powershell
   python selftest.py
   ```

   自检覆盖纯逻辑、配置校验、存档锁、主程序回归、架构检查、UI 自动化冒烟等；全部通过后再提交；
5. 若修改打包相关文件（`tools/`、`scripts/build.ps1`、`build.bat`、`VERSION`），请实际运行 `build.bat` 验证单文件 exe 可以生成并启动；
6. 提交信息建议使用清晰的动词开头，例如 `feat: 平台项目支持一键生成行规格`、`fix: 修复导出文件名非法字符`；
7. 行为变更请同步更新 `README.md`、`docs/使用说明.txt` 与 `CHANGELOG.md`。

## 开发环境

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
python selftest.py
```