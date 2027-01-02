# -*- coding: utf-8 -*-
"""Apple 风格 Tkinter 控件与设计令牌（颜色 / 字体 / 圆角）。

Tkinter 没有 CSS 圆角、backdrop-filter 与 spring 动画，这里用 Canvas 自绘
圆角卡片、胶囊按钮、开关、分段控件与填充式输入框，配合系统字体和 Apple
系统色板，近似 Apple 的视觉语言（层次、留白、单一主色、即时反馈）。
"""
from __future__ import annotations

import tkinter as tk

# ---- 颜色（Apple 系统色板） ----
BG = "#F5F5F7"
CARD = "#FFFFFF"
CARD_ALT = "#F2F2F7"
SEPARATOR = "#E5E5EA"
INK = "#1D1D1F"
TEXT2 = "#3A3A3C"
MUTED = "#6E6E73"
HINT = "#AEAEB2"
ACCENT = "#0071E3"
ACCENT_HOVER = "#0077ED"
ACCENT_PRESSED = "#0064C8"
ON_ACCENT = "#FFFFFF"
SELECTED_BG = "#E8F1FC"
HOVER_BG = "#F5F5F7"
SUCCESS = "#248A3D"
WARNING = "#C93400"
WARNING_BG = "#FFF4E5"
WARNING_BORDER = "#FFD8A8"
DANGER = "#D70015"
DISABLED_BG = "#E5E5EA"
DISABLED_FG = "#AEAEB2"
BADGE_BG = "#F2F2F7"
BADGE_FG = "#6E6E73"

# ---- 字号（pt） ----
F_TITLE = 20
F_SECTION = 13
F_BODY = 13
F_CAPTION = 11
F_SMALL = 10

# ---- 圆角 ----
R_CARD = 12
R_CONTROL = 8
R_PILL = 999


def round_rect(canvas, x1, y1, x2, y2, r, **kw):
    """在 Canvas 上画圆角矩形（smooth polygon）。"""
    r = max(0.0, min(r, (x2 - x1) / 2.0, (y2 - y1) / 2.0))
    pts = [
        x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
        x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
        x1, y2, x1, y2 - r, x1, y1 + r, x1, y1,
    ]
    return canvas.create_polygon(pts, smooth=True, **kw)


class RoundedCard(tk.Frame):
    """圆角卡片：Frame 作为内容容器（尺寸随内容自动决定），底层 Canvas 画圆角背景。"""

    def __init__(self, parent, *, fill=CARD, outer_bg=BG, radius=R_CARD, border=SEPARATOR,
                 padx=0, pady=0):
        super().__init__(parent, bg=outer_bg, highlightthickness=0, bd=0)
        self._fill = fill
        self._border = border
        self._radius = radius
        self._bg = tk.Canvas(self, bg=outer_bg, highlightthickness=0, bd=0)
        self._bg.place(x=0, y=0, relwidth=1, relheight=1)
        self.body = tk.Frame(self, bg=fill)
        self.body.pack(fill="both", expand=True, padx=padx, pady=pady)
        self.bind("<Configure>", self._on_configure)

    def set_colors(self, fill=None, border=None):
        if fill is not None:
            self._fill = fill
            self.body.configure(bg=fill)
        if border is not None:
            self._border = border
        self._redraw()

    def _on_configure(self, _e=None):
        self._redraw()

    def _redraw(self):
        try:
            w, h = self.winfo_width(), self.winfo_height()
        except Exception:
            return
        if w <= 2 or h <= 2:
            return
        c = self._bg
        c.delete("all")
        round_rect(c, 1, 1, w - 1, h - 1, self._radius, fill=self._fill,
                   outline=self._border, width=1)


class PillButton(tk.Canvas):
    """胶囊按钮：variant = primary（实心蓝）/ secondary（浅灰）/ ghost（文字）/ danger。"""

    def __init__(self, parent, text="", command=None, *, variant="primary", font=None,
                 outer_bg=BG, padx=16, pady=8, radius=R_PILL, state="normal", min_width=0, fg=None):
        super().__init__(parent, bg=outer_bg, highlightthickness=0, bd=0, cursor="hand2")
        self._fg = fg
        self._text = str(text)
        self._command = command
        self._variant = variant
        self._font = font
        self._padx = padx
        self._pady = pady
        self._radius = radius
        self._state = state
        self._min_width = min_width
        self._hover = False
        self._press = False
        self.bind("<Configure>", lambda _e: self._draw())
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        self._draw()

    # 兼容 tk.Button 的常用接口
    def config(self, **kw):
        self.configure(**kw)

    def configure(self, **kw):
        if not kw:
            return super().configure()
        for key in ("text", "state", "command", "variant"):
            if key in kw:
                val = kw.pop(key)
                setattr(self, "_" + key, str(val) if key in ("text", "state") else val)
        kw.pop("bg", None)
        kw.pop("activebackground", None)
        kw.pop("activeforeground", None)
        kw.pop("disabledforeground", None)
        kw.pop("fg", None)
        kw.pop("font", None)
        if kw:
            super().configure(**kw)
        self._draw()

    def cget(self, key):
        if key == "state":
            return self._state
        if key == "text":
            return self._text
        return super().cget(key)

    def keys(self):
        ks = list(super().configure().keys())
        if "text" not in ks:
            ks.append("text")
        return ks

    def __getitem__(self, key):
        return self.cget(key)

    def invoke(self):
        if self._state == "normal" and callable(self._command):
            return self._command()
        return None

    def _on_enter(self, _e=None):
        self._hover = True
        self._draw()

    def _on_leave(self, _e=None):
        self._hover = False
        self._press = False
        self._draw()

    def _on_press(self, _e=None):
        if self._state == "normal":
            self._press = True
            self._draw()

    def _on_release(self, event=None):
        was_press = self._press
        self._press = False
        self._draw()
        if was_press and self._state == "normal" and event is not None:
            try:
                inside = 0 <= event.x <= self.winfo_width() and 0 <= event.y <= self.winfo_height()
            except Exception:
                inside = True
            if inside:
                self.invoke()

    def _colors(self):
        if self._state != "normal":
            return (DISABLED_BG, DISABLED_FG, DISABLED_BG) if self._variant in ("primary", "danger") \
                else ("", HINT, "")
        if self._variant == "primary":
            fill = ACCENT_PRESSED if self._press else (ACCENT_HOVER if self._hover else ACCENT)
            return fill, ON_ACCENT, fill
        if self._variant == "danger":
            return DANGER, ON_ACCENT, DANGER
        if self._variant == "secondary":
            fill = "#E4E4E9" if self._press else ("#E8E8ED" if self._hover else CARD_ALT)
            return fill, INK, fill
        if self._fg:
            return "", self._fg, ""
        return "", (ACCENT if self._hover else TEXT2), ""

    def _draw(self):
        f = self._font or ("Microsoft YaHei UI", F_BODY)
        self.delete("all")
        tmp = self.create_text(0, 0, text=self._text, font=f, anchor="nw")
        bbox = self.bbox(tmp)
        tw = (bbox[2] - bbox[0]) if bbox else 0
        th = (bbox[3] - bbox[1]) if bbox else 0
        self.delete(tmp)
        w = max(self._min_width, int(tw + 2 * self._padx))
        h = int(th + 2 * self._pady)
        fill, fg, outline = self._colors()
        if fill:
            round_rect(self, 1, 1, w - 1, h - 1, min(self._radius, h / 2), fill=fill, outline=outline)
        self.create_text(w / 2, h / 2, text=self._text, fill=fg, font=f, anchor="center")
        try:
            if int(float(self.cget("width"))) != w or int(float(self.cget("height"))) != h:
                super().configure(width=w, height=h)
        except Exception:
            pass


class Switch(tk.Canvas):
    """iOS 风格开关：Canvas 画轨道与滑块，点击切换 BooleanVar。"""

    def __init__(self, parent, variable=None, command=None, *, outer_bg=CARD,
                 state="normal", width=42, height=26):
        super().__init__(parent, bg=outer_bg, highlightthickness=0, bd=0, cursor="hand2",
                         width=width, height=height)
        self._var = variable
        self._command = command
        self._state = state
        self._cw = width
        self._ch = height
        self.bind("<Button-1>", self._toggle)
        if self._var is not None:
            try:
                self._var.trace_add("write", lambda *a: self._draw())
            except Exception:
                pass
        self._draw()

    def config(self, **kw):
        self.configure(**kw)

    def configure(self, **kw):
        if not kw:
            return super().configure()
        if "state" in kw:
            self._state = str(kw.pop("state"))
        kw.pop("bg", None)
        if kw:
            super().configure(**kw)
        self._draw()

    def cget(self, key):
        if key == "state":
            return self._state
        return super().cget(key)

    def __getitem__(self, key):
        return self.cget(key)

    def invoke(self):
        self._toggle()

    def _on(self):
        try:
            return bool(self._var.get()) if self._var is not None else False
        except Exception:
            return False

    def _toggle(self, _e=None):
        if self._state != "normal" or self._var is None:
            return
        self._var.set(not self._var.get())
        self._draw()
        if callable(self._command):
            self._command()

    def _draw(self):
        self.delete("all")
        w, h = self._cw, self._ch
        on = self._on() and self._state == "normal"
        if self._state != "normal":
            track = "#E5E5EA"
        elif on:
            track = SUCCESS
        else:
            track = "#D1D1D6"
        round_rect(self, 0, 0, w, h, h / 2, fill=track, outline=track)
        r = h / 2 - 2
        cx = (w - h / 2) if on else (h / 2)
        self.create_oval(cx - r, h / 2 - r, cx + r, h / 2 + r, fill="#FFFFFF", outline="")


class SegmentedControl(tk.Canvas):
    """分段控件：options = [(value, label), ...]；选中段白底蓝字，轨道浅灰。"""

    def __init__(self, parent, options, variable=None, command=None, *, outer_bg=CARD,
                 font=None, height=32, state="normal", width=160):
        super().__init__(parent, bg=outer_bg, highlightthickness=0, bd=0, width=width, height=height)
        self._opts = [(str(v), str(t)) for v, t in options]
        self._var = variable
        self._command = command
        self._font = font
        self._ch = height
        self._state = state
        self._hover_idx = None
        self._disabled = set()
        self.bind("<Configure>", lambda _e: self._draw())
        self.bind("<Motion>", self._on_motion)
        self.bind("<Leave>", lambda _e: self._set_hover(None))
        self.bind("<Button-1>", self._on_click)
        if self._var is not None:
            try:
                self._var.trace_add("write", lambda *a: self._draw())
            except Exception:
                pass
        self._draw()

    def config(self, **kw):
        self.configure(**kw)

    def configure(self, **kw):
        if not kw:
            return super().configure()
        if "state" in kw:
            self._state = str(kw.pop("state"))
        kw.pop("bg", None)
        if kw:
            super().configure(**kw)
        self._draw()

    def cget(self, key):
        if key == "state":
            return self._state
        return super().cget(key)

    def __getitem__(self, key):
        return self.cget(key)

    def set_disabled_values(self, values):
        self._disabled = {str(v) for v in values}
        self._draw()

    def _current(self):
        try:
            return str(self._var.get()) if self._var is not None else ""
        except Exception:
            return ""

    def _index_at(self, x, w):
        n = max(1, len(self._opts))
        seg = (w - 4) / n
        idx = int((x - 2) // seg)
        return max(0, min(n - 1, idx))

    def _on_motion(self, e):
        w = self.winfo_width()
        idx = self._index_at(e.x, w) if w > 4 else None
        self._set_hover(idx)

    def _set_hover(self, idx):
        if self._hover_idx != idx:
            self._hover_idx = idx
            self._draw()

    def _on_click(self, e):
        if self._state != "normal" or not self._opts:
            return
        w = self.winfo_width()
        if w <= 4:
            return
        idx = self._index_at(e.x, w)
        val = self._opts[idx][0]
        if val in self._disabled:
            return
        if self._var is not None:
            self._var.set(val)
        self._draw()
        if callable(self._command):
            self._command()

    def _draw(self):
        self.delete("all")
        w = self.winfo_width() if self.winfo_width() > 4 else 200
        h = self._ch
        f = self._font or ("Microsoft YaHei UI", F_CAPTION)
        round_rect(self, 1, 1, w - 1, h - 1, R_CONTROL, fill=CARD_ALT, outline=CARD_ALT)
        n = max(1, len(self._opts))
        seg = (w - 4) / n
        cur = self._current()
        for i, (val, label) in enumerate(self._opts):
            x1 = 2 + i * seg
            x2 = x1 + seg
            selected = (val == cur)
            if selected:
                round_rect(self, x1 + 1, 3, x2 - 1, h - 3, max(2, R_CONTROL - 2),
                           fill=CARD, outline=SEPARATOR)
            fg = INK if selected else MUTED
            if self._state != "normal" or val in self._disabled:
                fg = HINT
            self.create_text((x1 + x2) / 2, h / 2, text=label, fill=fg,
                             font=(f[0], f[1], "bold") if selected else f, anchor="center")


class Stepper(tk.Frame):
    """步进器：− 值 ＋，取值来自 values 列表（value_var 存字符串）。"""

    def __init__(self, parent, value_var, values, command=None, *, bg=CARD, font=None,
                 width=112, height=30):
        super().__init__(parent, bg=bg)
        self._var = value_var
        self._values = [str(v) for v in values]
        self._command = command
        self._font = font or ("Microsoft YaHei UI", F_BODY)
        self._cw = width
        self._ch = height
        self._minus = PillButton(self, "−", self._dec, variant="secondary", outer_bg=bg,
                                 font=self._font, padx=10, pady=2, radius=R_CONTROL, min_width=30)
        self._minus.pack(side="left")
        self._label = tk.Label(self, textvariable=value_var, bg=bg, fg=INK, font=self._font,
                               width=3, anchor="center")
        self._label.pack(side="left", padx=(4, 4))
        self._plus = PillButton(self, "＋", self._inc, variant="secondary", outer_bg=bg,
                                font=self._font, padx=10, pady=2, radius=R_CONTROL, min_width=30)
        self._plus.pack(side="left")

    def _idx(self):
        try:
            cur = str(self._var.get())
        except Exception:
            cur = ""
        return self._values.index(cur) if cur in self._values else 0

    def _set(self, i):
        i = max(0, min(len(self._values) - 1, i))
        if self._var is not None:
            self._var.set(self._values[i])
        if callable(self._command):
            self._command()

    def _dec(self):
        self._set(self._idx() - 1)

    def _inc(self):
        self._set(self._idx() + 1)

    def config(self, **kw):
        self.configure(**kw)

    def configure(self, **kw):
        if not kw:
            return super().configure()
        if "state" in kw:
            st = str(kw.pop("state"))
            self._minus.config(state=st)
            self._plus.config(state=st)
        if kw:
            super().configure(**kw)

    def cget(self, key):
        if key == "state":
            return self._minus.cget("state")
        return super().cget(key)

    def __getitem__(self, key):
        return self.cget(key)


class FilledEntry(tk.Canvas):
    """浅灰填充圆角输入框（无边框，聚焦时蓝色描边）。"""

    def __init__(self, parent, textvariable=None, *, width=160, height=30, outer_bg=CARD,
                 fill=CARD_ALT, border=None, radius=R_CONTROL, font=None, show=None, placeholder=""):
        super().__init__(parent, bg=outer_bg, highlightthickness=0, bd=0, width=width, height=height)
        self._fill = fill
        self._border = border
        self._radius = radius
        self._focused = False
        self._cw = width
        self._ch = height
        self._placeholder = placeholder
        self._font = font or ("Microsoft YaHei UI", F_BODY)
        self._textvariable = textvariable
        self.entry = tk.Entry(self, textvariable=textvariable, bd=0, relief="flat", bg=fill,
                              fg=INK, insertbackground=INK, font=self._font,
                              highlightthickness=0, show=show)
        self._win = self.create_window(10, height / 2, window=self.entry, anchor="w")
        self._ph = tk.Label(self, text=placeholder, bg=fill, fg=HINT, font=self._font, anchor="w")
        self._ph_win = self.create_window(10, height / 2, window=self._ph, anchor="w")
        self._ph.bind("<Button-1>", lambda _e: self.entry.focus_set())
        self.bind("<Configure>", self._on_configure)
        self.entry.bind("<FocusIn>", lambda _e: self._set_focus(True), add="+")
        self.entry.bind("<FocusOut>", lambda _e: self._set_focus(False), add="+")
        self.bind("<Button-1>", lambda _e: self.entry.focus_set())
        if textvariable is not None:
            try:
                textvariable.trace_add("write", lambda *a: self._update_placeholder())
            except Exception:
                pass
        self._draw()

    def config(self, **kw):
        self.configure(**kw)

    def configure(self, **kw):
        if not kw:
            return super().configure()
        if "state" in kw:
            self.entry.config(state=kw.pop("state"))
        if "show" in kw:
            self.entry.config(show=kw.pop("show"))
        if kw:
            super().configure(**kw)

    def _update_placeholder(self):
        try:
            empty = not self.entry.get()
        except Exception:
            empty = True
        show = bool(self._placeholder) and empty and not self._focused
        try:
            self.itemconfigure(self._ph_win, state=("normal" if show else "hidden"))
            if show:
                self.tag_raise(self._ph_win)
        except Exception:
            pass

    def _on_configure(self, e):
        try:
            self.itemconfigure(self._win, width=max(1, e.width - 20))
            self.coords(self._win, 10, e.height / 2)
            self.itemconfigure(self._ph_win, width=max(1, e.width - 20))
            self.coords(self._ph_win, 10, e.height / 2)
        except Exception:
            pass
        self._draw(e.width, e.height)

    def _set_focus(self, v):
        self._focused = v
        self._draw()
        self._update_placeholder()

    def focus_set(self):
        return self.entry.focus_set()

    def get(self):
        return self.entry.get()

    def bind(self, sequence=None, func=None, add=None):
        if sequence in ("<Return>", "<KP_Enter>"):
            return self.entry.bind(sequence, func, add)
        return super().bind(sequence, func, add)

    def _draw(self, w=None, h=None):
        if w is None:
            w = self.winfo_width()
        if h is None:
            h = self.winfo_height()
        if w <= 2 or h <= 2:
            return
        self.delete("bg")
        outline = ACCENT if self._focused else (self._border or self._fill)
        round_rect(self, 1, 1, w - 1, h - 1, self._radius, fill=self._fill,
                   outline=outline, width=(2 if self._focused else 1), tags="bg")
        self.tag_lower("bg")
        self._update_placeholder()
