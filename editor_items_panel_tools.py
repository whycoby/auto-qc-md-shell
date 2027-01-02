# -*- coding: utf-8 -*-
"""规格编辑器右栏模块：_ItemsToolsMixin（从 editor_items_panel.py 按职责拆出）。导出、生成行规格与行数核对"""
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


class _ItemsToolsMixin:

    def generate_rows_clicked(self):
        """按当前物料平台计量校验项目的顺序，一键生成/覆盖左侧行规格（行号对应平台序号）。"""
        app = self.app
        mat = app.current_mat_obj()
        key = self.key()
        if mat is None or not key or not app.current_mat:
            app.set_status("请先在左侧选择物料，再点「生成行规格」。", "warn")
            return
        payload = self.lookup(key)
        if not isinstance(payload, dict) or not payload.get("ok"):
            app.set_status(
                "当前正在拉取平台项目，请等待拉取完成后再生成行规格。"
                if self.busy else
                "当前没有可用的平台计量校验项目：请先在右栏点「刷新」完成拉取，再点「生成行规格」。",
                "warn",
            )
            return
        items = payload.get("items") or []
        if not isinstance(items, list) or not items:
            note = str(payload.get("note") or "平台未返回计量检验项目")
            app.set_status(f"当前物料平台无计量检验项目（{note}），无法生成行规格。", "warn")
            return
        rows = rows_from_platform_items(items)
        if not rows:
            app.set_status("平台项目无法转换为行规格（没有有效项目），请核对平台数据后重试。", "warn")
            return
        old_mode = mat.get("mode")
        existing = mat.get("rows") or []
        confirm_lines = []
        if old_mode != "fill":
            confirm_lines.append(
                f"当前物料模式为「{MODE_LABELS.get(old_mode, str(old_mode))}」，生成行规格会切换为「{MODE_LABELS['fill']}」。")
        if existing:
            confirm_lines.append(f"当前物料已有 {len(existing)} 行规格，将按平台顺序覆盖为 {len(rows)} 行。")
        if confirm_lines:
            confirm_lines.append("生成后尚未保存，可用「撤销」恢复。确定继续？")
            if not messagebox.askyesno("生成行规格", "\n\n".join(confirm_lines), parent=self.root):
                return
        app._record_undo("按平台生成行规格")
        changed_mode = old_mode != "fill"
        if changed_mode:
            mat["mode"] = "fill"
        mat["rows"] = rows
        app._mark_dirty()
        if changed_mode:
            app._sync_mode_widgets()
        app._refresh_rows()
        app._refresh_material_row(app.current_mat)
        app._refresh_org_cards()
        c = Counter(r.get("type") for r in rows)
        from_db = self.from_src.get(key) == "db"
        src_label = "本地存档" if from_db else "平台"
        extra = []
        if changed_mode:
            extra.append(f"已切换模式为「{MODE_LABELS['fill']}」")
        if existing:
            extra.append(f"已覆盖原有 {len(existing)} 行")
        extra_text = ("；" + "，".join(extra)) if extra else ""
        tail = "；数据来自本地存档 platform_items.json，需要最新项时点右上角「刷新」重新拉取" if from_db else ""
        app.set_status(
            f"已按平台顺序为物料 {app.current_mat} 生成 {len(rows)} 行行规格"
            f"（数值 {c['num']} / NA {c['na']}；行号对应平台序号）{extra_text}："
            f"数据来自{src_label}，尚未保存，请逐行核对后保存{tail}。",
            "warn",
        )

    def export_clicked(self):
        """导出当前物料已拉取的平台计量校验项目为 Excel（按网页表头列顺序与项目顺序排版）。"""
        key = self.key()
        payload = self.lookup(key) if key else None
        if not key or not isinstance(payload, dict) or not payload.get("ok"):
            self.app.set_status("当前没有可导出的平台计量校验项目：请先选择物料并完成拉取（可点右上角「刷新」）。", "warn")
            return
        items = payload.get("items") or []
        if not items:
            self.app.set_status("当前物料平台无计量检验项目（仅计数/外观类），无法导出 Excel。", "warn")
            return
        org_code = str(payload.get("org") or key[0] or "")
        org_name = next((n for c, n in self.orgs if c == org_code), "")
        org_label = f"{org_code} {org_name}".strip()
        item_code = str(payload.get("item") or key[1] or "")
        safe = lambda s: re.sub(r'[\\/:*?"<>|]+', "_", str(s or "").strip()) or "未命名"
        default_name = f"{safe(org_code)}_{safe(item_code)}_平台计量校验项目.xlsx"
        try:
            initial_dir = str(self.app.path.parent)
        except Exception:
            initial_dir = ""
        filename = filedialog.asksaveasfilename(
            parent=self.root, title="导出平台计量校验项目为 Excel", defaultextension=".xlsx",
            initialdir=initial_dir or None, initialfile=default_name,
            filetypes=[("Excel 工作簿", "*.xlsx")],
        )
        if not filename:
            return
        try:
            n = export_platform_items_xlsx(filename, payload, org_label=org_label)
        except (OSError, ValueError) as exc:
            messagebox.showerror(
                "导出失败",
                f"写入 Excel 文件失败：\n{filename}\n\n{type(exc).__name__}: {exc}\n"
                "如文件正被 Excel/WPS 打开，请先关闭后重试。",
                parent=self.root,
            )
            self.app.set_status(f"导出 Excel 失败：{exc}", "error")
            return
        out_path = Path(filename)
        if out_path.suffix.lower() != ".xlsx":
            out_path = out_path.with_name(out_path.name + ".xlsx")
        self.app.set_status(
            f"已导出平台计量校验项目 Excel：{out_path.name}（{n} 项，格式与顺序同平台网页表格）", "success")

    def current_set_materials(self):
        """当前脚本集的物料字典（保持配置中的顺序）；无脚本集返回 {}。"""
        app = self.app
        if not app.current_set:
            return {}
        return ((app.data.get("sets") or {}).get(app.current_set) or {}).get("materials") or {}

    def batch_export_entries(self):
        """收集当前脚本集、当前拉取组织下全部已拉取且有计量项目的物料，供批量导出。
        返回 (entries, skipped_codes)；entries 按当前脚本集物料顺序排列。"""
        app = self.app
        if not app.current_set or not self.org:
            return [], []
        mats = self.current_set_materials()
        org_code = self.org
        org_name = next((n for c, n in self.orgs if c == org_code), "")
        org_label = f"{org_code} {org_name}".strip()
        entries = []
        skipped = []
        for code in mats:
            payload = self.lookup((org_code, code))
            if (isinstance(payload, dict) and payload.get("ok")
                    and isinstance(payload.get("items"), list) and payload.get("items")):
                p_org = str(payload.get("org") or org_code).strip() or org_code
                p_name = next((n for c, n in (getattr(self, "orgs", None) or []) if c == p_org), "")
                entries.append({
                    "payload": payload,
                    "org_label": f"{p_org} {p_name}".strip(),
                    "sheet_name": str(code),
                })
            else:
                skipped.append(str(code))
        return entries, skipped

    def export_all_clicked(self):
        """把当前脚本集/组织下全部已拉取物料的平台计量校验项目导出到同一 Excel 工作簿。"""
        entries, skipped = self.batch_export_entries()
        if not entries:
            self.app.set_status(
                "当前脚本集在该组织下没有可批量导出的平台计量项目：请先点「拉取未存档」"
                "或逐个物料拉取（也可点「刷新过期」/「刷新」）。",
                "warn",
            )
            return
        app = self.app
        org_code = self.org or "组织"
        safe = lambda s: re.sub(r'[\\/:*?"<>|]+', "_", str(s or "").strip()) or "未命名"
        default_name = f"{safe(org_code)}_{safe(app.current_set)}_平台计量校验项目.xlsx"
        try:
            initial_dir = str(app.path.parent)
        except Exception:
            initial_dir = ""
        filename = filedialog.asksaveasfilename(
            parent=self.root, title="批量导出平台计量校验项目为 Excel", defaultextension=".xlsx",
            initialdir=initial_dir or None, initialfile=default_name,
            filetypes=[("Excel 工作簿", "*.xlsx")],
        )
        if not filename:
            return
        try:
            n_sheets, n_rows = export_platform_items_batch_xlsx(filename, entries)
        except (OSError, ValueError) as exc:
            messagebox.showerror(
                "导出失败",
                f"写入 Excel 文件失败：\n{filename}\n\n{type(exc).__name__}: {exc}\n"
                "如文件正被 Excel/WPS 打开，请先关闭后重试。",
                parent=self.root,
            )
            app.set_status(f"批量导出 Excel 失败：{exc}", "error")
            return
        out_path = Path(filename)
        if out_path.suffix.lower() != ".xlsx":
            out_path = out_path.with_name(out_path.name + ".xlsx")
        tail = f"；跳过未拉取/无项目的物料 {len(skipped)} 个" if skipped else ""
        app.set_status(
            f"已批量导出平台计量校验项目 Excel：{out_path.name}（{n_sheets} 个物料工作表，共 {n_rows} 项{tail}）",
            "success",
        )

    def row_count_check_clicked(self):
        """「行数核对」：扫描当前脚本集全部物料，对比行规格数量与平台存档计量检验项目数量；
        有不一致时弹出清单，可选择「按平台全覆盖重建」或「仅按差异修订（补/删差异行）」。"""
        from tkinter import messagebox
        app = self.app
        mats = self.current_set_materials() or {}
        if not mats:
            app.set_status("当前脚本集没有物料可核对。", "warn")
            return
        orgs_chain = self.org_search_chain(self.org or app.current_org) or [self.org or app.current_org]
        checked, unknown, mismatch = 0, 0, []
        n_count_bad = n_range_bad = 0
        for code in mats:
            payload = None
            for o in orgs_chain:
                if not o:
                    continue
                payload = self.lookup((o, code))
                if payload is not None:
                    break
            if payload is None:
                unknown += 1
                continue
            checked += 1
            rows = ((mats.get(code) or {}).get("rows")) or []
            chk = _core.row_count_check(rows, payload)
            rchk = _core.range_check_rows(rows, payload.get("items") or [])
            count_bad = chk["status"] == "mismatch"
            range_bad = not rchk["ok"]
            if count_bad:
                n_count_bad += 1
            if range_bad:
                n_range_bad += 1
            if count_bad or range_bad:
                mismatch.append({"code": str(code), "chk": chk, "range_chk": rchk, "payload": payload})
        tail_unknown = f"；{unknown} 个物料尚无平台存档未核对" if unknown else ""
        if not mismatch:
            msg = (f"行数核对完成：已核对 {checked} 个物料，行规格数量与平台存档一致，"
                   f"数值范围均在平台上下限内{tail_unknown}。")
            app.set_status(msg, "success")
            try:
                messagebox.showinfo("行数核对", msg, parent=self.root)
            except Exception:
                pass
            return
        app.set_status(
            f"⚠ 行数核对：{n_count_bad} 个物料行数不一致、{n_range_bad} 个物料数值范围与平台不符（已核对 {checked} 个{tail_unknown}）",
            "warn")
        self._open_row_check_dialog(mismatch, checked, unknown, mats)

    def _apply_row_revision(self, mismatch, mode):
        """应用修订：mode='full' 按平台全覆盖重建；mode='diff' 仅补/删差异行，并把越界数值行收拢到平台上下限内；
        mode='align' 按运行时填表规则对齐：平台新增的行补 NA 行、平台已删的 NA 行删除、平台删掉了规格中的测量/固定值行则跳过（规格过期）。
        返回 (changed_materials, added_rows, removed_rows, skipped, fixed_range_rows, stale_items)。"""
        app = self.app
        changed = added_n = removed_n = skipped = fixed_n = 0
        stale = []
        plan = []
        set_mats = self.current_set_materials()
        for ent in mismatch:
            code, payload = ent["code"], ent["payload"]
            mat = set_mats.get(code)
            if not isinstance(mat, dict):
                skipped += 1
                continue
            items = payload.get("items") or []
            if not isinstance(items, list) or not items:
                skipped += 1
                continue
            old_rows = mat.get("rows") or []
            before_issues = len(_core.range_check_rows(old_rows, items)["issues"])
            if mode == "align":
                res = _core.align_rows_to_platform(old_rows, items)
                if not res["ok"]:
                    stale.append((code, res["stale"]))
                    continue
                new_rows, added, removed = res["rows"], res["added"], res["removed"]
            elif mode == "full":
                new_rows = rows_from_platform_items(items)
                added = []
                removed = []
            else:
                new_rows, added, removed = _core.revise_rows_by_diff(old_rows, items, fix_range=True)
            after_issues = len(_core.range_check_rows(new_rows, items)["issues"])
            fixed_rows = max(0, before_issues - after_issues)
            plan.append((code, mat, new_rows, added, removed, fixed_rows))
        if not plan:
            return 0, 0, 0, skipped, 0, stale
        app._record_undo("行数核对：按平台修订行规格" if mode == "full" else
                         ("行数核对：按 NA 对齐行规格" if mode == "align" else "行数核对：仅修订差异行"))
        changed_materials = []
        for code, mat, new_rows, added, removed, fixed_rows in plan:
            old_rows = mat.get("rows") or []
            if new_rows == old_rows and (mode != "full" or not added and not removed):
                continue
            mat["rows"] = new_rows
            if new_rows and mat.get("mode") in (None, "submit_only", "noop"):
                # 按平台生成了测量行规格：与「生成行规格」一致切回正常填表
                mat["mode"] = "fill"
            changed += 1
            added_n += len(added)
            removed_n += len(removed)
            fixed_n += fixed_rows
            changed_materials.append(code)
        if changed:
            app._mark_dirty()
            if mode == "full":
                pass
            app._refresh_material_list()
            if app.current_mat:
                app._refresh_detail()
                app._refresh_rows()
            app._refresh_org_cards()
            try:
                if getattr(app, "items_panel", None) is not None:
                    app.items_panel.render()
            except Exception:
                pass
        return changed, added_n, removed_n, skipped, fixed_n, stale

    def _open_row_check_dialog(self, mismatch, checked, unknown, mats):
        """弹出「行数核对」结果窗口：列出需关注的物料，只对清单中选中的物料执行「全覆盖重建」或「仅修订差异行」。"""
        import tkinter as tk
        from tkinter import ttk, messagebox
        app = self.app
        top = tk.Toplevel(self.root)
        top.title("行数核对 · 与平台不一致的物料")
        top.configure(bg="#FFFFFF")
        try:
            top.transient(self.root)
            top.grab_set()
        except Exception:
            pass
        body = tk.Frame(top, bg="#FFFFFF")
        body.pack(fill="both", expand=True, padx=14, pady=10)
        tail_unknown = f"，{unknown} 个无平台存档未核对" if unknown else ""

        def _head_text(remain):
            n_count_bad = sum(1 for e in remain if (e.get("chk") or {}).get("status") == "mismatch")
            n_range_bad = sum(1 for e in remain if not (e.get("range_chk") or {}).get("ok", True))
            return (f"核对结果：{len(remain)} 个物料需关注（行数不一致 {n_count_bad} 个 · 数值范围与平台不符 "
                    f"{n_range_bad} 个；已核对 {checked} 个{tail_unknown}）")

        head_lbl = tk.Label(body, text=_head_text(mismatch), bg="#FFFFFF", fg="#B91C1C",
                            font=(self.fam, 12, "bold"), anchor="w", wraplength=560, justify="left")
        head_lbl.pack(fill="x")
        tk.Label(body, text="先在清单里选中要修订的物料（单选）；不选时默认修订左侧当前物料。修改会立即写入编辑器"
                            "（尚未保存，可撤销 / 保存生效）：\n"
                            "  · 按平台全覆盖重建：按平台项目顺序覆盖所选物料的行规格（模式切回「正常填表」）；\n"
                            "  · 仅修订差异行：保留已配好的行，只补平台新增的行 / 删已不存在的行，并把超出平台上下限的数值行收拢回平台范围（不动其它行）；\n"
                            "  · 按 NA 对齐（运行时规则）：平台新增的行补 NA 行；平台已删的 NA 行直接删除；若平台删掉了规格中的测量值/固定值行则判「规格过期」不改动（与正式运行填表时的对齐规则一致）。",
                 bg="#FFFFFF", fg="#6B7280", font=(self.fam, 10), anchor="w", justify="left", wraplength=560).pack(
            fill="x", pady=(2, 6))
        cols = ("code", "spec", "plat", "diff", "mode")
        tree = ttk.Treeview(body, columns=cols, show="headings",
                            height=max(3, min(10, len(mismatch))), selectmode="browse")
        for c, t, w in (("code", "物料编码", 170), ("spec", "规格行数", 70), ("plat", "平台行数", 70),
                        ("diff", "差异 / 范围问题", 200), ("mode", "当前模式", 110)):
            tree.heading(c, text=t)
            tree.column(c, width=w, anchor="w" if c in ("code", "mode") else "center")
        mid = tk.Frame(body, bg="#FFFFFF")
        mid.pack(fill="both", expand=True)
        sb = ttk.Scrollbar(mid, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=sb.set)
        tree.pack(in_=mid, side="left", fill="both", expand=True)
        sb.pack(in_=mid, side="right", fill="y")
        for ent in mismatch:
            chk = ent["chk"]
            rchk = ent.get("range_chk") or {"ok": True, "issues": []}
            m = mats.get(ent["code"]) or {}
            parts = []
            diff_v = chk.get("diff") or 0
            if chk.get("status") == "mismatch":
                parts.append(f"行数多 {diff_v} 行" if diff_v > 0 else f"行数少 {abs(diff_v)} 行")
            if not rchk.get("ok", True):
                parts.append(f"范围⚠ {len(rchk['issues'])} 行")
                if rchk.get("issues"):
                    parts.append("（" + str(rchk["issues"][0])[:40] + "）")
            diff_txt = "；".join(parts) if parts else "—"
            tree.insert("", "end", iid=str(ent["code"]),
                        values=(ent["code"], chk.get("spec"), chk.get("platform"), diff_txt,
                                MODE_LABELS.get(m.get("mode"), str(m.get("mode") or ""))))

        def _remaining():
            return [e for e in mismatch if tree.exists(str(e["code"]))]

        def _do(mode):
            sel = [iid for iid in tree.selection() if tree.exists(iid)]
            if not sel:
                cur = str(getattr(app, "current_mat", "") or "")
                if cur and tree.exists(cur):
                    sel = [cur]
                else:
                    messagebox.showwarning(
                        "行数核对",
                        f"当前物料（{cur or '未选择'}）不在清单中，请先在清单里选中要修订的物料，再点下面的按钮。",
                        parent=top)
                    app.set_status("行数核对：当前物料不在清单中，请先在清单里选中要修订的物料。", "info")
                    return
            targets = [e for e in mismatch if str(e["code"]) in set(sel)]
            if mode == "full":
                if not messagebox.askyesno(
                        "按平台全覆盖重建",
                        f"将把所选 {len(targets)} 个物料的行规格按平台项目顺序覆盖（原有行规格被替换，可撤销）。\n\n继续？",
                        parent=top):
                    return
            n, added_n, removed_n, skipped, fixed_n, stale = self._apply_row_revision(targets, mode)
            if mode == "align":
                parts = [f"补 NA {added_n} 行", f"删多余 NA {removed_n} 行"]
            else:
                parts = [f"补 {added_n} 行", f"删 {removed_n} 行"]
            if fixed_n:
                parts.append(f"修正越界数值 {fixed_n} 行")
            if skipped:
                parts.append(f"跳过 {skipped} 个无平台项目的物料")
            if stale:
                parts.append(f"规格过期 {len(stale)} 个（平台少了测量/固定值行，未改动）")
            tail = "（" + "，".join(parts) + "）"
            label = "按平台全覆盖重建" if mode == "full" else ("按 NA 对齐" if mode == "align" else "仅修订差异行")
            if n:
                for iid in sel:
                    if tree.exists(iid):
                        tree.delete(iid)
                remain = _remaining()
                head_lbl.config(text=_head_text(remain))
                msg = f"已完成「{label}」：修改 {n} 个所选物料{tail}，尚未保存；请核对后点「保存」，可撤销。"
                app.set_status(msg, "warn")
                try:
                    messagebox.showinfo("行数核对", msg, parent=top)
                except Exception:
                    pass
                if not remain:
                    try:
                        top.destroy()
                    except Exception:
                        pass
            else:
                if stale:
                    msg = (f"所选物料「{label}」未改动：{len(stale)} 个物料规格过期"
                           f"（平台已删掉规格中的测量值/固定值行），请人工核对后改用「按平台全覆盖重建」或「仅修订差异行」。")
                    app.set_status(msg, "warn")
                else:
                    msg = f"所选物料「{label}」未产生修改：行规格已经与平台一致或无法生成。"
                    app.set_status(msg, "info")
                try:
                    messagebox.showinfo("行数核对", msg, parent=top)
                except Exception:
                    pass

        btns = tk.Frame(body, bg="#FFFFFF")
        btns.pack(side="bottom", fill="x", pady=(8, 0))
        tk.Button(btns, text="按平台全覆盖重建", command=lambda: _do("full"), bg="#B91C1C", fg="#FFFFFF",
                  relief="flat", bd=0, padx=12, pady=5, font=(self.fam, 11, "bold"), cursor="hand2").pack(side="left")
        tk.Button(btns, text="仅修订差异行（补/删）", command=lambda: _do("diff"), bg="#1D4ED8", fg="#FFFFFF",
                  relief="flat", bd=0, padx=12, pady=5, font=(self.fam, 11, "bold"), cursor="hand2").pack(side="left", padx=(8, 0))
        tk.Button(btns, text="按 NA 对齐", command=lambda: _do("align"), bg="#0F766E", fg="#FFFFFF",
                  relief="flat", bd=0, padx=12, pady=5, font=(self.fam, 11, "bold"), cursor="hand2").pack(side="left", padx=(8, 0))
        tk.Button(btns, text="关闭", command=top.destroy, bg="#F3F4F6", fg="#374151", relief="flat", bd=0,
                  padx=14, pady=5, font=(self.fam, 11), cursor="hand2").pack(side="right")
        try:
            top.update_idletasks()
            w = min(640, max(520, top.winfo_reqwidth()))
            h = min(460, max(240, top.winfo_reqheight()))
            px = self.root.winfo_rootx() + max(0, (self.root.winfo_width() - w) // 2)
            py = self.root.winfo_rooty() + max(0, (self.root.winfo_height() - h) // 3)
            top.geometry(f"{w}x{h}+{px}+{py}")
        except Exception:
            pass
        return top
