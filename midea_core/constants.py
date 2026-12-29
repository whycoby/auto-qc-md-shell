# -*- coding: utf-8 -*-
"""跨模块共享的业务常量（页面地址、路由、模式选项与挂机参数）。"""
from __future__ import annotations

QUERY_URL = "https://gsc.midea.com/gn/gsc.html#/purchaseDistribution/deliveryOrderQuery"
FORM_HASH = "#/qualityManagement/ShipmentInspection"
QUERY_HASH = "#/purchaseDistribution/deliveryOrderQuery"
LOGIN_URL = "https://gsc.midea.com/gn/#/gn/login"
WORKBENCH_URL = "https://gsc.midea.com/gn/gsc.html#/gsc"
CDP_PORT = 9222   # Chrome 远程调试端口（ensure_chrome / connect / 提示文案统一引用）

MENU_TARGET = "送货单打印及质检录入"
INSPECTOR = "张三"

MAX_ORDERS_CHOICES = ((1, "1 单"), (3, "3 单"), (5, "5 单"), (0, "连续（直到无待处理单据）"))
LOOP_IDLE_INTERVAL = 30.0   # 挂机模式一轮没有处理单据或出现异常后的默认等待秒数（可用 --loop-interval 调整，最小 1 秒）
LOOP_INTERVAL_MIN = 1.0

# 并行标签页（主程序填表与编辑器批量拉取共用口径）
PARALLEL_TABS_MIN = 1
PARALLEL_TABS_MAX = 10
PARALLEL_TABS_DEFAULT = 1


def clamp_parallel_tabs(value, default=PARALLEL_TABS_DEFAULT):
    """把并行标签页数规范到 1..10；非法值回落到 default 并再夹紧。"""
    try:
        n = int(value)
    except (TypeError, ValueError):
        try:
            n = int(default)
        except (TypeError, ValueError):
            n = PARALLEL_TABS_DEFAULT
    return max(PARALLEL_TABS_MIN, min(PARALLEL_TABS_MAX, n))
