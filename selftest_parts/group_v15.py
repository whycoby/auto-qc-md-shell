# -*- coding: utf-8 -*-
"""v15：5 标签页挂机实跑回归——挂机轮数上限、单标签页故障隔离与空轮误报修复自检。"""
from .common import *
import threading


def test_v15_loop_rounds_and_worker_resilience():
    """--loop-rounds 有界挂机；单标签页恢复/异常只跳过自己，不再拖垮整轮；全员不可用时报错不误报无单。"""
    from midea_core import cli as cli_mod
    from midea_core import runner
    import midea_core.parallel_run as pr

    # 1) CLI 解析与 _loop_rounds_of 归一
    ap = cli_mod._build_arg_parser()
    a = ap.parse_args(["--cli", "--loop", "--loop-rounds", "5", "--loop-interval", "5",
                       "--parallel-tabs", "5", "--max", "1", "--org", "INV_X01,INV_X02"])
    check("CLI 支持 --loop-rounds 解析并保留挂机/并行参数",
          a.loop is True and a.loop_rounds == 5 and a.loop_interval == 5.0
          and a.parallel_tabs == 5 and a.max == 1
          and "--loop-rounds" in cli_mod.CLI_OPTION_NAMES,
          f"loop={a.loop} rounds={a.loop_rounds} interval={a.loop_interval} tabs={a.parallel_tabs}")
    check("--loop-rounds 缺省/非法/负数均按 0（不限轮数）处理",
          runner._loop_rounds_of(types.SimpleNamespace()) == 0
          and runner._loop_rounds_of(types.SimpleNamespace(loop_rounds="bad")) == 0
          and runner._loop_rounds_of(types.SimpleNamespace(loop_rounds=-2)) == 0
          and runner._loop_rounds_of(types.SimpleNamespace(loop_rounds=3)) == 3)

    # 2) 串行挂机 _run_loop 达到设定轮数自动结束，不再等待间隔
    calls, slept = [], []

    def fake_batch(*_a, **_k):
        calls.append(len(calls) + 1)
        return True, 1

    args_s = types.SimpleNamespace(loop=True, loop_interval=30, loop_rounds=3)
    runner._run_loop(None, None, {}, [("O1", "S1", {"materials": {}})], args_s,
                     sleep_fn=slept.append, batch_fn=fake_batch, recover_fn=lambda: None)
    check("串行挂机 --loop-rounds 3 轮后自动正常结束且不空等",
          len(calls) == 3 and slept == [],
          f"calls={len(calls)} slept={slept}")

    # 3) 并行挂机 run_parallel_loop 达到设定轮数自动结束，不再等待间隔
    class _BoundedPool:
        workers = 5

        def __init__(self):
            self.calls = 0

        def run_round(self):
            self.calls += 1
            return [("O1", "S1", 1, ""), ("O2", "S2", 0, "")]

    fp = _BoundedPool()
    slept2 = []
    args_p = types.SimpleNamespace(loop=True, loop_interval=30, loop_rounds=2)
    pr.run_parallel_loop(fp, {}, [("O1", "S1", {}), ("O2", "S2", {})], args_p,
                         sleep_fn=slept2.append)
    check("并行挂机 --loop-rounds 2 轮后自动正常结束、跨组织合计完成数正确且不空等",
          fp.calls == 2 and slept2 == []
          and "并行挂机已达到设定轮数" in inspect.getsource(pr.run_parallel_loop),
          f"calls={fp.calls} slept={slept2}")

    # --- 并行池故障隔离（假会话/假 one_order）
    old_ensure, old_goto, old_base = pr.ensure_chrome, pr.goto_query, pr.ensure_filter_baseline
    old_log, old_rec = pr.log, pr.record_error
    logs = []
    pr.ensure_chrome = lambda: None
    pr.goto_query = lambda page, org: None
    pr.ensure_filter_baseline = lambda page: None
    pr.log = lambda msg, *a, **k: logs.append(str(msg))
    pr.record_error = lambda *a, **k: None
    tdefs = [("O1", "S1", {"materials": {"A": {}}}), ("O2", "S2", {"materials": {"B": {}}})]

    class FakeSession:
        def __init__(self, wid, mode="good"):
            self.wid = wid
            self.mode = mode
            self.page = object()
            self.cap = object()
            self.closed = False

        def open(self):
            return self

        def recover(self):
            if self.mode == "recover_fail":
                raise RuntimeError(f"session down {self.wid}")

        def close(self):
            self.closed = True

    def make_one_order():
        lock = threading.Lock()
        done = set()

        def one_order(page, cap, org, mats, dry_run, set_name="", coord=None, worker_id=""):
            mat = next(iter(mats))
            with lock:
                if (org, mat) in done:
                    return None, "empty"
                done.add((org, mat))
            return mat, "done"

        return one_order

    def run_pool(pool):
        try:
            pool.start()
            summary = pool.run_round()
            return summary
        finally:
            pool.close()

    try:
        # 4) 一个标签页会话恢复失败：只跳过它自己，其余标签页完成全部组织，不把整个组织记成异常
        logs.clear()
        sargs = types.SimpleNamespace(max=1, dry_run=False, username="", password="")
        modes = {1: "recover_fail", 2: "good"}
        pool_a = pr.ParallelFillPool(2, tdefs, {}, sargs,
                                     session_factory=lambda wid: FakeSession(wid, modes.get(wid, "good")),
                                     one_order_fn=make_one_order())
        summary_a = run_pool(pool_a)
        ok_a, done_a = pr._summary_ok_done(summary_a)
        check("单个标签页恢复会话失败只跳过本轮自身，其它标签页继续完成全部组织（不再拖垮整轮）",
              ok_a is True and summary_a == [("O1", "S1", 1, ""), ("O2", "S2", 1, "")]
              and any("本标签页本轮跳过" in ln for ln in logs),
              f"summary={summary_a} logs={logs[-3:]}")

        # 5) 全部标签页恢复失败：不能误报“没有待处理单据”，应带出未完成原因供挂机重试
        logs.clear()
        pool_b = pr.ParallelFillPool(2, tdefs, {}, sargs,
                                     session_factory=lambda wid: FakeSession(wid, "recover_fail"),
                                     one_order_fn=make_one_order())
        summary_b = run_pool(pool_b)
        ok_b, done_b = pr._summary_ok_done(summary_b)
        check("全部标签页都不可用时汇总标记异常且不误报无待处理单据",
              ok_b is False and done_b == 0
              and all("本轮没有可用标签页完成该组织" in e and "RuntimeError" in e
                      for _o, _s, _d, e in summary_b),
              f"summary={summary_b}")

        # 6) 某个标签页发生意外异常：不得把其它未完成组织全标成失败，健康标签页照常完成
        logs.clear()

        class _CrashOnePool(pr.ParallelFillPool):
            def _worker_round(self, wid, session, coord):
                if wid == 1:
                    raise RuntimeError("unexpected boom")
                return super()._worker_round(wid, session, coord)

        pool_c = _CrashOnePool(2, tdefs, {}, sargs,
                               session_factory=lambda wid: FakeSession(wid, "good"),
                               one_order_fn=make_one_order())
        summary_c = run_pool(pool_c)
        ok_c, done_c = pr._summary_ok_done(summary_c)
        check("单个标签页意外异常只记录自身错误，健康标签页继续完成剩余组织（避免整轮误判失败）",
              ok_c is True and summary_c == [("O1", "S1", 1, ""), ("O2", "S2", 1, "")]
              and any("本轮跳过" in ln and "unexpected boom" in ln for ln in logs),
              f"summary={summary_c} logs={logs[-3:]}")
    finally:
        pr.ensure_chrome, pr.goto_query, pr.ensure_filter_baseline = old_ensure, old_goto, old_base
        pr.log, pr.record_error = old_log, old_rec

    # 7) 空结果日志不再重复输出两条“本轮结束”
    src_one = inspect.getsource(runner.one_order)
    check("筛选无结果时只由上层打印一次“本轮结束”，避免重复日志",
          'log("筛选无结果")' in src_one and "筛选无结果，本轮结束" not in src_one)