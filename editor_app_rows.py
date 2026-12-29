# -*- coding: utf-8 -*-
"""规格编辑器主界面 mixin：_RowsMixin（从 editor_app.py 按职责拆出）。"""
import copy, math, re
from collections import Counter
import tkinter.messagebox as messagebox
import tkinter as tk
import tkinter.ttk as ttk
from editor_core import (
    ALL_MODES, BLUE, CONST_RE, DANGER,
    DEEP_BLUE, GREEN, GREEN_BG, INK,
    MODE_LABELS, NEUTRAL_BG, NEUTRAL_FG, RED_BG,
    SOFT_BG, TYPE_CHOICE_LABELS, TYPE_DISPLAY, TYPE_LABELS,
    WHITE, _is_int, _is_num, convert_row_type,
    fmt_num, parse_pasted_rows, parse_type_label,
)
from editor_dialogs import (
    BLUE, DANGER, GREEN, INK,
    MODE_LABELS, RED_BG, SOFT_BG, WHITE,
)
from editor_items_panel import (
    BLUE, DANGER, DEEP_BLUE, GREEN,
    INK, MODE_LABELS, SOFT_BG, _core,
)


class _RowsMixin:
    def _refresh_detail(self):
        self._cancel_edit()
        mat = self.current_mat_obj()
        if mat is None:
            self.detail_frame.pack_forget()
            self.empty_detail.pack(fill="both", expand=True)
            self._sync_items_context()
            return
        self.empty_detail.pack_forget()
        self.detail_frame.pack(fill="both", expand=True)
        mat_code = self.current_mat
        sname = self.current_set
        s = self.current_set_obj() or {}
        self.d_code.config(text=mat_code)
        orgs = self._current_orgs_for_set()
        src = s.get("source") or "-"
        if orgs:
            info_text = (f"脚本集「{sname}」· 来源 {src} · 由 {'、'.join(orgs)} 共用；"
                         "在此修改会同时作用于这些组织。")
        else:
            info_text = (f"脚本集「{sname}」· 来源 {src} · 暂未分配给库存组织"
                         "（可在「管理组织…」中映射）；在此修改物料规格。")
        self.d_info.config(text=info_text)
        self._syncing = True
        try:
            self.mode_var.set(MODE_LABELS.get(mat.get("mode"), ""))
        finally:
            self._syncing = False
        self._update_mode_badge()
        self._refresh_rows()
        self._sync_items_context()

    def _update_mode_badge(self):
        mat = self.current_mat_obj()
        if mat is None:
            return
        mode = mat.get("mode")
        if mode == "fill":
            text, fg, bg = "正常填表", GREEN, GREEN_BG
        elif mode == "submit_only":
            text, fg, bg = "纯提交 · 无测量项", DEEP_BLUE, SOFT_BG
        elif mode == "noop":
            text, fg, bg = "空操作 · 不填不提交", NEUTRAL_FG, NEUTRAL_BG
        else:
            text, fg, bg = str(mode), DANGER, RED_BG
        self.d_badge.config(text=text, fg=fg, bg=bg)

    def _sync_mode_widgets(self):
        mat = self.current_mat_obj()
        if mat is None:
            return
        self._syncing = True
        try:
            self.mode_var.set(MODE_LABELS.get(mat.get("mode"), ""))
        finally:
            self._syncing = False
        self._update_mode_badge()

    def _update_detail_summary(self):
        rows = self._current_rows()
        c = Counter(r.get("type") for r in rows)
        self.d_summary.config(text=f"{len(rows)} 行 · 数值 {c['num']} / NA {c['na']} / 固定值 {c['const']}")

    def _row_display(self, r):
        t = r.get("type")
        if t == "num":
            return (r.get("row", ""), "数值", fmt_num(r.get("lo")), fmt_num(r.get("hi")),
                    r.get("length", ""), "—", "—")
        if t == "na":
            return (r.get("row", ""), "NA", "—", "—", "—", "—", "✓")
        if t == "const":
            return (r.get("row", ""), "固定值", "—", "—", "—", r.get("value", ""),
                    "✓" if r.get("na") else "☐")
        return (r.get("row", ""), str(t), "", "", "", "", "")

    def _refresh_rows(self, select_index=None):
        self._cancel_edit()
        tree = self.row_tree
        mat = self.current_mat_obj()
        rows = self._current_rows() if mat is not None else []
        # 差分更新：已有行只更新值，多删少补，避免整表删除重建导致闪烁/失去滚动位置
        old_iids = list(tree.get_children())
        bad = self._range_bad_row_indexes(rows)
        for i, r in enumerate(rows):
            iid = str(i)
            vals = self._row_display(r)
            tags = ("range_bad", str(r.get("type"))) if i in bad else (str(r.get("type")),)
            if i < len(old_iids) and old_iids[i] == iid:
                if tuple(str(x) for x in vals) != tuple(tree.item(iid, "values") or ()) or tuple(tree.item(iid, "tags") or ()) != tags:
                    tree.item(iid, values=vals, tags=tags)
            else:
                tree.insert("", "end", iid=iid, values=vals, tags=tags)
        for iid in old_iids[len(rows):]:
            tree.delete(iid)
        if mat is None:
            self.row_empty_lbl.place_forget()
            self._update_detail_summary()
            return
        if rows:
            self.row_empty_lbl.place_forget()
            idx = 0 if select_index is None else select_index
            try:
                idx = int(idx)
            except (TypeError, ValueError):
                idx = 0
            idx = max(0, min(idx, len(rows) - 1))
            tree.selection_set(str(idx))
            tree.see(str(idx))
        else:
            mode = mat.get("mode")
            if mode == "fill":
                msg = "暂无行规格\n点击右上角「添加行」开始维护"
            elif mode == "submit_only":
                msg = "「纯提交」模式不使用行规格\n只填检验员 / 批次后提交"
            elif mode == "noop":
                msg = "「空操作」模式不填表、不提交\n不使用行规格"
            else:
                msg = ""
            self.row_empty_lbl.config(text=msg)
            self.row_empty_lbl.place(relx=0.5, rely=0.42, anchor="center")
            self.row_empty_lbl.lift()
        self._update_detail_summary()
        self._refresh_items_marks()

    def _range_bad_row_indexes(self, rows):
        """返回「可能填写的数值超出平台上下限」的行下标集合（按平台存档的 row 号对应）。"""
        if not self.current_mat or not rows:
            return set()
        key = self._items_key()
        if not key:
            return set()
        payload = self._items_lookup(key)
        items = (payload or {}).get("items") or []
        if not items:
            return set()
        items_by_row = {}
        for it in items:
            if isinstance(it, dict):
                try:
                    items_by_row[int(it.get("row"))] = it
                except (TypeError, ValueError):
                    continue
        bad = set()
        for i, r in enumerate(rows):
            if not isinstance(r, dict):
                continue
            try:
                no = int(r.get("row"))
            except (TypeError, ValueError):
                continue
            it = items_by_row.get(no)
            if it is not None and not _core.row_range_check(r, it)["ok"]:
                bad.add(i)
        return bad

    def _refresh_row_range_tags(self):
        """平台存档到达/切换后，只重刷行规格表的数值范围红字标记（不重建表格）。"""
        tree = getattr(self, "row_tree", None)
        if tree is None:
            return
        rows = self._current_rows() if self.current_mat_obj() is not None else []
        bad = self._range_bad_row_indexes(rows)
        for i, r in enumerate(rows):
            iid = str(i)
            if not tree.exists(iid):
                continue
            tags = ("range_bad", str(r.get("type"))) if i in bad else (str(r.get("type")),)
            if tuple(tree.item(iid, "tags") or ()) != tags:
                tree.item(iid, tags=tags)

    def _selected_row_index(self):
        sel = self.row_tree.selection()
        if not sel:
            return None
        try:
            idx = int(sel[0])
        except ValueError:
            return None
        rows = self._current_rows()
        if 0 <= idx < len(rows):
            return idx
        return None

    def _on_mode_change(self, _event=None):
        if self._syncing or not self.current_mat:
            return
        mat = self.current_mat_obj()
        if mat is None:
            return
        new_mode = next((m for m, lab in MODE_LABELS.items() if lab == self.mode_var.get()), None)
        old_mode = mat.get("mode")
        if not new_mode or new_mode == old_mode:
            return
        if new_mode != "fill" and mat.get("rows"):
            if not messagebox.askyesno(
                "切换模式",
                f"物料 {self.current_mat} 有 {len(mat['rows'])} 行规格。\n"
                f"切换为「{MODE_LABELS[new_mode]}」需要清空行规格（确定后仍可点「撤销」或 Ctrl+Z 恢复）。\n\n继续？",
                parent=self.root,
            ):
                self._sync_mode_widgets()
                return
        self._record_undo(f"切换模式为{MODE_LABELS[new_mode]}")
        if new_mode != "fill" and mat.get("rows"):
            mat["rows"] = []
            self._refresh_rows()
        mat["mode"] = new_mode
        self._mark_dirty()
        self._sync_mode_widgets()
        self._refresh_detail_keep_mode()
        self._refresh_material_row(self.current_mat)
        self._refresh_org_cards()
        if new_mode == "fill" and not mat.get("rows"):
            self.set_status(f"物料 {self.current_mat} 已切换为正常填表：请添加行规格后再保存。", "warn")
        else:
            self.set_status(f"物料 {self.current_mat} 模式已改为「{MODE_LABELS[new_mode]}」（尚未保存）。", "info")

    def _refresh_detail_keep_mode(self):
        # 模式切换后刷新行表与空状态，但保留当前行选择信息（行已被清空时自然无选择）
        self._refresh_rows()
        if self.search_var.get().strip() or self.mode_filter_var.get() != ALL_MODES:
            self._refresh_material_list()

    def _add_row(self):
        if not self._finish_pending_edit():
            return
        mat = self.current_mat_obj()
        if mat is None:
            return
        mode = mat.get("mode")
        if mode != "fill":
            if not messagebox.askyesno(
                "切换模式",
                f"当前模式为「{MODE_LABELS.get(mode, mode)}」，添加行规格需要切换为「正常填表」。\n继续？",
                parent=self.root,
            ):
                return
        self._record_undo("添加行规格")
        if mode != "fill":
            mat["mode"] = "fill"
            self._sync_mode_widgets()
        rows = mat.setdefault("rows", [])
        new_no = max([r.get("row", 0) for r in rows if isinstance(r, dict)], default=0) + 1
        row = {"row": new_no, "type": "num", "hi": 2.0, "lo": 1.0, "length": 4}
        rows.append(row)
        rows.sort(key=lambda r: r.get("row", 0) if isinstance(r, dict) else 0)
        self._mark_dirty()
        self._refresh_rows(select_index=rows.index(row))
        self._refresh_material_row(self.current_mat)
        self._refresh_org_cards()
        if self.search_var.get().strip() or self.mode_filter_var.get() != ALL_MODES:
            self._refresh_material_list()
        self.set_status(f"已添加第 {new_no} 行（数值，默认 1~2，4 位）；双击单元格修改数值范围。", "info")

    def _duplicate_row(self):
        if not self._finish_pending_edit():
            return
        mat = self.current_mat_obj()
        rows = self._current_rows()
        idx = self._selected_row_index()
        if mat is None or idx is None:
            self.set_status("请先在行表格中选中要复制的一行。", "warn")
            return
        src = rows[idx]
        self._record_undo("复制行规格")
        new = copy.deepcopy(src)
        new["row"] = max([r.get("row", 0) for r in rows if isinstance(r, dict)], default=0) + 1
        rows.append(new)
        rows.sort(key=lambda r: r.get("row", 0) if isinstance(r, dict) else 0)
        self._mark_dirty()
        self._refresh_rows(select_index=rows.index(new))
        self._refresh_material_row(self.current_mat)
        self._refresh_org_cards()
        if self.search_var.get().strip() or self.mode_filter_var.get() != ALL_MODES:
            self._refresh_material_list()
        self.set_status(f"已复制第 {src.get('row')} 行为第 {new['row']} 行（尚未保存）。", "info")

    def _delete_row(self):
        if not self._finish_pending_edit():
            return
        mat = self.current_mat_obj()
        rows = self._current_rows()
        idx = self._selected_row_index()
        if mat is None or idx is None:
            self.set_status("请先在行表格中选中要删除的一行。", "warn")
            return
        self._record_undo("删除行规格")
        removed = rows.pop(idx)
        self._mark_dirty()
        self._refresh_rows(select_index=min(idx, len(rows) - 1) if rows else None)
        self._refresh_material_row(self.current_mat)
        self._refresh_org_cards()
        if self.search_var.get().strip() or self.mode_filter_var.get() != ALL_MODES:
            self._refresh_material_list()
        self.set_status(
            f"已删除第 {removed.get('row')} 行（尚未保存；可点「撤销」或按 Ctrl+Z 恢复）。", "info")

    def _paste_rows_from_text(self, text):
        """把剪贴板文本解析为行规格追加到当前物料（校验并进入撤销栈）。返回 True 表示已处理。"""
        if not self._finish_pending_edit():
            return True
        mat = self.current_mat_obj()
        if mat is None:
            self.set_status("请先在物料列表中选中一个物料，再粘贴行规格。", "warn")
            return True
        existing = mat.get("rows") or []
        parsed, skipped = parse_pasted_rows(text, existing)
        if not parsed:
            self.set_status(
                "剪贴板中没有可识别的行规格：可粘贴行表格复制的行，或 Excel 两/三列（下限 上限 [位数]）或 NA。",
                "warn",
            )
            return True
        mode = mat.get("mode")
        if mode != "fill":
            if not messagebox.askyesno(
                "切换模式",
                f"当前模式为「{MODE_LABELS.get(mode, mode)}」，粘贴行规格需要切换为「正常填表」。\n继续？",
                parent=self.root,
            ):
                return True
        pre_data = copy.deepcopy(self.data)
        pre_ctx = (self.current_org, self.current_set, self.current_mat)
        self._record_undo(f"粘贴 {len(parsed)} 行规格", snapshot_data=pre_data,
                          org=pre_ctx[0], set_name=pre_ctx[1], mat=pre_ctx[2])
        if mode != "fill":
            mat["mode"] = "fill"
            self._sync_mode_widgets()
        rows = mat.setdefault("rows", [])
        rows.extend(parsed)
        rows.sort(key=lambda r: r.get("row", 0) if isinstance(r, dict) else 0)
        self._mark_dirty()
        first_idx = next((i for i, r in enumerate(rows) if any(r is p for p in parsed)), 0)
        self._refresh_rows(select_index=first_idx)
        self._refresh_material_row(self.current_mat)
        self._refresh_org_cards()
        if self.search_var.get().strip() or self.mode_filter_var.get() != ALL_MODES:
            self._refresh_material_list()
        tail = f"，跳过无法识别/校验失败的 {skipped} 行" if skipped else ""
        self.set_status(
            f"已粘贴追加 {len(parsed)} 行规格（新行号 {parsed[0]['row']}~{parsed[-1]['row']}{tail}；尚未保存；Ctrl+Z 可撤销）。",
            "success",
        )
        return True

    def _apply_cell_edit(self, row, key, text):
        mat = self.current_mat_obj()
        if mat is None:
            return False, "未选中物料", None
        rows = mat.get("rows") or []
        text = "" if text is None else str(text).strip()
        if key == "row":
            if not re.fullmatch(r"\d+", text):
                return False, "行号必须为正整数", None
            n = int(text)
            if not (1 <= n <= 9999):
                return False, "行号需在 1–9999 之间", None
            if any(r is not row and r.get("row") == n for r in rows):
                return False, f"行号 {n} 已被本物料其他行使用", None
            if row.get("row") == n:
                return True, "", ""
            row["row"] = n
            rows.sort(key=lambda r: r.get("row", 0) if isinstance(r, dict) else 0)
            return True, "", f"已把行号改为 {n}"
        if key == "type":
            new_t = parse_type_label(text)
            if not new_t:
                return False, "未知的行类型", None
            old_t = row.get("type")
            if old_t == new_t:
                return True, "", ""
            convert_row_type(row, new_t)
            hints = {"num": "默认 1~2、4 位", "na": "固定选 NA", "const": "默认 500"}
            return True, "", f"第 {row.get('row')} 行类型已由 {TYPE_LABELS.get(old_t, old_t)} 改为 {TYPE_LABELS[new_t]}（{hints[new_t]}）"
        if key in ("lo", "hi"):
            if row.get("type") != "num":
                return False, "只有「数值」类型的行才有下限 / 上限", None
            try:
                v = float(text)
            except ValueError:
                return False, "请输入数字（例如 6.08）", None
            if not math.isfinite(v):
                return False, "请输入有效数字", None
            cur_lo = v if key == "lo" else row.get("lo")
            cur_hi = v if key == "hi" else row.get("hi")
            if _is_num(cur_lo) and _is_num(cur_hi) and not cur_lo < cur_hi:
                return False, f"下限需小于上限（当前 {fmt_num(cur_lo)} ≥ {fmt_num(cur_hi)}），未修改", None
            ln = row.get("length")
            if key == "hi" and _is_int(ln):
                need = len(str(abs(int(v))))
                if need > ln:
                    return False, f"上限 {fmt_num(v)} 整数位数为 {need}，超过当前位数 {ln}，请先把「位数」调大", None
            row[key] = v
            name = "下限" if key == "lo" else "上限"
            return True, "", f"已修改第 {row.get('row')} 行{name}为 {fmt_num(v)}"
        if key == "length":
            if row.get("type") != "num":
                return False, "只有「数值」类型的行才有位数", None
            if not re.fullmatch(r"\d+", text):
                return False, "位数必须为正整数（1–12）", None
            n = int(text)
            if not (1 <= n <= 12):
                return False, "位数需在 1–12 之间", None
            hi = row.get("hi")
            if _is_num(hi):
                need = len(str(abs(int(hi))))
                if n < need:
                    return False, f"位数 {n} 不足：上限 {fmt_num(hi)} 至少需要 {need} 位", None
            row["length"] = n
            return True, "", f"已修改第 {row.get('row')} 行位数为 {n}"
        if key == "value":
            if row.get("type") != "const":
                return False, "只有「固定值」类型的行才有固定值", None
            if not CONST_RE.match(text) or len(text) > 12:
                return False, "固定值需为非负数字（如 500 / 550，最长 12 位）", None
            row["value"] = text
            return True, "", f"已修改第 {row.get('row')} 行固定值为 {text}"
        return False, "该单元格不可编辑", None

    def _cancel_edit(self):
        ed = self._edit
        if not ed:
            return
        self._edit = None
        ed["closing"] = True
        try:
            ed["widget"].destroy()
        except Exception:
            pass

    def _try_commit(self, keep_on_error=False):
        """提交当前单元格编辑。返回 True 表示已提交或编辑框已关闭；返回 False 仅当输入非法且
        keep_on_error=True（编辑框保留原输入并重新聚焦，调用方应中止后续切换动作）。"""
        ed = self._edit
        if not ed or ed.get("closing"):
            return True
        w = ed["widget"]
        try:
            text = w.get()
        except Exception:
            self._cancel_edit()
            return True
        cur_rows = self._current_rows()
        target_row = ed["row"]
        try:
            idx_before = cur_rows.index(target_row)
        except ValueError:
            idx_before = -1
        before = copy.deepcopy(target_row)
        old_no = target_row.get("row")
        pre_snap = self._snapshot_state()   # 修改前完整快照，仅当值真的变化时才入撤销栈
        ok, err, msg = self._apply_cell_edit(ed["row"], ed["key"], text)
        if not ok:
            try:
                self.root.bell()
            except Exception:
                pass
            self.set_status(err or "输入无效", "error")
            if keep_on_error:
                try:
                    w.focus_set()
                    w.select_range(0, "end")
                except Exception:
                    pass
                return False
        self._edit = None
        ed["closing"] = True
        try:
            w.destroy()
        except Exception:
            pass
        if not ok:
            self.set_status("已放弃无效输入（原值未改动）。", "muted")
            return True
        row = ed["row"]
        rows = self._current_rows()
        try:
            idx = rows.index(row)
        except ValueError:
            idx = 0
        if idx_before >= 0 and before != row:
            self._record_undo("修改单元格", snapshot=pre_snap)
        self._mark_dirty()
        self._refresh_rows(select_index=idx)
        self._refresh_material_row(self.current_mat)
        self._refresh_org_cards()
        if self.search_var.get().strip() or self.mode_filter_var.get() != ALL_MODES:
            self._refresh_material_list()
        if msg:
            kind = "warn" if msg.startswith("注意") else "info"
            self.set_status(msg, kind)
        else:
            self.set_status("已修改（尚未保存）。", "info")
        return True

    def _open_cell_editor(self, row, key, bbox):
        t = row.get("type")
        if key == "row":
            init = fmt_num(row.get("row", ""))
        elif key == "type":
            init = TYPE_DISPLAY.get(t, "")
        elif key in ("lo", "hi"):
            init = fmt_num(row.get(key))
        elif key == "length":
            init = str(row.get("length", ""))
        elif key == "value":
            init = str(row.get("value", ""))
        else:
            return
        host = self.row_host
        x = self.row_tree.winfo_x() + bbox[0]
        y = self.row_tree.winfo_y() + bbox[1]
        width = max(bbox[2], 62)
        height = bbox[3]
        if key == "type":
            w = ttk.Combobox(host, values=TYPE_CHOICE_LABELS, state="readonly",
                             font=(self.fam, 9), style="Spec.TCombobox")
            w.set(init)
        else:
            w = tk.Entry(
                host, font=(self.fam, 9), bg=WHITE, fg=INK, relief="flat", bd=0,
                highlightthickness=1, highlightbackground=BLUE, highlightcolor=BLUE,
                insertbackground=INK, justify="center" if key in ("row", "length") else "right",
            )
            w.insert(0, init)
            w.select_range(0, "end")
            w.icursor("end")
        w.place(x=x, y=y, width=width, height=height)
        self._edit = {"widget": w, "row": row, "key": key, "closing": False}
        w.focus_set()
        w.bind("<Return>", lambda e: self._try_commit(keep_on_error=True))
        w.bind("<KP_Enter>", lambda e: self._try_commit(keep_on_error=True))
        w.bind("<Escape>", lambda e: self._cancel_edit())
        # 失焦时提交；输入非法则放弃无效输入（不再把焦点抢回编辑框），Enter 才强制校验并保留编辑
        if key == "type":
            # 点击下拉箭头会先触发 FocusOut（此时下拉列表还没展开），立即提交会把 combobox 销毁、列表打不开；
            # 改为延迟检查：下拉列表已展开或焦点回到 combobox 时不提交。
            w.bind("<FocusOut>", lambda e: self._on_combo_focus_out(w))
            w.bind("<<ComboboxSelected>>", lambda e: self._try_commit(keep_on_error=True))
            self.root.after_idle(lambda: self._post_combo(w))
        else:
            w.bind("<FocusOut>", lambda e: self._try_commit(keep_on_error=False))

    def _on_combo_focus_out(self, w):
        """combobox 失焦时延迟提交：点击下拉箭头会先触发 FocusOut（此时下拉列表还没展开），
        立即提交会把 combobox 销毁、列表打不开；延迟后若下拉列表已展开或焦点回到 combobox 则不提交。"""
        def check():
            ed = self._edit
            if not ed or ed.get("widget") is not w or ed.get("closing"):
                return
            try:
                pd = w.tk.call("ttk::combobox::PopdownWindow", str(w))
                if w.tk.call("winfo", "ismapped", pd):
                    return
            except Exception:
                pass
            try:
                fg = self.root.focus_get()
            except Exception:
                fg = None
            if fg is w:
                return
            try:
                pd = w.tk.call("ttk::combobox::PopdownWindow", str(w))
                if fg is not None and str(fg).startswith(str(pd)):
                    return
            except Exception:
                pass
            self._try_commit(keep_on_error=False)
        try:
            self.root.after(150, check)
        except Exception:
            pass

    def _post_combo(self, w):
        """双击「类型」单元格后自动展开下拉列表，省去再点一次箭头。"""
        try:
            if w.winfo_exists() and self._edit and self._edit.get("widget") is w:
                w.tk.call("ttk::combobox::Post", str(w))
        except Exception:
            pass

    def _row_col_key(self, col):
        """把 Treeview 的显示列号（#1、#2…）反查为列 key，避免增删/调整列序后硬编码错位。"""
        try:
            idx = int(str(col).lstrip("#")) - 1
            cols = self.row_tree["columns"]
            return cols[idx] if 0 <= idx < len(cols) else None
        except Exception:
            return None

    def _on_row_select(self, _event=None):
        """行规格选中行变化时，反向定位最右栏平台计量校验项目的同号行。"""
        panel = self.items_panel
        if panel is None:
            return
        idx = self._selected_row_index()
        if idx is None:
            return
        rows = self._current_rows()
        if not (0 <= idx < len(rows)):
            return
        row_no = rows[idx].get("row")
        if row_no is not None:
            panel.select_platform_row(row_no)

    def _on_row_click(self, event):
        region = self.row_tree.identify_region(event.x, event.y)
        if region != "cell":
            return None
        col = self.row_tree.identify_column(event.x)
        if self._row_col_key(col) != "na":
            return None
        if self._edit and not self._try_commit(keep_on_error=True):
            return "break"
        iid = self.row_tree.identify_row(event.y)
        if not iid:
            return "break"
        rows = self._current_rows()
        try:
            idx = int(iid)
            row = rows[idx]
        except (ValueError, IndexError):
            return "break"
        t = row.get("type")
        if t != "const":
            if t == "na":
                self.set_status("NA 行的 NA 下拉为固定规则，无需额外设置。", "muted")
            else:
                self.set_status("「数值」行不使用 NA 标记。", "muted")
            return "break"
        before = copy.deepcopy(row)
        self._record_undo("切换 NA 标记")
        if row.get("na"):
            row.pop("na", None)
        else:
            row["na"] = True
        self._mark_dirty()
        self._refresh_rows(select_index=idx)
        self._refresh_material_row(self.current_mat)
        self._refresh_org_cards()
        self.set_status(f"第 {row.get('row')} 行「NA 标记」已设为 {'是' if row.get('na') else '否'}（尚未保存）。", "info")
        return "break"

    def _on_row_dblclick(self, event):
        if self._edit and not self._try_commit(keep_on_error=True):
            return
        if self._selected_row_index() is None:
            return
        region = self.row_tree.identify_region(event.x, event.y)
        if region != "cell":
            return
        col = self.row_tree.identify_column(event.x)
        key = self._row_col_key(col)
        if not key or key == "na":
            return
        iid = self.row_tree.identify_row(event.y)
        if not iid:
            return
        rows = self._current_rows()
        try:
            idx = int(iid)
            row = rows[idx]
        except (ValueError, IndexError):
            return
        t = row.get("type")
        if key in ("lo", "hi", "length") and t != "num":
            self.set_status("该列仅适用于「数值」类型的行；双击「类型」可切换类型。", "muted")
            return
        if key == "value" and t != "const":
            self.set_status("该列仅适用于「固定值」类型的行；双击「类型」可切换类型。", "muted")
            return
        bbox = self.row_tree.bbox(iid, col)
        if not bbox:
            return
        self._open_cell_editor(row, key, bbox)
