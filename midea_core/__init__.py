# -*- coding: utf-8 -*-
"""midea_core：美的 GSC 送货检验自动填表核心包。

模块划分（依赖方向自上而下，无循环导入）：
  paths / constants       路径与业务常量
  console                 日志、控制台、致命错误提示
  credentials             账号读取与 DPAPI 凭据加密
  config                  规格表读取、组织解析、统计摘要
  browser                 Chrome 启动、CDP 连接、标签页选择
  dialogs                 页面常驻弹窗守卫、安全点击
  query                   查询页筛选、默认日期、接口响应捕获
  history                 Chrome 历史记录检索检验表链接
  form                    检验表填值、弹窗处理、校验与提交
  platform_items          只读打开检验表 / 抓取平台计量项目
  session                 页面状态检测、自动登录、进入模块
  session_coord           多标签/多进程登录协调（会话就绪标记与引导锁）
  ledger                  台账 CSV 追加（跨进程文件锁）
  runner                  单组织流程、批次执行、挂机循环
  parallel_run            主流程多标签并行执行（共享认领任务、挂机复用）
  picker                  启动界面 / 组织勾选窗口（Tk）
  cli                     命令行解析、维护命令与主流程编排
  bootstrap               进程启动引导（控制台初始化与异常兜底）

模块按需懒加载：`import midea_core` 不会一次性导入 tkinter/picker/parallel_run
等重模块；首次访问 `midea_core.<模块名>` 时才导入并缓存到包命名空间。
对外入口仍是项目根目录的 midea_inspection.py（兼容层 + 启动脚本）。
"""
import importlib

_MODULE_NAMES = (
    "constants", "paths", "console", "credentials", "config", "browser", "dialogs",
    "query", "history", "form", "ledger", "platform_items", "session", "session_coord",
    "runner", "parallel_run", "picker", "cli", "bootstrap", "account_ui", "about_dialog",
    "ui_clipboard", "diagnostics", "editor_archive", "editor_export", "doctor", "failures",
    "progress_ui", "ledger_ui", "settings_ui", "update_check", "picker_links",
)

__all__ = list(_MODULE_NAMES)


def __getattr__(name):
    if name in _MODULE_NAMES:
        mod = importlib.import_module("." + name, __name__)
        globals()[name] = mod
        return mod
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__():
    return sorted(set(globals()) | set(__all__))