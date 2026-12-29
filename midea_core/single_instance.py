# -*- coding: utf-8 -*-
"""运行期单实例保护（Windows 命名互斥体）：避免双开抢 Chrome 调试端口、台账与平台页面。
只读维护命令（--dump-orgs/--dump-items/--open-inspection 等）不启用本保护，
因为主程序/编辑器会在运行期间调用这些短命子进程。"""
from __future__ import annotations

import atexit
import os

DEFAULT_MUTEX_NAME = "Local\\MideaInspectionMainApp"
_MAIN_GUARD = None


class SingleInstanceGuard:
    """基于 Windows CreateMutexW 的单实例锁；非 Windows 或显式关闭时恒为可用。"""

    def __init__(self, name=DEFAULT_MUTEX_NAME):
        self.name = name
        self._handle = None
        self._disabled = False

    def acquire(self):
        """尝试获取锁：成功（或是本对象已持有）返回 True；已被其它进程/实例持有返回 False。"""
        if os.environ.get("MIDEA_SINGLE_INSTANCE", "1").strip().lower() in ("0", "false", "no", "off"):
            self._disabled = True
            return True
        if self._handle:
            return True
        if os.name != "nt":
            return True
        try:
            import ctypes
            from ctypes import wintypes
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            create = k32.CreateMutexW
            create.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR)
            create.restype = wintypes.HANDLE
            handle = create(None, False, self.name)
            if not handle:
                return True   # 极端情况下 API 失败：宁可放行，也不能让用户完全打不开程序
            last_err = ctypes.get_last_error()
            if last_err == 183:   # ERROR_ALREADY_EXISTS
                try:
                    k32.CloseHandle(handle)
                except (AttributeError, OSError):
                    pass
                return False
            self._handle = handle
            try:
                atexit.register(self.release)
            except Exception:
                pass
            return True
        except (OSError, AttributeError, ImportError):
            return True

    def release(self):
        if self._handle and os.name == "nt":
            try:
                import ctypes
                ctypes.windll.kernel32.CloseHandle(self._handle)
            except (OSError, AttributeError):
                pass
            self._handle = None


def acquire_main_instance(name=DEFAULT_MUTEX_NAME):
    """获取主程序全局单实例锁；返回 True 表示可继续启动，False 表示已有实例在运行。"""
    global _MAIN_GUARD
    if _MAIN_GUARD is None:
        _MAIN_GUARD = SingleInstanceGuard(name)
    return _MAIN_GUARD.acquire()
