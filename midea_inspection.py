# -*- coding: utf-8 -*-
"""
美的 GSC「送货单打印及质检录入」→ 维护送货检验 自动填表（全新版入口，替代按键精灵 .Q）

本文件是启动入口与旧接口兼容层；核心代码在 midea_core/ 包里按职责分成多个模块：
  midea_core/paths.py          路径（打包态/源码态）
  midea_core/constants.py      页面地址与业务常量
  midea_core/console.py        日志、控制台与致命错误
  midea_core/credentials.py    账号读取 / DPAPI 凭据加密
  midea_core/config.py         规格表读取、组织解析与统计
  midea_core/browser.py        Chrome 9222 连接与标签页选择
  midea_core/dialogs.py        页面弹窗守卫与安全点击
  midea_core/query.py          查询页筛选、默认日期、QueryCapture
  midea_core/history.py        Chrome 历史记录里的检验表链接
  midea_core/form.py           检验表填值、校验与提交
  midea_core/platform_items.py 只读打开检验表 / 抓取平台计量项目
  midea_core/session.py        页面状态检测、自动登录、进入模块
  midea_core/ledger.py         台账 CSV 追加（文件锁）
  midea_core/runner.py         单组织流程 one_order / fill_only / 批次 / 挂机循环
  midea_core/picker.py         启动界面（Tk）
  midea_core/cli.py            命令行、维护命令与 main
  midea_core/bootstrap.py      启动引导（控制台初始化 + 异常兜底）

打包形态保持不变：midea_inspection.exe 只做引导，运行同目录的 midea_inspection.py；
改脚本或 midea_core/ 下的模块后直接重跑 exe 即生效，无需重新打包。
项目根目录的 spec_editor.py、material_specs.json、picker_test_hooks.py 仍按原方式被调用。
"""
from __future__ import annotations

import importlib
import sys
from pathlib import Path

_THIS_DIR = Path(__file__).resolve().parent
if str(_THIS_DIR) not in sys.path:
    sys.path.insert(0, str(_THIS_DIR))

# 兼容旧版 `import midea_inspection as mi` 的读取方式：按需从各子模块取属性，
# 不在这里复制值，因此模块内的运行状态（如 _DEFAULT_DATES、_STDOUT_USABLE）始终是实时的。
_MODULE_NAMES = (
    "paths", "constants", "console", "credentials", "config", "browser", "dialogs",
    "query", "history", "form", "ledger", "platform_items", "session", "session_coord",
    "runner", "parallel_run", "single_instance", "picker", "account_ui", "about_dialog",
    "ui_clipboard", "diagnostics", "editor_archive", "editor_export", "doctor", "failures",
    "progress_ui", "ledger_ui", "settings_ui", "update_check", "cli", "bootstrap",
)


def __getattr__(name):
    if name.startswith("__"):
        raise AttributeError(name)
    for mod_name in _MODULE_NAMES:
        mod = importlib.import_module("midea_core." + mod_name)
        if hasattr(mod, name):
            return getattr(mod, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__():
    names = set(globals())
    for mod_name in _MODULE_NAMES:
        mod = importlib.import_module("midea_core." + mod_name)
        names.update(n for n in vars(mod) if not n.startswith("__"))
    return sorted(names)


if __name__ == "__main__":
    from midea_core import bootstrap

    bootstrap.run()