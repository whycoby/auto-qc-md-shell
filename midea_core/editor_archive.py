# -*- coding: utf-8 -*-
"""平台计量校验项目本地存档（UTF-8 JSON）：读写、跨进程锁、schema 版本与过期治理。"""
from __future__ import annotations

import copy
import json
import os
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path

from . import ui_common

ITEMS_ARCHIVE_NAME = "platform_items.json"
ITEMS_ARCHIVE_SCHEMA_VERSION = 2
ITEMS_CACHE_TTL_DAYS = 7
ITEMS_ARCHIVE_NOTE = ("平台计量校验项目本地存档（规格编辑器自动维护）；"
                      "items 的键为「组织|物料编码」，值为整份 --dump-items 只读结果，"
                      "可用 Python 直接 json.load 读取")


def items_archive_path_for(config_path):
    """平台计量项目存档文件路径：与配置文件同目录的 platform_items.json。"""
    return Path(config_path).resolve().parent / ITEMS_ARCHIVE_NAME


def _items_archive_key(org, item):
    return f"{org}|{item}"


def _empty_archive_doc():
    return {
        "version": ITEMS_ARCHIVE_SCHEMA_VERSION,
        "schema_version": ITEMS_ARCHIVE_SCHEMA_VERSION,
        "note": ITEMS_ARCHIVE_NOTE,
        "items": {},
    }


_ARCHIVE_READ_CACHE = {}          # path_key -> ((mtime_ns, size), doc)
_ARCHIVE_READ_CACHE_LOCK = threading.Lock()


def clear_archive_read_cache():
    """清空存档只读解析缓存（测试或外部直接改写文件后需要强制重读时调用）。"""
    with _ARCHIVE_READ_CACHE_LOCK:
        _ARCHIVE_READ_CACHE.clear()


_ARCHIVE_PATH_KEY_CACHE = {}


def _archive_path_key(p):
    """存档路径的规范化键（小写绝对路径）；按原路径字符串缓存，避免每次 Path.resolve 走文件系统。"""
    raw = str(p)
    cached = _ARCHIVE_PATH_KEY_CACHE.get(raw)
    if cached is not None:
        return cached
    try:
        out = str(Path(p).resolve()).lower()
    except OSError:
        out = raw.lower()
    _ARCHIVE_PATH_KEY_CACHE[raw] = out
    return out


def _archive_stat_key(p):
    st = Path(p).stat()
    return (st.st_mtime_ns, st.st_size)


def _remember_archive_doc(p, doc):
    """写入成功后把最新文档放回缓存，下一次读取无需重新解析整个 JSON。"""
    try:
        stamp = _archive_stat_key(p)
    except OSError:
        return
    with _ARCHIVE_READ_CACHE_LOCK:
        _ARCHIVE_READ_CACHE[_archive_path_key(p)] = (stamp, doc)


def _read_archive_doc(path, use_cache=False):
    """读取存档文件返回 dict；文件不存在返回空结构；内容或结构损坏抛 ValueError。
    use_cache=True 时按 (mtime_ns, size) 复用已解析文档；写路径始终传 False 读最新内容。"""
    p = Path(path)
    if not p.is_file():
        return _empty_archive_doc()
    cache_key = None
    stat_key = None
    if use_cache:
        cache_key = _archive_path_key(p)
        try:
            stat_key = _archive_stat_key(p)
        except OSError as exc:
            raise ValueError(f"存档文件不是有效的 UTF-8 JSON：{exc}") from exc
        with _ARCHIVE_READ_CACHE_LOCK:
            cached = _ARCHIVE_READ_CACHE.get(cache_key)
            if cached is not None and cached[0] == stat_key:
                return cached[1]
    try:
        doc = json.loads(p.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"存档文件不是有效的 UTF-8 JSON：{exc}") from exc
    if not isinstance(doc, dict) or not isinstance(doc.get("items"), dict):
        raise ValueError("存档文件结构不正确（缺少 items 对象）")
    if use_cache and cache_key is not None and stat_key is not None:
        with _ARCHIVE_READ_CACHE_LOCK:
            _ARCHIVE_READ_CACHE[cache_key] = (stat_key, doc)
    return doc


def _copy_payload(payload):
    """返回 payload 副本：顶层 dict + items 列表里的 dict 浅拷贝（比 deepcopy 快一个数量级）；
    items 里若出现嵌套容器则退回 deepcopy，保证调用方修改不会污染缓存。"""
    out = dict(payload)
    items = payload.get("items")
    if isinstance(items, list):
        new_items = []
        for it in items:
            if isinstance(it, dict):
                if any(isinstance(v, (dict, list)) for v in it.values()):
                    return copy.deepcopy(payload)
                new_items.append(dict(it))
            else:
                new_items.append(it)
        out["items"] = new_items
    return out


def items_archive_load(path, org, item):
    """读取存档中 (org, item) 的 payload；文件不存在、无记录、结构不符或 ok 不为真时返回 None。
    复用按文件 stat 失效的解析缓存，并返回 payload 副本，避免调用方修改污染缓存。"""
    p = Path(path)
    if not p.is_file():
        return None
    try:
        doc = _read_archive_doc(p, use_cache=True)
    except ValueError:
        return None
    ent = doc["items"].get(_items_archive_key(org, item))
    if not isinstance(ent, dict):
        return None
    payload = ent.get("payload")
    if not isinstance(payload, dict) or not payload.get("ok"):
        return None
    return _copy_payload(payload)


def items_archive_entries(path):
    """读取整个存档的有效条目列表：[(org, item, payload)]，按文件内顺序；损坏/不存在返回 []。"""
    p = Path(path)
    if not p.is_file():
        return []
    try:
        doc = _read_archive_doc(p, use_cache=True)
    except ValueError:
        return []
    out = []
    for key, ent in doc.get("items", {}).items():
        if not isinstance(ent, dict):
            continue
        payload = ent.get("payload")
        if not isinstance(payload, dict) or not payload.get("ok"):
            continue
        org = str(ent.get("org") or key.split("|", 1)[0])
        item = str(ent.get("item") or (key.split("|", 1)[1] if "|" in key else ""))
        if org and item:
            out.append((org, item, copy.deepcopy(payload)))
    return out


def _payload_datetime(payload):
    """解析 payload.fetched_at（支持 'YYYY-MM-DD HH:MM:SS' 与 ISO 字符串）；无法解析返回 None。"""
    raw = str((payload or {}).get("fetched_at") or "").strip()
    if not raw:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(raw, fmt)
        except ValueError:
            pass
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return None


def platform_payload_age_hours(payload, now=None):
    """缓存距今小时数；拉取时间缺失/无法解析返回 None。"""
    dt = _payload_datetime(payload)
    if dt is None:
        return None
    now = now or datetime.now()
    return max(0.0, (now - dt).total_seconds() / 3600.0)


def platform_payload_has_full_cells(payload):
    """payload 的每一行是否带完整的网页单元格原文 cells（新存档；旧存档没有 cells）。"""
    if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
        return False
    headers = payload.get("headers")
    width = len(headers) if isinstance(headers, list) and headers else 18
    for it in payload["items"]:
        if not isinstance(it, dict):
            continue
        cells = it.get("cells")
        if not isinstance(cells, list) or len(cells) < width:
            return False
    return True


def platform_payload_is_expired(payload, now=None, ttl_days=ITEMS_CACHE_TTL_DAYS):
    """缓存是否超过 ttl_days 天（或拉取时间未知）。"""
    age = platform_payload_age_hours(payload, now=now)
    if age is None:
        return True
    return age > max(0.0, float(ttl_days)) * 24.0


def platform_cache_status(payload, now=None, ttl_days=ITEMS_CACHE_TTL_DAYS):
    """返回缓存状态 dict：expired/stale_cells/age_hours/note（note 为空表示无需提醒）。"""
    if not isinstance(payload, dict) or not payload.get("ok"):
        return {"expired": False, "stale_cells": False, "age_hours": None, "note": ""}
    age = platform_payload_age_hours(payload, now=now)
    expired = platform_payload_is_expired(payload, now=now, ttl_days=ttl_days)
    stale_cells = not platform_payload_has_full_cells(payload)
    note = ""
    if stale_cells:
        note = "旧版存档缺少网页单元格原文，建议点「刷新」重新拉取"
    elif expired:
        if age is None:
            note = "存档拉取时间未知，建议点「刷新」重新拉取"
        else:
            days = age / 24.0
            note = f"存档已 {days:.1f} 天未更新（超过 {ttl_days:g} 天），建议刷新"
    return {"expired": expired, "stale_cells": stale_cells, "age_hours": age, "note": note}


def items_archive_stale_keys(path, orgs=None, ttl_days=ITEMS_CACHE_TTL_DAYS, now=None):
    """返回需要刷新的存档键 [(org, item)]（超 TTL 或缺少 cells）；orgs 不为 None 时仅限这些组织。"""
    org_filter = set(orgs) if orgs is not None else None
    out = []
    for org, item, payload in items_archive_entries(path):
        if org_filter is not None and org not in org_filter:
            continue
        if platform_payload_is_expired(payload, now=now, ttl_days=ttl_days) or not platform_payload_has_full_cells(payload):
            out.append((org, item))
    return out


def items_archive_mark_schema(doc):
    """统一补齐/升级存档顶层 schema 版本标记。"""
    doc["version"] = max(int(doc.get("version") or 1), ITEMS_ARCHIVE_SCHEMA_VERSION)
    doc["schema_version"] = ITEMS_ARCHIVE_SCHEMA_VERSION
    doc.setdefault("note", ITEMS_ARCHIVE_NOTE)
    return doc


class _ArchiveLock:
    """跨进程互斥锁（O_CREAT|O_EXCL 锁文件，不依赖第三方库）；
    超过 stale_after 秒的锁文件视为上次异常退出遗留，自动清理后重试。"""
    def __init__(self, target, timeout=8.0, stale_after=30.0):
        self.lock_path = Path(str(target) + ".lock")
        self.timeout = timeout
        self.stale_after = stale_after
        self._fd = None

    def __enter__(self):
        deadline = time.monotonic() + self.timeout
        while True:
            try:
                fd = os.open(str(self.lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                try:
                    os.write(fd, f"{os.getpid()} {datetime.now():%Y-%m-%d %H:%M:%S}".encode("utf-8"))
                except OSError:
                    pass
                self._fd = fd
                return self
            except FileExistsError:
                try:
                    if time.time() - self.lock_path.stat().st_mtime > self.stale_after:
                        os.unlink(self.lock_path)
                        continue
                except OSError:
                    pass
                if time.monotonic() >= deadline:
                    raise RuntimeError("平台计量项目存档正被其它程序写入，请稍后重试")
                time.sleep(0.05)
            except OSError as exc:
                raise RuntimeError(f"无法创建存档锁文件：{exc}")

    def __exit__(self, *exc):
        if self._fd is not None:
            try:
                os.close(self._fd)
            except OSError:
                pass
            self._fd = None
        try:
            os.unlink(str(self.lock_path))
        except OSError:
            pass
        return False


def _write_archive_doc(p, doc):
    text = json.dumps(doc, ensure_ascii=False, indent=1) + "\n"
    ui_common.atomic_write_text(p, text, prefix="platform_items_")


def _backup_bad_archive(p):
    bad = p.with_name(f"{p.name}.bad-{datetime.now().strftime('%Y%m%d-%H%M%S')}")
    os.replace(p, bad)


def items_archive_save(path, org, item, payload):
    """把成功拉取的 payload 写入存档（同 org+item 覆盖更新；先写临时文件再原子替换）。
    读-改-写全程持有跨进程锁；已有存档损坏时先改名备份为 .bad-时间戳 再重建；
    IO/权限/等锁超时等失败抛异常，由调用方处理。"""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _ArchiveLock(p):
        try:
            doc = _read_archive_doc(p)
        except ValueError:
            _backup_bad_archive(p)
            doc = _empty_archive_doc()
        items_archive_mark_schema(doc)
        doc["items"][_items_archive_key(org, item)] = {
            "org": org,
            "item": item,
            "saved_at": now,
            "fetched_at": str(payload.get("fetched_at") or now),
            "payload": payload,
        }
        _write_archive_doc(p, doc)
        _remember_archive_doc(p, doc)


def items_archive_save_many(path, entries):
    """一次加锁、读一次、合并写一次地保存多条平台项目结果（另存为迁移时用，避免逐条 O(N²) I/O）。
    entries: iterable of (org, item, payload)；只写 payload 为 dict 且 ok 为真的项。
    返回 (写入条数, [(org, item, 错误说明)])；读/写异常记为错误返回，不抛异常。"""
    p = Path(path)
    items = [(org, item, payload) for org, item, payload in (entries or ())
             if isinstance(payload, dict) and payload.get("ok")]
    if not items:
        return 0, []
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return 0, [(org, item, f"创建目录失败：{exc}") for org, item, _ in items]
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        with _ArchiveLock(p):
            try:
                doc = _read_archive_doc(p)
            except ValueError:
                _backup_bad_archive(p)
                doc = _empty_archive_doc()
            items_archive_mark_schema(doc)
            written = 0
            for org, item, payload in items:
                doc["items"][_items_archive_key(org, item)] = {
                    "org": org,
                    "item": item,
                    "saved_at": now,
                    "fetched_at": str(payload.get("fetched_at") or now),
                    "payload": payload,
                }
                written += 1
            _write_archive_doc(p, doc)
            _remember_archive_doc(p, doc)
            return written, []
    except (OSError, RuntimeError, ValueError) as exc:
        return 0, [(org, item, str(exc)) for org, item, _ in items]