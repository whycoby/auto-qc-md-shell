# -*- coding: utf-8 -*-
"""规格编辑器主界面 mixin：_LeftMixin（从 editor_app.py 按职责拆出）。"""
from collections import OrderedDict
import tkinter as tk
from editor_core import (
    ACCENTS, ALL_MODES, AMBER, CARD,
    DANGER, GREEN, HINT, INK,
    LINE, MUTED, ROW_HOVER, ROW_SEL,
    _wrapped_label,
)
from editor_dialogs import (
    AMBER, CARD, DANGER, GREEN,
    HINT, INK, LINE, MUTED,
    OrgManagerDialog, SetManagerDialog, _wrapped_label,
)
from editor_items_panel import (
    AMBER, CARD, DANGER, GREEN,
    HINT, INK, LINE, MUTED,
    _wrapped_label,
)


class _LeftMixin:
    def current_set_obj(self):
        if not self.current_set:
            return None
        return (self.data.get("sets") or {}).get(self.current_set)

    def current_mat_obj(self):
        s = self.current_set_obj()
        if not s or not self.current_mat:
            return None
        return (s.get("materials") or {}).get(self.current_mat)

    def _current_rows(self):
        m = self.current_mat_obj()
        return (m.get("rows") or []) if m is not None else []

    def _exec_orgs(self):
        return [o for o, i in (self.data.get("orgs") or {}).items()
                if not i.get("skip") and i.get("set") in (self.data.get("sets") or {})]

    def _manage_orgs(self):
        """打开库存组织管理窗口（新增 / 编辑 / 删除组织）；改动在关闭后随主界面保存写入文件。"""
        if not self._finish_pending_edit():
            return
        dlg = OrgManagerDialog(self.root, self)
        self.root.wait_window(dlg)
        # 对话框内已实时调用 _after_load 刷新；这里兜底刷新计数与标题脏标记
        self._refresh_org_cards()
        self._update_summary()
        self._update_header_meta()

    def _manage_sets(self):
        """打开脚本集管理窗口（新建 / 编辑 / 删除脚本集）；改动随主界面保存写入文件。"""
        if not self._finish_pending_edit():
            return
        dlg = SetManagerDialog(self.root, self)
        self.root.wait_window(dlg)
        self._refresh_org_cards()
        self._update_summary()
        self._update_header_meta()

    def _unassigned_sets(self):
        """未被任何可执行库存组织引用的脚本集名称（按 sets 顺序）。"""
        assigned = {i.get("set") for _o, i in (self.data.get("orgs") or {}).items()
                    if not i.get("skip") and i.get("set")}
        return [s for s in (self.data.get("sets") or {}) if s not in assigned]

    def _after_load(self, keep_org=None, keep_mat=None, keep_set=None):
        self._cancel_edit()
        self._cancel_filter_job()
        self._stats_cache = {}
        self._build_org_list()
        sets = self.data.get("sets") or {}
        orgs = self.data.get("orgs") or {}
        groups, _ = self._group_orgs()
        exec_orgs = [o for items in groups.values() for o, _ in items]
        unassigned = self._unassigned_sets()
        self.current_org = None
        self.current_set = None
        self.current_mat = None

        def pick_mat(sname):
            mats = ((sets.get(sname) or {}).get("materials")) or {}
            code = keep_mat if keep_mat in mats else self.last_mat_by_set.get(sname)
            if code not in mats:
                code = next(iter(mats), None)
            return code

        if keep_set in sets and keep_set in unassigned:
            # 保持选中的未分配脚本集
            self.current_set = keep_set
            code = pick_mat(keep_set)
            self.current_mat = code
            if code is not None:
                self.last_mat_by_set[keep_set] = code
        elif exec_orgs:
            org = keep_org if keep_org in exec_orgs else None
            if org is None and keep_set in sets:
                org = next((o for o in exec_orgs if orgs[o].get("set") == keep_set), None)
            org = org or exec_orgs[0]
            self.current_org = org
            self.current_set = orgs[org]["set"]
            code = pick_mat(self.current_set)
            self.current_mat = code
            if code is not None:
                self.last_mat_by_set[self.current_set] = code
        elif sets:
            sname = keep_set if keep_set in sets else next(iter(sets))
            self.current_set = sname
            code = pick_mat(sname)
            self.current_mat = code
            if code is not None:
                self.last_mat_by_set[sname] = code
        # 保留当前搜索词与模式筛选（编辑组织/脚本集后不丢失刚筛选好的物料列表）；
        # 仅当筛选值与当前数据无关时列表自然为空，由用户点「清空」恢复。
        self._refresh_org_cards()
        self._refresh_material_list()
        self._refresh_detail()
        self._update_summary()
        self._reveal_selected_left()

    def _reveal_selected_left(self):
        """当选中未分配脚本集（位于左栏底部）时自动滚动左栏，使其可见。"""
        if self.current_org is not None or self.current_set not in self._set_cards:
            return
        def go():
            try:
                self.left_canvas.update_idletasks()
                self.left_canvas.yview_moveto(1.0)
            except Exception:
                pass
        try:
            self.root.after(40, go)
        except Exception:
            pass

    def _group_orgs(self):
        """按脚本集分组可执行组织；组顺序固定按 sets 顺序（改组织映射时左栏分组不乱跳）。"""
        skipped = []
        by_set = OrderedDict()
        for org, info in (self.data.get("orgs") or {}).items():
            if info.get("skip"):
                skipped.append((org, info.get("name") or "", str(info.get("skip"))))
                continue
            by_set.setdefault(info.get("set"), []).append((org, info.get("name") or ""))
        groups = OrderedDict()
        for sname in (self.data.get("sets") or {}):
            if sname in by_set:
                groups[sname] = by_set.pop(sname)
        for sname, items in by_set.items():
            groups[sname] = items
        return groups, skipped

    def _org_list_signature(self):
        """左栏结构签名（分组顺序 + 每组组织/中文名 + 跳过组织 + 未分配脚本集）；不变时无需重建卡片。"""
        groups, skipped = self._group_orgs()
        return (
            tuple((sname, tuple((o, cn) for o, cn in items)) for sname, items in groups.items()),
            tuple(skipped),
            tuple(self._unassigned_sets()),
        )

    def _build_org_list(self):
        sig = self._org_list_signature()
        if sig == getattr(self, "_org_list_sig", None) and self._org_cards:
            return
        self._org_list_sig = sig
        fam = self.fam
        for w in self.left_list.winfo_children():
            w.destroy()
        self._org_cards = {}
        self._set_cards = {}
        self._hovered_set = None
        self._group_meta = {}
        groups, skipped = self._group_orgs()
        for gi, (sname, items) in enumerate(groups.items()):
            accent = ACCENTS[gi % len(ACCENTS)]
            gh = tk.Frame(self.left_list, bg=CARD)
            gh.pack(fill="x", pady=(0 if gi == 0 else 4, 2))
            tk.Frame(gh, bg=accent, width=3, height=14).pack(side="left", padx=(0, 6))
            tk.Label(gh, text=str(sname), bg=CARD, fg=INK, font=(fam, 12, "bold")).pack(side="left")
            gmeta = tk.Label(gh, text="", bg=CARD, fg=MUTED, font=(fam, 10))
            gmeta.pack(side="right")
            self._group_meta[sname] = (gmeta, accent)
            for org, cn in items:
                card = tk.Frame(self.left_list, bg=CARD, cursor="hand2")
                card.pack(fill="x", pady=0)
                bar = tk.Frame(card, bg=CARD, width=3)
                bar.pack(side="left", fill="y")
                inner = tk.Frame(card, bg=CARD)
                inner.pack(side="left", fill="x", expand=True, padx=(7, 6), pady=2)
                top = tk.Frame(inner, bg=CARD)
                top.pack(fill="x")
                code_lbl = tk.Label(top, text=org, bg=CARD, fg=INK, font=(self.mono, 11, "bold"))
                code_lbl.pack(side="left")
                meta_lbl = tk.Label(top, text="", bg=CARD, fg=MUTED, font=(fam, 9))
                meta_lbl.pack(side="right")
                name_lbl = _wrapped_label(inner, text=cn, bg=CARD, fg=MUTED, font=(fam, 10),
                                          justify="left", anchor="w", wraplength=250)
                name_lbl.pack(fill="x")
                for w in (card, bar, inner, top, code_lbl, meta_lbl, name_lbl):
                    w.bind("<Button-1>", lambda e, o=org: self.select_org(o))
                    w.bind("<Enter>", lambda e, o=org: self._on_org_hover(o, True))
                    w.bind("<Leave>", lambda e, o=org: self._on_org_hover(o, False))
                self._org_cards[org] = {
                    "card": card, "bar": bar, "inner": inner, "top": top,
                    "code": code_lbl, "meta": meta_lbl, "name": name_lbl,
                    "accent": accent, "set": sname,
                }
        if skipped:
            box = tk.Frame(self.left_list, bg=CARD)
            box.pack(fill="x", pady=(5, 0))
            tk.Frame(box, bg=LINE, height=1).pack(fill="x", pady=(0, 4))
            tk.Label(box, text="按规则不执行", bg=CARD, fg=MUTED, font=(fam, 10, "bold")).pack(anchor="w")
            for org, cn, _reason in skipped:
                text = f"{org}  {cn}" if cn else org
                tk.Label(box, text=text, bg=CARD, fg=HINT, font=(fam, 10), anchor="w",
                         justify="left", wraplength=250).pack(anchor="w", pady=(1, 0))
        unassigned = self._unassigned_sets()
        if unassigned:
            ubox = tk.Frame(self.left_list, bg=CARD)
            ubox.pack(fill="x", pady=(6, 0))
            tk.Frame(ubox, bg=LINE, height=1).pack(fill="x", pady=(0, 4))
            tk.Label(ubox, text="未分配脚本集", bg=CARD, fg=MUTED, font=(fam, 10, "bold")).pack(anchor="w")
            tk.Label(
                ubox, text="暂未映射到库存组织，点击可编辑物料规格", bg=CARD, fg=HINT,
                font=(fam, 9), anchor="w", justify="left", wraplength=250,
            ).pack(anchor="w", pady=(0, 2))
            for sname in unassigned:
                card = tk.Frame(ubox, bg=CARD, cursor="hand2")
                card.pack(fill="x", pady=0)
                bar = tk.Frame(card, bg=CARD, width=3)
                bar.pack(side="left", fill="y")
                inner = tk.Frame(card, bg=CARD)
                inner.pack(side="left", fill="x", expand=True, padx=(7, 6), pady=2)
                top = tk.Frame(inner, bg=CARD)
                top.pack(fill="x")
                name_lbl = tk.Label(top, text=sname, bg=CARD, fg=INK, font=(fam, 11, "bold"))
                name_lbl.pack(side="left")
                meta_lbl = tk.Label(top, text="", bg=CARD, fg=MUTED, font=(fam, 9))
                meta_lbl.pack(side="right")
                sub_lbl = tk.Label(inner, text="未分配 · 点击编辑物料规格", bg=CARD, fg=MUTED,
                                   font=(fam, 10), anchor="w")
                sub_lbl.pack(fill="x")
                for w in (card, bar, inner, top, name_lbl, meta_lbl, sub_lbl):
                    w.bind("<Button-1>", lambda e, s=sname: self.select_set(s))
                    w.bind("<Enter>", lambda e, s=sname: self._on_set_hover(s, True))
                    w.bind("<Leave>", lambda e, s=sname: self._on_set_hover(s, False))
                self._set_cards[sname] = {
                    "card": card, "bar": bar, "inner": inner, "top": top,
                    "name": name_lbl, "meta": meta_lbl, "sub": sub_lbl,
                    "accent": AMBER,
                }

    def _on_set_hover(self, sname, entering):
        self._hovered_set = sname if entering else (None if self._hovered_set == sname else self._hovered_set)
        self._paint_set_card(sname)

    def _paint_set_card(self, sname):
        d = self._set_cards.get(sname)
        if not d:
            return
        selected = self.current_org is None and self.current_set == sname
        hover = self._hovered_set == sname and not selected
        bg = ROW_SEL if selected else (ROW_HOVER if hover else CARD)
        for key in ("card", "inner", "top", "name", "meta", "sub"):
            d[key].config(bg=bg)
        d["bar"].config(bg=d["accent"] if selected else bg)

    def _on_org_hover(self, org, entering):
        self._hovered_org = org if entering else (None if self._hovered_org == org else self._hovered_org)
        self._paint_org_card(org)

    def _paint_org_card(self, org):
        d = self._org_cards.get(org)
        if not d:
            return
        selected = org == self.current_org
        hover = org == self._hovered_org and not selected
        bg = ROW_SEL if selected else (ROW_HOVER if hover else CARD)
        for key in ("card", "inner", "top", "code", "meta", "name"):
            d[key].config(bg=bg)
        d["bar"].config(bg=d["accent"] if selected else bg)

    def _set_counts(self, sname):
        """脚本集 (物料数, 行数)，带内存缓存（_mark_dirty / _after_load 时失效）。"""
        cache = getattr(self, "_stats_cache", None)
        if cache is None:
            cache = self._stats_cache = {}
        if sname not in cache:
            mats = ((self.data.get("sets") or {}).get(sname) or {}).get("materials") or {}
            rows = sum(len(m.get("rows") or []) for m in mats.values() if isinstance(m, dict))
            cache[sname] = (len(mats), rows)
        return cache[sname]

    def _refresh_org_cards(self):
        for org, d in self._org_cards.items():
            n_mats, rows = self._set_counts(d["set"])
            d["meta"].config(text=f"{n_mats} 物料 · {rows:,} 行")
            self._paint_org_card(org)
        for sname, (lbl, _accent) in self._group_meta.items():
            n_mats, rows = self._set_counts(sname)
            lbl.config(text=f"{n_mats} 物料 · {rows:,} 行")
        for sname, d in self._set_cards.items():
            n_mats, rows = self._set_counts(sname)
            d["meta"].config(text=f"{n_mats} 物料 · {rows:,} 行")
            self._paint_set_card(sname)

    def _update_summary(self):
        orgs = self.data.get("orgs") or {}
        exec_orgs = self._exec_orgs()
        self.summary_lbl.config(
            text=f"{len(self.data.get('sets') or {})} 个脚本集 · {len(exec_orgs)} / {len(orgs)} 个组织可执行")

    def _update_header_meta(self):
        self.path_lbl.config(text=f"文件：{self.path}", wraplength=430, justify="right")
        if self.dirty:
            self.dirty_lbl.config(text="● 有未保存修改", fg=AMBER)
        else:
            self.dirty_lbl.config(text="已与文件同步", fg=GREEN)
        self.root.title(f"{'* ' if self.dirty else ''}美的 GSC · 物料检验规格编辑器 — {self.path.name}")

    def _mark_dirty(self):
        self._stats_cache = {}
        if not self.dirty:
            self.dirty = True
            self._update_header_meta()

    def _set_clean(self):
        self.dirty = False
        self._update_header_meta()

    def set_status(self, text, kind="info"):
        colors = {"info": INK, "muted": MUTED, "success": GREEN, "warn": AMBER, "error": DANGER}
        self.status_lbl.config(text=text, fg=colors.get(kind, INK))

    def _finish_pending_edit(self):
        """提交正在编辑的单元格。输入非法时不关闭编辑框、聚焦回编辑框并返回 False。"""
        if not self._edit:
            return True
        ed = self._edit
        ok = self._try_commit(keep_on_error=True)
        if not ok:
            try:
                w = ed.get("widget")
                if w is not None and w.winfo_exists():
                    w.focus_set()
                    w.select_range(0, "end")
            except Exception:
                pass
            return False
        return True

    def _apply_selection(self, sname, org):
        """切换当前选中（org=None 表示未分配脚本集）：同步物料选择、清筛选、刷新三栏。"""
        changed_set = sname != self.current_set
        self.current_org = org
        self.current_set = sname
        mats = self.current_set_obj()["materials"]
        if changed_set or self.current_mat not in mats:
            self.current_mat = self.last_mat_by_set.get(sname)
            if self.current_mat not in mats:
                self.current_mat = next(iter(mats), None)
            if self.current_mat is not None:
                self.last_mat_by_set[sname] = self.current_mat
        if changed_set:
            self._syncing = True
            try:
                self.search_var.set("")
                self.mode_filter_var.set(ALL_MODES)
            finally:
                self._syncing = False
            self._clear_edit_safe()
        self._refresh_org_cards()
        self._refresh_material_list()
        self._refresh_detail()
        return mats

    def select_org(self, org):
        if not self._finish_pending_edit():
            return
        info = (self.data.get("orgs") or {}).get(org)
        if not info or info.get("skip"):
            return
        sname = info.get("set")
        if sname not in (self.data.get("sets") or {}):
            self.set_status(f"库存组织 {org} 指向的脚本集 {sname!r} 不在配置中。", "error")
            return
        self._apply_selection(sname, org)

    def select_set(self, sname):
        """选中未分配脚本集（无对应组织）直接编辑其物料规格。"""
        if not self._finish_pending_edit():
            return
        if sname not in (self.data.get("sets") or {}):
            return
        mats = self._apply_selection(sname, None)
        self._reveal_selected_left()
        if not mats:
            self.set_status(f"脚本集「{sname}」暂未分配组织且暂无物料：点击中栏「＋ 新增物料」开始维护。", "info")
        else:
            self.set_status(f"正在编辑未分配脚本集「{sname}」（{len(mats)} 个物料）；可在「管理组织…」中映射库存组织。", "info")

    def _clear_edit_safe(self):
        if self._edit:
            self._try_commit(keep_on_error=False)
