# -*- coding: utf-8 -*-
"""主程序窗口图标：给 Tk 根窗口与所有 Toplevel 弹窗统一带上 GSC 平台图标。
实现已统一到 midea_core.ui_common，本模块保留为兼容转发。"""
from __future__ import annotations

from .ui_common import (  # noqa: F401
    apply_window_icon,
    gsc_icon_path,
    install_toplevel_icon_hook,
    safe_iconbitmap as _safe_iconbitmap,
)
