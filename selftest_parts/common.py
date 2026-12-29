# -*- coding: utf-8 -*-
"""自检公共环境：临时目录、依赖桩、被测模块导入与断言收集。"""
import inspect
import io
import json
import os
import re
import shutil
import struct
import sys
import tempfile
import time
import traceback
import types
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

TMP = Path(tempfile.mkdtemp(prefix="midea_selftest_"))
os.environ["SPEC_EDITOR_UI_STATE"] = str(TMP / "ui_state.json")
os.environ.setdefault("MIDEA_LOG_DIR", str(TMP / "logs"))

# midea_inspection 顶部 from playwright.sync_api import sync_playwright；自检不需要浏览器，缺失时用空桩
try:
    import playwright.sync_api  # noqa: F401
except Exception:
    _pw = types.ModuleType("playwright")
    _sa = types.ModuleType("playwright.sync_api")
    _sa.sync_playwright = lambda *a, **k: None
    sys.modules.setdefault("playwright", _pw)
    sys.modules["playwright.sync_api"] = _sa

import spec_editor as se   # noqa: E402
import midea_inspection as mi   # noqa: E402
from midea_core import cli as mi_cli, console as mi_console, credentials as mi_credentials  # noqa: E402
from midea_core import history as mi_history, ledger as mi_ledger, runner as mi_runner  # noqa: E402

RESULTS = []


def check(name, cond, detail=""):
    ok = bool(cond)
    RESULTS.append((ok, name, detail))
    if not ok:
        print(f"  FAIL {name} {detail}")


def raises(fn, exc_types):
    try:
        fn()
    except exc_types:
        return True
    except Exception:
        return False
    return False


def _mini_cfg(code="123456"):
    return {"version": 2, "orgs": {"INV_X01": {"name": "测试组织", "set": "A"}},
            "sets": {"A": {"source": "s.xlsx", "materials": {
                code: {"mode": "fill", "rows": [{"row": 1, "type": "num", "hi": 10.0, "lo": 9.0, "length": 4}]}}}}}
