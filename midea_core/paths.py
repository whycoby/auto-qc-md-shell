# -*- coding: utf-8 -*-
"""运行目录与数据文件路径（打包态/源码态统一在此计算，其它模块只引用这里）。"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path


def _writable(d):
    """目录是否可写（冻结态用来决定数据目录是否退回 LOCALAPPDATA）。"""
    try:
        d.mkdir(parents=True, exist_ok=True)
        t = d / ".write_test"
        t.write_text("", encoding="utf-8")
        t.unlink()
        return True
    except OSError:
        return False


FROZEN = bool(getattr(sys, "frozen", False))

# 程序所在目录：打包态 = exe 同目录；源码态 = 项目目录（midea_core 的上一级）
APP_DIR = Path(sys.executable).resolve().parent if FROZEN else Path(__file__).resolve().parent.parent
_SCRIPT_DIR = APP_DIR   # 兼容旧版命名：主脚本所在目录

if FROZEN:
    # 打包后的 exe：数据（.chrome-bot 登录态、ledger.csv）放 exe 同目录；目录不可写时退到 LOCALAPPDATA
    DATA_DIR = APP_DIR if _writable(APP_DIR) else Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "MideaInspection"
    ROOT = DATA_DIR
    PROFILE_DIR = DATA_DIR / ".chrome-bot"
    LEDGER = DATA_DIR / "ledger.csv"
else:
    # 源码方式运行：规格表放在项目同目录优先，同目录没有时回退到上一级（兼容历史开发布局）
    ROOT = APP_DIR if (APP_DIR / "material_specs.json").exists() else APP_DIR.parent
    PROFILE_DIR = ROOT / ".chrome-bot"
    LEDGER = APP_DIR / "ledger.csv"

SPEC_FILE_NAME = "material_specs.json"
LAUNCHER_DIR_ENV = "MIDEA_LAUNCHER_DIR"


def _copy_spec_file(src, dst):
    """把 src 原子复制到 dst；dst 已存在则视为成功，不覆盖。失败返回 False（不抛异常）。"""
    tmp_path = None
    try:
        if dst.is_file():
            return True
        fd, tmp_name = tempfile.mkstemp(prefix=".material_specs_", suffix=".tmp", dir=str(dst.parent))
        tmp_path = tmp_name
        with os.fdopen(fd, "wb") as fout:
            with open(src, "rb") as fin:
                shutil.copyfileobj(fin, fout)
            fout.flush()
            os.fsync(fout.fileno())
        if dst.is_file():
            return True
        os.replace(tmp_name, dst)
        tmp_path = None
        return dst.is_file()
    except OSError:
        return dst.is_file()
    finally:
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def resolve_spec_path(app_dir=None, launcher_dir=None, frozen=None):
    """统一计算 material_specs.json 路径（主程序、编辑器、打包态/源码态共用这一处规则）。

    - 源码态：项目同目录 material_specs.json 优先，缺失时兼容退回上级目录；
    - 单文件版（冻结态）：启动器通过 MIDEA_LAUNCHER_DIR 传入外层 exe 所在目录。
      外部 material_specs.json 已存在就直接用；不存在时把程序目录里的规格表
      （旧版本地修改版或内置默认版）原子复制到外层目录；外层目录不可写或复制
      失败则回退使用程序目录里的规格表。
    app_dir / launcher_dir / frozen 仅用于测试注入，正常运行无需传参。
    """
    base = Path(app_dir).resolve() if app_dir is not None else APP_DIR
    is_frozen = FROZEN if frozen is None else bool(frozen)

    if not is_frozen:
        local = base / SPEC_FILE_NAME
        if local.is_file():
            return local
        parent = base.parent / SPEC_FILE_NAME
        return parent if parent.is_file() else local

    if launcher_dir is None:
        launcher_dir = os.environ.get(LAUNCHER_DIR_ENV, "")
    raw = str(launcher_dir or "").strip()
    local = base / SPEC_FILE_NAME
    if not raw:
        return local

    try:
        outer = Path(raw).expanduser().resolve()
    except (OSError, RuntimeError):
        outer = Path(raw).expanduser()
    external = outer / SPEC_FILE_NAME
    if external.is_file():
        return external
    if local.is_file() and _copy_spec_file(local, external):
        return external
    return local


SPEC_PATH = resolve_spec_path()
# 凭据文件、启动器脚本路径
CREDENTIALS_PATH = APP_DIR / "credentials.json"
CODE_PATH = APP_DIR / "midea_inspection.py"
# 运行日志目录（可用 MIDEA_LOG_DIR 覆盖；单文件释放目录下默认 logs/，不进入 payload、升级不覆盖）
LOG_DIR = Path(os.environ.get("MIDEA_LOG_DIR") or (ROOT / "logs"))

# 让同目录的 gsc_common / spec_editor / picker_test_hooks 可被直接 import
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))
