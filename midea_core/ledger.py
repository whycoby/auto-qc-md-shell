# -*- coding: utf-8 -*-
"""提交台账 ledger.csv：跨进程文件锁追加写入（写失败不抛异常，避免中断已提交单据流程）。"""
from __future__ import annotations

import csv
import os
import time
from pathlib import Path

from . import paths
from .console import log

LEDGER = paths.LEDGER
LEDGER_HEADER = ["time", "org", "itemCode", "deliveryNumbers", "qmsBefore", "result", "batch", "mode"]


def write_ledger(row, mode=""):
    """追加一行台账（CSV）。
    带跨进程文件锁与重试（最多 5 次）；全部失败写日志并返回 False，不抛异常，
    避免已提交的单据因记账失败而中断流程。成功返回 True。
    锁文件 ledger.csv.lock 在解锁后保留、不删除：若释放时删文件，A 删掉的正被 B 锁着的 inode
    会与 C 新建的同名锁文件并存，导致两个进程同时拿到「锁」而并发写台账。"""
    last_exc = None
    lock_path = Path(str(LEDGER) + ".lock")
    for _attempt in range(5):
        lock_fh = None
        locked = False
        try:
            lock_path.parent.mkdir(parents=True, exist_ok=True)
            lock_fh = open(lock_path, "a+b")
            try:
                import msvcrt
                lock_fh.seek(0, os.SEEK_END)
                if lock_fh.tell() == 0:
                    lock_fh.write(b"0")
                    lock_fh.flush()
                lock_fh.seek(0)
                for _ in range(50):
                    try:
                        msvcrt.locking(lock_fh.fileno(), msvcrt.LK_NBLCK, 1)
                        locked = True
                        break
                    except OSError:
                        time.sleep(0.05)
                if not locked:
                    raise TimeoutError("等待台账文件锁超时")
            except ImportError:
                pass
            new = not LEDGER.exists()
            with LEDGER.open("a", newline="", encoding="utf-8-sig") as fh:
                w = csv.writer(fh)
                if new:
                    w.writerow(LEDGER_HEADER)
                data = list(row)
                if len(data) == 7:
                    data.append(mode)
                w.writerow(data)
                fh.flush()
                try:
                    os.fsync(fh.fileno())
                except OSError:
                    pass
            return True
        except (OSError, csv.Error, ValueError) as exc:
            last_exc = exc
            time.sleep(0.2)
        finally:
            if lock_fh is not None:
                if locked:
                    try:
                        import msvcrt
                        msvcrt.locking(lock_fh.fileno(), msvcrt.LK_UNLCK, 1)
                    except Exception:
                        pass
                try:
                    lock_fh.close()
                except Exception:
                    pass
                # 故意不删除 lock_path：保留锁文件，避免「删锁文件 → 新旧 inode 并存」的竞态
    log(f"写台账失败（{LEDGER}）: {type(last_exc).__name__}: {last_exc}")
    return False


def read_ledger_dicts():
    """按字典读台账（兼容 7 列旧记录：第 8 列 mode 缺失时取 None）。"""
    try:
        if not LEDGER.is_file():
            return []
        out = []
        with LEDGER.open("r", encoding="utf-8-sig", newline="") as fh:
            for row in csv.DictReader(fh):
                if not row:
                    continue
                extra = row.pop(None, None)
                if extra and "mode" not in row:
                    row["mode"] = extra[0] if isinstance(extra, list) else str(extra)
                out.append(row)
        return out
    except (OSError, csv.Error, UnicodeDecodeError) as exc:
        log(f"读取台账失败（{LEDGER}）: {type(exc).__name__}: {exc}，按无记录处理")
        return []


def delivery_already_submitted(org, item, delivery_numbers):
    """多机防重：台账里是否已有同组织、同物料、同送货单号的正式提交记录（mode=submit 或旧记录 result=submitted*）。
    命中返回该行 dict，否则返回 None；读取失败按未命中处理，不阻断流程。"""
    wanted = {str(d or "").strip() for d in (delivery_numbers or []) if str(d or "").strip()}
    if not wanted:
        return None
    for row in read_ledger_dicts():
        if str(row.get("org") or "").strip() != str(org).strip():
            continue
        if str(row.get("itemCode") or "").strip() != str(item).strip():
            continue
        if not str(row.get("result") or "").lower().startswith("submitted"):
            continue
        have = {x.strip() for x in str(row.get("deliveryNumbers") or "").split(",") if x.strip()}
        if wanted <= have:
            return row
    return None
