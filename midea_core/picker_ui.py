# -*- coding: utf-8 -*-
"""启动界面（_org_picker）的 Tk 窗口状态与回调类 _OrgPickerUI。
从 midea_core.picker 拆出；picker.py 保留入口函数与兼容导出。"""
from __future__ import annotations

import os
import re
import sys
from collections import OrderedDict

from . import config as config_mod
from . import paths
from . import account_bar
from . import settings_bar
from . import ui_kit
from .browser import _cdp_alive, find_chrome
from .config import (CONFIG_LOAD_ERRORS, load_config, org_display, parse_org_list,
                     picker_catalog, spec_stats_text)
from .console import log
from .constants import (LOOP_IDLE_INTERVAL, MAX_ORDERS_CHOICES, PARALLEL_TABS_MAX,
                        clamp_parallel_tabs)
from . import credentials as credentials_mod
from .credentials import credentials_help_text
from .ui_common import (apply_tk_dpi_scaling, enable_dpi_awareness,
                        pick_font_family as _pick_font_family, ui_px)

try:  # 启动界面所需（tkinter 随标准 Python / exe 自带）；缺失时仅图形界面不可用，命令行功能不受影响
    import tkinter as tk
    import tkinter.font as tkfont
    import tkinter.ttk as ttk
    import tkinter.messagebox as messagebox
    _TK_IMPORT_ERROR = None
except Exception as _tk_exc:  # pragma: no cover
    tk = tkfont = ttk = messagebox = None
    _TK_IMPORT_ERROR = _tk_exc

PK_WHITE = ui_kit.ON_ACCENT
PK_BG = ui_kit.BG
PK_CARD = ui_kit.CARD
PK_INK = ui_kit.INK
PK_MUTED = ui_kit.MUTED
PK_LINE = ui_kit.SEPARATOR
PK_BLUE = ui_kit.ACCENT
PK_BLUE_HOVER = ui_kit.ACCENT_HOVER
PK_ROW_HOVER = ui_kit.HOVER_BG
PK_ROW_CHECKED = ui_kit.SELECTED_BG
PK_ACCENTS = ("#2563eb", "#0d9488", "#7c3aed", "#d97706", "#db2777", "#4f46e5")
PK_HINT = ui_kit.HINT
PK_TEXT2 = ui_kit.TEXT2
PK_BTN_ACTIVE_BG = "#E8E8ED"
PK_BTN_ACTIVE_FG = ui_kit.INK
PK_BTN_DISABLED_FG = ui_kit.DISABLED_FG
PK_BTN_BORDER = ui_kit.SEPARATOR
PK_RUN_DISABLED_LIVE = ui_kit.DISABLED_BG
PK_RUN_DISABLED_DRY = ui_kit.DISABLED_BG
PK_DEBUG_NOTE = ui_kit.ACCENT
PK_BADGE_BG = ui_kit.BADGE_BG
PK_BADGE_FG = ui_kit.BADGE_FG
PK_FOOT_FG = ui_kit.MUTED
PK_LIVE_FG, PK_LIVE_BG, PK_LIVE_BORDER = ui_kit.WARNING, ui_kit.WARNING_BG, ui_kit.WARNING_BORDER
PK_LIVE_BTN, PK_LIVE_BTN_HOVER = ui_kit.ACCENT, ui_kit.ACCENT_HOVER
PK_DRY_FG, PK_DRY_BG, PK_DRY_BORDER = ui_kit.SUCCESS, "#E8F7EC", "#B7E4C3"

MODE_STYLES = OrderedDict([
    ("live", ("正式模式", "填表并提交，数据写入平台", "正式模式 · 会点提交",
              PK_LIVE_FG, PK_LIVE_BG, PK_LIVE_BORDER, PK_LIVE_BTN, PK_LIVE_BTN_HOVER, "正式模式 · 填表并提交（写入平台）")),
    ("dry", ("干跑模式", "只填表不提交", "干跑模式 · 只填表不提交",
             PK_DRY_FG, PK_DRY_BG, PK_DRY_BORDER, PK_BLUE, PK_BLUE_HOVER, "干跑模式 · 只填表，不提交")),
    ("fill", ("调试填表", "只勾 1 个组织，输入物料编码后打开检验表填值", "调试填表 · 不提交",
              PK_DRY_FG, PK_DRY_BG, PK_DRY_BORDER, PK_BLUE, PK_BLUE_HOVER, "调试填表 · 指定物料，只填不提交")),
])


def picker_preflight_warnings():
    """启动界面顶部的“一键运行”前置检查（只读、不联网；一切正常返回空列表）：
    Chrome 是否安装、账号凭据是否可用。普通用户按提示操作即可，不必看日志。"""
    warns = []
    try:
        chrome_ok = bool(find_chrome()) or _cdp_alive()
    except Exception:
        chrome_ok = True   # 检测本身异常时不误报
    if not chrome_ok:
        warns.append("未检测到 Google Chrome：请先安装 Chrome（https://www.google.com/chrome/ ），装好后再重新打开本工具。")
    cred_text = credentials_help_text()
    if cred_text:
        warns.append(cred_text.replace("\n", " "))
    return warns


def _confirm_alert(root, fam, title, lines, ok_text="确定", cancel_text="取消"):
    """Apple 风格确认弹窗（iOS alert）：圆角卡片 + 标题 + 说明行 + 胶囊按钮（左取消、右主按钮）。
    返回 True（确定）/ False（取消）。"""
    top = tk.Toplevel(root)
    top.withdraw()
    top.title("")
    top.configure(bg=ui_kit.BG)
    top.resizable(False, False)
    try:
        top.transient(root)
    except Exception:
        pass
    card = ui_kit.RoundedCard(top, fill=ui_kit.CARD, outer_bg=ui_kit.BG, padx=20, pady=18)
    card.pack(fill="both", expand=True)
    body = card.body
    tk.Label(body, text=title, bg=ui_kit.CARD, fg=ui_kit.INK,
             font=(fam, ui_kit.F_SECTION + 2, "bold"), anchor="w", justify="left").pack(fill="x")
    for ln in lines:
        tk.Label(body, text=ln, bg=ui_kit.CARD, fg=ui_kit.TEXT2,
                 font=(fam, ui_kit.F_BODY), anchor="w", justify="left", wraplength=380).pack(fill="x", pady=(8, 0))
    btns = tk.Frame(body, bg=ui_kit.CARD)
    btns.pack(fill="x", pady=(18, 0))
    result = {"ok": False}

    def _ok():
        result["ok"] = True
        top.destroy()

    def _cancel():
        top.destroy()

    ui_kit.PillButton(btns, cancel_text, _cancel, variant="ghost",
                      font=(fam, ui_kit.F_BODY), outer_bg=ui_kit.CARD, padx=14, pady=7).pack(side="left")
    ui_kit.PillButton(btns, ok_text, _ok, variant="primary",
                      font=(fam, ui_kit.F_BODY, "bold"), outer_bg=ui_kit.CARD, padx=16, pady=8).pack(side="right")
    top.bind("<Escape>", lambda e: _cancel())
    top.bind("<Return>", lambda e: _ok())
    top.protocol("WM_DELETE_WINDOW", _cancel)
    top.update_idletasks()
    w, h = max(320, top.winfo_reqwidth()), top.winfo_reqheight()
    try:
        px, py = root.winfo_rootx(), root.winfo_rooty()
        pw, ph = max(1, root.winfo_width()), max(1, root.winfo_height())
        x = max(0, px + (pw - w) // 2)
        y = max(0, py + (ph - h) // 2)
    except Exception:
        x, y = 100, 100
    top.geometry(f"{w}x{h}+{x}+{y}")
    top.deiconify()
    try:
        top.grab_set()
        top.lift()
        top.focus_force()
    except Exception:
        pass
    top.wait_window()
    return result["ok"]


class _OrgPickerUI:
    """启动界面（_org_picker）的 Tk 窗口状态与回调。
    原先全部写在 692 行的 _org_picker 里；拆成类后每块界面/每类事件各是一个短方法，便于维护与测试。"""

    def __init__(self, root, config, catalog, allowed, skipped, n_orgs, *,
                 interactive=False, fill_only=False, init_mode="dry", init_max=1, init_item="", init_loop=False,
                 init_parallel=1):
        self.root = root
        self.config = config
        self.catalog = catalog
        self.allowed = allowed
        self.skipped = skipped
        self.n_orgs = n_orgs
        self.interactive = interactive
        self.fill_only = fill_only
        self.init_mode = init_mode
        self.init_max = init_max
        self.init_item = init_item
        self.init_loop = bool(init_loop) and init_mode == "live"
        self.init_parallel = clamp_parallel_tabs(init_parallel)
        self.result = {"orgs": None, "parallel_tabs": self.init_parallel}
        fams = set(tkfont.families())
        self.fam = _pick_font_family(fams, tkfont)
        self.mono = "Consolas" if "Consolas" in fams else ("Cascadia Mono" if "Cascadia Mono" in fams else self.fam)
        self.W = ui_px(root, 760)
        self.mode_var = tk.StringVar(master=root, value=init_mode)
        self.max_var = tk.IntVar(master=root, value=init_max)
        self.item_var = tk.StringVar(master=root, value=init_item)
        self.loop_var = tk.BooleanVar(master=root, value=self.init_loop)
        self.parallel_var = tk.StringVar(master=root, value=str(self.init_parallel))
        self.retry_var = tk.BooleanVar(master=root, value=False)
        self.headless_var = tk.BooleanVar(master=root, value=False)
        self.retry_chk = None
        self.order_desc_var = tk.StringVar(master=root, value="按下方列表顺序逐组织执行")
        self.mode_desc_var = tk.StringVar(master=root, value="")
        self.vars_by_org = {o["org"]: tk.BooleanVar(master=root, value=False) for g in catalog for o in g["orgs"]}
        self.row_widgets = {}
        self.cb_widgets = {}
        self.group_frames = []
        self.item_row = None
        self.item_entry = None
        self.run_btn = None
        self.all_btn = None
        self.loop_chk = None
        self.loop_row = None
        self.parallel_combo = None
        self._item_shown = None
        self.search_var = None
        self.search_entry = None
        self.search_hint_lbl = None
        self.list_canvas = None
        self.list_sb = None
        self.groups_box = None
        self.groups_win = None
        self.count_var = None
        self.stats_var = None
        self.header_sub_var = None
        self.foot_var = None
        self.max_list_h = 0
        root.withdraw()
        root.title("美的送货检验 · 选择运行方式" if interactive else "美的送货检验 · 选择本次运行的库存组织")
        root.configure(bg=PK_BG)
        root.resizable(False, False)

    # ---------------- 运行参数
    def cur_mode(self):
        return self.mode_var.get() if self.interactive else self.init_mode

    def cur_max(self):
        return int(self.max_var.get()) if self.interactive else self.init_max

    def cur_loop(self):
        return bool(self.loop_var.get()) if self.interactive else bool(self.init_loop)

    def cur_parallel(self):
        """本次并行标签页数量：调试填表固定 1；其余取界面选择（1..10，默认 1）。"""
        if self.cur_mode() == "fill":
            return 1
        init_parallel = clamp_parallel_tabs(getattr(self, "init_parallel", 1))
        if not getattr(self, "interactive", False):
            return init_parallel
        var = getattr(self, "parallel_var", None)
        return clamp_parallel_tabs(var.get() if var is not None else init_parallel, default=init_parallel)

    def on_parallel_change(self):
        self.refresh()

    def _loop_active(self):
        """挂机模式只在正式模式（正式提交）下生效；干跑/调试填表始终 False。"""
        return self.cur_mode() == "live" and self.cur_loop()

    def _mode_desc_text(self):
        """运行模式卡片下方的说明文字（勾选挂机时补充循环/间隔/停止方式）。"""
        if self._loop_active():
            return ("填表并提交。挂机：每轮结束自动下一轮，无单时等 "
                    f"{LOOP_IDLE_INTERVAL:g} 秒再查；按 Ctrl+C 或关闭窗口停止。")
        return MODE_STYLES[self.cur_mode()][1]

    # ---------------- 底部操作栏（先 pack side=bottom，固定在窗口底部）
    def _build_footer(self):
        root, fam = self.root, self.fam
        card = ui_kit.RoundedCard(root, fill=ui_kit.CARD, outer_bg=ui_kit.BG, padx=14, pady=10)
        card.pack(side="bottom", fill="x", padx=24, pady=(4, 10))
        foot_in = card.body
        left_box = tk.Frame(foot_in, bg=ui_kit.CARD)
        left_box.pack(side="left")
        self.count_var = tk.StringVar(master=root, value="已选 0 个组织")
        tk.Label(left_box, textvariable=self.count_var, bg=ui_kit.CARD, fg=ui_kit.INK,
                 font=(fam, ui_kit.F_BODY, "bold")).pack(anchor="w")
        tk.Label(left_box, text="Enter 开始 · Esc 取消", bg=ui_kit.CARD, fg=ui_kit.HINT,
                 font=(fam, ui_kit.F_CAPTION)).pack(anchor="w")

        actions = tk.Frame(foot_in, bg=ui_kit.CARD)
        actions.pack(side="right")

        def ghost_btn(parent, text, command):
            return ui_kit.PillButton(parent, text, command, variant="ghost",
                                     font=(fam, ui_kit.F_BODY), outer_bg=ui_kit.CARD, padx=10, pady=6)

        self.all_btn = ghost_btn(actions, "全选", self.select_all)
        self.all_btn.pack(side="left", padx=(0, 2))
        if self.init_mode == "fill":
            self.all_btn.config(state="disabled")
        clear_btn = ghost_btn(actions, "清空", self.clear_all)
        clear_btn.pack(side="left", padx=(0, 2))
        cancel_btn = ghost_btn(actions, "取消", self.on_cancel)
        cancel_btn.pack(side="left", padx=(0, 8))
        init_label = "调试填表" if self.init_mode == "fill" else ("正式提交" if self.init_mode == "live" else "干跑 · 不提交")
        self.run_btn = ui_kit.PillButton(
            actions, f"开始运行（{init_label}）", self.on_run, variant="primary",
            font=(fam, ui_kit.F_BODY, "bold"), outer_bg=ui_kit.CARD, padx=18, pady=8, state="disabled",
        )
        self.run_btn.pack(side="left")

    def _visible_orgs(self):
        """当前搜索过滤下可见的组织（匹配规则与 _apply_org_filter 一致）。"""
        q = ""
        sv = getattr(self, "search_var", None)
        if sv is not None:
            try:
                q = sv.get().strip().lower()
            except Exception:
                q = ""
        if not q:
            return list(self.allowed)
        out = []
        for _gf, _rows_box, entries in getattr(self, "group_frames", None) or []:
            for org, _rf, it in entries:
                if q in f"{org} {it.get('name') or ''}".lower():
                    out.append(org)
        return out

    def select_all(self):
        if self.cur_mode() == "fill":
            return
        vis = set(self._visible_orgs())
        for o, v in self.vars_by_org.items():
            if o in vis:
                v.set(True)
        self.refresh()

    def clear_all(self):
        for v in self.vars_by_org.values():
            v.set(False)
        self.refresh()

    def on_mode_change(self):
        m = self.cur_mode()
        if m == "fill":
            # 调试填表只能对应 1 个组织：只保留列表顺序里第一个已勾选的
            keep = None
            for o in self.allowed:
                if self.vars_by_org[o].get():
                    if keep is None:
                        keep = o
                    else:
                        self.vars_by_org[o].set(False)
            try:
                self.item_entry.focus_set()
            except Exception:
                pass
        elif m != "live":
            # 挂机只在正式模式可用：切到干跑/调试填表时自动取消勾选
            self.loop_var.set(False)
        if m == "live" and self.interactive:
            # 正式模式默认连续处理（每个组织直到无可处理单据），需要限量时再手动改
            try:
                self.max_var.set(0)
            except Exception:
                pass
        elif m == "dry" and self.interactive:
            # 干跑不提交，待处理单据不会减少；连续处理只会反复填同一批单据，固定为 1 单
            try:
                if int(self.max_var.get()) == 0:
                    self.max_var.set(1)
            except (TypeError, ValueError):
                self.max_var.set(1)
        self.refresh()
        if self.interactive:
            # 切换模式/挂机会显示或隐藏「物料编码」行，窗口高度随之变化，需重新按内容自适应
            self.root.after_idle(self.fit_window)

    def on_loop_change(self):
        self.refresh()

    def on_retry_change(self):
        """勾选「仅重跑上次失败项」时自动勾选失败清单涉及的组织（并取消其它组织），避免勾错组织白跑。"""
        try:
            on = bool(self.retry_var.get())
        except Exception:
            on = False
        if on:
            orgs = set()
            try:
                from . import failures
                for it in failures.load():
                    if isinstance(it, dict) and it.get("org"):
                        orgs.add(str(it.get("org")))
            except Exception:
                orgs = set()
            orgs = {o for o in orgs if o in self.vars_by_org}
            if orgs:
                for o, v in self.vars_by_org.items():
                    v.set(o in orgs)
        self.refresh()

    def on_toggle(self, org, from_click=False):
        if from_click:
            self.vars_by_org[org].set(not self.vars_by_org[org].get())
        if self.cur_mode() == "fill" and self.vars_by_org[org].get():
            for o, v in self.vars_by_org.items():
                if o != org and v.get():
                    v.set(False)
        self.refresh()

    def _confirm_live_run(self, chosen):
        """正式模式开始运行前的二次确认（Apple 风格弹窗）：列出组织数、处理数量、并行标签页与挂机状态。"""
        max_val = self.cur_max()
        max_txt = "连续（每个组织处理到无待处理单据）" if max_val == 0 else f"每个组织最多 {max_val} 单"
        names = "、".join(chosen[:6]) + ("…" if len(chosen) > 6 else "")
        lines = [
            "将填表并提交到平台（正式模式），提交后不可撤销。",
            f"已选 {len(chosen)} 个组织：{names}",
            f"处理数量：{max_txt}",
            f"并行标签页：{self.cur_parallel()}",
        ]
        if self.cur_loop():
            lines.append("挂机模式：每轮结束后自动下一轮，直到手动停止")
        try:
            return bool(_confirm_alert(self.root, self.fam, "开始正式运行？", lines,
                                       ok_text="开始运行", cancel_text="取消"))
        except Exception:
            return True

    def on_run(self):
        if str(self.run_btn["state"]) == "disabled":
            return
        chosen = [o for o in self.allowed if self.vars_by_org[o].get()]
        if not chosen:
            return
        mode = self.cur_mode()
        if mode == "live" and self.interactive and not self._confirm_live_run(chosen):
            return
        if mode == "fill":
            item = self.item_var.get().strip()
            if len(chosen) != 1 or re.fullmatch(r"\d{6,24}", item) is None:
                return
            self.result["fill_only"] = item
            self.result["dry_run"] = True
            self.result["max"] = 0
            self.result["loop"] = False
        else:
            max_val = self.cur_max()
            if mode == "dry" and max_val == 0:
                max_val = 1   # 干跑不提交，连续处理没有意义（会在同一批单据上反复填）
            self.result["fill_only"] = ""
            self.result["dry_run"] = mode == "dry"
            self.result["max"] = max_val
            self.result["loop"] = mode == "live" and self.cur_loop()
        self.result["parallel_tabs"] = 1 if mode == "fill" else self.cur_parallel()
        _rv = getattr(self, "retry_var", None)
        self.result["retry_failed"] = bool(_rv.get()) if (self.interactive and mode != "fill" and _rv is not None) else False
        _hv = getattr(self, "headless_var", None)
        self.result["headless"] = bool(_hv.get()) if (self.interactive and _hv is not None) else False
        self.result["orgs"] = chosen
        self.result["config"] = self.config
        self.root.destroy()

    def on_cancel(self):
        self.result["orgs"] = None
        self.root.destroy()

    def fit_window(self, first=False):
        """按当前内容重新计算窗口尺寸并定位，保持位置且不超出屏幕。
        first=True：首次显示时居中；否则沿用当前位置（越界/在屏幕外则回退居中）。
        窗口高度超出屏幕时优先压缩组织列表（保留滚动条），保证底部「开始运行」栏始终可见。"""
        try:
            root = self.root
            root.update_idletasks()
            sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
            h = root.winfo_reqheight()
            try:
                over = h - (sh - 40)
                if over > 0:
                    cur = int(self.list_canvas.cget("height") or 0)
                    new_h = max(ui_px(root, 90), cur - over)
                    if new_h < cur:
                        self.list_canvas.configure(height=new_h)
                        root.update_idletasks()
            except Exception:
                pass
            w = min(max(self.W, root.winfo_reqwidth()), max(320, sw - 20))
            h = min(root.winfo_reqheight(), max(260, sh - 20))
            if first:
                x = max(0, (sw - w) // 2)
                y = max(0, (sh - h) // 2 - 20)
            else:
                x = root.winfo_x()
                y = root.winfo_y()
                if x < 0 or x > max(0, sw - 80):
                    x = max(0, (sw - w) // 2)
                if y < 0 or y > max(0, sh - 80):
                    y = max(0, (sh - h) // 2 - 20)
            if y + h > sh - 40:
                y = max(0, sh - h - 40)
            root.geometry(f"{w}x{h}+{x}+{y}")
        except Exception:
            pass

    def set_row_bg(self, org, color):
        if org not in self.row_widgets:
            return
        rf, cb, name_lbl, meta = self.row_widgets[org]
        rf.config(bg=color)
        cb.config(bg=color, activebackground=color)
        if name_lbl is not None:
            name_lbl.config(bg=color)
        meta.config(bg=color)

    def on_enter(self, org):
        if not self.vars_by_org[org].get():
            self.set_row_bg(org, PK_ROW_HOVER)

    def on_leave(self, org):
        self.set_row_bg(org, PK_ROW_CHECKED if self.vars_by_org[org].get() else PK_CARD)

    def _apply_run_state(self, m):
        """只更新随物料编码/勾选数量变化的计数与「开始运行」按钮（输入物料编码时用，避免全量刷新）。"""
        _m_name, _m_desc, _m_badge, _mfg, _mbg, _mbd, m_btn, m_hover, _m_radio = MODE_STYLES[m]
        is_fill = m == "fill"
        is_live = m == "live"
        loop_on = is_live and self.cur_loop()
        run_label = "调试填表" if is_fill else ("正式提交" if is_live else "干跑 · 不提交")
        sel = [o for o in self.allowed if self.vars_by_org[o].get()]
        n = len(sel)
        item = self.item_var.get().strip()
        item_ok = bool(item) and re.fullmatch(r"\d{6,24}", item) is not None
        if is_fill and not item:
            self.count_var.set("调试填表：请勾选 1 个组织并填写物料编码" if not n else "调试填表：请填写物料编码")
        elif is_fill and not item_ok:
            self.count_var.set("调试填表：物料编码需为 6–24 位数字")
        elif n:
            ptabs = self.cur_parallel()
            hidden = 0
            try:
                vis = set(self._visible_orgs())
                hidden = sum(1 for o in sel if o not in vis)
            except Exception:
                hidden = 0
            self.count_var.set(f"已选 {n} 个组织" + (f"（其中 {hidden} 个被搜索隐藏）" if hidden else "")
                               + ("（挂机循环）" if loop_on else "")
                               + (f" · 并行 {ptabs} 个标签页" if ptabs > 1 else ""))
        else:
            self.count_var.set("已选 0 个组织")
        ready = n > 0 and (not is_fill or item_ok)
        verb = "开始挂机运行" if loop_on else "开始运行"
        if ready:
            self.run_btn.config(state="normal", text=f"{verb}（已选 {n} 个 · {run_label}）")
        else:
            self.run_btn.config(state="disabled", text=f"{verb}（{run_label}）")

    def on_item_changed(self):
        """物料编码输入框每敲一个字符只做轻量刷新，不遍历组织、不重配每行底色。"""
        if self.cur_mode() == "fill":
            self._apply_run_state("fill")

    def refresh(self):
        """按当前模式/挂机/勾选/物料编码刷新按钮可用状态、文案与行底色。"""
        m = self.cur_mode()
        _m_name, _m_desc, _m_badge, _mfg, _mbg, _mbd, m_btn, m_hover, _m_radio = MODE_STYLES[m]
        is_fill = m == "fill"
        is_live = m == "live"
        is_dry = m == "dry"
        loop_on = is_live and self.cur_loop()
        if self.interactive:
            self.mode_desc_var.set(self._mode_desc_text())
            # 「物料编码」行只在调试填表时显示；状态未变时不重复 pack/pack_forget，避免输入时闪烁
            want_item = is_fill
            if getattr(self, "_item_shown", None) != want_item:
                if want_item:
                    self.item_row.pack(fill="x", pady=(8, 0))
                else:
                    self.item_row.pack_forget()
                self._item_shown = want_item
            self.item_entry.config(state="normal" if is_fill else "disabled")
            max_seg = getattr(self, "max_seg", None)
            if max_seg is not None:
                max_seg.config(state=("disabled" if is_fill else "normal"))
                max_seg.set_disabled_values(["0"] if is_dry else [])
            self.all_btn.config(state="disabled" if is_fill else "normal")
            if self.loop_chk is not None:
                want_state = "normal" if is_live else "disabled"
                if str(self.loop_chk.cget("state")) != want_state:
                    self.loop_chk.config(state=want_state)
            loop_row = getattr(self, "loop_row", None)
            if loop_row is not None:
                # 挂机模式只在正式模式显示；干跑/调试填表隐藏整行
                want_loop = is_live
                if getattr(self, "_loop_shown", None) != want_loop:
                    if want_loop:
                        loop_row.pack(fill="x", pady=(8, 0))
                    else:
                        loop_row.pack_forget()
                    self._loop_shown = want_loop
            parallel_combo = getattr(self, "parallel_combo", None)
            if parallel_combo is not None:
                want_state = "disabled" if is_fill else "normal"
                if str(parallel_combo.cget("state")) != want_state:
                    parallel_combo.config(state=want_state)
            ptabs = self.cur_parallel()
            order_desc_var = getattr(self, "order_desc_var", None)
            if order_desc_var is not None:
                order_desc_var.set(
                    f"{ptabs} 个标签页并行处理（共享认领任务）" if ptabs > 1
                    else "按列表顺序执行")
        self._apply_run_state(m)
        sel = self.vars_by_org
        for o in self.allowed:
            self.set_row_bg(o, PK_ROW_CHECKED if sel[o].get() else PK_CARD)

    def header_sub_text(self):
        if self.interactive:
            return (f"共{self.n_orgs}个可执行组织。先选运行模式、数量与并行标签页（默认 1（串行）），"
                    "勾选组织后点「开始运行」；正式模式可开挂机循环。")
        return f"共{self.n_orgs}个可执行组织。勾选一个或多个（支持单选与多选），点底部「开始运行」后按列表顺序逐组织执行。"

    def _build_header(self):
        root, fam, W = self.root, self.fam, self.W
        header = tk.Frame(root, bg=ui_kit.BG)
        header.pack(fill="x", padx=24, pady=(10, 6))
        self.stats_var = tk.StringVar(master=root, value=(spec_stats_text(self.config) if self.interactive else ""))
        self.header_sub_var = tk.StringVar(master=root, value=self.header_sub_text())
        if self.interactive:
            hright = tk.Frame(header, bg=ui_kit.BG)
            hright.pack(side="right", anchor="ne")
            edit_btn = ui_kit.PillButton(
                hright, "编辑规格表", self.on_edit_spec, variant="primary",
                font=(fam, ui_kit.F_BODY, "bold"), outer_bg=ui_kit.BG, padx=16, pady=8,
            )
            edit_btn.pack(anchor="e")
            links_row = tk.Frame(hright, bg=ui_kit.BG)
            links_row.pack(anchor="e", pady=(4, 0))
            for txt, cmd in (("台账查看", self.on_view_ledger),
                             ("关于 / 诊断", self.on_about)):
                ui_kit.PillButton(
                    links_row, txt, cmd, variant="ghost",
                    font=(fam, ui_kit.F_CAPTION), outer_bg=ui_kit.BG, padx=8, pady=4,
                ).pack(side="left")
        eyebrow = tk.Frame(header, bg=ui_kit.BG)
        eyebrow.pack(fill="x")
        tk.Label(eyebrow, text="美的 GSC · 送货单打印及质检录入", bg=ui_kit.BG, fg=ui_kit.MUTED,
                 font=(fam, ui_kit.F_CAPTION)).pack(side="left")
        if self.interactive:
            tk.Label(eyebrow, textvariable=self.stats_var, bg=ui_kit.BG, fg=ui_kit.MUTED,
                     font=(fam, ui_kit.F_CAPTION)).pack(side="right")
        tk.Label(header, text="选择运行方式与库存组织" if self.interactive else "选择本次运行的库存组织",
                 bg=ui_kit.BG, fg=ui_kit.INK, font=(fam, ui_kit.F_TITLE, "bold")).pack(anchor="w", pady=(2, 2))
        tk.Label(header, bg=ui_kit.BG, fg=ui_kit.MUTED, font=(fam, ui_kit.F_BODY), justify="left",
                 wraplength=(W - 220 if self.interactive else W - 56), textvariable=self.header_sub_var).pack(anchor="w")
        if (not self.interactive) and self.fill_only:
            tk.Label(
                header, bg=ui_kit.BG, fg=ui_kit.ACCENT, font=(fam, ui_kit.F_BODY, "bold"), justify="left", wraplength=W - 56,
                text="调试填表（--fill-only）：只能勾选 1 个库存组织，直接打开该物料检验表填值，不会提交。",
            ).pack(anchor="w", pady=(2, 0))
        # 一键运行前置提示：缺 Chrome / 凭据不可用时直接写在标题下方，普通用户照做即可
        self.warn_box = tk.Frame(header, bg=ui_kit.BG)
        self.warn_box.pack(fill="x")
        self.refresh_preflight_warnings()
        # 平台账号：条状输入（用户名/密码/显示/加密保存/保存账号），与下方白底卡片同宽对齐
        self.account_bar = account_bar.AccountBar(root, root, fam, on_saved=self._on_account_saved,
                                                  padx=24, pady=(0, 4))
        self.acct_var = self.account_bar.user_var
        self.refresh_account_label()
        # 全局设置：条状输入（检验员/批次后缀），样式与平台账号条一致
        self.settings_bar = settings_bar.SettingsBar(root, root, fam, on_saved=self._on_settings_saved,
                                                     padx=24, pady=(0, 4))

    def _on_account_saved(self, note):
        self.refresh_preflight_warnings()
        log(note)

    def _on_settings_saved(self, note):
        log(note)
        try:
            self._refresh_from_config()
        except Exception:
            pass

    def refresh_settings_bar(self):
        """重新从 material_specs.json 读取 settings 到输入条（配置刷新/返回启动界面时调用）。"""
        try:
            if getattr(self, "settings_bar", None) is not None:
                self.settings_bar.refresh()
        except Exception:
            pass

    def refresh_account_label(self):
        """重新从 credentials.json 读取账号到输入条（配置刷新/返回启动界面时调用）。"""
        try:
            if getattr(self, "account_bar", None) is not None:
                self.account_bar.refresh()
        except Exception:
            pass

    def on_edit_account(self):
        """兼容旧入口：把焦点移到账号输入条的用户名框（账号直接在启动界面条上修改）。"""
        try:
            self.account_bar.user_entry.focus_set()
        except Exception:
            pass

    def on_about(self):
        try:
            from . import about_dialog
            about_dialog.show_about_dialog(self.root, self.fam)
        except Exception as exc:
            log(f"打开关于/诊断窗口失败: {type(exc).__name__}: {exc}")

    def refresh_preflight_warnings(self):
        """重画标题下方的前置提示（编辑器里保存账号后关闭返回时调用，避免继续显示旧的账号警告）。"""
        if not getattr(self, "warn_box", None):
            return
        try:
            for w in list(self.warn_box.winfo_children()):
                w.destroy()
            msgs = picker_preflight_warnings()
            if not msgs:
                return
            card = ui_kit.RoundedCard(self.warn_box, fill=ui_kit.WARNING_BG, outer_bg=ui_kit.BG,
                                      border=ui_kit.WARNING_BORDER, padx=12, pady=8)
            card.pack(fill="x", pady=(6, 0))
            for msg in msgs:
                tk.Label(card.body, text="⚠︎ " + msg, bg=ui_kit.WARNING_BG, fg=ui_kit.WARNING,
                         font=(self.fam, ui_kit.F_CAPTION), justify="left", anchor="w",
                         wraplength=self.W - 180).pack(anchor="w")
        except Exception:
            pass

    def _build_params(self):
        root, fam = self.root, self.fam
        params = tk.Frame(root, bg=ui_kit.BG)
        params.pack(fill="x", padx=24, pady=(0, 4))
        for ci in range(3):
            params.columnconfigure(ci, weight=1, uniform="param")
        if self.interactive:
            mode_card = ui_kit.RoundedCard(params, padx=12, pady=10)
            mode_card.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
            mb = mode_card.body
            tk.Label(mb, text="运行模式", bg=ui_kit.CARD, fg=ui_kit.MUTED,
                     font=(fam, ui_kit.F_CAPTION)).pack(anchor="w", pady=(0, 6))
            self.mode_seg = ui_kit.SegmentedControl(
                mb, (("dry", "干跑"), ("live", "正式"), ("fill", "调试")),
                variable=self.mode_var, command=self.on_mode_change,
                outer_bg=ui_kit.CARD, font=(fam, ui_kit.F_CAPTION), height=30, width=150,
            )
            self.mode_seg.pack(fill="x", pady=(0, 8))
            tk.Label(mb, textvariable=self.mode_desc_var, bg=ui_kit.CARD, fg=ui_kit.MUTED,
                     font=(fam, ui_kit.F_CAPTION), justify="left", wraplength=260, anchor="w").pack(anchor="w")
            # 挂机模式：只在正式模式（正式提交）下可切换；循环运行直到手动停止或关闭软件
            self.loop_row = tk.Frame(mb, bg=ui_kit.CARD)
            self.loop_row.pack(fill="x", pady=(8, 0))
            tk.Label(self.loop_row, text="挂机模式", bg=ui_kit.CARD, fg=ui_kit.INK,
                     font=(fam, ui_kit.F_BODY)).pack(side="left")
            self.loop_chk = ui_kit.Switch(self.loop_row, variable=self.loop_var, command=self.on_loop_change,
                                          outer_bg=ui_kit.CARD)
            self.loop_chk.pack(side="right")
            self.item_row = tk.Frame(mb, bg=ui_kit.CARD)
            tk.Label(self.item_row, text="物料编码", bg=ui_kit.CARD, fg=ui_kit.INK,
                     font=(fam, ui_kit.F_CAPTION)).pack(side="left")
            self.item_entry = ui_kit.FilledEntry(self.item_row, textvariable=self.item_var, width=140, height=28,
                                                 outer_bg=ui_kit.CARD, font=(self.mono, ui_kit.F_BODY))
            self.item_entry.pack(side="left", padx=(6, 0), fill="x", expand=True)
            # 用变量监听代替按键事件：键入、粘贴、右键粘贴、清除都会即时刷新「开始运行」可用状态
            self.item_var.trace_add("write", lambda *a: self.on_item_changed())
            self.item_entry.bind("<Return>", self._on_item_enter)
            self.item_entry.bind("<KP_Enter>", self._on_item_enter)

            max_card = ui_kit.RoundedCard(params, padx=12, pady=10)
            max_card.grid(row=0, column=1, sticky="nsew", padx=(0, 8))
            xb = max_card.body
            tk.Label(xb, text="每个组织处理数量", bg=ui_kit.CARD, fg=ui_kit.MUTED,
                     font=(fam, ui_kit.F_CAPTION)).pack(anchor="w", pady=(0, 6))
            self.max_seg = ui_kit.SegmentedControl(
                xb, [(str(v), ("连续" if v == 0 else lbl)) for v, lbl in MAX_ORDERS_CHOICES],
                variable=self.max_var, command=self.refresh,
                outer_bg=ui_kit.CARD, font=(fam, ui_kit.F_CAPTION), height=30, width=150,
            )
            self.max_seg.pack(fill="x")

            order_card = ui_kit.RoundedCard(params, padx=12, pady=10)
            order_card.grid(row=0, column=2, sticky="nsew")
            ob = order_card.body
            tk.Label(ob, text="执行顺序", bg=ui_kit.CARD, fg=ui_kit.MUTED,
                     font=(fam, ui_kit.F_CAPTION)).pack(anchor="w", pady=(0, 2))
            tk.Label(ob, textvariable=self.order_desc_var, bg=ui_kit.CARD, fg=ui_kit.INK,
                     font=(fam, ui_kit.F_BODY), justify="left", wraplength=200, anchor="w").pack(anchor="w", pady=(0, 8))
            par_row = tk.Frame(ob, bg=ui_kit.CARD)
            par_row.pack(fill="x", pady=(0, 6))
            tk.Label(par_row, text="并行标签页", bg=ui_kit.CARD, fg=ui_kit.INK,
                     font=(fam, ui_kit.F_BODY)).pack(side="left")
            self.parallel_combo = ui_kit.Stepper(
                par_row, self.parallel_var, [str(i) for i in range(1, PARALLEL_TABS_MAX + 1)],
                command=self.on_parallel_change, bg=ui_kit.CARD, font=(fam, ui_kit.F_BODY),
            )
            self.parallel_combo.pack(side="right")
            n_fail = self._failed_count()
            retry_row = tk.Frame(ob, bg=ui_kit.CARD)
            retry_row.pack(fill="x", pady=(4, 0))
            tk.Label(retry_row, text=(f"仅重跑上次失败项（{n_fail} 条）" if n_fail else "仅重跑上次失败项（无记录）"),
                     bg=ui_kit.CARD, fg=(ui_kit.INK if n_fail else ui_kit.HINT),
                     font=(fam, ui_kit.F_CAPTION)).pack(side="left")
            self.retry_chk = ui_kit.Switch(retry_row, variable=self.retry_var, command=self.on_retry_change,
                                           outer_bg=ui_kit.CARD, state=("normal" if n_fail else "disabled"))
            self.retry_chk.pack(side="right")
            headless_row = tk.Frame(ob, bg=ui_kit.CARD)
            headless_row.pack(fill="x", pady=(4, 0))
            tk.Label(headless_row, text="无头执行（不显示浏览器）", bg=ui_kit.CARD, fg=ui_kit.INK,
                     font=(fam, ui_kit.F_CAPTION)).pack(side="left")
            self.headless_chk = ui_kit.Switch(headless_row, variable=self.headless_var, outer_bg=ui_kit.CARD)
            self.headless_chk.pack(side="right")
        else:
            mode_text = MODE_STYLES[self.init_mode][2]
            if self.init_loop and self.init_mode == "live":
                mode_text += " · 挂机循环"
            if self.init_mode == "fill":
                max_text = "不适用（直接填指定物料检验表）"
            else:
                max_text = "每个组织处理到无待处理单据" if not self.init_max else f"每个组织最多 {self.init_max} 单"
            order_text = "按下方列表顺序逐组织执行" + (f"，并行 {self.init_parallel} 个标签页" if self.init_parallel > 1 else "") \
                + ("，循环挂机" if self.init_loop and self.init_mode == "live" else "")
            for ci, (k, v, is_badge) in enumerate((
                ("运行模式", mode_text, True),
                ("处理数量", max_text, False),
                ("执行顺序", order_text, False),
            )):
                card = ui_kit.RoundedCard(params, padx=12, pady=10)
                card.grid(row=0, column=ci, sticky="nsew", padx=(0, 8) if ci < 2 else (0, 0))
                cb = card.body
                tk.Label(cb, text=k, bg=ui_kit.CARD, fg=ui_kit.MUTED,
                         font=(fam, ui_kit.F_CAPTION)).pack(anchor="w", pady=(0, 2))
                if is_badge:
                    tk.Label(cb, text=v, bg=ui_kit.CARD_ALT, fg=ui_kit.ACCENT, font=(fam, ui_kit.F_BODY, "bold"),
                             padx=8, pady=2).pack(anchor="w")
                else:
                    tk.Label(cb, text=v, bg=ui_kit.CARD, fg=ui_kit.INK,
                             font=(fam, ui_kit.F_BODY, "bold")).pack(anchor="w")

    def _on_item_enter(self, _e=None):
        # 拦截 Enter，避免冒泡到根窗口绑定误触发「开始运行」；仅在调试填表且已选好组织/合法物料编码时运行
        self.refresh()
        item = self.item_var.get().strip()
        if (self.cur_mode() == "fill" and re.fullmatch(r"\d{6,24}", item)
                and any(self.vars_by_org[o].get() for o in self.allowed)):
            self.on_run()
        return "break"

    # ---------------- 组织搜索框（按编码或平台中文名过滤；过滤只隐藏卡片，不影响已勾选状态）
    def _build_search(self):
        root, fam = self.root, self.fam
        search_row = tk.Frame(root, bg=ui_kit.BG)
        search_row.pack(fill="x", padx=24, pady=(0, 4))
        self.search_var = tk.StringVar(master=root, value="")
        self.search_entry = ui_kit.FilledEntry(search_row, textvariable=self.search_var, height=32,
                                               outer_bg=ui_kit.BG, fill=ui_kit.CARD,
                                               border=ui_kit.SEPARATOR, font=(fam, ui_kit.F_BODY),
                                               placeholder="搜索组织")
        self.search_entry.pack(side="left", fill="x", expand=True)
        self.search_hint_lbl = tk.Label(search_row, text="", bg=ui_kit.BG, fg=ui_kit.MUTED,
                                        font=(fam, ui_kit.F_CAPTION))

    def _build_list(self):
        root = self.root
        list_host = tk.Frame(root, bg=PK_BG)
        list_host.pack(fill="both", expand=True, padx=26)
        _pick_sw0, _pick_sh0 = root.winfo_screenwidth(), root.winfo_screenheight()
        list_h = max(150, min(240, _pick_sh0 - 600))
        self.list_canvas = tk.Canvas(list_host, bg=PK_BG, highlightthickness=0, bd=0, height=list_h)
        self.list_sb = ttk.Scrollbar(list_host, orient="vertical", command=self.list_canvas.yview)
        self.list_canvas.pack(side="left", fill="both", expand=True)
        self.list_sb.place(relx=1.0, rely=0.0, relheight=1.0, anchor="ne")
        self.list_canvas.configure(yscrollcommand=self.list_sb.set)
        self.groups_box = tk.Frame(self.list_canvas, bg=PK_BG)
        self.groups_win = self.list_canvas.create_window((0, 0), window=self.groups_box, anchor="nw")
        _pick_sw, _pick_sh = root.winfo_screenwidth(), root.winfo_screenheight()
        self.max_list_h = max(ui_px(root, 120), min(ui_px(root, 420), _pick_sh - ui_px(root, 580)))
        self._build_groups()

    def _build_groups(self):
        """按当前 catalog / vars_by_org 重建分组卡片（首次显示与编辑规格表返回后刷新共用）。"""
        self._org_filter_q = None
        groups_box, fam, mono = self.groups_box, self.fam, self.mono
        for gi, g in enumerate(self.catalog):
            card = ui_kit.RoundedCard(groups_box, fill=ui_kit.CARD, outer_bg=ui_kit.BG, padx=12, pady=8)
            card.pack(fill="x", pady=(0, 8))
            gf = card
            gh_in = card.body
            title_row = tk.Frame(gh_in, bg=ui_kit.CARD)
            title_row.pack(fill="x", pady=(0, 4))
            tk.Label(title_row, text=g["set"], bg=ui_kit.CARD, fg=ui_kit.INK,
                     font=(fam, ui_kit.F_SECTION, "bold")).pack(side="left")
            tk.Label(title_row, text=g["source"], bg=ui_kit.CARD, fg=ui_kit.MUTED,
                     font=(fam, ui_kit.F_CAPTION)).pack(side="left", padx=(8, 0))
            tk.Label(title_row, text=f"{len(g['orgs'])} 个组织", bg=ui_kit.BADGE_BG, fg=ui_kit.BADGE_FG,
                     font=(fam, ui_kit.F_CAPTION), padx=8).pack(side="right")
            rows_box = tk.Frame(gh_in, bg=ui_kit.CARD)
            rows_box.pack(fill="x")
            row_entries = []
            for it in g["orgs"]:
                org = it["org"]
                rf = tk.Frame(rows_box, bg=ui_kit.CARD)
                rf.pack(fill="x", pady=1)
                cb = tk.Checkbutton(
                    rf, text=org, variable=self.vars_by_org[org], bg=ui_kit.CARD, activebackground=ui_kit.HOVER_BG, fg=ui_kit.INK,
                    selectcolor=ui_kit.CARD, font=(mono, ui_kit.F_BODY, "bold"), anchor="w",
                    bd=0, highlightthickness=0, padx=4, pady=4, cursor="hand2",
                    command=lambda o=org: self.on_toggle(o),
                )
                cb.pack(side="left")
                meta = tk.Label(rf, text=f"{it['materials']} 个物料 · {it['rows']:,} 行规格", bg=ui_kit.CARD, fg=ui_kit.MUTED,
                                font=(fam, ui_kit.F_CAPTION), cursor="hand2")
                meta.pack(side="right", padx=(0, 8))
                name_lbl = None
                cn_name = it.get("name") or ""
                if cn_name:
                    name_lbl = tk.Label(rf, text=cn_name, bg=ui_kit.CARD, fg=ui_kit.TEXT2, font=(fam, ui_kit.F_BODY), cursor="hand2")
                    name_lbl.pack(side="left", padx=(2, 8))
                self.row_widgets[org] = (rf, cb, name_lbl, meta)
                self.cb_widgets[org] = cb
                for w in [x for x in (rf, cb, name_lbl, meta) if x is not None]:
                    w.bind("<Enter>", lambda e, o=org: self.on_enter(o))
                    w.bind("<Leave>", lambda e, o=org: self.on_leave(o))
                for w in [x for x in (name_lbl, meta) if x is not None]:
                    w.bind("<Button-1>", lambda e, o=org: self.on_toggle(o, from_click=True))
                row_entries.append((org, rf, it))
            self.group_frames.append((gf, rows_box, row_entries))

    def _foot_text(self):
        if self.skipped:
            by_reason = OrderedDict()
            for o, _cn, r in self.skipped:
                by_reason.setdefault(r, []).append(o)
            parts = []
            for r, orgs in by_reason.items():
                shown = "、".join(orgs[:6]) + (f" 等 {len(orgs)} 个" if len(orgs) > 6 else "")
                parts.append(f"{shown}（{r}）")
            return "按规则不执行：" + "；".join(parts) + "。未列出的组织同样不执行；关闭本窗口即视为取消，不会启动任何操作。"
        return "未列出的组织不执行。关闭本窗口即视为取消，不会启动任何操作。"

    def _build_foot_note(self):
        self.foot_var = tk.StringVar(master=self.root, value=self._foot_text())
        tk.Label(self.root, textvariable=self.foot_var, bg=ui_kit.BG, fg=ui_kit.MUTED,
                 font=(self.fam, ui_kit.F_CAPTION), justify="left",
                 anchor="w", wraplength=self.W - 56).pack(fill="x", padx=24, pady=(0, 4))

    def _on_list_canvas_cfg(self, e):
        try:
            self.list_canvas.itemconfigure(self.groups_win, width=max(1, e.width))
        except Exception:
            pass

    def _on_groups_cfg(self, _e=None):
        try:
            self.groups_box.update_idletasks()
            self.list_canvas.configure(scrollregion=(0, 0, max(1, self.list_canvas.winfo_width()), self.groups_box.winfo_reqheight()))
        except Exception:
            pass

    def _sync_list_scrollbar(self):
        try:
            grow = self.groups_box.winfo_reqheight()
            curv = int(self.list_canvas.cget("height") or 0)
            if grow > curv + 1:
                self.list_sb.place(relx=1.0, rely=0.0, relheight=1.0, anchor="ne")
            else:
                self.list_sb.place_forget()
        except Exception:
            pass

    def _sync_list_height(self):
        """列表高度=内容高度（不超过 max_list_h），内容少时窗口随之变矮。"""
        try:
            self.groups_box.update_idletasks()
            natural = self.groups_box.winfo_reqheight()
            floor_h = ui_px(self.root, 110)
            self.list_canvas.configure(height=max(floor_h, min(self.max_list_h, natural if natural > 0 else floor_h)))
            self._on_groups_cfg()
        except Exception:
            pass
        self._sync_list_scrollbar()
        self.fit_window()

    def _apply_org_filter(self, *_a):
        q = self.search_var.get().strip().lower()
        if q == getattr(self, "_org_filter_q", None):
            return
        self._org_filter_q = q
        shown = 0
        for gf, _rows_box, _entries in self.group_frames:
            gf.pack_forget()
        for gf, _rows_box, entries in self.group_frames:
            vis = 0
            for org, rf, it in entries:
                if q and q not in f"{org} {it.get('name') or ''}".lower():
                    rf.pack_forget()
                    continue
                if not rf.winfo_manager():
                    rf.pack(fill="x", pady=1)
                vis += 1
            if vis:
                gf.pack(fill="x", pady=(0, 6))
                shown += vis
        self._set_search_hint((f"匹配 {shown} 个组织" if shown else "无匹配组织") if q else "")
        self._sync_list_height()

    def _set_search_hint(self, text):
        try:
            if text:
                self.search_hint_lbl.config(text=text)
                if not self.search_hint_lbl.winfo_ismapped():
                    self.search_hint_lbl.pack(side="left", padx=(8, 0))
            else:
                self.search_hint_lbl.pack_forget()
        except Exception:
            pass

    def _on_pick_wheel(self, event):
        try:
            w = self.root.winfo_containing(event.x_root, event.y_root)
        except Exception:
            return
        while w is not None:
            if w is self.list_canvas:
                try:
                    self.list_canvas.yview_scroll(int(-event.delta / 120), "units")
                except Exception:
                    pass
                return
            w = getattr(w, "master", None)

    # ---------------- 刷新 / 打开嵌入式规格表编辑器
    def _refresh_from_config(self):
        """编辑器关闭返回后：重读规格表并重建组织列表/统计，保留原已勾选组织、搜索词与运行参数。"""
        old_checked = {o for o, v in self.vars_by_org.items() if v.get()}
        try:
            new_cfg = load_config()
        except CONFIG_LOAD_ERRORS as exc:
            try:
                messagebox.showwarning("规格表刷新失败", f"重新读取规格表失败，界面保持原状：\n{exc}", parent=self.root)
            except Exception:
                pass
            return False
        new_catalog, new_allowed, new_skipped, new_n = picker_catalog(new_cfg)
        if not new_catalog:
            try:
                messagebox.showwarning("规格表刷新失败", "刷新后规格表没有可执行的库存组织，界面保持原状。", parent=self.root)
            except Exception:
                pass
            return False
        self.config, self.catalog, self.allowed, self.skipped, self.n_orgs = new_cfg, new_catalog, new_allowed, new_skipped, new_n
        for w in list(self.groups_box.winfo_children()):
            try:
                w.destroy()
            except Exception:
                pass
        self.group_frames = []
        self.row_widgets = {}
        self.cb_widgets = {}
        self.vars_by_org = {it["org"]: tk.BooleanVar(master=self.root, value=(it["org"] in old_checked))
                            for g in self.catalog for it in g["orgs"]}
        self._build_groups()
        self.stats_var.set(spec_stats_text(self.config))
        self.header_sub_var.set(self.header_sub_text())
        self.foot_var.set(self._foot_text())
        try:
            self._apply_org_filter()
        except Exception:
            pass
        self.refresh()
        try:
            self._sync_list_height()
        except Exception:
            pass
        kept = sum(1 for o in self.allowed if self.vars_by_org[o].get())
        try:
            credentials_mod.reload_credentials()
        except Exception:
            pass
        self.refresh_settings_bar()
        self.refresh_preflight_warnings()
        log(f"规格表已刷新：{spec_stats_text(self.config)}；已保留勾选 {kept} 个组织")
        return True

    def on_edit_spec(self):
        """启动界面右上角「编辑规格表」：同进程以子窗口打开编辑器，关闭后自动刷新本界面。"""
        root = self.root
        base = str(paths.APP_DIR)
        if base not in sys.path:
            sys.path.insert(0, base)
        try:
            import spec_editor as se
        except Exception as exc:
            try:
                messagebox.showerror("无法打开规格表编辑器",
                                     f"加载同目录 spec_editor.py 失败：\n{type(exc).__name__}: {exc}", parent=root)
            except Exception:
                pass
            return
        try:
            root.grab_release()
        except Exception:
            pass
        root.withdraw()
        try:
            top, app = se.open_embedded(root, config_mod.SPEC_PATH)
        except Exception as exc:
            try:
                root.deiconify()
                root.grab_set()
            except Exception:
                pass
            try:
                messagebox.showerror("无法打开规格表编辑器", f"{type(exc).__name__}: {exc}", parent=root)
            except Exception:
                pass
            return
        # 自动化测试钩子：MIDEA_PICK_EDIT_AUTOCLOSE_MS 指定毫秒后自动关闭编辑器（正常运行不设置）
        auto_close = os.environ.get("MIDEA_PICK_EDIT_AUTOCLOSE_MS")
        if auto_close is not None:
            try:
                hold = max(0, int(auto_close or 0))
            except ValueError:
                hold = 0

            def _autoclose():
                try:
                    app._on_close()
                except Exception:
                    try:
                        top.destroy()
                    except Exception:
                        pass
            root.after(hold, _autoclose)
        try:
            root.wait_window(top)
        finally:
            try:
                self._refresh_from_config()
            finally:
                try:
                    root.deiconify()
                    root.lift()
                    root.grab_set()
                    root.focus_force()
                except Exception:
                    pass

    # ---------------- 组装 / 显示 / 事件循环
    def _bind_events(self):
        root = self.root
        self.list_canvas.bind("<Configure>", self._on_list_canvas_cfg)
        self.groups_box.bind("<Configure>", self._on_groups_cfg)
        root.bind("<MouseWheel>", self._on_pick_wheel, add="+")
        self.search_var.trace_add("write", self._apply_org_filter)
        self.search_entry.bind("<Return>", lambda e: "break")
        self.search_entry.bind("<KP_Enter>", lambda e: "break")
        self.refresh()
        root.protocol("WM_DELETE_WINDOW", self.on_cancel)
        root.bind("<Return>", lambda e: self.on_run())
        root.bind("<Escape>", lambda e: self.on_cancel())
        try:
            self.groups_box.update_idletasks()
            natural = self.groups_box.winfo_reqheight()
            floor_h = ui_px(root, 110)
            self.list_canvas.configure(height=max(floor_h, min(self.max_list_h, natural if natural > 0 else floor_h)))
        except Exception:
            pass
        root.update_idletasks()
        self._sync_list_scrollbar()
        self.fit_window(first=True)
        root.deiconify()

        def _untop():
            try:
                root.attributes("-topmost", False)
            except Exception:
                pass

        try:
            root.attributes("-topmost", True)
            root.lift()
            root.after(600, _untop)
            root.grab_set()
            root.focus_force()
        except Exception:
            pass

    def _install_test_hooks(self):
        """自动化测试钩子（正常使用不设置这些环境变量；逻辑在独立模块 picker_test_hooks.py，按需延迟导入）。"""
        auto = (os.environ.get("MIDEA_PICK_AUTO") or "").strip()
        if not auto:
            return
        try:
            import picker_test_hooks
            picker_test_hooks.install(self.root, auto, {
                "interactive": self.interactive,
                "mode_var": self.mode_var, "max_var": self.max_var, "item_var": self.item_var,
                "loop_var": self.loop_var, "parallel_var": self.parallel_var,
                "on_mode_change": self.on_mode_change, "cb_widgets": self.cb_widgets,
                "refresh": self.refresh, "on_run": self.on_run, "on_edit_spec": self.on_edit_spec,
                "on_cancel": self.on_cancel, "run_btn": self.run_btn,
                "parse_org_list": parse_org_list, "MODE_STYLES": MODE_STYLES,
            })
        except Exception as exc:
            log(f"加载自动化测试钩子失败: {type(exc).__name__}: {exc}")

    def run(self):
        """构建全部控件 → 显示窗口 → 安装测试钩子（如有）→ 进入 mainloop；返回 (result, 最新 config)。"""
        self._build_footer()
        self._build_header()
        self._build_params()
        self._build_search()
        self._build_list()
        self._build_foot_note()
        self._bind_events()
        self._install_test_hooks()
        try:
            from . import ui_clipboard
            ui_clipboard.install_clipboard_support(self.root)
        except Exception:
            pass
        self.root.mainloop()
        return self.result, self.config
