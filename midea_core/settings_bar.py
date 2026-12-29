# -*- coding: utf-8 -*-
"""启动界面的「全局设置」输入条（样式与「平台账号」条一致）。

检验员 / 批次后缀 / 更新源 / 共享锁目录 直接显示在启动界面「平台账号」下方，
点「保存设置」写回 material_specs.json 顶层 settings（校验与备份复用 settings_ui）。
"""
from __future__ import annotations

import tkinter as tk

from .account_bar import DEFAULT_PALETTE


class SettingsBar:
    """全局设置输入条：检验员 / 批次后缀 / 更新源 / 共享锁目录 + 保存设置 + 状态文字。"""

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

    def _entry(self, parent, var, width):
        p = self.pal
        entry = tk.Entry(
            parent, textvariable=var, width=width, bd=0, relief="flat",
            bg=p["card_alt"], fg=p["ink"], insertbackground=p["ink"], font=(self.fam, 9),
            highlightthickness=1, highlightbackground=p["border"], highlightcolor=p["accent"],
        )
        entry.pack(side="left", padx=(6, 12), ipady=3)
        entry.bind("<Return>", lambda _e: self.save())
        return entry

    def _field(self, parent, label, width):
        p = self.pal
        tk.Label(parent, text=label, bg=p["card"], fg=p["text2"], font=(self.fam, 9)).pack(side="left")
        var = tk.StringVar(master=self.root)
        entry = self._entry(parent, var, width)
        return var, entry

    def _build(self, parent):
        p = self.pal
        fam = self.fam
        card = tk.Frame(parent, bg=p["card"], highlightthickness=1, highlightbackground=p["border"])
        card.pack(fill="x", padx=self._padx, pady=self._pady)
        self.card = card
        row1 = tk.Frame(card, bg=p["card"])
        row1.pack(fill="x", padx=10, pady=(5, 2))
        row2 = tk.Frame(card, bg=p["card"])
        row2.pack(fill="x", padx=10, pady=(0, 5))

        tk.Label(row1, text="全局设置", bg=p["card"], fg=p["ink"], font=(fam, 9, "bold")).pack(side="left")
        tk.Label(row1, text="填表参数", bg=p["card"], fg=p["muted"], font=(fam, 8)).pack(side="left", padx=(6, 12))

        self.inspector_var, self.inspector_entry = self._field(row1, "检验员", 10)
        self.suffix_var, self.suffix_entry = self._field(row1, "批次后缀", 8)
        self.update_var, self.update_entry = self._field(row1, "更新源", 14)

        self.save_btn = tk.Button(
            row1, text="保存设置", command=self.save,
            bg=p["accent"], fg="#ffffff", activebackground=p["accent_hover"], activeforeground="#ffffff",
            relief="flat", bd=0, padx=10, pady=3, font=(fam, 9, "bold"), cursor="hand2",
        )
        self.save_btn.pack(side="left")

        self.lock_var, self.lock_entry = self._field(row2, "共享锁目录", 24)
        self.status_lbl = tk.Label(row2, text="", bg=p["card"], fg=p["muted"], font=(fam, 8), anchor="e")
        self.status_lbl.pack(side="right", padx=(10, 0))

    # ---------------- 读取 / 保存

    def refresh(self):
        """从 material_specs.json 顶层 settings 读回当前值。"""
        from . import settings_ui
        cur = settings_ui.read_current_settings()
        self.inspector_var.set(cur["inspector"])
        self.suffix_var.set(cur["batch_suffix"])
        self.update_var.set(cur["update_source"])
        self.lock_var.set(cur["shared_lock_dir"])
        self.status_lbl.config(text="已读取 material_specs.json", fg=self.pal["muted"])
        return cur

    def save(self):
        """校验并保存设置到 material_specs.json，成功返回 True。"""
        from . import settings_ui
        ok, msg = settings_ui.save_settings(
            self.inspector_var.get(), self.suffix_var.get(),
            self.update_var.get(), self.lock_var.get())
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
