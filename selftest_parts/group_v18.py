# -*- coding: utf-8 -*-
"""v18 逻辑优化自检：单物料失败跳过、校验自动重填、数值范围校验、多页自动续页、
多机防重（台账 + 共享锁）、挂机等待策略（无单短等 + 异常指数退避）、并行打散与退避、台账 mode 列。"""
from __future__ import annotations

import inspect
import json
import os
import time
import types

from selftest_parts.common import TMP, check, raises

from midea_core import form as mf
from midea_core import ledger as lg
from midea_core import parallel_run as pr
from midea_core import runner as rr
from midea_core import shared_lock as sl


def _temp_dir(name):
    d = TMP / "v18" / name
    d.mkdir(parents=True, exist_ok=True)
    return d


def test_gen_value_and_row_values():
    rng = [mf.gen_value({"hi": 6.1, "lo": 5.9, "length": 4}) for _ in range(50)]
    check("gen_value: 区间 [5.9,6.1] length=4 生成值均在区间内且长度不超限",
          all(len(x) <= 4 and 5.9 - 1e-9 <= float(x) <= 6.1 + 1e-9 for x in rng), str(rng[:5]))
    bad_hi = raises(lambda: mf.gen_value({"hi": 1234, "lo": 1000, "length": 2}), ValueError)
    check("gen_value: 整数位数超过 length 抛 ValueError（不再截断越界）", bad_hi)

    vals = mf.gen_row_values({"hi": 10.5, "lo": 10.0, "length": 4}, 5)
    check("gen_row_values: 同一行 5 个值互不相同", len(vals) == 5 and len(set(vals)) == 5, str(vals))
    same = mf.gen_row_values({"hi": 5, "lo": 5, "length": 3}, 5)
    check("gen_row_values: 区间无区分度时可安全重复（不死循环）", same == ["5.0", "5.0", "5.0", "5.0", "5.0"], str(same))


def test_check_rows_numeric_range():
    rows = [{"vals": ["1.5", "1.6"], "has": [True, True], "sel": ""}]
    spec_ok = [{"row": 1, "type": "num", "lo": 1, "hi": 2, "length": 4}]
    bad_ok = mf._check_rows(rows, spec_ok)
    check("_check_rows: 区间内的数值不误报", bad_ok == [], str(bad_ok))

    rows_out = [{"vals": ["2.5", "1.5"], "has": [True, True], "sel": ""}]
    bad_out = mf._check_rows(rows_out, spec_ok)
    check("_check_rows: 超出 [lo,hi] 的数值判 num 不一致", [b[0] for b in bad_out] == [1], str(bad_out))

    rows_len = [{"vals": ["1.55555", "1.5"], "has": [True, True], "sel": ""}]
    bad_len = mf._check_rows(rows_len, spec_ok)
    check("_check_rows: 文本长度超过 length 判不一致", [b[0] for b in bad_len] == [1], str(bad_len))

    rows_nan = [{"vals": ["abc", "1.5"], "has": [True, True], "sel": ""}]
    bad_nan = mf._check_rows(rows_nan, spec_ok)
    check("_check_rows: 非数字文本判不一致", [b[0] for b in bad_nan] == [1], str(bad_nan))


def test_verify_form_refill_once():
    spec = [{"row": 1, "type": "num", "lo": 1, "hi": 2, "length": 4},
            {"row": 2, "type": "const", "value": "500"}]
    calls = {"state": 0, "fill": [], "na": []}
    states = [
        {"openDd": 0, "rows": [{"sel": "", "vals": ["9", "1.5"], "has": [True, True]},
                               {"sel": "", "vals": ["499", "500"], "has": [True, True]}]},
        {"openDd": 0, "rows": [{"sel": "", "vals": ["1.5", "1.6"], "has": [True, True]},
                               {"sel": "", "vals": ["500", "500"], "has": [True, True]}]},
    ]
    old = (mf.form_state, mf.js_fill_row, mf.js_pick_na, mf.dismiss_modal)
    try:
        def fake_state(page):
            i = min(calls["state"], len(states) - 1)
            calls["state"] += 1
            return states[i]
        mf.form_state = fake_state
        mf.js_fill_row = lambda page, r, pairs: calls["fill"].append((r, pairs))
        mf.js_pick_na = lambda page, r: calls["na"].append(r)
        mf.dismiss_modal = lambda page, wait_s=0: True
        bad, st = mf.verify_form(object(), spec)
        check("verify_form: 数值越界/固定值错误自动重填一次后复验通过",
              bad == [] and calls["state"] == 2 and len(calls["fill"]) == 2 and len(calls["na"]) == 0,
              f"bad={bad} calls={calls}")
        # 重填后仍然不一致 -> 返回不一致项
        calls2 = {"state": 0, "fill": [], "na": []}
        mf.js_fill_row = lambda page, r, pairs: calls2["fill"].append((r, pairs))
        mf.form_state = lambda page: states[0]
        bad2, _st2 = mf.verify_form(object(), spec)
        check("verify_form: 重填一次仍不一致才判失败（不无限重试）",
              {b[0] for b in bad2} == {1, 2} and len(calls2["fill"]) == 2, str(bad2))
    finally:
        mf.form_state, mf.js_fill_row, mf.js_pick_na, mf.dismiss_modal = old


def test_loop_wait_policy():
    sleeps = []
    seq = [(True, 0), (False, 0), (False, 0)]

    def fake_batch(*a, **k):
        if seq:
            return seq.pop(0)
        raise KeyboardInterrupt

    def fake_sleep(sec):
        sleeps.append(sec)
        if len(sleeps) >= 3:
            raise KeyboardInterrupt

    args = types.SimpleNamespace(loop_interval=30, max=1)
    ok_raise = raises(lambda: rr._run_loop(None, None, {}, [], args, sleep_fn=fake_sleep,
                                           batch_fn=fake_batch, recover_fn=lambda: None), KeyboardInterrupt)
    check("挂机等待: 无单短等 10s，异常从 30s 指数退避到 60s", ok_raise and sleeps == [10.0, 30.0, 60.0], str(sleeps))

    # 间隔 1.5：无单短等 = 1.5（不超过上限）；连续异常 1.5 -> 3.0
    sleeps2 = []
    seq2 = [(True, 0), (False, 0), (False, 0)]

    def fake_batch2(*a, **k):
        if seq2:
            return seq2.pop(0)
        raise KeyboardInterrupt

    def fake_sleep2(sec):
        sleeps2.append(sec)
        if len(sleeps2) >= 3:
            raise KeyboardInterrupt

    args2 = types.SimpleNamespace(loop_interval=1.5, max=1)
    raises(lambda: rr._run_loop(None, None, {}, [], args2, sleep_fn=fake_sleep2, batch_fn=fake_batch2,
                                recover_fn=lambda: None), KeyboardInterrupt)
    check("挂机等待: 小间隔时无单等待为间隔本身、异常仍指数退避", sleeps2 == [1.5, 1.5, 3.0], str(sleeps2))


def test_ledger_mode_and_duplicate():
    tmp = _temp_dir("ledger")
    old_ledger = lg.LEDGER
    try:
        lg.LEDGER = tmp / "ledger.csv"
        lg.write_ledger(["t1", "INV_X01", "1120", "DN1,DN2", "", "submitted", "B1"], mode="submit")
        lg.write_ledger(["t2", "INV_X01", "1121", "DN3", "", "filled_dry_run", "B1"], mode="dry_run")
        lg.write_ledger(["t3", "INV_X01", "1122", "DN4", "", "skipped_unknown_material", "B1"], mode="skip")
        rows = lg.read_ledger_dicts()
        check("台账 mode 列: 写出并可回读（submit/dry_run/skip）",
              [r.get("mode") for r in rows] == ["submit", "dry_run", "skip"], str([r.get("mode") for r in rows]))
        hit = lg.delivery_already_submitted("INV_X01", "1120", ["DN1", "DN2"])
        check("多机防重: 同组织+同物料+同送货单号命中已提交台账记录", bool(hit) and hit.get("batch") == "B1", str(hit))
        check("多机防重: 干跑记录（filled_dry_run）与其它物料不算已提交",
              lg.delivery_already_submitted("INV_X01", "1121", ["DN3"]) is None
              and lg.delivery_already_submitted("INV_X01", "1122", ["DN4"]) is None
              and lg.delivery_already_submitted("INV_X07", "1120", ["DN1", "DN2"]) is None)
        check("多机防重: 空送货单号安全返回 None", lg.delivery_already_submitted("INV_X01", "1120", ["", None]) is None)
        # 旧版 7 列台账（无 mode 表头）也可读取
        old_fmt = tmp / "old.csv"
        old_fmt.write_text("time,org,itemCode,deliveryNumbers,qmsBefore,result,batch\n"
                           "2026-12-24 10:00:00,INV_X01,1120,DN9,Q,submitted,B0\n", encoding="utf-8")
        lg.LEDGER = old_fmt
        check("台账兼容: 7 列旧记录仍可判定已提交",
              bool(lg.delivery_already_submitted("INV_X01", "1120", ["DN9"])))
    finally:
        lg.LEDGER = old_ledger


def test_shared_lock():
    tmp = _temp_dir("sharedlock")
    old_env = os.environ.get("MIDEA_SHARED_LOCK_DIR")
    try:
        os.environ["MIDEA_SHARED_LOCK_DIR"] = str(tmp / "locks")
        ok1, _h1 = sl.try_acquire("INV_X01", "1120")
        ok2, holder = sl.try_acquire("INV_X01", "1120")
        check("共享锁: 首次占用成功，重复占用被拒并给出持有者", ok1 and not ok2 and sl.OWNER in holder, str(holder))
        rel = sl.release("INV_X01", "1120")
        ok3, _h3 = sl.try_acquire("INV_X01", "1120")
        check("共享锁: 释放后可再次占用", rel and ok3)
        sl.release("INV_X01", "1120")
        p = tmp / "locks" / "INV_X01__1120.lock"
        p.write_text(json.dumps({"owner": "otherhost#1", "time": time.time() - 99999}), encoding="utf-8")
        ok4, _h4 = sl.try_acquire("INV_X01", "1120", ttl_s=10)
        check("共享锁: 超过 TTL 的残留锁可被抢占", ok4)
        sl.release("INV_X01", "1120")
        # 释放别人的锁不会误删
        p.write_text(json.dumps({"owner": "otherhost#2", "time": time.time()}), encoding="utf-8")
        check("共享锁: 不会误删其它机器持有的锁", sl.release("INV_X01", "1120") is False and p.is_file())
        p.unlink()
    finally:
        if old_env is None:
            os.environ.pop("MIDEA_SHARED_LOCK_DIR", None)
        else:
            os.environ["MIDEA_SHARED_LOCK_DIR"] = old_env
    ok_unconf, _ = sl.try_acquire("INV_X01", "1120")
    check("共享锁: 未配置共享目录时直接放行（不阻塞本机）", ok_unconf is True)


def test_logic_wiring():
    rs = inspect.getsource(rr)
    ps = inspect.getsource(pr)
    check("逻辑: 单物料失败跳过并继续（_skip_material 覆盖填表/渲染/全选/维护异常）",
          "_skip_material(bm, f\"填表/校验失败" in rs
          and "_skip_material(bm, \"表格渲染校验未通过\")" in rs
          and "_skip_material(bm, \"全选结果行失败\")" in rs
          and "_skip_material(bm, \"维护送货检验提示异常\")" in rs)
    check("逻辑: 多页命中自动续页（MAX_AUTO_PAGES / more_pages / continue）",
          "MAX_AUTO_PAGES" in rs and "more_pages = " in rs and "保留筛选直接继续处理该物料剩余行" in rs)
    check("逻辑: 多机防重已接入（台账查重 + 共享锁）",
          "delivery_already_submitted(org_code, bm" in rs and "shared_lock.try_acquire(org_code, bm)" in rs
          and "shared_lock.release(org_code, bm)" in rs)
    check("逻辑: 命令行失败清单仍保留（--retry-failed 相关路径未破坏）",
          "failures.clear(org_code, bm)" in rs and "failures.record(org_code, bm" in rs)
    check("逻辑: 并行协调器支持本轮跳过物料集合（is/mark/round_skipped_count）",
          all(k in ps for k in ("def is_round_skipped", "def mark_round_skipped", "def round_skipped_count")))
    check("逻辑: 并行 worker 起始组织按 wid 打散并带空闲退避",
          "ordered_targets" in ps and "idle_backoff" in ps)


def test_v18_all():
    test_gen_value_and_row_values()
    test_check_rows_numeric_range()
    test_verify_form_refill_once()
    test_loop_wait_policy()
    test_ledger_mode_and_duplicate()
    test_shared_lock()
    test_logic_wiring()
