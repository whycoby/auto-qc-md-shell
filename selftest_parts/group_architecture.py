# -*- coding: utf-8 -*-
from .common import *


def test_architecture():
    """全新版模块化架构检查：midea_core 包结构、入口薄层化、职责归属与兼容层。"""
    import midea_core
    from midea_core import query as mi_query

    expected_mods = {
        "paths", "constants", "console", "credentials", "config", "browser", "dialogs",
        "query", "history", "form", "ledger", "platform_items", "session", "runner",
        "picker", "cli",
    }
    check("midea_core 包模块齐全且全部可导入",
          expected_mods <= set(midea_core.__all__)
          and all(hasattr(midea_core, n) for n in expected_mods),
          str(sorted(set(midea_core.__all__) - expected_mods)))

    entry_src = (HERE / "midea_inspection.py").read_text(encoding="utf-8")
    entry_lines = len(entry_src.splitlines())
    check("midea_inspection.py 为薄入口（<=120 行）并委托 midea_core.bootstrap.run",
          entry_lines <= 120 and "from midea_core import bootstrap" in entry_src
          and "bootstrap.run()" in entry_src,
          f"lines={entry_lines}")

    owners = {
        "connect": "midea_core.browser", "dismiss_dialogs": "midea_core.dialogs",
        "clear_filter": "midea_core.query", "QueryCapture": "midea_core.query",
        "find_inspection_url_in_history": "midea_core.history",
        "fill_form": "midea_core.form", "write_ledger": "midea_core.ledger",
        "open_inspection_page": "midea_core.platform_items",
        "prepare_session": "midea_core.session", "one_order": "midea_core.runner",
        "_run_loop": "midea_core.runner", "_OrgPickerUI": "midea_core.picker_ui",
        "main": "midea_core.cli",
    }
    wrong = [f"{n}->{inspect.getmodule(getattr(mi, n)).__name__}" for n, want in owners.items()
             if inspect.getmodule(getattr(mi, n)).__name__ != want]
    check("核心函数/类分别归属独立模块", not wrong, str(wrong))

    old_default = mi_query._DEFAULT_DATES
    try:
        mi_query._DEFAULT_DATES = ("2000-01-01", "2000-01-02")
        dynamic_ok = mi._DEFAULT_DATES == ("2000-01-01", "2000-01-02")
    finally:
        mi_query._DEFAULT_DATES = old_default
    check("入口兼容层实时转发子模块状态（不复制运行状态）", dynamic_ok)

    pkg_dir = HERE / "midea_core"
    back_refs = [p.name for p in pkg_dir.glob("*.py")
                 if "import midea_inspection" in p.read_text(encoding="utf-8")]
    check("midea_core 各模块不反向依赖旧单文件入口", back_refs == [], str(back_refs))

    line_counts = {p.name: len(p.read_text(encoding="utf-8").splitlines())
                   for p in pkg_dir.glob("*.py")}
    check("单模块规模可控（最大模块 <=1200 行，模块数 >=15）",
          max(line_counts.values()) <= 1200 and len(line_counts) >= 15,
          f"max={max(line_counts.items(), key=lambda kv: kv[1])}")

    build_ps1 = HERE / "scripts" / "build.ps1"
    if build_ps1.exists():
        ps_src = build_ps1.read_text(encoding="utf-8")
        m = re.search(r"foreach \(\$f in @\((.*?)\)\)", ps_src, re.S)
        listed = set(re.findall(r"'([^']+\.py)'", m.group(1))) if m else set()
        missing = sorted({p.name for p in HERE.glob("*.py")} - {"selftest.py"} - listed)
        check("打包脚本 payload 清单覆盖根目录全部 .py 文件", not missing, str(missing))


def test_speed_optimizations():
    """提速优化回归：条件等待、弹窗链式观察窗口、数值/NA 批量填表、查询页就绪不空等。"""
    import contextlib
    import io
    from midea_core import dialogs as mi_dialogs, form as mi_form, query as mi_query

    class _WP:
        def __init__(self, mode="ok"):
            self.mode = mode
            self.evals = 0
            self.waits = 0
            self.nav_done = False
        def wait_for_function(self, js, timeout=None):
            if self.mode == "timeout":
                raise TimeoutError("Timeout 50ms exceeded")
            if self.mode == "nav" and not self.nav_done:
                self.nav_done = True
                raise RuntimeError("Execution context was destroyed, most likely because of a navigation")
            return True
        def evaluate(self, js):
            self.evals += 1
            return self.evals >= 2
        def wait_for_timeout(self, ms):
            self.waits += 1

    p_ok = _WP("ok")
    check("提速: wait_for_condition 条件满足立即返回", mi_dialogs.wait_for_condition(p_ok, "() => true", 1.0) is True and p_ok.evals == 0)
    p_nav = _WP("nav")
    check("提速: wait_for_condition 页面切换异常按剩余时间重试成功",
          mi_dialogs.wait_for_condition(p_nav, "() => true", 1.0) is True and p_nav.waits == 1)
    class _WPFallback:
        def __init__(self):
            self.evals = 0
            self.waits = 0
        def evaluate(self, js):
            self.evals += 1
            return self.evals >= 2
        def wait_for_timeout(self, ms):
            self.waits += 1

    p_fb = _WPFallback()
    check("提速: wait_for_condition 无 wait_for_function 时回退 evaluate 轮询",
          mi_dialogs.wait_for_condition(p_fb, "() => true", 1.0) is True and p_fb.evals == 2 and p_fb.waits == 1)

    class _VL:
        def __init__(self, vals):
            self.vals = iter(vals)
            self.last = ""
        def input_value(self):
            try:
                self.last = next(self.vals)
            except StopIteration:
                pass
            return self.last

    class _VP:
        def __init__(self):
            self.waits = 0
        def wait_for_timeout(self, ms):
            self.waits += 1

    vp = _VP()
    check("提速: _wait_input_value 值变化后立即返回",
          mi_query._wait_input_value(vp, _VL(["", "X01"]), "X01", 2.0) is True and vp.waits == 1)

    # dismiss_modal: wait_s 只等首个提示框出现；关掉后立即复查并返回，不再固定等链式窗口
    class _FakeTime:
        def __init__(self):
            self.t = 100.0
        def time(self):
            return self.t
        def perf_counter(self):
            return self.t
        def sleep(self, sec):
            self.t += sec

    ft = _FakeTime()
    modal_seq = [
        [{"text": "填写数据一样", "buttons": ["确定"]}],
        [{"text": "紧接着的提示", "buttons": ["确定"]}],
    ]
    wait_args = []
    clicks = []
    old_time, old_dd = mi_form.time, mi_form.dismiss_dialogs
    old_vm, old_click = mi_form._visible_modals, mi_form._click_modal_button
    old_gone, old_wfc = mi_form._wait_modals_gone, mi_form.wait_for_condition
    try:
        mi_form.time = ft
        mi_form.dismiss_dialogs = lambda page: None
        mi_form._visible_modals = lambda page: (modal_seq.pop(0) if modal_seq else [])
        mi_form._click_modal_button = lambda page, raw, norm: clicks.append(raw) or True
        mi_form._wait_modals_gone = lambda page, timeout_s=1.2, prev_count=None: True
        def _fake_wfc(page, js, timeout_s=0.0, poll_ms=40):
            wait_args.append(timeout_s)
            ft.t += timeout_s
            return False
        mi_form.wait_for_condition = _fake_wfc
        res_modal = mi_form.dismiss_modal(object(), wait_s=mi_form.CONST_MODAL_WAIT_S)
    finally:
        mi_form.time, mi_form.dismiss_dialogs = old_time, old_dd
        mi_form._visible_modals, mi_form._click_modal_button = old_vm, old_click
        mi_form._wait_modals_gone, mi_form.wait_for_condition = old_gone, old_wfc
    check("提速: dismiss_modal 关掉提示框后立即返回（已有下一个就接着关，不空等链式窗口）",
          res_modal is True and clicks == ["确定", "确定"] and wait_args == [] and ft.t == 100.0
          and not hasattr(mi_form, "MODAL_CHAIN_WAIT_S"),
          f"res={res_modal} clicks={clicks} waits={wait_args} t={ft.t}")

    # dismiss_dialogs: 关闭后不再固定 sleep；已退场立即返回，仍可见时条件等待退场
    class _DismissPage:
        def __init__(self, states):
            self.states = list(states)
            self.waits = []
            self.closed = 0
        def evaluate(self, script, arg=None):
            if script is mi_dialogs.DIALOG_GUARD_JS:
                return "installed"
            if script is mi_dialogs._DISMISS_STATE_JS:
                return self.states.pop(0) if self.states else {
                    "guard": True, "drained": [], "notice": "",
                    "noticeVisible": False, "todoVisible": False, "visible": []}
            if script is mi_dialogs._CLOSE_TOP_MD_JS:
                self.closed += 1
                return "弹窗%d" % self.closed
            raise AssertionError("意外的 evaluate 脚本")
        def add_init_script(self, script):
            return None
        def wait_for_function(self, js, timeout=None):
            self.waits.append((js, timeout))
            return True
        def wait_for_timeout(self, ms):
            self.waits.append(("sleep", ms))

    def _run_dismiss(states):
        page = _DismissPage(states)
        mi_dialogs._GUARD_INIT_PAGES.discard(id(page))
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                mi_dialogs.dismiss_dialogs(page)
        finally:
            mi_dialogs._GUARD_INIT_PAGES.discard(id(page))
        return page, buf.getvalue()

    base = {"guard": True, "drained": [], "notice": "", "noticeVisible": False,
            "todoVisible": False, "visible": []}
    p_done, out_done = _run_dismiss([
        dict(base, drained=[{"title": "重点事项待办"}]),
    ])
    check("提速: 守卫已自动关掉待办框且已退场时 dismiss_dialogs 0 等待",
          p_done.waits == [] and "已关闭弹窗(自动)" in out_done,
          f"waits={p_done.waits} out={out_done[:60]}")

    p_todo, _ = _run_dismiss([
        dict(base, drained=[{"title": "重点事项待办"}], todoVisible=True),
        dict(base),
    ])
    check("提速: 待办框仍在退场动画时只按条件等待其消失（不固定 sleep）",
          len(p_todo.waits) == 1 and 700 <= p_todo.waits[0][1] <= 800
          and "重点事项待办" in p_todo.waits[0][0],
          f"waits={[(x[0][:30], x[1]) for x in p_todo.waits]}")

    p_notice, out_notice = _run_dismiss([
        dict(base, notice="通知公告", noticeVisible=True),
        dict(base),
    ])
    check("提速: 通知弹窗关闭后按条件等其退场（已消失立即继续）",
          len(p_notice.waits) == 1 and 700 <= p_notice.waits[0][1] <= 800
          and "通知" in p_notice.waits[0][0] and "已关闭通知弹窗" in out_notice,
          f"waits={[(x[0][:30], x[1]) for x in p_notice.waits]}")

    p_md, out_md = _run_dismiss([
        dict(base, visible=["弹窗A", "弹窗B"]),
        dict(base, visible=["弹窗B"]),
        dict(base),
    ])
    check("提速: 叠加 md-dialog 逐个立即关闭（每次只条件等被关的那个退场）",
          p_md.closed == 2 and len(p_md.waits) == 2
          and 1400 <= p_md.waits[0][1] <= 1500 and "< 2" in p_md.waits[0][0]
          and 1400 <= p_md.waits[1][1] <= 1500 and "< 1" in p_md.waits[1][0]
          and not any(x[0] == "sleep" for x in p_md.waits)
          and out_md.count("已关闭弹窗") == 2,
          f"closed={p_md.closed} waits={[(x[0][:30], x[1]) for x in p_md.waits]}")

    class _FillPage:
        def __init__(self):
            self.calls = []
        def evaluate(self, script, arg=None):
            if "pickOne" in script:
                self.calls.append(("na", list(arg)))
                return {"ok": True, "results": [{"row": r, "attempt": 1} for r in (arg or [])]}
            if "HTMLInputElement" in script:
                self.calls.append(("fill", json.loads(json.dumps(arg))))
                return None
            self.calls.append(("other", script[:30]))
            return None

    fp = _FillPage()
    modal_calls = []
    old_dd_f = mi_form.dismiss_dialogs
    old_dm_f = mi_form.dismiss_modal
    try:
        mi_form.dismiss_dialogs = lambda page: None
        mi_form.dismiss_modal = lambda page, **kw: modal_calls.append(kw)
        specs = [
            {"row": 1, "type": "num", "lo": 1, "hi": 2, "length": 3},
            {"row": 2, "type": "num", "lo": 1, "hi": 2, "length": 3},
            {"row": 3, "type": "na"},
            {"row": 4, "type": "na"},
            {"row": 5, "type": "const", "value": "500"},
            {"row": 6, "type": "num", "lo": 1, "hi": 2, "length": 3},
            {"row": 8, "type": "na"},
        ]
        with contextlib.redirect_stdout(io.StringIO()):
            mi_form._fill_spec_rows(fp, specs, 6)
    finally:
        mi_form.dismiss_dialogs = old_dd_f
        mi_form.dismiss_modal = old_dm_f
    fill_calls = [c for c in fp.calls if c[0] == "fill"]
    na_calls = [c for c in fp.calls if c[0] == "na"]
    check("提速: 连续数值行合并为一次 evaluate 批量填写",
          len(fill_calls) == 2 and [x[0] for x in fill_calls[0][1]] == [1, 2]
          and len(fill_calls[0][1][0][1]) == 5,
          f"fill_calls={len(fill_calls)} {fp.calls}")
    check("提速: 连续 NA 行合并为一次 evaluate 顺序选择",
          len(na_calls) == 1 and na_calls[0][1] == [3, 4],
          f"na_calls={na_calls}")
    check("提速: 连续的固定值行与数值行合并为同一批 evaluate 写入，固定值提示框仍传 wait_s，页面无此行跳过",
          len(fill_calls) == 2
          and fill_calls[1][1][0] == [5, [[13, "500"], [14, "500"], [15, "500"], [16, "500"], [17, "500"]]]
          and fill_calls[1][1][1][0] == 6
          and any(kw.get("wait_s") == mi_form.CONST_MODAL_WAIT_S for kw in modal_calls)
          and len(modal_calls) == 3,
          f"fill_calls={fill_calls} modal_calls={modal_calls}")

    class _BadNaPage:
        def evaluate(self, script, arg=None):
            return {"ok": False, "row": 4, "err": "no row"}

    msg_na = ""
    old_dd_n = mi_form.dismiss_dialogs
    mi_form.dismiss_dialogs = lambda page: None
    try:
        try:
            mi_form.js_pick_na_rows(_BadNaPage(), [3, 4])
        except RuntimeError as exc:
            msg_na = str(exc)
    finally:
        mi_form.dismiss_dialogs = old_dd_n
    check("提速: NA 批量失败时指出具体行号", "第 4 行 NA 选择失败" in msg_na and "no row" in msg_na, msg_na)

    fp2 = _FillPage()
    mi_form.dismiss_dialogs = lambda page: None
    try:
        mi_form.js_fill_row(fp2, 5, [[13, "1"]])
    finally:
        mi_form.dismiss_dialogs = old_dd_n
    check("提速: js_fill_row 单行包装仍复用批量 evaluate",
          fp2.calls == [("fill", [[5, [[13, "1"]]]])], str(fp2.calls))

    class _CountLoc:
        def count(self):
            return 1

    class _GotoPage:
        url = "https://gsc.midea.com/gn/gsc.html#/purchaseDistribution/deliveryOrderQuery"
        def __init__(self):
            self.waits = 0
        def locator(self, sel):
            return _CountLoc()
        def wait_for_selector(self, sel, timeout=None):
            return None
        def wait_for_timeout(self, ms):
            self.waits += 1

    gp = _GotoPage()
    old_qw, old_qd = mi_query.wait_for_condition, mi_query.dismiss_dialogs
    try:
        mi_query.wait_for_condition = lambda page, js, timeout_s=5.0, poll_ms=40: True
        mi_query.dismiss_dialogs = lambda page: None
        mi_query.goto_query(gp, "INV_X01")
    finally:
        mi_query.wait_for_condition, mi_query.dismiss_dialogs = old_qw, old_qd
    check("提速: goto_query 已就绪时不再固定等待 600ms", gp.waits == 0, f"waits={gp.waits}")


