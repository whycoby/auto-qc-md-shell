# -*- coding: utf-8 -*-
from .common import *
from .common import _mini_cfg
import threading
import types
import re


def _fake_marker_cleanup():
    from midea_core import session_coord as sc
    sc.clear_session_ready()
    return sc


def test_v12_parallel_tabs_and_session():
    """并行标签页（主程序填表）与登录提速：参数规范化、单次预登录协调、登录页快速识别。"""
    from midea_core import constants, session, session_coord as sc, cli as cli_mod, runner as runner_mod
    import midea_inspection as mi

    clamp = constants.clamp_parallel_tabs
    check("并行标签页规范化: 默认 1、范围 1..10、非法值回落默认",
          clamp(None) == 1 and clamp("x") == 1 and clamp(0) == 1 and clamp(-3) == 1
          and clamp(1) == 1 and clamp(7) == 7 and clamp(10) == 10 and clamp(99) == 10
          and clamp(None, default=3) == 3 and clamp("bad", default=3) == 3
          and clamp(99, default=3) == 10)

    ap = cli_mod._build_arg_parser()
    a_def = ap.parse_args([])
    a_ten = ap.parse_args(["--parallel-tabs", "10"])
    check("CLI 支持 --parallel-tabs（默认 1，可设 10）并列入启动参数识别",
          a_def.parallel_tabs == 1 and a_ten.parallel_tabs == 10
          and "--parallel-tabs" in cli_mod.CLI_OPTION_NAMES
          and "--parallel-tabs" in cli_mod.USAGE_TEXT
          and "并行标签页" in cli_mod.USAGE_TEXT)

    # 会话就绪标记：写入/读取/过期/清理
    sc.clear_session_ready()
    check("会话就绪标记初始不存在", sc.session_ready_fresh() is False)
    check("写入会话就绪标记后其它标签页可立即识别", sc.mark_session_ready() is True
          and sc.session_ready_fresh() is True and "at" in (sc.read_session_ready() or {}))
    p = sc.session_marker_path()
    old_at = time.time() - 1000
    p.write_text(json.dumps({"at": old_at, "ttl": 90}), encoding="utf-8")
    check("过期的会话就绪标记不被复用", sc.session_ready_fresh() is False)
    sc.clear_session_ready()
    check("清理后会话就绪标记不存在", sc.session_ready_fresh() is False)

    # 引导登录锁：持锁期间其它等待者看到标记出现立即返回 ready，不再等满超时
    tok, status = sc.acquire_bootstrap_lock(1.0)
    check("第一个标签页/进程可获取登录引导锁", tok is not None and status == "lock")
    got = {}

    def _waiter():
        t0 = time.time()
        _tok, _st = sc.acquire_bootstrap_lock(3.0, should_reuse=sc.session_ready_fresh)
        got["status"] = _st
        got["tok"] = _tok
        got["cost"] = time.time() - t0

    try:
        th = threading.Thread(target=_waiter)
        th.start()
        time.sleep(0.15)
        sc.mark_session_ready()
        th.join(timeout=3.0)
        check("等待登录的标签页发现会话就绪后立即复用（不重复登录、不干等）",
              got.get("status") == "ready" and got.get("tok") is None
              and got.get("cost", 99) < 1.5, str(got))
        # 持锁时其它调用超时返回 timeout
        t0 = time.time()
        tok2, st2 = sc.acquire_bootstrap_lock(0.3)
        check("未等到就绪标记且锁被占用时按超时返回 timeout",
              tok2 is None and st2 == "timeout" and time.time() - t0 < 1.5, f"{tok2} {st2}")
    finally:
        if tok is not None:
            tok.release()
        sc.clear_session_ready()
    tok3, st3 = sc.acquire_bootstrap_lock(0.5)
    check("释放引导锁后可被下一个标签页获取", tok3 is not None and st3 == "lock")
    if tok3 is not None:
        tok3.release()
    sc.clear_session_ready()

    # 登录页快速识别：未登录的 /gn/#/gn/login 不再经历 15+25 秒固定等待
    class _Loc:
        def __init__(self, page, selector, text=None):
            self.page = page
            self.selector = selector
            self.text = text

        def filter(self, has_text=None):
            return _Loc(self.page, self.selector, has_text)

        @property
        def first(self):
            return self

        def _match(self, actual):
            want = self.text
            if want is None:
                return True
            if isinstance(want, str):
                return want == actual
            pat = getattr(want, "pattern", "")
            try:
                return re.search(pat, actual) is not None
            except re.error:
                return False

        def count(self):
            st = self.page.state
            if self.selector == "button:visible":
                return 1 if st == "logged_in" and self._match("进入工作台") else 0
            if self.selector == ".login-panel-tool button:visible":
                if st == "guest" and self._match("登录"):
                    return 1
                if st == "logged_in" and self._match("进入工作台"):
                    return 1
                return 0
            return 0

        def click(self, **_kw):
            if self.page.state == "logged_in":
                self.page.url = "https://gsc.midea.com/gn/gsc.html#/home"

    class _LoginPage:
        def __init__(self, state):
            self.state = state
            self.url = "https://gsc.midea.com/gn/#/gn/login"
            self.waits = 0

        def locator(self, selector):
            return _Loc(self, selector)

        def wait_for_timeout(self, ms):
            self.waits += 1
            time.sleep(0.01)

        def evaluate(self, js):
            return False

    pg_guest = _LoginPage("guest")
    t0 = time.time()
    ok_raised = False
    msg = ""
    try:
        session._enter_workbench_from_login_page(pg_guest)
    except RuntimeError as exc:
        ok_raised = True
        msg = str(exc)
    cost_guest = time.time() - t0
    check("未登录的 GSC 登录页快速抛错交给自动登录（不再等 15+25 秒）",
          ok_raised and ("未登录" in msg or "需要先登录" in msg) and cost_guest < 3.0,
          f"cost={cost_guest:.2f}s raised={ok_raised} msg={msg}")

    pg_ready = _LoginPage("logged_in")
    t0 = time.time()
    session._enter_workbench_from_login_page(pg_ready)
    cost_ready = time.time() - t0
    check("已登录面板出现「进入工作台」按钮后立即点击进入，不固定等待",
          "gsc.html" in pg_ready.url and cost_ready < 1.0 and pg_ready.waits <= 2,
          f"url={pg_ready.url} cost={cost_ready:.2f}s waits={pg_ready.waits}")

    # 主程序日志前缀/并行说明与串行兼容
    args_plan = types.SimpleNamespace(max=1, loop=False, loop_interval=30, parallel_tabs=3)
    check("运行计划日志在并行时标注并行标签页数",
          'f"（并行 {tabs} 个标签页）"' in inspect.getsource(runner_mod._log_run_targets)
          and "run_parallel_fill" in inspect.getsource(cli_mod._run_selected))
    check("调度入口：--fill-only 固定 1 个标签页，并行 >1 时走 parallel_run",
          "固定使用 1 个标签页" in inspect.getsource(cli_mod._run_selected)
          and "run_parallel_fill" in inspect.getsource(cli_mod._run_selected))


def test_v12_parallel_coordinator_and_pool():
    """主流程填表并行：共享认领/名额上限、并行执行不重复、关闭清理、挂机循环复用。"""
    import midea_core.parallel_run as pr
    from midea_core import console as mc

    # --- 协调器纯逻辑
    targets = [("O1", "S1", {"materials": {}}), ("O2", "S2", {"materials": {}})]
    coord = pr.ParallelCoordinator(targets, max_orders=2)
    check("组织名额预占严格不超 --max 上限",
          coord.try_acquire_slot("O1") is True and coord.try_acquire_slot("O1") is True
          and coord.try_acquire_slot("O1") is False)
    coord.release_slot("O1", success=True)
    coord.release_slot("O1", success=False)   # 释放第二个预占名额
    check("释放名额成功时组织完成数 +1，未达上限仍可继续认领",
          coord.done_count("O1") == 1 and coord.is_org_done("O1") is False
          and coord.try_acquire_slot("O1") is True)
    coord.release_slot("O1", success=True)
    check("达到每组织上限后不再接受新任务且不影响其它组织",
          coord.done_count("O1") == 2 and coord.is_org_done("O1") is True
          and coord.try_acquire_slot("O1") is False and coord.try_acquire_slot("O2") is True)
    coord.release_slot("O2", success=False)

    c2 = pr.ParallelCoordinator(targets, max_orders=0)
    check("同一物料同一时间只能被一个标签页认领",
          c2.try_claim("O1", "M1", 1) is True and c2.try_claim("O1", "M1", 2) is False
          and c2.has_active_claims("O1") is True)
    check("只有认领者可释放认领；兜底可释放该 worker 的全部认领",
          c2.release_claim("O1", "M1", 2) is False and c2.release_claim("O1", "M1", 1) is True
          and c2.has_active_claims("O1") is False)
    c2.try_claim("O1", "M2", 1)
    c2.try_claim("O1", "M3", 1)
    c2.try_claim("O1", "M4", 2)
    check("异常退出兜底只释放该 worker 的认领，不影响其它标签页",
          c2.release_worker_claims("O1", 1) == 2 and c2.has_active_claims("O1") is True
          and c2.try_claim("O1", "M4", 1) is False and c2.release_worker_claims("O1", 2) == 1)
    c2.mark_hs_skipped("O1", "M9")
    check("HS 跳过集合在标签页之间共享", c2.is_hs_skipped("O1", "M9") is True
          and c2.is_hs_skipped("O1", "M1") is False and c2.hs_skipped_count("O1") == 1)
    c2.add_error("O1", "errA"); c2.add_error("O1", "errB"); c2.add_error("O1", "errA")
    c2.mark_org_done("O1", reason="skip")
    c2.mark_org_done("O2", reason="skip")
    check("汇总按组织顺序输出完成数与异常信息",
          c2.summary() == [("O1", "S1", 0, "errA；errB"), ("O2", "S2", 0, "")], str(c2.summary()))

    # --- 并行池：假会话 + 假 one_order
    old_ensure, old_goto, old_base = pr.ensure_chrome, pr.goto_query, pr.ensure_filter_baseline
    pr.ensure_chrome = lambda: None
    pr.goto_query = lambda page, org: None
    pr.ensure_filter_baseline = lambda page: None
    sessions = []
    sess_lock = threading.Lock()

    class FakeSession:
        def __init__(self, wid, args):
            self.wid = wid
            self.args = args
            self.page = object()
            self.cap = object()
            self.closed = False
            with sess_lock:
                sessions.append(self)

        def open(self):
            return self

        def recover(self):
            pass

        def close(self):
            self.closed = True

    def run_scenario(materials_by_org, workers_n, max_orders, targets_def, sleep_s=0.04):
        done = set()
        active = {"now": 0, "max": 0}
        lk = threading.Lock()

        def fake_one_order(page, cap, org, mats, dry_run, set_name="", coord=None, worker_id=""):
            with lk:
                cands = [m for m in materials_by_org[org] if (org, m) not in done]
            if not cands:
                return None, "empty"
            picked = None
            for c in cands:
                if coord.try_claim(org, c, worker_id):
                    picked = c
                    break
            if picked is None:
                if coord.has_active_claims(org):
                    return None, "busy"
                return None, "empty"
            with lk:
                active["now"] += 1
                active["max"] = max(active["max"], active["now"])
            time.sleep(sleep_s)
            with lk:
                active["now"] -= 1
                done.add((org, picked))
            return picked, "done"

        args = types.SimpleNamespace(max=max_orders, dry_run=False, username="", password="")
        pool = pr.ParallelFillPool(workers_n, targets_def, {}, args,
                                   session_factory=lambda wid: FakeSession(wid, args),
                                   one_order_fn=fake_one_order)
        try:
            pool.start()
            summary = pool.run_round()
            return summary, done, active["max"]
        finally:
            pool.close()

    try:
        mats = {"O1": ["A", "B", "C", "D", "E"]}
        tdefs = [("O1", "S1", {"materials": {}})]
        summary, done, max_active = run_scenario(mats, 3, 0, tdefs)
        check("3 个标签页并行处理同一组织：所有物料恰好处理一次且确实并行",
              summary == [("O1", "S1", 5, "")] and len(done) == 5 and max_active >= 2,
              f"summary={summary} done={sorted(done)} max_active={max_active}")

        mats2 = {"O1": ["A", "B", "C", "D", "E"], "O2": ["X", "Y"]}
        tdefs2 = [("O1", "S1", {"materials": {}}), ("O2", "S2", {"materials": {}})]
        summary2, done2, max_active2 = run_scenario(mats2, 3, 1, tdefs2)
        check("每个组织 --max 由所有标签页共享：多组织时各组织严格只完成 1 单并可跨组织并行",
              summary2 == [("O1", "S1", 1, ""), ("O2", "S2", 1, "")]
              and len(done2) == 2 and max_active2 >= 2,
              f"summary={summary2} done={sorted(done2)} max_active={max_active2}")

        with sess_lock:
            all_closed = all(s.closed for s in sessions) and len(sessions) == 6
        check("并行池结束/关闭时统一关闭全部专用标签页会话",
              all_closed and len(sessions) == 6 and "def close" in inspect.getsource(pr.ParallelFillPool))
    finally:
        pr.ensure_chrome, pr.goto_query, pr.ensure_filter_baseline = old_ensure, old_goto, old_base

    # --- 挂机循环：有单立即下一轮；Ctrl+C 停止
    class _LoopPool:
        workers = 2
        def __init__(self):
            self.calls = 0
            self.rounds = []
        def run_round(self):
            self.calls += 1
            if self.calls == 1:
                return [("O1", "S1", 2, "")]
            self.rounds.append(self.calls)
            raise KeyboardInterrupt

    fp = _LoopPool()
    slept = []
    args_loop = types.SimpleNamespace(loop_interval=5, max=0, quiet=True)
    raised = False
    try:
        pr.run_parallel_loop(fp, {}, [("O1", "S1", {})], args_loop, sleep_fn=lambda s: slept.append(s))
    except KeyboardInterrupt:
        raised = True
    check("并行挂机复用同一组标签页：有处理立即进入下一轮，Ctrl+C 手动停止且无单时不睡",
          raised and fp.calls == 2 and slept == []
          and "挂机模式" in inspect.getsource(pr.run_parallel_loop)
          and "run_parallel_fill" in inspect.getsource(pr))


def test_v12_picker_editor_and_v12_logging():
    """启动界面并行标签页选择、编辑器并行上限 1..10、日志线程前缀。"""
    import midea_inspection as mi
    from midea_core import constants, session_coord as sc
    import spec_editor as se

    class _FakeVar:
        def __init__(self, v):
            self._v = v
        def get(self):
            return self._v
        def set(self, v):
            self._v = v

    class _FakeWidget:
        def __init__(self):
            self.cfg = {"state": "normal"}
            self.text = ""
        def cget(self, k):
            return self.cfg.get(k, "")
        def config(self, **kw):
            self.cfg.update(kw)
        def set(self, v):
            self.text = v

    # 启动界面：并行标签页选择 1..10，默认 1；调试填表固定 1
    ui = object.__new__(mi._OrgPickerUI)
    ui.run_btn = {"state": "normal"}
    ui.allowed = ["INV_X01"]
    ui.vars_by_org = {"INV_X01": _FakeVar(True)}
    ui.interactive = True
    ui.init_parallel = 1
    ui.init_mode = "live"
    ui.init_max = 1
    ui.mode_var = _FakeVar("live")
    ui.max_var = _FakeVar(1)
    ui.item_var = _FakeVar("")
    ui.loop_var = _FakeVar(False)
    ui.parallel_var = _FakeVar("4")
    ui.result = {"orgs": None}
    ui.config = {"sets": {}, "orgs": {}}
    destroyed = []
    ui.root = types.SimpleNamespace(destroy=lambda: destroyed.append(1))
    check("启动界面并行标签页可选 1..10 并正确解析，非法值夹紧",
          ui.cur_parallel() == 4 and ui.cur_parallel() == 4
          and (setattr(ui.parallel_var, "_v", "10") or ui.cur_parallel() == 10)
          and (setattr(ui.parallel_var, "_v", "99") or ui.cur_parallel() == 10)
          and (setattr(ui.parallel_var, "_v", "0") or ui.cur_parallel() == 1)
          and (setattr(ui.parallel_var, "_v", "bad") or ui.cur_parallel() == 1))
    ui.parallel_var.set("4")
    ui.on_run()
    check("启动界面点开始运行：结果携带所选并行标签页数",
          ui.result.get("parallel_tabs") == 4 and ui.result.get("orgs") == ["INV_X01"]
          and bool(destroyed), str(ui.result))

    ui_fill = object.__new__(mi._OrgPickerUI)
    ui_fill.run_btn = {"state": "normal"}
    ui_fill.allowed = ["INV_X01"]
    ui_fill.vars_by_org = {"INV_X01": _FakeVar(True)}
    ui_fill.interactive = True
    ui_fill.init_parallel = 1
    ui_fill.mode_var = _FakeVar("fill")
    ui_fill.max_var = _FakeVar(1)
    ui_fill.item_var = _FakeVar("123456")
    ui_fill.loop_var = _FakeVar(False)
    ui_fill.parallel_var = _FakeVar("5")
    ui_fill.result = {"orgs": None}
    ui_fill.config = {"sets": {}, "orgs": {}}
    ui_fill.root = types.SimpleNamespace(destroy=lambda: None)
    check("调试填表模式强制并行标签页为 1", ui_fill.cur_parallel() == 1)
    ui_fill.on_run()
    check("调试填表结果 parallel_tabs 为 1（忽略界面选择）",
          ui_fill.result.get("parallel_tabs") == 1 and ui_fill.result.get("fill_only") == "123456",
          str(ui_fill.result))

    # 并行界面控件源码检查
    picker_src = "\n".join(
        (HERE / "midea_core" / name).read_text(encoding="utf-8")
        for name in ("picker.py", "picker_ui.py")
    )
    check("启动界面提供「并行标签页」只读下拉（1..10，默认 1）",
          'text="并行标签页"' in picker_src and "PARALLEL_TABS_MAX + 1" in picker_src
          and "on_parallel_change" in picker_src and "默认 1（串行）" in picker_src)

    # _launch_gui_flow 把并行选择带入 args.parallel_tabs（越界会夹紧）
    from midea_core import cli as mi_cli
    cfg = _mini_cfg()
    old_pick, old_stdout = mi_cli.pick_launch, mi_console._STDOUT_USABLE
    from midea_core import run_window as _mi_rw
    old_start_rw = _mi_rw.start_run_window
    try:
        mi_cli.pick_launch = lambda config, parallel_tabs=1: {
            "orgs": ["INV_X01"], "dry_run": False, "max": 1, "fill_only": "", "loop": False,
            "parallel_tabs": 6, "config": config}
        _mi_rw.start_run_window = lambda mode_text="", start_dt=None, log_path=None: None
        mi_console._STDOUT_USABLE = True
        args_gl = types.SimpleNamespace()
        orgs_gl, _cfg = mi._launch_gui_flow(cfg, args_gl, [], False)
    finally:
        mi_cli.pick_launch, mi_console._STDOUT_USABLE = old_pick, old_stdout
        _mi_rw.start_run_window = old_start_rw
    check("_launch_gui_flow 把启动界面的并行标签页数带入 args.parallel_tabs",
          orgs_gl == ["INV_X01"] and args_gl.parallel_tabs == 6, f"{getattr(args_gl, 'parallel_tabs', None)}")
    sc.clear_session_ready()

    # 编辑器并行上限扩到 10（默认 1）
    check("编辑器并行标签页上限扩为 10，默认 1",
          se.ITEMS_PARALLEL_MIN == 1 and se.ITEMS_PARALLEL_MAX == 10 and se.ITEMS_PARALLEL_DEFAULT == 1
          and se._clamp_parallel_tabs(10) == 10 and se._clamp_parallel_tabs(11) == 10
          and se._clamp_parallel_tabs(0) == 1 and se._clamp_parallel_tabs("bad") == 1)
    src_ctx = inspect.getsource(se.ItemsPanel._build_fetch_ctx)
    check("编辑器右栏下拉选项按 ITEMS_PARALLEL_MAX 生成且提示最多 10",
          "ITEMS_PARALLEL_MAX + 1" in src_ctx and "最多 10" in src_ctx and "width=4" in src_ctx)

    # 日志线程前缀：并行标签页日志可区分来源且不串行阻塞
    from midea_core import console as mc
    mc.set_log_prefix("[标签7] ")
    pref = mc._current_log_prefix()
    mc.set_log_prefix("")
    check("日志支持按线程设置标签页前缀，避免并行日志混淆",
          pref == "[标签7] " and mc._current_log_prefix() == "")

    # CLI 批量 worker 使用协调登录（单次预登录）
    cli_src = (HERE / "midea_core" / "cli.py").read_text(encoding="utf-8")
    check("编辑器批量拉取子进程改用 coordinated_prepare_session 共享预登录",
          "coordinated_prepare_session(page, args.username, args.password)" in cli_src
          and "def coordinated_prepare_session" in (HERE / "midea_core" / "session.py").read_text(encoding="utf-8"))