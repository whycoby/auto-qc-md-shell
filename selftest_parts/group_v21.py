# -*- coding: utf-8 -*-
"""运行日志窗口（run_window）：本轮汇总统计、Excel 导出、日志 sink、GUI 流程接入与真实窗口冒烟。"""
import contextlib
from datetime import datetime

from .common import *
from midea_core import run_window as mi_run_window


def test_run_window_helpers():
    rw = mi_run_window
    vals = [rw._fmt_elapsed(x) for x in (0, 65, 3661)]
    check("_fmt_elapsed 格式（分:秒 / 时:分:秒）", vals == ["0:00", "1:05", "1:01:01"], str(vals))
    tmp = Path(tempfile.mkdtemp())
    try:
        ledger = tmp / "ledger.csv"
        ledger.write_text(
            "time,org,itemCode,deliveryNumbers,qmsBefore,result,batch,mode\n"
            "2026-12-26 09:59:59,INV_M05,111,820001,0,submitted,b1,formal\n"
            "2026-12-26 10:00:00,INV_M05,11201708000216,8200012345,1,submitted,b1,formal\n"
            "2026-12-26 10:00:02,INV_M05,17400401003739,8200012346,1,noop_skipped,b1,formal\n"
            "2026-12-26 10:00:03,INV_M01,333,8200012347,1,skipped_unknown_material,b1,formal\n"
            "2026-12-26 10:00:04,INV_M01,444,8200012348,1,modal_failed,b1,formal\n",
            encoding="utf-8")
        rows, summ = rw.collect_run_results(datetime(2026, 12, 26, 10, 0, 0), ledger)
        check("collect_run_results 只统计本轮（time >= start_dt）", len(rows) == 4, str(len(rows)))
        check("collect_run_results 分类统计（submitted / skipped* / 其它失败 + 按组织）",
              summ == {"submitted": 1, "skipped": 2, "failed": 1, "by_org": {"INV_M05": 1}}, str(summ))
        rows2, summ2 = rw.collect_run_results(datetime(2026, 12, 26, 10, 0, 0), tmp / "missing.csv")
        check("collect_run_results 台账不存在返回空汇总",
              rows2 == [] and summ2 == {"submitted": 0, "skipped": 0, "failed": 0, "by_org": {}}, str(summ2))
        out = rw.export_run_report_xlsx(tmp / "报告.xlsx",
                                        {"start": "s", "end": "e", "elapsed": "0:15", "mode": "正式模式", **summ}, rows)
        check("export_run_report_xlsx 写出 xlsx", out.suffix == ".xlsx" and out.is_file() and out.stat().st_size > 1000,
              str(out))
        from openpyxl import load_workbook
        wb = load_workbook(str(out))
        check("导出 xlsx 含「本轮汇总」「明细」两个 sheet", wb.sheetnames == ["本轮汇总", "明细"], str(wb.sheetnames))
        ws1, ws2 = wb["本轮汇总"], wb["明细"]
        kv = {r[0]: r[1] for r in ws1.iter_rows(values_only=True) if r and r[0]}
        check("导出 xlsx 汇总数据与统计一致",
              kv.get("已提交") == 1 and kv.get("跳过") == 2 and kv.get("失败") == 1 and kv.get("耗时") == "0:15"
              and kv.get("INV_M05") == 1, str(kv))
        check("导出 xlsx 明细行数与列头", ws2.max_row == 5 and ws2.max_column == 7
              and ws2.cell(row=1, column=3).value == "物料编码", f"{ws2.max_row}x{ws2.max_column}")
        saved = sys.modules.get("openpyxl", "MISSING")
        sys.modules["openpyxl"] = None
        try:
            out2 = rw.export_run_report_xlsx(tmp / "报告2.xlsx", {"mode": "正式模式", **summ}, rows)
        finally:
            if saved == "MISSING":
                sys.modules.pop("openpyxl", None)
            else:
                sys.modules["openpyxl"] = saved
        check("缺 openpyxl 时退回同名 csv",
              out2.suffix == ".csv" and out2.is_file() and "11201708000216" in out2.read_text(encoding="utf-8-sig"),
              str(out2))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_log_sink_and_handle():
    got = []
    sink = got.append
    mi_console.add_log_sink(sink)
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            mi_console.log("hello sink")
    finally:
        mi_console.remove_log_sink(sink)
    check("console.log 把带时间前缀的日志行喂给 sink",
          len(got) == 1 and re.match(r"^\[\d{2}:\d{2}:\d{2}\] .*hello sink", got[0]) is not None, str(got))
    mi_console.remove_log_sink(sink)
    with contextlib.redirect_stdout(io.StringIO()):
        mi_console.log("after remove")
    check("remove_log_sink 后不再回调（重复移除不报错）", len(got) == 1, str(len(got)))

    def bad(_line):
        raise RuntimeError("boom")

    mi_console.add_log_sink(bad)
    try:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            mi_console.log("after bad sink")
        check("sink 抛异常不影响 log 输出", "after bad sink" in buf.getvalue(), buf.getvalue()[:80])
    finally:
        mi_console.remove_log_sink(bad)

    rw = mi_run_window
    h = rw.RunWindowHandle(datetime(2026, 12, 26, 10, 0, 0), "正式模式")
    h.push_log("[10:00:00] x")
    h.set_summary({"submitted": 1})
    h.finish()
    kinds = [h._q.get_nowait()[0] for _ in range(3)]
    check("RunWindowHandle 事件入队顺序 log → summary → finish", kinds == ["log", "summary", "finish"], str(kinds))
    check("RunWindowHandle 初始未关闭", not h.is_closed())
    h.close()
    check("RunWindowHandle close 入队", h._q.get_nowait()[0] == "close")


def test_mode_text_and_wiring():
    ns = types.SimpleNamespace(dry_run=True, fill_only="", loop=False, parallel_tabs=1, max=0, headless=False)
    check("_run_mode_text 干跑连续", mi_cli._run_mode_text(ns) == "干跑（不提交） · 连续处理", mi_cli._run_mode_text(ns))
    ns2 = types.SimpleNamespace(dry_run=False, fill_only="", loop=False, parallel_tabs=2, max=5, headless=True)
    check("_run_mode_text 正式并行无头",
          mi_cli._run_mode_text(ns2) == "正式模式 · 并行 2 标签页 · 无头执行", mi_cli._run_mode_text(ns2))
    ns3 = types.SimpleNamespace(dry_run=False, fill_only="11201708000216", loop=False, parallel_tabs=1, max=1, headless=False)
    check("_run_mode_text 调试填表", mi_cli._run_mode_text(ns3) == "调试填表 · 最多 1 单", mi_cli._run_mode_text(ns3))
    ns4 = types.SimpleNamespace(dry_run=False, fill_only="", loop=True, parallel_tabs=1, max=0, headless=False)
    check("_run_mode_text 挂机", mi_cli._run_mode_text(ns4) == "正式模式 · 挂机", mi_cli._run_mode_text(ns4))

    src = inspect.getsource(mi_cli)
    check("cli 接入运行窗口：_launch_gui_flow 用 start_run_window 并注册日志 sink",
          "run_window.start_run_window" in src and "add_log_sink(win.push_log)" in src)
    check("cli 运行结束收尾：main() finally 调 _finish_run_window，窗口关闭才返回",
          "finally:\n        _finish_run_window()" in src and "win.wait_closed()" in src and "win.finish(summary)" in src)
    check("--cli 命令行模式保持纯控制台（launch_gui 判定不变）",
          "launch_gui = bool(args.gui) or (frozen and not args.cli and not explicit_cli)" in src)
    check("运行窗口使用与其他窗口一致的主程序图标（ui_common.apply_window_icon）",
          "ui_common.apply_window_icon(root)" in inspect.getsource(mi_run_window._build_window))

    events = []

    class FakeWin:
        def __init__(self):
            self.mode_text = ""
            self.start_dt = datetime(2099, 1, 1)
            self.logs = []
            self.finished = None
            self.waited = False

        def push_log(self, line):
            self.logs.append(line)

        def set_summary(self, _s):
            pass

        def finish(self, s=None):
            self.finished = s

        def wait_closed(self, timeout=None):
            self.waited = True
            return True

        def is_closed(self):
            return False

        def close(self):
            pass

    fake = FakeWin()
    old_pick, old_start, old_rw = mi_cli.pick_launch, mi_run_window.start_run_window, mi_cli._RUN_WINDOW
    try:
        mi_cli.pick_launch = lambda config, parallel_tabs=1: {
            "orgs": ["INV_X01"], "dry_run": False, "max": 1, "fill_only": "", "loop": False,
            "parallel_tabs": 1, "config": None, "headless": True}

        def _fake_start(mode_text="", start_dt=None, log_path=None):
            fake.mode_text = mode_text
            events.append(("start", mode_text))
            return fake

        mi_run_window.start_run_window = _fake_start
        args_gl = types.SimpleNamespace()
        orgs_gl, _cfg = mi_cli._launch_gui_flow({"sets": {}, "orgs": {}}, args_gl, [], False)
        check("_launch_gui_flow 启动运行窗口并传入运行方式",
              bool(events) and events[0][0] == "start" and "正式模式" in fake.mode_text
              and "无头执行" in fake.mode_text and orgs_gl == ["INV_X01"], str(events))
        check("_launch_gui_flow 保存窗口句柄到 _RUN_WINDOW 并注册日志 sink",
              mi_cli._RUN_WINDOW is fake and fake.push_log in mi_console._LOG_SINKS, str(mi_cli._RUN_WINDOW))
        with contextlib.redirect_stdout(io.StringIO()):
            mi_console.log("进入窗口日志")
        check("注册 sink 后 console.log 实时推送到运行窗口",
              any("进入窗口日志" in x for x in fake.logs), str(fake.logs[-2:]))
        mi_cli._finish_run_window()
        check("_finish_run_window 标记完成并等待关闭（窗口不自动退出）",
              isinstance(fake.finished, dict) and fake.waited and fake.push_log not in mi_console._LOG_SINKS,
              str(fake.finished))
        check("_finish_run_window 汇总含开始/结束/耗时/运行方式",
              all(k in (fake.finished or {}) for k in ("start", "end", "elapsed", "mode", "submitted", "skipped", "failed")),
              str(fake.finished))
        check("_finish_run_window 清空 _RUN_WINDOW", mi_cli._RUN_WINDOW is None)

        mi_run_window.start_run_window = lambda **kw: None
        old_open, old_usable = mi_cli._open_log_console, mi_console._STDOUT_USABLE
        opened = []
        mi_cli._open_log_console = lambda title: opened.append(title)
        mi_console._STDOUT_USABLE = False
        try:
            args_gl2 = types.SimpleNamespace()
            mi_cli._launch_gui_flow({"sets": {}, "orgs": {}}, args_gl2, [], False)
        finally:
            mi_cli._open_log_console, mi_console._STDOUT_USABLE = old_open, old_usable
        check("运行窗口不可用时回退为分配日志控制台",
              opened == ["美的送货检验 · 运行日志"] and mi_cli._RUN_WINDOW is None, str(opened))
    finally:
        mi_cli.pick_launch, mi_run_window.start_run_window = old_pick, old_start
        mi_cli._RUN_WINDOW = old_rw
        if fake.push_log in mi_console._LOG_SINKS:
            mi_console.remove_log_sink(fake.push_log)


def test_export_open_click():
    rw = mi_run_window
    calls = []
    old_start = os.startfile
    try:
        os.startfile = lambda p: calls.append(p)
        check("open_local_path 成功返回 None 并调用系统打开",
              rw.open_local_path(r"C:\tmp\a.xlsx") is None and calls == [r"C:\tmp\a.xlsx"], str(calls))

        def _boom(_p):
            raise OSError("no file")

        os.startfile = _boom
        err = rw.open_local_path(r"C:\tmp\missing.xlsx")
        check("open_local_path 失败返回错误说明", isinstance(err, str) and "OSError" in err, str(err))
    finally:
        os.startfile = old_start
    src = inspect.getsource(rw._build_window)
    check("导出成功提示可点击打开文件（绑定点击 + hand2 光标 + 记录导出路径）",
          'note.bind("<Button-1>", _open_export)' in src and 'cursor="hand2"' in src
          and 'state["export_path"] = str(out)' in src and "· 点击打开" in src)


def test_real_run_window_smoke():
    try:
        import tkinter as tk
        r = tk.Tk()
        r.withdraw()
        r.destroy()
    except Exception as exc:
        print(f"  [跳过] 当前 Python 无可用 Tk/Tcl（{type(exc).__name__}）；运行窗口实测跳过")
        return
    h = mi_run_window.start_run_window(mode_text="自检 · 干跑 · 连续处理")
    check("start_run_window 返回窗口句柄", h is not None)
    if h is None:
        return
    try:
        time.sleep(0.6)
        check("运行窗口启动后保持打开（运行中）", not h.is_closed())
        h.push_log("[10:00:00] 自检日志 A")
        h.push_log("[10:00:01] 自检日志 B")
        h.set_summary({"submitted": 2, "skipped": 1, "failed": 0, "elapsed": "0:05", "by_org": {"INV_M05": 2}})
        time.sleep(0.3)
        check("运行中推送日志/摘要后窗口未关闭", not h.is_closed())
        h.finish({"end": "2026-12-26 10:00:05", "elapsed": "0:05", "submitted": 2, "skipped": 1, "failed": 0})
        time.sleep(0.6)
        check("运行完成后窗口不自动退出（等待用户关闭）", not h.is_closed())
        tmp_xlsx = os.path.join(tempfile.gettempdir(), "midea_rw_export_test.xlsx")
        if os.path.exists(tmp_xlsx):
            os.remove(tmp_xlsx)
        h.request_export(tmp_xlsx)
        deadline = time.time() + 5
        while time.time() < deadline and not h.exported_path:
            time.sleep(0.1)
        check("完成后导出本轮结果并记录路径（提示可点击打开）",
              h.exported_path == tmp_xlsx and os.path.isfile(tmp_xlsx) and os.path.getsize(tmp_xlsx) > 1000,
              str(h.exported_path))
        if os.path.exists(tmp_xlsx):
            os.remove(tmp_xlsx)
        h.close()
        check("close() 后窗口销毁并通知主线程", h.wait_closed(5) and h.is_closed())
        if h.thread is not None:
            h.thread.join(2)
            check("关闭后窗口线程已退出", not h.thread.is_alive())
    finally:
        if not h.is_closed():
            h.close()
            h.wait_closed(2)


def test_v21_all():
    test_run_window_helpers()
    test_log_sink_and_handle()
    test_mode_text_and_wiring()
    test_export_open_click()
    test_real_run_window_smoke()
