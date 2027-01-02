# -*- coding: utf-8 -*-
"""运行日志窗口（Tk，独立线程）：实时日志 + 本轮摘要 + 完成后保留 + 导出本轮结果 Excel。

双击 / --gui 启动运行时用它替代黑框控制台（--cli 命令行模式仍用控制台）。
主线程通过 RunWindowHandle 推日志（console.log sink）、更新摘要、标记完成；窗口线程轮询队列刷新 UI。
"""
from __future__ import annotations

import csv
import queue
import threading
from datetime import datetime
from pathlib import Path


def open_local_path(path):
    """用系统默认程序打开本地文件；成功返回 None，失败返回错误说明。"""
    try:
        import os
        os.startfile(str(path))
        return None
    except Exception as exc:
        return f"{type(exc).__name__}: {exc}"


def _fmt_elapsed(sec):
    sec = max(0, int(sec))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


def collect_run_results(start_dt, ledger_path=None):
    """读台账 ledger.csv 里本轮新增行（time >= start_dt），返回 (明细行列表, 汇总 dict)。
    明细行: {time, org, itemCode, deliveryNumbers, result, batch, mode}。"""
    from . import paths
    p = Path(ledger_path) if ledger_path else paths.LEDGER
    rows = []
    if p.is_file():
        try:
            with open(p, encoding="utf-8-sig", newline="") as f:
                for r in csv.DictReader(f):
                    t = str(r.get("time") or "").strip()
                    try:
                        dt = datetime.strptime(t, "%Y-%m-%d %H:%M:%S")
                    except ValueError:
                        continue
                    if dt < start_dt:
                        continue
                    rows.append({
                        "time": t, "org": r.get("org") or "", "itemCode": r.get("itemCode") or "",
                        "deliveryNumbers": r.get("deliveryNumbers") or "", "result": r.get("result") or "",
                        "batch": r.get("batch") or "", "mode": r.get("mode") or "",
                    })
        except OSError:
            rows = []
    submitted = skipped = failed = 0
    by_org = {}
    for r in rows:
        res = r["result"]
        org = r["org"]
        if res == "submitted":
            submitted += 1
            by_org[org] = by_org.get(org, 0) + 1
        elif res.startswith("skipped") or res == "noop_skipped":
            skipped += 1
        else:
            failed += 1
    return rows, {"submitted": submitted, "skipped": skipped, "failed": failed, "by_org": by_org}


def export_run_report_xlsx(path, summary, detail_rows):
    """导出本轮运行报告到 xlsx（Sheet「本轮汇总」+「明细」）；缺 openpyxl 时退回同名 .csv。返回实际写入路径。"""
    path = Path(path)
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font
    except Exception:
        csv_path = path.with_suffix(".csv")
        with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            w.writerow(["时间", "组织", "物料编码", "送货单号", "结果", "批次", "模式"])
            for r in detail_rows:
                w.writerow([r.get("time"), r.get("org"), r.get("itemCode"), r.get("deliveryNumbers"),
                            r.get("result"), r.get("batch"), r.get("mode")])
        return csv_path
    wb = Workbook()
    ws = wb.active
    ws.title = "本轮汇总"
    ws.append(["项目", "值"])
    ws["A1"].font = Font(bold=True)
    ws["B1"].font = Font(bold=True)
    for k, v in (
        ("开始时间", summary.get("start", "")),
        ("结束时间", summary.get("end", "")),
        ("耗时", summary.get("elapsed", "")),
        ("运行方式", summary.get("mode", "")),
        ("已提交", summary.get("submitted", 0)),
        ("跳过", summary.get("skipped", 0)),
        ("失败", summary.get("failed", 0)),
    ):
        ws.append([k, v])
    ws.append([])
    ws.append(["组织", "已提交"])
    ws.cell(row=ws.max_row, column=1).font = Font(bold=True)
    ws.cell(row=ws.max_row, column=2).font = Font(bold=True)
    for org, n in (summary.get("by_org") or {}).items():
        ws.append([org, n])
    ws.column_dimensions["A"].width = 20
    ws.column_dimensions["B"].width = 46
    ws2 = wb.create_sheet("明细")
    ws2.append(["时间", "组织", "物料编码", "送货单号", "结果", "批次", "模式"])
    for c in range(1, 8):
        ws2.cell(row=1, column=c).font = Font(bold=True)
    for r in detail_rows:
        ws2.append([r.get("time"), r.get("org"), r.get("itemCode"), r.get("deliveryNumbers"),
                    r.get("result"), r.get("batch"), r.get("mode")])
    for col, w in (("A", 20), ("B", 10), ("C", 18), ("D", 46), ("E", 34), ("F", 16), ("G", 10)):
        ws2.column_dimensions[col].width = w
    wb.save(str(path))
    return path


class RunWindowHandle:
    """运行窗口句柄（线程安全）：主线程用它推日志 / 更新摘要 / 标记完成 / 等待关闭。"""

    def __init__(self, start_dt, mode_text=""):
        self.start_dt = start_dt
        self.mode_text = mode_text
        self._q = queue.Queue()
        self._closed = threading.Event()
        self._done = threading.Event()
        self.thread = None
        self.exported_path = None   # 最近一次导出的文件路径（窗口线程写入）

    def push_log(self, line):
        self._q.put(("log", line))

    def set_summary(self, summary):
        self._q.put(("summary", summary))

    def finish(self, summary=None):
        if summary is not None:
            self.set_summary(summary)
        self._done.set()
        self._q.put(("finish", None))

    def is_done(self):
        return self._done.is_set()

    def request_export(self, path=None):
        """请窗口线程导出本轮结果（path 为空时弹出保存对话框）。"""
        self._q.put(("export", path))

    def is_closed(self):
        return self._closed.is_set()

    def wait_closed(self, timeout=None):
        return self._closed.wait(timeout)

    def close(self):
        self._q.put(("close", None))


def _build_window(tk, h, mode_text, log_path):
    from . import ui_kit
    from .console import log_file_path

    root = tk.Tk()
    root.title("美的送货检验 · 运行日志")
    root.configure(bg=ui_kit.BG)
    try:
        from . import ui_common
        ui_common.apply_window_icon(root)   # 与其他窗口一致的主程序图标（gsc_icon.ico）
    except Exception:
        pass
    try:
        root.geometry("880x720")
        root.minsize(720, 520)
    except Exception:
        pass
    fam = "Microsoft YaHei UI"
    try:
        fams = set(tk.font.families())
        for cand in ("Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI", "PingFang SC"):
            if cand in fams:
                fam = cand
                break
    except Exception:
        pass
    mono = "Consolas"
    try:
        if mono not in set(tk.font.families()):
            mono = fam
    except Exception:
        pass

    body = tk.Frame(root, bg=ui_kit.BG)
    body.pack(fill="both", expand=True, padx=18, pady=14)

    head = tk.Frame(body, bg=ui_kit.BG)
    head.pack(fill="x")
    tk.Label(head, text="运行日志", bg=ui_kit.BG, fg=ui_kit.INK, font=(fam, 20, "bold")).pack(side="left")
    badge = tk.Label(head, text="运行中", bg="#E3F0FC", fg=ui_kit.ACCENT, font=(fam, 11, "bold"), padx=10, pady=3)
    badge.pack(side="left", padx=(10, 0))
    meta = tk.Label(head, text=f"{mode_text} · 开始 {h.start_dt:%H:%M:%S}" if mode_text else f"开始 {h.start_dt:%H:%M:%S}",
                    bg=ui_kit.BG, fg=ui_kit.MUTED, font=(fam, 11))
    meta.pack(side="right")

    cards = tk.Frame(body, bg=ui_kit.BG)
    cards.pack(fill="x", pady=(10, 0))
    stat_vals = {}
    for i, (key, label) in enumerate((("submitted", "已提交"), ("skipped", "跳过"), ("failed", "失败"), ("elapsed", "耗时"))):
        cards.columnconfigure(i, weight=1, uniform="stat")
        card = ui_kit.RoundedCard(cards, padx=12, pady=8)
        card.grid(row=0, column=i, sticky="nsew", padx=(0, 8) if i < 3 else 0)
        tk.Label(card.body, text=label, bg=ui_kit.CARD, fg=ui_kit.MUTED, font=(fam, 10)).pack(anchor="w")
        v = tk.Label(card.body, text="0" if key != "elapsed" else "0:00", bg=ui_kit.CARD, fg=ui_kit.INK,
                     font=(fam, 18, "bold"))
        v.pack(anchor="w")
        stat_vals[key] = v

    orgs_lbl = tk.Label(body, text="", bg=ui_kit.BG, fg=ui_kit.MUTED, font=(fam, 11), anchor="w")
    orgs_lbl.pack(fill="x", pady=(8, 0))
    try:
        from .config import load_config, org_display
        _cfg = load_config()

        def _org_name(o):
            try:
                return org_display(_cfg, o)
            except Exception:
                return o
    except Exception:
        def _org_name(o):
            return o

    log_card = ui_kit.RoundedCard(body, padx=0, pady=0)
    log_card.pack(fill="both", expand=True, pady=(8, 0))
    log_head = tk.Frame(log_card.body, bg=ui_kit.CARD)
    log_head.pack(fill="x", padx=12, pady=(8, 4))
    tk.Label(log_head, text=f"实时日志（{Path(log_path or log_file_path()).name}）", bg=ui_kit.CARD, fg=ui_kit.MUTED,
             font=(fam, 11)).pack(side="left")
    auto_var = tk.BooleanVar(master=root, value=True)
    auto_chk = tk.Checkbutton(log_head, text="自动滚动", variable=auto_var, bg=ui_kit.CARD, activebackground=ui_kit.CARD,
                              fg=ui_kit.MUTED, selectcolor=ui_kit.CARD, font=(fam, 11), bd=0, highlightthickness=0,
                              padx=0, pady=0, cursor="hand2")
    auto_chk.pack(side="right")
    log_body = tk.Frame(log_card.body, bg=ui_kit.CARD)
    log_body.pack(fill="both", expand=True, padx=(12, 6), pady=(0, 8))
    import tkinter.ttk as ttk
    text = tk.Text(log_body, bg=ui_kit.CARD, fg=ui_kit.INK, bd=0, highlightthickness=0, font=(mono, 10),
                   wrap="none", state="disabled", insertbackground=ui_kit.INK)
    sb = ttk.Scrollbar(log_body, orient="vertical", command=text.yview)
    text.configure(yscrollcommand=sb.set)
    sb.pack(side="right", fill="y")
    text.pack(side="left", fill="both", expand=True)

    foot = tk.Frame(body, bg=ui_kit.BG)
    foot.pack(fill="x", pady=(10, 0))
    note = tk.Label(foot, text="运行中…", bg=ui_kit.BG, fg=ui_kit.MUTED, font=(fam, 11))
    note.pack(side="left")
    state = {"summary": {"start": f"{h.start_dt:%Y-%m-%d %H:%M:%S}", "end": "", "elapsed": "0:00",
                         "mode": mode_text, "submitted": 0, "skipped": 0, "failed": 0, "by_org": {}},
             "done": False, "export_path": None}

    def _refresh_summary(summary=None):
        s = state["summary"]
        if summary:
            s.update(summary)
        stat_vals["submitted"].config(text=str(s.get("submitted", 0)))
        stat_vals["skipped"].config(text=str(s.get("skipped", 0)))
        stat_vals["failed"].config(text=str(s.get("failed", 0)))
        stat_vals["elapsed"].config(text=str(s.get("elapsed") or "0:00"))
        by_org = s.get("by_org") or {}
        orgs_lbl.config(text="  ·  ".join(f"{_org_name(o)}  {n} 单" for o, n in by_org.items()) if by_org else "按组织统计：暂无提交")

    def _export(path=None):
        rows, summ = collect_run_results(h.start_dt)
        s = dict(state["summary"])
        s.update(summ)
        if not s.get("end"):
            s["end"] = f"{datetime.now():%Y-%m-%d %H:%M:%S}"
        if not s.get("elapsed"):
            s["elapsed"] = _fmt_elapsed((datetime.now() - h.start_dt).total_seconds())
        try:
            if path:
                fn = str(path)
            else:
                from tkinter import filedialog
                default = f"运行报告_{datetime.now():%Y%m%d_%H%M%S}.xlsx"
                fn = filedialog.asksaveasfilename(parent=root, title="导出本轮结果 Excel", defaultextension=".xlsx",
                                                  initialfile=default, filetypes=[("Excel 工作簿", "*.xlsx")])
                if not fn:
                    return
            out = export_run_report_xlsx(fn, s, rows)
            state["export_path"] = str(out)
            h.exported_path = str(out)
            note.config(text=f"已导出：{Path(out).name}（{len(rows)} 条明细）· 点击打开", fg=ui_kit.SUCCESS,
                        cursor="hand2")
        except Exception as exc:
            note.config(text=f"导出失败：{type(exc).__name__}: {exc}", fg=ui_kit.DANGER, cursor="")

    def _open_export(_e=None):
        p = state.get("export_path")
        if not p:
            return
        err = open_local_path(p)
        if err:
            note.config(text=f"无法打开：{Path(p).name}（{err}）", fg=ui_kit.DANGER, cursor="")

    note.bind("<Button-1>", _open_export)

    def _open_log():
        p = Path(log_path or log_file_path())
        if p.is_file():
            open_local_path(p)

    def _destroy_and_exit(code=None):
        try:
            root.destroy()
        except Exception:
            pass
        if code is not None:
            import os
            os._exit(code)

    def _on_close():
        if state["done"]:
            _destroy_and_exit()
            return
        from tkinter import messagebox
        try:
            if not messagebox.askokcancel("正在运行", "正在运行，关闭窗口将停止运行并退出。确定关闭？", parent=root):
                return
        except Exception:
            pass
        _destroy_and_exit(0)

    export_btn = ui_kit.PillButton(foot, "导出本轮结果 Excel", _export, variant="primary",
                                   font=(fam, 13, "bold"), outer_bg=ui_kit.BG, padx=16, pady=8, state="disabled")
    export_btn.pack(side="right")
    close_btn = ui_kit.PillButton(foot, "关闭", _on_close, variant="ghost", font=(fam, 13),
                                  outer_bg=ui_kit.BG, padx=14, pady=7)
    close_btn.pack(side="right", padx=(0, 8))
    open_btn = ui_kit.PillButton(foot, "打开日志文件", _open_log, variant="ghost", font=(fam, 13),
                                 outer_bg=ui_kit.BG, padx=14, pady=7, fg=ui_kit.ACCENT)
    open_btn.pack(side="right", padx=(0, 8))

    root.protocol("WM_DELETE_WINDOW", _on_close)

    def _pump():
        try:
            while True:
                kind, payload = h._q.get_nowait()
                if kind == "log":
                    text.configure(state="normal")
                    text.insert("end", payload + "\n")
                    if int(text.index("end-1c").split(".")[0]) > 4000:
                        text.delete("1.0", "500.0")
                    if auto_var.get():
                        text.see("end")
                    text.configure(state="disabled")
                elif kind == "summary":
                    _refresh_summary(payload)
                elif kind == "finish":
                    state["done"] = True
                    badge.config(text="已完成", bg="#E3F5E9", fg="#1B7F3B")
                    export_btn.config(state="normal")
                    note.config(text=f"本轮结束 · 结果已写入台账（{datetime.now():%H:%M:%S}）", fg=ui_kit.MUTED,
                                cursor="")
                    _refresh_summary()
                elif kind == "export":
                    _export(payload)
                elif kind == "close":
                    _destroy_and_exit()
                    return
        except queue.Empty:
            pass
        except Exception:
            pass
        try:
            root.after(100, _pump)
        except Exception:
            pass

    _refresh_summary()
    root.after(100, _pump)
    root.mainloop()
    h._closed.set()
    try:
        # 清掉 tkinter 全局默认根窗口引用，并注销 Tcl 回调命令，打破 tkapp ↔ 回调闭包的循环引用，
        # 确保 Tcl 解释器在窗口线程内释放（否则主线程 GC 时触发 Tcl_AsyncDelete 跨线程析构错误）
        if getattr(tk, "_default_root", None) is root:
            tk._default_root = None
        for _name in list(getattr(root, "_tclCommands", []) or []):
            try:
                root.deletecommand(_name)
            except Exception:
                pass
        import gc
        gc.collect()
    except Exception:
        pass


def start_run_window(mode_text="", start_dt=None, log_path=None):
    """在独立线程打开运行日志窗口；返回 RunWindowHandle（无 tkinter 或创建失败返回 None）。"""
    try:
        import tkinter as tk
        import tkinter.font  # noqa: F401  (确保 tk.font 可用)
    except Exception:
        return None
    h = RunWindowHandle(start_dt or datetime.now(), mode_text)

    def _ui():
        try:
            _build_window(tk, h, mode_text, log_path)
        except Exception:
            import traceback
            traceback.print_exc()
            h._closed.set()
        finally:
            try:
                import gc
                gc.collect()   # 窗口函数返回后回收闭包循环引用，确保 Tcl 对象在窗口线程内析构
            except Exception:
                pass

    t = threading.Thread(target=_ui, name="MideaRunWindow", daemon=True)
    h.thread = t
    t.start()
    return h
