# -*- coding: utf-8 -*-
"""启动界面的「平台账号」输入条（Apple 风格圆角卡片，与「全局设置」条一致）。

用户名 / 密码默认以星号显示，可勾选「显示」临时查看；「加密保存(仅本机)」决定是否用 DPAPI 写入
credentials.json；「保存账号」保存后重载凭据、刷新前置提示。
"""
from __future__ import annotations

import os
import tkinter as tk

from . import ui_kit

DEFAULT_PALETTE = {
    "card": ui_kit.CARD,
    "card_alt": ui_kit.CARD_ALT,
    "ink": ui_kit.INK,
    "text2": ui_kit.TEXT2,
    "muted": ui_kit.MUTED,
    "border": ui_kit.SEPARATOR,
    "accent": ui_kit.ACCENT,
    "accent_hover": ui_kit.ACCENT_HOVER,
    "danger": ui_kit.DANGER,
    "amber": ui_kit.WARNING,
    "green": ui_kit.SUCCESS,
}


class AccountBar:
    """平台账号输入条：用户名 / 密码 / 显示 / 加密保存(仅本机) / 保存账号 + 状态文字。"""

    def __init__(self, root, parent, fam, palette=None, on_saved=None, padx=0, pady=(6, 0)):
        self.root = root
        self.fam = fam
        self.pal = dict(DEFAULT_PALETTE)
        if palette:
            self.pal.update(palette)
        self.on_saved = on_saved
        self._padx = padx
        self._pady = pady
        self._loaded = {}
        self._build(parent)
        self.root.bind("<FocusOut>", self._on_focus_out, add="+")
        self.refresh()

    # ---------------- 构建

    def _build(self, parent):
        p = self.pal
        fam = self.fam
        card = ui_kit.RoundedCard(parent, fill=p["card"], outer_bg=ui_kit.BG, border=p["border"],
                                  padx=12, pady=8)
        card.pack(fill="x", padx=self._padx, pady=self._pady)
        self.card = card
        inner = card.body
        tk.Label(inner, text="平台账号", bg=p["card"], fg=p["ink"], font=(fam, ui_kit.F_BODY, "bold")).pack(
            side="left", padx=(0, 12))

        tk.Label(inner, text="用户名", bg=p["card"], fg=p["text2"], font=(fam, ui_kit.F_BODY)).pack(side="left")
        self.user_var = tk.StringVar(master=self.root)
        self.user_entry = ui_kit.FilledEntry(inner, textvariable=self.user_var, width=96, height=30,
                                             outer_bg=p["card"], fill=p["card_alt"],
                                             font=(fam, ui_kit.F_BODY), show="*")
        self.user_entry.pack(side="left", padx=(6, 12))
        tk.Label(inner, text="密码", bg=p["card"], fg=p["text2"], font=(fam, ui_kit.F_BODY)).pack(side="left")
        self.pass_var = tk.StringVar(master=self.root)
        self.pass_entry = ui_kit.FilledEntry(inner, textvariable=self.pass_var, width=96, height=30,
                                             outer_bg=p["card"], fill=p["card_alt"],
                                             font=(fam, ui_kit.F_BODY), show="*")
        self.pass_entry.pack(side="left", padx=(6, 10))
        self.show_var = tk.BooleanVar(master=self.root, value=False)
        tk.Checkbutton(
            inner, text="显示", variable=self.show_var, command=self.toggle_visibility,
            bg=p["card"], activebackground=p["card"], fg=p["muted"], selectcolor=p["card"],
            font=(fam, ui_kit.F_CAPTION), bd=0, highlightthickness=0, padx=0, pady=0, cursor="hand2",
        ).pack(side="left", padx=(0, 8))
        self.encrypt_var = tk.BooleanVar(master=self.root, value=False)
        self.encrypt_cb = tk.Checkbutton(
            inner, text="加密保存(仅本机)", variable=self.encrypt_var,
            bg=p["card"], activebackground=p["card"], fg=p["muted"], selectcolor=p["card"],
            font=(fam, ui_kit.F_CAPTION), bd=0, highlightthickness=0, padx=0, pady=0, cursor="hand2",
        )
        self.encrypt_cb.pack(side="left", padx=(0, 8))
        if os.name != "nt":
            self.encrypt_cb.config(state="disabled")
        self.save_btn = ui_kit.PillButton(
            inner, "保存账号", self.save, variant="primary", font=(fam, ui_kit.F_CAPTION, "bold"),
            outer_bg=p["card"], padx=12, pady=5,
        )
        self.save_btn.pack(side="left")
        self.status_lbl = tk.Label(inner, text="", bg=p["card"], fg=p["muted"], font=(fam, ui_kit.F_CAPTION), anchor="e")
        self.status_lbl.pack(side="right", padx=(10, 0))
        for entry in (self.user_entry, self.pass_entry):
            entry.bind("<Return>", lambda _e: self.save())
            entry.entry._midea_secret = True

    # ---------------- 读取 / 显示 / 保存

    def refresh(self):
        """从 credentials.json 读回已保存的账号到输入框（星号显示）。"""
        from . import credentials as cred
        info = cred.read_credentials()
        self._loaded = info
        self.user_var.set(info.get("username") or "")
        self.pass_var.set(info.get("password") or "")
        default_enc = bool(info.get("encrypted"))
        if os.name == "nt" and (not info.get("exists") or info.get("decrypt_failed")):
            default_enc = True
        self.encrypt_var.set(default_enc)
        if info.get("decrypt_failed"):
            self.status_lbl.config(text="无法解密，请重输", fg=self.pal["amber"])
        elif info.get("username") and info.get("password"):
            self.status_lbl.config(text="已读取", fg=self.pal["muted"])
        elif info.get("exists"):
            self.status_lbl.config(text="不完整", fg=self.pal["amber"])
        else:
            self.status_lbl.config(text="未配置", fg=self.pal["amber"])
        return info

    def toggle_visibility(self):
        show = "" if self.show_var.get() else "*"
        self.user_entry.config(show=show)
        self.pass_entry.config(show=show)

    def _on_focus_out(self, _event=None):
        try:
            self.root.after(80, self._hide_if_inactive)
        except Exception:
            pass

    def _hide_if_inactive(self):
        try:
            if not self.root.winfo_exists():
                return
            from .account_ui import window_is_active
            active = bool(window_is_active(self.root))
        except Exception:
            active = True
        if not active and self.show_var.get():
            self.show_var.set(False)
            self.toggle_visibility()

    def save(self):
        """校验并保存账号到 credentials.json，成功返回 True。"""
        from . import credentials as cred
        user = self.user_var.get().strip()
        pwd = self.pass_var.get()
        if not user:
            self.status_lbl.config(text="请填用户名", fg=self.pal["danger"])
            self.user_entry.focus_set()
            return False
        if not pwd:
            self.status_lbl.config(text="请填密码", fg=self.pal["danger"])
            self.pass_entry.focus_set()
            return False
        info = self._loaded if isinstance(self._loaded, dict) else {}
        if info.get("username") == user and info.get("password") == pwd:
            self.status_lbl.config(text="未修改", fg=self.pal["muted"])
            return True
        encrypt = bool(self.encrypt_var.get()) if os.name == "nt" else False
        ok, msg = cred.save_credentials(user, pwd, encrypt=encrypt)
        if not ok:
            self.status_lbl.config(text=msg, fg=self.pal["danger"])
            return False
        cred.reload_credentials()
        self.refresh()
        env_override = bool(os.environ.get("MIDEA_GSC_USER") or os.environ.get("MIDEA_GSC_PASS"))
        note = "已保存"
        if env_override:
            note += "；注意：环境变量 MIDEA_GSC_USER / MIDEA_GSC_PASS 优先"
            self.status_lbl.config(text=note, fg=self.pal["amber"])
        else:
            self.status_lbl.config(text=note, fg=self.pal["green"])
        if callable(self.on_saved):
            try:
                self.on_saved(note)
            except Exception:
                pass
        return True
