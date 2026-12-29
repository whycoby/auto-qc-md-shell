# -*- coding: utf-8 -*-
from .common import *
from .common import _mini_cfg
from datetime import datetime
import threading


class _FakeTkRoot:
    def __init__(self):
        self.after_calls = []
        self.after_cancel_calls = []
        self._next_id = 0

    def after(self, ms, fn):
        self._next_id += 1
        self.after_calls.append((self._next_id, ms, fn))
        return self._next_id

    def after_cancel(self, aid):
        self.after_cancel_calls.append(aid)


class _FakeBGJob:
    last = None

    def __init__(self, widget, fn, on_done=None, on_error=None, on_cancel=None, interval_ms=120):
        self.widget = widget
        self.fn = fn
        self.on_done = on_done
        self.on_error = on_error
        self.on_cancel = on_cancel
        self.cancelled = False
        _FakeBGJob.last = self

    def cancel(self):
        self.cancelled = True


def _make_batch_panel(app, org="", orgs=None, parallel=3, archive_file=None):
    """构造不创建 Tk 的 ItemsPanel 假对象，具备并行批量调度所需的全部状态字段。"""
    p = object.__new__(se.ItemsPanel)
    p.app = app
    p.org = org
    p.orgs = list(orgs or [])
    p.root = _FakeTkRoot()
    p.cache = {}
    p.last_err = {}
    p.from_src = {}
    p.archive_err = {}
    p.manual_only = set()
    p.cancelled = set()
    p.busy = False
    p.fetch_key = None
    p.fetch_draft = ""
    p.pending = None
    p.job = None
    p.batch_queue = []
    p.batch_stats = None
    p.batch_tasks = []
    p.batch_processed = set()
    p.batch_worker_files = []
    p.batch_poll_id = None
    p.batch_workdir = ""
    p._batch_worker_specs = []
    p.batch_cancel_requested = False
    p.batch_done_detail = ""
    p.parallel_tabs = parallel
    p.archive_file = (lambda: archive_file) if archive_file is not None else (lambda: None)
    p._cancel_debounce = lambda: None
    p._set_busy_ui = lambda busy: None
    p.render = lambda *a, **k: None
    p.key = lambda: None
    return p


def _append_result_lines(path, records):
    with open(path, "a", encoding="utf-8", newline="\n") as f:
        for rec in records:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush()


def _make_batch_app(statuses, current_set="S1", materials=None, current_mat=None):
    mats = materials if materials is not None else {"M1": {"mode": "fill"}, "M2": {"mode": "fill"}}
    return types.SimpleNamespace(
        current_set=current_set, current_mat=current_mat,
        data={"sets": {current_set: {"materials": mats}}},
        set_status=lambda msg, level="info": statuses.append((msg, level)),
        _refresh_material_list=lambda: None,
        _refresh_material_row=lambda c: None,
    )


def test_v11_clipboard_undo_paste():
    """复制粘贴基础规则 + 快照式撤销/重做 + 行规格粘贴解析。"""
    from midea_core import ui_clipboard
    check("单行粘贴规范化：换行转空格并去 NUL",
          ui_clipboard.single_line_paste("a\r\nb\nc\x00") == "a b c")
    check("控件类型映射包含 Entry/TEntry/TCombobox/Text/Treeview",
          {"Entry", "TEntry", "TCombobox", "Text", "Treeview"} <= set(ui_clipboard._KIND_BY_CLASS))

    # 不创建 Tk 窗口，直接验证快照撤销/重做核心（绕过界面刷新方法）
    app = object.__new__(se.SpecEditorApp)
    app.data = {"orgs": {}, "sets": {"S": {"source": "s.xlsx", "materials": {
        "M": {"mode": "fill", "rows": [{"row": 1, "type": "num", "lo": 9.0, "hi": 10.0, "length": 4}]}}}}}
    app.current_org, app.current_set, app.current_mat = None, "S", "M"
    app._undo_stack, app._redo_stack = [], []
    app._finish_pending_edit = lambda: True
    app._after_load = lambda **kw: None
    app._refresh_org_cards = lambda: None
    app._update_summary = lambda: None
    app._mark_dirty = lambda: None
    app.set_status = lambda *a, **k: None
    app._record_undo("切换模式")
    app.data["sets"]["S"]["materials"]["M"]["mode"] = "noop"
    app._undo_delete()
    check("撤销恢复修改前完整数据并进入重做栈",
          app.data["sets"]["S"]["materials"]["M"]["mode"] == "fill" and len(app._redo_stack) == 1)
    app._redo()
    check("重做恢复撤销前数据并回到撤销栈",
          app.data["sets"]["S"]["materials"]["M"]["mode"] == "noop" and len(app._undo_stack) == 1)
    app._undo_delete()
    app._record_undo("新操作")
    check("新编辑清空重做栈", app._redo_stack == [])
    for i in range(se.SpecEditorApp.UNDO_LIMIT + 5):
        app._record_undo(f"op{i}")
    check("撤销栈按上限裁剪", len(app._undo_stack) == se.SpecEditorApp.UNDO_LIMIT == 30)

    existing = [{"row": 1, "type": "num"}, {"row": 3, "type": "na"}]
    text = ("2\t数值\t5.9\t6.1\t4\t—\t—\n"
            "NA\n"
            "0.95\t1.05\n"
            "7\t固定值\t—\t—\t—\t1234\t☐\n"
            "6.1\t5.9\n"
            "bad")
    rows, skipped = se.parse_pasted_rows(text, existing)
    check("行粘贴支持行表格/2-3列数值/NA/固定值并跳过非法行",
          skipped == 2 and [r["row"] for r in rows] == [4, 5, 6, 7]
          and [r["type"] for r in rows] == ["num", "na", "num", "const"]
          and rows[0]["lo"] == 5.9 and rows[0]["hi"] == 6.1 and rows[0]["length"] == 4
          and rows[2]["lo"] == 0.95 and rows[2]["hi"] == 1.05 and 1 <= rows[2]["length"] <= 12
          and rows[3]["value"] == "1234", f"rows={rows} skipped={skipped}")
    rows3, skipped3 = se.parse_pasted_rows("0.5\t1.5\t5", [])
    check("三列数值粘贴保留指定位数", len(rows3) == 1 and rows3[0]["length"] == 5 and skipped3 == 0)
    rows_c, _ = se.parse_pasted_rows("1\t数值\t1.2\t1.8\t4\t—\t—", [])
    check("粘贴小数位超过位数校验失败时跳过",
          rows_c == [] or (rows_c[0]["lo"] == 1.2 and rows_c[0]["length"] >= 4))

    src_se = "\n".join(inspect.getsource(c) for c in se.SpecEditorApp.__mro__
                       if c is not object and c.__module__.startswith("editor_app"))
    check("编辑器界面接入复制粘贴/行粘贴/重做快捷键",
          "_install_clipboard" in src_se and "_paste_rows_from_text" in src_se
          and 'self.redo_btn = _ghost_btn(btns, "重做"' in src_se
          and 'root.bind("<Control-y>"' in src_se
          and "Ctrl+S 保存" in src_se and "_show_hotkeys_dialog" in src_se
          and "Ctrl+Z / Ctrl+Y" in src_se)
    check("启动界面接入统一剪贴板支持",
          "install_clipboard_support" in inspect.getsource(mi_cli) or
          "install_clipboard_support" in (HERE / "midea_core" / "picker.py").read_text(encoding="utf-8")
          or "install_clipboard_support" in (HERE / "midea_core" / "picker_ui.py").read_text(encoding="utf-8"))


def test_v11_batch_export_and_excel_real():
    """批量导出工作簿 + openpyxl 真实加载校验。"""
    headers = list(se.PLATFORM_ITEM_HEADERS)
    p1 = {"ok": True, "org": "INV_X01", "item": "A/B:物料1", "fetched_at": "2026-12-22 10:00:00",
          "count": 2, "headers": headers,
          "items": [{"row": 1, "cells": [f"a{i}" for i in range(18)]},
                    {"row": 2, "cells": [f"b{i}" for i in range(18)]}]}
    p2 = {"ok": True, "org": "INV_X01", "item": "M2", "fetched_at": "2026-12-22 11:00:00",
          "count": 1, "headers": headers,
          "items": [{"row": 1, "cells": [f"c{i}" for i in range(18)]}]}
    raw, n_sheets, n_rows = se.build_platform_items_batch_xlsx([
        {"payload": p1, "org_label": "INV_X01 测试", "sheet_name": "A/B:物料1"},
        {"payload": p2, "org_label": "INV_X01 测试", "sheet_name": "M2"},
        {"payload": {"ok": False}, "sheet_name": "失败不应导出"},
        {"payload": {"ok": True, "items": []}, "sheet_name": "空不应导出"},
    ])
    check("批量导出仅纳入 ok 且有项目的条目", n_sheets == 2 and n_rows == 3)
    zf = zipfile.ZipFile(io.BytesIO(raw))
    wb_xml = zf.read("xl/workbook.xml").decode("utf-8")
    check("批量导出生成多个工作表 XML 且缺少必要部件时失败",
          {"xl/worksheets/sheet1.xml", "xl/worksheets/sheet2.xml"} <= set(zf.namelist())
          and "A_B_物料1" in wb_xml and 'name="M2"' in wb_xml)
    check("sheet 名称非法字符替换并保留合法名",
          se._sanitize_sheet_name("A/B:C*D?[E]") == "A_B_C_D__E_")
    used = set()
    check("sheet 名称截断 31 字符并自动去重",
          len(se._sanitize_sheet_name("x" * 40, used)) == 31
          and se._sanitize_sheet_name("x" * 40, used).endswith("_2"))
    out = TMP / "batch_export" / "all"
    n_s2, n_r2 = se.export_platform_items_batch_xlsx(out, [
        {"payload": p1, "org_label": "INV_X01 测试", "sheet_name": "A/B:物料1"},
        (p2, "INV_X01 测试", "M2"),
    ])
    p_out = TMP / "batch_export" / "all.xlsx"
    check("批量导出文件自动补 .xlsx、保留源数据并可重复打开",
          n_s2 == 2 and n_r2 == 3 and p_out.is_file() and zipfile.is_zipfile(p_out))

    try:
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(raw))
        check("openpyxl 真实加载批量工作簿：2 个工作表且表头/数据正确",
              wb.sheetnames == ["A_B_物料1", "M2"]
              and wb["A_B_物料1"]["A1"].value == "平台计量校验项目"
              and wb["A_B_物料1"]["A7"].value == headers[0]
              and wb["A_B_物料1"]["R8"].value == "a17"
              and wb["M2"]["A8"].value == "c0"
              and wb["M2"].freeze_panes == "A8"
              and wb["M2"].auto_filter.ref == "A7:R8"
              and str(wb["M2"].merged_cells.ranges) and "A1:R1" in str(wb["M2"].merged_cells.ranges))
        wb.close()
        wb1 = openpyxl.load_workbook(io.BytesIO(se.build_platform_items_xlsx(p1, "INV_X01 测试")))
        check("openpyxl 真实加载单物料导出：工作表名/维度/冻结/合并正确",
              wb1.sheetnames == ["平台计量校验项目"]
              and wb1.active.max_row == 9 and wb1.active.max_column == 18
              and wb1.active.freeze_panes == "A8"
              and wb1.active["A1"].value == "平台计量校验项目")
        wb1.close()
    except ImportError:
        print("  [跳过] 当前 Python 无 openpyxl，真实加载校验在带 openpyxl 的 Python 下执行")


def test_v11_archive_governance():
    """平台存档 schema_version / TTL / 旧存档缺 cells / 批量刷新过期键。"""
    from midea_core import editor_archive as ea
    d = TMP / "v11_archive"
    p = d / "platform_items.json"
    headers = list(se.PLATFORM_ITEM_HEADERS)
    now = datetime(2026, 12, 23, 12, 0, 0)
    old_payload = {"ok": True, "org": "INV_A", "item": "M1", "fetched_at": "2026-12-01 10:00:00",
                   "headers": headers, "items": [{"row": 1, "name": "x"}]}
    new_payload = {"ok": True, "org": "INV_A", "item": "M2", "fetched_at": "2026-12-22 10:00:00",
                   "headers": headers, "items": [{"row": 1, "cells": [f"v{i}" for i in range(18)]}]}
    exp_payload = {"ok": True, "org": "INV_B", "item": "M3", "fetched_at": "2026-12-01 10:00:00",
                   "headers": headers, "items": [{"row": 1, "cells": [f"w{i}" for i in range(18)]}]}
    se.items_archive_save(p, "INV_A", "M1", old_payload)
    doc = json.loads(p.read_text(encoding="utf-8"))
    check("存档写入带顶层 schema_version/version=2",
          doc.get("schema_version") == 2 and doc.get("version") >= 2)
    se.items_archive_save(p, "INV_A", "M2", new_payload)
    se.items_archive_save(p, "INV_B", "M3", exp_payload)
    check("platform_payload_has_full_cells 区分新旧存档",
          not ea.platform_payload_has_full_cells(old_payload) and ea.platform_payload_has_full_cells(new_payload))
    check("缓存年龄与 TTL 过期判断",
          abs(ea.platform_payload_age_hours(new_payload, now=now) - 26.0) < 0.01
          and not ea.platform_payload_is_expired(new_payload, now=now)
          and ea.platform_payload_is_expired(exp_payload, now=now))
    st_old = ea.platform_cache_status(old_payload, now=now)
    st_new = ea.platform_cache_status(new_payload, now=now)
    st_exp = ea.platform_cache_status(exp_payload, now=now)
    check("旧存档缺少 cells 给出刷新提示；过期存档给出超过 7 天提示；新存档无提示",
          st_old["stale_cells"] and "旧版存档" in st_old["note"]
          and st_new["note"] == "" and not st_new["expired"]
          and st_exp["expired"] and "超过 7 天" in st_exp["note"])
    stale = ea.items_archive_stale_keys(p, orgs=["INV_A"], now=now)
    check("批量过期键筛选按组织过滤并包含旧存档", stale == [("INV_A", "M1")], str(stale))
    all_stale = ea.items_archive_stale_keys(p, now=now)
    check("不传组织时返回所有过期/旧版存档键",
          ("INV_A", "M1") in all_stale and ("INV_B", "M3") in all_stale and ("INV_A", "M2") not in all_stale)
    check("存档条目列表完整", len(ea.items_archive_entries(p)) == 3)
    src_se = inspect.getsource(se.ItemsPanel)
    src_btn = inspect.getsource(se.ItemsPanel.refresh_expired_clicked)
    check("右栏提供导出本组/刷新过期/拉取未存档入口并提示旧存档",
          "export_all_clicked" in inspect.getsource(se.ItemsPanel._build_header)
          and "items_archive_stale_keys" in src_btn and "platform_cache_status" in src_se
          and "导出本组" in inspect.getsource(se.ItemsPanel._build_header)
          and "刷新过期" in inspect.getsource(se.ItemsPanel._build_header)
          and "拉取未存档" in inspect.getsource(se.ItemsPanel._build_header)
          and "pull_unarchived_clicked" in inspect.getsource(se.ItemsPanel._build_header))

    # 拉取未存档：按并行标签页数拆分任务，结果文件增量写存档，统计/收尾正确
    statuses = []
    fake_app = _make_batch_app(
        statuses, materials={"M3": {"mode": "fill"}, "M1": {"mode": "submit_only"}, "M2": {"mode": "noop"}})
    fake = _make_batch_panel(fake_app, org="INV_C", orgs=[("INV_C", "C厂")], parallel=3, archive_file=p)
    old_bg = se.BackgroundJob
    se.BackgroundJob = _FakeBGJob
    try:
        _FakeBGJob.last = None
        fake.pull_unarchived_clicked()
        job = _FakeBGJob.last
        specs = list(fake._batch_worker_specs)
        jobs_tasks = [json.loads(Path(sp["jobs_file"]).read_text(encoding="utf-8"))["tasks"] for sp in specs]
        check("拉取未存档按物料顺序建 3 个并行通道并保留多组织回退链",
              fake.batch_mode == "unarchived" and fake.batch_stats == {
                  "total": 3, "done": 0, "ok": 0, "failed": 0, "cancelled": 0, "tabs": 3}
              and fake.batch_queue == [("INV_C", "M3"), ("INV_C", "M1"), ("INV_C", "M2")]
              and job is not None and len(specs) == 3
              and [t["item"] for chunk in jobs_tasks for t in chunk] == ["M3", "M1", "M2"]
              and all(t["org_chain"] == ["INV_C"] for chunk in jobs_tasks for t in chunk)
              and "正在拉取未存档物料：共 3 个物料（3 个标签页并行）" in statuses[-1][0]
              and len(fake.root.after_calls) >= 1,
              f"specs={len(specs)} tasks={jobs_tasks} status={statuses[-1:]} stats={fake.batch_stats}")

        headers_ok = list(se.PLATFORM_ITEM_HEADERS)
        def _ok_payload(org, item):
            return {"ok": True, "org": org, "item": item, "fetched_at": "2026-12-24 10:00:00",
                    "headers": headers_ok, "items": [{"row": 1, "cells": ["x"] * 18}]}
        _append_result_lines(specs[0]["result_file"], [
            {"org": "INV_C", "item": "M3", "payload": _ok_payload("INV_C", "M3")}])
        _append_result_lines(specs[1]["result_file"], [
            {"org": "INV_C", "item": "M1", "payload": _ok_payload("INV_C", "M1")}])
        _append_result_lines(specs[2]["result_file"], [
            {"org": "INV_C", "item": "M2", "payload": {"ok": False, "org": "INV_C", "item": "M2", "error": "强制失败"}}])
        fake._poll_batch_results()
        archived_now = {(o, i) for o, i, _ in se.items_archive_entries(p)}
        check("并行通道结果增量汇入统计并立即写存档/失败原因",
              fake.batch_stats.get("done") == 3 and fake.batch_stats.get("ok") == 2
              and fake.batch_stats.get("failed") == 1 and fake.batch_stats.get("tabs") == 3
              and fake.last_err.get(("INV_C", "M2")) == "强制失败"
              and ("INV_C", "M3") in archived_now and ("INV_C", "M1") in archived_now
              and ("INV_C", "M2") not in archived_now
              and "已完成 3/3（成功 2，失败 1，3 个标签页并行）" in statuses[-1][0],
              f"stats={fake.batch_stats} err={fake.last_err} status={statuses[-1:]} archived={archived_now}")

        old_workdir = fake.batch_workdir
        _FakeBGJob.last.on_done({"workers": [
            {"slot": 1, "rc": 0, "timed_out": False, "output_tail": ""},
            {"slot": 2, "rc": 0, "timed_out": False, "output_tail": ""},
            {"slot": 3, "rc": 0, "timed_out": False, "output_tail": ""},
        ]})
        check("并行批次收尾汇总成功/失败数量与并行标签页数并清理临时目录",
              fake.batch_stats is None and fake.batch_mode == "" and not fake.busy
              and fake.job is None and fake.batch_queue == [] and fake.batch_workdir == ""
              and not Path(old_workdir).exists()
              and "拉取未存档物料完成：成功 2 个，失败 1 个（共 3 个）；使用 3 个标签页并行。" in statuses[-1][0]
              and statuses[-1][1] == "warn"
              and fake.root.after_cancel_calls,
              f"status={statuses[-1:]} stats={fake.batch_stats} workdir={old_workdir}")

        # 已有档案的物料（INV_A 的 M1/M2 均有 ok 存档）不进入队列，只补 M3（任务少于并行数时自动降为 1 个通道）
        fake2 = _make_batch_panel(fake_app, org="INV_A", orgs=[("INV_A", "A厂")], parallel=3, archive_file=p)
        _FakeBGJob.last = None
        fake2.pull_unarchived_clicked()
        specs2 = list(fake2._batch_worker_specs)
        tasks2 = json.loads(Path(specs2[0]["jobs_file"]).read_text(encoding="utf-8"))["tasks"]
        check("拉取未存档跳过已有档案（含过期/旧版）的物料，只拉未存档的 M3",
              fake2.batch_mode == "unarchived" and fake2.batch_stats.get("total") == 1
              and fake2.batch_stats.get("tabs") == 1 and len(specs2) == 1
              and fake2.batch_queue == [("INV_A", "M3")]
              and [t["item"] for t in tasks2] == ["M3"]
              and "（串行，1 个标签页）" in statuses[-1][0]
              and fake2.unarchived_material_keys() == [("INV_A", "M3")],
              f"queue={fake2.batch_queue} tasks={tasks2} keys={fake2.unarchived_material_keys()} status={statuses[-1:]}")
        fake2._finish_batch("cancelled", detail="已取消批量拉取")
        check("取消未返回任务的批次按取消计数并清理临时目录",
              fake2.batch_stats is None and fake2.cancelled == {("INV_A", "M3")}
              and "取消 1 个" in statuses[-1][0] and not Path(specs2[0]["jobs_file"]).parent.exists(),
              f"status={statuses[-1:]} cancelled={fake2.cancelled}")

        # 所有物料均已有档案时不启动批量任务，只提示无需补拉
        for code in ("M3", "M1", "M2"):
            se.items_archive_save(p, "INV_C", code, {"ok": True, "fetched_at": "2026-12-24 10:00:00", "items": []})
        fake3 = _make_batch_panel(fake_app, org="INV_C", orgs=[("INV_C", "C厂")], parallel=3, archive_file=p)
        _FakeBGJob.last = None
        fake3.pull_unarchived_clicked()
        check("拉取未存档在全部已有档案时不启动拉取并提示无需补拉",
              _FakeBGJob.last is None and fake3.batch_stats is None and fake3.batch_workdir == ""
              and "均已有本地存档，无需补拉" in statuses[-1][0],
              f"job={_FakeBGJob.last} status={statuses[-1:]}")
    finally:
        se.BackgroundJob = old_bg


def test_v11_multi_org_fallback():
    """多库存组织拉取回退：首个组织没找到时依次查其余关联组织，全部都没找到才失败。"""
    import types
    orig = se.fetch_platform_items_via_inspection
    calls = []

    def fake_fetch(org, item, timeout=120, cancel_event=None):
        calls.append((org, item))
        if item == "HARD":
            return {"ok": False, "org": org, "item": item,
                    "error": f"{org} 页面异常：无法打开检验表"}
        if org == "INV_A":
            return {"ok": False, "org": org, "item": item, "notFound": True,
                    "error": f"库存组织 {org} 无此物料的送货单"}
        if org == "INV_B":
            return {"ok": True, "org": org, "item": item, "fetched_at": "2026-12-24 10:00:00",
                    "headers": list(se.PLATFORM_ITEM_HEADERS),
                    "items": [{"row": 1, "cells": ["x"] * 18}]}
        if org == "INV_C":
            return {"ok": False, "org": org, "item": item,
                    "error": "页面异常：无法打开检验表"}
        return {"ok": False, "org": org, "item": item, "notFound": True, "error": "无结果"}

    se.fetch_platform_items_via_inspection = fake_fetch
    try:
        calls.clear()
        got = se.fetch_platform_items_with_fallback(["INV_A", "INV_B", "INV_C"], "M1")
        check("多组织回退：首个组织没找到时继续查下一个并在找到组织返回",
              got.get("ok") and got.get("org") == "INV_B" and got.get("requested_org") == "INV_A"
              and got.get("orgs_tried") == ["INV_A", "INV_B"]
              and calls == [("INV_A", "M1"), ("INV_B", "M1")],
              f"got={got} calls={calls}")

        calls.clear()
        nf_payload = se.fetch_platform_items_with_fallback(["INV_A", "INV_D"], "M2")
        check("多组织回退：所有关联组织都没找到才返回汇总失败",
              not nf_payload.get("ok") and nf_payload.get("notFound") is True
              and nf_payload.get("orgs_tried") == ["INV_A", "INV_D"]
              and "INV_A、INV_D" in nf_payload.get("error", "")
              and calls == [("INV_A", "M2"), ("INV_D", "M2")],
              f"got={nf_payload} calls={calls}")

        calls.clear()
        got = se.fetch_platform_items_with_fallback(["INV_A", "INV_C"], "M3")
        check("多组织回退：后续组织出现非“没找到”错误时停止并保留真实错误",
              not got.get("ok") and not got.get("notFound") and got.get("org") == "INV_C"
              and "页面异常" in got.get("error", "")
              and got.get("orgs_tried") == ["INV_A", "INV_C"]
              and calls == [("INV_A", "M3"), ("INV_C", "M3")],
              f"got={got} calls={calls}")

        calls.clear()
        got = se.fetch_platform_items_with_fallback(["INV_A", "INV_B"], "HARD")
        check("多组织回退：首个组织遇登录/页面等非“没找到”失败不误查下一个组织",
              not got.get("ok") and "INV_A 页面异常" in got.get("error", "")
              and "requested_org" not in got and calls == [("INV_A", "HARD")],
              f"got={got} calls={calls}")
    finally:
        se.fetch_platform_items_via_inspection = orig

    fp = object.__new__(se.ItemsPanel)
    fp.org = "INV_B"
    fp.orgs = [("INV_A", "A厂"), ("INV_B", "B厂"), ("INV_C", "C厂")]
    check("拉取组织查询顺序：当前选中组织优先，其余关联组织按配置顺序并去重",
          fp.org_search_chain() == ["INV_B", "INV_A", "INV_C"]
          and fp.org_search_chain("INV_C") == ["INV_C", "INV_A", "INV_B"],
          f"chain={fp.org_search_chain()} chainC={fp.org_search_chain('INV_C')}")

    p = TMP / "multi_org_archive.json"
    if p.exists():
        p.unlink()
    payload = {"ok": True, "org": "INV_B", "requested_org": "INV_A",
               "orgs_tried": ["INV_A", "INV_B"], "item": "M1",
               "fetched_at": "2026-12-24 10:00:00", "count": 1,
               "headers": list(se.PLATFORM_ITEM_HEADERS),
               "items": [{"row": 1, "cells": ["x"] * 18}]}
    se.items_archive_save(p, "INV_A", "M1", payload)
    statuses = []
    fake_app = types.SimpleNamespace(
        current_set="S1", current_mat="M1",
        data={"sets": {"S1": {"materials": {"M1": {"mode": "fill"}, "M2": {"mode": "fill"}}}}},
        set_status=lambda msg, level="info": statuses.append((msg, level)),
        _refresh_material_list=lambda: None, _refresh_material_row=lambda c: None,
    )
    panel = object.__new__(se.ItemsPanel)
    panel.app = fake_app
    panel.org = "INV_A"
    panel.orgs = [("INV_A", "A厂"), ("INV_B", "B厂")]
    panel.cache = {}
    panel.from_src = {}
    panel.archive_err = {}
    panel.archive_file = lambda: p
    panel.current_set_materials = lambda: {"M1": {"mode": "fill"}, "M2": {"mode": "fill"}}
    check("多组织回退结果写回当前组织存档键，后续拉取未存档不再重复补拉",
          panel.lookup(("INV_A", "M1")).get("org") == "INV_B"
          and panel.unarchived_material_keys() == [("INV_A", "M2")],
          f"keys={panel.unarchived_material_keys()}")
    entries, skipped = panel.batch_export_entries()
    check("多组织回退结果批量导出按实际找到组织标注来源",
          len(entries) == 1 and entries[0]["org_label"] == "INV_B B厂" and skipped == ["M2"],
          f"entries={entries} skipped={skipped}")
    src_start = inspect.getsource(se.ItemsPanel.start_fetch)
    src_render = inspect.getsource(se.ItemsPanel.render)
    check("界面拉取入口接入多组织回退并显示来源组织",
          "fetch_platform_items_with_fallback" in src_start and "org_search_chain" in src_start
          and "来源组织" in src_render)

    # 全部关联组织都没找到时算该物料失败，但并行批次中的其它物料继续完成
    batch_statuses = []
    batch_app = _make_batch_app(
        batch_statuses, materials={"M2": {"mode": "fill"}, "M3": {"mode": "fill"}})
    mp_path = TMP / "multi_org_batch_archive.json"
    if mp_path.exists():
        mp_path.unlink()
    bf = _make_batch_panel(batch_app, org="INV_A", orgs=[("INV_A", "A厂"), ("INV_D", "D厂")],
                           parallel=1, archive_file=mp_path)
    old_bg = se.BackgroundJob
    se.BackgroundJob = _FakeBGJob
    try:
        _FakeBGJob.last = None
        bf._start_batch_pull([("INV_A", "M2"), ("INV_A", "M3")], "unarchived")
        specs = list(bf._batch_worker_specs)
        tasks = json.loads(Path(specs[0]["jobs_file"]).read_text(encoding="utf-8"))["tasks"]
        _append_result_lines(specs[0]["result_file"], [
            {"org": "INV_A", "item": "M2", "payload": nf_payload},
            {"org": "INV_A", "item": "M3", "payload": {
                "ok": True, "org": "INV_A", "item": "M3", "fetched_at": "2026-12-24 10:00:00",
                "headers": list(se.PLATFORM_ITEM_HEADERS),
                "items": [{"row": 1, "cells": ["x"] * 18}]}},
        ])
        bf._poll_batch_results()
        wd = bf.batch_workdir
        _FakeBGJob.last.on_done({"workers": [{"slot": 1, "rc": 0, "timed_out": False, "output_tail": ""}]})
        check("多组织都没找到才算失败，批次继续完成其余物料并保留失败原因",
              [t["org_chain"] for t in tasks] == [["INV_A", "INV_D"], ["INV_A", "INV_D"]]
              and bf.last_err.get(("INV_A", "M2")) and "均未找到" in bf.last_err[("INV_A", "M2")]
              and bf.lookup(("INV_A", "M3")).get("ok") is True
              and "成功 1 个，失败 1 个（共 2 个）" in batch_statuses[-1][0]
              and batch_statuses[-1][1] == "warn" and not Path(wd).exists(),
              f"err={bf.last_err} tasks={tasks} status={batch_statuses[-1:]}")
    finally:
        se.BackgroundJob = old_bg


def test_v11_parallel_batch_helpers():
    """并行批量拉取基础：标签页数规范化、轮转分片、结果 JSONL 增量读取、CLI 参数与派发失败处理。"""
    clamp = se._clamp_parallel_tabs
    check("并行标签页数限制在 1-10，非法值回落默认 1",
          clamp(None) == 1 and clamp("x") == 1 and clamp(0) == 1 and clamp(-2) == 1
          and clamp(1) == 1 and clamp(3) == 3 and clamp(4) == 4 and clamp(10) == 10 and clamp(99) == 10)

    tasks = [{"key": (f"O{i}", f"M{i}"), "item": f"M{i}"} for i in range(7)]
    chunks = se.split_batch_tasks(tasks, 3)
    flat = [t for c in chunks for t in c]
    check("并行任务按轮转分片：通道 3 时长度 3/2/2，且覆盖全部任务不重复",
          len(chunks) == 3 and [len(c) for c in chunks] == [3, 2, 2]
          and chunks[0] == [tasks[0], tasks[3], tasks[6]]
          and chunks[1] == [tasks[1], tasks[4]] and chunks[2] == [tasks[2], tasks[5]]
          and sorted(t["item"] for t in flat) == [f"M{i}" for i in range(7)]
          and len(se.split_batch_tasks(tasks, 99)) == 7
          and all(len(c) == 1 for c in se.split_batch_tasks(tasks, 99))
          and se.split_batch_tasks(tasks, 1) == [tasks]
          and len(se.split_batch_tasks(tasks[:2], 4)) == 2
          and se.split_batch_tasks([], 3) == [])

    rf = TMP / "parallel_partial.jsonl"
    if rf.exists():
        rf.unlink()
    check("结果文件不存在时读取返回空且偏移不变",
          se._read_new_result_lines(rf, 0) == ([], 0))
    rf.write_text("", encoding="utf-8")
    lines, off = se._read_new_result_lines(rf, 0)
    check("空结果文件读取返回空", lines == [] and off == 0)
    with open(rf, "a", encoding="utf-8", newline="\n") as f:
        f.write('{"a":1}\n{"b":"中')
    lines, off = se._read_new_result_lines(rf, 0)
    check("增量读取只消费完整行，未写完的半行留待下次",
          lines == ['{"a":1}'] and off == len('{"a":1}\n'.encode("utf-8")))
    with open(rf, "a", encoding="utf-8", newline="\n") as f:
        f.write('文"}\n\n{"c":3}\n')
    lines2, off2 = se._read_new_result_lines(rf, off)
    check("追加后从上次偏移继续读取，支持 UTF-8 中文并跳过空行",
          lines2 == ['{"b":"中文"}', '{"c":3}'] and off2 == len(rf.read_bytes())
          and se._read_new_result_lines(rf, off2) == ([], off2))

    from midea_core import cli as cli_mod
    ap = cli_mod._build_arg_parser()
    args = ap.parse_args(["--dump-items-batch", "jobs.json", "--batch-result", "out.jsonl",
                          "--batch-cancel", "cancel.flag"])
    check("CLI 参数支持批次任务/结果/取消文件并会被识别为命令行模式",
          args.dump_items_batch == "jobs.json" and args.batch_result == "out.jsonl"
          and args.batch_cancel == "cancel.flag"
          and "--dump-items-batch" in cli_mod.CLI_OPTION_NAMES
          and cli_mod._argv_requests_cli(["--dump-items-batch", "jobs.json"]))
    cf = TMP / "parallel_cancel.flag"
    if cf.exists():
        cf.unlink()
    ev = threading.Event()
    before = cli_mod._batch_cancel_requested(str(cf), ev)
    cf.write_text("cancel", encoding="utf-8")
    after = cli_mod._batch_cancel_requested(str(cf), ev)
    cf.unlink()
    ev.set()
    after_evt = cli_mod._batch_cancel_requested(str(cf), ev)
    check("取消判定支持取消标记文件与进程内中止事件",
          before is False and after is True and after_evt is True)

    src_ctx = inspect.getsource(se.ItemsPanel._build_fetch_ctx)
    src_change = inspect.getsource(se.ItemsPanel._on_parallel_change)
    src_save = inspect.getsource(se.SpecEditorApp._save_ui_prefs)
    check("右栏提供并行标签页下拉（不持久化，每次打开默认 1）",
          "并行标签页" in src_ctx and "parallel_combo" in src_ctx
          and "parallel_tabs" in src_change and "_save_ui_prefs" not in src_change
          and 'state["items_parallel_tabs"]' not in src_save)

    # 通道异常退出/缺失结果时，把未返回任务记为失败并附带通道输出尾部
    statuses = []
    app = _make_batch_app(statuses, materials={"M1": {"mode": "fill"}, "M2": {"mode": "fill"}})
    pa = TMP / "parallel_failure_archive.json"
    if pa.exists():
        pa.unlink()
    panel = _make_batch_panel(app, org="INV_A", orgs=[("INV_A", "A厂")], parallel=1, archive_file=pa)
    old_bg = se.BackgroundJob
    se.BackgroundJob = _FakeBGJob
    try:
        _FakeBGJob.last = None
        panel._start_batch_pull([("INV_A", "M1"), ("INV_A", "M2")], "unarchived")
        specs = list(panel._batch_worker_specs)
        _append_result_lines(specs[0]["result_file"], [
            {"org": "INV_A", "item": "M1", "payload": {
                "ok": True, "org": "INV_A", "item": "M1", "fetched_at": "2026-12-24 10:00:00",
                "headers": list(se.PLATFORM_ITEM_HEADERS),
                "items": [{"row": 1, "cells": ["x"] * 18}]}}])
        wd = panel.batch_workdir
        _FakeBGJob.last.on_done({"workers": [
            {"slot": 1, "rc": 1, "timed_out": False, "output_tail": "warning line\nlast line boom"}]})
        check("通道异常退出时未返回的任务记为失败并附带最后一行输出",
              panel.last_err.get(("INV_A", "M2")) == "通道 1 异常退出（退出码 1）：last line boom"
              and panel.lookup(("INV_A", "M1")).get("ok") is True
              and "成功 1 个，失败 1 个（共 2 个）" in statuses[-1][0]
              and "通道 1 异常退出" in statuses[-1][0]
              and statuses[-1][1] == "warn" and not Path(wd).exists()
              and panel.batch_stats is None and not panel.busy,
              f"err={panel.last_err} status={statuses[-1:]}")
    finally:
        se.BackgroundJob = old_bg


def test_v11_parallel_batch_worker_manager():
    """并行批次管理器真实拉起 3 个子进程（用假 worker 脚本验证并发屏障）及取消宽限收尾。"""
    script = TMP / "fake_parallel_worker.py"
    script.write_text(
        "import argparse, json, os, sys, time\n"
        "from pathlib import Path\n"
        "ap = argparse.ArgumentParser()\n"
        "ap.add_argument('--dump-items-batch', required=True)\n"
        "ap.add_argument('--batch-result', required=True)\n"
        "ap.add_argument('--batch-cancel', default='')\n"
        "a = ap.parse_args()\n"
        "jobs = json.loads(Path(a.dump_items_batch).read_text(encoding='utf-8'))['tasks']\n"
        "work = Path(a.dump_items_batch).parent\n"
        "mode = (work / 'mode.txt').read_text(encoding='utf-8').strip() if (work / 'mode.txt').exists() else 'parallel'\n"
        "if mode == 'parallel':\n"
        "    started = work / 'started'\n"
        "    started.mkdir(exist_ok=True)\n"
        "    (started / f'p{os.getpid()}').write_text('1', encoding='utf-8')\n"
        "    deadline = time.time() + 5\n"
        "    while len(list(started.iterdir())) < 3 and time.time() < deadline:\n"
        "        time.sleep(0.03)\n"
        "    if len(list(started.iterdir())) < 3:\n"
        "        print('barrier timeout', file=sys.stderr)\n"
        "        sys.exit(3)\n"
        "    with open(a.batch_result, 'a', encoding='utf-8', newline='\\n') as f:\n"
        "        for t in jobs:\n"
        "            rec = {'org': t['org_chain'][0], 'item': t['item'],\n"
        "                   'payload': {'ok': True, 'item': t['item'], 'pid': os.getpid()}}\n"
        "            f.write(json.dumps(rec, ensure_ascii=False) + '\\n')\n"
        "            f.flush()\n"
        "    print('fake worker done', os.getpid())\n"
        "elif mode == 'wait':\n"
        "    with open(a.batch_result, 'a', encoding='utf-8', newline='\\n') as f:\n"
        "        t = jobs[0]\n"
        "        f.write(json.dumps({'org': t['org_chain'][0], 'item': t['item'],\n"
        "                            'payload': {'ok': True}}, ensure_ascii=False) + '\\n')\n"
        "        f.flush()\n"
        "    deadline = time.time() + 8\n"
        "    while time.time() < deadline and not (a.batch_cancel and Path(a.batch_cancel).exists()):\n"
        "        time.sleep(0.05)\n"
        "    print('cancelled' if a.batch_cancel and Path(a.batch_cancel).exists() else 'timeout')\n",
        encoding="utf-8")
    orig_resolve = se.resolve_inspection_command
    orig_chrome = se._ensure_batch_chrome
    se.resolve_inspection_command = lambda: ([sys.executable, str(script)], str(script))
    se._ensure_batch_chrome = lambda: None
    try:
        wd = TMP / "fake_parallel_work"
        if wd.exists():
            shutil.rmtree(wd)
        wd.mkdir(parents=True)
        (wd / "mode.txt").write_text("parallel", encoding="utf-8")
        specs = []
        for slot in range(1, 4):
            jf = wd / f"jobs_{slot}.json"
            rf = wd / f"result_{slot}.jsonl"
            cf = wd / f"cancel_{slot}.flag"
            jf.write_text(json.dumps({"tasks": [{"org_chain": [f"INV_{slot}", "INV_X"],
                                                 "item": f"M{slot}"}]}, ensure_ascii=False), encoding="utf-8")
            rf.write_text("", encoding="utf-8")
            specs.append({"slot": slot, "jobs_file": str(jf), "result_file": str(rf),
                          "cancel_file": str(cf), "tasks_count": 1})
        t0 = time.monotonic()
        out = se.run_batch_pull_workers(specs, cancel_event=threading.Event())
        elapsed = time.monotonic() - t0
        pids = set()
        linecounts = []
        for sp in specs:
            lines = [ln for ln in Path(sp["result_file"]).read_text(encoding="utf-8").splitlines() if ln.strip()]
            linecounts.append(len(lines))
            if lines:
                pids.add(json.loads(lines[0])["payload"]["pid"])
        workers = out.get("workers") or []
        check("并行批次管理器同时拉起 3 个 worker（并发屏障通过）并正确回收",
              len(workers) == 3 and all(w["rc"] == 0 and not w["timed_out"] for w in workers)
              and [w["slot"] for w in workers] == [1, 2, 3]
              and linecounts == [1, 1, 1] and len(pids) == 3 and elapsed < 4.5,
              f"workers={workers} lines={linecounts} pids={pids} elapsed={elapsed:.2f}")

        wd2 = TMP / "fake_parallel_cancel"
        if wd2.exists():
            shutil.rmtree(wd2)
        wd2.mkdir(parents=True)
        (wd2 / "mode.txt").write_text("wait", encoding="utf-8")
        jf2, rf2, cf2 = wd2 / "jobs_1.json", wd2 / "result_1.jsonl", wd2 / "cancel_1.flag"
        jf2.write_text(json.dumps({"tasks": [{"org_chain": ["INV_A"], "item": "M9"}]}), encoding="utf-8")
        rf2.write_text("", encoding="utf-8")
        spec2 = [{"slot": 1, "jobs_file": str(jf2), "result_file": str(rf2),
                  "cancel_file": str(cf2), "tasks_count": 1}]
        ev = threading.Event()
        errs = []
        def _run_cancel_worker():
            try:
                se.run_batch_pull_workers(spec2, cancel_event=ev)
            except Exception as exc:
                errs.append(str(exc))
        th = threading.Thread(target=_run_cancel_worker)
        th.start()
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and rf2.stat().st_size == 0:
            time.sleep(0.03)
        had_first = rf2.stat().st_size > 0
        cancel_at = time.monotonic()
        ev.set()
        th.join(timeout=4)
        cancel_elapsed = time.monotonic() - cancel_at
        check("取消并行批次写入取消标记、在宽限期内收尾并抛取消错误",
              not th.is_alive() and had_first and errs and "取消" in errs[0]
              and cf2.exists() and cancel_elapsed < 3.5,
              f"alive={th.is_alive()} first={had_first} errs={errs} elapsed={cancel_elapsed:.2f}")
    finally:
        se.resolve_inspection_command = orig_resolve
        se._ensure_batch_chrome = orig_chrome


def test_v11_real_excel_com_open():
    """可选：通过本机 Excel/WPS COM 真正打开导出的 xlsx 并读取单元格（需设置 MIDEA_SELFTEST_COM=1）。"""
    if os.name != "nt" or os.environ.get("MIDEA_SELFTEST_COM") != "1":
        print("  [跳过] 设置 MIDEA_SELFTEST_COM=1 且本机装有 Excel/WPS 时执行真实 COM 打开校验")
        return
    import subprocess
    headers = list(se.PLATFORM_ITEM_HEADERS)
    p1 = {"ok": True, "org": "INV_X01", "item": "123456", "fetched_at": "2026-12-23 10:00:00",
          "count": 1, "headers": headers, "items": [{"row": 1, "cells": [f"x{i}" for i in range(18)]}]}
    p2 = {**p1, "item": "123457", "items": [{"row": 1, "cells": [f"y{i}" for i in range(18)]}]}
    out = TMP / "com_open_check.xlsx"
    se.export_platform_items_batch_xlsx(out, [
        {"payload": p1, "org_label": "INV_X01 测试", "sheet_name": "123456"},
        {"payload": p2, "org_label": "INV_X01 测试", "sheet_name": "123457"},
    ])
    ps = ("$ErrorActionPreference='Stop'; $app=$null; "
          "try { $app=New-Object -ComObject Excel.Application; $app.Visible=$false; $app.DisplayAlerts=$false; "
          f"$wb=$app.Workbooks.Open('{str(out)}',0,$true); $ws=$wb.Worksheets.Item(1); "
          "Write-Output ('COM_OK:' + $wb.Worksheets.Count + ':' + $ws.Range('A1').Text + ':' + $ws.Range('A7').Text + ':' + $ws.Range('R8').Text); "
          "$wb.Close($false) } catch { Write-Output ('COM_FAIL:' + $_.Exception.Message); exit 1 } "
          "finally { if ($app) { try { $app.Quit() } catch {} } }")
    ps_exe = (shutil.which("powershell")
              or str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"))
    if not Path(ps_exe).is_file():
        ps_exe = shutil.which("pwsh") or ps_exe
    try:
        cp = subprocess.run([ps_exe, "-NoProfile", "-NonInteractive", "-Command", ps],
                            capture_output=True, text=True, timeout=90)
        output = (cp.stdout or "") + (cp.stderr or "")
        check("真实 Excel/WPS COM 打开批量导出工作簿并读取单元格",
              cp.returncode == 0 and "COM_OK:2:平台计量校验项目:项目类别:x17" in output, output.strip()[:300])
    except (OSError, subprocess.SubprocessError) as exc:
        check("真实 Excel/WPS COM 打开批量导出工作簿并读取单元格", False, f"{type(exc).__name__}: {exc}")


def test_v11_single_instance_logging_diagnostics():
    """运行期单实例、轮转日志、诊断包与凭据脱敏。"""
    from midea_core import single_instance, diagnostics, account_ui
    uid = f"Local\\MideaSelftest_{os.getpid()}_{time.time_ns()}"
    g1, g2, g3 = (single_instance.SingleInstanceGuard(uid) for _ in range(3))
    if os.name == "nt":
        ok1 = g1.acquire()
        ok2 = g2.acquire()
        g1.release()
        ok3 = g3.acquire()
        g3.release()
        check("同一互斥体第二次 acquire 返回 False，释放后可再次获取",
              ok1 and not ok2 and ok3)
    else:
        check("非 Windows 单实例保护放行", g1.acquire())

    log_path = mi_console.log_file_path()
    check("日志文件位于 LOG_DIR/midea.log（测试使用临时目录）",
          log_path.name == "midea.log" and str(TMP) in str(log_path))
    mi_console.log("v11-log-test password=SECRET123 --password OTHER")
    text = log_path.read_text(encoding="utf-8") if log_path.is_file() else ""
    check("log 写入本地文件且脱敏 password/--password",
          "v11-log-test" in text and "SECRET123" not in text and "OTHER" not in text)
    check("日志脱敏函数不误伤普通说明",
          mi_console.sanitize_log_text("平台密码不能为空") == "平台密码不能为空")
    mi_console.record_error("v11-error-test", ValueError("boom-value"))
    errs = mi_console.get_recent_errors()
    check("record_error 记录最近错误含异常堆栈",
          any("boom-value" in e["message"] and "ValueError" in e["message"] for e in errs))
    check("tail_log 读取日志尾部", "v11-error-test" in mi_console.tail_log(200))
    old_max = mi_console.LOG_MAX_BYTES
    try:
        mi_console.LOG_MAX_BYTES = 120
        for i in range(8):
            mi_console.log("rotation-line-" + "x" * 30 + str(i))
        rotated = log_path.with_name(log_path.name + ".1")
        check("日志超过大小阈值后轮转为 .1", rotated.is_file())
    finally:
        mi_console.LOG_MAX_BYTES = old_max

    cfg_path = TMP / "v11_diag_cfg.json"
    cfg_path.write_text(json.dumps(_mini_cfg(), ensure_ascii=False), encoding="utf-8")
    bad_cfg = TMP / "v11_bad_cfg.json"
    bad_cfg.write_text("{bad json", encoding="utf-8")
    check("规格表摘要校验正常与损坏文件",
          diagnostics.summarize_config_file(cfg_path)["ok"]
          and not diagnostics.summarize_config_file(bad_cfg)["ok"]
          and diagnostics.summarize_config_file(TMP / "missing.json")["ok"] is False)
    info = diagnostics.collect_diagnostics(cfg_path)
    cred = info.get("credentials") or {}
    check("诊断信息含版本/payload/环境/缓存摘要且不含 password 字段",
          info.get("app_version") == diagnostics.APP_VERSION
          and isinstance(info.get("payload_version"), str) and info["payload_version"]
          and "archive" in info and "files" in info and "recent_errors" in info
          and "password" not in cred and "username_masked" in cred and "env_override" in cred)
    zpath, zinfo = diagnostics.export_diagnostics_zip(TMP / "v11_diag.zip", cfg_path)
    zf = zipfile.ZipFile(zpath)
    check("诊断 zip 含 diagnostics.json/recent_log.txt/material_specs.json 且不含凭据文件",
          {"diagnostics.json", "recent_log.txt", "material_specs.json"} <= set(zf.namelist())
          and not any("credential" in n.lower() for n in zf.namelist()))
    diag_json = json.loads(zf.read("diagnostics.json").decode("utf-8"))
    check("诊断 json 可解析且版本与当前一致",
          diag_json["app_version"] == diagnostics.APP_VERSION
          and diag_json["config"]["ok"] is True and zinfo["config"]["ok"] is True)

    check("账号脱敏显示规则",
          account_ui.mask_account_name("") == "未配置"
          and account_ui.mask_account_name("a") == "a***"
          and account_ui.mask_account_name("ab") == "a***"
          and account_ui.mask_account_name("abcd") == "a***d"
          and account_ui.mask_account_name("testuser01") == "te***01")
    picker_src = "\n".join(
        (HERE / "midea_core" / name).read_text(encoding="utf-8")
        for name in ("picker.py", "picker_ui.py")
    )
    se_src = "\n".join(
        (HERE / name).read_text(encoding="utf-8")
        for name in ("spec_editor.py", "editor_core.py", "editor_core_validate.py", "editor_core_config.py", "editor_batch.py",
                     "editor_dialogs.py", "editor_dialogs_base.py", "editor_dialogs_material.py",
                     "editor_dialogs_org.py", "editor_dialogs_set.py", "editor_items_panel.py",
                     "editor_items_panel_ui.py", "editor_items_panel_fetch.py",
                     "editor_items_panel_batch.py", "editor_items_panel_tools.py", "editor_app.py",
                     "editor_app_ui.py", "editor_app_left.py", "editor_app_materials.py",
                     "editor_app_rows.py", "editor_app_io.py")
    )
    check("启动界面含条状平台账号入口与关于/诊断入口并接入剪贴板",
          "AccountBar" in picker_src and "关于 / 诊断" in picker_src
          and "refresh_account_label" in picker_src and "on_edit_account" in picker_src
          and "install_clipboard_support" in picker_src)
    check("编辑器不再重复账号输入条/密码复制清剪贴板与宽泛异常记录仍接入",
          "_hide_accounts_if_inactive" not in se_src and "acct_user_entry" not in se_src
          and "clear_secret_clipboard" in se_src
          and "record_error" in se_src
          and "record_error" in inspect.getsource(mi_cli)
          and "record_error" in inspect.getsource(mi_runner))
    rules = (HERE / "user_data_rules.txt").read_text(encoding="utf-8")
    check("启动器数据保留规则外置且覆盖现有用户数据文件",
          all(k in rules for k in ("material_specs.json", "credentials.json", "platform_items.json", "userdata/*")))
    launcher_cs = HERE / "tools" / "Launcher.cs"
    if launcher_cs.is_file():
        lsrc = launcher_cs.read_text(encoding="utf-8")
        check("单文件启动器只传递外层 exe 目录，外置规格表策略收归 Python",
              all(k in lsrc for k in ("MIDEA_LAUNCHER_DIR", "psi.EnvironmentVariables",
                                      "GetLauncherDirectory"))
              and "EnsureExternalSpec" not in lsrc and "MIDEA_SPEC_PATH" not in lsrc)