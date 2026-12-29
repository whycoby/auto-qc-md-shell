# -*- coding: utf-8 -*-
"""页面自检（--doctor）：只读检查登录会话、查询页与检验表的关键页面结构是否仍可用。

不填值、不提交、不写台账；输出 JSON 报告（--doctor-result 文件或 - 输出到控制台）。
给平台改版后一个 30 秒内能定位「哪一项页面元素失效」的入口。
"""
from __future__ import annotations

import json
import time
from datetime import datetime

from .browser import connect
from .console import log
from .config import parse_org_list
from .query import QueryCapture, goto_query
from .session import prepare_session

# 每项: (key, 说明, 只读 JS 谓词) —— 谓词返回 true 表示页面结构仍在
QUERY_CHECKS = [
    ("query_main", "查询页主容器 #queryMain",
     "() => !!document.querySelector('#queryMain')"),
    ("query_grid", "结果表格 ag-grid（含物料编码列）",
     "() => !!document.querySelector('[col-id=\"itemCode\"]')"),
    ("select_controls", "下拉选择控件（.m-select）≥ 2",
     "() => document.querySelectorAll('.m-select').length >= 2"),
    ("input_controls", "可输入框 ≥ 2",
     "() => document.querySelectorAll('input').length >= 2"),
    ("search_button", "「查找」按钮",
     "() => [...document.querySelectorAll('button, a, span')].some(e => (e.innerText || '').trim() === '查找')"),
]

FORM_CHECKS = [
    ("inspector_field", "检验员表单项",
     "() => [...document.querySelectorAll('main .m-form-item')].some("
     "el => el.offsetParent && (el.innerText || '').includes('检验员'))"),
    ("batch_field", "批次信息表单项",
     "() => [...document.querySelectorAll('main .m-form-item')].some("
     "el => el.offsetParent && (el.innerText || '').includes('批次信息'))"),
    ("submit_button", "「提交」按钮（可见）",
     "() => [...document.querySelectorAll('button')].some("
     "b => b.offsetParent && (b.innerText || b.textContent || '').replace(/\\s+/g, '') === '提交')"),
]

MEASURE_TABLE_CHECK = ("measure_table", "计量检验表（首行 ≥ 18 列且含下拉）")


def _run_check(page, key, desc, js):
    """执行一项只读 DOM 检查，返回 {key, desc, ok, detail, ms}；页面求值异常记为失败。"""
    t0 = time.perf_counter()
    detail = ""
    try:
        ok = bool(page.evaluate(js))
    except Exception as exc:
        ok = False
        detail = f"{type(exc).__name__}: {exc}"
    return {"key": key, "desc": desc, "ok": ok, "detail": detail,
            "ms": int((time.perf_counter() - t0) * 1000)}


def run_query_checks(page):
    return [_run_check(page, key, desc, js) for key, desc, js in QUERY_CHECKS]


def run_form_checks(page):
    """检验表页检查：计量检验表定位 + 检验员/批次/提交按钮。"""
    checks = []
    t0 = time.perf_counter()
    try:
        from .form import pick_table
        ok = pick_table(page) >= 0
        detail = "" if ok else "未找到首行 ≥ 18 列且含下拉的计量检验表"
    except Exception as exc:
        ok = False
        detail = f"{type(exc).__name__}: {exc}"
    checks.append({"key": MEASURE_TABLE_CHECK[0], "desc": MEASURE_TABLE_CHECK[1], "ok": ok, "detail": detail,
                   "ms": int((time.perf_counter() - t0) * 1000)})
    checks += [_run_check(page, key, desc, js) for key, desc, js in FORM_CHECKS]
    return checks


def summarize_report(report):
    """把报告压成一行文字：全部通过 / 列出失败项。"""
    bad = [c for c in report.get("checks", []) if not c.get("ok")]
    if not bad:
        return f"页面自检通过（{len(report.get('checks', []))} 项全部正常）"
    return f"页面自检发现 {len(bad)} 项异常：" + "；".join(f"{c['key']}（{c['desc']}）" for c in bad)


def _write_report(report, dest):
    if not dest:
        return
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if dest == "-":
        print(text)
        return
    try:
        from pathlib import Path
        Path(dest).write_text(text, encoding="utf-8")
    except OSError as exc:
        log(f"写入自检报告失败: {exc}")


def run_doctor(args, config=None):
    """执行页面自检；返回进程退出码（0=全通过，1=有异常）。"""
    from playwright.sync_api import sync_playwright

    orgs = parse_org_list(",".join(args.org or [])) if getattr(args, "org", None) else []
    org = orgs[0] if orgs else "INV_X01"
    item = str(getattr(args, "doctor_item", "") or "").strip()
    report = {
        "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "org": org,
        "item": item,
        "checks": [],
        "ok": False,
    }
    log(f"页面自检开始：库存组织 {org}" + (f"，检验表物料 {item}" if item else "（只查登录与查询页；加 --doctor-item 可顺带检查检验表）"))
    with sync_playwright() as pw:
        _b, _ctx, page = connect(pw)
        cap = QueryCapture(page)
        prepare_session(page, args.username, args.password)
        goto_query(page, org)
        report["checks"] = run_query_checks(page)
        if item:
            from .platform_items import open_inspection_page
            res = open_inspection_page(page, cap, item, org, use_history=True,
                                       delivery_status=getattr(args, "open_status", "OPEN"))
            if res.get("ok"):
                report["form_method"] = res.get("method", "")
                report["checks"] += run_form_checks(page)
            else:
                report["checks"].append({"key": "open_form", "desc": "打开检验表", "ok": False,
                                         "detail": res.get("error", "") or "未找到该物料的检验表", "ms": 0})
    report["ok"] = all(c.get("ok") for c in report["checks"])
    msg = summarize_report(report)
    if report["ok"]:
        log(msg)
    else:
        for c in report["checks"]:
            if not c.get("ok"):
                log(f"  [异常] {c['key']}：{c['desc']}" + (f" — {c['detail']}" if c.get("detail") else ""))
        log(msg)
    _write_report(report, getattr(args, "doctor_result", ""))
    return 0 if report["ok"] else 1
