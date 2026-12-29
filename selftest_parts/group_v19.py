# -*- coding: utf-8 -*-
"""v19 筛选/填表提效回归：跳过按物料再查、物料码/表头 JS 直填与回退、num+const 合并批、
写入回读校验快路径、多页续页保留筛选、无数据物料本轮记忆、并行协调器 no_data。"""
from __future__ import annotations

import inspect

from selftest_parts.common import check

from midea_core import form as mf
from midea_core import parallel_run as pr
from midea_core import query as mq
from midea_core import runner as rr


class _ValInp:
    def __init__(self, value):
        self.value = value


def test_item_filter_fast_path():
    calls = {"eval": [], "click": 0}
    inps = [_ValInp(""), _ValInp("")]

    class _Page:
        def evaluate(self, script, arg=None):
            calls["eval"].append((script[:20], arg))
            inps[0].value = arg
            inps[1].value = arg
            return [arg, arg]

        def wait_for_timeout(self, ms):
            pass

    page = _Page()
    old_inputs, old_val, old_dismiss, old_click, old_fill, old_wait = (
        mq._item_code_inputs, mq._input_value_bounded, mq.dismiss_dialogs, mq.safe_click,
        mq.fill_bounded, mq._wait_input_value)
    try:
        mq._item_code_inputs = lambda p: (inps[0], inps[1])
        mq._input_value_bounded = lambda inp, timeout_ms=300: inp.value
        mq.dismiss_dialogs = lambda p: None

        def _bad_click(*a, **k):
            calls["click"] += 1
            return True

        mq.safe_click = _bad_click
        mq.fill_bounded = lambda inp, v, timeout_ms=2500: setattr(inp, "value", v)
        mq._wait_input_value = lambda p, inp, v, t=1.0: inp.value == v
        changed = mq.set_item_filter(page, "99000000000005")
        check("筛选提效: 两框都需改时用一次 JS evaluate 直填并校验通过（不走点击/fill）",
              changed is True and len(calls["eval"]) == 1 and calls["click"] == 0
              and inps[0].value == inps[1].value == "99000000000005",
              f"changed={changed} calls={calls}")
        # 值已一致 -> 不写、不评估
        n_eval = len(calls["eval"])
        changed2 = mq.set_item_filter(page, "99000000000005")
        check("筛选提效: 目标值与现有值相同时零操作", changed2 is False and len(calls["eval"]) == n_eval)

        # JS 返回不符 -> 回退逐框点击填写
        class _PageBad(_Page):
            def evaluate(self, script, arg=None):
                return ["", ""]

        inps[0].value = inps[1].value = ""
        changed3 = mq.set_item_filter(_PageBad(), "A1")
        check("筛选提效: JS 直填结果不符时回退逐框填写仍可完成",
              changed3 is True and inps[0].value == "A1" and inps[1].value == "A1" and calls["click"] == 2,
              f"changed={changed3} clicks={calls['click']}")
    finally:
        (mq._item_code_inputs, mq._input_value_bounded, mq.dismiss_dialogs, mq.safe_click,
         mq.fill_bounded, mq._wait_input_value) = old_inputs, old_val, old_dismiss, old_click, old_fill, old_wait


def test_fill_header_fields():
    label_calls = []

    class _Page:
        def __init__(self, res):
            self.res = res
            self.evals = 0

        def evaluate(self, script, arg=None):
            self.evals += 1
            return self.res(arg) if callable(self.res) else self.res

    old_dd, old_fbl = mf.dismiss_dialogs, mf.fill_by_label
    try:
        mf.dismiss_dialogs = lambda p: None
        mf.fill_by_label = lambda page, label, value: label_calls.append(label) or value
        p_ok = _Page(lambda arg: {k: v for k, v in arg.items()})
        res = mf.fill_header_fields(p_ok, "张三", "CP26122501P06")
        check("填表提效: 表头两字段一次 evaluate 直填成功（不走 fill_by_label）",
              res == {"检验员": "张三", "批次信息": "CP26122501P06"} and p_ok.evals == 1 and not label_calls,
              str(res))
        p_bad = _Page({"检验员": "x", "批次信息": ""})
        res2 = mf.fill_header_fields(p_bad, "张三", "CP26122501P06")
        check("填表提效: 表头直填不匹配时回退 fill_by_label 两字段",
              res2 == {"检验员": "张三", "批次信息": "CP26122501P06"} and label_calls == ["检验员", "批次信息"],
              f"{res2} {label_calls}")
    finally:
        mf.dismiss_dialogs, mf.fill_by_label = old_dd, old_fbl


def test_fill_rows_readback():
    class _Page:
        def __init__(self):
            self.evals = []

        def evaluate(self, script, arg=None):
            self.evals.append((script[:24], arg))
            # JS_FILL_ROWS 回读值
            return [[row, [p[1] for p in pairs]] for row, pairs in (arg or [])]

    old_dd, old_dm = mf.dismiss_dialogs, mf.dismiss_modal
    try:
        mf.dismiss_dialogs = lambda p: None
        mf.dismiss_modal = lambda page, **kw: False
        page = _Page()
        specs = [
            {"row": 1, "type": "num", "lo": 1, "hi": 2, "length": 3},
            {"row": 2, "type": "const", "value": "500"},
        ]
        written = mf._fill_spec_rows(page, specs, 2)
        check("填表提效: num+const 连续行合并为一次 evaluate，并返回写入回读值",
              len(page.evals) == 1 and sorted(written) == [1, 2]
              and len(written[1]) == 5 and written[2] == ["500"] * 5,
              f"evals={len(page.evals)} written={written}")
        # 回读值直接通过 _check_rows（校验快路径）
        state_rows = [{"sel": "", "vals": written[r], "has": [True] * 5} for r in (1, 2)]
        bad = mf._check_rows(state_rows, specs)
        check("填表提效: 写入回读值可直接用于校验（免一次整表 form_state）", bad == [], str(bad))
    finally:
        mf.dismiss_dialogs, mf.dismiss_modal = old_dd, old_dm


def test_runner_and_coord_wiring():
    rs = inspect.getsource(rr)
    ps = inspect.getsource(pr)
    check("筛选提效: 单物料首查未跨页时跳过按物料再查（直接复用首查结果）",
          "single_candidate_same_page" in rs and "直接使用首查结果，跳过按物料再查" in rs)
    check("筛选提效: 多页续页保留物料筛选（不先清空再写回）",
          "auto_keep_filter" in rs and "保留筛选直接继续处理该物料剩余行" in rs)
    check("筛选提效: 无待检数据物料本轮记忆（跨 one_order 调用不再重复再查）",
          "_mark_no_data(" in rs and "_is_no_data(" in rs and "no_data_seen=org_no_data" in rs)
    check("筛选提效: 并行协调器提供 no_data 记忆集合",
          all(k in ps for k in ("def is_no_data", "def mark_no_data", "def no_data_count")))
    check("填表提效: fill_form 使用表头直填 + 写入回读校验快路径",
          "fill_header_fields(page, inspector_name(), batch_no())" in inspect.getsource(mf)
          and "用写入回读值核对" in inspect.getsource(mf))


def test_v19_all():
    test_item_filter_fast_path()
    test_fill_header_fields()
    test_fill_rows_readback()
    test_runner_and_coord_wiring()
