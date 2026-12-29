# -*- coding: utf-8 -*-
"""规格编辑器对话框模块：新增/编辑物料、库存组织管理、脚本集管理、平台组织拉取等弹窗。
从原单文件 spec_editor.py 拆分而来；按类拆分为 editor_dialogs_base / material / org / set 四个模块，
本文件保留统一导出（from editor_dialogs import X 旧用法不变）。
对外仍由 spec_editor.py 统一导出。"""
from editor_core import (
    AMBER, BG, BLUE, BLUE_HOVER,
    BORDER, BTN_HOVER_BG, CARD, CARD_ALT,
    CODE_RE, DANGER, DELIVERY_STATUS_LABELS, GREEN,
    HINT, INK, LINE, MODES,
    MODE_LABELS, MUTED, ORG_CODE_RE, ORG_DEFAULT_SKIP,
    ORG_PULL_SKIP_REASON, RED_BG, SET_DEFAULT_SOURCE, SET_NAME_MAX,
    SOFT_BG, TEXT2, WHITE, _apply_window_icon,
    _wrapped_label, classify_platform_orgs, config_orgs_missing_on_platform, make_org_info,
    make_set_obj, validate_org_fields, validate_set_fields,
)
from editor_batch import (
    BackgroundJob, fetch_platform_orgs_via_inspection, resolve_inspection_command,
)
from editor_dialogs_base import (
    BaseDialog, _dialog_buttons, _form_entry, _form_label, _ghost_btn, _measure_px, _primary_btn,
    _wrap_text_px,
)
from editor_dialogs_material import AddMaterialDialog
from editor_dialogs_org import (
    OpenInspectionOrgDialog, OrgEditDialog, OrgManagerDialog, PlatformOrgDialog,
)
from editor_dialogs_set import SetEditDialog, SetManagerDialog

__all__ = [
    "_form_label",
    "_form_entry",
    "_dialog_buttons",
    "BaseDialog",
    "_primary_btn",
    "_ghost_btn",
    "_measure_px",
    "_wrap_text_px",
    "AddMaterialDialog",
    "OrgEditDialog",
    "PlatformOrgDialog",
    "OrgManagerDialog",
    "OpenInspectionOrgDialog",
    "SetEditDialog",
    "SetManagerDialog",
]
