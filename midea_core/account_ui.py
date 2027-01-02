# -*- coding: utf-8 -*-
"""平台账号脱敏显示与修改对话框（主程序启动界面使用；保存后立即刷新凭据与界面提示）。"""
from __future__ import annotations

import os
import sys

from . import credentials, ui_clipboard, ui_common


def mask_account_name(username, fallback="未配置"):
    """账号脱敏显示：保留首尾少量字符，中间用 *** 代替。"""
    user = str(username or "").strip()
    if not user:
        return fallback
    if len(user) <= 2:
        return user[0] + "***"
    if len(user) <= 4:
        return user[0] + "***" + user[-1]
    return user[:2] + "***" + user[-2:]


def window_is_active(win):
    """判断 Tk 窗口当前是否为前台活动窗口（Windows 用 GetForegroundWindow；其它平台退回焦点判断）。"""
    try:
        if not win.winfo_exists():
            return False
    except Exception:
        return False
    if os.name == "nt":
        try:
            import ctypes
            fg = ctypes.windll.user32.GetForegroundWindow()
            if not fg:
                return False
            hwnd = int(win.winfo_id())
            while True:
                parent = ctypes.windll.user32.GetParent(hwnd)
                if not parent:
                    break
                hwnd = parent
            return fg == hwnd or bool(ctypes.windll.user32.IsChild(hwnd, fg))
        except (OSError, AttributeError, ValueError):
            pass
    try:
        return win.focus_displayof() is not None
    except Exception:
        return True


def _refresh_cli_credentials():
    """同步 cli 模块级 GSC_USER/GSC_PASS（若已导入），保证下一次运行立刻用新账号。"""
    try:
        credentials.reload_credentials()
        cli_mod = sys.modules.get("midea_core.cli")
        if cli_mod is not None:
            cli_mod.GSC_USER = credentials.GSC_USER
            cli_mod.GSC_PASS = credentials.GSC_PASS
    except Exception:
        pass


def open_account_dialog(root, fam, mono=None, on_saved=None):
    """弹出「修改平台账号」模态对话框；返回 {"saved": bool, "message": str}。
    用户名/密码默认以星号显示；窗口失焦或关闭时自动恢复星号并清空敏感剪贴板。"""
    import tkinter as tk
    from tkinter import ttk

    mono = mono or fam
    info = credentials.read_credentials()
    env_override = bool(os.environ.get("MIDEA_GSC_USER", "").strip() and os.environ.get("MIDEA_GSC_PASS"))
    result = {"saved": False, "message": ""}
    top = tk.Toplevel(root)
    top.title("修改平台账号")
    top.configure(bg="#FFFFFF")
    top.resizable(False, False)
    try:
        top.transient(root)
    except Exception:
        pass
    body = tk.Frame(top, bg="#FFFFFF")
    body.pack(fill="both", expand=True, padx=18, pady=14)
    tk.Label(body, text="平台账号（保存后主程序/编辑器立即生效）", bg="#FFFFFF", fg="#1F2937",
             font=(fam, 12, "bold"), anchor="w").pack(fill="x")
    tk.Label(body, text="保存位置：同目录 credentials.json（Windows 默认加密，仅本机可解）；不会把密码写入日志。",
             bg="#FFFFFF", fg="#6B7280", font=(fam, 10), anchor="w").pack(fill="x", pady=(2, 10))

    user_var = tk.StringVar(master=top, value=str(info.get("username") or ""))
    pass_var = tk.StringVar(master=top, value=str(info.get("password") or ""))
    show_var = tk.BooleanVar(master=top, value=False)
    default_enc = bool(info.get("encrypted"))
    if os.name == "nt" and (not info.get("exists") or info.get("decrypt_failed")):
        default_enc = True
    encrypt_var = tk.BooleanVar(master=top, value=default_enc)

    form = tk.Frame(body, bg="#FFFFFF")
    form.pack(fill="x")
    tk.Label(form, text="用户名", bg="#FFFFFF", fg="#374151", font=(fam, 11), width=6, anchor="w").grid(
        row=0, column=0, sticky="w", pady=4)
    user_entry = tk.Entry(form, textvariable=user_var, show="*", width=34, font=(mono, 12),
                          relief="solid", bd=1, highlightthickness=1, highlightcolor="#2563EB")
    user_entry.grid(row=0, column=1, sticky="ew", pady=4)
    tk.Label(form, text="密码", bg="#FFFFFF", fg="#374151", font=(fam, 11), width=6, anchor="w").grid(
        row=1, column=0, sticky="w", pady=4)
    pass_entry = tk.Entry(form, textvariable=pass_var, show="*", width=34, font=(mono, 12),
                          relief="solid", bd=1, highlightthickness=1, highlightcolor="#2563EB")
    pass_entry.grid(row=1, column=1, sticky="ew", pady=4)
    for ent in (user_entry, pass_entry):
        ent._midea_secret = True
    show_cb = tk.Checkbutton(form, text="显示（窗口失焦后自动恢复星号）", variable=show_var, bg="#FFFFFF",
                             activebackground="#FFFFFF", fg="#374151", font=(fam, 10), anchor="w",
                             takefocus=0)
    show_cb.grid(row=2, column=1, sticky="w", pady=(2, 0))
    enc_cb = tk.Checkbutton(
        form, text="加密保存（仅本机当前 Windows 用户可解，换电脑需重新填写）", variable=encrypt_var,
        bg="#FFFFFF", activebackground="#FFFFFF", fg="#374151", font=(fam, 10), anchor="w",
        takefocus=0,
    )
    enc_cb.grid(row=3, column=1, sticky="w", pady=(2, 0))
    if os.name != "nt":
        enc_cb.config(state="disabled")
    hint = "提示：当前使用环境变量 MIDEA_GSC_USER / MIDEA_GSC_PASS，环境变量优先于本文件。" if env_override else ""
    msg_lbl = tk.Label(body, text=hint, bg="#FFFFFF", fg="#B45309" if hint else "#6B7280",
                       font=(fam, 10), justify="left", anchor="w", wraplength=360)
    msg_lbl.pack(fill="x", pady=(8, 8))

    def _set_show():
        mask = "" if show_var.get() else "*"
        try:
            user_entry.config(show=mask)
            pass_entry.config(show=mask)
        except Exception:
            pass
        if mask == "*":
            ui_clipboard.clear_secret_clipboard(top)

    def _on_focus_out(_e=None):
        def _check():
            try:
                if top.winfo_exists() and not window_is_active(top) and show_var.get():
                    show_var.set(False)
                    _set_show()
            except Exception:
                pass
        try:
            top.after(80, _check)
        except Exception:
            pass

    show_cb.config(command=_set_show)
    top.bind("<FocusOut>", _on_focus_out, add="+")
    user_entry.bind("<Return>", lambda _e: _save())
    pass_entry.bind("<Return>", lambda _e: _save())
    top.bind("<Escape>", lambda _e: _cancel())

    def _cancel():
        try:
            ui_clipboard.clear_secret_clipboard(top)
        except Exception:
            pass
        try:
            top.grab_release()
        except Exception:
            pass
        top.destroy()

    def _save():
        user = user_var.get().strip()
        pwd = pass_var.get()
        if not user:
            msg_lbl.config(text="平台用户名不能为空。", fg="#DC2626")
            user_entry.focus_set()
            return
        if not pwd:
            msg_lbl.config(text="平台密码不能为空。", fg="#DC2626")
            pass_entry.focus_set()
            return
        ok, msg = credentials.save_credentials(
            user, pwd, encrypt=bool(encrypt_var.get()) if os.name == "nt" else False)
        if not ok:
            msg_lbl.config(text=msg, fg="#DC2626")
            return
        _refresh_cli_credentials()
        result["saved"] = True
        result["message"] = f"已保存平台账号：{mask_account_name(user)}"
        try:
            ui_clipboard.clear_secret_clipboard(top)
        except Exception:
            pass
        if callable(on_saved):
            try:
                on_saved(result["message"])
            except Exception:
                pass
        try:
            top.grab_release()
        except Exception:
            pass
        top.destroy()

    btns = tk.Frame(body, bg="#FFFFFF")
    btns.pack(fill="x")
    tk.Button(btns, text="保存账号", command=_save, bg="#2563EB", fg="#FFFFFF", activebackground="#1D4ED8",
              activeforeground="#FFFFFF", relief="flat", font=(fam, 11, "bold"), padx=16, pady=5,
              cursor="hand2").pack(side="right")
    tk.Button(btns, text="取消", command=_cancel, bg="#F3F4F6", fg="#374151", activebackground="#E5E7EB",
              relief="flat", font=(fam, 11), padx=14, pady=5, cursor="hand2").pack(side="right", padx=(0, 8))
    try:
        ui_clipboard.install_clipboard_support(top)
    except Exception:
        pass
    ui_common.center_window(top, root)
    top.protocol("WM_DELETE_WINDOW", _cancel)
    try:
        top.grab_set()
        user_entry.focus_set()
        root.wait_window(top)
    except Exception:
        pass
    return result