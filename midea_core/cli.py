# -*- coding: utf-8 -*-
"""命令行入口、参数解析、只读维护命令（--dump-orgs/--open-inspection/--dump-items）与主流程编排。"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import threading
import time
from datetime import datetime
from pathlib import Path


from gsc_common import DELIVERY_STATUS_LABELS, normalize_delivery_status

def _sync_playwright():
    """延迟导入 playwright（约 180ms）：只在真正需要浏览器时才导入，避免拖慢启动界面。"""
    from playwright.sync_api import sync_playwright
    return sync_playwright


from . import console, credentials, paths
from .browser import connect
from .config import CONFIG_LOAD_ERRORS, load_config, org_display, parse_org_list
from .console import (_console_process_count, _has_console, _open_log_console,
                      log, report_fatal_error, set_console_visible)
from .constants import LOOP_IDLE_INTERVAL, LOOP_INTERVAL_MIN, QUERY_URL, clamp_parallel_tabs
from .credentials import credentials_help_text, encrypt_credentials_file
from .picker import _TK_IMPORT_ERROR, pick_launch, pick_orgs, tk
from .platform_items import dump_platform_items, open_inspection_page, run_with_org_fallback
from .query import QueryCapture, fetch_platform_orgs
from .runner import (fill_only, _collect_orgs_arg, _log_run_targets,
                     _normalize_run_mode, _resolve_targets, _run_loop, _run_org_batch)
from .session import coordinated_prepare_session, prepare_session

GSC_USER = credentials.GSC_USER
GSC_PASS = credentials.GSC_PASS
PROFILE_DIR = paths.PROFILE_DIR
LEDGER = paths.LEDGER
SPEC_PATH = paths.SPEC_PATH
CODE_PATH = paths.CODE_PATH
CREDENTIALS_PATH = paths.CREDENTIALS_PATH

USAGE_TEXT = """\
美的送货检验自动填表（替代按键精灵 .Q）

用法（双击 midea_inspection.exe 直接弹出图形启动界面，可选运行模式/数量/组织；下面为 cmd 命令行用法，参数可组合）:
  midea_inspection.exe                                双击（无参数）：弹出启动界面选运行模式、数量与组织
  midea_inspection.exe --gui                          同上（在已有 cmd 中打开启动界面）
  midea_inspection.exe --pick-org --dry-run --max 1    弹出勾选窗口选本次运行的组织（可单选/多选，显示平台中文名），干跑不提交
  midea_inspection.exe --pick-org --max 1              勾选组织后逐组织处理（每组织 1 单，正式提交）
  midea_inspection.exe --org INV_X07,INV_X08 --max 1   命令行直接指定多个组织
  midea_inspection.exe --org INV_X01 --max 1 --dry-run 单组织干跑：只填表不提交（先核对）
  midea_inspection.exe --org INV_X01 --max 0           连续处理直到没有待处理单据
  midea_inspection.exe --org INV_X01 --max 0 --loop    挂机模式：持续循环运行，直到按 Ctrl+C 或关闭窗口停止
  midea_inspection.exe --org INV_X01 --parallel-tabs 3 并行标签页：同 Chrome 开 3 个专用标签页并行处理不同物料/组织
  midea_inspection.exe --org INV_X07 --fill-only 99000000000007
                                                        调试: 按该组织脚本集填此物料检验表(不提交)
  midea_inspection.exe --org INV_X07 --open-inspection 99000000000001
                                                        只打开该物料检验表页面（不填值、不提交；优先历史记录）
  midea_inspection.exe --org INV_X01 --open-inspection 99000000000005 --open-status 关闭
                                                        查询页定位时把送货单状态设为 关闭（可选 打开/关闭/取消）

库存组织与脚本集对照（初始配置；实际以 material_specs.json 的 orgs 为准，可在 spec_editor 修改/新建组织与脚本集）:
  INV_X01 / INV_X02  → 制冷  （美的制冷、美的开利）
  INV_X03 / INV_X04  → 暖通  （美的暖通、合肥暖通）
  INV_X05 / INV_X06  → 希克斯（希克斯、合肥希克斯）
  INV_X07 / INV_X08  → 华凌  （华凌芜湖）
  初始配置中 INV_X09 / INV_X10 → 业务确认不执行；其余未列出组织按配置不执行

参数:
  --org       库存组织，默认 INV_X01；多个用逗号分隔（如 INV_X07,INV_X08）或重复 --org；
              标记不执行/未列出的组织会提示并跳过
  --pick-org  运行时弹出本机勾选窗口（随 exe 自带的 tkinter，不建服务器、不联网），
              每个组织显示编码与平台中文名，勾选框可单选/多选；点「开始运行」才继续，
              点「取消」/关闭窗口不执行任何组织；给出后忽略 --org
  --gui       弹出图形启动界面（双击 exe 的等效方式）：可选运行模式（干跑/正式/调试填表；
              正式模式可勾选「挂机模式」持续循环运行）、每个组织处理数量、并行标签页数量与库存组织；
              给出后忽略 --org/--dry-run/--max/--fill-only/--loop/--parallel-tabs
  --cli       强制按命令行方式运行（打包后的 exe 在带未知参数/误拖文件时默认仍进图形界面，
              加 --cli 则严格解析命令行参数）
  --max       每个组织最多处理多少单（挂机模式下为每轮上限；0=每个组织直到没有待处理单据），默认 1
  --loop      挂机模式（仅正式提交可用，干跑/调试填表会忽略）：一轮结束后自动开始下一轮；
              本轮没有处理任何单据或出现异常时等待 --loop-interval 秒后重试，一直循环，
              直到在日志窗口按 Ctrl+C 手动停止或直接关闭窗口/关闭软件
  --loop-interval SEC  挂机模式无单/异常后的等待秒数，默认 30（最小 1）
  --parallel-tabs N    并行标签页数量，默认 1（串行）；最多 10。大于 1 时在同一个 Chrome 里
              开 N 个专用标签页并行处理（按组织/物料共享认领任务，避免重复提交；每个组织
              --max 总量仍由所有标签页合计；调试填表 --fill-only 固定 1 个）
  --dry-run   只填表，不点提交（不改变平台数据，每组织固定按 1 单执行）
  --fill-only 指定物料编码，用所选出组织的脚本集直接进检验表填值调试（不提交；只能 1 个组织；
              无未维护行时改用已维护行参数打开空白检验表，仅校验填表）
  --username  GSC 登录账号（默认取环境变量 MIDEA_GSC_USER 或同目录 credentials.json）
  --password  GSC 登录密码（默认取环境变量 MIDEA_GSC_PASS 或同目录 credentials.json）
  --dump-orgs FILE  只读取平台「库存组织」下拉的全部组织并写入 JSON 文件（- 输出到控制台），
              不查询、不填表；供规格编辑器「拉取平台组织」调用
  --open-inspection ITEM  只打开该物料的检验表页面（仅打开，不填值、不提交；只能 1 个 --org）：
              优先用 Chrome 历史记录里同组织同物料最近一次的检验表链接直接打开；
              历史没有则进入查询页按所选组织、所选送货单状态、物料编码筛选定位并打开；
              供规格编辑器「打开检验表」调用（库存组织可为任意编码，不限配置）
  --open-status STATUS  与 --open-inspection 配合：查询页定位时恢复的「送货单状态」，
              默认 OPEN（打开），可选 CLOSED（关闭）/ CANCEL（取消），或直接写 打开/关闭/取消；
              选 打开 时若查不到该物料的数据会自动改用 关闭 再查一次，两次都无结果才报失败；
              历史记录里的链接不区分送货单状态（有历史仍优先用历史）
  --open-result FILE  与 --open-inspection 配合：把打开结果（是否成功、方式、URL、送货单等）
              写入 JSON 文件（- 输出到控制台）；供规格编辑器读取结果与错误原因

数据位置:
  登录态: %PROFILE%
  台账:   %LEDGER%
  规格表: %SPEC%
  脚本:   %CODE%
          （入口 + 旧接口兼容层；核心业务逻辑在同目录 midea_core 文件夹内按模块拆分：
            paths/constants/console/credentials/config/browser/dialogs/query/history/
            form/platform_items/session/ledger/runner/picker/cli/bootstrap，
            midea_inspection.exe 只是运行时引导；改完脚本直接重跑 exe 即生效，无需重新打包）
  启动时先检测当前 Chrome 标签页：已在 GSC 查询页/检验表页/工作台则直接复用，不再每次打开登录页；
  仅在登录页/统一认证页时从当前步骤继续登录，其它页面才打开登录地址并用配置的账号登录。
  随后进入 物流配送 → 送货单打印及质检录入 模块开始筛选填表。
  账号可用 --username / --password 或环境变量 MIDEA_GSC_USER / MIDEA_GSC_PASS 覆盖；
  未指定时读取同目录 credentials.json（{"username": "...", "password": "..."}），
  源码中不再保存明文账号密码。
  勾选窗口为 exe 自带的本机图形窗口（tkinter），不建服务器、不联网，不同电脑通用。

物料规格维护（主程序启动界面右上角「编辑规格表」进入，无需另开程序）:
  点击启动界面右上角「编辑规格表」，在同一个程序内打开图形化物料检验规格编辑器：
  选择库存组织 → 搜索/筛选物料 → 新增/删除物料或双击行规格单元格修改数值范围，
  保存时统一校验并重算统计，更新 material_specs.json（旧版自动备份 .bak）；
  主程序下次运行即使用新规格，无需重打 exe。
"""


CLI_OPTION_NAMES = (
    "--org", "--pick-org", "--gui", "--cli", "--max", "--loop", "--loop-interval",
    "--loop-rounds", "--parallel-tabs", "--dry-run", "--fill-only", "--multi-page",
    "--username", "--password", "--password-stdin", "--dump-orgs", "--open-inspection", "--open-result",
    "--open-status", "--dump-items", "--items-result", "--dump-items-batch", "--batch-result",
    "--batch-cancel", "--batch-queue", "--batch-claim-dir", "--encrypt-credentials",
    "--doctor", "--doctor-item", "--doctor-result", "--retry-failed", "--clear-failed",
)


def _argv_requests_cli(argv):
    """命令行里是否显式给出了参数（打包后的 exe 只有误拖文件等未知参数时仍应进图形启动界面）。"""
    for a in argv:
        if a in CLI_OPTION_NAMES or a in ("--help", "-h"):
            return True
        if a.startswith("--"):
            name = a.split("=", 1)[0]
            if name in CLI_OPTION_NAMES:
                return True
    return False


def _default_org_code():
    """默认组织：规格表第一个可执行组织（配置不可用时返回空串）。"""
    try:
        from .config import picker_catalog
        cfg = load_config()
        _groups, allowed, _skipped, _n = picker_catalog(cfg)
        if allowed:
            return allowed[0]
    except Exception:
        pass
    return ""


def _org_codes_from_args(args):
    """把 --org（逗号分隔 / 重复给出）规范成去重后的 INV_ 编码列表；默认取规格表第一个可执行组织。"""
    org_list = []
    for val in (args.org or [_default_org_code()]):
        for org in parse_org_list(val):
            code = ("INV_" + org[4:]) if org.upper().startswith("INV_") else ("INV_" + org)
            code = code.upper()
            if code and code not in org_list:
                org_list.append(code)
    return org_list


def _emit_json_result(payload, prefix, out_file, what):
    """--*-result 结果输出：out_file == "-" 打印到控制台（带 prefix）；其它路径写 UTF-8 JSON 文件。
    写文件失败记日志并返回 False。"""
    if out_file == "-":
        print(prefix + json.dumps(payload, ensure_ascii=False), flush=True)
        return True
    if not out_file:
        return True
    out = Path(out_file).expanduser()
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        return True
    except (OSError, TypeError, ValueError) as exc:
        log(f"写入{what}失败 {out}: {exc}")
        return False


def _run_dump_orgs(args):
    """--dump-orgs：只读取平台库存组织下拉并输出 JSON（不查询、不填表）。"""
    try:
        with _sync_playwright()() as pw:
            b, ctx, page = connect(pw)
            prepare_session(page, args.username, args.password)
            orgs = fetch_platform_orgs(page)
    except Exception as exc:
        console.record_error("读取平台库存组织失败", exc)
        log(f"读取平台库存组织失败: {type(exc).__name__}: {exc}")
        sys.exit(1)
    payload = {
        "fetched_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "count": len(orgs),
        "orgs": orgs,
    }
    if not _emit_json_result(payload, "MIDEA_ORGS_JSON:", args.dump_orgs, "库存组织结果"):
        sys.exit(1)
    if args.dump_orgs != "-":
        log(f"已读取平台库存组织 {len(orgs)} 个 → {Path(args.dump_orgs).expanduser()}")


def _run_open_inspection(args):
    """--open-inspection：只打开某物料检验表页面（不填表、不提交、不写台账）。"""
    item_code = args.open_inspection.strip()
    org_list = _org_codes_from_args(args)
    status_error = ""
    try:
        status_code = normalize_delivery_status(args.open_status)
    except ValueError as exc:
        status_code = "OPEN"
        status_error = str(exc)
    result = {
        "ok": False, "method": "", "org": "", "item": item_code, "url": "",
        "deliveryNumber": "", "qmsNumber": "",
        "deliveryStatus": status_code, "deliveryStatusLabel": DELIVERY_STATUS_LABELS[status_code],
        "error": status_error,
    }
    if status_error:
        log(status_error)
    elif len(org_list) != 1:
        result["error"] = f"--open-inspection 只能指定 1 个库存组织（当前 {len(org_list)} 个：{', '.join(org_list) or '无'}）"
        log(result["error"])
    else:
        org_code = org_list[0]
        result["org"] = org_code
        try:
            with _sync_playwright()() as pw:
                b, ctx, page = connect(pw)
                cap = QueryCapture(page)
                prepare_session(page, args.username, args.password)
                res = open_inspection_page(
                    page, cap, item_code, org_code,
                    use_history=not os.environ.get("MIDEA_OPEN_NO_HISTORY"),
                    delivery_status=status_code,
                )
            result.update(res)
        except Exception as exc:
            result["error"] = f"{type(exc).__name__}: {exc}"
            console.record_error(f"打开检验表出错（{org_code}/{item_code}）", exc)
            log("打开检验表出错: " + result["error"])
    payload = {"opened_at": time.strftime("%Y-%m-%d %H:%M:%S"), **result}
    if not _emit_json_result(payload, "MIDEA_OPEN_JSON:", args.open_result, "打开结果"):
        sys.exit(1)
    if not result["ok"]:
        log("打开检验表失败: " + (result["error"] or "未知原因"))
        sys.exit(2)
    log("已打开检验表（仅打开页面，未填值、未提交）: " + (result.get("url") or "")[:150])


def _run_dump_items(args):
    """--dump-items：只读读取某物料检验表「计量检验」项目与顺序并输出 JSON。"""
    item_code = args.dump_items.strip()
    org_list = _org_codes_from_args(args)
    try:
        status_code = normalize_delivery_status(args.open_status)
        status_error = ""
    except ValueError as exc:
        status_code = "OPEN"
        status_error = str(exc)
    payload = {
        "ok": False, "org": org_list[0] if len(org_list) == 1 else "", "item": item_code,
        "fetched_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "method": "", "url": "", "deliveryNumber": "", "qmsNumber": "",
        "deliveryStatus": status_code, "deliveryStatusLabel": DELIVERY_STATUS_LABELS[status_code],
        "count": 0, "otherCount": 0, "headers": [], "items": [], "note": "", "error": "",
    }
    if status_error:
        payload["error"] = status_error
        log(status_error)
    elif len(org_list) != 1:
        payload["error"] = f"--dump-items 只能指定 1 个库存组织（当前 {len(org_list)} 个：{', '.join(org_list) or '无'}）"
        log(payload["error"])
    elif not item_code:
        payload["error"] = "缺少物料编码"
        log(payload["error"])
    else:
        org_code = org_list[0]
        try:
            with _sync_playwright()() as pw:
                b, ctx, page = connect(pw)
                cap = QueryCapture(page)
                prepare_session(page, args.username, args.password)
                res = dump_platform_items(
                    page, cap, item_code, org_code,
                    use_history=not os.environ.get("MIDEA_OPEN_NO_HISTORY"),
                    delivery_status=status_code,
                )
            res["fetched_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
            payload.update(res)
        except Exception as exc:
            payload["error"] = f"{type(exc).__name__}: {exc}"
            console.record_error(f"拉取平台计量项目出错（{org_code}/{item_code}）", exc)
            log("拉取平台计量项目出错: " + payload["error"])
    if not _emit_json_result(payload, "MIDEA_ITEMS_JSON:", args.items_result, "计量项目结果"):
        sys.exit(1)
    if not payload["ok"]:
        log("拉取平台计量项目失败: " + (payload["error"] or "未知原因"))
        sys.exit(2)
    log("已读取平台计量检验项目（只读，未填值、未提交）: " + (payload.get("url") or "")[:150])


def _batch_cancel_requested(cancel_file, abort_event=None):
    """批次通道是否收到取消信号（取消标记文件或进程内中止事件）。"""
    if abort_event is not None and abort_event.is_set():
        return True
    if cancel_file:
        try:
            return Path(cancel_file).exists()
        except OSError:
            return False
    return False


def _batch_claim_task(claim_dir, index, slot, stale_s=300.0):
    """在共享认领目录里原子认领第 index 个批次任务（O_CREAT|O_EXCL 建锁文件）。
    已被其它通道认领返回 False；锁文件超过 stale_s 秒未更新视为原通道异常残留，可抢占重试一次。"""
    if not claim_dir:
        return False
    try:
        Path(claim_dir).mkdir(parents=True, exist_ok=True)
    except OSError:
        return False
    path = os.path.join(str(claim_dir), f"{int(index):05d}.claim")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    for attempt in (0, 1):
        try:
            fd = os.open(path, flags, 0o644)
        except FileExistsError:
            if attempt == 1 or stale_s <= 0:
                return False
            try:
                age = time.time() - os.path.getmtime(path)
            except OSError:
                continue
            if age <= stale_s:
                return False
            try:
                os.remove(path)
            except OSError:
                return False
            continue
        except OSError:
            return False
        try:
            os.write(fd, json.dumps({"slot": slot, "pid": os.getpid(), "at": time.time()}).encode("utf-8"))
        except OSError:
            pass
        finally:
            try:
                os.close(fd)
            except OSError:
                pass
        return True
    return False


def _parse_batch_tasks_data(raw):
    """把批次任务 JSON（{"tasks":[{"item","org_chain"}]}）规范为去重组织链后的任务列表。"""
    tasks_raw = raw.get("tasks") if isinstance(raw, dict) else None
    tasks = []
    for t in (tasks_raw or []):
        if not isinstance(t, dict):
            continue
        item = str(t.get("item") or "").strip()
        chain = []
        for o in (t.get("org_chain") or []):
            code = str(o or "").strip()
            if code and code not in chain:
                chain.append(code)
        if item and chain:
            tasks.append({"item": item, "org_chain": chain})
    return tasks


def _iter_batch_claimable_tasks(own_tasks, shared_tasks, claim_dir, slot, stale_s=300.0, cancelled=None):
    """按「先自己的轮转分片、再动态分担其它通道任务」产出本通道要处理的物料。
    未提供共享队列/认领目录时退回旧的固定分片顺序；共享模式下每个任务先原子认领再处理，
    保证先跑完的通道继续认领全局队列里尚未开始的物料，而不会空闲退出，也不会重复拉取。"""
    own = list(own_tasks or [])
    shared = list(shared_tasks or [])
    if not shared or not claim_dir:
        for task in own:
            if cancelled is not None and cancelled():
                return
            yield task
        return
    key_to_idx = {}
    for idx, task in enumerate(shared):
        key = (task["org_chain"][0], task["item"])
        key_to_idx.setdefault(key, idx)
    handled = set()
    for task in own:
        if cancelled is not None and cancelled():
            return
        idx = key_to_idx.get((task["org_chain"][0], task["item"]))
        if idx is None:
            yield task
            continue
        if idx in handled:
            continue
        handled.add(idx)
        if _batch_claim_task(claim_dir, idx, slot, stale_s=stale_s):
            yield task
    for idx, task in enumerate(shared):
        if idx in handled:
            continue
        if cancelled is not None and cancelled():
            return
        if _batch_claim_task(claim_dir, idx, slot, stale_s=stale_s):
            yield task


def _run_dump_items_batch(args):
    """--dump-items-batch：并行批次 worker 的只读拉取入口。
    复用同一个子进程/Playwright/Chrome 专用标签页顺序处理分配给本通道的物料；
    传入 --batch-queue/--batch-claim-dir 时接入全局共享队列：先做自己的初始分片，
    做完后继续原子认领其它通道尚未开始的物料（快通道主动分担慢通道任务，不空闲退出）。
    每个物料按 org_chain 顺序回退（复用 run_with_org_fallback），完成立即向结果 JSONL 追加一行并 flush。
    只读：不填值、不提交、不写台账；批次取消时在当前物料结束后关闭本通道标签页退出。"""
    batch_file = str(args.dump_items_batch or "").strip()
    result_file = Path(str(args.batch_result or "").strip()).expanduser() if str(args.batch_result or "").strip() else None
    cancel_file = str(args.batch_cancel or "").strip()
    if not batch_file:
        log("--dump-items-batch 缺少任务文件路径")
        sys.exit(2)
    if result_file is None or str(args.batch_result).strip() == "-":
        log("--dump-items-batch 需要用 --batch-result 指定结果 JSONL 文件")
        sys.exit(2)
    queue_file = str(getattr(args, "batch_queue", "") or "").strip()
    claim_dir = str(getattr(args, "batch_claim_dir", "") or "").strip()
    try:
        raw = json.loads(Path(batch_file).expanduser().read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        log(f"读取批次任务文件失败 {batch_file}: {exc}")
        sys.exit(2)
    tasks = _parse_batch_tasks_data(raw)
    if not tasks:
        log("批次任务文件中没有可拉取的物料/组织")
        sys.exit(2)
    shared_tasks = []
    if queue_file:
        try:
            shared_raw = json.loads(Path(queue_file).expanduser().read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            log(f"读取批次共享队列文件失败 {queue_file}: {exc}")
            sys.exit(2)
        shared_tasks = _parse_batch_tasks_data(shared_raw)
        if not shared_tasks:
            log("批次共享队列文件中没有可拉取的物料/组织")
            sys.exit(2)
    try:
        status_code = normalize_delivery_status(args.open_status)
    except ValueError as exc:
        log(str(exc))
        sys.exit(2)
    # 批次 worker 单进程连续拉取上百个物料：历史索引缓存一次即可，避免每个物料复制 History 数据库。
    from . import history as _history
    _history.set_history_cache_ttl(900.0)
    _slot_m = re.search(r"(\d+)", result_file.stem)
    slot_id = int(_slot_m.group(1)) if _slot_m else 0
    console.set_log_prefix(f"[通道{_slot_m.group(1)}] " if _slot_m else "[批次] ")
    try:
        result_file.parent.mkdir(parents=True, exist_ok=True)
        result_file.write_text("", encoding="utf-8")
    except OSError as exc:
        log(f"初始化批次结果文件失败 {result_file}: {exc}")
        sys.exit(2)

    abort_event = threading.Event()
    write_failed = False

    def _cancelled():
        return _batch_cancel_requested(cancel_file, abort_event)

    def _emit_result(request_org, item, payload):
        nonlocal write_failed
        if not isinstance(payload, dict):
            payload = {"ok": False, "org": request_org, "item": item,
                       "error": "拉取结果格式异常"}
        record = {"org": request_org, "item": item, "payload": dict(payload)}
        try:
            with result_file.open("a", encoding="utf-8", newline="\n") as f:
                f.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
                f.flush()
        except (OSError, TypeError, ValueError) as exc:
            write_failed = True
            log(f"写入批次拉取结果失败 {result_file}: {exc}")

    aborted = False
    processed = 0
    try:
        with _sync_playwright()() as pw:
            b, ctx, page = connect(pw, new_tab=True)
            try:
                cap = QueryCapture(page)
                try:
                    page.goto(QUERY_URL, wait_until="domcontentloaded", timeout=25000)
                except Exception as exc:
                    log(f"新标签页打开查询页未完成（交由登录流程继续）: {type(exc).__name__}: {exc}")
                if _cancelled():
                    aborted = True
                    return
                coordinated_prepare_session(page, args.username, args.password)
                for task in _iter_batch_claimable_tasks(
                        tasks, shared_tasks, claim_dir, slot_id, cancelled=_cancelled):
                    if _cancelled():
                        aborted = True
                        break
                    item = task["item"]
                    chain = task["org_chain"]
                    request_org = chain[0]

                    def _fetch_one(org, _item=item, _chain=chain):
                        if _cancelled():
                            raise RuntimeError("已取消拉取平台计量项目。")
                        return dump_platform_items(
                            page, cap, _item, org,
                            use_history=not os.environ.get("MIDEA_OPEN_NO_HISTORY"),
                            delivery_status=status_code,
                        )

                    try:
                        if _cancelled():
                            aborted = True
                            break
                        payload = run_with_org_fallback(_fetch_one, chain, item)
                    except Exception as exc:
                        if _cancelled():
                            aborted = True
                            break
                        console.record_error(f"批次拉取平台计量项目出错（{request_org}/{item}）", exc)
                        log(f"批次拉取平台计量项目出错（{request_org}/{item}）: {type(exc).__name__}: {exc}")
                        if isinstance(exc, RuntimeError) and "已取消" in str(exc):
                            aborted = True
                            break
                        payload = {
                            "ok": False, "org": request_org, "item": item,
                            "fetched_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                            "error": f"{type(exc).__name__}: {exc}",
                        }
                    if not isinstance(payload, dict):
                        payload = {"ok": False, "org": request_org, "item": item,
                                   "error": "拉取结果格式异常"}
                    payload.setdefault("org", request_org)
                    payload.setdefault("item", item)
                    if not payload.get("fetched_at"):
                        payload["fetched_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
                    _emit_result(request_org, item, payload)
                    if write_failed:
                        break
                    processed += 1
                if not aborted and _cancelled():
                    aborted = True
            finally:
                # 必须在 Playwright/Chrome 连接仍有效时关闭本通道专用标签页
                try:
                    page.close()
                except Exception:
                    pass
    except Exception as exc:
        if _cancelled():
            aborted = True
            log("批次拉取通道已按取消请求结束。")
        else:
            console.record_error("批次拉取通道出错", exc)
            log(f"批次拉取通道出错: {type(exc).__name__}: {exc}")
            raise SystemExit(1)
    if write_failed:
        log(f"批次拉取通道结果写入失败，通道退出（已处理 {processed} 个，初始分片 {len(tasks)} 个）")
        raise SystemExit(1)
    log(f"批次拉取通道结束（进程 {os.getpid()}，已处理 {processed} 个"
        + (f"，初始分片 {len(tasks)} 个" if shared_tasks else "")
        + ("，已取消" if aborted else "") + "）")


def _build_arg_parser():
    """构造命令行参数解析器（--help 也走这里）。"""
    ap = argparse.ArgumentParser(
        prog="midea_inspection",
        description="美的 GSC 送货检验自动填表（替代按键精灵 .Q）",
    )
    ap.add_argument("--org", action="append", default=None, help="库存组织，默认 INV_X01；可多个：逗号分隔（INV_X07,INV_X08）或重复 --org；按规格表 orgs 映射选脚本集（初始：X01/X02→制冷 X03/X04→暖通 X05/X06→希克斯 X07/X08→华凌，X09/X10 不执行；实际以 material_specs.json 为准）")
    ap.add_argument("--pick-org", action="store_true", help="弹出本机勾选窗口（勾选框，可单选/多选，显示平台中文名）选择本次要运行的库存组织，给出后忽略 --org")
    ap.add_argument("--gui", action="store_true", help="弹出图形启动界面（双击 exe 的等效方式）：选择运行模式（正式提交/干跑/调试填表）、每个组织处理数量与库存组织后开始")
    ap.add_argument("--cli", action="store_true", help="强制按命令行方式运行（打包后的 exe 带未知参数/误拖文件时默认进图形界面，加 --cli 才严格按命令行解析）")
    ap.add_argument("--max", type=int, default=1, help="每个组织最多处理多少单（挂机模式下为每轮上限），0=每个组织直到无可处理单据")
    ap.add_argument("--loop", action="store_true", help="挂机模式（仅正式提交）：一轮结束后自动开始下一轮，无单或异常时等待 --loop-interval 秒后重试，一直循环直到按 Ctrl+C 或关闭窗口停止")
    ap.add_argument("--headless", action="store_true", help="无头执行：用无头 Chrome（--headless=new）后台运行，不显示浏览器窗口，进度看日志（启动界面「无头执行」勾选等效）")
    ap.add_argument("--loop-interval", type=float, default=LOOP_IDLE_INTERVAL, metavar="SEC", help=f"挂机模式无单/异常后的等待秒数，默认 {LOOP_IDLE_INTERVAL:g}（最小 {LOOP_INTERVAL_MIN:g}）")
    ap.add_argument("--loop-rounds", type=int, default=0, metavar="N", help="挂机模式最多运行 N 轮后自动正常结束（默认 0=一直循环直到手动停止；用于巡检或受控测试）")
    ap.add_argument("--parallel-tabs", type=int, default=1, metavar="N", help="并行标签页数量，默认 1（串行），最多 10；同一个 Chrome 多专用标签页按组织和物料共享认领任务并行填表（--fill-only 固定 1 个）")
    ap.add_argument("--multi-page", choices=("warn", "stop"), default="warn",
                    help="单个物料命中结果超过单页时的处理：warn=仅勾选当前页并醒目告警（默认，剩余行下一轮继续）；stop=中止不提交，避免只处理部分分页")
    ap.add_argument("--dry-run", action="store_true", help="只填表，不点提交")
    ap.add_argument("--fill-only", default="", help="调试: 用所选出组织的脚本集直接打开该物料检验表并填值(不提交；只能 1 个组织)")
    ap.add_argument("--username", default=GSC_USER, help="GSC 登录账号（默认取环境变量 MIDEA_GSC_USER 或同目录 credentials.json）")
    ap.add_argument("--password", default=GSC_PASS, help="GSC 登录密码（不推荐命令行明文，避免出现在进程列表/命令行历史；优先环境变量 MIDEA_GSC_PASS、credentials.json 或 --password-stdin）")
    ap.add_argument("--password-stdin", action="store_true", help="从标准输入读取一行作为 GSC 登录密码（避免明文出现在进程列表/命令行历史）")
    ap.add_argument("--dump-orgs", metavar="FILE", default="", help="只读取平台「库存组织」下拉的全部组织并写入 JSON 文件（- 表示输出到控制台），不填表；供规格编辑器拉取平台组织")
    ap.add_argument("--open-inspection", default="", metavar="ITEM", help="维护用：只打开该物料的检验表页面（不填值、不提交；只能 1 个 --org；库存组织不限配置，可为任意 INV_ 编码）。优先用 Chrome 历史记录里同组织同物料最近一次的检验表链接，否则进查询页按物料编码筛选定位；供规格编辑器「打开检验表」调用")
    ap.add_argument("--open-result", default="", metavar="FILE", help="与 --open-inspection 配合：把打开结果写入 JSON 文件（- 输出到控制台）；供规格编辑器读取")
    ap.add_argument("--open-status", default="OPEN", metavar="STATUS", help="与 --open-inspection 配合：查询页定位时恢复的送货单状态，默认 OPEN（打开），可选 CLOSED（关闭）/ CANCEL（取消）或 打开/关闭/取消；选 打开 且查不到数据时会自动改用 关闭 再查一次，两次都无结果才报失败；历史记录链接不区分状态")
    ap.add_argument("--dump-items", default="", metavar="ITEM", help="维护用：只读取该物料检验表的计量检验项目与顺序（项目类别/项目名称/单位/特性分级/检验工具/检验水平/样本数/最小值/最大值/基准值/检验依据）并写入 JSON，不填值、不提交、不写台账；只能 1 个库存组织；供规格编辑器右侧「平台计量校验项目」只读参考栏调用")
    ap.add_argument("--items-result", default="", metavar="FILE", help="与 --dump-items 配合：把结果写入 JSON 文件（- 输出到控制台）；供规格编辑器读取")
    ap.add_argument("--dump-items-batch", default="", metavar="FILE", help="维护用（批量并行）：按 JSON 任务文件里的物料与关联库存组织顺序只读拉取计量检验项目；每个物料完成立即向 --batch-result 追加一行 JSON；不填值、不提交")
    ap.add_argument("--batch-result", default="", metavar="FILE", help="与 --dump-items-batch 配合：结果 JSONL 文件（每行 {org,item,payload}），供规格编辑器并行批次增量读取")
    ap.add_argument("--batch-cancel", default="", metavar="FILE", help="与 --dump-items-batch 配合：出现该文件时在当前物料结束后尽快停止批次并关闭本通道的专用标签页")
    ap.add_argument("--batch-queue", default="", metavar="FILE", help="与 --dump-items-batch 配合：全部通道共享的完整任务队列 JSON；本通道做完自己的分片后从该队列动态认领其它通道未开始的物料，快通道自动分担剩余任务")
    ap.add_argument("--batch-claim-dir", default="", metavar="DIR", help="与 --batch-queue 配合：原子认领锁目录（每项一个 .claim 文件），保证多个通道动态分担任务时不重复拉取")
    ap.add_argument("--doctor", action="store_true", help="页面自检：登录后只读检查查询页（及 --doctor-item 指定的检验表）关键元素是否仍可用，不填值不提交；全部通过退出码 0，否则 1")
    ap.add_argument("--doctor-item", default="", metavar="ITEM", help="与 --doctor 配合：顺带打开该物料的检验表并检查检验表结构（只读）")
    ap.add_argument("--doctor-result", default="", metavar="FILE", help="与 --doctor 配合：把自检报告 JSON 写入该文件（- 输出到控制台）")
    ap.add_argument("--retry-failed", action="store_true", help="只重跑上次失败清单（failed_items.json）里的组织/物料；成功提交后自动从清单移除")
    ap.add_argument("--clear-failed", action="store_true", help="清空失败清单（failed_items.json）后退出，不启动浏览器")
    ap.add_argument("--encrypt-credentials", action="store_true", help="维护用：把同目录 credentials.json 里的明文密码就地升级为 Windows DPAPI 加密（仅当前 Windows 用户在本机可解密，换用户/换机器需重新配置），不启动浏览器")
    return ap


def main():
    ap = _build_arg_parser()

    # 打包后的 exe 默认进图形启动界面：只有显式给出命令行参数（或加 --cli）才走命令行；
    # 误拖文件等未知参数在冻结态下也不报错，直接打开启动界面。
    argv = sys.argv[1:]
    explicit_cli = _argv_requests_cli(argv)
    args, unknown = ap.parse_known_args()
    if getattr(args, "password_stdin", False):
        try:
            pwd_line = sys.stdin.readline().rstrip("\r\n")
        except Exception:
            pwd_line = ""
        if pwd_line:
            args.password = pwd_line
        else:
            log("提示: --password-stdin 未读到密码，改用 credentials.json / 环境变量来源")
    frozen = bool(getattr(sys, "frozen", False))
    if unknown and (not frozen or args.cli or explicit_cli):
        ap.error("unrecognized arguments: " + " ".join(unknown))
    launch_gui = bool(args.gui) or (frozen and not args.cli and not explicit_cli)

    if args.clear_failed:
        from . import failures
        n_clr = failures.clear_all()
        log(f"已清空失败清单（{n_clr} 条）：{failures.failures_path()}")
        return
    if args.encrypt_credentials:
        ok_enc, msg_enc = encrypt_credentials_file()
        log(msg_enc)
        sys.exit(0 if ok_enc else 1)
    if args.dump_orgs:
        _run_dump_orgs(args)
        return
    if args.open_inspection:
        _run_open_inspection(args)
        return
    if args.dump_items_batch:
        _run_dump_items_batch(args)
        return
    if args.dump_items:
        _run_dump_items(args)
        return

    from . import single_instance
    if not single_instance.acquire_main_instance():
        msg = ("程序已经在运行中（同一时间只能打开一个，避免双开抢 Chrome 端口、台账与平台页面）。\n"
               "请先关闭已打开的窗口，或切回正在运行的程序后再操作。")
        log(msg.replace("\n", " "))
        if launch_gui:
            report_fatal_error(msg, "程序已在运行")
        sys.exit(0 if launch_gui else 2)

    try:
        config = load_config()
    except CONFIG_LOAD_ERRORS as exc:
        report_fatal_error(str(exc) or type(exc).__name__, "无法加载规格表")
        sys.exit(1)
    if getattr(args, "doctor", False):
        from .doctor import run_doctor
        sys.exit(run_doctor(args, config))
    if not GSC_USER or not GSC_PASS:
        log("提示: " + (credentials_help_text()
                      or f"未配置 GSC 登录账号/密码（可用 --username/--password、环境变量 MIDEA_GSC_USER/MIDEA_GSC_PASS，或同目录 {CREDENTIALS_PATH}）；若浏览器已登录可忽略。").replace("\n", " "))
    if launch_gui:
        # 双击 exe（GUI 子系统，本身不会先弹 CMD 黑框）：直接弹启动界面。
        orgs_arg, config = _launch_gui_flow(config, args, argv, frozen)
        if orgs_arg is None:
            return
    elif args.pick_org:
        picked = pick_orgs(config, dry_run=args.dry_run, max_orders=args.max,
                           fill_only=bool(args.fill_only), loop=args.loop,
                           parallel_tabs=clamp_parallel_tabs(getattr(args, "parallel_tabs", 1)))
        if not picked:
            return
        orgs_arg = picked
        if not _argv_has_option(argv, "--username"):
            args.username = credentials.GSC_USER
        if not _argv_has_option(argv, "--password") and not _argv_has_option(argv, "--password-stdin"):
            args.password = credentials.GSC_PASS
    else:
        orgs_arg = _collect_orgs_arg(args)
        if not orgs_arg:
            ap.error("--org 不能为空")

    try:
        _run_selected(args, config, orgs_arg)
    except SystemExit:
        raise
    except BaseException as exc:
        log(f"运行异常: {type(exc).__name__}: {exc}")
        raise
    finally:
        _finish_run_window()


_RUN_WINDOW = None
_HIDDEN_CONSOLE = False


def _run_mode_text(args):
    """运行窗口标题旁的运行方式说明（如「正式模式 · 连续处理 · 无头执行」）。"""
    parts = []
    if getattr(args, "fill_only", ""):
        parts.append("调试填表")
    elif getattr(args, "dry_run", False):
        parts.append("干跑（不提交）")
    else:
        parts.append("正式模式")
    if getattr(args, "loop", False):
        parts.append("挂机")
    elif getattr(args, "parallel_tabs", 1) > 1:
        parts.append(f"并行 {args.parallel_tabs} 标签页")
    elif getattr(args, "max", 0):
        parts.append(f"最多 {args.max} 单")
    else:
        parts.append("连续处理")
    if getattr(args, "headless", False):
        parts.append("无头执行")
    return " · ".join(parts)


def _run_selected(args, config, orgs_arg):
    """按已选参数执行本轮运行（main() 在 GUI 运行窗口包裹下调用）。"""
    _normalize_run_mode(args)
    if getattr(args, "headless", False):
        from . import browser as browser_mod
        browser_mod.set_headless(True)
        log("无头执行: 开启（不显示浏览器窗口，后台运行，进度看日志）")
    args.parallel_tabs = clamp_parallel_tabs(getattr(args, "parallel_tabs", 1))
    if args.fill_only and args.parallel_tabs > 1:
        log("提示: 调试填表只处理单个物料，固定使用 1 个标签页（已忽略并行标签页设置）")
        args.parallel_tabs = 1
    targets = _resolve_targets(config, orgs_arg)
    if not targets:
        log("没有可执行的库存组织，本次不执行")
        return
    if getattr(args, "retry_failed", False):
        from . import failures
        targets, note_failed = failures.filter_targets(targets)
        log("仅重跑上次失败项：" + note_failed)
        if not targets:
            log("失败清单里没有可执行的项，本次不执行")
            return
    if args.fill_only and len(targets) != 1:
        log(f"--fill-only 调试只能对应 1 个库存组织（当前 {len(targets)} 个: {', '.join(org_display(config, t[0]) for t in targets)}），本次不执行")
        return

    _log_run_targets(config, targets, args)

    if args.parallel_tabs > 1 and not args.fill_only:
        from .parallel_run import run_parallel_fill
        ok = run_parallel_fill(config, targets, args)
        if not ok:
            sys.exit(1)
        return

    with _sync_playwright()() as pw:
        b, ctx, page = connect(pw)
        cap = QueryCapture(page)
        # 自动登录 → 进入 物流配送-送货单打印及质检录入 模块
        prepare_session(page, args.username, args.password)
        if args.fill_only:
            org, set_name, set_obj = targets[0]
            fill_only(page, cap, args.fill_only, set_obj["materials"], org, set_name)
            return

        if getattr(args, "loop", False):
            _run_loop(page, cap, config, targets, args)
            return
        ok, _done = _run_org_batch(page, cap, config, targets, args)
    if not ok:
        sys.exit(1)


def _finish_run_window():
    """GUI 运行窗口收尾：更新最终摘要、标记完成（窗口保留，用户关闭后才返回）。"""
    global _RUN_WINDOW, _HIDDEN_CONSOLE
    win = _RUN_WINDOW
    _RUN_WINDOW = None
    if win is None:
        return
    try:
        console.remove_log_sink(win.push_log)
        from . import run_window
        end_dt = datetime.now()
        _rows, summ = run_window.collect_run_results(win.start_dt)
        summary = {
            "start": f"{win.start_dt:%Y-%m-%d %H:%M:%S}",
            "end": f"{end_dt:%Y-%m-%d %H:%M:%S}",
            "elapsed": run_window._fmt_elapsed((end_dt - win.start_dt).total_seconds()),
            "mode": win.mode_text,
            **summ,
        }
        win.finish(summary)
    except Exception:
        try:
            win.finish(None)
        except Exception:
            pass
    win.wait_closed()
    if _HIDDEN_CONSOLE:
        _HIDDEN_CONSOLE = False
        try:
            set_console_visible(True)   # 关闭运行窗口后恢复启动阶段临时隐藏的 cmd 控制台
        except Exception:
            pass


def _launch_gui_flow(config, args, argv, frozen):
    """双击 exe / --gui 的启动界面流程：按需隐藏/恢复/新建运行日志控制台，弹出启动界面。
    返回 (orgs_arg, config)：用户取消或 tkinter 不可用时 orgs_arg 为 None；
    在启动界面里进过规格编辑器时 config 为刷新后的配置（否则原样返回）。"""
    if tk is None:
        log(f"无法加载图形启动界面（tkinter 不可用: {_TK_IMPORT_ERROR}）")
        print(
            USAGE_TEXT.replace("%PROFILE%", str(PROFILE_DIR))
            .replace("%LEDGER%", str(LEDGER))
            .replace("%SPEC%", str(SPEC_PATH))
            .replace("%CODE%", str(CODE_PATH))
            .replace("%USER%", GSC_USER)
        )
        if frozen and len(argv) == 0:
            try:
                input("按回车键退出...")
            except Exception:
                pass
        return None, config
    hidden = False
    if frozen and _has_console() and _console_process_count() <= 2:
        hidden = set_console_visible(False)
    try:
        picked_launch = pick_launch(config, parallel_tabs=clamp_parallel_tabs(getattr(args, "parallel_tabs", 1)))
    except Exception:
        if hidden:
            set_console_visible(True)
        raise
    if not picked_launch:
        if hidden:
            set_console_visible(True)   # 用户取消时把启动阶段临时隐藏的控制台恢复，避免窗口“消失”
        return None, config
    if isinstance(picked_launch.get("config"), dict):
        config = picked_launch["config"]   # 在启动界面里进编辑器改过规格表：用刷新后的配置运行
    args.org = picked_launch["orgs"]
    args.dry_run = bool(picked_launch["dry_run"])
    args.max = int(picked_launch["max"] or 0)
    args.fill_only = picked_launch.get("fill_only") or ""
    args.loop = bool(picked_launch.get("loop"))
    args.parallel_tabs = clamp_parallel_tabs(picked_launch.get("parallel_tabs", getattr(args, "parallel_tabs", 1)))
    args.retry_failed = bool(picked_launch.get("retry_failed"))
    args.headless = bool(picked_launch.get("headless"))
    if args.fill_only:
        args.parallel_tabs = 1
    # 双击 / --gui：点了「开始运行」后用运行日志窗口替代黑框控制台（运行完成后窗口保留，可导出本轮 Excel）
    global _RUN_WINDOW
    _RUN_WINDOW = None
    win = None
    try:
        from . import run_window
        win = run_window.start_run_window(mode_text=_run_mode_text(args))
    except Exception:
        win = None
    if win is not None:
        _RUN_WINDOW = win
        _HIDDEN_CONSOLE = bool(hidden)
        console.add_log_sink(win.push_log)
    elif hidden:
        set_console_visible(True)
    elif not console._STDOUT_USABLE:
        # 运行窗口不可用（tkinter 异常）：回退为分配运行日志控制台
        _open_log_console("美的送货检验 · 运行日志")
    # 在启动界面里进过编辑器并保存了平台账号：自动登录改用最新账号（显式 --username/--password 优先）
    if not _argv_has_option(argv, "--username"):
        args.username = credentials.GSC_USER
    if not _argv_has_option(argv, "--password") and not _argv_has_option(argv, "--password-stdin"):
        args.password = credentials.GSC_PASS
    return list(args.org), config


def _argv_has_option(argv, name):
    """命令行参数里是否显式出现过 name（支持 --name=value 写法）。"""
    return any(a == name or a.startswith(name + "=") for a in (argv or []))
