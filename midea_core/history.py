# -*- coding: utf-8 -*-
"""只读检索 Chrome 历史记录里的 GSC 检验表链接（复制数据库或字节扫描兜底）。"""
from __future__ import annotations

import os
import re
import shutil
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import paths

PROFILE_DIR = paths.PROFILE_DIR

# 进程内历史索引缓存：批量拉取时避免每个物料都复制一次 Chrome History 数据库。
# 缓存过期时间可通过环境变量 MIDEA_HISTORY_CACHE_TTL（秒）覆盖；测试可用 clear_history_cache() 清空。
_HISTORY_CACHE_TTL = 300.0
_HISTORY_CACHE = {}
_HISTORY_CACHE_LOCK = threading.Lock()


def set_history_cache_ttl(seconds):
    """设置历史索引缓存有效秒数（<=0 表示不缓存，仅用于测试/排障）。"""
    global _HISTORY_CACHE_TTL
    try:
        _HISTORY_CACHE_TTL = max(0.0, float(seconds))
    except (TypeError, ValueError):
        pass


def clear_history_cache():
    """清空历史索引缓存（测试或确需立即感知 Chrome 历史变化时调用）。"""
    with _HISTORY_CACHE_LOCK:
        _HISTORY_CACHE.clear()

_HISTORY_URL_RE = re.compile(
    rb"https?://[A-Za-z0-9.\-]+/gn/gsc\.html#[^\x00-\x20\"'<>\\]*ShipmentInspection\?[^\x00-\x20\"'<>\\]*"
)


def _search_user_chrome_enabled():
    """是否连用户日常 Chrome 的历史记录一起检索。
    默认关闭：只查本程序 .chrome-bot 的历史库，不读取与本工具无关的个人浏览记录；
    确实需要时设环境变量 MIDEA_SEARCH_USER_CHROME=1（或 true/yes/on）显式开启。"""
    return os.environ.get("MIDEA_SEARCH_USER_CHROME", "").strip().lower() in ("1", "true", "yes", "on")


def _history_roots(profile_dir=None, include_user_chrome=False):
    """可能存有检验表访问记录的 Chrome 用户数据目录：默认只含本程序 .chrome-bot；
    include_user_chrome=True 时才加入用户日常 Chrome（由调用方按 _search_user_chrome_enabled() 决定）。"""
    roots = []
    seen = set()

    def add(d):
        try:
            key = str(Path(d).resolve()).lower()
        except OSError:
            key = str(d).lower()
        if key in seen or not Path(d).is_dir():
            return
        seen.add(key)
        roots.append(Path(d))

    add(PROFILE_DIR if profile_dir is None else profile_dir)
    if include_user_chrome:
        local = os.environ.get("LOCALAPPDATA") or ""
        if local:
            for rel in ("Google/Chrome/User Data", "Google/Chrome Beta/User Data", "Chromium/User Data"):
                add(Path(local) / rel)
    return roots


def chrome_history_db_candidates(profile_dir=None, include_user_chrome=False):
    """列出各 Chrome 用户数据目录下的 History 数据库（Default 优先，其它 Profile 按名称排序；只返回存在的文件）。"""
    out = []
    seen = set()
    for root in _history_roots(profile_dir, include_user_chrome):
        for h in [root / "Default" / "History"] + sorted(root.glob("Profile */History")):
            try:
                key = str(h.resolve()).lower()
            except OSError:
                key = str(h).lower()
            if key in seen or not h.is_file():
                continue
            seen.add(key)
            out.append(h)
    return out


def _history_local_time(chrome_ts):
    """Chrome 时间戳（1601-01-01 起的微秒）→ 本地时间字符串。"""
    try:
        seconds = int(chrome_ts) / 1_000_000 - 11644473600
        return datetime.fromtimestamp(seconds).strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return ""


def _history_rows_via_sqlite(db_path):
    """把 History（含 -wal / -shm，避免被运行中的 Chrome 锁住）复制到临时目录，用 sqlite3 读取检验表记录。
    返回 [(url, last_visit_time)]（按最近访问倒序，最多 300 条）；sqlite3 不可用/复制或读取失败返回 None。"""
    tmp = None
    try:
        tmp = Path(tempfile.mkdtemp(prefix="midea_hist_"))
        dst = tmp / "History"
        shutil.copy2(db_path, dst)
        for suffix in ("-wal", "-shm"):
            side = Path(str(db_path) + suffix)
            if side.exists():
                try:
                    shutil.copy2(side, Path(str(dst) + suffix))
                except OSError:
                    pass
        import sqlite3  # 延迟导入：若旧 exe 未打入 sqlite3，会抛 ImportError 并回退到字节扫描
        con = sqlite3.connect(str(dst))
        try:
            rows = con.execute(
                "SELECT url, last_visit_time FROM urls "
                "WHERE url LIKE '%ShipmentInspection?%' AND url LIKE '%gsc.midea.com%' "
                "ORDER BY last_visit_time DESC LIMIT 300"
            ).fetchall()
        finally:
            con.close()
        return [(str(u or ""), int(t or 0)) for u, t in rows]
    except Exception:
        return None
    finally:
        if tmp is not None:
            shutil.rmtree(tmp, ignore_errors=True)


def _history_rows_raw_scan(db_path):
    """无法使用 sqlite3 时的兜底：扫描 History / History-wal 文件字节中的 gsc 检验表 URL。
    取不到访问时间（时间统一为空），顺序按文件中出现顺序；只用于没打入 sqlite3 的旧 exe。"""
    out = []
    seen = set()
    for suffix in ("", "-wal"):
        p = Path(str(db_path) + suffix)
        if not p.is_file():
            continue
        try:
            data = p.read_bytes()
        except OSError:
            continue
        for m in _HISTORY_URL_RE.finditer(data):
            try:
                url = m.group(0).decode("utf-8", errors="ignore")
            except Exception:
                continue
            if url and url not in seen:
                seen.add(url)
                out.append((url, 0))
    return out


def parse_history_inspection_url(url):
    """解析 GSC 检验表 URL 的参数；不是 gsc.midea.com 的检验表链接返回 None。
    检验表地址形如 https://gsc.midea.com/gn/gsc.html#/qualityManagement/ShipmentInspection?itemCode=...&organizationCode=X07..."""
    try:
        p = urlparse(url)
    except Exception:
        return None
    if p.scheme.lower() != "https" or p.netloc.lower() != "gsc.midea.com":
        return None
    frag = p.fragment or ""
    if not frag.startswith("/qualityManagement/ShipmentInspection?") and "ShipmentInspection?" not in frag:
        return None
    qs = frag.split("?", 1)[1] if "?" in frag else ""
    q = parse_qs(qs, keep_blank_values=True)

    def one(key):
        return (q.get(key) or [""])[0].strip()

    item = one("itemCode")
    if not item:
        return None
    org_raw = one("organizationCode").upper()
    if org_raw:
        org = org_raw if org_raw.startswith("INV_") else "INV_" + org_raw
    else:
        m = re.match(r"^(INV_[A-Za-z0-9]+)_", one("orgName"))
        org = m.group(1).upper() if m else ""
    return {
        "url": url.strip(),
        "item": item,
        "org": org,
        "org_id": one("orgId"),
        "org_name": one("orgName"),
        "barcodes": one("barcodeNumber"),
        "delivery_header_ids": one("deliveryHeaderId"),
    }


def _collect_history_entries(profile_dir, include_user_chrome):
    """读取候选 History 数据库中的全部检验表链接并按最近访问排序（只读、每轮缓存一次）。"""
    merged = []
    scan_order = 0
    for db in chrome_history_db_candidates(profile_dir=profile_dir, include_user_chrome=include_user_chrome):
        rows = _history_rows_via_sqlite(db)
        source_kind = "sqlite"
        if rows is None:
            rows = _history_rows_raw_scan(db)
            source_kind = "rawscan"
        for url, ts in rows:
            info = parse_history_inspection_url(url)
            if not info:
                continue
            scan_order += 1
            merged.append({
                **info,
                "visited_at": _history_local_time(ts) if ts else "",
                "source": str(db),
                "source_kind": source_kind,
                "_visit": ts or 0,
                "_scan": scan_order,
            })
    # 优先最近访问（SQL 拿得到的时间）；旧式字节扫描无时间时按出现顺序取第一条
    merged.sort(key=lambda r: (r["_visit"], -r["_scan"]), reverse=True)
    return merged


def _cached_history_entries(profile_dir, include_user_chrome):
    """按 (profile_dir, include_user_chrome, 候选函数身份) 缓存历史条目；TTL 内直接复用内存索引。"""
    try:
        env_ttl = os.environ.get("MIDEA_HISTORY_CACHE_TTL", "").strip()
        ttl = float(env_ttl) if env_ttl else _HISTORY_CACHE_TTL
    except (TypeError, ValueError):
        ttl = _HISTORY_CACHE_TTL
    ttl = max(0.0, ttl)
    try:
        prof_key = str(Path(profile_dir).resolve()).lower() if profile_dir else ""
    except OSError:
        prof_key = str(profile_dir).lower() if profile_dir else ""
    # 把候选函数身份纳入 key：测试/运行期替换 chrome_history_db_candidates 时不会误用旧缓存
    cache_key = (prof_key, bool(include_user_chrome), id(chrome_history_db_candidates))
    now = time.monotonic()
    if ttl > 0:
        with _HISTORY_CACHE_LOCK:
            cached = _HISTORY_CACHE.get(cache_key)
            if cached is not None and now - cached[0] < ttl:
                return cached[1]
    entries = _collect_history_entries(profile_dir, include_user_chrome)
    if ttl > 0:
        with _HISTORY_CACHE_LOCK:
            _HISTORY_CACHE[cache_key] = (now, entries)
    return entries


def find_inspection_url_in_history(item_code, org_code="", profile_dir=None, include_user_chrome=None):
    """在 Chrome 历史里查找「同一库存组织 + 同一物料」最近一次打开过的检验表 URL。
    命中返回 {"url","item","org","org_name","org_id","barcodes","delivery_header_ids",
              "visited_at","source"}；没有返回 None。
    只读：复制数据库到临时目录后查询，不改 Chrome 数据。跨组织的记录不会被采用。
    include_user_chrome=None 时跟随 _search_user_chrome_enabled()：默认只查本程序 .chrome-bot。
    同一进程内会缓存解析后的历史索引（默认 300 秒），批量拉取无需每个物料重复复制 History。"""
    if include_user_chrome is None:
        include_user_chrome = _search_user_chrome_enabled()
    item_code = (item_code or "").strip()
    org_code = (org_code or "").strip().upper()
    if org_code and not org_code.startswith("INV_"):
        org_code = "INV_" + org_code
    if not item_code:
        return None
    entries = _cached_history_entries(profile_dir, include_user_chrome)
    for entry in entries:
        if entry["item"] != item_code:
            continue
        if org_code and (not entry["org"] or entry["org"].upper() != org_code):
            continue
        best = dict(entry)
        best.pop("_visit", None)
        best.pop("_scan", None)
        return best
    return None
