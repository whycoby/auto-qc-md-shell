# -*- coding: utf-8 -*-
"""进程启动引导：准备 stdout/stderr（GUI 子系统 exe 的控制台附着/空流），再交给 cli.main。"""
from __future__ import annotations

import sys

from . import cli, console


def run():
    """入口脚本调用：初始化控制台流 → 执行主流程 → 未捕获异常弹窗/记录。"""
    console._init_console_streams()
    console.configure_stream_encoding()
    console.install_excepthooks()
    try:
        cli.main()
    except SystemExit:
        raise
    except KeyboardInterrupt:
        console.log("已中断")
        sys.exit(130)
    except Exception as exc:
        console.report_fatal_error(str(exc) or type(exc).__name__, exc=exc)
        sys.exit(1)