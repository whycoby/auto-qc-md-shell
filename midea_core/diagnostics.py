# -*- coding: utf-8 -*-
"""版本信息与一键诊断包导出：版本/payload/环境/配置校验/缓存概况/最近错误（绝不包含密码）。"""
from __future__ import annotations

import json
import os
import platform
import sys
import zipfile
from datetime import datetime
from pathlib import Path

from . import console, credentials, editor_archive, paths

APP_VERSION = "2026.12.26.27"


def read_payload_version():
    """单文件 payload 版本标记（释放目录 .payload_version）；源码运行返回说明文字。"""
    try:
        marker = paths.APP_DIR / ".payload_version"
        if marker.is_file():
            ver = marker.read_text(encoding="utf-8").strip()
            if ver:
                return ver
    except OSError:
        pass
    return "源码运行（未打包）"


def app_version_info():
    """返回当前运行形态与版本信息（界面「关于/诊断」与诊断包共用）。"""
    exe = sys.executable if getattr(sys, "frozen", False) else (paths.APP_DIR / "midea_inspection.py")
    return {
        "app_version": APP_VERSION,
        "payload_version": read_payload_version(),
        "frozen": bool(getattr(sys, "frozen", False)),
        "exe": str(exe),
        "app_dir": str(paths.APP_DIR),
        "spec_path": str(paths.SPEC_PATH),
        "credentials_path": str(paths.CREDENTIALS_PATH),
        "log_file": str(console.log_file_path()),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "cwd": os.getcwd(),
    }


def _file_info(p):
    try:
        p = Path(p)
        if not p.exists():
            return {"path": str(p), "exists": False}
        st = p.stat()
        return {
            "path": str(p), "exists": True, "size": st.st_size,
            "mtime": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
        }
    except OSError as exc:
        return {"path": str(p), "exists": False, "error": str(exc)}


def summarize_config_file(config_path=None):
    """只读校验规格表 JSON 并返回摘要（脚本集/组织/物料/行数、缺失脚本集、错误）。"""
    p = Path(config_path) if config_path else paths.SPEC_PATH
    out = {"path": str(p), "ok": False, "error": ""}
    try:
        raw = json.loads(p.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        out["error"] = "规格表文件不存在"
        return out
    except (OSError, ValueError) as exc:
        out["error"] = f"规格表读取/JSON 解析失败：{exc}"
        return out
    if not isinstance(raw, dict):
        out["error"] = "规格表顶层不是 JSON 对象"
        return out
    sets = raw.get("sets") if isinstance(raw.get("sets"), dict) else None
    orgs = raw.get("orgs") if isinstance(raw.get("orgs"), dict) else None
    if sets is None or orgs is None:
        out["error"] = "缺少 sets 或 orgs 映射（或为旧版单表格式）"
        return out
    n_mats = n_rows = 0
    bad_rows = []
    for sname, sobj in sets.items():
        if not isinstance(sobj, dict):
            bad_rows.append(f"脚本集 {sname} 不是对象")
            continue
        mats = sobj.get("materials") or {}
        if not isinstance(mats, dict):
            bad_rows.append(f"脚本集 {sname} 的 materials 不是对象")
            continue
        for code, m in mats.items():
            if not isinstance(m, dict):
                bad_rows.append(f"{sname}/{code} 不是对象")
                continue
            n_mats += 1
            rows = m.get("rows") or []
            if isinstance(rows, list):
                n_rows += len(rows)
    missing_sets = []
    exec_orgs = 0
    for org, info in orgs.items():
        if not isinstance(info, dict):
            bad_rows.append(f"组织 {org} 配置不是对象")
            continue
        if info.get("skip"):
            continue
        exec_orgs += 1
        if info.get("set") not in sets:
            missing_sets.append(f"{org}->{info.get('set')!r}")
    out.update({
        "ok": not missing_sets and not bad_rows,
        "sets": len(sets), "orgs": len(orgs), "exec_orgs": exec_orgs,
        "materials": n_mats, "rows": n_rows,
        "missing_sets": missing_sets[:20], "issues": bad_rows[:20],
    })
    if missing_sets:
        out["error"] = "部分可执行组织指向不存在的脚本集"
    elif bad_rows:
        out["error"] = "规格表存在结构异常项"
    return out


def summarize_archive(archive_path=None):
    """平台项目存档概况（条数、成功/失败、过期数、旧版缺 cells 数）；不读取密码。"""
    p = Path(archive_path) if archive_path else (paths.SPEC_PATH.parent / editor_archive.ITEMS_ARCHIVE_NAME)
    out = {"path": str(p), "exists": p.is_file(), "entries": 0, "ok": 0, "expired": 0, "stale_cells": 0}
    if not p.is_file():
        return out
    try:
        doc = editor_archive._read_archive_doc(p)
        out["schema_version"] = doc.get("schema_version", doc.get("version"))
        raw_items = doc.get("items") or {}
        out["entries"] = len(raw_items)
    except ValueError as exc:
        out["error"] = str(exc)
        return out
    for _org, _item, payload in editor_archive.items_archive_entries(p):
        out["ok"] += 1
        st = editor_archive.platform_cache_status(payload)
        if st.get("expired"):
            out["expired"] += 1
        if st.get("stale_cells"):
            out["stale_cells"] += 1
    return out


def summarize_credentials():
    """凭据状态摘要（仅脱敏用户名与是否加密，绝不包含密码）。"""
    info = credentials.read_credentials()
    user = str(info.get("username") or "")
    if not user:
        masked = ""
    elif len(user) <= 2:
        masked = user[0] + "***"
    else:
        masked = user[:2] + "***" + user[-2:]
    env_override = bool(os.environ.get("MIDEA_GSC_USER") and os.environ.get("MIDEA_GSC_PASS"))
    return {
        "exists": bool(info.get("exists")),
        "username_masked": masked,
        "username_configured": bool(user),
        "password_configured": bool(info.get("password")),
        "encrypted": bool(info.get("encrypted")),
        "decrypt_failed": bool(info.get("decrypt_failed")),
        "env_override": env_override,
    }


def collect_diagnostics(config_path=None):
    """汇总诊断信息 dict（版本/payload/文件/配置校验/缓存/最近错误/日志尾部）。"""
    info = app_version_info()
    info["collected_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    info["config"] = summarize_config_file(config_path)
    info["archive"] = summarize_archive()
    info["credentials"] = summarize_credentials()
    info["files"] = {
        "spec": _file_info(paths.SPEC_PATH),
        "credentials": _file_info(paths.CREDENTIALS_PATH),
        "platform_items": _file_info(paths.SPEC_PATH.parent / editor_archive.ITEMS_ARCHIVE_NAME),
        "ledger": _file_info(paths.LEDGER),
        "log": _file_info(console.log_file_path()),
    }
    info["recent_errors"] = console.get_recent_errors()
    try:
        from . import failures
        fl = failures.load()
        info["failures"] = {"count": len(fl), "items": fl[:50]}
        info["shots"] = [p.name for p in failures.list_shots(10)]
    except Exception:
        info["failures"] = {"count": 0, "items": []}
        info["shots"] = []
    tail = console.tail_log(200)
    info["log_tail_lines"] = len(tail.splitlines()) if tail else 0
    return info


def default_diagnostics_name():
    return f"美的质检诊断包_{datetime.now():%Y%m%d_%H%M%S}.zip"


def export_diagnostics_zip(dest_path, config_path=None):
    """导出诊断 zip：diagnostics.json、recent_log.txt、material_specs.json（存在时）。
    不打包 credentials.json；返回 (生成文件 Path, 诊断 dict)。"""
    info = collect_diagnostics(config_path)
    dest = Path(dest_path)
    if dest.suffix.lower() != ".zip":
        dest = dest.with_name(dest.name + ".zip")
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + f".{os.getpid()}.tmp")
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("diagnostics.json", json.dumps(info, ensure_ascii=False, indent=2))
            zf.writestr("recent_log.txt", console.tail_log(400))
            spec = Path(config_path) if config_path else paths.SPEC_PATH
            if spec.is_file() and info["config"].get("ok"):
                try:
                    zf.writestr("material_specs.json", spec.read_bytes())
                except OSError:
                    pass
            try:
                from . import failures
                fpath = failures.failures_path()
                if fpath.is_file():
                    zf.writestr("failed_items.json", fpath.read_bytes())
                for shot in failures.list_shots(5):
                    try:
                        zf.writestr("shots/" + shot.name, shot.read_bytes())
                    except OSError:
                        pass
            except Exception:
                pass
        os.replace(tmp, dest)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
    return dest, info