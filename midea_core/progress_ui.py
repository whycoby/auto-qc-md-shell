# -*- coding: utf-8 -*-
"""并行填表进度面板（Tk）：展示每个标签页当前状态与已完成数；独立线程运行，不阻塞业务线程。

用法：
    state = ProgressState(worker_ids=[1, 2, 3])
    handle = start_progress("并行填表进度", state.snapshot, stop_event)
    ...
    state.set(wid, status="处理中", org="INV_X01", item="1120...")
    ...
    stop_event.set(); handle.join()

无 tkinter（或创建窗口失败）时 start_progress 返回 None，业务照常运行。
"""
from __future__ import annotations

import threading
import time


class ProgressState:
    """线程安全的进度快照：各 worker 最近状态 + 已完成单数。"""

    def __init__(self, worker_ids=()):
        self._lock = threading.Lock()
        self.started_at = time.time()
        self.workers = {wid: {"status": "等待中", "org": "", "item": "", "done": 0} for wid in worker_ids}
        self.total_done = 0
        self.message = ""

    def set(self, wid, **kw):
        with self._lock:
            cur = self.workers.setdefault(wid, {"status": "", "org": "", "item": "", "done": 0})
            for k in ("status", "org", "item", "done"):
                if k in kw and kw[k] is not None:
                    cur[k] = kw[k]

    def add_done(self, wid, n=1):
        with self._lock:
            cur = self.workers.setdefault(wid, {"status": "", "org": "", "item": "", "done": 0})
            cur["done"] = int(cur.get("done") or 0) + n
            self.total_done += n

    def note(self, message):
        with self._lock:
            self.message = str(message or "")

    def snapshot(self):
        """返回 {elapsed, total_done, lines, message}（lines 为已排版的文本行）。"""
        with self._lock:
            elapsed = time.time() - self.started_at
            lines = []
            for wid in sorted(self.workers, key=lambda w: (isinstance(w, str), str(w))):
                it = self.workers[wid]
                parts = [f"标签{wid}", str(it.get("status") or "")]
                if it.get("org"):
                    parts.append(str(it["org"]))
                if it.get("item"):
                    parts.append(str(it["item"]))
                parts.append(f"完成 {it.get('done', 0)} 单")
                lines.append(" · ".join(p for p in parts if p))
            total = self.total_done
            msg = self.message
        return {"elapsed": elapsed, "total_done": total, "lines": lines, "message": msg}


def format_elapsed(seconds):
    s = int(max(0, seconds))
    return f"{s // 60:d}:{s % 60:02d}"


def render_snapshot(snap):
    """把 snapshot 排版为面板文本（纯函数，便于测试）。"""
    lines = list(snap.get("lines") or [])
    head = f"已运行 {format_elapsed(snap.get('elapsed', 0))} · 累计完成 {snap.get('total_done', 0)} 单"
    body = "\n".join(lines) if lines else "（等待标签页就绪…）"
    tail = f"\n提示：{snap['message']}" if snap.get("message") else ""
    return head + "\n" + body + tail


class ProgressHandle:
    def __init__(self, thread, stop_event):
        self.thread = thread
        self.stop_event = stop_event

    def stop(self, join_timeout=1.5):
        try:
            self.stop_event.set()
        except Exception:
            pass
        try:
            self.thread.join(timeout=join_timeout)
        except Exception:
            pass


def start_progress(title, snapshot_fn, stop_event=None, *, poll_ms=400, geometry="+40+40"):
    """在独立线程里打开进度面板；返回 ProgressHandle 或 None（无 tkinter / 创建失败）。"""
    try:
        import tkinter as tk
    except Exception:
        return None
    stop = stop_event or threading.Event()

    def _ui():
        try:
            root = tk.Tk()
            root.title(title)
            root.configure(bg="#0F172A")
            root.resizable(False, False)
            try:
                root.wm_attributes("-topmost", False)
            except Exception:
                pass
            head = tk.Label(root, text="", bg="#0F172A", fg="#E2E8F0", font=("Microsoft YaHei UI", 10, "bold"),
                            anchor="w", justify="left")
            head.pack(fill="x", padx=14, pady=(10, 4))
            body = tk.Label(root, text="", bg="#0F172A", fg="#CBD5E1", font=("Consolas", 10),
                            anchor="w", justify="left", wraplength=560)
            body.pack(fill="x", padx=14, pady=(0, 10))
            if geometry:
                try:
                    root.geometry(geometry)
                except Exception:
                    pass

            def tick():
                try:
                    snap = snapshot_fn()
                    text = render_snapshot(snap)
                    first, _, rest = text.partition("\n")
                    head.config(text=first)
                    body.config(text=rest)
                except Exception:
                    pass
                if stop.is_set():
                    try:
                        root.destroy()
                    except Exception:
                        pass
                    return
                try:
                    root.after(poll_ms, tick)
                except Exception:
                    pass

            root.after(poll_ms, tick)
            root.mainloop()
        except Exception:
            return

    t = threading.Thread(target=_ui, name="MideaProgressUI", daemon=True)
    t.start()
    return ProgressHandle(t, stop)
