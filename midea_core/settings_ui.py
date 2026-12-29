# -*- coding: utf-8 -*-
"""启动界面的「全局设置」窗口：编辑 material_specs.json 顶层 settings（检验员、批次后缀、更新源）。

保存复用规格编辑器的 editor_core.save_config_to（校验 → 重算 stats → 备份 → 原子替换），
保证与编辑器保存完全一致的校验与备份策略。
"""
from __future__ import annotations

import re

from . import config as config_mod
from . import paths

BATCH_SUFFIX_RE = re.compile(r"^[A-Za-z0-9_-]{1,12}$")
INSPECTOR_MAX = 30


def validate_settings(inspector, batch_suffix, update_source="", shared_lock_dir=""):
    """校验设置，返回 (清洗后的 (inspector, batch_suffix, update_source, shared_lock_dir), 错误列表)。"""
    ins = str(inspector or "")
    suf = str(batch_suffix or "")
    src = str(update_source or "").strip()
    lockd = str(shared_lock_dir or "").strip()
    errs = []
    if not ins.strip() or ins != ins.strip() or len(ins) > INSPECTOR_MAX \
            or any(ord(c) < 32 or ord(c) == 127 for c in ins):
        errs.append(f"检验员需为 1–{INSPECTOR_MAX} 位非空文字、首尾无空白、不含控制字符")
    if not BATCH_SUFFIX_RE.match(suf):
        errs.append("批次后缀需为 1–12 位字母/数字/下划线/连字符")
    if src and any(ord(c) < 32 for c in src):
        errs.append("更新源不能包含控制字符")
    if lockd and any(ord(c) < 32 for c in lockd):
        errs.append("共享锁目录不能包含控制字符")
    return (ins, suf, src, lockd), errs


def read_current_settings():
    """当前生效的设置（含默认值）。"""
    cur = config_mod.app_settings(refresh=True)
    return {
        "inspector": str(cur.get("inspector") or ""),
        "batch_suffix": str(cur.get("batch_suffix") or ""),
        "update_source": str(cur.get("update_source") or ""),
        "shared_lock_dir": str(cur.get("shared_lock_dir") or ""),
    }


def save_settings(inspector, batch_suffix, update_source="", shared_lock_dir=""):
    """把设置写回 material_specs.json 的 settings；返回 (ok, message)。"""
    clean, errs = validate_settings(inspector, batch_suffix, update_source, shared_lock_dir)
    if errs:
        return False, "；".join(errs)
    ins, suf, src, lockd = clean
    path = paths.SPEC_PATH
    try:
        import json
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict):
            return False, "规格表顶层不是 JSON 对象"
        settings = data.get("settings")
        if not isinstance(settings, dict):
            settings = {}
        settings["inspector"] = ins
        settings["batch_suffix"] = suf
        if src:
            settings["update_source"] = src
        else:
            settings.pop("update_source", None)
        if lockd:
            settings["shared_lock_dir"] = lockd
        else:
            settings.pop("shared_lock_dir", None)
        data["settings"] = settings
        try:
            from editor_core import save_config_to
            save_config_to(data, path)
        except ImportError:
            tmp = path.with_name(path.name + ".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
            tmp.replace(path)
        config_mod.app_settings(refresh=True)
        return True, (f"已保存：检验员 {ins} · 批次后缀 {suf}" + (f" · 更新源 {src}" if src else "")
                      + (f" · 共享锁目录 {lockd}" if lockd else ""))
    except Exception as exc:
        return False, f"保存失败：{type(exc).__name__}: {exc}"


def open_settings_dialog(root, fam, on_saved=None):
    """弹出「全局设置」模态窗口；保存成功后调用 on_saved(message)。"""
    import tkinter as tk
    from tkinter import messagebox

    cur = read_current_settings()
    top = tk.Toplevel(root)
    top.title("全局设置")
    top.configure(bg="#FFFFFF")
    top.resizable(False, False)
    try:
        top.transient(root)
        top.grab_set()
    except Exception:
        pass

    body = tk.Frame(top, bg="#FFFFFF")
    body.pack(fill="both", expand=True, padx=18, pady=14)
    tk.Label(body, text="全局设置", bg="#FFFFFF", fg="#1F2937", font=(fam, 11, "bold"), anchor="w").pack(fill="x")
    tk.Label(body, text="保存到 material_specs.json 顶层 settings，立即生效（下次运行/填表使用）。",
             bg="#FFFFFF", fg="#6B7280", font=(fam, 8), anchor="w").pack(fill="x", pady=(2, 10))

    grid = tk.Frame(body, bg="#FFFFFF")
    grid.pack(fill="x")
    ins_var = tk.StringVar(master=top, value=cur["inspector"])
    suf_var = tk.StringVar(master=top, value=cur["batch_suffix"])
    src_var = tk.StringVar(master=top, value=cur["update_source"])
    lock_var = tk.StringVar(master=top, value=cur["shared_lock_dir"])
    rows = (
        ("检验员", ins_var, 26, "填写在检验表「检验员」栏的姓名"),
        ("批次后缀", suf_var, 16, "批号为 CP+日期+后缀，如 01P06"),
        ("更新源", src_var, 44, "可选：共享目录 / update.json 路径或 URL，用于「检查更新」"),
        ("共享锁目录", lock_var, 44, "可选：多台电脑共用的共享文件夹，防止同时处理同一物料重复提交"),
    )
    for i, (label, var, width, hint) in enumerate(rows):
        tk.Label(grid, text=label, bg="#FFFFFF", fg="#374151", font=(fam, 9), anchor="e", width=8).grid(
            row=i * 2, column=0, sticky="e", pady=(4, 0))
        tk.Entry(grid, textvariable=var, width=width, font=(fam, 10), relief="flat", highlightthickness=1,
                 highlightbackground="#D1D5DB", highlightcolor="#2563EB").grid(
            row=i * 2, column=1, sticky="w", padx=(8, 0), ipady=3)
        tk.Label(grid, text=hint, bg="#FFFFFF", fg="#9CA3AF", font=(fam, 8), anchor="w").grid(
            row=i * 2 + 1, column=1, sticky="w", padx=(8, 0))

    msg = tk.Label(body, text="", bg="#FFFFFF", fg="#B91C1C", font=(fam, 8), anchor="w", justify="left",
                   wraplength=420)
    msg.pack(fill="x", pady=(8, 6))

    def _save():
        ok, text = save_settings(ins_var.get(), suf_var.get(), src_var.get(), lock_var.get())
        if not ok:
            msg.config(text=text, fg="#B91C1C")
            return
        messagebox.showinfo("全局设置", text, parent=top)
        top.destroy()
        if on_saved:
            try:
                on_saved(text)
            except Exception:
                pass

    btns = tk.Frame(body, bg="#FFFFFF")
    btns.pack(fill="x")
    tk.Button(btns, text="保存", command=_save, bg="#2563EB", fg="#FFFFFF", relief="flat", bd=0,
              padx=18, pady=5, font=(fam, 9, "bold"), cursor="hand2").pack(side="right")
    tk.Button(btns, text="取消", command=top.destroy, bg="#F3F4F6", fg="#374151", relief="flat", bd=0,
              padx=14, pady=5, font=(fam, 9), cursor="hand2").pack(side="right", padx=(0, 8))
    return top
