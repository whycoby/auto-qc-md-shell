# -*- coding: utf-8 -*-
"""主程序与规格编辑器共用的常量与纯函数（不依赖 playwright / tkinter）。"""
from collections import OrderedDict

# 查询页「送货单状态」下拉：隐藏值 → 中文标签（平台下拉显示顺序为 关闭 / 取消 / 打开）
DELIVERY_STATUS_LABELS = OrderedDict([("OPEN", "打开"), ("CLOSED", "关闭"), ("CANCEL", "取消")])


def normalize_delivery_status(value):
    """把送货单状态规范为平台隐藏值 OPEN / CLOSED / CANCEL；接受中文标签（打开/关闭/取消）
    或英文值（不区分大小写）；空值按 OPEN。"""
    raw = str(value or "").strip()
    if not raw:
        return "OPEN"
    up = raw.upper()
    if up in DELIVERY_STATUS_LABELS:
        return up
    for code, label in DELIVERY_STATUS_LABELS.items():
        if raw == label:
            return code
    raise ValueError(f"未知的送货单状态: {value!r}（可选: 打开 / 关闭 / 取消，或 OPEN / CLOSED / CANCEL）")
