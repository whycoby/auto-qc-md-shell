# -*- coding: utf-8 -*-
"""界面公共小工具：窗口图标、DPI 感知/缩放、字体选择、弹窗居中、原子写文件。
主程序（picker 等）与规格编辑器（editor_core 等）共用，避免多处重复实现。"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

from . import paths

try:
    import tkinter as tk
except Exception:  # pragma: no cover - 无 tkinter 时静默跳过
    tk = None


def gsc_icon_path():
    """主程序图标路径（同目录 gsc_icon.ico，其次 assets/gsc_icon.ico）；都没有返回 None。"""
    for cand in (paths.APP_DIR / "gsc_icon.ico", paths.APP_DIR / "assets" / "gsc_icon.ico"):
        try:
            if cand.is_file():
                return cand
        except Exception:
            continue
    return None


def safe_iconbitmap(win, path):
    try:
        if getattr(win, "_gsc_icon_set", False):
            return
        win.iconbitmap(path)
        win._gsc_icon_set = True
    except Exception:
        pass


_safe_iconbitmap = safe_iconbitmap


def apply_window_icon(win):
    """给单个 Tk 窗口设置主程序图标（找不到图标或设置失败时静默忽略）。
    窗口已隐藏（withdrawn）或已显示时直接 iconbitmap（隐藏状态下不会把窗口弹出来）；
    窗口是 normal 但还没显示时改为在首次 <Map> 时设置，避免 iconbitmap 提前把窗口显示出来（200x200 闪一下）。"""
    try:
        ico = gsc_icon_path()
        if ico is None:
            return
        try:
            state = win.state()
        except Exception:
            state = ""
        if win.winfo_ismapped() or state == "withdrawn":
            win.iconbitmap(str(ico))
            win._gsc_icon_set = True
            return
        win.bind("<Map>", lambda _e, w=win, p=str(ico): safe_iconbitmap(w, p), add="+")
    except Exception:
        pass


def install_toplevel_icon_hook(root=None, ico_path=None):
    """让此后创建的所有 Toplevel 弹窗（关于/账号/流水/设置/规格编辑器/行数核对等）都使用主程序图标。
    只装一次；图标缺失或无 tkinter 时静默跳过。"""
    if tk is None or getattr(tk.Toplevel, "_gsc_icon_hooked", False):
        return
    try:
        ico = Path(ico_path) if ico_path else gsc_icon_path()
        if ico is None or not ico.is_file():
            return
        orig_init = tk.Toplevel.__init__

        def _init(self, master=None, cnf={}, **kw):
            orig_init(self, master, cnf, **kw)
            try:
                self.bind("<Map>", lambda _e, w=self, p=str(ico): safe_iconbitmap(w, p), add="+")
            except Exception:
                pass

        tk.Toplevel.__init__ = _init
        tk.Toplevel._gsc_icon_hooked = True
    except Exception:
        pass


def pick_font_family(fams=None, tkfont=None):
    """选界面字体。fams 可传入已枚举好的字体族集合，避免重复调用 tkfont.families()（Windows 上较慢）。"""
    if fams is None:
        if tkfont is None:
            try:
                import tkinter.font as tkfont
            except Exception:
                return "TkDefaultFont"
        try:
            fams = set(tkfont.families())
        except Exception:
            return "TkDefaultFont"
    for name in ("Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI", "SimSun"):
        if name in fams:
            return name
    return "TkDefaultFont"


def enable_dpi_awareness():
    """Windows 高分屏：声明 DPI 感知，避免窗口被系统位图拉伸发虚（须在创建第一个 Tk 之前调用）。"""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def apply_tk_dpi_scaling(root):
    """按屏幕实际 DPI 设置 Tk 缩放（仅在与当前缩放不同时设置）。"""
    try:
        dpi = float(root.winfo_fpixels("1i"))
        want = max(1.0, dpi / 72.0)
        cur = float(root.tk.call("tk", "scaling"))
        if abs(cur - want) > 0.02:
            root.tk.call("tk", "scaling", want)
    except Exception:
        pass


def dpi_scale_factor(root):
    """屏幕 DPI 相对 96dpi 的倍率（100%=1.0，125%=1.25，150%=1.5），限制在 1.0–3.0；取不到时回退 1.0。"""
    try:
        return max(1.0, min(3.0, float(root.winfo_fpixels("1i")) / 96.0))
    except Exception:
        return 1.0


def ui_px(root, px):
    """按屏幕 DPI 相对 96dpi 的倍率换算固定像素尺寸（字体经 tk scaling 放大后，窗口宽度/列表高度同步放大）。"""
    try:
        scale = max(1.0, min(3.0, float(root.winfo_fpixels("1i")) / 96.0))
    except Exception:
        scale = 1.0
    return int(round(px * scale))


def center_window(top, root, *, y_div=3):
    """按父窗口居中定位弹窗（y_div=3 时垂直偏上 1/3 处）；失败静默忽略。"""
    try:
        top.update_idletasks()
        w, h = top.winfo_reqwidth(), top.winfo_reqheight()
        x = root.winfo_rootx() + max(0, (root.winfo_width() - w) // 2)
        y = root.winfo_rooty() + max(0, (root.winfo_height() - h) // y_div)
        top.geometry(f"+{x}+{y}")
    except Exception:
        pass


def atomic_write_text(path, text, *, prefix="tmp_", encoding="utf-8"):
    """原子写文本文件：同目录临时文件 + fsync + os.replace；失败时清理临时文件并抛出异常。"""
    p = Path(path)
    fd, tmp = tempfile.mkstemp(prefix=prefix, suffix=".tmp", dir=str(p.parent))
    try:
        with os.fdopen(fd, "w", encoding=encoding, newline="\n") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, p)
    finally:
        if os.path.exists(tmp):
            try:
                os.unlink(tmp)
            except OSError:
                pass
