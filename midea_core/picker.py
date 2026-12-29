# -*- coding: utf-8 -*-
"""Tk 启动界面 / 组织勾选窗口（三种运行模式、挂机选项、规格表编辑器入口、测试钩子）。
界面控件与事件回调类 _OrgPickerUI 在 midea_core.picker_ui；本模块保留入口函数与兼容导出。"""
from __future__ import annotations

import os
import sys
from collections import OrderedDict

from . import config as config_mod
from . import paths
from . import account_bar
from . import window_icon
from .ui_common import (apply_tk_dpi_scaling, enable_dpi_awareness,
                        pick_font_family as _pick_font_family, ui_px)
from .browser import _cdp_alive, find_chrome
from .config import (CONFIG_LOAD_ERRORS, load_config, org_display, parse_org_list,
                     picker_catalog, spec_stats_text)
from .console import log
from .constants import (LOOP_IDLE_INTERVAL, MAX_ORDERS_CHOICES, PARALLEL_TABS_MAX,
                        clamp_parallel_tabs)
from . import credentials as credentials_mod
from .credentials import credentials_help_text
from .picker_ui import (  # noqa: F401  (兼容导出)
    MODE_STYLES, PK_ACCENTS, PK_BADGE_BG, PK_BADGE_FG, PK_BG, PK_BLUE, PK_BLUE_HOVER,
    PK_BTN_ACTIVE_BG, PK_BTN_ACTIVE_FG, PK_BTN_BORDER, PK_BTN_DISABLED_FG, PK_CARD,
    PK_DEBUG_NOTE, PK_DRY_BG, PK_DRY_BORDER, PK_DRY_FG, PK_FOOT_FG, PK_HINT, PK_INK,
    PK_LINE, PK_LIVE_BG, PK_LIVE_BORDER, PK_LIVE_BTN, PK_LIVE_BTN_HOVER, PK_LIVE_FG,
    PK_MUTED, PK_ROW_CHECKED, PK_ROW_HOVER, PK_RUN_DISABLED_DRY, PK_RUN_DISABLED_LIVE,
    PK_TEXT2, PK_WHITE, _OrgPickerUI, picker_preflight_warnings,
)

try:  # 启动界面所需（tkinter 随标准 Python / exe 自带）；缺失时仅图形界面不可用，命令行功能不受影响
    import tkinter as tk
    import tkinter.font as tkfont
    import tkinter.ttk as ttk
    import tkinter.messagebox as messagebox
    _TK_IMPORT_ERROR = None
except Exception as _tk_exc:  # pragma: no cover
    tk = tkfont = ttk = messagebox = None
    _TK_IMPORT_ERROR = _tk_exc


def _apply_window_icon(win):
    """给 Tk 窗口设置 GSC 平台图标（找不到 gsc_icon.ico 或设置失败时静默忽略）。"""
    window_icon.apply_window_icon(win)


def install_toplevel_icon_hook(root=None):
    """让此后创建的 Toplevel 弹窗都带上主程序图标（见 midea_core.window_icon）。"""
    window_icon.install_toplevel_icon_hook(root)


def _org_picker(config, dry_run=False, max_orders=1, fill_only=False, interactive=False, loop=False, parallel_tabs=1):
    """弹出本机 Tk 选择窗口（不建服务器、不联网，随 exe 自带运行库，任何 Windows 机器通用）。
    interactive=False：--pick-org，只勾选库存组织，模式/数量/挂机/并行标签页沿用命令行参数；
    interactive=True ：双击 exe / --gui 的启动界面，同时选择运行模式（正式 / 干跑 / 调试填表）、
                      每个组织处理数量（正式模式还可勾选挂机模式）、并行标签页数量（默认 1 最多 10），
                      调试填表还需填写物料编码。
    返回 {"orgs": [...], "dry_run": bool, "max": int, "fill_only": str, "loop": bool, "parallel_tabs": int}；
    取消/无法显示窗口返回 None。
    界面控件与事件回调见 _OrgPickerUI。"""
    catalog, allowed, skipped, n_orgs = picker_catalog(config)
    if not catalog:
        if not interactive:
            log("规格表没有可执行的库存组织（orgs 映射为空或脚本集缺失），无法勾选；请用 --org 指定")
            return None
        log("规格表为空：可在启动界面点右上角「编辑规格表」→「库存组织管理」→「拉取平台组织」生成组织与物料数据；"
            "已有 material_specs.json 时放到程序同目录即可直接使用")
    if tk is None:
        log(f"无法加载图形选择窗口（tkinter 不可用: {_TK_IMPORT_ERROR}）；请改用 --org 指定组织，例如 --org INV_X07,INV_X08")
        return None
    enable_dpi_awareness()   # 须在创建第一个 Tk 之前声明 DPI 感知（高分屏防发虚）
    try:
        root = tk.Tk()
        root.withdraw()
        apply_tk_dpi_scaling(root)
        _apply_window_icon(root)
        install_toplevel_icon_hook(root)
    except Exception as exc:
        log(f"无法创建图形选择窗口: {exc}；请改用 --org 指定组织，例如 --org INV_X07,INV_X08")
        return None
    init_mode = "fill" if fill_only else ("dry" if dry_run else "live")
    init_max = int(max_orders or 0)
    if init_mode == "dry" and init_max == 0:
        log("提示: 干跑模式不提交，待处理单据不会减少，连续处理按每个组织 1 单执行")
        init_max = 1
    init_item = fill_only.strip() if isinstance(fill_only, str) else ""
    init_loop = bool(loop) and init_mode == "live"
    init_parallel = 1 if init_mode == "fill" else clamp_parallel_tabs(parallel_tabs)
    ui = _OrgPickerUI(root, config, catalog, allowed, skipped, n_orgs,
                      interactive=interactive, fill_only=fill_only,
                      init_mode=init_mode, init_max=init_max, init_item=init_item, init_loop=init_loop,
                      init_parallel=init_parallel)
    result, config = ui.run()
    picked = result.get("orgs")
    if not picked:
        log("已取消（或关闭窗口），本次不执行任何库存组织")
        return None
    log("已选本次运行的库存组织: " + "、".join(org_display(config, o) for o in picked))
    if interactive:
        mode = "fill" if result.get("fill_only") else ("dry" if result.get("dry_run") else "live")
        log(f"运行方式: {MODE_STYLES[mode][0]} · {MODE_STYLES[mode][1]}")
        if result.get("loop"):
            log("挂机模式: 开启（一轮结束后自动开始下一轮，直到手动停止或关闭窗口）")
        if mode == "fill":
            log(f"调试物料编码: {result.get('fill_only')}（只打开该物料检验表填值，不提交）")
        else:
            log("每个组织处理数量: " + ("连续（直到无待处理单据）" if not result.get("max") else f"最多 {result.get('max')} 单"))
            ptabs = clamp_parallel_tabs(result.get("parallel_tabs", 1))
            log(f"并行标签页: {ptabs} 个" + ("（串行）" if ptabs == 1 else "（同一 Chrome 多专用标签页并行处理）"))
    elif result.get("loop"):
        log("挂机模式: 开启（一轮结束后自动开始下一轮，直到手动停止或关闭窗口）")
    return result


def pick_orgs(config, dry_run=False, max_orders=1, fill_only=False, loop=False, parallel_tabs=1):
    """--pick-org：只勾选本次运行的库存组织（模式/数量/挂机/并行标签页沿用命令行参数）。返回组织列表；取消/无法显示窗口返回 []。"""
    res = _org_picker(config, dry_run=dry_run, max_orders=max_orders, fill_only=bool(fill_only),
                      interactive=False, loop=loop, parallel_tabs=parallel_tabs)
    return list(res["orgs"]) if res and res.get("orgs") else []


def pick_launch(config, parallel_tabs=1):
    """双击 exe / --gui：弹出启动界面，选择运行模式、处理数量、并行标签页数量与库存组织（右上角可进「编辑规格表」）。
    返回 {"orgs", "dry_run", "max", "fill_only", "loop", "parallel_tabs", "config"}（config 为关闭编辑器后刷新过的规格表）；
    取消/无法显示窗口返回 None。"""
    return _org_picker(config, dry_run=True, max_orders=1, fill_only="", interactive=True,
                       parallel_tabs=parallel_tabs)

from . import picker_links as _picker_links  # noqa: E402
_OrgPickerUI.on_edit_settings = _picker_links.on_edit_settings
_OrgPickerUI.on_view_ledger = _picker_links.on_view_ledger
_OrgPickerUI._failed_count = _picker_links.failed_count
