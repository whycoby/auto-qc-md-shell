# -*- coding: utf-8 -*-
"""台账查看：读取 ledger.csv（时间 / 组织 / 物料 / 送货单号 / 原 qmsNumber / 结果 / 批次），
支持关键字筛选与导出 Excel（缺 openpyxl 时退回 CSV）。只读展示，不改台账。"""
from __future__ import annotations

import csv
from pathlib import Path

from . import paths

LEDGER_HEADERS = ["time", "org", "itemCode", "deliveryNumbers", "qmsBefore", "result", "batch", "mode"]
LEDGER_COLUMN_TITLES = ["时间", "库存组织", "物料编码", "送货单号", "原 qmsNumber", "结果", "批次", "类型"]


def ledger_path():
    return Path(paths.LEDGER)


def read_ledger(path=None, limit=None):
    """读取台账 CSV 为字典列表（新的在前）；文件不存在/损坏返回空列表。limit 只取最近 N 条。"""
    p = Path(path) if path else ledger_path()
    try:
        if not p.is_file():
            return []
        with p.open("r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh)
            rows = []
            for r in reader:
                if not r:
                    continue
                extra = r.pop(None, None)
                if extra and "mode" not in r:
                    r["mode"] = extra[0] if isinstance(extra, list) else str(extra)
                if any((v or "").strip() for v in r.values() if isinstance(v, str)):
                    rows.append(dict(r))
    except (OSError, csv.Error, UnicodeDecodeError):
        return []
    rows.reverse()
    if limit is not None:
        rows = rows[:max(0, int(limit))]
    return rows


def filter_rows(rows, keyword=""):
    """按关键字筛选（时间/组织/物料/送货单号/结果 任一列包含关键字，不区分大小写）。"""
    kw = str(keyword or "").strip().lower()
    if not kw:
        return list(rows)
    out = []
    for r in rows:
        if any(kw in str(v or "").lower() for v in r.values()):
            out.append(r)
    return out


def summarize(rows):
    """台账概况：(总条数, 成功提交条数, 跳过条数)。"""
    total = len(rows)
    ok = 0
    skipped = 0
    for r in rows:
        res = str(r.get("result") or "")
        low = res.lower()
        if "skip" in low:
            skipped += 1
        elif low.startswith("submitted"):
            ok += 1
        # filled_dry_run（干跑只填不提交）既不算提交成功也不算跳过，避免“成功”数虚高
    return total, ok, skipped


def export_rows(rows, dest):
    """导出台账行到 .xlsx（优先，需 openpyxl）或 .csv；返回实际写入的 Path。"""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.suffix.lower() == ".xlsx":
        try:
            from openpyxl import Workbook
            wb = Workbook()
            ws = wb.active
            ws.title = "台账"
            ws.append(LEDGER_COLUMN_TITLES)
            for r in rows:
                ws.append([r.get(h, "") for h in LEDGER_HEADERS])
            wb.save(dest)
            return dest
        except ImportError:
            dest = dest.with_suffix(".csv")
    with dest.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(LEDGER_COLUMN_TITLES)
        for r in rows:
            w.writerow([r.get(h, "") for h in LEDGER_HEADERS])
    return dest


def open_ledger_window(root, fam):
    """弹出「台账查看」窗口（非模态 Toplevel）；读取 ledger.csv 并支持筛选/导出。"""
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    top = tk.Toplevel(root)
    top.title("提交台账 · 查看与导出")
    top.configure(bg="#FFFFFF")
    top.geometry("980x560")
    try:
        top.transient(root)
    except Exception:
        pass

    body = tk.Frame(top, bg="#FFFFFF")
    body.pack(fill="both", expand=True, padx=14, pady=10)
    tk.Label(body, text="提交台账（ledger.csv）", bg="#FFFFFF", fg="#1F2937", font=(fam, 12, "bold"),
             anchor="w").pack(fill="x")

    bar = tk.Frame(body, bg="#FFFFFF")
    bar.pack(fill="x", pady=(6, 6))
    tk.Label(bar, text="筛选", bg="#FFFFFF", fg="#6B7280", font=(fam, 11)).pack(side="left")
    kw_var = tk.StringVar(master=top, value="")
    entry = tk.Entry(bar, textvariable=kw_var, width=34, font=(fam, 12), relief="flat",
                     highlightthickness=1, highlightbackground="#D1D5DB", highlightcolor="#2563EB")
    entry.pack(side="left", padx=(6, 6), ipady=2)
    count_var = tk.StringVar(master=top, value="")

    columns = ("time", "org", "itemCode", "deliveryNumbers", "result", "batch", "mode")
    tree = ttk.Treeview(body, columns=columns, show="headings", height=18)
    widths = {"time": 140, "org": 82, "itemCode": 130, "deliveryNumbers": 230, "result": 210, "batch": 86, "mode": 70}
    for col, title in zip(columns, ("时间", "库存组织", "物料编码", "送货单号", "结果", "批次", "类型")):
        tree.heading(col, text=title)
        tree.column(col, width=widths[col], anchor="w")
    sb = ttk.Scrollbar(body, orient="vertical", command=tree.yview)
    tree.configure(yscrollcommand=sb.set)
    tk.Label(body, textvariable=count_var, bg="#FFFFFF", fg="#6B7280", font=(fam, 10), anchor="w").pack(
        side="bottom", fill="x", pady=(6, 0))
    sb.pack(side="right", fill="y")
    tree.pack(side="left", fill="both", expand=True)

    state = {"rows": read_ledger()}

    def refresh(*_a):
        rows = filter_rows(state["rows"], kw_var.get())
        tree.delete(*tree.get_children())
        for r in rows[:2000]:
            tree.insert("", "end", values=tuple(r.get(h, "") for h in columns))
        total, ok, skipped = summarize(rows)
        count_var.set(f"显示 {min(len(rows), 2000)}/{len(rows)} 条（全部 {total} 条：成功约 {ok} 条，跳过 {skipped} 条）")

    def reload():
        state["rows"] = read_ledger()
        refresh()

    def export():
        rows = filter_rows(state["rows"], kw_var.get())
        if not rows:
            messagebox.showinfo("导出", "当前筛选没有可导出的台账记录", parent=top)
            return
        fn = filedialog.asksaveasfilename(
            parent=top, title="导出台账", defaultextension=".xlsx", initialdir=str(ledger_path().parent),
            initialfile="提交台账.xlsx", filetypes=[("Excel 工作簿", "*.xlsx"), ("CSV 文件", "*.csv")],
        )
        if not fn:
            return
        try:
            dest = export_rows(rows, fn)
        except (OSError, ValueError) as exc:
            messagebox.showerror("导出台账失败", f"{type(exc).__name__}: {exc}", parent=top)
            return
        messagebox.showinfo("导出台账", f"已导出 {len(rows)} 条到：\n{dest}", parent=top)

    def clear_kw():
        kw_var.set("")
        refresh()

    tk.Button(bar, text="筛选", command=refresh, bg="#2563EB", fg="#FFFFFF", relief="flat", bd=0,
              padx=12, pady=3, font=(fam, 11, "bold"), cursor="hand2").pack(side="left")
    tk.Button(bar, text="清空", command=clear_kw, bg="#F3F4F6", fg="#374151", relief="flat", bd=0,
              padx=10, pady=3, font=(fam, 11), cursor="hand2").pack(side="left", padx=(6, 0))
    tk.Button(bar, text="刷新", command=reload, bg="#F3F4F6", fg="#374151", relief="flat", bd=0,
              padx=10, pady=3, font=(fam, 11), cursor="hand2").pack(side="left", padx=(6, 0))
    tk.Button(bar, text="导出 Excel/CSV", command=export, bg="#15803D", fg="#FFFFFF", relief="flat", bd=0,
              padx=12, pady=3, font=(fam, 11, "bold"), cursor="hand2").pack(side="right")
    kw_var.trace_add("write", lambda *a: refresh())
    entry.bind("<Return>", lambda _e: refresh())
    refresh()
    return top
