# -*- coding: utf-8 -*-
"""一键自检入口（不联网、不打开浏览器、不改真实配置）：
    python selftest.py

测试组已拆分到 selftest_parts/ 各子模块（<600 行/模块），本文件只负责收集与汇总：
  - 编辑器纯逻辑 / 草稿规则 / 校验 / 保存备份
  - 平台项目存档、本机 UI 偏好、主程序、审查修复回归、模块化架构、提速优化
  - 创建日期校验修复、平台账号输入、平台项目导出 Excel
  - 本轮新增：复制粘贴/撤销重做/批量导出/存档治理/单实例/日志诊断/凭据脱敏
  - 真实 Tk UI 冒烟（带 Tk 的 Python 下自动执行；无 Tk 自动跳过）

退出码 0 = 全部通过；1 = 有失败。
"""
import shutil
import sys
import traceback
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(errors="replace")
    except Exception:
        pass

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from selftest_parts.common import TMP, RESULTS, check  # noqa: E402
from selftest_parts import (  # noqa: E402
    group_editor_core, group_editor_storage, group_inspection, group_review,
    group_architecture, group_regressions, group_platform_export, group_v11,
    group_v12, group_v13, group_v14, group_v15, group_v16, group_v17, group_v18, group_v19, group_v20, group_v21,
    group_ui_smoke,
)


def run():
    groups = [
        ("纯逻辑", group_editor_core.test_pure_logic),
        ("草稿规则", group_editor_core.test_draft_rules),
        ("校验", group_editor_core.test_validation),
        ("保存与备份", group_editor_core.test_save_backup),
        ("平台项目存档与锁", group_editor_storage.test_archive),
        ("本机 UI 偏好", group_editor_storage.test_ui_state),
        ("主程序", group_inspection.test_inspection),
        ("审查修复回归", group_review.test_review_fixes),
        ("模块化架构", group_architecture.test_architecture),
        ("提速优化", group_architecture.test_speed_optimizations),
        ("创建日期校验修复", group_regressions.test_date_filter_fix),
        ("筛选条件增量更新", group_regressions.test_incremental_filter_update),
        ("组织内物料无数据继续下一个", group_regressions.test_material_skip_continue),
        ("提交后跳HS检验管理", group_regressions.test_hs_redirect_after_submit),
        ("平台账号输入", group_regressions.test_platform_account),
        ("平台项目导出Excel", group_platform_export.test_platform_export),
        ("本轮优化（粘贴/撤销/批量导出/治理）", group_v11.test_v11_clipboard_undo_paste),
        ("本轮优化（批量导出与真实加载）", group_v11.test_v11_batch_export_and_excel_real),
        ("本轮优化（存档治理）", group_v11.test_v11_archive_governance),
        ("多组织拉取回退", group_v11.test_v11_multi_org_fallback),
        ("并行批量拉取基础", group_v11.test_v11_parallel_batch_helpers),
        ("并行批次管理器", group_v11.test_v11_parallel_batch_worker_manager),
        ("并行填表与登录提速", group_v12.test_v12_parallel_tabs_and_session),
        ("并行填表协调与线程池", group_v12.test_v12_parallel_coordinator_and_pool),
        ("启动界面并行选择与编辑器上限", group_v12.test_v12_picker_editor_and_v12_logging),
        ("拉取性能与批量存档优化", group_v13.test_v13_pull_perf_and_code_quality),
        ("并行拉取动态分担任务", group_v14.test_v14_dynamic_work_stealing),
        ("挂机轮数上限与标签页故障隔离", group_v15.test_v15_loop_rounds_and_worker_resilience),
        ("C方案审查改造回归", group_v16.test_v16_review_c_fixes),
        ("页面自检/失败重跑/进度面板/台账/更新检查", group_v17.test_v17_all),
        ("逻辑优化（失败跳过/自动重填/续页/多机防重/挂机等待）", group_v18.test_v18_all),
        ("筛选与填表提效（跳过再查/JS直填/合并批/回读校验）", group_v19.test_v19_all),
        ("规格编辑器与平台行数核对提醒", group_v20.test_v20_all),
        ("运行日志窗口（汇总/导出/窗口保留）", group_v21.test_v21_all),
        ("真实Excel/WPS打开校验", group_v11.test_v11_real_excel_com_open),
        ("本轮优化（单实例/日志/诊断/脱敏）", group_v11.test_v11_single_instance_logging_diagnostics),
        ("UI 冒烟（剪贴板/编辑框）", group_ui_smoke.test_ui_clipboard_smoke),
        ("UI 冒烟（规格编辑器）", group_ui_smoke.test_ui_editor_smoke),
        ("UI 冒烟（启动界面/对话框）", group_ui_smoke.test_ui_picker_and_dialogs_smoke),
    ]
    for title, fn in groups:
        n0 = len(RESULTS)
        try:
            fn()
        except Exception as exc:
            traceback.print_exc()
            check(f"{title} 未抛异常", False, f"{type(exc).__name__}: {exc}")
        bad = sum(1 for ok, _, _ in RESULTS[n0:] if not ok)
        print(f"[{title}] {len(RESULTS) - n0 - bad}/{len(RESULTS) - n0} 通过")
    failed = [(n, d) for ok, n, d in RESULTS if not ok]
    total = len(RESULTS)
    print("-" * 50)
    print(f"合计 {total - len(failed)}/{total} 通过")
    if failed:
        print("失败项：")
        for n, d in failed:
            print(f"  - {n} {d}")
    try:
        shutil.rmtree(TMP, ignore_errors=True)
    except Exception:
        pass
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(run())