# -*- coding: utf-8 -*-
"""本轮新增功能自检：页面自检(doctor)、失败清单/截屏、进度快照、台账查看/导出、更新检查、全局设置、DEBUG 日志。"""
from __future__ import annotations

import csv
import json
import os
from pathlib import Path

from selftest_parts.common import TMP, check, mi_cli

from midea_core import (console as mi_console, doctor as mi_doctor, failures as mi_failures,
                        ledger_ui as mi_ledger_ui, progress_ui as mi_progress_ui,
                        settings_ui as mi_settings_ui, update_check as mi_update_check)


def _temp_dir(name):
    d = TMP / name
    d.mkdir(parents=True, exist_ok=True)
    return d


def test_doctor():
    class _StubPage:
        def __init__(self, ok=True):
            self.ok = ok
            self.calls = 0

        def evaluate(self, js):
            self.calls += 1
            if not self.ok:
                raise RuntimeError("page crashed")
            return True

    page = _StubPage(True)
    res = mi_doctor._run_check(page, "query_main", "查询页主容器", "() => !!document.querySelector('#queryMain')")
    check("doctor: 单检查通过返回 ok", res["ok"] and res["key"] == "query_main" and page.calls == 1, str(res))

    bad = mi_doctor._run_check(_StubPage(False), "query_grid", "表格", "() => true")
    check("doctor: 页面求值异常记为失败并带原因", bad["ok"] is False and "page crashed" in bad["detail"], str(bad))

    checks = mi_doctor.run_query_checks(_StubPage(True))
    check("doctor: 查询页检查项齐全（>=5 项）", len(checks) == len(mi_doctor.QUERY_CHECKS) and len(checks) >= 5, str(len(checks)))
    form_checks = mi_doctor.run_form_checks(_StubPage(True))
    check("doctor: 检验表检查项含计量表/检验员/批次/提交",
          {"measure_table", "inspector_field", "batch_field", "submit_button"} <= {c["key"] for c in form_checks},
          str([c["key"] for c in form_checks]))

    report_ok = {"checks": checks}
    check("doctor: 汇总文字通过", "通过" in mi_doctor.summarize_report(report_ok),
          mi_doctor.summarize_report(report_ok))
    report_bad = {"checks": [bad]}
    check("doctor: 汇总文字列出异常项", "query_grid" in mi_doctor.summarize_report(report_bad),
          mi_doctor.summarize_report(report_bad))

    out_file = _temp_dir("doctor") / "report.json"
    mi_doctor._write_report({"ok": True, "checks": []}, str(out_file))
    check("doctor: 报告写入 JSON 文件", json.loads(out_file.read_text(encoding="utf-8"))["ok"] is True)


def test_failures():
    tmp = _temp_dir("failures")
    fp = tmp / "failed_items.json"
    shots = tmp / "shots"
    old_path, old_shots = mi_failures.failures_path, mi_failures.shots_dir
    try:
        mi_failures.failures_path = lambda: fp
        mi_failures.shots_dir = lambda: shots

        check("失败清单: 初始为空", mi_failures.load() == [])
        check("失败清单: 记录物料失败", mi_failures.record("INV_X01", "99000000000005", "提交未确认成功"))
        mi_failures.record("INV_X01", "99000000000005", "again")
        mi_failures.record("INV_X01", "99000000000015", "渲染失败")
        mi_failures.record("INV_X07", "", "组织异常")
        items = mi_failures.load()
        hit = [it for it in items if it["item"] == "99000000000005"][0]
        check("失败清单: 同项重复累加次数并刷新原因", hit["count"] == 2 and hit["reason"] == "again", str(hit))

        check("失败清单: 按组织取物料集合", mi_failures.items_for_org("INV_X01") == {"99000000000005", "99000000000015"})
        check("失败清单: 组织级失败（空 item）返回 None 表示整组织重跑", mi_failures.items_for_org("INV_X07") is None)

        cfg = {"sets": {"A": {"materials": {"99000000000005": {"rows": []}, "99000000000015": {"rows": []},
                                           "99999999999999": {"rows": []}}}},
               "orgs": {}}
        t1 = [("INV_X01", "A", cfg["sets"]["A"]), ("INV_X07", "A", cfg["sets"]["A"]),
              ("INV_X08", "A", cfg["sets"]["A"])]
        filtered, note = mi_failures.filter_targets(t1)
        kept = {o for o, _s, _obj in filtered}
        check("失败清单: filter_targets 只留失败过的组织", kept == {"INV_X01", "INV_X07"}, str(kept) + note)
        m01 = [obj for o, _s, obj in filtered if o == "INV_X01"][0]["materials"]
        check("失败清单: 只重跑失败物料（未失败的不带上）",
              set(m01) == {"99000000000005", "99000000000015"}, str(sorted(m01)))

        check("失败清单: 成功后清除单条", mi_failures.clear("INV_X01", "99000000000005") == 1)
        check("失败清单: 清除后不再列出",
              mi_failures.items_for_org("INV_X01") == {"99000000000015"})

        class _ShotPage:
            def screenshot(self, path, full_page=False):
                Path(path).write_bytes(b"\x89PNG\r\n\x1a\nfake")

        shot = mi_failures.capture_shot(_ShotPage(), "INV_X01_99000000000005_failed")
        check("失败截屏: 写入 logs/shots 并在清单中可见",
              bool(shot) and Path(shot).is_file() and mi_failures.list_shots(5), str(shot))
        check("失败截屏: None 页面安全返回空串", mi_failures.capture_shot(None, "x") == "")

        check("失败清单: 全部清空", mi_failures.clear_all() >= 1 and mi_failures.load() == [])
        filtered2, note2 = mi_failures.filter_targets(t1)
        check("失败清单: 空清单时 filter_targets 返回空与说明", filtered2 == [] and "空" in note2, note2)
    finally:
        mi_failures.failures_path, mi_failures.shots_dir = old_path, old_shots


def test_progress_and_notify():
    st = mi_progress_ui.ProgressState([1, 2])
    st.set(1, status="处理中", org="INV_X01", item="1120")
    st.add_done(1)
    snap = st.snapshot()
    check("进度快照: 行内容含标签/状态/组织/物料/完成数",
          any("标签1" in ln and "处理中" in ln and "INV_X01" in ln and "1120" in ln and "完成 1 单" in ln
              for ln in snap["lines"]) and snap["total_done"] == 1, str(snap["lines"]))
    text = mi_progress_ui.render_snapshot(snap)
    check("进度面板文本: 含运行时长与累计完成", "累计完成 1 单" in text and "已运行" in text, text)
    check("进度面板文本: 空快照给出等待提示", "等待标签页就绪" in mi_progress_ui.render_snapshot({}))

    os.environ["MIDEA_NO_SOUND"] = "1"
    try:
        mi_console.notify_run_end(True, "test")
        mi_console.notify_run_end(False, "test")
        check("结束提示音: MIDEA_NO_SOUND=1 时安全无副作用", True)
    finally:
        os.environ.pop("MIDEA_NO_SOUND", None)

    check("DEBUG 日志: 默认不开启时 debug_log 安全空操作", mi_console.debug_log("x") is None)
    check("异常钩子: install_excepthooks 返回 True", mi_console.install_excepthooks() is True)


def test_ledger_ui():
    tmp = _temp_dir("ledger")
    p = tmp / "ledger.csv"
    rows = [
        ["2026-12-24 10:00:00", "INV_X01", "99000000000005", "G28,H123", "", "submitted", "CP26122401P06"],
        ["2026-12-24 10:05:00", "INV_X01", "99999999999999", "G29", "", "skipped_unknown_material", "CP26122401P06"],
        ["2026-12-24 10:06:00", "INV_X07", "99000000000016", "G30", "", "提交失败", "CP26122401P06"],
    ]
    with p.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(mi_ledger_ui.LEDGER_HEADERS)
        w.writerows(rows)

    got = mi_ledger_ui.read_ledger(p)
    check("台账: 读取并按新的在前排序", len(got) == 3 and got[0]["org"] == "INV_X07" and
          got[-1]["deliveryNumbers"] == "G28,H123", str(got[:1]))
    check("台账: 关键字筛选（物料码）", len(mi_ledger_ui.filter_rows(got, "99000000000016")) == 1)
    check("台账: 关键字筛选（组织）不区分大小写", len(mi_ledger_ui.filter_rows(got, "inv_x01")) == 2)
    total, ok, skipped = mi_ledger_ui.summarize(got)
    check("台账: 概况统计（总数/成功/跳过）", (total, ok, skipped) == (3, 1, 1), f"{total},{ok},{skipped}")

    out_csv = tmp / "out.csv"
    written = mi_ledger_ui.export_rows(got, out_csv)
    check("台账: 导出 CSV", written == out_csv and out_csv.is_file() and
          out_csv.read_text(encoding="utf-8-sig").startswith("时间,库存组织"))

    out_xlsx = tmp / "out.xlsx"
    try:
        import openpyxl  # noqa: F401
        has_xlsx = True
    except Exception:
        has_xlsx = False
    written2 = mi_ledger_ui.export_rows(got, out_xlsx)
    if has_xlsx:
        from openpyxl import load_workbook
        wb = load_workbook(written2)
        ws = wb.active
        check("台账: 导出 Excel（表头 + 3 行）", written2 == out_xlsx and ws.max_row == 4 and ws.cell(1, 1).value == "时间")
    else:
        check("台账: 无 openpyxl 时回退导出 CSV", written2.suffix == ".csv" and written2.is_file())
    check("台账: 文件不存在返回空列表", mi_ledger_ui.read_ledger(tmp / "nope.csv") == [])


def test_update_check():
    check("更新检查: 版本号解析", mi_update_check.parse_version("2026.12.25.1") == (2026, 12, 25, 1)
          and mi_update_check.parse_version("abc") == ())
    check("更新检查: 版本比较（缺段补零）", mi_update_check.is_newer("2026.12.25", "2026.12.24.15")
          and not mi_update_check.is_newer("2026.12.24.15", "2026.12.24.15")
          and not mi_update_check.is_newer("2026.12.24.1", "2026.12.24.15"))

    tmp = _temp_dir("update")
    (tmp / "update.json").write_text(json.dumps({"version": "2099.1.1", "url": "\\\\share\\x.exe",
                                                 "notes": "测试更新"}), encoding="utf-8")
    res = mi_update_check.check_update(str(tmp), current="2026.12.24.15")
    check("更新检查: 目录内 update.json 识别到新版本",
          res["ok"] and res["newer"] and res["latest"] == "2099.1.1" and "测试更新" in res["message"], str(res))

    (tmp / "VERSION").write_text("2000.1.1\n", encoding="utf-8")
    res2 = mi_update_check.check_update(str(tmp / "VERSION"), current="2026.12.24.15")
    check("更新检查: 纯版本号文件判定为已是最新", res2["ok"] and not res2["newer"] and "最新" in res2["message"], str(res2))
    res3 = mi_update_check.check_update(str(tmp / "missing.json"), current="2026.12.24.15")
    check("更新检查: 源不存在返回失败说明而不抛异常", res3["ok"] is False and "检查更新失败" in res3["message"], str(res3))
    res4 = mi_update_check.check_update("", current="2026.12.24.15")
    check("更新检查: 未配置更新源有明确提示", res4["ok"] is False and "更新源" in res4["message"], str(res4))


def test_settings_ui():
    clean, errs = mi_settings_ui.validate_settings(" 张三", "01P06")
    check("全局设置: 检验员首尾空白被判非法", errs and "检验员" in errs[0], str(errs))
    clean, errs = mi_settings_ui.validate_settings("张三", "01P06", "")
    check("全局设置: 合法值通过校验", not errs and clean[:2] == ("张三", "01P06"), str((clean, errs)))
    _, errs = mi_settings_ui.validate_settings("张三", "批 次")
    check("全局设置: 批次后缀非法字符被拒", any("批次后缀" in e for e in errs), str(errs))

    tmp = _temp_dir("settings")
    spec = tmp / "material_specs.json"
    spec.write_text(json.dumps({"version": 2, "orgs": {"INV_X01": {"name": "测试", "set": "A"}},
                                "sets": {"A": {"source": "x", "materials": {}}}}, ensure_ascii=False),
                    encoding="utf-8")
    from midea_core import config as mi_config
    old_spec_cfg, old_spec_paths = mi_config.SPEC_PATH, mi_config.paths.SPEC_PATH
    try:
        mi_config.SPEC_PATH = spec
        mi_config.paths.SPEC_PATH = spec
        ok, msg = mi_settings_ui.save_settings("张三", "A1B2", "\\\\share\\update")
        check("全局设置: 保存写回 material_specs.json 并刷新缓存", ok, msg)
        doc = json.loads(spec.read_text(encoding="utf-8"))
        st = doc.get("settings") or {}
        check("全局设置: 写入 inspector/batch_suffix/update_source 三项",
              st.get("inspector") == "张三" and st.get("batch_suffix") == "A1B2"
              and st.get("update_source") == "\\\\share\\update", str(st))
        ok2, _msg2 = mi_settings_ui.save_settings("李四", "X9", "")
        doc2 = json.loads(spec.read_text(encoding="utf-8"))
        check("全局设置: 清空更新源时移除字段", ok2 and "update_source" not in (doc2.get("settings") or {}), str(doc2.get("settings")))
        cur = mi_settings_ui.read_current_settings()
        check("全局设置: 当前值读取到最新保存", cur["inspector"] == "李四" and cur["batch_suffix"] == "X9", str(cur))
    finally:
        mi_config.SPEC_PATH, mi_config.paths.SPEC_PATH = old_spec_cfg, old_spec_paths


def test_cli_flags_and_diagnostics():
    ap = mi_cli._build_arg_parser()
    for flag, attr in (("--doctor", "doctor"), ("--doctor-item", "doctor_item"), ("--doctor-result", "doctor_result"),
                       ("--retry-failed", "retry_failed"), ("--clear-failed", "clear_failed"),
                       ("--check-update", "check_update")):
        args, _unknown = ap.parse_known_args([flag] if attr in ("doctor", "retry_failed", "clear_failed")
                                             else [flag, "x"])
        check(f"命令行: 参数 {flag} 可解析并落在 args.{attr}", hasattr(args, attr))
        check(f"命令行: {flag} 已登记到 CLI_OPTION_NAMES（冻结态识别为命令行参数）", flag in mi_cli.CLI_OPTION_NAMES)

    import inspect
    import midea_core.runner as mi_runner_mod
    import midea_core.parallel_run as mi_parallel_mod
    rs = inspect.getsource(mi_runner_mod)
    ps = inspect.getsource(mi_parallel_mod)
    check("失败清单: runner 成功提交后清失败项 / 失败时记录并截屏",
          "failures.clear(org_code, bm)" in rs and "failures.record(org_code, bm" in rs
          and "failures.capture_shot(page" in rs)
    check("失败清单: 并行 worker 出错也会记录", "failures.record(org, \"\", err)" in ps)
    check("进度面板: 并行运行启动进度窗口并收尾关闭",
          "start_progress(" in ps and "stop_evt.set()" in ps and "ProgressState(range(" in ps)
    import midea_core.diagnostics as diag
    src = inspect.getsource(diag)
    check("诊断包: 包含失败清单与失败截屏", "failed_items.json" in src and "shots/" in src)


def test_v17_all():
    test_doctor()
    test_failures()
    test_progress_and_notify()
    test_ledger_ui()
    test_update_check()
    test_settings_ui()
    test_cli_flags_and_diagnostics()
