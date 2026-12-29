# -*- coding: utf-8 -*-
"""规格编辑器右栏模块：_ItemsUiMixin（从 editor_items_panel.py 按职责拆出）。界面构建、状态与详情显示"""
import editor_core as _core
import json, math, os, re, shutil, tempfile, time
from collections import Counter
from pathlib import Path
import tkinter as tk
import tkinter.filedialog as filedialog
import tkinter.font as tkfont
import tkinter.messagebox as messagebox
import tkinter.ttk as ttk
from editor_core import (
    AMBER, BLUE, CARD, CARD_ALT,
    DANGER, DEEP_BLUE, GREEN, HINT,
    INK, ITEMS_CACHE_TTL_DAYS, LINE, MODE_LABELS,
    MUTED, SOFT_BG, TEXT2, _wrapped_label,
    export_platform_items_batch_xlsx, export_platform_items_xlsx, items_archive_entries, items_archive_load,
    items_archive_path_for, items_archive_save_many, items_archive_stale_keys, platform_cache_status,
    platform_item_range_full, platform_item_range_text, rows_from_platform_items,
)
from editor_batch import (
    BackgroundJob, ITEMS_PARALLEL_DEFAULT, ITEMS_PARALLEL_MAX, ITEMS_PARALLEL_MIN,
    _clamp_parallel_tabs, _read_new_result_lines, executable_orgs_for_set, fetch_platform_items_with_fallback,
    run_batch_pull_workers, split_batch_tasks,
)
from editor_dialogs import (
    _ghost_btn, _wrap_text_px,
)


class _ItemsUiMixin:

    def _build(self, card):
        fam = self.fam
        inner = tk.Frame(card, bg=CARD)
        inner.pack(fill="both", expand=True, padx=12, pady=(12, 8))
        self._build_header(inner, fam)
        self._build_fetch_ctx(inner, fam)
        self._build_status_row(inner, fam)
        host = tk.Frame(inner, bg=CARD)
        host.pack(fill="both", expand=True)
        self._build_items_tree(host, fam)
        self._build_detail_area(inner, fam)
        _wrapped_label(
            inner, text="仅列计量检验表行（计数/外观类不占行规格）；点「生成行规格」按平台顺序一键生成左侧行规格；点击某行可定位左侧同号行规格，平台数据只读。",
            bg=CARD, fg=HINT, font=(fam, 8), justify="left", anchor="w", wraplength=300,
        ).pack(fill="x", pady=(5, 0))

    def _build_header(self, inner, fam):
        """标题行（「平台计量校验项目」+ 只读徽标 + 刷新按钮）、工具条（导出/批量刷新）与只读说明。"""
        hdr = tk.Frame(inner, bg=CARD)
        hdr.pack(fill="x")
        tk.Label(hdr, text="平台计量校验项目", bg=CARD, fg=INK, font=(fam, 11, "bold")).pack(side="left")
        tk.Label(hdr, text="只读", bg=SOFT_BG, fg=DEEP_BLUE, font=(fam, 8, "bold"),
                 padx=6, pady=1).pack(side="left", padx=(6, 0))
        self.refresh_btn = _ghost_btn(hdr, "刷新", self.refresh_clicked, fam, small=True, blue=True)
        self.refresh_btn.pack(side="right")
        self.cancel_btn = _ghost_btn(hdr, "取消", self.cancel_clicked, fam, small=True, danger=True)
        # 工具条分两行（右栏最小宽度 380px，避免 5 个按钮挤在同一行被裁切）：
        # 第一行：生成行规格 / 导出Excel / 导出本组；第二行：拉取未存档 / 刷新过期
        tools = tk.Frame(inner, bg=CARD)
        tools.pack(fill="x", pady=(5, 0))
        tools_row1 = tk.Frame(tools, bg=CARD)
        tools_row1.pack(fill="x")
        self.gen_rows_btn = _ghost_btn(tools_row1, "生成行规格", self.generate_rows_clicked, fam, small=True, blue=True)
        self.gen_rows_btn.pack(side="left")
        tk.Frame(tools_row1, bg=LINE, width=1, height=16).pack(side="left", padx=(6, 2))
        self.export_btn = _ghost_btn(tools_row1, "导出Excel", self.export_clicked, fam, small=True, blue=True)
        self.export_btn.pack(side="left", padx=(4, 0))
        self.export_all_btn = _ghost_btn(tools_row1, "导出本组", self.export_all_clicked, fam, small=True, blue=True)
        self.export_all_btn.pack(side="left", padx=(4, 0))
        tools_row2 = tk.Frame(tools, bg=CARD)
        tools_row2.pack(fill="x", pady=(4, 0))
        self.pull_unarchived_btn = _ghost_btn(
            tools_row2, "拉取未存档", self.pull_unarchived_clicked, fam, small=True, blue=True)
        self.pull_unarchived_btn.pack(side="left")
        self.refresh_expired_btn = _ghost_btn(
            tools_row2, "刷新过期", self.refresh_expired_clicked, fam, small=True)
        self.refresh_expired_btn.pack(side="left", padx=(4, 0))
        tk.Frame(tools_row2, bg=LINE, width=1, height=16).pack(side="left", padx=(6, 2))
        self.row_check_btn = _ghost_btn(
            tools_row2, "行数核对", self.row_count_check_clicked, fam, small=True)
        self.row_check_btn.pack(side="left", padx=(4, 0))
        # 取消按钮仅在拉取中显示
        _wrapped_label(
            inner, text="平台当前物料检验表「计量检验」的项目与顺序（序号与行规格行号对应）；只读，不写入配置。",
            bg=CARD, fg=MUTED, font=(fam, 8), justify="left", anchor="w", wraplength=300,
        ).pack(fill="x", pady=(4, 6))

    def _build_fetch_ctx(self, inner, fam):
        """拉取组织下拉框与「自动拉取」勾选框。"""
        ctx = tk.Frame(inner, bg=CARD)
        ctx.pack(fill="x", pady=(0, 4))
        tk.Label(ctx, text="拉取组织", bg=CARD, fg=TEXT2, font=(fam, 8)).pack(side="left")
        self.auto_var = tk.BooleanVar(master=self.root, value=self.auto_fetch)
        self.auto_cb = tk.Checkbutton(
            ctx, text="自动拉取", variable=self.auto_var, command=self._on_auto_toggle,
            bg=CARD, activebackground=CARD, fg=TEXT2, selectcolor=CARD, font=(fam, 8),
            bd=0, highlightthickness=0, padx=0, pady=0, cursor="hand2",
        )
        self.auto_cb.pack(side="right", padx=(4, 0))
        self.org_var = tk.StringVar(master=self.root, value="")
        self.org_combo = ttk.Combobox(
            ctx, textvariable=self.org_var, state="readonly", values=[],
            width=14, font=(fam, 8), style="Spec.TCombobox",
        )
        self.org_combo.pack(side="left", padx=(6, 0), fill="x", expand=True)
        self.org_combo.bind("<<ComboboxSelected>>", self._on_org_change)
        row2 = tk.Frame(inner, bg=CARD)
        row2.pack(fill="x", pady=(4, 0))
        tk.Label(row2, text="并行标签页", bg=CARD, fg=TEXT2, font=(fam, 8)).pack(side="left")
        self.parallel_var = tk.StringVar(master=self.root, value=str(self.parallel_tabs))
        self.parallel_combo = ttk.Combobox(
            row2, textvariable=self.parallel_var, state="readonly",
            values=[str(v) for v in range(ITEMS_PARALLEL_MIN, ITEMS_PARALLEL_MAX + 1)],
            width=4, font=(fam, 8), style="Spec.TCombobox",
        )
        self.parallel_combo.pack(side="left", padx=(6, 0))
        self.parallel_combo.bind("<<ComboboxSelected>>", self._on_parallel_change)
        tk.Label(row2, text="批量拉取同时打开的标签页数（1=串行，最多 10）", bg=CARD, fg=HINT,
                 font=(fam, 8)).pack(side="left", padx=(8, 0))

    def _on_parallel_change(self, _event=None):
        """并行标签页数下拉变更：规范化并提示生效范围（不持久化，每次打开默认 1）。"""
        try:
            n = _clamp_parallel_tabs(self.parallel_var.get())
        except Exception:
            n = ITEMS_PARALLEL_DEFAULT
        self.parallel_tabs = n
        try:
            self.parallel_var.set(str(n))
        except Exception:
            pass
        note = "串行（逐个处理）" if n == 1 else f"{n} 个标签页并行"
        try:
            self.app.set_status(
                f"批量拉取并行标签页数已设为 {n}（{note}）；对「拉取未存档」「刷新过期」生效，单物料刷新/自动拉取仍用 1 个标签页。",
                "info")
        except Exception:
            pass

    def _build_status_row(self, inner, fam):
        """状态点 + 状态文字标签（可点击展开详情）。"""
        st = tk.Frame(inner, bg=CARD)
        st.pack(fill="x", pady=(0, 5))
        self.dot = tk.Label(st, text="●", bg=CARD, fg=MUTED, font=(fam, 8))
        self.dot.pack(side="left", anchor="n", pady=(1, 0))
        self.status_lbl = tk.Label(
            st, text="未拉取", bg=CARD, fg=MUTED, font=(fam, 8), anchor="nw", justify="left",
            wraplength=286, height=1, width=1,
        )
        self.status_lbl.pack(side="left", padx=(3, 0), fill="x", expand=True)
        self.status_lbl.bind("<Configure>", self._on_status_configure, add="+")
        self.status_lbl.bind("<Button-1>", self._on_status_click)

    def _build_items_tree(self, host, fam):
        """只读平台项目列表（序号/项目名称/类别/范围/是否已配行规格）与空态提示。"""
        self.tree = ttk.Treeview(
            host, columns=("row", "name", "category", "range", "spec"), show="headings",
            style="Spec.Treeview", selectmode="browse", height=8,
        )
        cols = (
            ("row", "序号", 34, "center", False),
            ("name", "项目名称", 96, "w", False),
            ("category", "类别", 56, "center", False),
            ("range", "范围", 78, "center", False),
            ("spec", "行规格", 58, "center", False),
        )
        for key, title, width, anchor, stretch in cols:
            self.tree.heading(key, text=title, anchor="center")
            px_w = self.app._px(width)
            self.tree.column(key, width=px_w, minwidth=self.app._px(max(24, width - 12)),
                             anchor=anchor, stretch=stretch)
        self.tree.tag_configure("missing", foreground=AMBER)
        self.tree.tag_configure("paired", foreground=INK)
        iscroll = ttk.Scrollbar(host, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=iscroll.set)
        iscroll.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<ButtonRelease-1>", self._on_click)
        self.tree.bind("<KeyRelease>", self._on_key)
        self.empty_lbl = tk.Label(
            host, text="", bg=CARD, fg=MUTED, font=(fam, 9), justify="center", padx=10, pady=6,
            wraplength=276,
        )
        self.empty_lbl.bind("<Button-1>", self._on_empty_click)
        host.bind("<Configure>", lambda e: self._refit_empty(), add="+")

    def _build_detail_area(self, inner, fam):
        """底部详情区：只读可滚动文本（高度随内容自动伸缩 2–9 行）及默认提示文字。"""
        # 详情改为只读可滚动文本区：高度随内容自动伸缩（2–9 行），内容超出时出现滚动条
        self.detail_frame = tk.Frame(inner, bg=CARD_ALT, highlightthickness=0)
        self.detail_frame.pack(fill="x", pady=(6, 0))
        self.detail_text = tk.Text(
            self.detail_frame, height=2, width=1, wrap="word", font=(fam, 8), bg=CARD_ALT, fg=TEXT2,
            relief="flat", bd=0, highlightthickness=0, padx=8, pady=6, cursor="arrow",
            insertwidth=0, takefocus=0,
        )
        self.detail_text.pack(side="left", fill="x", expand=True)
        self.detail_sb = ttk.Scrollbar(self.detail_frame, orient="vertical", command=self.detail_text.yview)
        self.detail_text.configure(yscrollcommand=self.detail_sb.set)
        self.detail_text.config(state="disabled")
        self.detail_frame.bind(
            "<Configure>", lambda e: self._fit_detail_height(self._detail_raw), add="+")
        self._set_detail_text("点击平台行查看分级、检验工具、检验水平、样本数与检验依据，并定位左侧同号行规格。")

    def _status_font(self):
        f = getattr(self, "_status_font_obj", None)
        if f is None:
            f = tkfont.Font(font=self.status_lbl.cget("font"))
            self._status_font_obj = f
        return f

    def _status_avail_width(self):
        lbl = self.status_lbl
        try:
            lw = int(lbl.winfo_width())
        except Exception:
            lw = 0
        try:
            wrap = int(lbl.cget("wraplength") or 0)
        except Exception:
            wrap = 0
        if lw > 40 and wrap:
            base = min(lw, wrap)
        elif lw > 40:
            base = lw
        else:
            base = wrap or 286
        return max(90, base - 6)

    def _render_status(self, text, color=None):
        """状态行最多 2 行：按像素显式折行（避免 Tk 自动换行撑高或溢出状态区），
        超出则截断为 2 行并加「…（点击查看全文）」，完整文本保存在 _status_full。"""
        if getattr(self, "_status_rendering", False):
            return
        self._status_rendering = True
        try:
            lbl = self.status_lbl
            avail = self._status_avail_width()
            font = self._status_font()
            lines = _wrap_text_px(text, avail, font)
            truncated = False
            if len(lines) > 2:
                truncated = True
                lines = lines[:2]
                last = lines[-1]
                suffix = "…（点击查看全文）"
                if font.measure(suffix) > avail - 30:
                    suffix = "…"
                while last and font.measure(last + suffix) > avail:
                    last = last[:-1]
                lines[-1] = last.rstrip() + suffix
            disp = "\n".join(lines) if lines else ""
            h = max(1, min(2, len(lines) or 1))
            lbl.config(text=disp, height=h, cursor=("hand2" if truncated else ""))
            if color is not None:
                lbl.config(fg=color)
                self.dot.config(fg=color)
            self._status_truncated = truncated
        except Exception:
            pass
        finally:
            self._status_rendering = False

    def _on_status_configure(self, event):
        try:
            avail = max(120, int(event.width) - 2)
            if int(self.status_lbl.cget("wraplength") or 0) != avail:
                self.status_lbl.config(wraplength=avail)
            if self._status_full:
                self._render_status(self._status_full)
        except Exception:
            pass

    def _on_status_click(self, _e=None):
        if not self._status_truncated:
            return
        try:
            messagebox.showinfo("完整提示", self._status_full, parent=self.root)
        except Exception:
            pass

    def _set_status(self, text, color):
        text = str(text or "")
        if len(text) > 2000:
            text = text[:1997] + "…"
        self._status_full = text
        self._render_status(text, color)

    def _empty_font(self):
        f = getattr(self, "_empty_font_obj", None)
        if f is None:
            f = tkfont.Font(font=self.empty_lbl.cget("font"))
            self._empty_font_obj = f
        return f

    def _empty_area_size(self):
        """空态提示可用区域（列表本体，不含右侧滚动条）的宽高；未布局时按宿主宽高估算。"""
        tree = self.tree
        host = tree.master
        try:
            tw, th = int(tree.winfo_width()), int(tree.winfo_height())
        except Exception:
            tw, th = 0, 0
        if tw <= 60 or th <= 40:
            try:
                hw, hh = int(host.winfo_width()), int(host.winfo_height())
            except Exception:
                hw, hh = 0, 0
            sbw = 0
            try:
                for ch in host.winfo_children():
                    if ch is not tree and ch is not self.empty_lbl and ch.winfo_ismapped():
                        sbw = max(sbw, int(ch.winfo_width()))
            except Exception:
                pass
            tw = max(120, (hw - sbw) if hw > 60 else int(self._empty_wrap_base) + 20)
            th = hh if hh > 80 else 340
        return tw, th

    def _refit_empty(self, place=False):
        """按列表本体（不含滚动条）的宽高显式折行并限行，整块提示严格落在列表区内，不遮挡滚动条；
        超出部分省略，点击看全文。"""
        text = getattr(self, "_empty_full", "")
        if not text or not getattr(self, "_empty_showing", False):
            return
        try:
            lbl = self.empty_lbl
            tree = self.tree
            tw, th = self._empty_area_size()
            # 标签自身左右 padx=10：可用文本宽度 = 列表宽 - 边距 - 标签内边距，保证整块不越出列表区
            avail_w = max(80, tw - 28)
            font = self._empty_font()
            line_h = max(12, int(font.metrics("linespace")) + 2)
            # 提示中心放在列表区纵向 42% 处：同时保证顶部、底部都不越界（标签上下 pady 共 12）
            max_lines = max(2, min(14, int((th * 0.84 - 20) // line_h)))
            lines = _wrap_text_px(text, avail_w, font)
            truncated = False
            if len(lines) > max_lines:
                truncated = True
                lines = lines[:max_lines]
                last = lines[-1]
                while last and font.measure(last + "…") > avail_w:
                    last = last[:-1]
                lines[-1] = last.rstrip() + "…"
            lbl.config(text="\n".join(lines), wraplength=avail_w,
                       cursor=("hand2" if truncated else ""))
            self._empty_truncated = truncated
            lbl.place(in_=tree, relx=0.5, rely=0.42, anchor="center")
            lbl.lift()
        except Exception:
            pass

    def _on_empty_click(self, _e=None):
        if not self._empty_truncated or not self._empty_showing:
            return
        try:
            messagebox.showinfo("完整提示", self._empty_full, parent=self.root)
        except Exception:
            pass

    def _show_empty(self, text):
        self._empty_full = str(text or "")
        self._empty_showing = bool(self._empty_full)
        self._refit_empty(place=True)

    def _hide_empty(self):
        """隐藏列表区空态提示并清空文案（拉取成功后调用，之后布局变化不会再显示旧提示）。"""
        self._empty_showing = False
        self._empty_full = ""
        self._empty_truncated = False
        try:
            self.empty_lbl.place_forget()
        except Exception:
            pass

    def _set_detail_text(self, text):
        self._detail_raw = str(text or "")
        try:
            self.detail_text.config(state="normal")
            self.detail_text.delete("1.0", "end")
            self.detail_text.insert("1.0", self._detail_raw)
            self.detail_text.config(state="disabled")
        except Exception:
            pass
        self._fit_detail_height(self._detail_raw)

    def _fit_detail_height(self, text):
        try:
            width = self.detail_frame.winfo_width() - 24
            if width < 80:
                width = 280
            font = getattr(self, "_detail_font_obj", None)
            if font is None:
                font = tkfont.Font(font=self.detail_text.cget("font"))
                self._detail_font_obj = font
            lines = 0
            for para in (text or "").split("\n"):
                lines += max(1, int(math.ceil(font.measure(para) / float(max(40, width)))))
            lines = max(2, min(9, lines))
            if int(self.detail_text.cget("height")) != lines:
                self.detail_text.configure(height=lines)
            if lines >= 9:
                self.detail_scroll_shown = True
                self.detail_sb.pack(side="right", fill="y")
            else:
                self.detail_scroll_shown = False
                self.detail_sb.pack_forget()
                self.detail_text.yview_moveto(0)
        except Exception:
            pass

    def update_detail(self, it):
        if not it:
            self._set_detail_text(
                "点击平台行查看分级、检验工具、检验水平、样本数与检验依据，并定位左侧同号行规格。")
            return
        n = it.get("row")
        l1 = f"第 {n} 行 · {it.get('category') or '—'} · {it.get('name') or '—'}"
        l2 = (f"分级 {it.get('level') or '—'} · 工具 {it.get('tool') or '—'} · "
              f"水平 {it.get('inspectionLevel') or '—'} · 样本 {it.get('sampleQty') or '—'}")
        l3 = "范围：" + (platform_item_range_full(it) or "—")
        std = str(it.get("standard") or "").strip()
        l4 = ("检验依据：" + std) if std else ""
        self._set_detail_text("\n".join(x for x in (l1, l2, l3, l4) if x))

    def _set_busy_ui(self, busy):
        try:
            if busy:
                self.refresh_btn.config(state="disabled", text="拉取中…")
                self.cancel_btn.config(state="normal", text="取消")
                if not self.cancel_btn.winfo_manager():
                    self.cancel_btn.pack(side="right", padx=(0, 4))
            else:
                self.refresh_btn.config(state="normal", text="刷新")
                self.cancel_btn.pack_forget()
        except Exception:
            pass
