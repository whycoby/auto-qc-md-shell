# -*- coding: utf-8 -*-
"""规格编辑器对话框公共部分：BaseDialog 基类与表单/按钮辅助函数。"""
import copy, re
from collections import OrderedDict
import tkinter as tk
import tkinter.messagebox as messagebox
import tkinter.ttk as ttk
from editor_core import (
    AMBER, BG, BLUE, BLUE_HOVER,
    BORDER, BTN_HOVER_BG, CARD, CARD_ALT,
    CODE_RE, DANGER, DELIVERY_STATUS_LABELS, GREEN,
    HINT, INK, LINE, MODES,
    MODE_LABELS, MUTED, ORG_CODE_RE, ORG_DEFAULT_SKIP,
    ORG_PULL_SKIP_REASON, RED_BG, SET_DEFAULT_SOURCE, SET_NAME_MAX,
    SOFT_BG, TEXT2, WHITE, _apply_window_icon,
    _wrapped_label, classify_platform_orgs, config_orgs_missing_on_platform, make_org_info,
    make_set_obj, validate_org_fields, validate_set_fields,
)
from editor_batch import (
    BackgroundJob, fetch_platform_orgs_via_inspection, resolve_inspection_command,
)
from midea_core import ui_kit

# ---------------------------------------------------------------- 新增 / 编辑物料对话框


def _form_label(form, row, text, fam):
    """表单行标题标签（小号灰字，贴左）。"""
    tk.Label(form, text=text, bg=CARD, fg=TEXT2, font=(fam, 11), anchor="w").grid(
        row=row, column=0, sticky="w", pady=(0, 2))


def _form_entry(parent, var, fam, width=34, font=None):
    """描边输入框（外框 + Entry）：返回 (外框, Entry)。"""
    wrapf = tk.Frame(parent, bg=CARD, highlightthickness=1, highlightbackground=BORDER, highlightcolor=BLUE)
    e = tk.Entry(wrapf, textvariable=var, bd=0, relief="flat", bg=CARD, fg=INK,
                 insertbackground=INK, font=font or (fam, 11), width=width,
                 disabledbackground=CARD_ALT, disabledforeground=HINT)
    e.pack(fill="x", padx=7, pady=4)
    return wrapf, e


def _dialog_buttons(body, fam, ok_text, ok_cmd, cancel_cmd):
    """弹窗底部按钮行（右侧主按钮 + 取消），返回主按钮控件。"""
    btns = tk.Frame(body, bg=CARD)
    btns.pack(fill="x")
    ok_btn = _primary_btn(btns, ok_text, ok_cmd, fam)
    ok_btn.pack(side="right")
    _ghost_btn(btns, "取消", cancel_cmd, fam).pack(side="right", padx=(0, 8))
    return ok_btn


class BaseDialog(tk.Toplevel):
    """弹窗公共基类：统一 transient、按父窗口居中定位、延迟 grab/focus、Escape 与关闭按钮。
    子类先调用 super().__init__(parent, title, min_w=..., min_h=..., minsize=..., resizable=?)，
    建好控件后调用 self._finish_dialog(close_cmd=..., on_enter=...)；
    需要自定义初始焦点时覆盖 _initial_focus() 并返回要聚焦的控件（可先做选中文本等动作）。"""

    def __init__(self, parent, title, min_w=0, min_h=0, minsize=None, resizable=None):
        super().__init__(parent)
        _apply_window_icon(self)
        self._dlg_parent = parent
        self._dlg_min_w = max(0, int(min_w or 0))
        self._dlg_min_h = max(0, int(min_h or 0))
        self._dlg_minsize = minsize
        self.result = None
        self.configure(bg=BG)
        self.title(title)
        if resizable is not None:
            self.resizable(bool(resizable), bool(resizable))
        try:
            self.transient(parent)
        except Exception:
            pass

    def _initial_focus(self):
        """激活后要聚焦的控件；返回 None 表示不额外聚焦（仅 grab + focus_force）。"""
        return None

    def _build_dialog_body(self, fam, title, desc, wrap=430, grid_weight=True):
        """弹窗通用外壳：描边卡片 + 标题 + 说明文字 + 表单容器。
        返回 (body, form)：body 用于放错误提示与底部按钮，form 放输入行（默认启用第 0 列伸缩）。"""
        wrapf = ui_kit.RoundedCard(self, fill=CARD, outer_bg=BG, padx=18, pady=16)
        wrapf.pack(fill="both", expand=True, padx=12, pady=12)
        body = wrapf.body
        tk.Label(body, text=title, bg=CARD, fg=INK, font=(fam, 15, "bold")).pack(anchor="w")
        _wrapped_label(
            body, bg=CARD, fg=MUTED, font=(fam, 10), justify="left", wraplength=wrap, text=desc,
        ).pack(fill="x", pady=(2, 10))
        form = tk.Frame(body, bg=CARD)
        form.pack(fill="x")
        if grid_weight:
            form.grid_columnconfigure(0, weight=1)
        return body, form

    def _finish_dialog(self, close_cmd=None, escape_cmd=None, on_enter=None):
        """子类控件建完后调用：绑定兜底关闭 / 回车，按父窗口居中定位，30ms 后置前并 grab。"""
        close_cmd = close_cmd or getattr(self, "_cancel", None) or self.destroy
        escape_cmd = escape_cmd or close_cmd
        if on_enter is not None:
            self.bind("<Return>", lambda e: on_enter())
        self.bind("<Escape>", lambda e: escape_cmd())
        self.protocol("WM_DELETE_WINDOW", close_cmd)
        self.update_idletasks()
        w = max(self._dlg_min_w, self.winfo_reqwidth())
        h = max(self._dlg_min_h, self.winfo_reqheight())
        parent = self._dlg_parent
        try:
            px, py = parent.winfo_rootx(), parent.winfo_rooty()
            pw, ph = max(1, parent.winfo_width()), max(1, parent.winfo_height())
        except Exception:
            px = py = 0
            pw, ph = self.winfo_screenwidth(), self.winfo_screenheight()
        x = max(0, px + (pw - w) // 2)
        y = max(0, py + (ph - h) // 2)
        self.geometry(f"{w}x{h}+{x}+{y}")
        if self._dlg_minsize:
            self.minsize(*self._dlg_minsize)
        self.after(30, self._activate)
        self.after(20, self._refit_size)

    def _refit_size(self):
        """首次布局后再量一次内容尺寸：ttk 控件与折行标签的实际高度要在窗口映射后才确定，
        避免底部按钮被裁掉（编辑物料等较矮的弹窗最容易出现）。"""
        try:
            if not self.winfo_exists():
                return
            self.update_idletasks()
            cur_w, cur_h = self.winfo_width(), self.winfo_height()
            w = max(cur_w, self.winfo_reqwidth())
            h = max(cur_h, self.winfo_reqheight())
            if (w, h) != (cur_w, cur_h):
                self.geometry(f"{w}x{h}+{self.winfo_x()}+{self.winfo_y()}")
        except Exception:
            pass

    def _activate(self):
        try:
            if not self.winfo_exists():
                return
            self.grab_set()
            self.lift()
            self.focus_force()
            w = self._initial_focus()
            if w is not None:
                w.focus_set()
        except Exception:
            pass


def _btn_outer_bg(parent):
    try:
        bg = parent.cget("bg")
        if bg:
            return bg
    except Exception:
        pass
    return CARD


def _primary_btn(parent, text, command, fam, small=False):
    return ui_kit.PillButton(
        parent, text, command, variant="primary",
        font=(fam, ui_kit.F_CAPTION if small else ui_kit.F_BODY, "bold"),
        outer_bg=_btn_outer_bg(parent),
        padx=12 if small else 16, pady=5 if small else 8,
    )


def _ghost_btn(parent, text, command, fam, small=False, danger=False, blue=False):
    fg = DANGER if danger else (BLUE if blue else TEXT2)
    return ui_kit.PillButton(
        parent, text, command, variant="ghost",
        font=(fam, ui_kit.F_CAPTION if small else ui_kit.F_BODY, "bold"),
        outer_bg=_btn_outer_bg(parent),
        padx=6 if small else 12, pady=4 if small else 6,
        fg=fg,
    )


_WRAP_MEASURE_CACHE = {}


def _measure_px(font, text):
    """font.measure 的缓存版：Tk 的 measure 每次都是一次 Tcl 调用，状态栏/详情折行时重复量同一批前缀很费时。"""
    key = (getattr(font, "name", id(font)), text)
    v = _WRAP_MEASURE_CACHE.get(key)
    if v is None:
        v = font.measure(text)
        if len(_WRAP_MEASURE_CACHE) > 8192:
            _WRAP_MEASURE_CACHE.clear()
        _WRAP_MEASURE_CACHE[key] = v
    return v


def _wrap_text_px(text, width_px, font):
    """按像素宽度折行：中文逐字可断，连续 ASCII 串（数字/编码/URL 等）保持整体，空白处可断。
    font 需提供 measure(str) -> 像素宽度。返回行列表（保留原文中的空行）。"""
    max_w = max(20, int(width_px))
    out = []
    for para in str(text or "").split("\n"):
        if para.strip() == "":
            out.append("")
            continue
        tokens = re.findall(r"[A-Za-z0-9_./:%+\-]+|\s+|.", para)
        cur = ""
        for tk in tokens:
            if tk.isspace() and not cur:
                continue
            cand = cur + tk
            if cur and _measure_px(font, cand) > max_w:
                out.append(cur.rstrip())
                cur = "" if tk.isspace() else tk
            else:
                cur = cand
        out.append(cur.rstrip())
    # 超长单 token（无空格英文/长 URL）：逐字符再折
    fixed = []
    for ln in out:
        if ln and _measure_px(font, ln) > max_w:
            buf = ""
            for ch in ln:
                if buf and _measure_px(font, buf + ch) > max_w:
                    fixed.append(buf)
                    buf = ch
                else:
                    buf += ch
            if buf:
                fixed.append(buf)
        else:
            fixed.append(ln)
    return fixed or [""]

