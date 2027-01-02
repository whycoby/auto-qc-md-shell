# -*- coding: utf-8 -*-
"""「关于 / 诊断」窗口：展示程序版本与 payload 版本，一键导出诊断包。"""
from __future__ import annotations

import os
import tkinter as tk
from tkinter import filedialog, messagebox

from . import console, diagnostics, paths, ui_clipboard, ui_common


def _info_text():
    v = diagnostics.app_version_info()
    cfg = diagnostics.summarize_config_file()
    arc = diagnostics.summarize_archive()
    lines = [
        "美的平台自动填质检报告 · 规格编辑器",
        f"程序版本：{v['app_version']}",
        f"运行包 payload 版本：{v['payload_version']}",
        f"运行形态：{'单文件释放运行' if v['frozen'] else '源码运行'}",
        f"程序目录：{v['app_dir']}",
        f"规格表：{cfg.get('path', '')}",
    ]
    if cfg.get("ok"):
        lines.append(f"规格表校验：通过（{cfg.get('sets')} 脚本集 · {cfg.get('exec_orgs')} 可执行组织 · "
                     f"{cfg.get('materials')} 物料 · {cfg.get('rows', 0):,} 行）")
    else:
        lines.append(f"规格表校验：未通过 — {cfg.get('error') or '未知问题'}")
    lines.append(f"平台项目缓存：{arc.get('ok', 0)} 条可用，过期 {arc.get('expired', 0)} 条，"
                 f"旧版缺原文 {arc.get('stale_cells', 0)} 条")
    lines.append(f"运行日志：{v['log_file']}")
    lines.append(f"Python：{v['python']} · {v['platform']}")
    return "\n".join(lines)


def show_about_dialog(root, fam):
    """弹出模态「关于 / 诊断」对话框。"""
    top = tk.Toplevel(root)
    top.title("关于 / 诊断")
    top.configure(bg="#FFFFFF")
    top.resizable(False, False)
    try:
        top.transient(root)
    except Exception:
        pass
    body = tk.Frame(top, bg="#FFFFFF")
    body.pack(fill="both", expand=True, padx=16, pady=12)
    tk.Label(body, text="关于 / 诊断", bg="#FFFFFF", fg="#1F2937", font=(fam, 13, "bold"),
             anchor="w").pack(fill="x")
    text = tk.Text(body, width=78, height=11, font=("Consolas", 9), relief="solid", bd=1,
                   bg="#F8FAFC", fg="#1F2937", wrap="word", padx=8, pady=6)
    text.insert("1.0", _info_text())
    text.config(state="disabled")
    text.pack(fill="both", expand=True, pady=(6, 10))
    msg_lbl = tk.Label(body, text="诊断包包含版本、配置校验、缓存概况、最近错误与日志尾部，不包含密码。",
                       bg="#FFFFFF", fg="#6B7280", font=(fam, 10), anchor="w", justify="left", wraplength=520)
    msg_lbl.pack(fill="x", pady=(0, 8))

    def _export():
        default = diagnostics.default_diagnostics_name()
        fn = filedialog.asksaveasfilename(
            parent=top, title="导出诊断包", defaultextension=".zip",
            initialdir=str(paths.SPEC_PATH.parent), initialfile=default,
            filetypes=[("诊断包 ZIP", "*.zip")],
        )
        if not fn:
            return
        try:
            dest, info = diagnostics.export_diagnostics_zip(fn)
        except (OSError, ValueError) as exc:
            messagebox.showerror("导出诊断包失败", f"{type(exc).__name__}: {exc}", parent=top)
            return
        console.log(f"已导出诊断包：{dest}（版本 {info.get('app_version')} / payload {info.get('payload_version')}）")
        msg_lbl.config(text=f"已导出诊断包：{dest}", fg="#15803D")

    def _open_logs():
        try:
            folder = paths.LOG_DIR
            folder.mkdir(parents=True, exist_ok=True)
            if os.name == "nt":
                os.startfile(str(folder))
            else:
                msg_lbl.config(text=f"日志目录：{folder}", fg="#374151")
        except OSError as exc:
            msg_lbl.config(text=f"打开日志目录失败：{exc}", fg="#B91C1C")

    def _close():
        try:
            top.grab_release()
        except Exception:
            pass
        top.destroy()

    btns = tk.Frame(body, bg="#FFFFFF")
    btns.pack(fill="x")
    tk.Button(btns, text="导出诊断包", command=_export, bg="#2563EB", fg="#FFFFFF",
              activebackground="#1D4ED8", activeforeground="#FFFFFF", relief="flat",
              font=(fam, 11, "bold"), padx=14, pady=5, cursor="hand2").pack(side="left")
    tk.Button(btns, text="打开日志目录", command=_open_logs, bg="#F3F4F6", fg="#374151",
              activebackground="#E5E7EB", relief="flat", font=(fam, 11), padx=12, pady=5,
              cursor="hand2").pack(side="left", padx=(8, 0))
    tk.Button(btns, text="关闭", command=_close, bg="#F3F4F6", fg="#374151",
              activebackground="#E5E7EB", relief="flat", font=(fam, 11), padx=14, pady=5,
              cursor="hand2").pack(side="right")
    try:
        ui_clipboard.install_clipboard_support(top)
    except Exception:
        pass
    top.bind("<Escape>", lambda _e: _close())
    top.protocol("WM_DELETE_WINDOW", _close)
    ui_common.center_window(top, root)
    try:
        top.grab_set()
        root.wait_window(top)
    except Exception:
        pass