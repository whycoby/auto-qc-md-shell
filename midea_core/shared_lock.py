# -*- coding: utf-8 -*-
"""多机/多进程共享锁：在共享目录用 O_EXCL 创建 lock 文件，防止两台电脑同时处理同一「组织+物料」。

共享目录来源（按优先级）：环境变量 MIDEA_SHARED_LOCK_DIR → material_specs.json 的 settings.shared_lock_dir。
未配置共享目录时 try_acquire 直接返回成功（不锁，行为与旧版一致），release 为空操作。
"""
from __future__ import annotations

import json
import os
import socket
import time
from pathlib import Path

DEFAULT_TTL_S = 600      # 锁超过 10 分钟未释放视为残留（原持有进程异常退出），可被抢占
OWNER = f"{socket.gethostname()}#{os.getpid()}"


def lock_dir():
    """共享锁目录；未配置返回空字符串。"""
    env = (os.environ.get("MIDEA_SHARED_LOCK_DIR") or "").strip()
    if env:
        return env
    try:
        from .config import app_settings
        return str(app_settings().get("shared_lock_dir") or "").strip()
    except Exception:
        return ""


def _safe(text):
    return "".join(c if (c.isalnum() or c in "-_.") else "_" for c in str(text))[:60]


def _lock_path(base, org, item):
    return Path(base) / f"{_safe(org)}__{_safe(item)}.lock"


def try_acquire(org, item, ttl_s=DEFAULT_TTL_S):
    """尝试占用 (org, item) 锁。返回 (是否成功, 持有者描述)。
    未配置共享目录 / 目录不可写时降级为成功（不阻塞本机运行）。"""
    base = lock_dir()
    if not base:
        return True, ""
    try:
        d = Path(base)
        d.mkdir(parents=True, exist_ok=True)
        p = _lock_path(d, org, item)
        for _ in range(2):
            try:
                fd = os.open(str(p), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    json.dump({"org": org, "item": item, "owner": OWNER, "time": time.time()}, fh, ensure_ascii=False)
                return True, OWNER
            except FileExistsError:
                try:
                    doc = json.loads(p.read_text(encoding="utf-8-sig"))
                except Exception:
                    doc = {}
                age = time.time() - float(doc.get("time") or 0)
                holder = f"{doc.get('owner') or '未知'}，{age:.0f} 秒前占用"
                if age <= ttl_s:
                    return False, holder
                try:
                    p.unlink()
                except OSError:
                    return False, holder + "（锁已过期但删除失败）"
        return False, "锁竞争重试失败"
    except OSError:
        return True, ""


def release(org, item):
    """释放本进程持有的 (org, item) 锁（只删除 owner 是自己的锁，避免误删）。
    未配置共享目录返回 False。"""
    base = lock_dir()
    if not base:
        return False
    p = _lock_path(base, org, item)
    try:
        doc = json.loads(p.read_text(encoding="utf-8-sig"))
        if doc.get("owner") == OWNER:
            p.unlink()
            return True
    except Exception:
        pass
    return False
