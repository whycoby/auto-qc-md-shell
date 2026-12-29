# -*- coding: utf-8 -*-
"""规格编辑器主界面 mixin：_MaterialsMixin（从 editor_app.py 按职责拆出）。"""
import os
from pathlib import Path
from datetime import date
import tkinter.messagebox as messagebox
from editor_core import (
    ALL_MODES, MODE_LABELS, _paths, _read_archive_doc,
    items_archive_path_for, platform_payload_row_count, recent_used_codes,
)
from editor_dialogs import (
    AddMaterialDialog, MODE_LABELS,
)
from editor_items_panel import (
    MODE_LABELS, items_archive_path_for,
)


class _MaterialsMixin:
    def _on_mat_select(self, _event=None):
        if self._syncing:
            return
        sel = self.mat_tree.selection()
        if not sel:
            return
        code = sel[0]
        if code == self.current_mat:
            return
        if not self._finish_pending_edit():
            # 当前单元格输入非法：恢复物料列表选中项到原物料，避免视觉与数据不一致
            cur = self.current_mat
            if cur and cur in self.mat_tree.get_children():
                self._syncing = True
                try:
                    self.mat_tree.selection_set(cur)
                finally:
                    self._syncing = False
            return
        mats = (self.current_set_obj() or {}).get("materials") or {}
        if code not in mats:
            return
        self.current_mat = code
        self.last_mat_by_set[self.current_set] = code
        self._refresh_detail()

    def select_material(self, code):
        if not self._finish_pending_edit():
            return
        mats = (self.current_set_obj() or {}).get("materials") or {}
        if code not in mats:
            return
        self.current_mat = code
        self.last_mat_by_set[self.current_set] = code
        if code in self.mat_tree.get_children():
            self._syncing = True
            try:
                self.mat_tree.selection_set(code)
                self.mat_tree.see(code)
            finally:
                self._syncing = False
        self._refresh_detail()

    def _navigate_to(self, sname, code):
        sets = self.data.get("sets") or {}
        if sname not in sets:
            return
        org = next((o for o, i in (self.data.get("orgs") or {}).items()
                    if not i.get("skip") and i.get("set") == sname), None)
        if not self._finish_pending_edit():
            return
        self._syncing = True
        try:
            self.search_var.set("")
            self.mode_filter_var.set(ALL_MODES)
        finally:
            self._syncing = False
        self.current_org = org
        self.current_set = sname
        self.current_mat = code
        self.last_mat_by_set[sname] = code
        self._refresh_org_cards()
        self._refresh_material_list()
        self._refresh_detail()

    def _filtered_codes(self):
        s = self.current_set_obj()
        mats = (s or {}).get("materials") or {}
        q = self.search_var.get().strip().lower()
        mf = self.mode_filter_var.get()
        out = []
        for code, m in mats.items():
            mode = m.get("mode")
            if mf != ALL_MODES and MODE_LABELS.get(mode) != mf:
                continue
            if q and q not in code.lower():
                continue
            out.append(code)
        return out

    def _update_search_hint(self):
        focused = False
        try:
            focused = self.root.focus_get() is self.search_entry
        except Exception:
            pass
        if self.search_var.get() or focused:
            self.search_hint.place_forget()
        else:
            self.search_hint.place(x=8, rely=0.5, anchor="w")
            self.search_hint.lift()

    def _cancel_filter_job(self):
        job = getattr(self, "_filter_job", None)
        if job:
            try:
                self.root.after_cancel(job)
            except Exception:
                pass
        self._filter_job = None

    def _on_search_change(self, *_):
        """搜索框每次按键：更新占位提示并 120ms 去抖后再刷新列表，避免连续输入时整表重建。"""
        self._update_search_hint()
        if self._syncing:
            return
        self._cancel_filter_job()
        try:
            self._filter_job = self.root.after(120, self._flush_filter_change)
        except Exception:
            self._filter_job = None
            self._refresh_material_list()

    def _flush_filter_change(self):
        self._filter_job = None
        self._refresh_material_list()

    def _on_filter_change(self, *_):
        """模式下拉切换等：立即刷新。"""
        self._update_search_hint()
        if self._syncing:
            return
        self._cancel_filter_job()
        self._refresh_material_list()

    def _clear_filters(self):
        self._cancel_filter_job()
        self._syncing = True
        try:
            self.search_var.set("")
            self.mode_filter_var.set(ALL_MODES)
        finally:
            self._syncing = False
        self._refresh_material_list()

    def _current_orgs_for_set(self):
        sname = self.current_set
        return [o for o, i in (self.data.get("orgs") or {}).items()
                if not i.get("skip") and i.get("set") == sname]

    def _archive_path(self):
        """当前配置同目录的 platform_items.json 路径（按 self.path 缓存，避免每次 Path.resolve）。"""
        cached = getattr(self, "_archive_path_cache", None)
        if cached and cached[0] == self.path:
            return cached[1]
        p = items_archive_path_for(self.path)
        self._archive_path_cache = (self.path, p)
        return p

    def _archive_keys(self):
        """当前配置同目录 platform_items.json 中已有成功存档的 (org, item) 集合（按文件 mtime 缓存）。"""
        dbp = self._archive_path()
        try:
            st = os.stat(dbp)
            sig = (str(dbp), st.st_mtime_ns, st.st_size)
        except OSError:
            return set()
        cache = getattr(self, "_archive_keys_cache", None)
        if cache and cache[0] == sig:
            return cache[1]
        try:
            doc = _read_archive_doc(dbp, use_cache=True)
        except (OSError, ValueError):
            return set()
        out = set()
        counts = {}
        for k, ent in (doc.get("items") or {}).items():
            if not (isinstance(ent, dict) and isinstance(ent.get("payload"), dict) and ent["payload"].get("ok")):
                continue
            org = str(ent.get("org") or "")
            item = str(ent.get("item") or "")
            if "|" in str(k):
                k_org, _, k_item = str(k).partition("|")
                org = org or k_org
                item = item or k_item
            if org and item:
                out.add((org, item))
                counts[(org, item)] = platform_payload_row_count(ent["payload"])
        self._archive_keys_cache = (sig, out)
        self._archive_counts_cache = (sig, counts)
        return out

    def _archive_counts(self):
        """{(org, item): 平台计量检验项目行数}（与 _archive_keys 共用 mtime 缓存）。"""
        self._archive_keys()
        cache = getattr(self, "_archive_counts_cache", None)
        if cache and getattr(self, "_archive_keys_cache", None) and cache[0] == self._archive_keys_cache[0]:
            return cache[1]
        return {}

    def _platform_count_for(self, code, orgs):
        """当前物料在给定组织集合中命中平台存档时的计量检验项目行数（取首个有存档的组织）。"""
        counts = self._archive_counts()
        for o in orgs:
            n = counts.get((o, code))
            if n is not None:
                return n
        return None

    def _archived_codes(self):
        orgs = set(self._current_orgs_for_set())
        if not orgs:
            return set()
        keys = self._archive_keys()
        return {c for (o, c) in keys if o in orgs}

    def _mat_row_values(self, code, mat, archived_codes, orgs=None, counts=None, used30=None):
        m = mat or {}
        mode = m.get("mode")
        spec_n = len(m.get("rows") or [])
        arch = "—"
        if code in archived_codes:
            if counts is not None and orgs is not None:
                plat_n = None
                for o in orgs:
                    n = counts.get((o, code))
                    if n is not None:
                        plat_n = n
                        break
            else:
                plat_n = self._platform_count_for(code, self._current_orgs_for_set())
            arch = "⚠" if (plat_n is not None and plat_n != spec_n) else "●"
        used = "✓" if (used30 and code in used30) else "—"
        return (code, MODE_LABELS.get(mode, str(mode or "")), spec_n, arch, used)

    def _recent_used_codes(self):
        """最近 30 天在台账（ledger.csv）里有填表记录的物料编码集合（只读，用户不可改）。
        按台账文件 mtime/size + 当天日期缓存，避免每次刷新都解析整个 CSV。"""
        p = Path(_paths.LEDGER)
        try:
            st = p.stat()
            key = (str(p), st.st_mtime_ns, st.st_size, date.today().isoformat())
        except OSError:
            return set()
        cache = getattr(self, "_used30_cache", None)
        if cache and cache[0] == key:
            return cache[1]
        used = recent_used_codes(30)
        self._used30_cache = (key, used)
        return used

    def _refresh_material_list(self, keep_selection=True):
        self._syncing = True
        try:
            tree = self.mat_tree
            y0 = tree.yview()[0] if tree.get_children() else 0.0
            s = self.current_set_obj()
            mats = (s or {}).get("materials") or {}
            codes = self._filtered_codes()
            self._shown_codes = codes
            archived_codes = self._archived_codes()
            orgs_for_set = self._current_orgs_for_set()
            counts = self._archive_counts()
            used30 = self._recent_used_codes()
            code_set = set(codes)
            # 差分更新：删除不再显示的、按顺序更新已有项并插入新项（避免每次筛选整表删除重建）
            for iid in tree.get_children():
                if iid not in code_set:
                    tree.delete(iid)
            for idx, code in enumerate(codes):
                m = mats.get(code) or {}
                mode = m.get("mode")
                vals = self._mat_row_values(code, m, archived_codes, orgs_for_set, counts, used30)
                if tree.exists(code):
                    tree.item(code, values=vals, tags=(str(mode),))
                    if tree.index(code) != idx:
                        tree.move(code, "", idx)
                else:
                    tree.insert("", idx, iid=code, values=vals, tags=(str(mode),))
            total = len(mats)
            filtered = bool(self.search_var.get().strip()) or self.mode_filter_var.get() != ALL_MODES
            self.mat_count_lbl.config(text=f"{len(codes)} / {total} 个物料" if filtered else f"{total} 个物料")
            if codes:
                self.mat_empty_lbl.place_forget()
                if keep_selection and self.current_mat in codes:
                    tree.selection_set(self.current_mat)
                    tree.focus(self.current_mat)
                try:
                    tree.yview_moveto(y0)
                except Exception:
                    pass
            else:
                if total == 0:
                    msg = "该脚本集暂无物料\n点击下方「＋ 新增物料」添加"
                else:
                    msg = "没有符合条件的物料\n调整搜索或筛选条件"
                self.mat_empty_lbl.config(text=msg)
                self.mat_empty_lbl.place(relx=0.5, rely=0.45, anchor="center")
                self.mat_empty_lbl.lift()
        finally:
            self._syncing = False

    def _refresh_material_row(self, code):
        if not code:
            return
        if code in self.mat_tree.get_children():
            m = ((self.current_set_obj() or {}).get("materials") or {}).get(code)
            if m is not None:
                self.mat_tree.item(
                    code,
                    values=self._mat_row_values(code, m, self._archived_codes(),
                                                used30=self._recent_used_codes()),
                    tags=(str(m.get("mode")),),
                )

    def _add_material(self):
        if not self._finish_pending_edit():
            return
        s = self.current_set_obj()
        if s is None:
            return
        # 单弹窗一次完成：填新物料编码/模式并勾选是否「同时从平台摘取」；点「添加」后直接按勾选拉取草稿
        dlg = AddMaterialDialog(
            self.root, self.fam, self.mono, s["materials"],
            self.current_mat_obj() if self.current_mat else None, self.current_mat,
        )
        self.root.wait_window(dlg)
        data = dlg.result
        if not data:
            return
        code, mode, copy_rows, _clear, want_fetch = data
        panel = self.items_panel
        fetch_org = (panel.org if panel is not None else "") or (self.current_org or "")
        org_label = ""
        if fetch_org:
            info = (self.data.get("orgs") or {}).get(fetch_org) or {}
            org_label = f"{fetch_org}（{info.get('name')}）" if info.get("name") else fetch_org
        if want_fetch and mode == "fill" and not fetch_org:
            messagebox.showwarning(
                "无法从平台拉取",
                "当前脚本集未映射库存组织，无法确定拉取组织。\n将改为手动新增；可先在「管理组织…」中映射。",
                parent=self.root,
            )
            want_fetch = False
        if want_fetch:
            copy_rows = []
        self._record_undo(f"新增物料 {code}")
        mat = {"mode": mode, "rows": copy_rows}
        s["materials"][code] = mat
        self.current_mat = code
        self.last_mat_by_set[self.current_set] = code
        key = (fetch_org, code) if fetch_org else None
        if panel is not None:
            if key and mode == "fill" and not want_fetch:
                # 用户明确选择手动新增：该物料不自动拉取平台数据，需要时点最右栏「刷新」
                panel.manual_only.add(key)
            elif key:
                panel.manual_only.discard(key)
        self._mark_dirty()
        self._syncing = True
        try:
            self.search_var.set("")
            self.mode_filter_var.set(ALL_MODES)
        finally:
            self._syncing = False
        self._refresh_material_list()
        self._refresh_org_cards()
        self._refresh_detail()
        if want_fetch and fetch_org:
            # 立即拉取并生成草稿（不等 350ms 去抖）
            self.set_status(
                f"已新增物料 {code}（{MODE_LABELS[mode]}），正在获取 {org_label} 的计量检验项目并生成行规格草稿"
                "（优先读本地存档，没有再向平台拉取）…",
                "info",
            )
            self._start_items_fetch(fetch_org, code, force=False, draft=True)
            return
        if mode != "fill":
            self.set_status(
                f"已新增物料 {code}（{MODE_LABELS[mode]}，不使用行规格；平台计量项目可在最右栏参考；尚未保存）。",
                "info",
            )
        elif not mat["rows"]:
            self.set_status(f"已新增物料 {code}（手动新增），请添加行规格后再保存（尚未保存）。", "warn")
        else:
            self.set_status(f"已新增物料 {code}（手动新增，{len(mat['rows'])} 行；尚未保存）。", "info")

    def _on_mat_dblclick(self, event):
        region = self.mat_tree.identify_region(event.x, event.y)
        if region not in ("cell", "tree"):
            return
        iid = self.mat_tree.identify_row(event.y)
        if not iid:
            return
        self._edit_material(iid)
        return "break"

    def _edit_material(self, code=None):
        if not self._finish_pending_edit():
            return
        s = self.current_set_obj()
        if s is None:
            return
        mats = s.get("materials") or {}
        code = code or self.current_mat
        if code not in mats:
            if not mats:
                self.set_status("当前脚本集暂无物料，请先点击「＋ 新增物料」。", "muted")
            return
        if code != self.current_mat:
            self.select_material(code)
        mat = mats[code]
        old_mode = mat.get("mode")
        dlg = AddMaterialDialog(
            self.root, self.fam, self.mono, mats, mat, code, edit_code=code,
        )
        self.root.wait_window(dlg)
        data = dlg.result
        if not data:
            return
        new_code, mode, _copy, clear_rows, _fetch = data
        pre_snap = self._snapshot_state()
        cleared = 0
        if clear_rows and mode != "fill" and mat.get("rows"):
            cleared = len(mat.get("rows") or [])
            mat["rows"] = []
        mat["mode"] = mode
        renamed = new_code != code
        if renamed:
            new_mats = {}
            for k, v in mats.items():
                new_mats[new_code if k == code else k] = mat if k == code else v
            s["materials"] = new_mats
            self.current_mat = new_code
            if self.last_mat_by_set.get(self.current_set) == code:
                self.last_mat_by_set[self.current_set] = new_code
        changes = []
        if renamed:
            changes.append(f"编码 {code} → {new_code}")
        if mode != old_mode:
            changes.append(f"模式 {MODE_LABELS.get(old_mode, str(old_mode))} → {MODE_LABELS[mode]}")
        if cleared:
            changes.append(f"清空 {cleared} 行规格")
        if not changes:
            self.set_status(f"未修改物料 {code}。", "info")
            return
        self._record_undo(f"修改物料 {code}", snapshot=pre_snap)
        self._mark_dirty()
        self._refresh_material_list()
        self._refresh_org_cards()
        self._refresh_detail()
        if mode == "fill" and not mat.get("rows"):
            self.set_status(
                f"已编辑物料：{'；'.join(changes)}；当前为正常填表，请添加行规格后再保存（尚未保存）。", "warn")
        else:
            self.set_status(f"已编辑物料：{'；'.join(changes)}（尚未保存）。", "info")

    def _delete_material(self):
        if not self._finish_pending_edit():
            return
        mat = self.current_mat_obj()
        if mat is None:
            return
        code = self.current_mat
        sname = self.current_set
        rows_n = len(mat.get("rows") or [])
        extra = f"\n该物料包含 {rows_n} 行规格，删除后需保存才会写入文件。" if rows_n else "\n删除后需保存才会写入文件。"
        if not messagebox.askyesno(
            "删除物料",
            f"确定从脚本集「{sname}」删除物料 {code}？{extra}\n删除后可按「撤销」（Ctrl+Z）恢复。",
            parent=self.root,
        ):
            return
        mats = self.current_set_obj()["materials"]
        try:
            pos = list(mats.keys()).index(code)
        except ValueError:
            pos = 0
        self._record_undo(f"删除物料 {code}")
        mats.pop(code, None)
        self.last_mat_by_set.pop(sname, None)
        remaining = self._filtered_codes()
        self.current_mat = remaining[0] if remaining else None
        if self.current_mat:
            self.last_mat_by_set[sname] = self.current_mat
        self._mark_dirty()
        self._refresh_material_list()
        self._refresh_org_cards()
        self._refresh_detail()
        self.set_status(
            f"已删除物料 {code}（尚未保存；可点「撤销」或按 Ctrl+Z 恢复）。", "info")
