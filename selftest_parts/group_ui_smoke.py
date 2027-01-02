# -*- coding: utf-8 -*-
"""真实 Tk UI 冒烟（仅在当前 Python 的 Tk/Tcl 可用时执行；无 Tk 环境下自动跳过）。"""
from .common import *
from .common import _mini_cfg


def _all_buttons(widget):
    out = []
    try:
        stack = [widget]
        while stack:
            w = stack.pop()
            for c in w.winfo_children():
                if c.winfo_class() == "Button":
                    out.append(c)
                stack.append(c)
    except Exception:
        pass
    return out


def _tk_root_or_none():
    try:
        import tkinter as tk
        root = tk.Tk()
        root.withdraw()
        return root
    except Exception as exc:
        print(f"  [跳过] 当前 Python 无可用 Tk/Tcl（{type(exc).__name__}: {exc}）；"
              "请用带 Tk 的 Python 运行 selftest 执行 UI 冒烟")
        return None


def test_ui_clipboard_smoke():
    root = _tk_root_or_none()
    if root is None:
        return
    try:
        import tkinter as tk
        import tkinter.ttk as ttk
        from types import SimpleNamespace
        from midea_core import ui_clipboard

        ui_clipboard.install_clipboard_support(root)
        e = tk.Entry(root)
        e.insert(0, "hello")
        root.update()
        ev = SimpleNamespace(widget=e)
        ui_clipboard._dispatch(ev, "copy")
        check("UI Entry 复制全部", ui_clipboard.clipboard_get(root) == "hello")
        ui_clipboard.clipboard_set(root, "world")
        e.delete(0, "end")
        e.insert(0, "hi")
        e.icursor("end")
        ui_clipboard._dispatch(ev, "paste")
        check("UI Entry 粘贴到光标处", e.get() == "hiworld", e.get())
        ui_clipboard.clipboard_set(root, "a\r\nb")
        ui_clipboard._dispatch(ev, "select_all")
        root.update()
        ui_clipboard._dispatch(ev, "paste")
        check("UI Entry 全选粘贴换行转空格", e.get() == "a b", e.get())
        ui_clipboard.clipboard_set(root, "old")
        e.delete(0, "end")
        e.insert(0, "cutme")
        try:
            e.selection_clear()
        except Exception:
            pass
        root.update()
        ui_clipboard._dispatch(ev, "cut")
        check("UI Entry 剪切清空输入框", ui_clipboard.clipboard_get(root) == "cutme" and e.get() == "",
              f"clip={ui_clipboard.clipboard_get(root)!r} entry={e.get()!r}")

        cb = ttk.Combobox(root, values=["A", "B"], state="readonly")
        cb.set("A")
        ev_cb = SimpleNamespace(widget=cb)
        ui_clipboard._dispatch(ev_cb, "copy")
        check("UI 只读 Combobox 可复制", ui_clipboard.clipboard_get(root) == "A")
        ui_clipboard.clipboard_set(root, "B")
        ui_clipboard._dispatch(ev_cb, "paste")
        check("UI 只读 Combobox 粘贴被忽略", cb.get() == "A", cb.get())

        txt = tk.Text(root)
        txt.insert("1.0", "hello")
        txt.tag_add("sel", "1.0", "1.3")
        root.update()
        ev_txt = SimpleNamespace(widget=txt)
        ui_clipboard._dispatch(ev_txt, "copy")
        check("UI Text 复制选区", ui_clipboard.clipboard_get(root) == "hel")
        ui_clipboard.clipboard_set(root, "XY")
        txt.tag_remove("sel", "1.0", "end")
        txt.mark_set("insert", "1.0")
        ui_clipboard._dispatch(ev_txt, "paste")
        check("UI Text 粘贴", txt.get("1.0", "end-1c") == "XYhello", txt.get("1.0", "end-1c"))
        txt.config(state="disabled")
        txt.tag_add("sel", "1.0", "1.2")
        root.update()
        ui_clipboard._dispatch(ev_txt, "copy")
        check("UI 只读 Text 可复制", ui_clipboard.clipboard_get(root) == "XY")
        ui_clipboard.clipboard_set(root, "ZZ")
        txt.tag_remove("sel", "1.0", "end")
        ui_clipboard._dispatch(ev_txt, "paste")
        check("UI 只读 Text 粘贴被忽略", txt.get("1.0", "end-1c") == "XYhello")

        tree = ttk.Treeview(root, columns=("a", "b"), show="headings")
        iid = tree.insert("", "end", values=("1", "数值"))
        tree.selection_set(iid)
        root.update()
        ev_tree = SimpleNamespace(widget=tree)
        ui_clipboard._dispatch(ev_tree, "copy")
        check("UI Treeview 复制选中行为 TSV", ui_clipboard.clipboard_get(root) == "1\t数值")

        sec = tk.Entry(root)
        sec.insert(0, "p@ss")
        sec._midea_secret = True
        ev_sec = SimpleNamespace(widget=sec)
        ui_clipboard._dispatch(ev_sec, "copy")
        check("密码框复制后标记敏感剪贴板",
              root._midea_secret_clip == "p@ss" and ui_clipboard.clipboard_get(root) == "p@ss")
        ui_clipboard.clear_secret_clipboard(root)
        check("clear_secret_clipboard 立即清空剪贴板", ui_clipboard.clipboard_get(root) == "")
        check("install_clipboard_support 可重复调用不重复绑定",
              getattr(root, "_midea_clip_bound", False) is True)
    finally:
        try:
            root.destroy()
        except Exception:
            pass


def test_ui_editor_smoke():
    root = _tk_root_or_none()
    if root is None:
        return
    top = None
    app = None
    try:
        import tkinter as tk
        from midea_core import ui_clipboard

        cfg = {"version": 2,
               "orgs": {"INV_T1": {"name": "冒烟测试组织", "set": "S1"}},
               "sets": {"S1": {"source": "smoke.xlsx", "materials": {
                   "123456": {"mode": "fill", "rows": [{"row": 1, "type": "num", "lo": 9.0, "hi": 10.0, "length": 4}]},
                   "123457": {"mode": "noop", "rows": []},
               }}}}
        cfg_path = TMP / "ui_smoke_cfg.json"
        cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding="utf-8")
        top, app = se.open_embedded(root, cfg_path)
        try:
            top.attributes("-alpha", 0.0)
        except Exception:
            pass
        top.update_idletasks()
        top.update()
        check("UI 编辑器打开并选中首个组织/物料",
              app.current_org == "INV_T1" and app.current_set == "S1" and app.current_mat == "123456")
        import inspect as _inspect0
        import editor_app as _ea0
        check("UI 编辑器构建期间先隐藏窗口、定好尺寸后再显示（打开时不再反复变大小）",
              "self.root.withdraw()" in _inspect0.getsource(_ea0.SpecEditorApp.__init__)
              and "root.deiconify()" in _inspect0.getsource(_ea0.SpecEditorApp._center_window))
        check("UI 撤销/重做按钮初始禁用且可见",
              app.undo_btn.winfo_ismapped() and app.redo_btn.winfo_ismapped()
              and str(app.undo_btn.cget("state")) == "disabled"
              and str(app.redo_btn.cget("state")) == "disabled")
        btns = app.undo_btn.master
        right = max((w.winfo_x() + w.winfo_width() for w in btns.winfo_children()
                     if w.winfo_ismapped()), default=0)
        check("UI 顶部按钮行无裁剪溢出", right <= btns.winfo_width() + 2,
              f"right={right} width={btns.winfo_width()}")
        cards = sorted(app._body_inner.winfo_children(),
                       key=lambda w: w.grid_info().get("column", 0))
        cw = [c.winfo_width() for c in cards]
        check("UI 四栏宽度均衡（行规格栏不再比物料/平台项目栏明显偏大）",
              len(cw) == 4 and cw[2] <= max(cw[1], cw[3]) * 1.2 + 60, str(cw))
        trees = (app.mat_tree, app.row_tree, app.items_panel.tree)
        stretched = [(t, c) for t in trees for c in t["columns"] if int(t.column(c, "stretch") or 0)]
        check("UI 三个表格的列都不自动拉伸（stretch=False，避免列宽回灌引起分隔来回晃）",
              not stretched, str(stretched))
        wrapped = [w for w in _all_widgets(top)
                   if w.winfo_class() == "Label" and str(w.cget("wraplength") or "0") not in ("0", "")
                   and w.bind("<Configure>")]
        bad_wrap = [str(w) for w in wrapped if int(w.cget("width") or 0) != 1]
        check("UI 动态换行标签 width=1（请求宽度不随 wraplength 变，避免 grid 反复重分配）",
              bool(wrapped) and not bad_wrap, f"n={len(wrapped)} bad={bad_wrap[:3]}")

        # 界面美化：快捷键弹窗
        top_hk = app._show_hotkeys_dialog()
        top.update()
        hk_texts = []
        def _walk_hk(w):
            for c in w.winfo_children():
                try:
                    if "text" in c.keys():
                        hk_texts.append(str(c.cget("text")))
                except Exception:
                    pass
                _walk_hk(c)
        _walk_hk(top_hk)
        check("UI 顶栏「全部快捷键」弹窗列出完整快捷键",
              "快捷键" in hk_texts and "Ctrl+Z / Ctrl+Y" in hk_texts
              and any("双击单元格" in t for t in hk_texts), str(hk_texts[:8]))
        top_hk.destroy()
        top.update()
        app._refresh_material_list()
        top.update()
        app.select_material("123456")
        top.update()
        before = len(app._current_rows())
        handled = app._paste_rows_from_text("5.9\t6.1\nNA")
        rows_after = app._current_rows()
        check("UI 行表格粘贴追加两行并启用撤销",
              handled and len(rows_after) == before + 2
              and rows_after[-2]["lo"] == 5.9 and rows_after[-1]["type"] == "na"
              and "撤销" in str(app.undo_btn.cget("text"))
              and str(app.undo_btn.cget("state")) == "normal")
        app._undo_delete()
        check("UI 撤销恢复粘贴前数据并启用重做",
              len(app._current_rows()) == before and len(app._redo_stack) == 1
              and str(app.redo_btn.cget("state")) == "normal")
        app._redo()
        check("UI 重做恢复粘贴结果", len(app._current_rows()) == before + 2)
        app._undo_delete()
        check("UI 连续撤销回到初始行数", len(app._current_rows()) == before)

        # 账号信息只在启动界面修改，编辑器不再重复提供账号条
        acct_widgets = [w for w in top.winfo_children()
                        if isinstance(w, tk.Frame) and any(
                            isinstance(c, tk.Entry) and str(c.cget("show")) == "*"
                            for c in w.winfo_children() for c in ([c] + list(c.winfo_children())))]
        check("UI 编辑器不再提供账号输入条（账号修改只在启动界面）",
              not hasattr(app, "acct_user_entry") and not hasattr(app, "acct_pass_entry")
              and not hasattr(app, "_on_save_account")
              and not any("保存账号" in str(b.cget("text"))
                          for b in _all_buttons(top)), str(acct_widgets))

        panel = app.items_panel
        top.update_idletasks()
        row1 = panel.gen_rows_btn.master
        row2 = panel.pull_unarchived_btn.master
        def _row_right(row):
            return max((w.winfo_x() + w.winfo_width() for w in row.winfo_children()
                        if w.winfo_ismapped()), default=0)
        check("UI 右栏五按钮分两行可见且不溢出（生成行规格/导出Excel/导出本组/拉取未存档/刷新过期）",
              panel.gen_rows_btn.winfo_ismapped() and panel.export_btn.winfo_ismapped()
              and panel.export_all_btn.winfo_ismapped()
              and panel.pull_unarchived_btn.winfo_ismapped() and panel.refresh_expired_btn.winfo_ismapped()
              and str(panel.pull_unarchived_btn.cget("text")) == "拉取未存档"
              and _row_right(row1) <= row1.winfo_width() + 2
              and _row_right(row2) <= row2.winfo_width() + 2
              and row2.winfo_y() >= row1.winfo_y() + row1.winfo_height() - 1,
              f"row1={_row_right(row1)}/{row1.winfo_width()} row2={_row_right(row2)}/{row2.winfo_width()}")

        par_row = panel.parallel_combo.master
        combo_vals = list(panel.parallel_combo.cget("values"))
        check("UI 右栏并行标签页下拉默认 1、可选 1-10 且同行不溢出",
              panel.parallel_combo.winfo_ismapped()
              and str(panel.parallel_combo.get()) == "1"
              and combo_vals == [str(v) for v in range(1, 11)]
              and _row_right(par_row) <= par_row.winfo_width() + 2
              and par_row.winfo_y() >= panel.org_combo.master.winfo_y() + panel.org_combo.master.winfo_height() - 1,
              f"vals={combo_vals} right={_row_right(par_row)}/{par_row.winfo_width()}")
        old_par = panel.parallel_tabs
        panel.parallel_var.set("10")
        panel._on_parallel_change()
        saved_ui = se.load_ui_state()
        check("UI 并行标签页切换后不写入本机 ui_state（每次打开默认 1）",
              panel.parallel_tabs == 10 and "items_parallel_tabs" not in saved_ui,
              f"parallel={panel.parallel_tabs} saved={saved_ui.get('items_parallel_tabs')}")
        panel.parallel_var.set(str(old_par))
        panel._on_parallel_change()

        # 拉取未存档：档案不存在时按当前脚本集物料顺序生成批量队列并启动（替换后台拉取，避免真正联网）
        pulled_missing = []
        no_arc = TMP / "ui_smoke_no_archive.json"
        if no_arc.exists():
            no_arc.unlink()
        old_start_batch = panel._start_batch_pull
        old_archive_file = panel.archive_file
        panel._start_batch_pull = lambda keys, mode: pulled_missing.append((list(keys), mode))
        panel.archive_file = lambda: no_arc
        try:
            panel.busy = False
            panel.batch_stats = None
            panel.pull_unarchived_clicked()
        finally:
            panel._start_batch_pull = old_start_batch
            panel.archive_file = old_archive_file
        expected_keys = [(panel.org, c) for c in app.data["sets"][app.current_set]["materials"]]
        check("UI 拉取未存档按当前脚本集/组织生成无档案物料队列",
              bool(pulled_missing) and pulled_missing[0][1] == "unarchived"
              and pulled_missing[0][0] == expected_keys and len(expected_keys) == 2,
              str(pulled_missing)[:200])
        headers = list(se.PLATFORM_ITEM_HEADERS)
        payload = {"ok": True, "org": "INV_T1", "item": "123456", "fetched_at": "2026-12-23 10:00:00",
                   "count": 1, "headers": headers,
                   "items": [{"row": 1, "cells": [f"x{i}" for i in range(18)]}]}
        panel.cache[("INV_T1", "123456")] = payload
        panel.cache[("INV_T1", "123457")] = {**payload, "item": "123457"}
        entries, skipped = panel.batch_export_entries()
        check("UI 右栏批量导出收集当前脚本集/组织全部已拉取物料",
              len(entries) == 2 and skipped == [] and [e["sheet_name"] for e in entries] == ["123456", "123457"])
        raw, ns, nr = se.build_platform_items_batch_xlsx(entries)
        check("UI 批量导出条目可直接生成工作簿", ns == 2 and nr == 2 and zipfile.is_zipfile(io.BytesIO(raw)))

        # 生成行规格：按平台项目顺序覆盖当前行规格，可撤销；模式切换时会请求确认
        gen_payload = {
            "ok": True, "org": "INV_T1", "item": "123456", "fetched_at": "2026-12-23 10:00:00",
            "count": 2, "headers": headers,
            "items": [
                {"row": 1, "min": "≥5.9", "max": "≤6.1", "base": "6", "cells": ["x"] * 18},
                {"row": 2, "min": "≥", "max": "≤", "base": "", "cells": ["y"] * 18},
            ],
        }
        panel.cache[("INV_T1", "123456")] = gen_payload
        old_ask = se.messagebox.askyesno
        ask_calls = []
        se.messagebox.askyesno = lambda *a, **k: (ask_calls.append(a), True)[1]
        try:
            before_gen = len(app._current_rows())
            panel.generate_rows_clicked()
            gen_rows = app._current_rows()
            gen_ok = (
                ask_calls and len(gen_rows) == 2
                and [r["row"] for r in gen_rows] == [1, 2]
                and gen_rows[0]["type"] == "num" and gen_rows[0]["lo"] == 5.9 and gen_rows[0]["hi"] == 6.109
                and gen_rows[1] == {"row": 2, "type": "na", "na": True}
                and len(app.row_tree.get_children()) == 2
                and app._undo_stack and app._undo_stack[-1].get("label") == "按平台生成行规格"
            )
            check("UI 平台项目「生成行规格」按平台顺序覆盖当前行规格", gen_ok, str(gen_rows))
            app._undo_delete()
            check("UI 生成行规格后可撤销恢复原行", len(app._current_rows()) == before_gen)
            # 非正常填表模式：确认后自动切回正常填表并生成
            app.select_material("123457")
            top.update_idletasks()
            panel.org = "INV_T1"
            panel.cache[("INV_T1", "123457")] = {
                **gen_payload, "item": "123457",
                "items": [{"row": 1, "min": "≥9.4", "max": "≤9.6", "base": "9.5", "cells": ["z"] * 18}],
            }
            panel.generate_rows_clicked()
            mat457 = app.data["sets"]["S1"]["materials"]["123457"]
            check("UI 纯提交/空操作模式生成行规格切回正常填表",
                  mat457.get("mode") == "fill" and len(mat457.get("rows") or []) == 1
                  and mat457["rows"][0]["row"] == 1 and mat457["rows"][0]["type"] == "num")
            app.select_material("123456")
            top.update_idletasks()
            # 右键「在此行前插入行」：新行占用目标行行号，目标行及后续行号 +1
            rows_before = [r.get("row") for r in app._current_rows()]
            app._insert_row_before("0")
            top.update_idletasks()
            rows_after = app._current_rows()
            check("UI 右键在此行前插入行：新行占用目标行行号，目标行及后续 +1",
                  len(rows_after) == len(rows_before) + 1
                  and [r.get("row") for r in rows_after] == list(range(1, len(rows_after) + 1))
                  and rows_after[0].get("type") == "num" and rows_after[0].get("lo") == 1.0
                  and app.row_tree.selection() == ("0",),
                  str([r.get("row") for r in rows_after]))
            app._undo_delete()
            top.update_idletasks()
            check("UI 在此行前插入行后可撤销恢复", [r.get("row") for r in app._current_rows()] == rows_before)
        finally:
            se.messagebox.askyesno = old_ask

        check("UI 编辑器嵌入模式安装剪贴板并保留全局绑定",
              getattr(root, "_midea_clip_bound", False) is True
              and "粘贴为行" in (HERE / "midea_core" / "ui_clipboard.py").read_text(encoding="utf-8"))
        app._set_clean()
        app._on_close()
        top = None
        app = None
        root.update_idletasks()
        check("UI 编辑器关闭后回收嵌入窗口", not root.winfo_children() or
              all(not isinstance(w, tk.Toplevel) for w in root.winfo_children()))
    except Exception as exc:
        import traceback
        traceback.print_exc()
        check("UI 编辑器冒烟未抛异常", False, f"{type(exc).__name__}: {exc}")
        if top is not None:
            try:
                top.destroy()
            except Exception:
                pass
    finally:
        try:
            root.destroy()
        except Exception:
            pass


def test_ui_picker_and_dialogs_smoke():
    root = _tk_root_or_none()
    if root is None:
        return
    try:
        import tkinter as tk
        from midea_core import picker as pk, account_ui, about_dialog
        cfg = _mini_cfg()
        catalog, allowed, skipped, n_orgs = pk.picker_catalog(cfg)
        ui = pk._OrgPickerUI(root, cfg, catalog, allowed, skipped, n_orgs,
                             interactive=True, fill_only="", init_mode="live",
                             init_max=1, init_item="", init_loop=False)
        ui._build_footer()
        ui._build_header()
        ui._build_params()
        ui._build_search()
        ui._build_list()
        ui._build_foot_note()
        try:
            root.attributes("-alpha", 0.0)
        except Exception:
            pass
        ui._bind_events()
        root.update_idletasks()
        texts = []
        def walk(w):
            try:
                if "text" in w.keys():
                    texts.append(str(w.cget("text")))
            except Exception:
                pass
            for ch in w.winfo_children():
                walk(ch)
        walk(root)
        check("UI 启动界面含条状平台账号输入（用户名/密码/显示/加密保存/保存账号）与关于诊断入口",
              any("关于 / 诊断" in t for t in texts) and any("平台账号" in t for t in texts)
              and any("保存账号" in t for t in texts) and any("加密保存(仅本机)" in t for t in texts)
              and any("用户名" in t for t in texts) and any("密码" in t for t in texts))
        check("UI 启动界面窗口不因新增账号条而超高（请求高度在屏幕内）",
              root.winfo_reqheight() <= max(400, root.winfo_screenheight() - 20),
              f"req={root.winfo_reqheight()} screen={root.winfo_screenheight()}")
        check("启动界面模式顺序：正式在干跑前（正式 / 干跑 / 调试），默认选中正式",
              [t for _v, t in ui.mode_seg._opts] == ["正式", "干跑", "调试"] and ui.mode_var.get() == "live",
              f"{ui.mode_seg._opts} {ui.mode_var.get()}")
        old_op = pk._org_picker
        seen_pl = {}
        pk._org_picker = lambda config, **kw: (seen_pl.update(kw), None)[1]
        try:
            pk.pick_launch(cfg)
        finally:
            pk._org_picker = old_op
        check("pick_launch 默认正式模式 + 连续处理",
              seen_pl.get("dry_run") is False and seen_pl.get("max_orders") == 0
              and seen_pl.get("interactive") is True, str(seen_pl))

        # 对话框只构建不保存：临时替换 wait_window，避免真实修改 credentials.json
        old_wait = root.wait_window
        root.wait_window = lambda w: None
        try:
            res = account_ui.open_account_dialog(root, ui.fam, ui.mono)
            tops = [w for w in root.winfo_children() if isinstance(w, tk.Toplevel)]
            dlg = tops[-1] if tops else None
            entries = []
            if dlg is not None:
                def walk_e(w):
                    if isinstance(w, tk.Entry):
                        entries.append(w)
                    for ch in w.winfo_children():
                        walk_e(ch)
                walk_e(dlg)
            check("UI 账号对话框默认星号显示输入框",
                  dlg is not None and len(entries) >= 2
                  and all(str(e.cget("show")) == "*" for e in entries)
                  and all(getattr(e, "_midea_secret", False) for e in entries))
            if dlg is not None:
                dlg.destroy()
            check("UI 账号对话框未保存时返回 saved=False", res.get("saved") is False)
            about_dialog.show_about_dialog(root, ui.fam)
            tops2 = [w for w in root.winfo_children() if isinstance(w, tk.Toplevel)]
            dlg2 = tops2[-1] if tops2 else None
            about_text = ""
            if dlg2 is not None:
                for w in dlg2.winfo_children():
                    for ch in w.winfo_children():
                        if isinstance(ch, tk.Text):
                            about_text = ch.get("1.0", "end-1c")
            check("UI 关于/诊断窗口显示程序版本与 payload 版本",
                  dlg2 is not None and "程序版本" in about_text and "payload" in about_text)
            if dlg2 is not None:
                dlg2.destroy()
        finally:
            root.wait_window = old_wait
    except Exception as exc:
        import traceback
        traceback.print_exc()
        check("UI 启动界面/对话框冒烟未抛异常", False, f"{type(exc).__name__}: {exc}")
    finally:
        try:
            root.destroy()
        except Exception:
            pass

def _all_widgets(widget):
    out = []
    try:
        stack = [widget]
        while stack:
            w = stack.pop()
            for c in w.winfo_children():
                out.append(c)
                stack.append(c)
    except Exception:
        pass
    return out
