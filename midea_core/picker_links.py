# -*- coding: utf-8 -*-
"""启动界面右上角的辅助链接回调（全局设置 / 台账查看）；绑定到 _OrgPickerUI 上以控制 picker.py 体积。"""
from __future__ import annotations

from .console import log


def on_edit_settings(self):
    """「全局设置」：编辑 material_specs.json 顶层 settings（检验员 / 批次后缀 / 更新源）。"""
    try:
        from . import settings_ui
    except Exception as exc:
        log(f"无法加载全局设置窗口: {type(exc).__name__}: {exc}")
        return

    def _saved(msg):
        log(msg)
        try:
            self._refresh_from_config()
        except Exception:
            pass

    try:
        settings_ui.open_settings_dialog(self.root, self.fam, on_saved=_saved)
    except Exception as exc:
        log(f"打开全局设置窗口失败: {type(exc).__name__}: {exc}")


def on_view_ledger(self):
    """「台账查看」：只读查看 ledger.csv 并支持筛选/导出 Excel。"""
    try:
        from . import ledger_ui
        ledger_ui.open_ledger_window(self.root, self.fam)
    except Exception as exc:
        log(f"打开台账查看窗口失败: {type(exc).__name__}: {exc}")


def failed_count(self=None):
    """失败清单条数（启动界面「仅重跑上次失败项」复选框显示用；读取失败按 0）。"""
    try:
        from . import failures
        return len(failures.load())
    except Exception:
        return 0
