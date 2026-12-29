# -*- coding: utf-8 -*-
"""版本更新检查：读取本地共享目录 / HTTP 上的 update.json（或 VERSION），与当前程序版本比较。

只提示、不自动下载覆盖（对照共享目录里发布的新 exe 手动替换即可）。
update.json 格式：{"version": "2026.12.25.1", "url": "\\\\server\\share\\xxx.exe", "notes": "更新说明"}
"""
from __future__ import annotations

import json
import urllib.request
from pathlib import Path

UPDATE_FILE_NAMES = ("update.json", "VERSION")


def parse_version(text):
    """把 '2026.12.24.15' 解析为 (2026, 12, 24, 15)；不合法返回 ()。"""
    s = str(text or "").strip()
    if not s:
        return ()
    parts = s.split(".")
    out = []
    for p in parts:
        if not p.isdigit():
            return ()
        out.append(int(p))
    return tuple(out)


def is_newer(latest, current):
    """latest 是否比 current 新（按段比较，缺段补 0）。"""
    a, b = parse_version(latest), parse_version(current)
    if not a or not b:
        return False
    n = max(len(a), len(b))
    a = a + (0,) * (n - len(a))
    b = b + (0,) * (n - len(b))
    return a > b


def _read_source(source, timeout=5.0):
    """读取更新信息源：本地目录（找 update.json / VERSION）、本地文件、或 http(s) URL。"""
    raw = str(source or "").strip()
    if not raw:
        raise ValueError("未配置更新源（--check-update 需要共享目录、update.json 文件或 URL）")
    if raw.lower().startswith(("http://", "https://")):
        with urllib.request.urlopen(raw, timeout=timeout) as resp:
            text = resp.read().decode("utf-8-sig", errors="replace")
        return json.loads(text) if text.lstrip().startswith("{") else {"version": text.strip()}
    p = Path(raw).expanduser()
    if p.is_dir():
        for name in UPDATE_FILE_NAMES:
            cand = p / name
            if cand.is_file():
                p = cand
                break
        else:
            raise FileNotFoundError(f"目录里没有 {' / '.join(UPDATE_FILE_NAMES)}：{raw}")
    text = p.read_text(encoding="utf-8-sig")
    if p.suffix.lower() == ".json" or text.lstrip().startswith("{"):
        return json.loads(text)
    return {"version": text.strip()}


def check_update(source, current=None):
    """检查更新，返回 {ok, current, latest, newer, url, notes, message}；不抛异常。"""
    if current is None:
        from .diagnostics import APP_VERSION
        current = APP_VERSION
    out = {"ok": False, "current": str(current), "latest": "", "newer": False,
           "url": "", "notes": "", "message": ""}
    try:
        doc = _read_source(source)
    except Exception as exc:
        out["message"] = f"检查更新失败：{type(exc).__name__}: {exc}"
        return out
    latest = str(doc.get("version") or "").strip()
    if not parse_version(latest):
        out["message"] = f"更新源里的版本号不合法：{latest!r}"
        return out
    out.update(ok=True, latest=latest, url=str(doc.get("url") or ""), notes=str(doc.get("notes") or ""),
               newer=is_newer(latest, current))
    out["message"] = (f"发现新版本 {latest}（当前 {current}）" + (f"：{out['notes']}" if out["notes"] else "")
                      + (f"\n下载/共享路径：{out['url']}" if out["url"] else "")) if out["newer"] \
        else f"已是最新版本（当前 {current}）"
    return out
