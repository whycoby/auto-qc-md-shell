# -*- coding: utf-8 -*-
"""规格编辑器主界面 mixin：_UiMixin（从 editor_app.py 按职责拆出）。"""
import tkinter.messagebox as messagebox
import tkinter as tk
import tkinter.font as tkfont
import tkinter.ttk as ttk
from editor_core import (
    ALL_MODES, AMBER, BG, BLUE,
    BORDER, CARD, DANGER, GREEN,
    GREEN_BG, HEADING_ACTIVE_BG, HINT, INFO_BG,
    INK, LINE, LINK_BLUE, MODES,
    MODE_LABELS, MUTED, NEUTRAL_BG, NEUTRAL_FG,
    ROW_SEL, TEXT2, _clipboard, _pick_font_family,
    _wrapped_label, parse_window_geometry, save_ui_state,
)
from editor_dialogs import (
    AMBER, BG, BLUE, BORDER,
    CARD, DANGER, GREEN, HINT,
    INK, LINE, MODES, MODE_LABELS,
    MUTED, TEXT2, _ghost_btn, _primary_btn,
    _wrapped_label,
)
from editor_items_panel import (
    AMBER, BLUE, CARD, DANGER,
    GREEN, HINT, INK, ItemsPanel,
    LINE, MODE_LABELS, MUTED, TEXT2,
    _ghost_btn, _wrapped_label,
)


class _UiMixin:
    def _px(self, v):
        """按屏幕 DPI 倍率（相对 96dpi）换算固定像素尺寸；字体随 tk scaling 放大后，布局尺寸同步放大。"""
        return int(round(v * getattr(self, "ui_scale", 1.0)))

    def _build_style(self):
        fams = set(tkfont.families())
        self.fam = _pick_font_family(fams)
        self.mono = "Consolas" if "Consolas" in fams else ("Cascadia Mono" if "Cascadia Mono" in fams else self.fam)
        style = ttk.Style(self.root)
        try:
            self._prev_ttk_theme = style.theme_use()
            style.theme_use("clam")
        except Exception:
            pass
        style.configure(
            "Spec.Treeview", background=CARD, fieldbackground=CARD, foreground=INK,
            rowheight=self._px(27), borderwidth=0, font=(self.fam, 9),
        )
        style.map(
            "Spec.Treeview",
            background=[("selected", ROW_SEL)],
            foreground=[("selected", INK)],
        )
        style.configure(
            "Spec.Treeview.Heading", background=NEUTRAL_BG, foreground=NEUTRAL_FG,
            relief="flat", borderwidth=0, font=(self.fam, 8, "bold"), padding=(4, 5),
        )
        style.map("Spec.Treeview.Heading", background=[("active", HEADING_ACTIVE_BG)])
        style.configure("Spec.TCombobox", padding=3, arrowsize=13)
        style.map(
            "Spec.TCombobox",
            fieldbackground=[("readonly", CARD)],
            foreground=[("readonly", INK)],
            selectbackground=[("readonly", CARD)],
            selectforeground=[("readonly", INK)],
        )
        self.root.option_add("*TCombobox*Listbox.font", (self.fam, 9))

    def _build_ui(self):
        self.root.configure(bg=BG)
        self.root.title("美的 GSC · 物料检验规格编辑器")
        self._build_embedded_bar()
        self._build_header_area()
        self._build_status_bar()
        self._build_body_area()
        self._install_clipboard()
        self._update_undo_btn()

    def _install_clipboard(self):
        """安装统一剪贴板/右键菜单：Entry/Combobox/Text 复制粘贴、Treeview 复制，行规格表另支持粘贴为行与在此行前插入行。"""
        try:
            _clipboard.install_clipboard_support(
                self.root,
                on_paste=self._clipboard_paste_handler,
                on_insert_before=self._clipboard_insert_before_handler,
            )
        except Exception as exc:
            self.set_status(f"剪贴板快捷键初始化失败（不影响其它功能）：{exc}", "warn")

    def _clipboard_paste_handler(self, widget, text):
        if widget is getattr(self, "row_tree", None):
            return self._paste_rows_from_text(text)
        return False

    def _clipboard_insert_before_handler(self, widget, iid):
        if widget is getattr(self, "row_tree", None):
            return self._insert_row_before(iid)
        return False

    def _insert_row_before(self, iid):
        """在指定行前插入一行（类似 Excel 插入行）：新行占用该行行号，该行及后续行号 +1。"""
        if not self._finish_pending_edit():
            return
        mat = self.current_mat_obj()
        rows = self._current_rows()
        if mat is None:
            return
        try:
            idx = int(iid)
            target = rows[idx]
        except (TypeError, ValueError, IndexError):
            self.set_status("请先在行表格中右键点击要插入位置的那一行。", "warn")
            return
        mode = mat.get("mode")
        if mode != "fill":
            if not messagebox.askyesno(
                "切换模式",
                f"当前模式为「{MODE_LABELS.get(mode, mode)}」，插入行规格需要切换为「正常填表」。\n继续？",
                parent=self.root,
            ):
                return
        self._record_undo("在此行前插入行")
        if mode != "fill":
            mat["mode"] = "fill"
            self._sync_mode_widgets()
        try:
            no = int(target.get("row"))
        except (TypeError, ValueError):
            no = idx + 1
        for r in rows:
            if isinstance(r, dict):
                try:
                    if int(r.get("row")) >= no:
                        r["row"] = int(r.get("row")) + 1
                except (TypeError, ValueError):
                    pass
        new_row = {"row": no, "type": "num", "hi": 2.0, "lo": 1.0, "length": 4}
        rows.insert(idx, new_row)
        rows.sort(key=lambda r: r.get("row", 0) if isinstance(r, dict) else 0)
        self._mark_dirty()
        self._refresh_rows(select_index=rows.index(new_row))
        self._refresh_material_row(self.current_mat)
        self._refresh_org_cards()
        if self.search_var.get().strip() or self.mode_filter_var.get() != ALL_MODES:
            self._refresh_material_list()
        self.set_status(f"已在第 {no} 行前插入新行（原第 {no} 行及后续已后移；尚未保存）。", "info")

    def _build_embedded_bar(self):
        """嵌入模式提示栏：从主程序启动界面进入时显示，关闭窗口即回到启动界面。"""
        if not self.embedded:
            return
        fam = self.fam
        bar = tk.Frame(self.root, bg=ROW_SEL)
        bar.pack(side="top", fill="x")
        tk.Label(
            bar, text="从启动界面进入 · 编辑并保存后关闭窗口即可返回（返回后启动界面自动刷新组织与统计）",
            bg=ROW_SEL, fg=BLUE, font=(fam, 9, "bold"), anchor="w",
        ).pack(side="left", padx=(18, 10), pady=6)
        _ghost_btn(bar, "返回启动界面", self._on_close, fam, small=True, blue=True).pack(side="right", padx=14, pady=4)

    def _build_header_area(self):
        """顶部标题（左）与操作按钮组 + 脏标记/路径（右）。"""
        fam = self.fam
        header = tk.Frame(self.root, bg=BG)
        header.pack(side="top", fill="x", padx=18, pady=(12, 8))
        hl = tk.Frame(header, bg=BG)
        hl.pack(side="left", anchor="w")
        tk.Label(hl, text="MIDEA GSC · 送货单打印及质检录入", bg=BG, fg=BLUE, font=(fam, 8, "bold")).pack(anchor="w")
        tk.Label(hl, text="物料检验规格编辑器", bg=BG, fg=INK, font=(fam, 17, "bold")).pack(anchor="w", pady=(1, 2))
        self.header_sub_lbl = tk.Label(
            hl, bg=BG, fg=MUTED, font=(fam, 9), justify="left", wraplength=680,
            text="按库存组织维护检验行规格；最右栏只读展示平台计量校验项目与顺序，便于对照填写。保存后立即生效。",
        )
        self.header_sub_lbl.pack(anchor="w")
        hot_row = tk.Frame(hl, bg=BG)
        hot_row.pack(anchor="w", pady=(2, 0))
        self.hotkey_lbl = tk.Label(
            hot_row, bg=BG, fg=MUTED, font=(fam, 8), justify="left",
            text="Ctrl+S 保存 · Ctrl+Z 撤销 · F5 重新加载",
        )
        self.hotkey_lbl.pack(side="left")
        _ghost_btn(hot_row, "全部快捷键", self._show_hotkeys_dialog, fam, small=True, blue=True).pack(
            side="left", padx=(8, 0))
        hr = tk.Frame(header, bg=BG)
        hr.pack(side="right", anchor="ne")
        btns = tk.Frame(hr, bg=BG)
        btns.pack(anchor="e")
        self.undo_btn = _ghost_btn(btns, "撤销", self._undo_delete, fam)
        self.undo_btn.pack(side="left", padx=(0, 6))
        self.redo_btn = _ghost_btn(btns, "重做", self._redo, fam)
        self.redo_btn.pack(side="left", padx=(0, 6))
        _ghost_btn(btns, "打开…", self._on_open_file, fam).pack(side="left", padx=(0, 6))
        _ghost_btn(btns, "重新加载  F5", self._on_reload, fam).pack(side="left", padx=(0, 6))
        _ghost_btn(btns, "另存为…", self._on_save_as, fam).pack(side="left", padx=(0, 6))
        _primary_btn(btns, "保存  Ctrl+S", self._on_save, fam).pack(side="left")
        meta = tk.Frame(hr, bg=BG)
        meta.pack(anchor="e", pady=(7, 0))
        self.dirty_lbl = tk.Label(meta, text="", bg=BG, fg=MUTED, font=(fam, 8, "bold"))
        self.dirty_lbl.pack(side="left", padx=(0, 8))
        self.path_lbl = tk.Label(meta, text="", bg=BG, fg=MUTED, font=(fam, 8), justify="right")
        self.path_lbl.pack(side="left")
        header.bind("<Configure>", self._on_header_configure, add="+")

    def _build_status_bar(self):
        """底部状态栏（先占位，保证中间区域自动填满剩余高度）。"""
        fam = self.fam
        status = tk.Frame(self.root, bg=CARD, highlightthickness=1, highlightbackground=LINE)
        status.pack(side="bottom", fill="x", padx=18, pady=(0, 10))
        sin = tk.Frame(status, bg=CARD)
        sin.pack(fill="x", padx=12, pady=5)
        self.status_lbl = tk.Label(sin, text="", bg=CARD, fg=INK, font=(fam, 8), anchor="w",
                                   justify="left", wraplength=780)
        self.status_lbl.pack(side="left", fill="x", expand=True)
        self.summary_lbl = tk.Label(sin, text="", bg=CARD, fg=MUTED, font=(fam, 8), anchor="e")
        self.summary_lbl.pack(side="right")
        sin.bind("<Configure>", self._on_status_configure, add="+")

    def _build_body_area(self):
        """四栏主体（库存组织 / 物料 / 物料详情 / 平台计量校验项目），放在可横向滚动的 Canvas 中：
        窗口较宽时四栏完整铺满（右侧详情栏自适应拉伸）；窗口较窄/小屏时四栏保持各自最小可用宽度，
        出现横向滚动条而不裁切列。"""
        fam = self.fam
        self.body_outer = tk.Frame(self.root, bg=BG)
        self.body_outer.pack(side="top", fill="both", expand=True, padx=18, pady=(0, 10))
        self.body_outer.grid_rowconfigure(0, weight=1)
        self.body_outer.grid_columnconfigure(0, weight=1)
        self.body_canvas = tk.Canvas(self.body_outer, bg=BG, highlightthickness=0, bd=0, height=520)
        self.body_hsb = ttk.Scrollbar(self.body_outer, orient="horizontal", command=self.body_canvas.xview)
        self.body_canvas.configure(xscrollcommand=self._on_body_xscroll)
        self.body_canvas.grid(row=0, column=0, sticky="nsew")
        self.body_hsb.grid(row=1, column=0, sticky="ew", pady=(4, 0))
        self.body_hint = tk.Label(
            self.body_outer, bg=BG, fg=AMBER, font=(fam, 8),
            text="窗口较窄：可拖动下方横向滚动条，或按住 Shift + 滚轮查看右侧栏",
        )
        body = tk.Frame(self.body_canvas, bg=BG)
        self._body_inner = body
        self._body_win = self.body_canvas.create_window((0, 0), window=body, anchor="nw")
        body.grid_rowconfigure(0, weight=1)
        # 物料栏 / 行规格栏 / 平台项目栏三栏一起参与横向拉伸（多余宽度三栏均分），
        # 行规格栏不再独占大头：默认窗口下行规格约 405、平台约 335、物料约 360（逻辑像素）。
        body.grid_columnconfigure(1, weight=1, minsize=self._px(356))
        body.grid_columnconfigure(2, weight=1, minsize=self._px(400))
        body.grid_columnconfigure(3, weight=1, minsize=self._px(330))

        left = self._make_card(body, width=self._px(244))
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        mid = self._make_card(body)
        mid.grid(row=0, column=1, sticky="nsew", padx=(0, 6))
        right = self._make_card(body)
        right.grid(row=0, column=2, sticky="nsew", padx=(0, 6))
        items = self._make_card(body)
        items.grid(row=0, column=3, sticky="nsew")

        self._build_left(left)
        self._build_mid(mid)
        self._build_right(right)
        self._build_items(items)

        self._body_min_w = (self._px(244) + self._px(356) + self._px(400)
                            + self._px(330) + self._px(18))
        self.body_canvas.bind("<Configure>", self._on_body_canvas_configure, add="+")
        body.bind("<Configure>", self._on_body_inner_configure, add="+")

    def _on_status_configure(self, event):
        try:
            avail = max(240, event.width - self.summary_lbl.winfo_reqwidth() - 48)
            if int(self.status_lbl.cget("wraplength") or 0) != avail:
                self.status_lbl.config(wraplength=avail)
        except Exception:
            pass

    def _on_header_configure(self, event):
        try:
            # 以右侧按钮区实际占位为下限估算：至少保留右侧按钮宽度，避免说明文字被挤出
            right_w = 0
            for w in self.header_sub_lbl.master.master.winfo_children():
                if w is not self.header_sub_lbl.master:
                    right_w = max(right_w, w.winfo_reqwidth())
            avail = max(320, event.width - right_w - 48)
            if int(self.header_sub_lbl.cget("wraplength") or 0) != avail:
                self.header_sub_lbl.config(wraplength=avail)
        except Exception:
            pass

    def _on_body_canvas_configure(self, event):
        """窗口/画布宽度变化：内容宽度不足最小值时保持最小值（出横向滚动条），否则铺满画布。"""
        try:
            width = max(int(event.width), self._body_min_w)
            height = max(int(event.height), 200)
            self.body_canvas.itemconfigure(self._body_win, width=width, height=height)
            self.body_canvas.configure(scrollregion=(0, 0, width, height))
        except Exception:
            pass

    def _on_body_inner_configure(self, event=None):
        try:
            self.body_canvas.configure(
                scrollregion=(0, 0, max(1, self._body_inner.winfo_width()),
                              max(1, self.body_canvas.winfo_height())))
        except Exception:
            pass

    def _on_body_xscroll(self, first, last):
        self.body_hsb.set(first, last)
        try:
            need = float(first) > 0.0001 or float(last) < 0.9999
        except Exception:
            need = False
        if need != self._body_hsb_shown:
            self._body_hsb_shown = need
            try:
                if need:
                    self.body_hsb.grid()
                    self.body_hint.grid(row=2, column=0, sticky="e", pady=(2, 0))
                else:
                    self.body_canvas.xview_moveto(0)
                    self.body_hsb.grid_remove()
                    self.body_hint.grid_remove()
            except Exception:
                pass

    def _on_body_shift_wheel(self, event):
        """Shift + 滚轮：横向滚动四栏主体（窗口较窄出现滚动条时）。"""
        try:
            x, y = self.root.winfo_pointerxy()
            w = self.root.winfo_containing(x, y)
        except Exception:
            return
        inside = False
        while w is not None:
            if w is self.body_outer:
                inside = True
                break
            w = getattr(w, "master", None)
        if inside:
            try:
                self.body_canvas.xview_scroll(int(-event.delta / 120), "units")
            except Exception:
                pass

    def _make_card(self, parent, width=None):
        card = tk.Frame(parent, bg=CARD, highlightthickness=1, highlightbackground=LINE, highlightcolor=LINE)
        if width is not None:
            card.configure(width=width)
            card.grid_propagate(False)
            card.pack_propagate(False)
        return card

    def _build_left(self, card):
        fam = self.fam
        inner = tk.Frame(card, bg=CARD)
        inner.pack(fill="both", expand=True, padx=12, pady=(12, 8))
        hdr = tk.Frame(inner, bg=CARD)
        hdr.pack(fill="x")
        tk.Label(hdr, text="库存组织", bg=CARD, fg=INK, font=(fam, 11, "bold")).pack(side="left")
        _ghost_btn(hdr, "管理组织…", self._manage_orgs, fam, small=True, blue=True).pack(side="right")
        _ghost_btn(hdr, "脚本集…", self._manage_sets, fam, small=True, blue=True).pack(side="right", padx=(0, 4))
        _wrapped_label(inner, text="选择组织编辑脚本集规格；「脚本集…」新建/管理脚本集", bg=CARD, fg=MUTED,
                       font=(fam, 8), justify="left", anchor="w", wraplength=196).pack(fill="x", pady=(1, 5))
        self.left_canvas = tk.Canvas(inner, bg=CARD, highlightthickness=0, bd=0)
        self.left_canvas.pack(fill="both", expand=True)
        self.left_list = tk.Frame(self.left_canvas, bg=CARD)
        self._left_win = self.left_canvas.create_window((0, 0), window=self.left_list, anchor="nw")
        self.left_canvas.bind(
            "<Configure>",
            lambda e: self.left_canvas.itemconfigure(self._left_win, width=e.width),
        )
        self.left_list.bind(
            "<Configure>",
            lambda e: self.left_canvas.configure(scrollregion=self.left_canvas.bbox("all")),
        )

    def _build_mid(self, card):
        fam = self.fam
        inner = tk.Frame(card, bg=CARD)
        inner.pack(fill="both", expand=True, padx=12, pady=(12, 8))

        title_row = tk.Frame(inner, bg=CARD)
        title_row.pack(fill="x")
        tk.Label(title_row, text="物料", bg=CARD, fg=INK, font=(fam, 11, "bold")).pack(side="left")
        self.mat_count_lbl = tk.Label(title_row, text="", bg=CARD, fg=MUTED, font=(fam, 8))
        self.mat_count_lbl.pack(side="right")

        search_row = tk.Frame(inner, bg=CARD)
        search_row.pack(fill="x", pady=(8, 5))
        swrap = tk.Frame(search_row, bg=CARD, highlightthickness=1, highlightbackground=BORDER, highlightcolor=BLUE)
        swrap.pack(side="left", fill="x", expand=True)
        self.search_var = tk.StringVar(master=self.root, value="")
        self.search_var.trace_add("write", self._on_search_change)
        self.search_entry = tk.Entry(
            swrap, textvariable=self.search_var, bd=0, relief="flat", bg=CARD, fg=INK,
            insertbackground=INK, font=(fam, 9),
        )
        self.search_entry.pack(fill="x", padx=7, pady=4)
        self.search_hint = tk.Label(swrap, text="搜索物料编码…", bg=CARD, fg=HINT, font=(fam, 8))
        self.search_hint.bind("<Button-1>", lambda e: self.search_entry.focus_set())
        self.search_entry.bind("<FocusIn>", lambda e: self.search_hint.place_forget())
        self.search_entry.bind("<FocusOut>", lambda e: self._update_search_hint())
        _ghost_btn(search_row, "清空", self._clear_filters, fam, small=True).pack(side="left", padx=(6, 0))

        filter_row = tk.Frame(inner, bg=CARD)
        filter_row.pack(fill="x", pady=(0, 6))
        tk.Label(filter_row, text="模式筛选", bg=CARD, fg=MUTED, font=(fam, 8)).pack(side="left")
        self.mode_filter_var = tk.StringVar(master=self.root, value=ALL_MODES)
        self.mode_filter_combo = ttk.Combobox(
            filter_row, textvariable=self.mode_filter_var, state="readonly",
            values=[ALL_MODES, MODE_LABELS["fill"], MODE_LABELS["submit_only"], MODE_LABELS["noop"]],
            width=9, font=(fam, 8), style="Spec.TCombobox",
        )
        self.mode_filter_combo.pack(side="right")
        self.mode_filter_combo.bind("<<ComboboxSelected>>", self._on_filter_change)

        wrap = tk.Frame(inner, bg=CARD)
        wrap.pack(fill="both", expand=True, pady=(2, 8))
        self.mat_tree = ttk.Treeview(
            wrap, columns=("code", "mode", "rows", "arch", "used30"), show="headings",
            style="Spec.Treeview", selectmode="browse",
        )
        self.mat_tree.heading("code", text="物料编码", anchor="w")
        self.mat_tree.heading("mode", text="模式", anchor="center")
        self.mat_tree.heading("rows", text="行数", anchor="center")
        self.mat_tree.heading("arch", text="存档", anchor="center")
        self.mat_tree.heading("used30", text="30天平台调用", anchor="center")
        self.mat_tree.column("code", width=self._px(118), minwidth=self._px(96), anchor="w", stretch=False)
        self.mat_tree.column("mode", width=self._px(62), minwidth=self._px(56), anchor="center", stretch=False)
        self.mat_tree.column("rows", width=self._px(36), minwidth=self._px(32), anchor="center", stretch=False)
        self.mat_tree.column("arch", width=self._px(40), minwidth=self._px(36), anchor="center", stretch=False)
        self.mat_tree.column("used30", width=self._px(84), minwidth=self._px(76), anchor="center", stretch=False)
        self.mat_tree.tag_configure("noop", foreground=HINT)
        self.mat_tree.tag_configure("submit_only", foreground=LINK_BLUE)
        mscroll = ttk.Scrollbar(wrap, orient="vertical", command=self.mat_tree.yview)
        self.mat_tree.configure(yscrollcommand=mscroll.set)
        mscroll.pack(side="right", fill="y")
        self.mat_tree.pack(side="left", fill="both", expand=True)
        self.mat_tree.bind("<<TreeviewSelect>>", self._on_mat_select)
        self.mat_tree.bind("<Double-1>", self._on_mat_dblclick, add="+")
        self.mat_tree.bind("<F2>", lambda e: self._edit_material())

        self.mat_empty_lbl = tk.Label(wrap, text="", bg=CARD, fg=MUTED, font=(fam, 9), justify="center")

        btn_row = tk.Frame(inner, bg=CARD)
        btn_row.pack(fill="x")
        _ghost_btn(btn_row, "＋ 新增物料", self._add_material, fam, small=True, blue=True).pack(side="left")
        _ghost_btn(btn_row, "编辑物料", self._edit_material, fam, small=True).pack(side="left", padx=(6, 0))
        _ghost_btn(btn_row, "删除物料", self._delete_material, fam, small=True, danger=True).pack(
            side="left", padx=(6, 0))
        open_row = tk.Frame(inner, bg=CARD)
        open_row.pack(fill="x", pady=(6, 0))
        self.open_btn = _ghost_btn(open_row, "打开检验表", self._open_inspection, fam, small=True, blue=True)
        self.open_btn.pack(side="left", anchor="n")
        _wrapped_label(
            open_row, text="只打开页面，不填表不提交；组织可选/自定义；状态默认打开，无数据自动改关闭再查",
            bg=CARD, fg=MUTED, font=(fam, 8), justify="left", anchor="w", wraplength=196,
        ).pack(side="left", fill="x", expand=True, padx=(8, 0))
        self._update_search_hint()

    def _show_hotkeys_dialog(self):
        """「全部快捷键」弹窗（顶栏只留一行短提示，其余放这里）。"""
        fam = self.fam
        top = tk.Toplevel(self.root)
        top.title("快捷键")
        top.configure(bg=CARD)
        top.resizable(False, False)
        try:
            top.transient(self.root)
        except Exception:
            pass
        body = tk.Frame(top, bg=CARD)
        body.pack(fill="both", expand=True, padx=16, pady=12)
        tk.Label(body, text="快捷键", bg=CARD, fg=INK, font=(fam, 11, "bold")).grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 8))
        rows = (
            ("Ctrl+S", "保存配置"),
            ("Ctrl+Z / Ctrl+Y", "撤销 / 重做"),
            ("Ctrl+C / Ctrl+V", "复制 / 粘贴（行规格表粘贴为多行）"),
            ("F2", "编辑当前物料"),
            ("F5", "重新加载配置"),
            ("双击单元格", "编辑（Enter 确认 / Esc 取消）"),
            ("Esc", "取消编辑 / 关闭弹窗"),
        )
        for i, (key, desc) in enumerate(rows, start=1):
            tk.Label(body, text=key, bg=CARD, fg=LINK_BLUE, font=(self.mono, 9, "bold"), anchor="w").grid(
                row=i, column=0, sticky="w", pady=2, padx=(0, 14))
            tk.Label(body, text=desc, bg=CARD, fg=TEXT2, font=(fam, 9), anchor="w",
                     justify="left", wraplength=260).grid(row=i, column=1, sticky="w", pady=2)
        tk.Button(body, text="关闭", command=top.destroy, bg="#F3F4F6", fg="#374151", relief="flat", bd=0,
                  padx=14, pady=5, font=(fam, 9), cursor="hand2").grid(
            row=len(rows) + 1, column=0, columnspan=2, sticky="e", pady=(10, 0))
        top.bind("<Escape>", lambda _e: top.destroy())
        return top

    def _build_right(self, card):
        fam = self.fam
        self.right_inner = tk.Frame(card, bg=CARD)
        self.right_inner.pack(fill="both", expand=True, padx=12, pady=(12, 8))

        # 空状态
        self.empty_detail = tk.Frame(self.right_inner, bg=CARD)
        tk.Label(
            self.empty_detail, bg=CARD, fg=MUTED, font=(fam, 10), justify="center",
            text="请在左侧选择库存组织与物料\n或点击中间「＋ 新增物料」",
        ).pack(expand=True)

        # 详情
        self.detail_frame = tk.Frame(self.right_inner, bg=CARD)
        dhead = tk.Frame(self.detail_frame, bg=CARD)
        dhead.pack(fill="x")
        self.d_code = tk.Label(dhead, text="", bg=CARD, fg=INK, font=(self.mono, 15, "bold"))
        self.d_code.pack(side="left")
        self.d_badge = tk.Label(dhead, text="", bg=GREEN_BG, fg=GREEN, font=(fam, 8, "bold"), padx=7, pady=2)
        self.d_badge.pack(side="left", padx=(10, 0))

        self.d_info = tk.Label(
            self.detail_frame, bg=INFO_BG, fg=TEXT2, font=(fam, 8), justify="left",
            anchor="w", padx=8, pady=5, wraplength=560, width=1,
        )
        self.d_info.pack(fill="x", pady=(6, 8))
        self.d_info.bind("<Configure>", lambda e: self.d_info.config(wraplength=max(200, e.width - 22)))

        form = tk.Frame(self.detail_frame, bg=CARD)
        form.pack(fill="x", pady=(0, 8))
        tk.Label(form, text="模式", bg=CARD, fg=TEXT2, font=(fam, 9)).pack(side="left")
        self.mode_var = tk.StringVar(master=self.root, value="")
        self.mode_combo = ttk.Combobox(
            form, textvariable=self.mode_var, state="readonly",
            values=[MODE_LABELS[m] for m in MODES], width=11, font=(fam, 9), style="Spec.TCombobox",
        )
        self.mode_combo.pack(side="left", padx=(6, 0))
        self.mode_combo.bind("<<ComboboxSelected>>", self._on_mode_change)

        tk.Frame(self.detail_frame, bg=LINE, height=1).pack(fill="x", pady=(0, 7))

        rtool = tk.Frame(self.detail_frame, bg=CARD)
        rtool.pack(fill="x", pady=(0, 5))
        tk.Label(rtool, text="行规格", bg=CARD, fg=INK, font=(fam, 10, "bold")).pack(side="left")
        self.d_summary = tk.Label(rtool, text="", bg=CARD, fg=MUTED, font=(fam, 8))
        self.d_summary.pack(side="left", padx=(8, 0))
        _ghost_btn(rtool, "添加行", self._add_row, fam, small=True).pack(side="right")
        _ghost_btn(rtool, "复制行", self._duplicate_row, fam, small=True).pack(side="right", padx=(0, 5))
        _ghost_btn(rtool, "删除行", self._delete_row, fam, small=True, danger=True).pack(side="right", padx=(0, 5))

        self.row_host = tk.Frame(self.detail_frame, bg=CARD)
        self.row_host.pack(fill="both", expand=True)
        cols = (
            ("row", "行号", 42, 42, "center", False),
            ("type", "类型", 76, 70, "center", False),
            ("lo", "下限 lo", 88, 62, "e", False),
            ("hi", "上限 hi", 88, 62, "e", False),
            ("length", "位数", 50, 44, "center", False),
            ("value", "固定值", 74, 54, "center", False),
            ("na", "NA标记", 64, 62, "center", False),
        )
        self.row_tree = ttk.Treeview(
            self.row_host, columns=[c[0] for c in cols], show="headings",
            style="Spec.Treeview", selectmode="browse", height=8,
        )
        for key, title, width, minw, anchor, stretch in cols:
            self.row_tree.heading(key, text=title, anchor="center")
            self.row_tree.column(key, width=self._px(width), minwidth=self._px(minw), anchor=anchor, stretch=stretch)
        self.row_tree.tag_configure("na", foreground=HINT)
        self.row_tree.tag_configure("const", foreground=LINK_BLUE)
        self.row_tree.tag_configure("range_bad", foreground=DANGER)
        rscroll = ttk.Scrollbar(self.row_host, orient="vertical", command=self.row_tree.yview)
        self.row_tree.configure(yscrollcommand=rscroll.set)
        rscroll.pack(side="right", fill="y")
        self.row_tree.pack(side="left", fill="both", expand=True)
        self.row_tree.bind("<Button-1>", self._on_row_click, add="+")
        self.row_tree.bind("<Double-1>", self._on_row_dblclick, add="+")
        self.row_tree.bind("<<TreeviewSelect>>", self._on_row_select, add="+")
        self.row_empty_lbl = tk.Label(
            self.row_host, bg=CARD, fg=MUTED, font=(fam, 9), justify="center",
            text="", padx=10, pady=6,
        )

        _wrapped_label(
            self.detail_frame, bg=CARD, fg=HINT, font=(fam, 8), justify="left", anchor="w",
            text="双击单元格编辑（Enter 确认 / Esc 取消）；点击「NA标记」列的 ✓/☐ 切换固定值行的 NA 标记；所有修改需保存后写入文件。",
            wraplength=400,
        ).pack(fill="x", pady=(6, 0))

    def _build_items(self, card):
        """创建最右栏独立面板（ItemsPanel）；内部控件统一通过 self.items_panel 访问。"""
        self.items_panel = ItemsPanel(self, card)

    def _center_window(self):
        """首次打开按屏幕居中（默认 1680×800，小屏自动缩小）；之后恢复上次关闭时的窗口大小与位置。
        minsize 降到 1100×640（四栏可横向滚动），不再强制 1400 宽。"""
        root = self.root
        root.update_idletasks()
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        min_w = min(self._px(1100), max(self._px(900), sw - 20))
        min_h = min(self._px(640), max(self._px(520), sh - 80))
        raw = self.ui_state.get("geometry") if isinstance(self.ui_state, dict) else None
        try:
            geo = parse_window_geometry(raw)
        except Exception:
            geo = None
        if geo is not None:
            w, h, x, y = geo
            if (min_w <= w <= max(sw * 2, 2600) and min_h <= h <= max(sh * 2, 1800)
                    and -sw <= x <= sw * 2 and -60 <= y <= sh - 80):
                try:
                    root.geometry(f"{w}x{h}+{x}+{y}")
                    root.minsize(min_w, min_h)
                    try:
                        root.deiconify()
                    except Exception:
                        pass
                    return
                except Exception:
                    pass
        w = min(self._px(1680), max(min_w, sw - 40))
        h = min(self._px(800), max(min_h, sh - 80))
        x = max(0, (sw - w) // 2)
        y = max(0, (sh - h) // 2 - 12)
        root.geometry(f"{w}x{h}+{x}+{y}")
        root.minsize(min_w, min_h)
        try:
            root.deiconify()
        except Exception:
            pass

    def _save_ui_prefs(self, geometry=None):
        """保存本机界面偏好（窗口几何）；失败不影响使用。"""
        state = dict(self.ui_state) if isinstance(self.ui_state, dict) else {}
        state.pop("items_parallel_tabs", None)   # 并行标签页数不记忆：清掉旧版本残留值
        state.pop("auto_fetch_items", None)      # 右栏自动拉取不记忆：清掉旧版本残留值（默认关闭）
        if geometry is not None:
            state["geometry"] = str(geometry)
        self.ui_state = state
        return save_ui_state(state)

    def _on_mousewheel(self, event):
        try:
            x, y = self.root.winfo_pointerxy()
            w = self.root.winfo_containing(x, y)
        except Exception:
            return
        inside = False
        while w is not None:
            if w is self.left_canvas or w is self.left_list:
                inside = True
                break
            w = getattr(w, "master", None)
        if inside:
            try:
                self.left_canvas.yview_scroll(int(-event.delta / 120), "units")
            except Exception:
                pass
