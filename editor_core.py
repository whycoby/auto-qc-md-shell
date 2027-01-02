# -*- coding: utf-8 -*-
"""规格编辑器核心：常量、校验、配置读写、平台数据抓取/存档接口与界面公共小工具。
从原单文件 spec_editor.py（>7000 行）拆分而来；对外仍由 spec_editor.py 统一导出。"""
import copy
import csv
import io
import json
import math
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from collections import Counter, OrderedDict
from datetime import date, datetime, timedelta
from pathlib import Path

import tkinter as tk
import tkinter.filedialog as filedialog
import tkinter.font as tkfont
import tkinter.messagebox as messagebox
import tkinter.ttk as ttk

_THIS_DIR = Path(__file__).resolve().parent
if str(_THIS_DIR) not in sys.path:
    sys.path.insert(0, str(_THIS_DIR))
CREDENTIALS_PATH = _THIS_DIR / "credentials.json"   # 平台账号（与主程序同目录）


from midea_core import ui_common as _ui_common  # noqa: E402
from midea_core.ui_common import (  # noqa: E402
    apply_tk_dpi_scaling, dpi_scale_factor, enable_dpi_awareness,
    gsc_icon_path, pick_font_family as _pick_font_family,
    safe_iconbitmap as _safe_iconbitmap,
)


def _apply_window_icon(win):
    """给 Tk 窗口/弹窗设置 GSC 平台图标（实现见 midea_core.ui_common）。"""
    _ui_common.apply_window_icon(win)


_TOPLEVEL_ICON_HOOKED = False


def install_toplevel_icon_hook(ico_path=None):
    """让此后创建的所有 Toplevel 弹窗（行数核对/关于/账号/流水/设置等）统一带上主程序图标。
    只装一次；图标文件缺失时静默跳过（实现见 midea_core.ui_common）。"""
    global _TOPLEVEL_ICON_HOOKED
    if _TOPLEVEL_ICON_HOOKED:
        return
    _ui_common.install_toplevel_icon_hook(ico_path=ico_path)
    _TOPLEVEL_ICON_HOOKED = True


def read_platform_account():
    """读取平台账号文件（不应用环境变量）：返回 username/password/exists/encrypted/decrypt_failed。"""
    try:
        from midea_core import credentials as _cred
        return _cred.read_credentials(CREDENTIALS_PATH)
    except Exception:
        info = {"exists": True, "username": "", "password": "",
                "encrypted": False, "decrypt_failed": False}
        try:
            doc = json.loads(CREDENTIALS_PATH.read_text(encoding="utf-8-sig"))
        except FileNotFoundError:
            doc = {}
            info["exists"] = False
        except (OSError, ValueError):
            doc = {}
        if not isinstance(doc, dict):
            doc = {}
        info["username"] = str(doc.get("username") or "").strip()
        if doc.get("password"):
            info["password"] = str(doc.get("password") or "")
        elif doc.get("password_enc"):
            info["encrypted"] = True
            info["decrypt_failed"] = True
        return info


def save_platform_account(username, password, encrypt=None):
    """保存平台账号到 credentials.json；主程序在同一进程内运行时同步刷新内存凭据。返回 (ok, msg)。"""
    try:
        from midea_core import credentials as _cred
    except Exception:
        _cred = None
    if _cred is not None:
        ok, msg = _cred.save_credentials(username, password, path=CREDENTIALS_PATH, encrypt=encrypt)
        if ok:
            try:
                same = Path(_cred.CREDENTIALS_PATH).resolve() == Path(CREDENTIALS_PATH).resolve()
            except OSError:
                same = True
            if same:
                _cred.reload_credentials()
                cli_mod = sys.modules.get("midea_core.cli")
                if cli_mod is not None:
                    cli_mod.GSC_USER, cli_mod.GSC_PASS = _cred.GSC_USER, _cred.GSC_PASS
        return ok, msg
    # 独立编辑器（同目录没有 midea_core）时退回纯标准库明文保存
    user = str(username or "").strip()
    pwd = str(password or "")
    if not user or not pwd:
        return False, "平台用户名和密码不能为空"
    if encrypt:
        return False, "缺少 midea_core 凭据模块，无法按原加密格式保存密码"
    tmp = CREDENTIALS_PATH.with_name(CREDENTIALS_PATH.name + f".{os.getpid()}.tmp")
    try:
        tmp.write_text(json.dumps({"username": user, "password": pwd}, ensure_ascii=False, indent=1) + "\n",
                       encoding="utf-8")
        os.replace(tmp, CREDENTIALS_PATH)
    except OSError as exc:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        return False, f"写入凭据文件失败: {type(exc).__name__}: {exc}"
    try:
        os.chmod(CREDENTIALS_PATH, 0o600)
    except OSError:
        pass
    return True, f"已保存平台账号: {CREDENTIALS_PATH}"


from gsc_common import DELIVERY_STATUS_LABELS, normalize_delivery_status  # noqa: E402
from midea_core import ui_clipboard as _clipboard  # noqa: E402
from midea_core import editor_archive as _archive_mod  # noqa: E402
from midea_core import editor_export as _export_mod  # noqa: E402
from midea_core import paths as _paths  # noqa: E402

# ---------------------------------------------------------------- 常量 / 配色

# 常用色常量（原先在界面代码里大量重复裸 hex）
WHITE = "#ffffff"
CARD_ALT = "#F2F2F7"   # 浅色底
SOFT_BG = "#E8F1FC"    # 浅蓝底
TEXT2 = "#3A3A3C"      # 正文/标签文字
HINT = "#AEAEB2"       # 次要提示 / 占位文字
BORDER = "#E5E5EA"     # 输入框边框
MUTED = "#6E6E73"

BG = "#F5F5F7"
CARD = WHITE
INK = "#1D1D1F"
LINE = "#E5E5EA"
BLUE = "#0071E3"
BLUE_HOVER = "#0077ED"
GREEN = "#248A3D"
AMBER = "#C93400"
DANGER = "#D70015"
ROW_HOVER = CARD_ALT
ROW_SEL = "#E8F1FC"
ACCENTS = ["#2563eb", "#0d9488", "#7c3aed", "#d97706", "#db2777", "#4f46e5"]
GREEN_BG = "#E8F7EC"          # 成功 / 正常填表徽标底色
RED_BG = "#FDECEE"            # 危险 / 失败徽标底色
DEEP_BLUE = "#0A4FA8"         # 深蓝强调文字（只读徽标 / 纯提交）
LINK_BLUE = "#0071E3"         # Treeview 标签蓝
NEUTRAL_BG = "#F2F2F7"        # 中性徽标 / 表头底色
NEUTRAL_FG = "#6E6E73"        # 中性徽标 / 表头文字
HEADING_ACTIVE_BG = "#E8E8ED"  # 表头悬停底色
BTN_HOVER_BG = "#F5F5F7"      # 次按钮悬停底色
INFO_BG = "#F5F9FF"           # 详情提示条底色

ALL_MODES = "全部模式"
MODES = ("fill", "submit_only", "noop")
MODE_LABELS = {"fill": "正常填表", "submit_only": "纯提交", "noop": "空操作"}
TYPE_LABELS = {"num": "数值", "na": "NA", "const": "固定值"}
TYPE_CHOICES = [("数值 (num)", "num"), ("NA (na)", "na"), ("固定值 (const)", "const")]
TYPE_DISPLAY = {t: d for d, t in TYPE_CHOICES}
TYPE_CHOICE_LABELS = [d for d, _ in TYPE_CHOICES]

CODE_RE = re.compile(r"^\d{6,24}$")
CONST_RE = re.compile(r"^\d+(\.\d+)?$")
ORG_CODE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{1,31}$")
ORG_NAME_MAX = 80
ORG_REASON_MAX = 80
ORG_DEFAULT_SKIP = "业务确认不执行"
ORG_PULL_SKIP_REASON = "平台拉取，待配置"
SET_NAME_MAX = 24
SET_SOURCE_MAX = 120
SET_DEFAULT_SOURCE = "手工新建"
# 顶层 settings 的默认值需与 midea_core.config.DEFAULT_SETTINGS 保持一致（旧配置无 settings 时主程序按此运行）
APP_SETTINGS_DEFAULTS = {"inspector": "张三", "batch_suffix": "01P06"}
SETTINGS_INSPECTOR_MAX = 30
SETTINGS_BATCH_SUFFIX_RE = re.compile(r"^[A-Za-z0-9_-]{1,12}$")
# 送货单状态常量 / normalize_delivery_status 从共享模块 gsc_common.py 导入（与主程序一致）


class ConfigError(Exception):
    """配置文件校验错误；errors 为 [(脚本集, 物料编码, 说明)]。"""

    def __init__(self, errors):
        self.errors = list(errors)
        super().__init__("; ".join(e[2] for e in self.errors[:3]))


# ---------------------------------------------------------------- 纯逻辑（不依赖界面）

def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def fmt_num(v):
    """数值展示：去掉多余小数零。"""
    if v is None:
        return ""
    if isinstance(v, float):
        if v.is_integer():
            return str(int(v))
        return format(v, ".12g")
    return str(v)


def parse_type_label(text):
    t = (text or "").strip()
    if t.startswith("数值") or t == "num":
        return "num"
    if t.startswith("NA") or t.lower() == "na":
        return "na"
    if t.startswith("固定值") or t == "const":
        return "const"
    return None


def convert_row_type(row, new_type):
    """把行规格转换为指定类型，保留行号，其余字段重置为该类型的默认值。"""
    r = row.get("row")
    if new_type == "num":
        row.clear()
        row.update({"row": r, "type": "num", "hi": 2.0, "lo": 1.0, "length": 4})
    elif new_type == "na":
        row.clear()
        row.update({"row": r, "type": "na", "na": True})
    elif new_type == "const":
        row.clear()
        row.update({"row": r, "type": "const", "value": "500"})


# ---------------------------------------------------------------- 平台计量检验项目（只读参考栏 / 新增物料草稿）

def range_bound_number(text):
    """从「≥19.5」「≤20.5」这类平台文本里取数字；没有数字（如只有符号 ≤）返回 None。"""
    m = re.search(r"(\d+(?:\.\d+)?)", str(text or ""))
    return float(m.group(1)) if m else None


def _decimals_of(v):
    s = (f"{float(v):.8f}").rstrip("0").rstrip(".")
    return len(s.split(".")[1]) if "." in s else 0


def platform_item_range_text(it):
    """列表列显示用（窄列紧凑格式）：上下限都有数字时显示 19.5~20.5；单边保留 ≥/≤；
    都没有时给基准值或 —。完整符号、基准值与单位在下方详情区展示。"""
    mn, mx = str(it.get("min") or "").strip(), str(it.get("max") or "").strip()
    lo, hi = range_bound_number(mn), range_bound_number(mx)
    if lo is not None and hi is not None:
        return f"{fmt_num(lo)}~{fmt_num(hi)}"
    if lo is not None:
        return mn
    if hi is not None:
        return mx
    base = str(it.get("base") or "").strip()
    if range_bound_number(base) is not None:
        return f"基准 {fmt_num(range_bound_number(base))}"
    return "—"


def platform_item_range_full(it):
    """详情区范围描述（带单位）；只有符号没有数字的项忽略。"""
    parts = []
    for key, label in (("min", "最小值"), ("max", "最大值"), ("base", "基准")):
        raw = str(it.get(key) or "").strip()
        if range_bound_number(raw) is not None:
            parts.append(f"{label} {raw}")
    unit = str(it.get("unit") or "").strip()
    if unit:
        parts.append(f"单位 {unit}")
    return " · ".join(parts)


def recent_used_codes(days=30, ledger_path=None, now=None):
    """最近 N 天在台账（ledger.csv）里有填表记录的物料编码集合（只读，用户不可改）。
    mode=skip 的记录是未填表跳过，不算；时间按 time 列（YYYY-MM-DD HH:MM:SS）字符串比较。"""
    p = Path(ledger_path) if ledger_path else Path(_paths.LEDGER)
    try:
        if not p.is_file():
            return set()
        cutoff = ((now or datetime.now()) - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
        used = set()
        with p.open("r", encoding="utf-8-sig", newline="") as fh:
            for r in csv.DictReader(fh):
                if not r:
                    continue
                code = str(r.get("itemCode") or "").strip()
                if not code:
                    continue
                if str(r.get("mode") or "").strip().lower() == "skip":
                    continue
                if str(r.get("time") or "").strip() >= cutoff:
                    used.add(code)
        return used
    except (OSError, csv.Error, UnicodeDecodeError):
        return set()


# 平台计量项目导出（OOXML 纯标准库）已拆分到 midea_core.editor_export，这里再导出保持旧引用兼容
from midea_core.editor_export import (  # noqa: E402
    PLATFORM_ITEM_HEADERS, _PLATFORM_ITEM_COL_KEYS, platform_items_export_rows,
    _xlsx_col_letter, _xlsx_xml_text, _xlsx_display_width, _xlsx_cell_xml,
    build_platform_items_xlsx, build_platform_items_batch_xlsx,
    export_platform_items_xlsx, export_platform_items_batch_xlsx,
    _sanitize_sheet_name,
)


def _num_draft_row(no, lo, hi):
    lo, hi = float(lo), float(hi)
    dec = max(2, _decimals_of(lo), _decimals_of(hi))
    hi2 = round(hi + 0.9 * (10 ** -dec), dec + 2)
    length = len(str(int(max(abs(lo), abs(hi), 1)))) + dec + 1
    length = max(4, min(12, length))
    return {"row": no, "type": "num", "hi": hi2, "lo": lo, "length": length}


def rows_from_platform_items(items):
    """把平台计量检验项目转换为行规格草稿（仅内存，保存前需人工核对）。规则：
      - 最小/最大值都有数字且 最小<最大：num，lo=最小值，hi=最大值 + 0.9×10^-dec（按小数位向下取整后仍能取到最大值）；
      - 只有最小值：num，lo=最小值，hi=最小值×1.05（平台无上限，取高于下限 5% 的区间）；
      - 只有最大值：num，lo=最大值×0.95，hi=最大值 + 0.9×10^-dec；
      - 只有基准值：num，基准值 ±1%；
      - 都没有数字：na。
    小数位 dec = max(2, 上下限自身小数位)；位数 length = 整数位 + dec + 1（与主程序 gen_value 一致）。"""
    rows = []
    for i, it in enumerate(items or []):
        if not isinstance(it, dict):
            continue
        try:
            no = int(it.get("row") or 0)
        except (TypeError, ValueError):
            no = 0
        if no <= 0:
            no = i + 1
        lo = range_bound_number(it.get("min"))
        hi = range_bound_number(it.get("max"))
        base = range_bound_number(it.get("base"))
        if lo is not None and hi is not None and lo < hi:
            rows.append(_num_draft_row(no, lo, hi))
        elif lo is not None:
            dec = max(2, _decimals_of(lo))
            upper = round(lo * 1.05, dec)
            if upper <= lo:
                upper = round(lo + 10 ** -dec, dec)
            rows.append(_num_draft_row(no, lo, upper))
        elif hi is not None and hi > 0:
            dec = max(2, _decimals_of(hi))
            lower = round(hi * 0.95, dec)
            if lower >= hi:
                lower = round(hi - 10 ** -dec, dec)
            if 0 <= lower < hi:
                rows.append(_num_draft_row(no, lower, hi))
            else:
                rows.append({"row": no, "type": "na", "na": True})
        elif base is not None and base > 0:
            dec = max(2, _decimals_of(base))
            lower, upper = round(base * 0.99, dec), round(base * 1.01, dec)
            if lower < upper:
                rows.append(_num_draft_row(no, lower, upper))
            else:
                rows.append({"row": no, "type": "na", "na": True})
        else:
            rows.append({"row": no, "type": "na", "na": True})
    return rows


def effective_num_range(spec_row):
    """按主程序 gen_value 规则计算数值行实际可能生成的 [最小值, 最大值]；无法表示返回 None。
    gen_value：decimals = length - 整数位数 - 1（负数另留 1 位符号），值 = floor(raw*10^dec)/10^dec。"""
    try:
        lo, hi = float(spec_row.get("lo")), float(spec_row.get("hi"))
        ln = max(1, min(12, int(spec_row.get("length"))))
    except (TypeError, ValueError):
        return None
    if hi < lo:
        return None
    digits = len(str(abs(int(hi))))
    sign = 1 if (lo < 0 or hi < 0) else 0
    if digits + sign > ln:
        return None
    dec = max(0, ln - digits - 1 - sign)
    scale = 10 ** dec
    return math.floor(lo * scale) / scale, math.floor(hi * scale) / scale, dec


def row_range_check(spec_row, platform_item):
    """检测单行规格可能填写的数值是否落在平台该项上下限内。
    返回 {"ok": bool, "issues": [说明文字]}。
      - num：按 gen_value 实际可生成范围判断（下限不低于平台最小值、上限不超过平台最大值，允许 1e-9 误差）；
      - na：平台若有数值上下限则提示；const：固定值需为数字且在范围内。"""
    if not isinstance(spec_row, dict) or not isinstance(platform_item, dict):
        return {"ok": True, "issues": []}
    p_lo = range_bound_number(platform_item.get("min"))
    p_hi = range_bound_number(platform_item.get("max"))
    typ = spec_row.get("type")
    if typ == "na":
        # 平台检验结果下拉本身提供 NA 选项（原脚本对大量行也是选 NA），NA 行不按数值范围判错
        return {"ok": True, "issues": []}
    if typ == "const":
        try:
            v = float(str(spec_row.get("value")).strip())
        except (TypeError, ValueError):
            return {"ok": False, "issues": ["固定值不是数字，无法核对平台范围"]}
        issues = []
        if p_lo is not None and v < p_lo - 1e-9:
            issues.append(f"固定值 {fmt_num(v)} 低于平台最小值 {fmt_num(p_lo)}")
        if p_hi is not None and v > p_hi + 1e-9:
            issues.append(f"固定值 {fmt_num(v)} 超过平台最大值 {fmt_num(p_hi)}")
        return {"ok": not issues, "issues": issues}
    if typ == "num":
        if p_lo is None and p_hi is None:
            return {"ok": False, "issues": ["规格为数值行，但平台该项未设数值上下限（应为 NA）"]}
        eff = effective_num_range(spec_row)
        if eff is None:
            return {"ok": False, "issues": ["数值区间/位数无法表示（lo/hi/length 不合法）"]}
        eff_lo, eff_hi, _dec = eff
        issues = []
        if p_lo is not None and eff_lo < p_lo - 1e-9:
            issues.append(f"可能生成的最小值 {fmt_num(eff_lo)} 低于平台最小值 {fmt_num(p_lo)}")
        if p_hi is not None and eff_hi > p_hi + 1e-9:
            issues.append(f"可能生成的最大值 {fmt_num(eff_hi)} 超过平台最大值 {fmt_num(p_hi)}")
        if p_lo is not None and p_hi is not None and eff_lo > p_hi + 1e-9:
            issues.append("规格区间完全落在平台范围之外")
        return {"ok": not issues, "issues": issues}
    return {"ok": True, "issues": []}


def range_check_rows(spec_rows, platform_items):
    """逐行核对（按 row 号对应）：规格可能填写的数值是否在平台上下限内。
    返回 {"ok": bool, "issues": ["第 N 行：…"], "checked": n}。"""
    rows_by_no = {}
    for r in spec_rows or []:
        if isinstance(r, dict) and isinstance(r.get("row"), (int, float)):
            try:
                rows_by_no[int(r["row"])] = r
            except (TypeError, ValueError):
                continue
    issues, checked = [], 0
    for it in platform_items or []:
        if not isinstance(it, dict):
            continue
        try:
            no = int(it.get("row"))
        except (TypeError, ValueError):
            continue
        r = rows_by_no.get(no)
        if r is None:
            continue
        checked += 1
        for msg in row_range_check(r, it)["issues"]:
            issues.append(f"第 {no} 行：{msg}")
    return {"ok": not issues, "issues": issues, "checked": checked}


def revise_rows_by_diff(existing_rows, platform_items, fix_range=False):
    """按「行数差异」修订行规格（保留已配好的行，只补/删差异行）：
      - 平台有、规格没有的 row 号 → 用 rows_from_platform_items 的默认草稿补上；
      - 规格有、平台没有的 row 号 → 删除；
      - 两边都有的 row → 保留原规格对象（不动区间/位数/NA）。
    fix_range=True 时，对保留的行再做数值范围修订：数值行把越界的 lo/hi 收拢到平台上下限内，
    NA 行但平台有数值范围的改为平台草稿，固定值越界改为平台边界值。仍无法修正的用平台草稿兜底。
    返回 (new_rows, added_rows, removed_rows)：new_rows 按平台项目顺序排列；added/removed 为行号列表。"""
    draft = rows_from_platform_items(platform_items)
    by_row = {}
    for r in existing_rows or []:
        if isinstance(r, dict) and isinstance(r.get("row"), (int, float)):
            try:
                by_row[int(r["row"])] = r
            except (TypeError, ValueError):
                continue
    new_rows, added = [], []
    plat_rows = []
    for d in draft:
        try:
            no = int(d["row"])
        except (TypeError, ValueError):
            continue
        plat_rows.append(no)
        if no in by_row:
            new_rows.append(by_row[no])
        else:
            new_rows.append(d)
            added.append(no)
    plat_set = set(plat_rows)
    removed = sorted(no for no in by_row if no not in plat_set)
    if fix_range:
        items_by_no, draft_by_no = {}, {}
        for it in platform_items or []:
            if not isinstance(it, dict):
                continue
            try:
                items_by_no[int(it.get("row"))] = it
            except (TypeError, ValueError):
                pass
        for d in draft:
            try:
                draft_by_no[int(d["row"])] = d
            except (TypeError, ValueError):
                pass
        fixed_rows = []
        for r in new_rows:
            try:
                no = int(r.get("row"))
            except (TypeError, ValueError):
                fixed_rows.append(r)
                continue
            it = items_by_no.get(no)
            if it is None or row_range_check(r, it)["ok"]:
                fixed_rows.append(r)
                continue
            p_lo = range_bound_number(it.get("min"))
            p_hi = range_bound_number(it.get("max"))
            dft = draft_by_no.get(no)
            typ = r.get("type")
            if typ not in ("num", "const"):
                fixed_rows.append(dft if dft is not None else r)
                continue
            if typ == "const":
                try:
                    v = float(str(r.get("value")).strip())
                except (TypeError, ValueError):
                    fixed_rows.append(dft if dft is not None else r)
                    continue
                nr = dict(r)
                if p_lo is not None and v < p_lo:
                    v = p_lo
                if p_hi is not None and v > p_hi:
                    v = p_hi
                nr["value"] = fmt_num(v)
                fixed_rows.append(nr if row_range_check(nr, it)["ok"] or dft is None else dft)
                continue
            eff = effective_num_range(r)
            if eff is None:
                fixed_rows.append(dft if dft is not None else r)
                continue
            nr = dict(r)
            if p_lo is not None and eff[0] < p_lo - 1e-9:
                nr["lo"] = p_lo
            if p_hi is not None and eff[1] > p_hi + 1e-9:
                nr["hi"] = p_hi
            fixed_rows.append(nr if row_range_check(nr, it)["ok"] or dft is None else dft)
        new_rows = fixed_rows
    return new_rows, added, removed


def align_rows_to_platform(spec_rows, platform_items):
    """按运行时填表规则把行规格对齐到平台计量检验项目（与 runner 填表时「行数与规格不一致自动对齐」一致）：
      - 平台比规格多行：多出的行按 NA 行补填（运行时选 NA）；
      - 规格比平台多行：多出的行若都是 NA 行则删除（运行时忽略 NA 行）；
        若多出的行含测量值/固定值行，则不改动并标记「规格过期」（stale）。
    返回 {"ok": bool, "rows": [...], "added": [...], "removed": [...], "stale": [...]}；
    ok=False 表示规格过期，stale 为多出的测量值/固定值行号，rows 保持原样。"""
    draft = rows_from_platform_items(platform_items)
    by_row = {}
    for r in spec_rows or []:
        if isinstance(r, dict) and isinstance(r.get("row"), (int, float)):
            try:
                by_row[int(r["row"])] = r
            except (TypeError, ValueError):
                continue
    plat_rows = []
    for d in draft:
        try:
            no = int(d["row"])
        except (TypeError, ValueError):
            continue
        plat_rows.append(no)
    plat_set = set(plat_rows)
    added = sorted(no for no in plat_rows if no not in by_row)
    removed = sorted(no for no in by_row if no not in plat_set)
    stale = sorted(no for no in removed if (by_row.get(no) or {}).get("type") != "na")
    if stale:
        return {"ok": False, "rows": list(spec_rows or []), "added": [], "removed": [], "stale": stale}
    new_rows = []
    for no in plat_rows:
        if no in by_row:
            new_rows.append(by_row[no])
        else:
            new_rows.append({"row": no, "type": "na", "na": True})
    return {"ok": True, "rows": new_rows, "added": added, "removed": removed, "stale": []}









# 平台计量项目本地存档（锁/schema/TTL）已拆分到 midea_core.editor_archive，这里再导出保持旧引用兼容
from midea_core.editor_archive import (  # noqa: E402
    ITEMS_ARCHIVE_NAME, ITEMS_ARCHIVE_NOTE, ITEMS_ARCHIVE_SCHEMA_VERSION,
    ITEMS_CACHE_TTL_DAYS, items_archive_path_for, _items_archive_key,
    _read_archive_doc, items_archive_load, items_archive_entries,
    platform_payload_age_hours, platform_payload_has_full_cells,
    platform_payload_is_expired, platform_cache_status,
    items_archive_stale_keys, _ArchiveLock, items_archive_save,
    items_archive_save_many, clear_archive_read_cache,
)


def platform_payload_row_count(payload):
    """平台存档 payload 的计量检验项目行数；无效 payload 或未知返回 None。"""
    if not isinstance(payload, dict) or not payload.get("ok"):
        return None
    n = payload.get("count")
    if n is None:
        items = payload.get("items")
        if not isinstance(items, list):
            return None
        n = len(items)
    try:
        return int(n)
    except (TypeError, ValueError):
        return None


def row_count_check(spec_rows, payload):
    """规格行数 vs 平台计量检验项目数 核对（规格编辑器「与平台行数核对」提醒用）。
    返回 {"status": "ok"|"mismatch"|"unknown", "spec": int, "platform": int|None, "diff": int, "text": str}。"""
    spec_n = len(spec_rows or [])
    plat = platform_payload_row_count(payload)
    if plat is None:
        return {"status": "unknown", "spec": spec_n, "platform": None, "diff": 0,
                "text": f"尚无平台存档，暂时无法核对行数（当前规格 {spec_n} 行）"}
    diff = spec_n - plat
    if diff == 0:
        return {"status": "ok", "spec": spec_n, "platform": plat, "diff": 0,
                "text": f"行数与平台存档一致（{plat} 行）"}
    if diff > 0:
        hint = f"规格比平台多 {diff} 行：可点「行数核对 → 按 NA 对齐」删多余 NA 行；含测量/固定值行则为规格过期，需人工核对"
    else:
        hint = f"规格比平台少 {-diff} 行：可点「行数核对 → 按 NA 对齐」补 NA 行（运行时也会按 NA 补填），或点「生成行规格」按平台重建"
    return {"status": "mismatch", "spec": spec_n, "platform": plat, "diff": diff,
            "text": f"⚠ 行数与平台不一致：规格 {spec_n} 行 / 平台 {plat} 行（{hint}）"}


def _auto_row_length(lo, hi):
    """按上下限估算数值行位数（整数位 + max(2, 小数位) + 1，限制 4–12）。"""
    dec = max(2, _decimals_of(lo), _decimals_of(hi))
    need_int = len(str(abs(int(max(abs(lo), abs(hi), 1)))) )
    return max(4, min(12, need_int + dec + 1))


def parse_pasted_rows(text, existing_rows):
    """解析剪贴板文本为待追加的行规格列表（自动分配新行号），返回 (rows, skipped_lines)。
    支持三种来源：
      1) 行表格复制格式（7 列）：行号 / 类型 / 下限 / 上限 / 位数 / 固定值 / NA标记；
      2) Excel 两列或三列数值：下限 上限 [位数]（制表符或空白分隔）；
      3) 单格 NA / na。
    无法识别或校验不通过的行走 skipped_lines；新行号从现有最大行号 + 1 递增。"""
    try:
        max_no = max([int(r.get("row", 0)) for r in (existing_rows or [])
                      if isinstance(r, dict) and isinstance(r.get("row"), (int, float))], default=0)
    except (TypeError, ValueError):
        max_no = 0
    out = []
    skipped = 0
    for raw_line in str(text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = raw_line.strip()
        if not line:
            continue
        cells = [c.strip() for c in line.split("\t")]
        if len(cells) == 1:
            cells = [c for c in line.split() if c]
        if not cells:
            continue
        row = None
        row_no = max_no + 1
        if len(cells) >= 5 and re.fullmatch(r"\d+", cells[0]) and parse_type_label(cells[1]):
            t = parse_type_label(cells[1])
            if t == "na":
                row = {"row": row_no, "type": "na", "na": True}
            elif t == "const":
                val = cells[5] if len(cells) > 5 else ""
                if val and CONST_RE.match(val) and len(val) <= 12:
                    row = {"row": row_no, "type": "const", "value": val}
                    na_mark = cells[6] if len(cells) > 6 else ""
                    if na_mark in ("✓", "☑", "√", "是", "true", "True", "1"):
                        row["na"] = True
            elif t == "num":
                try:
                    lo = float(cells[2])
                    hi = float(cells[3])
                except ValueError:
                    lo = hi = None
                if lo is not None and math.isfinite(lo) and math.isfinite(hi) and lo < hi:
                    ln = _auto_row_length(lo, hi)
                    if len(cells) > 4 and re.fullmatch(r"\d+", cells[4] or ""):
                        ln = int(cells[4])
                    need_int = len(str(abs(int(hi))))
                    if 1 <= ln <= 12 and need_int <= ln:
                        row = {"row": row_no, "type": "num", "hi": hi, "lo": lo, "length": ln}
        elif len(cells) in (2, 3):
            try:
                lo = float(cells[0])
                hi = float(cells[1])
            except ValueError:
                lo = hi = None
            if lo is not None and math.isfinite(lo) and math.isfinite(hi) and lo < hi:
                ln = _auto_row_length(lo, hi)
                if len(cells) == 3 and re.fullmatch(r"\d+", cells[2] or ""):
                    ln = int(cells[2])
                need_int = len(str(abs(int(hi))))
                if 1 <= ln <= 12 and need_int <= ln:
                    row = {"row": row_no, "type": "num", "hi": hi, "lo": lo, "length": ln}
        elif len(cells) == 1 and cells[0].lower() == "na":
            row = {"row": row_no, "type": "na", "na": True}
        if row is None:
            skipped += 1
            continue
        out.append(row)
        max_no = row_no
    return out, skipped








































def _wrapped_label(parent, **kw):
    """自动换行标签：按控件实际宽度更新 wraplength，避免固定像素在高 DPI/窗口缩放时截断。
    仅用于以 fill="x" 随容器拉伸的标签（宽度由容器决定，不会反复收缩）。
    width=1 让标签的请求宽度固定为 1 个字符宽、不随 wraplength 变化：否则 wraplength 自适应会改变
    标签的请求宽度，反过来影响父容器（grid 加权分配）的宽度，形成「宽度变→改 wraplength→请求宽度变→
    重新分配→宽度又变」的循环，表现为列与列之间的分隔线来回抖动。"""
    initial = kw.get("wraplength")
    kw.setdefault("width", 1)
    lbl = tk.Label(parent, **kw)
    if initial:
        def _on_cfg(e, w=lbl):
            try:
                w.config(wraplength=max(120, e.width - 2))
            except Exception:
                pass
        lbl.bind("<Configure>", _on_cfg, add="+")
    return lbl


from editor_core_validate import (  # noqa: E402,F401
    classify_platform_orgs, config_orgs_missing_on_platform, make_org_info, make_set_obj,
    recompute_stats, serialize_config, strip_obsolete_fields, validate_config, validate_material,
    validate_org_fields, validate_set_fields,
)
from editor_core_config import (  # noqa: E402,F401
    CONFIG_HISTORY_BACKUPS, UI_STATE_FILE_NAME, _config_history_backups, _make_history_backup,
    _prune_config_history, default_config_path, load_ui_state, parse_window_geometry,
    read_config_file, save_config_to, save_ui_state, ui_state_path,
)
