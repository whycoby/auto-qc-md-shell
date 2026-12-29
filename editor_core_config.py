# -*- coding: utf-8 -*-
"""规格编辑器核心：配置读写与本机 UI 偏好（从 editor_core.py 按职责拆出）。"""
import json
import os
import re
import shutil
import tempfile
from datetime import datetime
from pathlib import Path

from editor_core import ConfigError, _paths, _ui_common
from editor_core_validate import (
    recompute_stats, serialize_config, strip_obsolete_fields, validate_config,
)


def read_config_file(path):
    """读取并校验配置；失败抛 ConfigError / OSError / ValueError。"""
    raw = Path(path).read_text(encoding="utf-8-sig")
    data = json.loads(raw)
    strip_obsolete_fields(data)
    errs = validate_config(data)
    if errs:
        raise ConfigError(errs)
    return data


CONFIG_HISTORY_BACKUPS = 2


def _config_history_backups(path):
    """已有带时间戳的历史备份文件（按时间从旧到新）。"""
    path = Path(path)
    return sorted(path.parent.glob(path.name + ".bak-*"))


def _prune_config_history(path, keep=CONFIG_HISTORY_BACKUPS):
    """只保留最近 keep 份带时间戳的历史备份，删除更早的。返回删除数量。"""
    removed = 0
    olds = _config_history_backups(path)
    for old in (olds[:-keep] if keep > 0 else olds):
        try:
            old.unlink()
            removed += 1
        except OSError:
            pass
    return removed


def _make_history_backup(path):
    """把当前 material_specs.json.bak 另存为带时间戳的历史备份，并清理超出保留份数的更早备份。"""
    path = Path(path)
    bak = path.with_name(path.name + ".bak")
    if not bak.is_file():
        return None
    base = f"{path.name}.bak-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    hist = path.with_name(base)
    n = 2
    while hist.exists():
        hist = path.with_name(f"{base}-{n}")
        n += 1
    shutil.copy2(bak, hist)
    _prune_config_history(path)
    return hist


def save_config_to(data, path):
    """校验 → 重算 stats → 备份旧文件 → 原子替换写入新配置。
    备份策略：上一版始终覆盖保存为 <文件名>.bak；更早的 .bak 轮转为带时间戳的
    <文件名>.bak-YYYYMMDD-HHMMSS（最多保留 CONFIG_HISTORY_BACKUPS 份）。
    返回 {"bytes": 写入字节数, "backup": 备份路径或 None, "history": 历史备份路径或 None}。"""
    strip_obsolete_fields(data)
    errs = validate_config(data)
    if errs:
        raise ConfigError(errs)
    for s in data["sets"].values():
        recompute_stats(s)
    text = serialize_config(data)
    payload = text.encode("utf-8")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    backup = None
    history = None
    if path.exists():
        try:
            history = _make_history_backup(path)
        except OSError:
            history = None
        backup = path.with_name(path.name + ".bak")
        shutil.copy2(path, backup)
    fd, tmp_name = tempfile.mkstemp(prefix=".spec_editor_", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
    except OSError:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return {"bytes": len(payload), "backup": backup, "history": history}


def default_config_path():
    """默认配置路径：统一复用 midea_core.paths.resolve_spec_path() 的规则
    （源码态=项目同目录；单文件版=单文件 exe 同目录外置规格表）。"""
    return _paths.resolve_spec_path()


UI_STATE_FILE_NAME = "ui_state.json"


def ui_state_path():
    """本机 UI 偏好文件：默认 %LOCALAPPDATA%\\MideaSpecEditor\\ui_state.json；
    环境变量 SPEC_EDITOR_UI_STATE 可覆盖（测试用）。与配置文件目录无关，不随文件夹拷贝。"""
    env = (os.environ.get("SPEC_EDITOR_UI_STATE") or "").strip()
    if env:
        return Path(env).expanduser()
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "MideaSpecEditor"
    return base / UI_STATE_FILE_NAME


def load_ui_state():
    """读取本机 UI 偏好；文件不存在或损坏返回 {}。"""
    try:
        p = ui_state_path()
        if not p.is_file():
            return {}
        data = json.loads(p.read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_ui_state(state):
    """保存本机 UI 偏好（先写临时文件再原子替换）；失败静默返回 False（不影响主流程）。"""
    try:
        p = ui_state_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(state, ensure_ascii=False, indent=1) + "\n"
        _ui_common.atomic_write_text(p, text, prefix="ui_state_")
        return True
    except Exception:
        return False


def parse_window_geometry(raw):
    """解析 Tk 窗口几何串 "WxH±X±Y"，返回 (w, h, x, y)；无法解析返回 None。
    兼容多显示器/负坐标被 Tk 写成 "+-8" 或 "--8" 的情况（不能直接 int(整个 token)）。"""
    m = re.fullmatch(r"(\d+)x(\d+)([+-])(-?\d+)([+-])(-?\d+)", str(raw or "").strip())
    if not m:
        return None

    def _coord(sign, num):
        val = abs(int(num))
        return -val if (sign == "-" or num.startswith("-")) else val

    return int(m.group(1)), int(m.group(2)), _coord(m.group(3), m.group(4)), _coord(m.group(5), m.group(6))
