# -*- coding: utf-8 -*-
"""规格编辑器对话框：库存组织编辑/平台组织拉取/组织管理/打开检验表组织选择弹窗。"""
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

# ---------------------------------------------------------------- 新增 / 编辑物料对话框
from editor_dialogs_base import (
    BaseDialog, _dialog_buttons, _form_entry, _form_label, _ghost_btn, _primary_btn, _measure_px, _wrap_text_px,
)


class OrgEditDialog(BaseDialog):
    """新增 / 编辑单个库存组织：编码、平台中文名、使用的脚本集（或不执行）。"""

    def __init__(self, parent, fam, mono, sets, orgs, org=None, info=None,
                 default_set=None):
        self._sets = dict(sets or {})
        self._orgs = orgs if isinstance(orgs, dict) else {}
        self._org = org
        self._info = dict(info or {})
        super().__init__(parent, "编辑库存组织" if org else "新增库存组织",
                         min_w=520, resizable=False)

        title = f"编辑库存组织  {org}" if org else "新增库存组织"
        desc = ("库存组织映射到一套脚本集（决定运行时用哪套物料规格）；也可以标记为不执行。\n"
                "点「确定」仅修改内存，回主界面保存后才写入 material_specs.json。")
        body, form = self._build_dialog_body(fam, title, desc, wrap=430)
        self._init_vars(org, info, default_set)
        self._build_code_and_name(form, fam, mono)
        self._build_mode_fields(form, fam)

        self.err_lbl = _wrapped_label(body, text="", bg=CARD, fg=DANGER, font=(fam, 10),
                                      justify="left", anchor="w", wraplength=450)
        self.err_lbl.pack(fill="x", pady=(8, 8))
        _dialog_buttons(body, fam, "确定", self._submit, self._cancel)

        self.set_var.trace_add("write", self._on_set_changed)
        self._on_mode()
        self._finish_dialog(on_enter=self._submit)

    def _init_vars(self, org, info, default_set):
        """初始化编码/中文名/执行方式/脚本集/不执行说明变量；编辑时回填原值。"""
        set_names = list(self._sets.keys())
        code0 = org or ""
        name0 = str(self._info.get("name") or "") if info else ""
        skip0 = ORG_DEFAULT_SKIP
        if self._info.get("skip"):
            raw = self._info.get("skip")
            skip0 = raw.strip() if isinstance(raw, str) and raw.strip() else ORG_DEFAULT_SKIP
        is_skip = bool(self._info.get("skip"))
        set0 = self._info.get("set") if not is_skip else None
        if set0 not in self._sets:
            set0 = default_set if default_set in self._sets else (set_names[0] if set_names else "")
        self.code_var = tk.StringVar(master=self, value=code0)
        self.name_var = tk.StringVar(master=self, value=name0)
        self.mode_var = tk.StringVar(master=self, value="skip" if is_skip else "exec")
        self.set_var = tk.StringVar(master=self, value=set0 or "")
        self.skip_var = tk.StringVar(master=self, value=skip0)

    def _build_code_and_name(self, form, fam, mono):
        """库存组织编码与平台中文名两行输入（第 0–5 行）。"""
        _form_label(form, 0, "库存组织编码 *", fam)
        cw, self.code_entry = _form_entry(form, self.code_var, fam, width=32, font=(mono, 11))
        cw.grid(row=1, column=0, sticky="ew")
        tk.Label(form, text="平台库存组织编码，如 INV_X11；--org 参数与勾选窗口使用此编码",
                 bg=CARD, fg=MUTED, font=(fam, 10), anchor="w").grid(row=2, column=0, sticky="w", pady=(2, 8))

        _form_label(form, 3, "平台中文名 *", fam)
        nw, self.name_entry = _form_entry(form, self.name_var, fam, width=34)
        nw.grid(row=4, column=0, sticky="ew")
        tk.Label(form, text="GSC「库存组织」下拉里显示的中文名（勾选窗口、日志与列表显示用）",
                 bg=CARD, fg=MUTED, font=(fam, 10), anchor="w").grid(row=5, column=0, sticky="w", pady=(2, 8))

    def _build_mode_fields(self, form, fam):
        """执行方式单选（第 6–7 行）：执行·选脚本集 / 不执行·填不执行说明。"""
        _form_label(form, 6, "执行方式", fam)
        mode_box = tk.Frame(form, bg=CARD)
        mode_box.grid(row=7, column=0, sticky="ew")

        rb_kw = dict(bg=CARD, fg=INK, activebackground=CARD, activeforeground=INK,
                     selectcolor=CARD, font=(fam, 11), anchor="w", bd=0,
                     highlightthickness=0, cursor="hand2")
        self.exec_rb = tk.Radiobutton(
            mode_box, text="执行 · 使用脚本集", variable=self.mode_var, value="exec",
            command=self._on_mode, **rb_kw)
        self.exec_rb.pack(anchor="w")
        erow = tk.Frame(mode_box, bg=CARD)
        erow.pack(fill="x", padx=(22, 0), pady=(2, 0))
        self.set_combo = ttk.Combobox(
            erow, textvariable=self.set_var, values=list(self._sets.keys()), state="readonly",
            width=22, font=(fam, 11), style="Spec.TCombobox",
        )
        self.set_combo.pack(side="left")
        self.mode_hint_lbl = _wrapped_label(
            mode_box, text="", bg=CARD, fg=MUTED, font=(fam, 10), justify="left",
            anchor="w", wraplength=430,
        )
        self.mode_hint_lbl.pack(fill="x", anchor="w", padx=(22, 0), pady=(3, 8))

        self.skip_rb = tk.Radiobutton(
            mode_box, text="不执行（跳过）", variable=self.mode_var, value="skip",
            command=self._on_mode, **rb_kw)
        self.skip_rb.pack(anchor="w")
        srow = tk.Frame(mode_box, bg=CARD)
        srow.pack(fill="x", padx=(22, 0), pady=(2, 0))
        sw, self.skip_entry = _form_entry(srow, self.skip_var, fam, width=28)
        sw.pack(side="left", fill="x", expand=True)
        _wrapped_label(mode_box, text="不执行说明（如 业务确认不执行）；该组织运行时跳过，并在勾选窗口底部注明",
                       bg=CARD, fg=MUTED, font=(fam, 10), anchor="w", justify="left",
                       wraplength=430).pack(fill="x", padx=(22, 0), pady=(2, 0))

    def _initial_focus(self):
        if self._org:
            self.name_entry.select_range(0, "end")
            return self.name_entry
        return self.code_entry

    def _on_set_changed(self, *_):
        if self.mode_var.get() == "exec":
            self._update_hint()

    def _on_mode(self):
        exec_on = self.mode_var.get() == "exec"
        try:
            self.set_combo.config(state="readonly" if exec_on else "disabled")
            self.skip_entry.config(state="normal" if not exec_on else "disabled")
        except Exception:
            pass
        self._update_hint()

    def _update_hint(self):
        if self.mode_var.get() == "skip":
            self.mode_hint_lbl.config(text="不执行模式：不使用脚本集，运行时跳过该组织（勾选窗口只在底部注明原因）。")
            return
        sname = self.set_var.get()
        s = self._sets.get(sname)
        if not s:
            self.mode_hint_lbl.config(text="请选择要使用的脚本集。")
            return
        mats = s.get("materials") or {}
        rows = sum(len(m.get("rows") or []) for m in mats.values())
        same = [o for o, i in self._orgs.items()
                if not i.get("skip") and i.get("set") == sname]
        text = f"脚本集「{sname}」：{len(mats)} 个物料 · {rows:,} 行"
        if same:
            text += f"；当前共用组织：{'、'.join(same)}"
        text += "（共用同一套规格，改规格会同时作用于这些组织）"
        self.mode_hint_lbl.config(text=text)

    def _submit(self):
        code = self.code_var.get().strip()
        name = self.name_var.get().strip()
        mode = self.mode_var.get()
        set_name = self.set_var.get().strip()
        skip_reason = self.skip_var.get().strip()
        err = validate_org_fields(code, name, mode, set_name, skip_reason,
                                  self._sets, self._orgs, original_code=self._org)
        if err:
            self._err(err)
            dup = (self._org is None or code != self._org) and code in self._orgs
            if not ORG_CODE_RE.match(code) or dup:
                self.code_entry.focus_set()
                if dup:
                    self.code_entry.select_range(0, "end")
            elif not name:
                self.name_entry.focus_set()
            elif mode == "exec":
                try:
                    self.set_combo.focus_set()
                except Exception:
                    pass
            else:
                self.skip_entry.focus_set()
            return
        self.result = {
            "code": code, "name": name, "mode": mode,
            "set": set_name if mode == "exec" else "",
            "skip": skip_reason if mode == "skip" else "",
        }
        self.destroy()

    def _err(self, msg):
        self.err_lbl.config(text=msg)

    def _cancel(self):
        self.result = None
        self.destroy()


class PlatformOrgDialog(BaseDialog):
    """展示平台拉取到的库存组织并与配置对比：勾选要新增（默认不执行）或更新名称的项。"""

    PICK_ON = "☑"
    PICK_OFF = "☐"
    PICK_NA = "—"
    ACTION_LABELS = {"new": "新增", "rename": "更新名称", "same": "已存在"}
    ROW_TAGS = {"new": ("new",), "rename": ("rename",), "same": ("same",)}

    def __init__(self, parent, fam, mono, orgs, platform_orgs, fetched_at=""):
        super().__init__(parent, "从平台拉取库存组织", min_w=900, min_h=560,
                         minsize=(760, 440))
        self.rows, ignored = classify_platform_orgs(orgs, platform_orgs)
        self._checked = {r["code"]: bool(r["checked"]) for r in self.rows if r["pickable"]}
        n_new = sum(1 for r in self.rows if r["action"] == "new")
        n_ren = sum(1 for r in self.rows if r["action"] == "rename")
        n_same = sum(1 for r in self.rows if r["action"] == "same")
        missing = config_orgs_missing_on_platform(orgs, platform_orgs)

        wrap = tk.Frame(self, bg=BG)
        wrap.pack(fill="both", expand=True, padx=14, pady=12)
        card = tk.Frame(wrap, bg=CARD, highlightthickness=1, highlightbackground=LINE)
        card.pack(fill="both", expand=True)
        body = tk.Frame(card, bg=CARD)
        body.pack(fill="both", expand=True, padx=16, pady=12)

        tk.Label(body, text="从平台拉取库存组织", bg=CARD, fg=INK, font=(fam, 15, "bold")).pack(anchor="w")
        sub = f"平台「库存组织」下拉共读取 {len(platform_orgs or [])} 个组织"
        if fetched_at:
            sub += f"（{fetched_at}）"
        sub += "。默认勾选「新增」与「名称有变更」两类；应用只改内存，关闭本窗口后在主界面保存才写入 material_specs.json。"
        _wrapped_label(body, text=sub, bg=CARD, fg=MUTED, font=(fam, 10), justify="left", anchor="w",
                       wraplength=800).pack(fill="x", pady=(2, 6))

        stats = f"新增 {n_new} 个 · 更新名称 {n_ren} 个 · 已存在且一致 {n_same} 个"
        if missing:
            shown = "、".join(missing[:4]) + (" 等" if len(missing) > 4 else "")
            stats += f" · 配置中有 {len(missing)} 个组织不在平台本次列表（保留不变：{shown}）"
        if ignored:
            stats += f" · 忽略 {ignored} 条不合规数据"
        _wrapped_label(body, text=stats, bg=CARD, fg=TEXT2, font=(fam, 10), justify="left", anchor="w",
                       wraplength=800).pack(fill="x", pady=(0, 8))

        btn_row = tk.Frame(body, bg=CARD)
        btn_row.pack(side="bottom", fill="x", pady=(8, 0))
        self.apply_btn = _primary_btn(btn_row, "应用选中", self._apply, fam)
        self.apply_btn.pack(side="right")
        _ghost_btn(btn_row, "取消", self._cancel, fam).pack(side="right", padx=(0, 6))
        _ghost_btn(btn_row, "全部不选", self._clear_all, fam).pack(side="left")
        _ghost_btn(btn_row, "全选可应用", self._select_all, fam).pack(side="left", padx=(0, 6))

        self.msg_lbl = _wrapped_label(body, text="", bg=CARD, fg=MUTED, font=(fam, 10), justify="left",
                                      anchor="w", wraplength=800)
        self.msg_lbl.pack(side="bottom", fill="x", pady=(6, 0))

        twrap = tk.Frame(body, bg=CARD)
        twrap.pack(fill="both", expand=True)
        cols = (
            ("pick", "选", 44, "center", False),
            ("action", "动作", 84, "center", False),
            ("code", "库存组织编码", 132, "w", False),
            ("name", "平台中文名", 250, "w", True),
            ("note", "说明", 310, "w", True),
        )
        self.tree = ttk.Treeview(
            twrap, columns=[c[0] for c in cols], show="headings",
            style="Spec.Treeview", selectmode="browse", height=13,
        )
        for key, title, width, anchor, stretch in cols:
            self.tree.heading(key, text=title, anchor=("w" if anchor == "w" else "center"))
            self.tree.column(key, width=width, minwidth=max(36, width - 30), anchor=anchor, stretch=stretch)
        self.tree.tag_configure("new", foreground=INK)
        self.tree.tag_configure("rename", foreground=AMBER)
        self.tree.tag_configure("same", foreground=HINT)
        tscroll = ttk.Scrollbar(twrap, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=tscroll.set)
        tscroll.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<Button-1>", self._on_click)
        self.tree.bind("<Double-1>", self._on_dblclick)
        self.tree.bind("<space>", self._on_space)
        self.tree.bind("<Return>", lambda e: self._apply())

        self._fill_tree()
        self._finish_dialog()

    def _initial_focus(self):
        return self.tree

    def _iid(self, code):
        return f"r::{code}"

    def _fill_tree(self):
        for r in self.rows:
            self.tree.insert(
                "", "end", iid=self._iid(r["code"]), tags=self.ROW_TAGS.get(r["action"], ()),
                values=(self._pick_text(r), self.ACTION_LABELS.get(r["action"], r["action"]),
                        r["code"], r["name"], r.get("note") or ""),
            )
        self._update_apply()

    def _pick_text(self, r):
        if not r["pickable"]:
            return self.PICK_NA
        return self.PICK_ON if self._checked.get(r["code"]) else self.PICK_OFF

    def _row_by_iid(self, iid):
        for r in self.rows:
            if self._iid(r["code"]) == iid:
                return r
        return None

    def toggle_code(self, code):
        """切换某个组织编码的勾选状态（供点击 / 空格 / 测试调用）。"""
        r = next((x for x in self.rows if x["code"] == code), None)
        if not r or not r["pickable"]:
            return False
        self._checked[code] = not self._checked.get(code, False)
        iid = self._iid(code)
        if self.tree.exists(iid):
            self.tree.set(iid, "pick", self._pick_text(r))
        self._update_apply()
        return self._checked[code]

    def _on_click(self, event):
        iid = self.tree.identify_row(event.y)
        if not iid:
            return
        region = self.tree.identify_region(event.x, event.y)
        col = self.tree.identify_column(event.x) if region == "cell" else ""
        self.tree.selection_set(iid)
        self.tree.focus(iid)
        if col == "#1":
            r = self._row_by_iid(iid)
            if r:
                self.toggle_code(r["code"])
            return "break"

    def _on_dblclick(self, event):
        iid = self.tree.identify_row(event.y)
        if not iid:
            return
        region = self.tree.identify_region(event.x, event.y)
        col = self.tree.identify_column(event.x) if region == "cell" else ""
        if col == "#1":
            # 「选」列每次单击（<Button-1>）已经切换，双击不再额外切换
            return "break"
        r = self._row_by_iid(iid)
        if r and r["pickable"]:
            self.toggle_code(r["code"])
            return "break"

    def _on_space(self, event):
        sel = self.tree.selection()
        if sel:
            r = self._row_by_iid(sel[0])
            if r:
                self.toggle_code(r["code"])
        return "break"

    def _select_all(self):
        for r in self.rows:
            if r["pickable"]:
                self._checked[r["code"]] = True
                self.tree.set(self._iid(r["code"]), "pick", self.PICK_ON)
        self._update_apply()

    def _clear_all(self):
        for r in self.rows:
            if r["pickable"]:
                self._checked[r["code"]] = False
                self.tree.set(self._iid(r["code"]), "pick", self.PICK_OFF)
        self._update_apply()

    def selected_rows(self):
        return [r for r in self.rows if r["pickable"] and self._checked.get(r["code"])]

    def _update_apply(self):
        n = len(self.selected_rows())
        self.apply_btn.config(text=f"应用选中（{n}）", state=("normal" if n else "disabled"))
        if n:
            self.msg_lbl.config(
                text=f"已勾选 {n} 个：新增按「不执行（{ORG_PULL_SKIP_REASON}）」加入 orgs，名称变更覆盖配置中文名；"
                     "点击「选」列、双击行或按空格切换勾选。",
                fg=TEXT2,
            )
        else:
            self.msg_lbl.config(text="未勾选任何项；点击「选」列、双击行或按空格切换勾选。", fg=MUTED)

    def _apply(self):
        chosen = self.selected_rows()
        if not chosen:
            self.msg_lbl.config(text="请先勾选要应用的组织（可点「全选可应用」）。", fg=AMBER)
            return
        self.result = chosen
        self.destroy()

    def _cancel(self):
        self.result = None
        self.destroy()


class OrgManagerDialog(BaseDialog):
    """列出全部库存组织（含不执行），支持编辑（含改编码）/ 删除；新增只能通过「拉取平台组织」。"""

    def __init__(self, parent, app):
        self.app = app
        self.fam = app.fam
        self.mono = app.mono
        self._fetch_job = None
        super().__init__(parent, "库存组织管理", min_w=800, min_h=470,
                         minsize=(720, 400))

        wrap = tk.Frame(self, bg=BG)
        wrap.pack(fill="both", expand=True, padx=14, pady=12)
        card = tk.Frame(wrap, bg=CARD, highlightthickness=1, highlightbackground=LINE)
        card.pack(fill="both", expand=True)
        body = tk.Frame(card, bg=CARD)
        body.pack(fill="both", expand=True, padx=16, pady=12)

        fam = self.fam
        tk.Label(body, text="库存组织管理", bg=CARD, fg=INK, font=(fam, 15, "bold")).pack(anchor="w")
        tk.Label(
            body, bg=CARD, fg=MUTED, font=(fam, 10), justify="left", anchor="w",
            text="库存组织决定运行时使用哪套脚本集（制冷 / 暖通 / 希克斯 / 华凌），也可标记为不执行。\n"
                 "「拉取平台组织」调用同目录 midea_inspection.exe 只读读取 GSC「库存组织」下拉，对比后可一键新增/更新名称。\n"
                 "下方改动只作用于内存：关闭本窗口后，在主界面点「保存 / Ctrl+S」才会写入 material_specs.json。",
        ).pack(fill="x", pady=(2, 8))

        # 底部按钮先占位，保证窗口缩小时仍可见
        btn_row = tk.Frame(body, bg=CARD)
        btn_row.pack(side="bottom", fill="x", pady=(8, 0))
        _primary_btn(btn_row, "关闭", self._close, fam).pack(side="right")
        _ghost_btn(btn_row, "删除选中", self._delete_org, fam, danger=True).pack(side="right", padx=(0, 6))
        _ghost_btn(btn_row, "编辑选中", self._edit_org, fam).pack(side="right", padx=(0, 6))
        self._fetch_btn = _ghost_btn(btn_row, "拉取平台组织", self._start_fetch, fam, blue=True)
        self._fetch_btn.pack(side="left")

        self.msg_lbl = _wrapped_label(
            body, text="新增组织只能点左下「拉取平台组织」从平台结果勾选添加；双击一行或选中后点「编辑选中」修改；删除组织需确认，删除后可在主界面「撤销」或 Ctrl+Z 恢复。",
            bg=CARD, fg=TEXT2, font=(fam, 10), justify="left", anchor="w", wraplength=740,
        )
        self.msg_lbl.pack(side="bottom", fill="x", pady=(6, 0))

        self.summary_lbl = tk.Label(body, text="", bg=CARD, fg=MUTED, font=(fam, 10), anchor="w")
        self.summary_lbl.pack(side="bottom", fill="x", pady=(6, 0))

        twrap = tk.Frame(body, bg=CARD)
        twrap.pack(fill="both", expand=True)
        cols = (
            ("code", "库存组织编码", 138, "w", False),
            ("name", "平台中文名", 242, "w", True),
            ("status", "执行方式", 142, "w", False),
            ("detail", "说明", 198, "w", True),
        )
        self.tree = ttk.Treeview(
            twrap, columns=[c[0] for c in cols], show="headings",
            style="Spec.Treeview", selectmode="browse", height=10,
        )
        for key, title, width, anchor, stretch in cols:
            self.tree.heading(key, text=title, anchor="w")
            self.tree.column(key, width=width, minwidth=max(60, width - 40), anchor=anchor, stretch=stretch)
        self.tree.tag_configure("skip", foreground=HINT)
        self.tree.tag_configure("exec", foreground=INK)
        tscroll = ttk.Scrollbar(twrap, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=tscroll.set)
        tscroll.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<Double-1>", self._on_dblclick)

        self._refresh(select=self.app.current_org)
        self._finish_dialog(close_cmd=self._close)

    def _initial_focus(self):
        return self.tree

    def _mode_text(self, info):
        if info.get("skip"):
            return f"不执行（{info.get('skip')}）"
        return f"执行 · {info.get('set')}"

    def _set_msg(self, text, kind="info"):
        colors = {"info": TEXT2, "success": GREEN, "warn": AMBER, "error": DANGER}
        self.msg_lbl.config(text=text, fg=colors.get(kind, MUTED))

    def _refresh(self, select=None):
        tree = self.tree
        sel_now = select or (tree.selection()[0] if tree.selection() else None)
        y0 = tree.yview()[0] if tree.get_children() else 0.0
        for iid in tree.get_children():
            tree.delete(iid)
        orgs = self.app.data.get("orgs") or {}
        sets = self.app.data.get("sets") or {}
        for org, info in orgs.items():
            name = str(info.get("name") or "")
            if info.get("skip"):
                status = "不执行"
                detail = str(info.get("skip"))
                tags = ("skip",)
            else:
                sname = info.get("set")
                s = sets.get(sname) or {}
                mats = s.get("materials") or {}
                rows = sum(len(m.get("rows") or []) for m in mats.values())
                status = f"执行 · {sname}"
                detail = f"{len(mats)} 物料 · {rows:,} 行"
                tags = ("exec",)
            tree.insert("", "end", iid=org, values=(org, name, status, detail), tags=tags)
        if sel_now and tree.exists(sel_now):
            tree.selection_set(sel_now)
            tree.focus(sel_now)
            tree.see(sel_now)
        try:
            tree.yview_moveto(y0)
        except Exception:
            pass
        self._update_summary()

    def _update_summary(self):
        orgs = self.app.data.get("orgs") or {}
        exec_orgs = [(o, i) for o, i in orgs.items() if not i.get("skip")]
        skip_n = len(orgs) - len(exec_orgs)
        counts = OrderedDict()
        for _o, i in exec_orgs:
            sn = i.get("set")
            counts[sn] = counts.get(sn, 0) + 1
        parts = "、".join(f"{sn} {n}" for sn, n in counts.items())
        text = f"共 {len(orgs)} 个组织：可执行 {len(exec_orgs)} 个"
        if parts:
            text += f"（{parts}）"
        text += f"；不执行 {skip_n} 个"
        self.summary_lbl.config(text=text)

    def _notify_app(self, keep_org=None, select_org=None):
        app = self.app
        app._mark_dirty()
        app._after_load(
            keep_org=keep_org if keep_org is not None else app.current_org,
            keep_set=app.current_set,
            keep_mat=app.current_mat,
        )
        self._refresh(select=select_org)

    def _edit_org(self, org=None):
        sel = org or (self.tree.selection()[0] if self.tree.selection() else None)
        if not sel:
            self._set_msg("请先在列表中选中一个库存组织。", "warn")
            return
        orgs = self.app.data.get("orgs") or {}
        old = orgs.get(sel)
        if old is None:
            return
        sets = self.app.data.get("sets") or {}
        dlg = OrgEditDialog(
            self, self.fam, self.mono, sets, orgs, org=sel, info=old,
            default_set=(old.get("set") or self.app.current_set),
        )
        self.wait_window(dlg)
        res = dlg.result
        if not res:
            return
        code = res["code"]
        if code != sel and code in orgs:
            self._set_msg(f"库存组织编码 {code} 已存在，未保存本次修改。", "error")
            return
        info = make_org_info(res["name"], res["mode"], res["set"], res["skip"])
        was_current = self.app.current_org == sel
        if code == sel and info == old:
            self._set_msg(f"库存组织 {sel} 未修改。", "muted")
            return
        self.app._record_undo(f"修改库存组织 {sel}")
        if code == sel:
            orgs[sel] = info
        else:
            new_orgs = {}
            for k, v in orgs.items():
                if k == sel:
                    new_orgs[code] = info
                else:
                    new_orgs[k] = v
            self.app.data["orgs"] = new_orgs
        keep_org = code if was_current else self.app.current_org
        if keep_org is not None and keep_org not in self.app.data["orgs"]:
            keep_org = None
        self._notify_app(keep_org=keep_org, select_org=code)
        changed = f"{sel} → {code}" if code != sel else sel
        self._set_msg(
            f"已修改库存组织 {changed}（{res['name']} · {self._mode_text(info)}）；关闭本窗口后记得在主界面保存。",
            "success",
        )

    def _delete_org(self, org=None):
        sel = org or (self.tree.selection()[0] if self.tree.selection() else None)
        if not sel:
            self._set_msg("请先在列表中选中一个库存组织。", "warn")
            return
        orgs = self.app.data.get("orgs") or {}
        info = orgs.get(sel)
        if info is None:
            return
        if len(orgs) <= 1:
            self._set_msg("至少保留 1 个库存组织（配置要求 orgs 非空），不能删除最后一个。", "error")
            return
        label = f"{sel}（{info.get('name') or '无中文名'}）"
        if not messagebox.askyesno(
            "删除库存组织",
            f"确定删除库存组织 {label}？\n\n仅从 orgs 移除该组织；它使用的脚本集与物料规格不受影响。\n"
            "删除后可在主界面点「撤销」或 Ctrl+Z 恢复；需在主界面保存才会写入文件。",
            parent=self,
        ):
            return
        keys = list(orgs.keys())
        idx = keys.index(sel)
        self.app._record_undo(f"删除库存组织 {sel}")
        del orgs[sel]
        nxt = keys[idx + 1] if idx + 1 < len(keys) else (keys[idx - 1] if idx > 0 else None)
        self._notify_app(keep_org=self.app.current_org, select_org=nxt)
        self._set_msg(f"已删除库存组织 {sel}；可在主界面点「撤销」或 Ctrl+Z 恢复；尚未保存。", "success")

    def _set_fetch_btn(self, busy):
        try:
            self._fetch_btn.config(
                state="normal", text="取消拉取" if busy else "拉取平台组织",
                command=self._cancel_fetch if busy else self._start_fetch,
            )
        except Exception:
            pass

    def _start_fetch(self):
        """点击「拉取平台组织」：后台调用 midea_inspection.exe --dump-orgs，完成后弹出对比勾选窗口。
        拉取期间按钮变为「取消拉取」，点击可终止子进程并回到可重试状态。"""
        if self._fetch_job is not None and self._fetch_job.busy:
            return
        cmd, target = resolve_inspection_command()
        if not cmd:
            messagebox.showerror("无法拉取平台组织", target, parent=self)
            return
        self._set_fetch_btn(True)
        self._set_msg(
            "正在连接 GSC 并读取平台「库存组织」下拉，请稍候（首次会自动打开 Chrome / 登录，可能需要几十秒；可点左侧「取消拉取」中止）…",
            "info",
        )
        self._fetch_job = BackgroundJob(
            self, lambda ev: fetch_platform_orgs_via_inspection(cancel_event=ev),
            on_done=self._on_fetch_done, on_error=self._on_fetch_error, on_cancel=self._on_fetch_cancel,
        )

    def _cancel_fetch(self):
        if self._fetch_job is not None and self._fetch_job.busy:
            self._set_fetch_btn(False)
            self._fetch_job.cancel()
            self._set_msg("正在取消拉取平台组织（终止后台进程）…", "info")

    def _on_fetch_done(self, data):
        self._fetch_job = None
        self._set_fetch_btn(False)
        if not self.winfo_exists():
            return
        self._show_fetched(data)

    def _on_fetch_error(self, msg):
        self._fetch_job = None
        self._set_fetch_btn(False)
        if not self.winfo_exists():
            return
        self._set_msg("拉取平台组织失败，详情见弹窗。", "error")
        messagebox.showerror("拉取平台组织失败", str(msg)[:2000], parent=self)

    def _on_fetch_cancel(self):
        self._fetch_job = None
        self._set_fetch_btn(False)
        if not self.winfo_exists():
            return
        self._set_msg("已取消拉取平台组织（后台进程已终止）。", "info")

    def _show_fetched(self, payload):
        platform_orgs = payload.get("orgs") or []
        orgs = self.app.data.get("orgs") or {}
        dlg = PlatformOrgDialog(
            self, self.fam, self.mono, orgs, platform_orgs,
            fetched_at=str(payload.get("fetched_at") or ""),
        )
        self.wait_window(dlg)
        if not self.winfo_exists():
            return
        chosen = dlg.result
        if not chosen:
            self._set_msg(f"已拉取平台库存组织 {len(platform_orgs)} 个，未应用任何变更。", "info")
            return
        self._apply_fetched(chosen, len(platform_orgs))

    def _apply_fetched(self, chosen, platform_count=None):
        """把勾选的新增 / 更新名称应用到当前 orgs（仅内存，待主界面保存）。"""
        orgs = self.app.data.get("orgs") or {}
        pre_snap = self.app._snapshot_state()
        added = updated = 0
        first_new = None
        for it in chosen:
            code, name, action = it.get("code"), it.get("name"), it.get("action")
            if action == "new":
                if code in orgs:
                    continue
                orgs[code] = {"skip": ORG_PULL_SKIP_REASON, "name": name}
                added += 1
                if first_new is None:
                    first_new = code
            elif action == "rename":
                old = orgs.get(code)
                if old is None or str(old.get("name") or "").strip() == name:
                    continue
                old["name"] = name
                updated += 1
        if not added and not updated:
            self._set_msg("没有需要应用的变更（所选组织已在配置中且名称一致）。", "info")
            return
        self.app._record_undo("应用平台组织", snapshot=pre_snap)
        select_org = first_new or chosen[0]["code"]
        self._notify_app(keep_org=self.app.current_org, select_org=select_org)
        src = f"（平台共 {platform_count} 个）" if platform_count else ""
        self._set_msg(
            f"已应用平台组织{src}：新增 {added} 个（默认不执行，可在本列表编辑为执行脚本集）、更新名称 {updated} 个；"
            "关闭本窗口后记得在主界面保存。",
            "success",
        )

    def _on_dblclick(self, event):
        iid = self.tree.identify_row(event.y)
        if iid:
            self._edit_org(iid)
            return "break"

    def _close(self):
        if self._fetch_job is not None:
            self._fetch_job.cancel()
            self._fetch_job = None
        self.destroy()


class OpenInspectionOrgDialog(BaseDialog):
    """「打开检验表」：为当前物料选择 / 自定义库存组织，并选择查询页定位时使用的送货单状态（默认 打开）。
    下拉列出配置里的全部组织（显示为「编码（平台中文名）」，同脚本集可执行组织排最前），ComboBox 可编辑，
    可直接输入配置外的平台组织编码（如 INV_X11 或 X11，自动补 INV_ 前缀）。
    送货单状态可选 打开 / 关闭 / 取消，供只读查看已关闭/已取消送货单的检验表。"""

    def __init__(self, parent, fam, mono, item_code, orgs, default_org="", set_name=""):
        self.result = None
        self.result_status = None
        self._fam = fam
        self._orgs = OrderedDict((str(k), dict(v or {})) for k, v in (orgs or {}).items())
        self._orgs_upper = {k.upper(): k for k in self._orgs}
        self._set_name = set_name or ""
        self._item_code = item_code
        super().__init__(parent, "打开检验表", min_w=520, resizable=False)

        wrap = tk.Frame(self, bg=CARD, highlightthickness=1, highlightbackground=LINE)
        wrap.pack(fill="both", expand=True, padx=12, pady=12)
        body = tk.Frame(wrap, bg=CARD)
        body.pack(fill="both", expand=True, padx=18, pady=16)

        tk.Label(body, text="打开物料检验表页面", bg=CARD, fg=INK, font=(fam, 15, "bold")).pack(anchor="w")
        _wrapped_label(
            body, bg=CARD, fg=MUTED, font=(fam, 10), justify="left", wraplength=520,
            text="只连接 GSC 并打开页面，不填值、不提交、不写台账、不改配置。\n"
                 "优先用 Chrome 历史里「所选组织 + 该物料」的检验表链接；没有历史则进查询页按物料编码与所选送货单状态筛选定位。\n"
                 "送货单状态选 打开 且查不到数据时，会自动改用 关闭 再查一次；两次都无结果才弹窗提示。",
        ).pack(fill="x", pady=(2, 10))

        form = tk.Frame(body, bg=CARD)
        form.pack(fill="x")
        tk.Label(form, text="物料编码", bg=CARD, fg=TEXT2, font=(fam, 11), anchor="w").pack(anchor="w")
        tk.Label(form, text=item_code, bg=CARD, fg=INK, font=(mono, 13, "bold"), anchor="w").pack(anchor="w", pady=(1, 8))

        tk.Label(form, text="库存组织（下拉含平台中文名，可选择或自定义输入）", bg=CARD, fg=TEXT2, font=(fam, 11), anchor="w").pack(anchor="w")
        ordered = []
        for code, info in self._orgs.items():
            if not info.get("skip") and info.get("set") == self._set_name:
                ordered.append(code)
        if default_org and default_org not in ordered:
            ordered.append(default_org)
        for code in self._orgs:
            if code not in ordered:
                ordered.append(code)
        self._ordered = ordered
        default_code = default_org or (ordered[0] if ordered else "")
        self.org_var = tk.StringVar(master=self, value=self._org_display(default_code))
        combo_wrap = tk.Frame(form, bg=CARD, highlightthickness=1, highlightbackground=BORDER, highlightcolor=BLUE)
        combo_wrap.pack(fill="x", pady=(2, 3))
        self.combo = ttk.Combobox(
            combo_wrap, textvariable=self.org_var, values=[self._org_display(c) for c in ordered], state="normal",
            width=48, font=(mono, 11), style="Spec.TCombobox",
        )
        self.combo.pack(fill="x", padx=3, pady=2)
        _wrapped_label(
            form, bg=CARD, fg=MUTED, font=(fam, 10), justify="left", anchor="w", wraplength=460,
            text="下拉项显示「编码（平台中文名）」，同脚本集可执行组织排最前；也可直接输入其它平台组织编码（如 INV_X11，可省略 INV_ 写成 X11）。",
        ).pack(fill="x", pady=(0, 5))
        tk.Label(form, text="送货单状态（查询页定位时使用）", bg=CARD, fg=TEXT2, font=(fam, 11), anchor="w").pack(anchor="w")
        self.status_var = tk.StringVar(master=self, value=DELIVERY_STATUS_LABELS["OPEN"])
        self.status_combo = ttk.Combobox(
            form, textvariable=self.status_var, values=list(DELIVERY_STATUS_LABELS.values()),
            state="readonly", width=12, font=(mono, 11), style="Spec.TCombobox",
        )
        self.status_combo.pack(anchor="w", pady=(2, 3))
        _wrapped_label(
            form, bg=CARD, fg=MUTED, font=(fam, 10), justify="left", anchor="w", wraplength=460,
            text="默认 打开（常规待检单据）；选 打开 时若查询页查不到数据会自动改用 关闭 再查一次，两次都无结果才弹窗提示。\n"
                 "手动选 关闭 / 取消 可按对应状态在查询页查找已关闭/已取消的送货单（不再自动切换状态）。\n"
                 "只影响查询页定位：历史记录里的检验表链接不区分送货单状态，仍优先使用历史记录。",
        ).pack(fill="x", pady=(0, 5))
        self.info_lbl = _wrapped_label(form, text="", bg=CARD, fg=MUTED, font=(fam, 10), justify="left", anchor="w", wraplength=460)
        self.info_lbl.pack(fill="x", pady=(0, 2))
        self.err_lbl = _wrapped_label(form, text="", bg=CARD, fg=DANGER, font=(fam, 10), justify="left", anchor="w", wraplength=460)
        self.err_lbl.pack(fill="x", pady=(4, 0))

        btns = tk.Frame(body, bg=CARD)
        btns.pack(fill="x", pady=(12, 0))
        _primary_btn(btns, "打开", self._submit, fam).pack(side="right")
        _ghost_btn(btns, "取消", self._cancel, fam).pack(side="right", padx=(0, 8))

        self.org_var.trace_add("write", self._on_org_change)
        self._on_org_change()
        self._finish_dialog(on_enter=self._submit)

    def _initial_focus(self):
        return self.combo

    def _org_display(self, code):
        """下拉/输入框显示文本：编码（平台中文名）；配置里没有中文名时只显示编码，空编码返回空串。"""
        code = (code or "").strip()
        if not code:
            return ""
        info = self._orgs.get(code) or {}
        name = str(info.get("name") or "").strip()
        return f"{code}（{name}）" if name else code

    def resolve_org(self, text=None):
        """把输入规范为库存组织编码；返回 (code, 错误说明)。接受配置内编码、大小写差异及配置外自定义编码。"""
        raw = (self.org_var.get() if text is None else text or "").strip()
        if not raw:
            return "", "请选择或输入库存组织编码。"
        # 允许粘贴带中文名的写法，如 "INV_X07（芜湖…）"；只取括号前的编码部分，空白/怪字符不放行
        token = re.split(r"[（(]", raw, 1)[0].strip()
        if not token or any(ch.isspace() for ch in token):
            return "", "库存组织编码不能包含空白；请只填写组织编码，如 INV_X11（或直接写 X11）。"
        up = token.upper()
        if up in self._orgs_upper:
            return self._orgs_upper[up], ""
        if not up.startswith("INV_") and ("INV_" + up) in self._orgs_upper:
            return self._orgs_upper["INV_" + up], ""
        code = up if up.startswith("INV_") else "INV_" + up
        if len(code) > 33 or not re.match(r"^INV_[A-Za-z0-9][A-Za-z0-9_-]{0,28}$", code):
            return "", "库存组织编码格式：INV_ 开头，后接 1–29 位字母/数字/下划线/连字符（如 INV_X11，或直接输入 X11）。"
        return code, ""

    def _on_org_change(self, *_):
        code, err = self.resolve_org()
        if err:
            self.info_lbl.config(text="", fg=MUTED)
            return
        info = self._orgs.get(code)
        if info is None:
            self.info_lbl.config(text=f"{code}：自定义组织编码（不在当前配置中），将按此编码在 GSC 使用。", fg=AMBER)
        elif info.get("skip"):
            reason = str(info.get("skip") or "").strip()
            name = info.get("name") or "无中文名"
            self.info_lbl.config(
                text=f"{code}（{name}）：配置中为不执行（{reason or '未填原因'}），仍可只读打开该组织的页面。", fg=MUTED)
        elif info.get("set") == self._set_name:
            name = info.get("name") or "无中文名"
            self.info_lbl.config(text=f"{code}（{name}）：与当前物料同属脚本集「{info.get('set')}」。", fg=GREEN)
        else:
            name = info.get("name") or "无中文名"
            self.info_lbl.config(
                text=f"{code}（{name}）：执行 · 脚本集「{info.get('set') or '-'}」（与当前脚本集不同）。", fg=MUTED)

    def _submit(self):
        code, err = self.resolve_org()
        if err:
            self.err_lbl.config(text=err)
            self.combo.focus_set()
            try:
                self.combo.selection_range(0, "end")
            except Exception:
                pass
            return
        label = self.status_var.get().strip()
        self.result_status = next((c for c, l in DELIVERY_STATUS_LABELS.items() if l == label), "OPEN")
        self.result = code
        self.destroy()

    def _cancel(self):
        self.result = None
        self.result_status = None
        self.destroy()

