# -*- coding: utf-8 -*-
"""多标签 / 多进程登录协调：共享“GSC 会话已就绪”临时标记与单次引导登录锁。

同一 Chrome 的多个专用标签页共享登录 Cookie，但各标签页/各批次子进程原本都会各自
执行完整登录流程；这里提供一个跨进程文件锁 + 短期有效的就绪标记：
  - 第一个标签页/进程拿到引导锁，完成一次登录并写就绪标记；
  - 其它标签页/进程等待期间发现标记即直接复用，不再重复登录；
  - 标记带有效期，Chrome 被重新启动或检测到登录失效时主动清掉。
只涉及本机临时目录，不影响业务数据。
"""
from __future__ import annotations

import json
import os
import tempfile
import threading
import time
from pathlib import Path

_SESSION_MARKER_NAME = "midea_gsc_session_ready.json"
SESSION_READY_TTL = 90.0
LOCK_POLL_SEC = 0.15
_THREAD_LOCK = threading.Lock()


def session_marker_path():
    """会话就绪标记文件路径（本机当前用户临时目录，多进程共享）。"""
    return Path(tempfile.gettempdir()) / _SESSION_MARKER_NAME


def _session_lock_path():
    return Path(tempfile.gettempdir()) / (_SESSION_MARKER_NAME + ".lock")


def mark_session_ready(ttl=SESSION_READY_TTL):
    """记录“当前 Chrome 会话已登录且已进入查询页”，供其它标签页/子进程复用。"""
    try:
        p = session_marker_path()
        tmp = p.with_name(f"{p.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps({"at": time.time(), "ttl": float(ttl), "pid": os.getpid()}),
                       encoding="utf-8")
        os.replace(tmp, p)
        return True
    except OSError:
        return False


def clear_session_ready():
    """清除会话就绪标记（Chrome 新启动、检测到登录失效时调用）。"""
    try:
        p = session_marker_path()
        if p.exists():
            p.unlink()
    except OSError:
        pass


def read_session_ready(max_age=None):
    """读取仍有效的就绪标记；不存在/过期/损坏返回 None。"""
    try:
        doc = json.loads(session_marker_path().read_text(encoding="utf-8"))
        at = float(doc.get("at"))
        ttl = float(doc.get("ttl", SESSION_READY_TTL))
        limit = ttl if max_age is None else min(float(max_age), ttl)
        age = time.time() - at
        if age < -2.0 or age > limit:
            return None
        return doc
    except (OSError, ValueError, TypeError):
        return None


def session_ready_fresh(max_age=None):
    return read_session_ready(max_age=max_age) is not None


def _try_lock_file(fh):
    """尝试对锁文件加非阻塞独占锁；成功返回 True。非 Windows 无 msvcrt 时回退为仅线程锁。"""
    try:
        import msvcrt
    except ImportError:
        return True
    try:
        fh.seek(0, os.SEEK_END)
        if fh.tell() == 0:
            fh.write(b"0")
            fh.flush()
        fh.seek(0)
        msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        return True
    except OSError:
        return False


def _unlock_file(fh):
    try:
        import msvcrt
        fh.seek(0)
        msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
    except (ImportError, OSError):
        pass


class BootstrapLockToken:
    """已获得的登录引导锁；release() 幂等。"""

    def __init__(self, file_handle, thread_locked=True):
        self._fh = file_handle
        self._thread_locked = thread_locked
        self._released = False

    def release(self):
        if self._released:
            return
        self._released = True
        if self._fh is not None:
            _unlock_file(self._fh)
            try:
                self._fh.close()
            except OSError:
                pass
        if self._thread_locked:
            try:
                _THREAD_LOCK.release()
            except RuntimeError:
                pass


def acquire_bootstrap_lock(wait_timeout=60.0, should_reuse=None):
    """等待并尝试获取“单次登录引导锁”。

    等待期间每 150ms 检查 should_reuse()（通常是会话就绪标记是否已出现）：
      - 若其它标签页/进程已经完成登录，立即放弃等待并返回 (None, "ready")；
      - 获得锁返回 (BootstrapLockToken, "lock")；
      - 超时返回 (None, "timeout")。
    """
    deadline = time.time() + max(0.0, float(wait_timeout))
    while True:
        if should_reuse is not None:
            try:
                if should_reuse():
                    return None, "ready"
            except Exception:
                pass
        got_thread = _THREAD_LOCK.acquire(blocking=False)
        fh = None
        if got_thread:
            try:
                lock_path = _session_lock_path()
                lock_path.parent.mkdir(parents=True, exist_ok=True)
                fh = open(lock_path, "a+b")
                if _try_lock_file(fh):
                    return BootstrapLockToken(fh, thread_locked=True), "lock"
            except OSError:
                pass
            try:
                if fh is not None:
                    fh.close()
            except OSError:
                pass
            try:
                _THREAD_LOCK.release()
            except RuntimeError:
                pass
        if time.time() >= deadline:
            return None, "timeout"
        time.sleep(LOCK_POLL_SEC)