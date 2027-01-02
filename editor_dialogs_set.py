# -*- coding: utf-8 -*-
"""规格编辑器对话框：脚本集编辑与管理弹窗。"""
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


class SetEditDialog(BaseDialog):
    """新建 / 编辑脚本集：名称、来源说明；新建可选空白或复制现有脚本集物料。"""

    def __init__(self, parent, fam, mono, sets, set_name=None, info=None,
                 default_template=None):
        self._sets = dict(sets or {})
        self._set_name = set_name
        self._info = dict(info or {})
        self._auto_source = ""
        super().__init__(parent, "编辑脚本集" if set_name else "新建脚本集",
                         min_w=520, resizable=False)

        title = f"编辑脚本集  {set_name}" if set_name else "新建脚本集"
        desc = ("脚本集是一套「物料 → 检验行规格」；库存组织在「管理组织…」里选择使用哪套脚本集。\n"
                "点「确定」仅修改内存，回主界面保存后才写入 material_specs.json。")
        body, form = self._build_dialog_body(fam, title, desc, wrap=430)
        self._init_vars(set_name, info, default_template)
        self._build_name_fields(form, fam)
        self.tpl_combo = None
        if not set_name:
            self._build_init_fields(form, fam)

        self.err_lbl = _wrapped_label(body, text="", bg=CARD, fg=DANGER, font=(fam, 10),
                                      justify="left", anchor="w", wraplength=450)
        self.err_lbl.pack(fill="x", pady=(8, 8))
        _dialog_buttons(body, fam, "确定", self._submit, self._cancel)

        if not set_name:
            self.tpl_var.trace_add("write", self._on_init_change)
            self._on_init_change()
        self._finish_dialog(on_enter=self._submit)

    def _init_vars(self, set_name, info, default_template):
        """初始化名称/来源说明/初始内容/模板变量；编辑时回填原值。"""
        set_names = list(self._sets.keys())
        src0 = str(self._info.get("source") or "") if info else SET_DEFAULT_SOURCE
        tpl0 = default_template if default_template in self._sets else (set_names[0] if set_names else "")
        self.name_var = tk.StringVar(master=self, value=set_name or "")
        self.source_var = tk.StringVar(master=self, value=src0)
        self.init_var = tk.StringVar(master=self, value="copy" if (not set_name and set_names) else "blank")
        self.tpl_var = tk.StringVar(master=self, value=tpl0 or "")

    def _build_name_fields(self, form, fam):
        """脚本集名称与来源说明两行输入（第 0–5 行）。"""
        _form_label(form, 0, "脚本集名称 *", fam)
        nw, self.name_entry = _form_entry(form, self.name_var, fam, width=32)
        nw.grid(row=1, column=0, sticky="ew")
        tk.Label(
            form, text=f"最多 {SET_NAME_MAX} 字符，不能与现有脚本集重名；日志与勾选窗口按此名称显示",
            bg=CARD, fg=MUTED, font=(fam, 10), anchor="w",
        ).grid(row=2, column=0, sticky="w", pady=(2, 8))

        _form_label(form, 3, "来源说明", fam)
        sw, self.source_entry = _form_entry(form, self.source_var, fam, width=34)
        sw.grid(row=4, column=0, sticky="ew")
        tk.Label(
            form, text="记录脚本出处（如原 .Q 文件名 / 复制自某脚本集），主程序日志会显示，可留空",
            bg=CARD, fg=MUTED, font=(fam, 10), anchor="w",
        ).grid(row=5, column=0, sticky="w", pady=(2, 8))

    def _build_init_fields(self, form, fam):
        """新建脚本集时的「初始内容」单选区（第 6–7 行）：复制现有脚本集（选模板）/ 空白脚本集。"""
        set_names = list(self._sets.keys())
        _form_label(form, 6, "初始内容", fam)
        init_box = tk.Frame(form, bg=CARD)
        init_box.grid(row=7, column=0, sticky="ew")
        rb_kw = dict(
            bg=CARD, fg=INK, activebackground=CARD, activeforeground=INK,
            selectcolor=CARD, font=(fam, 11), anchor="w", bd=0,
            highlightthickness=0, cursor="hand2",
        )
        self.copy_rb = tk.Radiobutton(
            init_box, text="复制现有脚本集（含全部物料与行规格）", variable=self.init_var,
            value="copy", command=self._on_init_change, **rb_kw)
        self.copy_rb.pack(anchor="w")
        crow = tk.Frame(init_box, bg=CARD)
        crow.pack(fill="x", padx=(22, 0), pady=(2, 0))
        self.tpl_combo = ttk.Combobox(
            crow, textvariable=self.tpl_var, values=set_names, state="readonly",
            width=20, font=(fam, 11), style="Spec.TCombobox",
        )
        self.tpl_combo.pack(side="left")
        self.blank_rb = tk.Radiobutton(
            init_box, text="空白脚本集（0 个物料，稍后手动新增）", variable=self.init_var,
            value="blank", command=self._on_init_change, **rb_kw)
        self.blank_rb.pack(anchor="w", pady=(5, 0))
        self.init_hint = _wrapped_label(
            init_box, text="", bg=CARD, fg=MUTED, font=(fam, 10), justify="left",
            anchor="w", wraplength=430,
        )
        self.init_hint.pack(fill="x", anchor="w", pady=(4, 0))

    def _initial_focus(self):
        if self._set_name:
            self.name_entry.select_range(0, "end")
        return self.name_entry

    def _on_init_change(self, *_):
        if self._set_name or self.tpl_combo is None:
            return
        copying = self.init_var.get() == "copy"
        try:
            self.tpl_combo.config(state="readonly" if copying else "disabled")
        except Exception:
            pass
        tname = self.tpl_var.get()
        if copying and tname in self._sets:
            mats = self._sets[tname].get("materials") or {}
            rows = sum(len(m.get("rows") or []) for m in mats.values())
            self.init_hint.config(
                text=f"复制「{tname}」：{len(mats)} 个物料 · {rows:,} 行（独立副本，之后与原脚本集互不影响）。")
            cur_src = self.source_var.get().strip()
            if not cur_src or cur_src == SET_DEFAULT_SOURCE or cur_src == self._auto_source:
                new_src = f"复制自「{tname}」"
                self._auto_source = new_src
                self.source_var.set(new_src)
        elif copying:
            self.init_hint.config(text="请选择要复制的现有脚本集。")
        else:
            self.init_hint.config(text="空白脚本集不包含任何物料；可在主界面中栏「＋ 新增物料」逐个添加。")
            cur_src = self.source_var.get().strip()
            if self._auto_source and cur_src == self._auto_source:
                self._auto_source = ""
                self.source_var.set(SET_DEFAULT_SOURCE)

    def _submit(self):
        name = self.name_var.get().strip()
        source = self.source_var.get().strip()
        if not self._set_name and not source:
            source = SET_DEFAULT_SOURCE
        err = validate_set_fields(name, source, self._sets, original_name=self._set_name)
        if err:
            self._err(err)
            if "名称" in err:
                self.name_entry.focus_set()
                if "重复" in err:
                    self.name_entry.select_range(0, "end")
            elif "来源" in err:
                self.source_entry.focus_set()
            return
        mode, template = "blank", None
        if not self._set_name and self.init_var.get() == "copy":
            t = self.tpl_var.get()
            if t not in self._sets:
                self._err("请选择要复制的现有脚本集。")
                return
            mode, template = "copy", t
        self.result = {"name": name, "source": source, "mode": mode, "template": template}
        self.destroy()

    def _err(self, msg):
        self.err_lbl.config(text=msg)

    def _cancel(self):
        self.result = None
        self.destroy()


class SetManagerDialog(BaseDialog):
    """列出全部脚本集，支持新建 / 编辑（名称、来源说明）/ 删除。
    被组织引用或仅剩一套时禁止删除；改动只作用于内存，回主界面保存后写入文件。"""

    def __init__(self, parent, app):
        self.app = app
        self.fam = app.fam
        self.mono = app.mono
        super().__init__(parent, "脚本集管理", min_w=820, min_h=470,
                         minsize=(740, 400))

        wrap = tk.Frame(self, bg=BG)
        wrap.pack(fill="both", expand=True, padx=14, pady=12)
        card = tk.Frame(wrap, bg=CARD, highlightthickness=1, highlightbackground=LINE)
        card.pack(fill="both", expand=True)
        body = tk.Frame(card, bg=CARD)
        body.pack(fill="both", expand=True, padx=16, pady=12)

        fam = self.fam
        tk.Label(body, text="脚本集管理", bg=CARD, fg=INK, font=(fam, 15, "bold")).pack(anchor="w")
        tk.Label(
            body, bg=CARD, fg=MUTED, font=(fam, 10), justify="left", anchor="w",
            text="脚本集保存各库存组织使用的物料检验规格。新建时可选空白或复制现有脚本集；\n"
                 "未被组织引用的脚本集会列在主界面左栏「未分配脚本集」中，可直接编辑物料。\n"
                 "下方改动只作用于内存：关闭本窗口后，在主界面点「保存 / Ctrl+S」才会写入 material_specs.json。",
        ).pack(fill="x", pady=(2, 8))

        # 底部按钮先占位，保证窗口缩小时仍可见
        btn_row = tk.Frame(body, bg=CARD)
        btn_row.pack(side="bottom", fill="x", pady=(8, 0))
        _primary_btn(btn_row, "关闭", self._close, fam).pack(side="right")
        _ghost_btn(btn_row, "删除选中", self._delete_set, fam, danger=True).pack(side="right", padx=(0, 6))
        _ghost_btn(btn_row, "编辑选中", self._edit_set, fam).pack(side="right", padx=(0, 6))
        _ghost_btn(btn_row, "＋ 新建脚本集", self._add_set, fam, blue=True).pack(side="left")

        self.msg_lbl = _wrapped_label(
            body, text="双击一行或选中后点「编辑选中」修改；新建后可立即在主界面中栏添加 / 修改物料；删除脚本集后可在主界面「撤销」或 Ctrl+Z 恢复。",
            bg=CARD, fg=TEXT2, font=(fam, 10), justify="left", anchor="w", wraplength=760,
        )
        self.msg_lbl.pack(side="bottom", fill="x", pady=(6, 0))

        self.summary_lbl = tk.Label(body, text="", bg=CARD, fg=MUTED, font=(fam, 10), anchor="w")
        self.summary_lbl.pack(side="bottom", fill="x", pady=(6, 0))

        twrap = tk.Frame(body, bg=CARD)
        twrap.pack(fill="both", expand=True)
        cols = (
            ("name", "脚本集", 118, "w", False),
            ("source", "来源说明", 214, "w", True),
            ("stats", "物料 / 行数", 122, "w", False),
            ("orgs", "使用组织", 190, "w", True),
        )
        self.tree = ttk.Treeview(
            twrap, columns=[c[0] for c in cols], show="headings",
            style="Spec.Treeview", selectmode="browse", height=10,
        )
        for key, title, width, anchor, stretch in cols:
            self.tree.heading(key, text=title, anchor="w")
            self.tree.column(key, width=width, minwidth=max(60, width - 40), anchor=anchor, stretch=stretch)
        self.tree.tag_configure("unused", foreground=AMBER)
        self.tree.tag_configure("used", foreground=INK)
        tscroll = ttk.Scrollbar(twrap, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=tscroll.set)
        tscroll.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<Double-1>", self._on_dblclick)

        self._refresh(select=self.app.current_set)
        self._finish_dialog(close_cmd=self._close)

    def _initial_focus(self):
        return self.tree

    def _set_msg(self, text, kind="info"):
        colors = {"info": TEXT2, "success": GREEN, "muted": MUTED, "warn": AMBER, "error": DANGER}
        self.msg_lbl.config(text=text, fg=colors.get(kind, MUTED))

    def _refresh(self, select=None):
        tree = self.tree
        sel_now = select or (tree.selection()[0] if tree.selection() else None)
        y0 = tree.yview()[0] if tree.get_children() else 0.0
        for iid in tree.get_children():
            tree.delete(iid)
        sets = self.app.data.get("sets") or {}
        orgs = self.app.data.get("orgs") or {}
        for sname, s in sets.items():
            mats = s.get("materials") or {}
            rows = sum(len(m.get("rows") or []) for m in mats.values())
            users = [o for o, i in orgs.items() if not i.get("skip") and i.get("set") == sname]
            tree.insert(
                "", "end", iid=sname,
                values=(sname, s.get("source") or "-", f"{len(mats)} 物料 · {rows:,} 行",
                        "、".join(users) if users else "未分配"),
                tags=("used" if users else "unused",),
            )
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
        sets = self.app.data.get("sets") or {}
        orgs = self.app.data.get("orgs") or {}
        assigned = [s for s in sets
                    if any(not i.get("skip") and i.get("set") == s for i in orgs.values())]
        self.summary_lbl.config(
            text=f"共 {len(sets)} 套脚本集：已分配给组织 {len(assigned)} 套 · 未分配 {len(sets) - len(assigned)} 套")

    def _notify_app(self, select_set=None, keep_mat=None):
        app = self.app
        app._mark_dirty()
        app._after_load(
            keep_org=app.current_org,
            keep_set=select_set if select_set is not None else app.current_set,
            keep_mat=keep_mat if keep_mat is not None else app.current_mat,
        )
        self._refresh(select=app.current_set)

    def _add_set(self):
        sets = self.app.data.setdefault("sets", {})
        dlg = SetEditDialog(self, self.fam, self.mono, sets, default_template=self.app.current_set)
        self.wait_window(dlg)
        res = dlg.result
        if not res:
            return
        name = res["name"]
        if name in sets:
            self._set_msg(f"脚本集「{name}」已存在，未添加。", "error")
            return
        template = sets.get(res["template"]) if res["mode"] == "copy" else None
        obj = make_set_obj(res["source"], template)
        self.app._record_undo(f"新建脚本集 {name}")
        sets[name] = obj
        self._notify_app(select_set=name, keep_mat=None)
        st = obj["stats"]
        how = f"复制自「{res['template']}」" if template is not None else "空白脚本集"
        self._set_msg(
            f"已新建脚本集「{name}」（{how}，{st['materials']} 个物料 · {st['rows']:,} 行）；"
            "关闭本窗口后在主界面保存，并可在「管理组织…」中把库存组织映射到该脚本集。",
            "success",
        )

    def _edit_set(self, set_name=None):
        sel = set_name or (self.tree.selection()[0] if self.tree.selection() else None)
        if not sel:
            self._set_msg("请先在列表中选中一套脚本集。", "warn")
            return
        sets = self.app.data.get("sets") or {}
        old = sets.get(sel)
        if old is None:
            return
        dlg = SetEditDialog(self, self.fam, self.mono, sets, set_name=sel, info=old)
        self.wait_window(dlg)
        res = dlg.result
        if not res:
            return
        new = res["name"]
        if new != sel and new in sets:
            self._set_msg(f"脚本集名称「{new}」已存在，未保存本次修改。", "error")
            return
        old_src = old.get("source") or ""
        changed = []
        if new != sel or res["source"] != old_src:
            self.app._record_undo(f"修改脚本集 {sel}")
        if new != sel:
            new_sets = {}
            for k, v in sets.items():
                if k == sel:
                    new_sets[new] = v
                else:
                    new_sets[k] = v
            self.app.data["sets"] = new_sets
            orgs = self.app.data.get("orgs") or {}
            for _o, info in orgs.items():
                if info.get("set") == sel:
                    info["set"] = new
            app = self.app
            if app.current_set == sel:
                app.current_set = new
            if sel in app.last_mat_by_set:
                app.last_mat_by_set[new] = app.last_mat_by_set.pop(sel)
            changed.append(f"重命名为「{new}」")
        if res["source"] != old_src:
            old["source"] = res["source"]
            changed.append("更新来源说明")
        if not changed:
            self._set_msg("未做修改。", "muted")
            self._refresh(select=new)
            return
        self._notify_app(select_set=new, keep_mat=self.app.current_mat)
        self._set_msg(
            f"已修改脚本集「{new}」：{'；'.join(changed)}"
            + ("（引用它的库存组织已同步更新）；" if new != sel else "；")
            + "关闭本窗口后在主界面保存。",
            "success",
        )

    def _delete_set(self, set_name=None):
        sel = set_name or (self.tree.selection()[0] if self.tree.selection() else None)
        if not sel:
            self._set_msg("请先在列表中选中一套脚本集。", "warn")
            return
        sets = self.app.data.get("sets") or {}
        if sel not in sets:
            return
        if len(sets) <= 1:
            self._set_msg("至少保留 1 套脚本集（配置要求 sets 非空），不能删除最后一套。", "error")
            return
        orgs = self.app.data.get("orgs") or {}
        refs = [o for o, i in orgs.items() if i.get("set") == sel]
        if refs:
            self._set_msg(
                f"脚本集「{sel}」仍被库存组织 {'、'.join(refs)} 使用，不能删除；"
                "请先在「库存组织管理」中把这些组织改到其他脚本集或设为不执行。",
                "error",
            )
            return
        obj = sets[sel]
        mats_n = len(obj.get("materials") or {})
        rows_n = (obj.get("stats") or {}).get("rows")
        if rows_n is None:
            rows_n = sum(len(m.get("rows") or []) for m in (obj.get("materials") or {}).values())
        if not messagebox.askyesno(
            "删除脚本集",
            f"确定删除脚本集「{sel}」？\n\n将同时删除其 {mats_n} 个物料与行规格（共 {rows_n} 行）。\n"
            "删除后可在主界面点「撤销」或 Ctrl+Z 恢复；需在主界面保存才会写入文件（旧版自动备份 .bak）。",
            parent=self,
        ):
            return
        names = list(sets.keys())
        idx = names.index(sel)
        deleted_obj = sets[sel]
        self.app._record_undo(f"删除脚本集 {sel}")
        del sets[sel]
        self.app.last_mat_by_set.pop(sel, None)
        nxt = names[idx + 1] if idx + 1 < len(names) else names[idx - 1]
        self._notify_app(select_set=nxt, keep_mat=None)
        self._set_msg(f"已删除脚本集「{sel}」；可在主界面点「撤销」或 Ctrl+Z 恢复；尚未保存。", "success")

    def _on_dblclick(self, event):
        iid = self.tree.identify_row(event.y)
        if iid:
            self._edit_set(iid)
            return "break"

    def _close(self):
        self.destroy()

