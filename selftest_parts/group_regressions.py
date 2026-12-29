# -*- coding: utf-8 -*-
from .common import *


def test_date_filter_fix():
    """创建日期校验修复回归：先结束后开始避免红字、输入值/表单模型交叉校验、残留红字清除、校验拦截快速失败。"""
    from datetime import date
    from midea_core import query as mi_query

    class _MP:
        def __init__(self, result):
            self.result = result
        def evaluate(self, js):
            return self.result

    check("日期修复: 读取平台表单模型里的创建日期",
          mi_query._read_date_model(_MP({"ok": True, "vals": ["2026-12-12", "2026-12-22"]}))
          == ["2026-12-12", "2026-12-22"])
    check("日期修复: 平台模型读不到时返回 None 供降级",
          mi_query._read_date_model(_MP({"ok": False})) is None
          and mi_query._read_date_model(_MP(None)) is None)

    class _DI:
        def __init__(self, vals):
            self.vals = vals
        def locator(self, sel):
            outer = self

            class _Nth:
                def nth(self, i):
                    class _In:
                        def input_value(self, timeout=None):
                            return outer.vals[i]
                    return _In()
            return _Nth()

    exp = ["2026-12-12", "2026-12-22"]
    old_rdm = mi_query._read_date_model
    try:
        mi_query._read_date_model = lambda page: ["", ""]
        check("日期修复: 输入框显示已填但平台模型为空 → 判定未提交",
              mi_query._dates_committed(object(), _DI(exp), exp) is False)
        mi_query._read_date_model = lambda page: list(exp)
        check("日期修复: 输入值与表单模型都一致 → 判定已提交",
              mi_query._dates_committed(object(), _DI(exp), exp) is True)
        mi_query._read_date_model = lambda page: None
        check("日期修复: 读不到平台模型时降级只按输入值判断",
              mi_query._dates_committed(object(), _DI(exp), exp) is True)
    finally:
        mi_query._read_date_model = old_rdm

    class _CP:
        def __init__(self):
            self.evals = 0
        def evaluate(self, js):
            self.evals += 1
            return 1
        def wait_for_timeout(self, ms):
            pass

    old_vfe = mi_query._visible_form_errors
    try:
        tips_seq = ["创建日期不能为空", ""]
        mi_query._visible_form_errors = lambda page: tips_seq.pop(0)
        cp = _CP()
        mi_query._clear_date_validation_error(cp, timeout_s=0.5)
        check("日期修复: 残留红字会调用平台 validate 并等待其消失", cp.evals == 1)
        mi_query._visible_form_errors = lambda page: ""
        cp2 = _CP()
        mi_query._clear_date_validation_error(cp2, timeout_s=0.5)
        check("日期修复: 没有红字时不调用平台校验", cp2.evals == 0)
    finally:
        mi_query._visible_form_errors = old_vfe

    class _StatusFirst:
        def input_value(self, timeout=None):
            return "OPEN"

    class _StatusLoc:
        def __init__(self):
            self.first = _StatusFirst()

    class _StatusItem:
        def locator(self, sel):
            return _StatusLoc()

    class _StubPage:
        pass

    state = {}
    saved = {n: getattr(mi_query, n) for n in (
        "dismiss_dialogs", "select_org", "_form_item", "_read_date_values",
        "_read_date_model", "_set_date_value", "_ensure_date_panel_closed",
        "_clear_date_validation_error")}
    try:
        mi_query.dismiss_dialogs = lambda page: None
        mi_query.select_org = lambda page, org: None
        mi_query._form_item = lambda page, label: _StatusItem()
        mi_query._read_date_values = lambda item: list(state["inputs"])
        mi_query._read_date_model = lambda page: list(state["model"])
        mi_query._ensure_date_panel_closed = lambda page: state.__setitem__("closed", True)
        mi_query._clear_date_validation_error = lambda page: state.__setitem__("cleared", True)

        def _fake_set(page, item, idx, target, force=False):
            state["order"].append((idx, force))
            state["inputs"][idx] = target.isoformat()
            state["model"][idx] = target.isoformat()
            return True

        mi_query._set_date_value = _fake_set
        d_from, d_to = date(2026, 12, 12), date(2026, 12, 22)
        exp = [d_from.isoformat(), d_to.isoformat()]

        state = {"inputs": ["", ""], "model": ["", ""], "order": [], "cleared": False, "closed": False}
        mi_query.restore_required_filters(_StubPage(), "INV_X08", dates=(d_from, d_to), status="OPEN")
        check("日期修复: 恢复时先填结束日期(1)再填开始日期(0)，避免平台对空结束日期出必填红字",
              state["order"] == [(1, False), (0, False)], str(state["order"]))
        check("日期修复: 恢复后关闭面板、校验模型并清理红字",
              state["closed"] and state["cleared"] and state["model"] == exp, str(state))

        state = {"inputs": list(exp), "model": ["", ""], "order": [], "cleared": False, "closed": False}
        mi_query.restore_required_filters(_StubPage(), "INV_X08", dates=(d_from, d_to), status="OPEN")
        check("日期修复: 输入框显示对但平台模型为空时强制重选两个日期",
              state["order"] == [(1, True), (0, True)] and state["model"] == exp, str(state))

        state = {"inputs": list(exp), "model": list(exp), "order": [], "cleared": False, "closed": False}
        mi_query.restore_required_filters(_StubPage(), "INV_X08", dates=(d_from, d_to), status="OPEN")
        check("日期修复: 输入框与模型都已正确时不重复点日期",
              state["order"] == [] and state["cleared"] is True, str(state))
    finally:
        for n, v in saved.items():
            setattr(mi_query, n, v)

    class _FP:
        def on(self, event, cb):
            pass
        def get_by_role(self, *args, **kwargs):
            return object()
        def wait_for_timeout(self, ms):
            time.sleep(0.05)

    old_click, old_vfe = mi_query.safe_click, mi_query._visible_form_errors
    err_msg = ""
    try:
        mi_query.safe_click = lambda page, loc, what="元素", timeout=3000: True
        mi_query._visible_form_errors = lambda page: "创建日期不能为空"
        try:
            mi_query.QueryCapture(_FP()).find(_FP(), wait_s=3)
        except RuntimeError as exc:
            err_msg = str(exc)
    finally:
        mi_query.safe_click, mi_query._visible_form_errors = old_click, old_vfe
    check("日期修复: 查找被表单校验拦住时快速报错（不再干等 15 秒）",
          "表单校验拦截" in err_msg and "创建日期不能为空" in err_msg, err_msg)


def test_incremental_filter_update():
    """筛选条件增量更新：查询页只首次整体清除一次作为基线，之后只修改有差异的项。"""
    from midea_core import query as mi_query, platform_items as mi_platform

    class _P:
        pass

    cleared = []
    old_clear, old_log = mi_query.clear_filter, mi_query.log
    try:
        mi_query._reset_filter_baseline_tracking()
        mi_query.clear_filter = lambda page: cleared.append(page)
        mi_query.log = lambda *a, **k: None
        p1, p2 = _P(), _P()
        first = mi_query.ensure_filter_baseline(p1)
        second = mi_query.ensure_filter_baseline(p1)
        third = mi_query.ensure_filter_baseline(p2)

        # 模拟跨进程逐个物料拉取：Python 进程内记录清空，但同一标签页文档的 window 基线标记仍在
        class _DocPage(_P):
            def __init__(self):
                self.marker = False

            def evaluate(self, script, *args):
                if script == mi_query._FILTER_BASELINE_MARK_JS:
                    self.marker = True
                    return True
                if script == mi_query._FILTER_BASELINE_READY_JS:
                    return self.marker
                return None

        doc_page = _DocPage()
        old_blank = mi_query._inspection_filter_blank
        try:
            mi_query._reset_filter_baseline_tracking()
            b_first = mi_query.ensure_filter_baseline(doc_page)
            mi_query._reset_filter_baseline_tracking()  # 模拟下一次 --dump-items 新进程
            mi_query._inspection_filter_blank = lambda p: True
            b_reuse = mi_query.ensure_filter_baseline(doc_page)
            mi_query._reset_filter_baseline_tracking()
            mi_query._inspection_filter_blank = lambda p: False  # 主流程把 送货检验 改成 否
            b_after_modified = mi_query.ensure_filter_baseline(doc_page)
        finally:
            mi_query._inspection_filter_blank = old_blank
    finally:
        mi_query.clear_filter, mi_query.log = old_clear, old_log
        mi_query._reset_filter_baseline_tracking()
    check("增量筛选: 每个查询页只在首次做一次整体基线清除，后续不再重复清除",
          first is True and second is False and third is True and cleared[:2] == [p1, p2],
          f"{first}/{second}/{third} cleared={len(cleared)}")
    check("增量筛选: 同一标签页文档跨进程逐个拉取沿用基线，只改有变化项；送货检验非空时自动重建基线",
          b_first is True and b_reuse is False and b_after_modified is True
          and cleared.count(doc_page) == 2,
          f"{b_first}/{b_reuse}/{b_after_modified} cleared={cleared.count(doc_page)}")

    class _Inp:
        def __init__(self, val):
            self.val = val
            self.fills = []

        def input_value(self, timeout=None):
            return self.val

        def fill(self, val):
            self.fills.append(val)
            self.val = val

    class _Page:
        def __init__(self):
            self.waits = 0

        def wait_for_timeout(self, ms):
            self.waits += 1

    in_a, in_b = _Inp("111111"), _Inp("111111")
    pg = _Page()
    saved = {n: getattr(mi_query, n) for n in ("_item_code_inputs", "dismiss_dialogs", "safe_click", "log")}
    try:
        mi_query.dismiss_dialogs = lambda page: None
        mi_query.safe_click = lambda page, loc, what="元素", timeout=3000: True
        mi_query.log = lambda *a, **k: None
        mi_query._item_code_inputs = lambda page: (in_a, in_b)

        same = mi_query.set_item_filter(pg, "111111")
        check("增量筛选: 物料编码已相同时不重复点击/填写",
              same is False and in_a.fills == [] and in_b.fills == [] and pg.waits == 0,
              f"same={same} fills={in_a.fills}/{in_b.fills}")

        in_a.val, in_b.val = "", "111111"
        in_a.fills.clear(); in_b.fills.clear()
        partial = mi_query.clear_item_filter(pg)
        check("增量筛选: 清空物料编码只清有值的输入框，空输入框不再重复填",
              partial is True and in_a.fills == [] and in_b.fills == [""]
              and in_a.val == "" and in_b.val == "",
              f"partial={partial} fills={in_a.fills}/{in_b.fills} vals={in_a.val}/{in_b.val}")

        in_a.val, in_b.val = "111111", "222222"
        in_a.fills.clear(); in_b.fills.clear()
        switched = mi_query.set_item_filter(pg, "111111")
        check("增量筛选: 切换物料编码只改不一致的输入框",
              switched is True and in_a.fills == [] and in_b.fills == ["111111"]
              and in_a.val == in_b.val == "111111",
              f"switched={switched} fills={in_a.fills}/{in_b.fills} vals={in_a.val}/{in_b.val}")
    finally:
        for n, v in saved.items():
            setattr(mi_query, n, v)

    src_one = inspect.getsource(mi_runner.one_order)
    src_batch = inspect.getsource(mi_runner._run_org_batch)
    src_fill = inspect.getsource(mi_runner.fill_only)
    src_open = inspect.getsource(mi_platform.open_inspection_page)
    check("增量筛选: 主流程不再每轮整体清除，只清物料编码并按需更新必填项",
          "clear_filter(page)" not in src_one and "clear_item_filter(page)" in src_one
          and "ensure_filter_baseline(page)" in src_batch
          and "clear_filter(page)" not in src_fill and "ensure_filter_baseline(page)" in src_fill
          and "clear_filter(page)" not in src_open and "ensure_filter_baseline(page)" in src_open)


def test_material_skip_continue():
    """同一组织内首个物料不可处理或无待检数据时，应跳过该物料继续下一个；全部不可处理才结束组织本轮。"""
    from midea_core import runner as tr

    def _row(bm, dn):
        return {"itemCode": bm, "deliveryNumber": dn, "qmsNumber": "",
                "vendorCode": "V", "organizationId": 1, "organizationCode": "X01",
                "deliveryQuantity": 1, "barcodeNumber": "B", "deliveryHeaderId": 1}

    def _run(seq, mats):
        calls = {"find": 0, "set_item": [], "fill": [], "skip": []}

        class _Cap:
            def find(self, page, wait_s=15):
                calls["find"] += 1
                return seq[calls["find"] - 1]

        names = ("reset_page1", "restore_required_filters", "set_inspection_filter_no",
                 "clear_item_filter", "goto_query", "set_item_filter",
                 "_wait_filtered_rows_rendered", "_select_all_rows", "_click_maintain_inspection",
                 "fill_form", "write_ledger", "_ledger_skip_row", "log")
        saved = {n: getattr(tr, n) for n in names}
        try:
            tr.reset_page1 = lambda page: None
            tr.restore_required_filters = lambda page, org: None
            tr.set_inspection_filter_no = lambda page: False
            tr.clear_item_filter = lambda page: False
            tr.goto_query = lambda page, org: None
            tr.set_item_filter = lambda page, bm: calls["set_item"].append(bm)
            tr._wait_filtered_rows_rendered = lambda page, bm, first_dn, listed, wait_s=6: (True, [])
            tr._select_all_rows = lambda page, listed: True
            tr._click_maintain_inspection = lambda page, bm, rows2, tried, retry: ("ok", retry)
            tr.fill_form = lambda page, spec, dry_run=False, submit=True: calls["fill"].append(spec.get("tag")) or "filled_dry_run"
            tr.write_ledger = lambda row, mode="": None
            tr._ledger_skip_row = lambda org, bm, rows, status: calls["skip"].append((bm, status))
            tr.log = lambda *a, **k: None
            res = tr.one_order(object(), _Cap(), "INV_X01", mats, dry_run=True, set_name="测试")
        finally:
            for n, v in saved.items():
                setattr(tr, n, v)
        return res, calls

    check("组织内物料尝试顺序: 按首现顺序去重并忽略空编码",
          tr._distinct_item_codes([{"itemCode": "B"}, {"itemCode": ""}, {"itemCode": "A"}, {"itemCode": "B"}]) == ["B", "A"])

    res, c = _run([([_row("UNKNOWN", "D0"), _row("A", "D1")], 2, 1),
                   ([_row("A", "D1")], 1, 1)],
                  {"A": {"mode": "fill", "rows": [], "tag": "A"}})
    check("组织内首个物料未列出时跳过该物料，继续处理下一个物料",
          res == ("A", "done") and c["set_item"] == ["A"] and c["fill"] == ["A"] and c["find"] == 2,
          f"res={res} calls={c}")

    res, c = _run([([_row("A", "D1"), _row("B", "D2")], 2, 1),
                   ([], 0, 1), ([_row("B", "D2")], 1, 1)],
                  {"A": {"mode": "fill", "rows": [], "tag": "A"},
                   "B": {"mode": "fill", "rows": [], "tag": "B"}})
    check("组织内首个物料按物料再查无数据时跳过它，继续处理下一个物料",
          res == ("B", "done") and c["set_item"] == ["A", "B"] and c["fill"] == ["B"]
          and c["find"] == 3 and c["skip"] == [],
          f"res={res} calls={c}")

    res, c = _run([([_row("U1", "D1"), _row("U2", "D2")], 2, 1)], {})
    check("组织内筛选命中物料全部未列出时才结束本组织并台账记录",
          res == (None, "skip") and c["set_item"] == []
          and c["skip"] == [("U1", "skipped_unknown_material"), ("U2", "skipped_unknown_material")],
          f"res={res} calls={c}")

    res, c = _run([([_row("A", "D1"), _row("B", "D2")], 2, 1),
                   ([], 0, 1), ([], 0, 1)],
                  {"A": {"mode": "fill", "rows": [], "tag": "A"},
                   "B": {"mode": "fill", "rows": [], "tag": "B"}})
    check("组织内全部物料按物料再查都无数据时才结束本组织（返回 empty 切下一个组织）",
          res == (None, "empty") and c["set_item"] == ["A", "B"] and c["fill"] == [],
          f"res={res} calls={c}")


def test_hs_redirect_after_submit():
    """提交保存后跳转「HS检验管理」：应回筛选页继续本组织下一个物料，不能当作成功一单切到下一个组织。"""
    from midea_core import form as mf, runner as tr

    class _Clock:
        def __init__(self):
            self.t = 100.0
        def time(self):
            return self.t

    class _Page:
        def __init__(self, clock, url):
            self.clock = clock
            self.url = url
            self.waits = 0
        def wait_for_timeout(self, ms):
            self.waits += 1
            self.clock.t += ms / 1000.0

    FORM_URL = "https://gsc.midea.com/gn/gsc.html#/qualityManagement/ShipmentInspection"
    QUERY_URL = "https://gsc.midea.com/gn/gsc.html#/purchaseDistribution/deliveryOrderQuery"

    def _submit_case(hs_seq, poll_state, to_query_on_dismiss=False):
        clock, page = _Clock(), _Page(_Clock(), FORM_URL)
        page.clock = clock
        seq = list(hs_seq)
        calls = []
        names = ("time", "is_hs_inspection_page", "dismiss_modal", "find_submit_button",
                 "safe_click", "_submit_poll_state", "log")
        saved = {n: getattr(mf, n) for n in names}
        try:
            mf.time = clock
            mf.is_hs_inspection_page = lambda p: calls.append("hs") or (seq.pop(0) if seq else False)
            def _dismiss(p, **kw):
                calls.append(("dismiss", kw.get("wait_s")))
                if to_query_on_dismiss and kw.get("wait_s") is None:
                    p.url = QUERY_URL
            mf.dismiss_modal = _dismiss
            mf.find_submit_button = lambda p: (object(), {"found": True, "disabled": False})
            mf.safe_click = lambda *a, **k: True
            mf._submit_poll_state = lambda p: calls.append("poll") or poll_state
            mf.log = lambda *a, **k: None
            try:
                res = mf._submit_form_and_wait(page)
            except Exception as exc:
                res = type(exc).__name__
            return res, calls, clock.t
        finally:
            for n, v in saved.items():
                setattr(mf, n, v)

    res, calls, _ = _submit_case([False, False, True], {"modal": "提交成功", "toasts": ""})
    check("提交后跳 HS: 关闭「提交成功」弹窗后页面跳「HS检验管理」→ 抛 HsInspectionRedirect",
          res == "HsInspectionRedirect" and "poll" in calls and calls.count(("dismiss", None)) == 1,
          f"res={res} calls={calls}")

    res, calls, _ = _submit_case([False, False, True], {"modal": "", "toasts": "提交成功"})
    check("提交后跳 HS: 成功 toast 后页面跳「HS检验管理」→ 抛 HsInspectionRedirect",
          res == "HsInspectionRedirect" and "poll" in calls,
          f"res={res} calls={calls}")

    res, calls, _ = _submit_case([False, True], {"modal": "提交成功", "toasts": ""})
    check("提交后跳 HS: 提交后轮询中直接跳「HS检验管理」→ 立即抛 HsInspectionRedirect",
          res == "HsInspectionRedirect" and "poll" not in calls,
          f"res={res} calls={calls}")

    res, _calls, _t = _submit_case([False, False, False], {"modal": "提交成功", "toasts": ""},
                                   to_query_on_dismiss=True)
    check("提交后正常回查询页: 成功弹窗关闭后回查询页仍判提交成功",
          res == "submitted", f"res={res}")

    def _row(bm, dn):
        return {"itemCode": bm, "deliveryNumber": dn, "qmsNumber": "",
                "vendorCode": "V", "organizationId": 1, "organizationCode": "X01",
                "deliveryQuantity": 1, "barcodeNumber": "B", "deliveryHeaderId": 1}

    def _run_org(mode):
        calls = {"find": 0, "set_item": [], "fill": [], "goto": [], "ledger": []}
        seq = [([_row("A", "D1"), _row("B", "D2")], 2, 1), ([_row("A", "D1")], 1, 1),
               ([_row("A", "D1"), _row("B", "D2")], 2, 1), ([_row("B", "D2")], 1, 1)]
        state = {"hs": False}

        class _Cap:
            def find(self, page, wait_s=15):
                calls["find"] += 1
                return seq[calls["find"] - 1]

        class _PageObj:
            pass

        names = ("reset_page1", "restore_required_filters", "set_inspection_filter_no",
                 "clear_item_filter", "goto_query", "set_item_filter",
                 "_wait_filtered_rows_rendered", "_select_all_rows", "_click_maintain_inspection",
                 "fill_form", "is_hs_inspection_page", "write_ledger", "_ledger_skip_row", "log")
        saved = {n: getattr(tr, n) for n in names}
        try:
            tr.reset_page1 = lambda page: None
            tr.restore_required_filters = lambda page, org: None
            tr.set_inspection_filter_no = lambda page: False
            tr.clear_item_filter = lambda page: False
            tr.goto_query = lambda page, org: calls["goto"].append(org)
            tr.set_item_filter = lambda page, bm: calls["set_item"].append(bm)
            tr._wait_filtered_rows_rendered = lambda page, bm, first_dn, listed, wait_s=6: (True, [])
            tr._select_all_rows = lambda page, listed: True
            tr._click_maintain_inspection = lambda page, bm, rows2, tried, retry: ("ok", retry)
            def _fill(page, spec, dry_run=False, submit=True):
                tag = spec.get("tag")
                calls["fill"].append(tag)
                if tag == "A":
                    state["hs"] = (mode == "fallback_flag")
                    if mode == "raise":
                        raise tr.HsInspectionRedirect("提交后页面跳转到「HS检验管理」")
                else:
                    state["hs"] = False
                return "submitted"
            tr.fill_form = _fill
            tr.is_hs_inspection_page = lambda page: state["hs"]
            tr.write_ledger = lambda row, mode="": calls["ledger"].append(row)
            tr._ledger_skip_row = lambda org, bm, rows, status: None
            tr.log = lambda *a, **k: None
            page = _PageObj()
            mats = {"A": {"mode": "fill", "rows": [], "tag": "A"},
                    "B": {"mode": "fill", "rows": [], "tag": "B"}}
            res = tr.one_order(page, _Cap(), "INV_X01", mats, dry_run=False, set_name="测试")
        finally:
            for n, v in saved.items():
                setattr(tr, n, v)
        return res, calls

    res, c = _run_org("raise")
    check("提交后跳 HS: 抛 HsInspectionRedirect 后回筛选页继续本组织下一个物料（不结束本组织）",
          res == ("B", "done") and c["set_item"] == ["A", "B"] and c["fill"] == ["A", "B"]
          and c["goto"] and c["ledger"] and c["ledger"][0][2] == "B",
          f"res={res} calls={c}")

    res, c = _run_org("fallback_flag")
    check("提交后跳 HS: 提交返回后页面已在 HS 页也回筛选页继续下一个物料（不记成功台账不切组织）",
          res == ("B", "done") and c["set_item"] == ["A", "B"] and c["fill"] == ["A", "B"]
          and c["goto"] and c["ledger"] and c["ledger"][0][2] == "B",
          f"res={res} calls={c}")


def test_platform_account():
    """编辑器平台账号输入条 + credentials 读取/保存/内存刷新回归。"""
    check("账号修改只在启动界面提供，编辑器不再重复账号输入条",
          not hasattr(se.SpecEditorApp, "_build_account_bar")
          and not hasattr(se.SpecEditorApp, "_on_save_account")
          and callable(getattr(mi._OrgPickerUI, "on_edit_account", None)))
    check("主程序启动界面返回后刷新账号警告",
          callable(getattr(mi._OrgPickerUI, "refresh_preflight_warnings", None))
          and "reload_credentials" in inspect.getsource(mi._OrgPickerUI._refresh_from_config))

    creds = TMP / "creds_account.json"
    old_cp = mi_credentials.CREDENTIALS_PATH
    old_se_cp = se.CREDENTIALS_PATH
    old_u, old_p = mi_credentials.GSC_USER, mi_credentials.GSC_PASS
    old_cu, old_cp_cli = mi_cli.GSC_USER, mi_cli.GSC_PASS
    old_env = (os.environ.get("MIDEA_GSC_USER"), os.environ.get("MIDEA_GSC_PASS"))
    try:
        os.environ.pop("MIDEA_GSC_USER", None)
        os.environ.pop("MIDEA_GSC_PASS", None)
        mi_credentials.CREDENTIALS_PATH = creds
        se.CREDENTIALS_PATH = creds
        creds.write_text(json.dumps({"username": "平台用户", "password": "平台口令"}), encoding="utf-8")
        info = mi_credentials.read_credentials(creds)
        check("read_credentials 读取明文凭据",
              info["exists"] and info["username"] == "平台用户" and info["password"] == "平台口令"
              and not info["encrypted"] and not info["decrypt_failed"])
        ok_plain, _ = mi_credentials.save_credentials("新用户", "新口令", path=creds, encrypt=False)
        doc_plain = json.loads(creds.read_text(encoding="utf-8"))
        check("save_credentials 原子写入明文凭据",
              ok_plain and doc_plain == {"username": "新用户", "password": "新口令"})
        ok_bad, _ = mi_credentials.save_credentials("", "口令", path=creds)
        check("save_credentials 拒绝空用户名/密码", ok_bad is False)
        if os.name == "nt":
            ok_enc, msg_enc = mi_credentials.save_credentials("加密用户", "加密口令", path=creds, encrypt=True)
            doc_enc = json.loads(creds.read_text(encoding="utf-8"))
            info_enc = mi_credentials.read_credentials(creds)
            check("save_credentials 按 DPAPI 加密保存且可读回",
                  ok_enc and "password" not in doc_enc and bool(doc_enc.get("password_enc"))
                  and info_enc["encrypted"] and info_enc["password"] == "加密口令", msg_enc)
            ok_keep, _ = mi_credentials.save_credentials("加密用户2", "加密口令2", path=creds, encrypt=None)
            doc_keep = json.loads(creds.read_text(encoding="utf-8"))
            check("save_credentials 默认沿用原文件 DPAPI 加密格式",
                  ok_keep and "password" not in doc_keep and doc_keep.get("username") == "加密用户2")
        creds.write_text(json.dumps({"username": "原加密", "password_enc": "坏密文"}), encoding="utf-8")
        info_bad = mi_credentials.read_credentials(creds)
        check("read_credentials 标记本机解不开的 DPAPI 密码",
              info_bad["encrypted"] and info_bad["decrypt_failed"] and info_bad["password"] == "")

        # 编辑器保存入口：写入文件并刷新同进程主程序内存凭据（启动界面关闭编辑器后直接运行即生效）
        creds.write_text(json.dumps({"username": "旧账号", "password": "旧密码"}), encoding="utf-8")
        ok_se, msg_se = se.save_platform_account("新账号", "新密码")
        doc_se = json.loads(creds.read_text(encoding="utf-8"))
        check("save_platform_account 写文件并同步内存凭据",
              ok_se and doc_se == {"username": "新账号", "password": "新密码"}
              and mi_credentials.GSC_USER == "新账号" and mi_credentials.GSC_PASS == "新密码"
              and mi_cli.GSC_USER == "新账号" and mi_cli.GSC_PASS == "新密码", msg_se)
        info_se = se.read_platform_account()
        check("read_platform_account 返回编辑器显示用账号密码",
              info_se["username"] == "新账号" and info_se["password"] == "新密码")
        check("cli 识别显式 --username/--password 参数",
              mi_cli._argv_has_option(["--username", "u"], "--username")
              and mi_cli._argv_has_option(["--password=p"], "--password")
              and not mi_cli._argv_has_option(["--gui"], "--username"))
    finally:
        mi_credentials.CREDENTIALS_PATH = old_cp
        se.CREDENTIALS_PATH = old_se_cp
        mi_credentials.GSC_USER, mi_credentials.GSC_PASS = old_u, old_p
        mi_cli.GSC_USER, mi_cli.GSC_PASS = old_cu, old_cp_cli
        for key, val in (("MIDEA_GSC_USER", old_env[0]), ("MIDEA_GSC_PASS", old_env[1])):
            if val is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = val


