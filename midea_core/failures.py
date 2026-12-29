# -*- coding: utf-8 -*-
"""失败清单（failed_items.json）与失败现场截屏：记录未确认成功的物料/组织，支持 --retry-failed 只重跑这些项。"""
from __future__ import annotations

import json
import os
import time
from datetime import datetime
from pathlib import Path

from . import paths

MAX_SHOTS = 20          # logs/shots 下最多保留的截屏数量
SHOT_DIR_NAME = "shots"
FAILURES_FILE_NAME = "failed_items.json"


def failures_path():
    """失败清单路径：与台账同目录（数据目录），升级保留。"""
    return Path(paths.ROOT) / FAILURES_FILE_NAME


def shots_dir():
    return Path(paths.LOG_DIR) / SHOT_DIR_NAME


def _now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def load():
    """读取失败清单，返回 [{org, item, reason, first, last, count}]；损坏/缺失返回空列表。"""
    p = failures_path()
    try:
        if not p.is_file():
            return []
        doc = json.loads(p.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return []
    raw = doc.get("items") if isinstance(doc, dict) else doc
    out = []
    if isinstance(raw, list):
        for it in raw:
            if not isinstance(it, dict):
                continue
            org = str(it.get("org") or "").strip()
            item = str(it.get("item") or "").strip()
            if not org and not item:
                continue
            out.append({
                "org": org,
                "item": item,
                "reason": str(it.get("reason") or ""),
                "first": str(it.get("first") or ""),
                "last": str(it.get("last") or ""),
                "count": int(it.get("count") or 1),
            })
    return out


def _save(items):
    p = failures_path()
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.name + f".{os.getpid()}.tmp")
        doc = {"version": 1, "note": "未确认成功的物料/组织清单；--retry-failed 只重跑这里列出的项，成功提交后自动移除",
               "items": items}
        tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, p)
        return True
    except OSError:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        return False


def record(org, item="", reason=""):
    """登记一个失败项（同 org+item 累加次数并刷新原因与时间）。返回是否写入成功。"""
    org = str(org or "").strip()
    item = str(item or "").strip()
    if not org:
        return False
    items = load()
    now = _now()
    for it in items:
        if it["org"] == org and it["item"] == item:
            it["reason"] = str(reason or it["reason"])
            it["last"] = now
            it["count"] = int(it.get("count") or 0) + 1
            return _save(items)
    items.append({"org": org, "item": item, "reason": str(reason or ""), "first": now, "last": now, "count": 1})
    return _save(items)


def clear(org, item=None):
    """移除指定失败项；item=None 时移除该组织下所有项。返回移除条数。"""
    org = str(org or "").strip()
    items = load()
    if item is None:
        keep = [it for it in items if it["org"] != org]
    else:
        item = str(item).strip()
        keep = [it for it in items if not (it["org"] == org and it["item"] == item)]
    removed = len(items) - len(keep)
    if removed:
        _save(keep)
    return removed


def clear_all():
    """清空失败清单。返回被清空的条数。"""
    n = len(load())
    if n:
        _save([])
    return n


def items_for_org(org, items=None):
    """该组织失败清单里的物料集合；包含空 item（整组织级失败）时返回 None 表示整组织重跑。"""
    org = str(org or "").strip()
    rows = load() if items is None else items
    hit = [it for it in rows if it["org"] == org]
    if not hit:
        return set()
    if any(not it["item"] for it in hit):
        return None
    return {it["item"] for it in hit}


def filter_targets(targets, log_fn=None):
    """按失败清单过滤 targets（[(org, set_name, set_obj)]），只保留失败过的组织与物料。
    返回 (新 targets, 说明文字)。"""
    rows = load()
    if not rows:
        return [], "失败清单为空（没有需要重跑的失败项）"
    out = []
    notes = []
    for org, set_name, set_obj in targets:
        keep = items_for_org(org, rows)
        if keep is None:
            out.append((org, set_name, set_obj))
            notes.append(f"{org}: 整组织重跑")
            continue
        if not keep:
            notes.append(f"{org}: 不在失败清单中，跳过")
            continue
        mats = set_obj.get("materials") or {}
        filtered = {k: v for k, v in mats.items() if k in keep}
        if not filtered:
            notes.append(f"{org}: 失败清单里的物料已不在脚本集中，跳过")
            continue
        cloned = dict(set_obj)
        cloned["materials"] = filtered
        out.append((org, set_name, cloned))
        notes.append(f"{org}: 只重跑 {len(filtered)} 个失败物料（{'、'.join(list(filtered)[:5])}"
                     + ("…" if len(filtered) > 5 else "") + "）")
    return out, "；".join(notes)


def capture_shot(page, tag=""):
    """把当前页面截图存到 logs/shots/（保留最近 MAX_SHOTS 张），返回路径字符串；失败返回空串。"""
    if page is None:
        return ""
    d = shots_dir()
    try:
        d.mkdir(parents=True, exist_ok=True)
        safe = "".join(ch if (ch.isalnum() or ch in "-_") else "_" for ch in str(tag or "fail"))[:40] or "fail"
        path = d / f"{time.strftime('%Y%m%d_%H%M%S')}_{safe}.png"
        page.screenshot(path=str(path), full_page=False)
        shots = sorted(d.glob("*.png"), key=lambda p: p.stat().st_mtime)
        for old in shots[:-MAX_SHOTS]:
            try:
                old.unlink()
            except OSError:
                pass
        return str(path)
    except Exception:
        return ""


def list_shots(limit=5):
    """最近 limit 张截屏（新的在前）。"""
    d = shots_dir()
    try:
        files = sorted(d.glob("*.png"), key=lambda p: p.stat().st_mtime, reverse=True)
        return files[:max(1, int(limit))]
    except OSError:
        return []
