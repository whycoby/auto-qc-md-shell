# -*- coding: utf-8 -*-
"""日志输出、Windows 控制台附着/新建/显示隐藏与致命错误提示。"""
from __future__ import annotations

import os
import re
import sys
import threading
from collections import deque
from datetime import datetime

LOG_MAX_BYTES = 2 * 1024 * 1024   # 单个日志文件最大 2MB，超过轮转保留 3 个历史文件
LOG_KEEP_FILES = 3
_LOG_LOCK = threading.Lock()
_PRINT_LOCK = threading.Lock()
_LOG_PREFIX = threading.local()
_RECENT_ERRORS = deque(maxlen=30)


def set_log_prefix(prefix=""):
    """设置当前线程后续日志前缀（并行标签页 worker 用于区分 [标签1] 等来源）；空字符串清除。"""
    _LOG_PREFIX.value = str(prefix or "")


def _current_log_prefix():
    try:
        return getattr(_LOG_PREFIX, "value", "") or ""
    except Exception:
        return ""


def sanitize_log_text(text):
    """日志脱敏：把 --password / password= / 密码： 后的值替换成 ***。
    先做关键字快速判断，绝大多数普通日志不跑正则。"""
    s = str(text if text is not None else "")
    if "password" not in s.lower() and "密码" not in s:
        return s
    s = re.sub(r"(?i)(--password(?:=|\s+))(\S+)", r"\1***", s)
    s = re.sub(r"(?i)((?:password|密码)\s*[=:：]\s*)(\S+)", r"\1***", s)
    return s


def log_file_path():
    """运行日志文件路径（LOG_DIR/midea.log；不可写时写日志失败静默忽略，不影响主流程）。"""
    from . import paths
    return paths.LOG_DIR / "midea.log"


def _rotate_log_file(path):
    try:
        if not path.is_file() or path.stat().st_size < LOG_MAX_BYTES:
            return
        for i in range(LOG_KEEP_FILES, 1, -1):
            src = path.with_name(f"{path.name}.{i - 1}")
            dst = path.with_name(f"{path.name}.{i}")
            if src.is_file():
                os.replace(src, dst)
        os.replace(path, path.with_name(path.name + ".1"))
    except OSError:
        pass


def _write_file_log(level, text):
    """追加写本地轮转日志（text 须已脱敏）；任何 IO 异常都静默忽略（日志不能影响业务）。"""
    try:
        p = log_file_path()
        line = f"[{datetime.now():%Y-%m-%d %H:%M:%S}] [{level}] {text}\n"
        with _LOG_LOCK:
            p.parent.mkdir(parents=True, exist_ok=True)
            _rotate_log_file(p)
            with open(p, "a", encoding="utf-8", newline="\n") as f:
                f.write(line)
    except OSError:
        pass
    except (UnicodeError, ValueError):
        pass


def _safe_print(line):
    """控制台被关闭/管道断开时 print 可能抛 OSError/BrokenPipeError；吞掉，不能影响业务日志调用方。"""
    with _PRINT_LOCK:
        try:
            print(line, flush=True)
        except (OSError, ValueError):
            pass


_LOG_SINKS = []


def add_log_sink(fn):
    """注册日志回调（如运行窗口）：每条 log() 的文本行（含 [HH:MM:SS] 前缀）同步喂给回调；回调异常静默忽略。"""
    if callable(fn) and fn not in _LOG_SINKS:
        _LOG_SINKS.append(fn)


def remove_log_sink(fn):
    try:
        _LOG_SINKS.remove(fn)
    except ValueError:
        pass


def log(msg):
    raw = f"{_current_log_prefix()}{msg}"
    text = sanitize_log_text(raw)
    line = f"[{datetime.now():%H:%M:%S}] {text}"
    _safe_print(line)
    _write_file_log("INFO", text)
    for fn in list(_LOG_SINKS):
        try:
            fn(line)
        except Exception:
            pass


def record_error(msg, exc=None):
    """记录最近错误（内存环形列表 + 日志文件）；诊断导出时附带，包含异常堆栈。"""
    import traceback
    text = sanitize_log_text(f"{_current_log_prefix()}{msg}")
    tb = ""
    if exc is not None:
        try:
            tb = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)).strip()
        except Exception:
            tb = f"{type(exc).__name__}: {exc}"
        if tb:
            text = (text + "\n" + tb).strip()
    try:
        _RECENT_ERRORS.append({"time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "message": text})
    except Exception:
        pass
    _safe_print(f"[{datetime.now():%H:%M:%S}] 错误: {text}")
    _write_file_log("ERROR", text)


def get_recent_errors():
    try:
        return list(_RECENT_ERRORS)
    except Exception:
        return []


_DEBUG_ENABLED = str(os.environ.get("MIDEA_DEBUG") or "").strip().lower() not in ("", "0", "false", "no")


def debug_log(msg, exc=None):
    """MIDEA_DEBUG=1 时把详细异常栈写入 DEBUG 日志（不打印到控制台）；默认完全静默。"""
    if not _DEBUG_ENABLED:
        return
    text = sanitize_log_text(str(msg))
    if exc is not None:
        import traceback
        try:
            text = text + "\n" + "".join(
                traceback.format_exception(type(exc), exc, exc.__traceback__)).strip()
        except Exception:
            text = text + f" ({type(exc).__name__}: {exc})"
    for line in text.splitlines():
        _write_file_log("DEBUG", line)


def notify_run_end(ok=True, text=""):
    """批量运行结束提示音（Windows MessageBeep；失败/非 Windows 静默，不影响流程）。"""
    if str(os.environ.get("MIDEA_NO_SOUND") or "").strip() not in ("", "0", "false"):
        return
    try:
        import winsound
        winsound.MessageBeep(winsound.MB_OK if ok else winsound.MB_ICONHAND)
    except Exception:
        pass


def install_excepthooks():
    """未捕获异常（主线程与子线程）写入日志与最近错误，便于诊断包定位。返回是否安装成功。"""
    import threading
    try:
        prev_sys = sys.excepthook

        def _sys_hook(t, v, tb):
            try:
                record_error("未捕获异常: " + str(getattr(t, "__name__", t)), v)
            except Exception:
                pass
            try:
                prev_sys(t, v, tb)
            except Exception:
                pass

        sys.excepthook = _sys_hook
        prev_thr = getattr(threading, "excepthook", None)

        def _thr_hook(args):
            try:
                record_error("线程未捕获异常: " + str(getattr(getattr(args, "thread", None), "name", "")),
                             getattr(args, "exc_value", None))
            except Exception:
                pass
            if prev_thr is not None:
                try:
                    prev_thr(args)
                except Exception:
                    pass

        threading.excepthook = _thr_hook
        return True
    except Exception:
        return False


def tail_log(max_lines=200):
    """读取日志文件末尾若干行（诊断导出用）；不存在/失败返回空串。"""
    try:
        p = log_file_path()
        if not p.is_file():
            return ""
        with open(p, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
        return "".join(lines[-max(1, int(max_lines)):])
    except OSError:
        return ""


_STDOUT_USABLE = None       # True=有可用 stdout（控制台/管道）；False=双击无控制台
_CONSOLE_ATTACHED = False   # 是否附着到父控制台（已按控制台代码页打开，不再改编码）

class _NullStream:
    """无控制台时的占位输出流：吞掉所有写入，保证 print/log 不报错。"""
    encoding = "utf-8"
    errors = "replace"

    def write(self, s):
        return len(s or "")

    def writelines(self, lines):
        return None

    def flush(self):
        return None

    def isatty(self):
        return False

    def writable(self):
        return True

    def readable(self):
        return False

    def seekable(self):
        return False

    def reconfigure(self, *a, **k):
        return None

    def fileno(self):
        raise OSError("no console")


def _open_conout(encoding):
    """按给定编码打开当前控制台输出流（CONOUT$）；失败返回 None。"""
    try:
        return open("CONOUT$", "w", encoding=encoding, errors="replace", buffering=1)
    except OSError:
        return None


def _init_console_streams():
    """程序启动最早期调用：按启动方式准备 stdout/stderr（见上方说明）。返回 sys.stdout 是否可用。"""
    global _STDOUT_USABLE, _CONSOLE_ATTACHED
    try:
        usable = sys.stdout is not None
        if usable:
            try:
                sys.stdout.write("")
                sys.stdout.flush()
            except Exception:
                usable = False
        if usable:
            _STDOUT_USABLE = True
            return True
        if os.name == "nt":
            try:
                import ctypes
                k = ctypes.windll.kernel32
                if k.AttachConsole(-1):
                    cp = int(k.GetConsoleOutputCP() or 0) or 936
                    enc = "utf-8" if cp == 65001 else f"cp{cp}"
                    out = _open_conout(enc)
                    if out is not None:
                        sys.stdout = out
                        err = _open_conout(enc)
                        sys.stderr = err if err is not None else out
                        _STDOUT_USABLE = True
                        _CONSOLE_ATTACHED = True
                        return True
            except Exception:
                pass
    except Exception:
        pass
    sys.stdout = _NullStream()
    sys.stderr = _NullStream()
    _STDOUT_USABLE = False
    return False


def _has_console():
    """当前进程是否挂着一个控制台窗口（双击启动时没有）。"""
    if os.name != "nt":
        return True
    try:
        import ctypes
        return bool(ctypes.windll.kernel32.GetConsoleWindow())
    except Exception:
        return False


def _set_console_icon(icon_path=None):
    """给当前控制台窗口（双击启动后 AllocConsole 新建的日志窗口）设置 GSC 图标。
    Windows 新建控制台默认显示系统控制台图标；优先用 kernel32!SetConsoleIcon（控制台宿主原生接口，
    同时更新标题栏与任务栏图标），并兜底向控制台窗口发送 WM_SETICON。失败不影响日志输出。"""
    if os.name != "nt":
        return False
    try:
        import ctypes
        from .paths import APP_DIR as _app_dir
        path = str(icon_path or (_app_dir / "gsc_icon.ico"))
        if not os.path.isfile(path):
            return False
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        user32.LoadImageW.restype = ctypes.c_void_p
        user32.LoadImageW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p,
                                      ctypes.c_uint, ctypes.c_int, ctypes.c_int, ctypes.c_uint]
        # LR_LOADFROMFILE | LR_DEFAULTSIZE，IMAGE_ICON=1
        hicon = user32.LoadImageW(None, path, 1, 0, 0, 0x00000010 | 0x00000040)
        if not hicon:
            return False
        ok = False
        try:
            fn = kernel32.SetConsoleIcon
            fn.argtypes = [ctypes.c_void_p]
            fn.restype = ctypes.c_int
            ok = bool(fn(hicon))
        except Exception:
            ok = False
        try:
            hwnd = kernel32.GetConsoleWindow()
            if hwnd:
                user32.SendMessageTimeoutW.restype = ctypes.c_ssize_t
                user32.SendMessageTimeoutW.argtypes = [
                    ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_void_p,
                    ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p]
                for which in (0, 1):   # ICON_SMALL / ICON_BIG
                    if user32.SendMessageTimeoutW(ctypes.c_void_p(hwnd), 0x0080, which, hicon,
                                                  0x0002, 1000, None):
                        ok = True
        except Exception:
            pass
        return ok
    except Exception:
        return False


def _open_log_console(title="美的送货检验 · 运行日志"):
    """双击启动（无控制台）后点了「开始运行」：分配新控制台窗口显示运行日志（UTF-8 代码页）。
    已有控制台或分配失败返回 False；成功时把 sys.stdout/stderr 指到新控制台。"""
    global _STDOUT_USABLE
    if os.name != "nt":
        return False
    if _has_console():
        return True
    try:
        import ctypes
        k = ctypes.windll.kernel32
        if not k.AllocConsole():
            return False
        try:
            k.SetConsoleOutputCP(65001)
            k.SetConsoleCP(65001)
        except Exception:
            pass
        try:
            k.SetConsoleTitleW(str(title))
        except Exception:
            pass
        _set_console_icon()
        out = _open_conout("utf-8")
        if out is not None:
            sys.stdout = out
            err = _open_conout("utf-8")
            sys.stderr = err if err is not None else out
            _STDOUT_USABLE = True
        try:
            sys.stdin = open("CONIN$", "r", encoding="utf-8", errors="replace")
        except OSError:
            pass
        return True
    except Exception:
        return False


def report_fatal_error(msg, title="运行出错", exc=None):
    """显示致命错误并写日志：优先用 Tk 弹窗（双击 exe 时控制台会隐藏/一闪而过，弹窗才能看到原因）；
    tkinter 不可用时退回日志输出，冻结态无参数运行再停住等待回车。返回是否已弹窗。"""
    text = str(msg or "未知错误")
    shown = False
    try:
        import tkinter as tk
        from tkinter import messagebox
        r = tk.Tk()
        r.withdraw()
        try:
            from .paths import APP_DIR as _app_dir
            ico = _app_dir / "gsc_icon.ico"
            if ico.is_file():
                r.iconbitmap(str(ico))
        except Exception:
            pass
        try:
            messagebox.showerror(title, text, parent=r)
        finally:
            r.destroy()
        shown = True
    except Exception:
        shown = False
    record_error("出错: " + text, exc=exc)
    if not shown and getattr(sys, "frozen", False) and len(sys.argv) == 1:
        try:
            input("按回车键退出...")
        except Exception:
            pass
    return shown


def _console_process_count():
    """当前控制台里挂了多少个进程（含本 exe 的引导父进程）；无法获取返回 99。"""
    if os.name != "nt":
        return 99
    try:
        import ctypes
        arr = (ctypes.c_uint32 * 16)()
        n = ctypes.windll.kernel32.GetConsoleProcessList(arr, 16)
        return int(n) if n else 99
    except Exception:
        return 99


def set_console_visible(show):
    """显示/隐藏本进程独占的控制台窗口；不是独占控制台（例如从已有终端运行）或非 Windows 返回 False。"""
    if os.name != "nt":
        return False
    try:
        import ctypes
        hwnd = ctypes.windll.kernel32.GetConsoleWindow()
        if not hwnd:
            return False
        ctypes.windll.user32.ShowWindow(hwnd, 5 if show else 0)
        return True
    except Exception:
        return False


def _set_console_title(title):
    """设置当前日志控制台窗口标题（Windows；非 Windows 或失败静默忽略）。"""
    if os.name != "nt":
        return
    try:
        import ctypes
        ctypes.windll.kernel32.SetConsoleTitleW(str(title))
    except Exception:
        pass



def configure_stream_encoding():
    """控制台窗口保持原生 Unicode；重定向到文件/管道时统一 UTF-8，避免日志乱码。"""
    if _CONSOLE_ATTACHED:
        return
    for s in (sys.stdout, sys.stderr):
        try:
            if s is not None and not s.isatty():
                s.reconfigure(encoding="utf-8", errors="replace")
            else:
                s.reconfigure(errors="replace")
        except Exception:
            pass
