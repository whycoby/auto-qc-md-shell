# -*- coding: utf-8 -*-
"""启动界面的「全局设置」输入条（Apple 风格圆角卡片，与「平台账号」条一致）。

检验员 / 批次后缀 直接显示在启动界面「平台账号」下方，
点「保存设置」写回 material_specs.json 顶层 settings（校验与备份复用 settings_ui）。
"""
from __future__ import annotations

import tkinter as tk

from . import ui_kit
from .account_bar import DEFAULT_PALETTE


class SettingsBar:
    """全局设置输入条：检验员 / 批次后缀 + 保存设置 + 状态文字。"""

    def __init__(self, root, parent, fam, palette=None, on_saved=None, padx=0, pady=(0, 4)):
        self.root = root
        self.fam = fam
        self.pal = dict(DEFAULT_PALETTE)
        if palette:
            self.pal.update(palette)
        self.on_saved = on_saved
        self._padx = padx
        self._pady = pady
        self._build(parent)
        self.refresh()

    # ---------------- 构建

    def _field(self, parent, label, width):
        p = self.pal
        fam = self.fam
        tk.Label(parent, text=label, bg=p["card"], fg=p["text2"], font=(fam, ui_kit.F_BODY)).pack(side="left")
        var = tk.StringVar(master=self.root)
        entry = ui_kit.FilledEntry(parent, textvariable=var, width=width, height=30,
                                   outer_bg=p["card"], fill=p["card_alt"], font=(fam, ui_kit.F_BODY))
        entry.pack(side="left", padx=(6, 12))
        entry.bind("<Return>", lambda _e: self.save())
        return var, entry

    def _build(self, parent):
        p = self.pal
        fam = self.fam
        card = ui_kit.RoundedCard(parent, fill=p["card"], outer_bg=ui_kit.BG, border=p["border"],
                                  padx=12, pady=8)
        card.pack(fill="x", padx=self._padx, pady=self._pady)
        self.card = card
        inner = card.body

        tk.Label(inner, text="全局设置", bg=p["card"], fg=p["ink"], font=(fam, ui_kit.F_BODY, "bold")).pack(
            side="left", padx=(0, 12))

        self.inspector_var, self.inspector_entry = self._field(inner, "检验员", 112)
        self.suffix_var, self.suffix_entry = self._field(inner, "批次后缀", 112)

        self.save_btn = ui_kit.PillButton(
            inner, "保存设置", self.save, variant="primary", font=(fam, ui_kit.F_CAPTION, "bold"),
            outer_bg=p["card"], padx=12, pady=5,
        )
        self.save_btn.pack(side="left")
        self.status_lbl = tk.Label(inner, text="", bg=p["card"], fg=p["muted"], font=(fam, ui_kit.F_CAPTION), anchor="e")
        self.status_lbl.pack(side="right", padx=(10, 0))

    # ---------------- 读取 / 保存

    def refresh(self):
        """从 material_specs.json 顶层 settings 读回当前值。"""
        from . import settings_ui
        cur = settings_ui.read_current_settings()
        self.inspector_var.set(cur["inspector"])
        self.suffix_var.set(cur["batch_suffix"])
        self.status_lbl.config(text="已读取 material_specs.json", fg=self.pal["muted"])
        return cur

    def save(self):
        """校验并保存设置到 material_specs.json，成功返回 True。"""
        from . import settings_ui
        ok, msg = settings_ui.save_settings(self.inspector_var.get(), self.suffix_var.get())
        if not ok:
            self.status_lbl.config(text=msg, fg=self.pal["danger"])
            return False
        self.refresh()
        self.status_lbl.config(text=msg, fg=self.pal["green"])
        if callable(self.on_saved):
            try:
                self.on_saved(msg)
            except Exception:
                pass
        return True
