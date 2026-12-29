# -*- coding: utf-8 -*-
"""规格编辑器核心：配置与字段校验（从 editor_core.py 按职责拆出）。"""
import copy
import json
from collections import Counter

from editor_core import (
    CODE_RE, CONST_RE, MODES, MODE_LABELS, ORG_CODE_RE, ORG_NAME_MAX,
    ORG_PULL_SKIP_REASON, ORG_REASON_MAX, SETTINGS_BATCH_SUFFIX_RE,
    SETTINGS_INSPECTOR_MAX, SET_DEFAULT_SOURCE, SET_NAME_MAX, SET_SOURCE_MAX,
    TYPE_LABELS, _is_int, _is_num, fmt_num,
)


def validate_org_fields(code, name, mode, set_name, skip_reason, sets, orgs, original_code=None):
    """校验新增 / 编辑库存组织的输入；通过返回空串，否则返回错误说明。
    mode: 'exec' = 使用脚本集；'skip' = 不执行（跳过）。"""
    code = (code or "").strip()
    name = (name or "").strip()
    if not ORG_CODE_RE.match(code):
        return "库存组织编码需以字母开头，仅含字母/数字/下划线/连字符（2–32 字符，如 INV_X11）。"
    if (original_code is None or code != original_code) and code in (orgs or {}):
        return f"库存组织编码 {code} 已存在，不能重复。"
    if not name:
        return "请填写库存组织在 GSC 平台上的中文名（勾选窗口与日志显示用）。"
    if len(name) > ORG_NAME_MAX:
        return f"平台中文名过长（最多 {ORG_NAME_MAX} 字符）。"
    if mode == "exec":
        if not isinstance(set_name, str) or set_name not in (sets or {}):
            return "请选择要使用的脚本集。"
    elif mode == "skip":
        reason = (skip_reason or "").strip()
        if not reason:
            return "选择「不执行」时请填写说明（如 业务确认不执行）。"
        if len(reason) > ORG_REASON_MAX:
            return f"不执行说明过长（最多 {ORG_REASON_MAX} 字符）。"
    else:
        return "请选择执行方式（使用脚本集 / 不执行）。"
    return ""


def make_org_info(name, mode, set_name="", skip_reason=""):
    """按编辑器字段构造 orgs[org] 对象；键顺序与既有配置一致（set/skip 在前，name 在后）。"""
    name = (name or "").strip()
    if mode == "exec":
        return {"set": set_name, "name": name}
    return {"skip": (skip_reason or "").strip(), "name": name}


def classify_platform_orgs(orgs, platform_orgs):
    """把平台库存组织与当前配置对比，生成「从平台拉取」对话框的行。
    返回 (rows, ignored)：
      rows 每项 {code, name, action(new|rename|same), old_name, pickable, checked, note}，
      按 新增 → 更新名称 → 已存在 排序（同组保持平台下拉顺序）；
      ignored 为编码 / 中文名不合规而忽略的条数。"""
    orgs = orgs if isinstance(orgs, dict) else {}
    rows, seen, ignored = [], set(), 0
    for item in (platform_orgs or []):
        if not isinstance(item, dict):
            ignored += 1
            continue
        code = str(item.get("code") or "").strip()
        name = str(item.get("name") or "").strip()
        bad_char = any(ord(c) < 32 or ord(c) == 127 for c in name)
        if not ORG_CODE_RE.match(code) or not name or len(name) > ORG_NAME_MAX or bad_char:
            ignored += 1
            continue
        if code in seen:
            continue
        seen.add(code)
        info = orgs.get(code)
        if info is None:
            action = "new"
            old_name = ""
            note = f"默认不执行（{ORG_PULL_SKIP_REASON}），可在列表编辑"
            pickable, checked = True, True
        else:
            old_name = str(info.get("name") or "").strip()
            if old_name != name:
                action = "rename"
                note = f"配置现名：{old_name or '（空）'}"
                pickable, checked = True, True
            else:
                action = "same"
                note = "名称与配置一致，无需变更"
                pickable, checked = False, False
        rows.append({
            "code": code, "name": name, "action": action,
            "old_name": old_name, "pickable": pickable, "checked": checked, "note": note,
        })
    order = {"new": 0, "rename": 1, "same": 2}
    rows.sort(key=lambda r: order.get(r["action"], 9))
    return rows, ignored


def config_orgs_missing_on_platform(orgs, platform_orgs):
    """配置里存在、但平台本次列表没有的组织编码（只提示，不自动删除）。"""
    plat = {str(x.get("code") or "").strip() for x in (platform_orgs or []) if isinstance(x, dict)}
    return [c for c in (orgs or {}) if c not in plat]


def validate_set_fields(name, source, sets, original_name=None):
    """校验新建 / 编辑脚本集的输入；通过返回空串，否则返回错误说明。"""
    name = (name or "").strip()
    if not name:
        return "请填写脚本集名称（用于库存组织映射、日志与规格表显示）。"
    if len(name) > SET_NAME_MAX:
        return f"脚本集名称过长（最多 {SET_NAME_MAX} 字符）。"
    if any(ord(c) < 32 or ord(c) == 127 for c in name):
        return "脚本集名称不能包含控制字符或换行。"
    if (original_name is None or name != original_name) and name in (sets or {}):
        return f"脚本集名称「{name}」已存在，不能重复。"
    src = (source or "").strip()
    if len(src) > SET_SOURCE_MAX:
        return f"来源说明过长（最多 {SET_SOURCE_MAX} 字符）。"
    if any(ch in src for ch in "\r\n\t"):
        return "来源说明不能包含换行或制表符。"
    return ""


def make_set_obj(source=SET_DEFAULT_SOURCE, template=None):
    """新建脚本集对象（键顺序与 extract_specs.py 输出一致）。
    template 为现有脚本集对象时，只复制其全部物料与行规格（独立深拷贝）；
    不保留旧配置里的 Sub 等元数据，stats 重算。"""
    src = (source or "").strip() or SET_DEFAULT_SOURCE
    mats = copy.deepcopy((template or {}).get("materials") or {})
    obj = {
        "source": src,
        "materials": mats,
    }
    recompute_stats(obj)
    return obj


def validate_material(code, mat):
    """校验单个物料定义，返回错误说明列表。"""
    errs = []

    def E(msg):
        errs.append(msg)

    if not isinstance(code, str) or not CODE_RE.match(code):
        E("物料编码必须为 6–24 位数字")
    if not isinstance(mat, dict):
        E("物料定义必须是对象")
        return errs
    mode = mat.get("mode")
    if mode not in MODES:
        E(f"未知模式 {mode!r}（应为 fill / submit_only / noop）")
    rows = mat.get("rows")
    if not isinstance(rows, list):
        E("rows 必须是数组")
        return errs
    if mode == "fill" and not rows:
        E("模式为正常填表时至少需要 1 行规格（或改为纯提交/空操作）")
    if mode in ("noop", "submit_only") and rows:
        E(f"模式为{MODE_LABELS[mode]}时不能有行规格（请清空行规格或改为正常填表）")
    seen = set()
    for i, r in enumerate(rows):
        label = f"第 {i + 1} 条行规格"
        if not isinstance(r, dict):
            E(f"{label} 不是对象")
            continue
        rn = r.get("row")
        if not _is_int(rn) or rn < 1:
            E(f"{label}：行号必须为正整数")
        else:
            label = f"第 {rn} 行"
            if rn in seen:
                E(f"{label}：行号重复")
            seen.add(rn)
        t = r.get("type")
        if t not in TYPE_LABELS:
            E(f"{label}：未知类型 {t!r}")
            continue
        if t == "num":
            lo, hi, ln = r.get("lo"), r.get("hi"), r.get("length")
            if not _is_num(lo):
                E(f"{label}：下限 lo 必须是数字")
            elif lo < 0:
                E(f"{label}：下限 lo 不能为负数（当前 {lo}；检验值需为非负数）")
            if not _is_num(hi):
                E(f"{label}：上限 hi 必须是数字")
            if _is_num(lo) and _is_num(hi) and not lo < hi:
                E(f"{label}：下限 lo 必须小于上限 hi（当前 {lo} ≥ {hi}）")
            if not _is_int(ln) or not (1 <= ln <= 12):
                E(f"{label}：位数 length 必须是 1–12 的整数")
            elif _is_num(hi):
                # 主程序 gen_value 按 length 截断：length 至少要能容纳 hi 的整数部分
                need = len(str(abs(int(hi))))
                if ln < need:
                    E(f"{label}：位数 length={ln} 不足，上限 {fmt_num(hi)} 至少需要 {need} 位")
        elif t == "na":
            if r.get("na") is not True:
                E(f"{label}：NA 行需带 na=true")
        elif t == "const":
            val = r.get("value")
            if not isinstance(val, str) or not CONST_RE.match(val) or len(val) > 12:
                E(f'{label}：固定值需为数字字符串（如 "500" / "550"，最长 12 位）')
            if "na" in r and not isinstance(r["na"], bool):
                E(f"{label}：na 必须为 true/false")
    return errs


def validate_config(data):
    """校验整份配置；返回 [(脚本集, 物料编码, 说明)]。"""
    errs = []
    if not isinstance(data, dict):
        return [(None, None, "配置文件根节点必须是 JSON 对象")]
    settings = data.get("settings")
    if settings is not None:
        if not isinstance(settings, dict):
            errs.append((None, None, "顶层 settings 必须是对象"))
        else:
            if "inspector" in settings:
                ins = settings.get("inspector")
                if (not isinstance(ins, str) or not ins.strip()
                        or ins != ins.strip() or len(ins) > SETTINGS_INSPECTOR_MAX
                        or any(ord(c) < 32 or ord(c) == 127 for c in ins)):
                    errs.append((None, None, f"settings.inspector 需为 1–{SETTINGS_INSPECTOR_MAX} 位非空文字、首尾无空白、不含控制字符"))
            if "batch_suffix" in settings:
                suf = settings.get("batch_suffix")
                if not isinstance(suf, str) or not SETTINGS_BATCH_SUFFIX_RE.match(suf):
                    errs.append((None, None, "settings.batch_suffix 需为 1–12 位字母/数字/下划线/连字符"))
    sets = data.get("sets")
    if not isinstance(sets, dict):
        errs.append((None, None, "缺少 sets（脚本集）或为空"))
        sets = {}
    for sname, s in sets.items():
        if not isinstance(sname, str) or not sname or sname != sname.strip() \
                or len(sname) > SET_NAME_MAX or any(ord(c) < 32 or ord(c) == 127 for c in sname):
            errs.append((sname, None, f"脚本集名称不合法（需非空、首尾无空白、最多 {SET_NAME_MAX} 字符、不含控制字符）"))
        if not isinstance(s, dict) or not isinstance(s.get("materials"), dict):
            errs.append((sname, None, "脚本集缺少 materials 对象"))
            continue
        src = s.get("source")
        if src is not None:
            if not isinstance(src, str):
                errs.append((sname, None, "脚本集 source 必须是字符串"))
            elif len(src.strip()) > SET_SOURCE_MAX or any(ch in src for ch in "\r\n\t"):
                errs.append((sname, None, f"脚本集 source 过长（最多 {SET_SOURCE_MAX} 字符）或含换行/制表符"))
        for code, mat in s["materials"].items():
            for msg in validate_material(code, mat):
                errs.append((sname, code, msg))
    orgs = data.get("orgs")
    if not isinstance(orgs, dict):
        errs.append((None, None, "缺少 orgs（库存组织）或为空"))
    else:
        for org, info in orgs.items():
            if not isinstance(org, str) or not ORG_CODE_RE.match(org):
                errs.append((None, None, f"组织编码 {org!r} 格式不对（字母开头，仅含字母/数字/下划线/连字符，2–32 字符，如 INV_X11）"))
            if not isinstance(info, dict):
                errs.append((None, None, f"组织 {org} 的定义必须是对象"))
                continue
            name = info.get("name")
            if name is not None:
                if not isinstance(name, str):
                    errs.append((None, None, f"组织 {org} 的 name 必须是字符串"))
                elif len(name.strip()) > ORG_NAME_MAX:
                    errs.append((None, None, f"组织 {org} 的 name 过长（最多 {ORG_NAME_MAX} 字符）"))
            if info.get("skip"):
                if info.get("set"):
                    errs.append((None, None, f"组织 {org} 不能同时设置 skip 与 set（不执行的组织不要再指向脚本集）"))
                if not isinstance(info.get("skip"), str) or not info.get("skip").strip():
                    errs.append((None, None, f"组织 {org} 的 skip 说明必须是非空文字"))
                elif len(info.get("skip").strip()) > ORG_REASON_MAX:
                    errs.append((None, None, f"组织 {org} 的 skip 说明过长（最多 {ORG_REASON_MAX} 字符）"))
                continue
            st = info.get("set")
            if not isinstance(st, str) or st not in sets:
                errs.append((None, None, f"组织 {org} 指向不存在的脚本集 {st!r}"))
    return errs


def recompute_stats(set_obj):
    """按当前物料重算脚本集统计（与 extract_specs.py 输出结构一致）。"""
    mats = set_obj.get("materials") or {}
    tc = Counter()
    for m in mats.values():
        for r in m.get("rows") or []:
            tc[r.get("type")] += 1
    set_obj["stats"] = {
        "materials": len(mats),
        "rows": sum(tc.values()),
        "num": tc["num"],
        "na": tc["na"],
        "const": tc["const"],
        "noop": [c for c, m in mats.items() if m.get("mode") == "noop"],
        "submit_only": [c for c, m in mats.items() if m.get("mode") == "submit_only"],
    }
    return set_obj["stats"]


def serialize_config(data):
    return json.dumps(data, ensure_ascii=False, indent=1) + "\n"


def strip_obsolete_fields(data):
    """清掉已废弃字段（兼容旧配置：读入即忽略，保存时不再写回；运行与校验都不使用）：
      - 行字段 td18_click：原 .Q 脚本点击第 18 列输入框的溯源标记；
      - 物料字段 sub：原 .Q 脚本的 Sub 名称（彻底移除，不留溯源字段）；
      - 脚本集级 default / unreferenced_subs / empty_subs：抽取时的 Sub 元数据。
    返回被清理的字段条数。"""
    removed = 0
    sets = data.get("sets") if isinstance(data, dict) else None
    if not isinstance(sets, dict):
        return 0
    for s in sets.values():
        if not isinstance(s, dict):
            continue
        for key in ("default", "unreferenced_subs", "empty_subs"):
            if key in s:
                s.pop(key, None)
                removed += 1
        mats = s.get("materials")
        if not isinstance(mats, dict):
            continue
        for m in mats.values():
            if not isinstance(m, dict):
                continue
            if "sub" in m:
                m.pop("sub", None)
                removed += 1
            rows = m.get("rows")
            if not isinstance(rows, list):
                continue
            for r in rows:
                if isinstance(r, dict) and "td18_click" in r:
                    r.pop("td18_click", None)
                    removed += 1
    return removed
