# -*- coding: utf-8 -*-
"""规格表（material_specs.json）读取、库存组织解析与界面摘要统计。"""
from __future__ import annotations

import json
import re
from collections import OrderedDict
from datetime import datetime

from . import paths
from .constants import INSPECTOR

SPEC_PATH = paths.SPEC_PATH
CONFIG_LOAD_ERRORS = (OSError, ValueError, KeyError, TypeError, RuntimeError, AttributeError)

# 可在 material_specs.json 顶层 settings 覆盖的业务参数（旧配置缺少 settings 时使用默认值）
DEFAULT_SETTINGS = {"inspector": INSPECTOR, "batch_suffix": "01P06"}
_SETTINGS_CACHE = {"sig": None, "values": None}

def load_config():
    """读取规格表（多套脚本集 + 库存组织映射）。旧版单表自动兼容为所有组织共用一套。"""
    if not SPEC_PATH.exists():
        raise RuntimeError(f"缺少规格表 {SPEC_PATH}（请把 material_specs.json 和程序放在同一目录）")
    data = json.loads(SPEC_PATH.read_text(encoding="utf-8-sig"))
    if isinstance(data.get("sets"), dict) and isinstance(data.get("orgs"), dict):
        return data
    mats = {k: v for k, v in data["materials"].items() if k != "*default*"}
    return {"orgs": {}, "sets": {"旧版单表": {"source": SPEC_PATH.name, "materials": mats}}, "_legacy": True}


def resolve_org(config, org):
    """按规格表 orgs 映射解析库存组织对应的脚本集。
    返回 (set_name, set_obj, skip_reason)；skip_reason 非空表示该组织不执行。"""
    sets = config.get("sets") or {}
    if config.get("_legacy"):
        return "旧版单表", sets["旧版单表"], ""
    orgs = config.get("orgs") or {}
    info = orgs.get(org)
    if info is None:
        usable = " / ".join(k for k, v in orgs.items() if not v.get("skip"))
        return None, None, f"库存组织 {org} 未列入执行范围（不执行）；可执行组织: {usable}"
    label = org_display(config, org)
    if info.get("skip"):
        return None, None, f"库存组织 {label} 不执行：{info['skip']}"
    set_name = info.get("set")
    obj = sets.get(set_name)
    if not obj:
        return None, None, f"库存组织 {label} 指向的脚本集 {set_name!r} 不在规格表中"
    return set_name, obj, ""


def org_name(config, org):
    """该库存组织在 GSC 平台「库存组织」下拉里显示的中文名（规格表 orgs.<org>.name）。"""
    info = (config.get("orgs") or {}).get(org) or {}
    return str(info.get("name") or "").strip()


def org_display(config, org):
    """日志/界面用：INV_X07（芜湖美智空调-整体机_制造）；无中文名时只显示编码。"""
    name = org_name(config, org)
    return f"{org}（{name}）" if name else org


def parse_org_list(value):
    """拆分 --org 的值为组织列表（逗号/顿号/分号/空白分隔），保持顺序去重。"""
    out = []
    for part in re.split(r"[,，、;；\s]+", value or ""):
        part = part.strip()
        if part and part not in out:
            out.append(part)
    return out


def picker_catalog(config):
    """整理可勾选的库存组织（按规格表 orgs 顺序、按脚本集分组）。
    返回 (groups, allowed, skipped, n_orgs)：
      groups: [{"set", "source", "orgs": [{"org", "materials", "rows"}]}]
      allowed: 可执行组织列表（规格表顺序，用于校验窗口选择结果）
      skipped: [(org, reason)] 按规则不执行的组织"""
    orgs = config.get("orgs") or {}
    sets = config.get("sets") or {}
    groups = OrderedDict()
    allowed = []
    skipped = []
    for org, info in orgs.items():
        cn_name = str(info.get("name") or "").strip()
        if info.get("skip"):
            skipped.append((org, cn_name, str(info.get("skip"))))
            continue
        set_name = info.get("set")
        s = sets.get(set_name)
        if not s:
            skipped.append((org, cn_name, f"脚本集 {set_name!r} 不在规格表中"))
            continue
        mats = s.get("materials") or {}
        # 现场统计，不读 stats（配置若被手工改过、未重算 stats，界面显示也不会过期）
        n_rows = sum(len(m.get("rows") or []) for m in mats.values() if isinstance(m, dict))
        g = groups.setdefault(set_name, {"set": set_name, "source": s.get("source") or "-", "orgs": []})
        g["orgs"].append({"org": org, "name": cn_name, "materials": len(mats), "rows": int(n_rows)})
        allowed.append(org)
    return list(groups.values()), allowed, skipped, len(allowed)


def spec_stats_text(config):
    """启动界面右上角的规格表摘要：N 脚本集 · N 组织 · N 物料 · N 行。"""
    sets = config.get("sets") or {}
    n_mats = 0
    n_rows = 0
    for s in sets.values():
        if not isinstance(s, dict):
            continue
        for m in (s.get("materials") or {}).values():
            if isinstance(m, dict):
                n_mats += 1
                n_rows += len(m.get("rows") or [])
    _, _allowed, _skipped, n_orgs = picker_catalog(config)
    return f"{len(sets)} 脚本集 · {n_orgs} 组织 · {n_mats} 物料 · {n_rows:,} 行"


def app_settings(refresh=False):
    """读取 material_specs.json 顶层 settings（检验员、批次后缀等可配置业务参数）。
    按文件 stat 缓存；文件缺失/损坏/字段非法时回落到默认值，保证旧配置和异常环境仍能运行。"""
    try:
        st = SPEC_PATH.stat()
        sig = (str(SPEC_PATH), int(st.st_mtime_ns), int(st.st_size))
    except OSError:
        return dict(DEFAULT_SETTINGS)
    if not refresh and _SETTINGS_CACHE["sig"] == sig and _SETTINGS_CACHE["values"] is not None:
        return dict(_SETTINGS_CACHE["values"])
    raw = {}
    try:
        doc = json.loads(SPEC_PATH.read_text(encoding="utf-8-sig"))
        if isinstance(doc, dict) and isinstance(doc.get("settings"), dict):
            raw = doc["settings"]
    except CONFIG_LOAD_ERRORS:
        raw = {}
    out = dict(DEFAULT_SETTINGS)
    ins = str(raw.get("inspector") or "").strip()
    if ins and len(ins) <= 30 and not any(ord(c) < 32 or ord(c) == 127 for c in ins):
        out["inspector"] = ins
    suf = str(raw.get("batch_suffix") or "").strip()
    if suf and re.fullmatch(r"[A-Za-z0-9_-]{1,12}", suf):
        out["batch_suffix"] = suf
    src = str(raw.get("update_source") or "").strip()
    if src and not any(ord(c) < 32 for c in src):
        out["update_source"] = src
    lockd = str(raw.get("shared_lock_dir") or "").strip()
    if lockd and not any(ord(c) < 32 for c in lockd):
        out["shared_lock_dir"] = lockd
    _SETTINGS_CACHE["sig"] = sig
    _SETTINGS_CACHE["values"] = dict(out)
    return out


def inspector_name():
    """检验员姓名：优先 material_specs.json 的 settings.inspector，缺省用 constants.INSPECTOR。"""
    return app_settings().get("inspector") or INSPECTOR


def batch_suffix():
    """批次信息后缀：优先 settings.batch_suffix，缺省 01P06。"""
    return app_settings().get("batch_suffix") or DEFAULT_SETTINGS["batch_suffix"]


def batch_no():
    """与原脚本一致: CP + yymmdd + settings.batch_suffix（默认 01P06）"""
    return "CP" + datetime.now().strftime("%y%m%d") + batch_suffix()
