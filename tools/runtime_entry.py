# -*- coding: utf-8 -*-
"""PyInstaller 运行时入口：只打包 Python 解释器、tkinter 与 playwright 驱动。

业务代码（midea_inspection.py、midea_core、spec_editor.py）不内嵌进 exe，
由 exe 启动后运行同目录的外部 .py 文件，便于升级与排查。
"""
from __future__ import annotations

import runpy
import sys
from pathlib import Path

# 这些导入用于让 PyInstaller 收集 tkinter / sqlite3 / playwright 驱动（业务代码不会用到这里的引用）
import sqlite3  # noqa: F401
import tkinter  # noqa: F401
import tkinter.filedialog  # noqa: F401
import tkinter.font  # noqa: F401
import tkinter.messagebox  # noqa: F401
import tkinter.ttk  # noqa: F401
import playwright.sync_api  # noqa: F401  # 触发 playwright 的 PyInstaller hook，收集 node 驱动


def _show_fatal(msg: str) -> None:
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, msg, "美的平台自动填质检报告", 0x10)
    except Exception:
        try:
            sys.stderr.write(msg + "\n")
        except Exception:
            pass


def main() -> None:
    base = Path(sys.executable).resolve().parent
    entry = base / "midea_inspection.py"
    if not entry.is_file():
        _show_fatal(
            "找不到同目录的 midea_inspection.py：\n%s\n\n"
            "请把完整的程序文件放在 midea_inspection.exe 同一目录后再运行。" % base
        )
        raise SystemExit(1)
    if str(base) not in sys.path:
        sys.path.insert(0, str(base))
    try:
        runpy.run_path(str(entry), run_name="__main__")
    except SystemExit:
        raise
    except Exception as exc:
        _show_fatal("程序启动失败：%s: %s" % (type(exc).__name__, exc))
        raise SystemExit(1)


if __name__ == "__main__":
    main()