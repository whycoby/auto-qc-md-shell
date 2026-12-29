# -*- coding: utf-8 -*-
"""业务流程：单组织逐单处理（one_order）、调试填表（fill_only）、多组织批次、挂机循环与参数归一。"""
from __future__ import annotations

import math
import time
from datetime import datetime

from . import credentials, failures
from .config import batch_no, org_display, parse_org_list, resolve_org
from .constants import FORM_HASH, LOOP_IDLE_INTERVAL, LOOP_INTERVAL_MIN
from .console import _set_console_title, log, notify_run_end
from .dialogs import click_in_modal, inner_text_bounded, safe_click, wait_for_condition
from .form import HsInspectionRedirect, _submit_result_ok, fill_form, is_hs_inspection_page
from .ledger import write_ledger
from .platform_items import _delivery_form_url
from .query import (clear_item_filter, ensure_filter_baseline, goto_query, reset_page1,
                    restore_required_filters, set_inspection_filter_no, set_item_filter)
from .session import _session_looks_expired, prepare_session

RETRY_ON_MAINTAINED_MAX = 3
MAX_AUTO_PAGES = 20          # 同一物料命中超过单页时，单次 one_order 内自动续页的最多批数
IDLE_WAIT_CAP = 10.0         # 挂机无单时的短等待上限（秒）；异常按指数退避

_NO_VISIBLE_MODAL_JS = r"""() => [...document.querySelectorAll('.m-modal')].every(m => {
  const r = m.getBoundingClientRect(); const s = getComputedStyle(m);
  return !(r.width > 0 && r.height > 0 && s.display !== 'none' && s.visibility !== 'hidden');
})"""


def _ledger_skip_row(org_code, bm, rows, status):
    """按设计跳过（物料未列出 / 空操作）时记一行台账，状态列写 status。"""
    write_ledger([
        datetime.now().strftime("%Y-%m-%d %H:%M:%S"), org_code, bm,
        ",".join((r.get("deliveryNumber") or "") for r in rows),
        ",".join((r.get("qmsNumber") or "") for r in rows),
        status, batch_no(),
    ], mode="skip")


_RAW_FILTERED_ROWS_JS = r"""() => [...document.querySelectorAll('.ag-center-cols-container .ag-row')].map(r => ({
     item: ((r.querySelector('[col-id="itemCode"]') || {}).innerText || '').trim(),
     dn: ((r.querySelector('[col-id="deliveryNumber"]') || {}).innerText || '').trim()
   }))"""

_MATCH_FILTERED_ROWS_JS = r"""(arg) => {
  const rows = [...document.querySelectorAll('.ag-center-cols-container .ag-row')].map(r => ({
    item: ((r.querySelector('[col-id="itemCode"]') || {}).innerText || '').trim(),
    dn: ((r.querySelector('[col-id="deliveryNumber"]') || {}).innerText || '').trim()
  }));
  if (!rows.length) return null;
  if (!rows.every(x => x.item === arg.bm)) return null;
  if (rows[0].dn !== arg.dn) return null;
  return rows;
}"""


def _wait_filtered_rows_rendered(page, bm, first_dn, listed, wait_s=6):
    """等 ag-grid 表格渲染成「本物料」的结果（虚拟滚动，DOM 只渲染可见行）。
    用浏览器内 wait_for_function 条件等待（一次 CDP 调用，不再 40ms 往返轮询）。
    返回 (ok, dom_rows)：ok 为 False 表示 DOM 为空/混入其它物料/首行单号对不上，调用方应中止。"""
    wait_for_condition(page, _MATCH_FILTERED_ROWS_JS, wait_s,
                       arg={"bm": bm, "dn": first_dn})
    try:
        dom_rows = page.evaluate(_RAW_FILTERED_ROWS_JS) or []
    except Exception as exc:
        log(f"读取筛选后表格 DOM 行失败（{type(exc).__name__}: {str(exc)[:80]}），按渲染异常处理")
        dom_rows = []
    bad_items = sorted({x["item"] for x in dom_rows if x["item"] != bm})
    if not dom_rows or bad_items or dom_rows[0]["dn"] != first_dn:
        log(f"表格渲染异常: DOM 行 {len(dom_rows)}，物料不一致 {bad_items[:5]}，首行单号 {dom_rows[0]['dn'] if dom_rows else None!r} != {first_dn!r}，中止")
        return False, dom_rows
    log(f"表格已渲染 {len(dom_rows)} 行（虚拟滚动，数据共 {listed} 行），物料均为 {bm}，首行单号 {first_dn}")
    return True, dom_rows


def _select_all_rows(page, listed):
    """点表头复选框一次性全选当前筛选结果，并校验已渲染行全部勾选、表头已勾选；失败返回 False。"""
    cb_header = page.locator('.ag-header-cell[col-id="0"] input[type=checkbox]')
    if not safe_click(page, cb_header, "表头全选", timeout=3000):
        log("表头全选复选框点击失败，中止")
        return False
    # 等全选状态真正生效（条件满足立即返回，替代固定 500ms）
    checked_js = r"""() => {
         const cbs = [...document.querySelectorAll('.ag-center-cols-container .ag-row .ag-checkbox input')];
         const h = document.querySelector('.ag-header-cell[col-id="0"] input[type=checkbox]');
         return cbs.length > 0 && cbs.every(c => c.checked) && !!(h && h.checked);
       }"""
    wait_for_condition(page, checked_js, 2.5)
    st = page.evaluate(
        """() => {
             const cbs = [...document.querySelectorAll('.ag-center-cols-container .ag-row .ag-checkbox input')];
             const h = document.querySelector('.ag-header-cell[col-id="0"] input[type=checkbox]');
             return {checked: cbs.filter(c => c.checked).length, rendered: cbs.length, header: !!(h && h.checked)};
           }"""
    )
    if st["rendered"] == 0 or st["checked"] != st["rendered"] or not st["header"]:
        log(f"全选失败: 已勾选 {st['checked']}/{st['rendered']} 渲染行，表头={st['header']}，中止")
        return False
    log(f"已全选 {listed} 行（渲染 {st['rendered']} 行全部勾选，表头已勾选）")
    return True


def _click_maintain_inspection(page, bm, rows2, tried, retry):
    """点「维护送货检验」并处理后续提示框，直到进入检验表页面或需要回退。
    返回 (action, retry)：
      "ok"      已进入检验表页面（page.url 为 FORM_HASH）；
      "restart" 提示「已维护送货检验」，已点确定关闭，调用方需回第一步重新筛选；
      "hs"      页面跳转到「HS检验管理」页，调用方需返回查询页并跳过该物料继续下一个；
      "skip"    同一批已维护数据重试过或已达 RETRY_ON_MAINTAINED_MAX 次，本轮结束；
      "aborted" 按钮点击失败 / 提示框无确定按钮 / 超时未进入检验表。"""
    if not safe_click(page, page.get_by_role("button", name="维护送货检验", exact=True), "维护送货检验", timeout=4000):
        log("维护送货检验按钮点击失败，中止")
        return "aborted", retry
    deadline = time.time() + 15
    navigated = False
    restart = False
    while time.time() < deadline:
        page.wait_for_timeout(80)
        if FORM_HASH in page.url:
            navigated = True
            break
        if is_hs_inspection_page(page):
            log("页面跳转到「HS检验管理」，将返回查询页继续下一个")
            return "hs", retry
        modal = page.locator(".m-modal:visible")
        if modal.count():
            txt = inner_text_bounded(modal.last, timeout_ms=2000).replace("\n", " ").strip()
            log("提示框: " + txt[:140])
            if "已维护送货检验" in txt:
                # 选中行里混入已维护的送货单：点确定关闭（不跳转），回到第一步重新筛选
                click_in_modal(page, "确定")
                wait_for_condition(page, _NO_VISIBLE_MODAL_JS, 1.5)
                sig = (bm, tuple(sorted((r.get("deliveryNumber") or "") for r in rows2)))
                if sig in tried or retry >= RETRY_ON_MAINTAINED_MAX:
                    log(f"存在已维护送货检验的行，且重试仍是同一批数据或已达上限({RETRY_ON_MAINTAINED_MAX} 次)，本轮结束")
                    return "skip", retry
                tried.add(sig)
                retry += 1
                log(f"存在已维护送货检验的行，已点确定；回到第一步重新筛选（第 {retry}/{RETRY_ON_MAINTAINED_MAX} 次重试: 送货检验=否 → 查找）")
                restart = True
                break
            # 确认类提示（如 HS 报告提醒）：点确定继续，然后继续等跳转
            ok = modal.last.get_by_role("button", name="确定")
            if not ok.count():
                click_in_modal(page, "取消")
                log("提示框无确定按钮，已取消")
                return "aborted", retry
            if not click_in_modal(page, "确定"):
                log("提示框点确定失败，中止")
                return "aborted", retry
            log("已点确定，继续")
            wait_for_condition(page, _NO_VISIBLE_MODAL_JS, 1.5)
            deadline = time.time() + 15
            continue
    if restart:
        return "restart", retry
    if not navigated:
        log("点击维护送货检验后未进入检验表页面")
        return "aborted", retry
    log("已进入检验表: " + page.url[:110])
    return "ok", retry


def _distinct_item_codes(rows):
    """按筛选结果出现顺序提取去重后的非空物料编码。"""
    seen = set()
    out = []
    for r in rows:
        code = (r.get("itemCode") or "").strip()
        if code and code not in seen:
            seen.add(code)
            out.append(code)
    return out


def _rows_of_item(rows, bm):
    return [r for r in rows if (r.get("itemCode") or "").strip() == bm]


def one_order(page, cap, org_code, mats, dry_run, set_name="", hs_skipped=None, coord=None, worker_id="",
              multi_page="warn", round_skipped=None, no_data_seen=None):
    """按原按键精灵逻辑：送货检验=否 筛选 → 按顺序逐个尝试筛选命中的物料（取物料编码填到
    物料编码从/至 再查，首个物料不在脚本集或再查无待检数据时跳过该物料继续试下一个，直到
    找到可处理物料；只有筛选命中物料全部不可处理才结束本组织本轮）→ 用筛选结果一次性全选
    → 维护送货检验 → 填表提交。
    全程不重载页面；首次进入查询页由 ensure_filter_baseline 整体清除一次作为基线，之后每一步
    只按需修改有变化的筛选条件：先只清空上一次的物料编码筛选，按需补齐库存组织/创建日期/送货单
    状态并选「送货检验=否」，再点「查找」，避免整体清除后重复填写未变化的条件。
    若进入检验表或填表过程中页面跳转到「HS检验管理」，返回查询页并跳过该物料继续尝试本组织下一个
    物料（hs_skipped 可在同一组织的多次 one_order 之间复用，避免重复撞 HS 页），而不是结束整个组织。
    若点「维护送货检验」或点「提交」时提示单据已维护（「存在已维护送货检验」/「存在已维护质检报告单据」），
    点确定后回到第一步：按需更新筛选差异项 → 送货检验=否 → 查找（同一批数据不重复重试，有次数上限）；无结果则本轮结束。
    mats 为 --org 对应脚本集的物料规格；物料不在清单中不填不提交，仅跳过该物料继续尝试下一个。
    coord/worker_id：多标签并行时传入共享协调器，按 (组织, 物料) 原子认领，避免多个标签页重复处理
    同一物料；其它标签页正在处理候选时返回 (None, "busy") 让调用方稍后重试。
    返回 (bm, reason)：bm 非空表示本批已处理成功（干跑或提交成功），reason="done"；
    bm 为空表示本轮结束，reason 取值：
      "empty"   筛选无待处理单据，或命中物料均按物料再查无待检数据（正常结束）；
      "skip"    按设计不执行（命中物料全部未列出 / 空操作 / 因 HS 页跳过 / 已维护行重试到上限）；
      "failed"  提交未确认成功（失败提示 / 未知结果）；
      "aborted" 数据或页面状态异常，主动中止；
      "busy"    并行模式下候选物料正被其它标签页处理或暂无可认领任务，稍后重试。"""
    retry = 0
    tried = set()
    if hs_skipped is None:
        hs_skipped = set()
    if round_skipped is None:
        round_skipped = set()
    if no_data_seen is None:
        no_data_seen = set()
    claimed = None
    auto_pages = 0
    auto_keep_filter = False
    auto_item = ""

    def _is_round_skipped(code):
        if coord is not None:
            return coord.is_round_skipped(org_code, code)
        return code in round_skipped

    def _mark_round_skipped(code):
        if coord is not None:
            coord.mark_round_skipped(org_code, code)
        else:
            round_skipped.add(code)

    def _round_skipped_count():
        return coord.round_skipped_count(org_code) if coord is not None else len(round_skipped)

    def _is_no_data(code):
        if coord is not None:
            return coord.is_no_data(org_code, code)
        return code in no_data_seen

    def _mark_no_data(code):
        if coord is not None:
            coord.mark_no_data(org_code, code)
        else:
            no_data_seen.add(code)

    def _no_data_count():
        return coord.no_data_count(org_code) if coord is not None else len(no_data_seen)

    def _is_hs_skipped(code):
        if coord is not None:
            return coord.is_hs_skipped(org_code, code)
        return code in hs_skipped

    def _mark_hs_skipped(code):
        if coord is not None:
            coord.mark_hs_skipped(org_code, code)
        else:
            hs_skipped.add(code)

    def _hs_skipped_count():
        return coord.hs_skipped_count(org_code) if coord is not None else len(hs_skipped)

    def _release_claim():
        nonlocal claimed
        if claimed is not None and coord is not None:
            coord.release_claim(org_code, claimed, worker_id)
        claimed = None

    def _skip_material(code, reason, shot=True):
        """单物料级失败：记失败清单（+截屏）→ 标记本轮跳过 → 回查询页 → 释放认领，继续同组织下一个物料。"""
        failures.record(org_code, code, reason)
        if shot:
            failures.capture_shot(page, f"{org_code}_{code}_failed")
        _mark_round_skipped(code)
        try:
            goto_query(page, org_code)
        except Exception as exc:
            log(f"物料 {code} 返回查询页失败（{type(exc).__name__}: {str(exc)[:80]}），继续尝试本组织下一个物料")
        _release_claim()

    def _pick_candidate(candidates, rows, total, pages, single_candidate_same_page):
        """从首查结果里按顺序挑一个可处理物料（跳过已跳过/未列出/无数据/被占用）。
        返回 (bm, rows2, total2, pages2, unknown_skipped, no_data_skipped, busy_claimed)。"""
        nonlocal claimed
        bm = ""
        rows2 = []
        total2 = None
        pages2 = None
        unknown_skipped = []
        no_data_skipped = []
        busy_claimed = False
        for cand in candidates:
            if _is_hs_skipped(cand):
                log(f"物料 {cand} 本轮已因跳转「HS检验管理」跳过，继续尝试本组织下一个物料")
                continue
            if _is_round_skipped(cand):
                log(f"物料 {cand} 本轮已失败/被占用跳过，继续尝试本组织下一个物料")
                continue
            if _is_no_data(cand):
                log(f"物料 {cand} 本轮按物料再查无待检数据，已记下跳过，继续尝试本组织下一个物料")
                continue
            mrows = _rows_of_item(rows, cand)
            if cand not in mats:
                # 未列出的物料不执行：跳过该物料继续尝试同组织下一个（不因排在最前而拖住整个组织）
                log(f"物料 {cand} 不在脚本集「{set_name}」清单中（未列出不执行），跳过该物料，继续检查下一个物料")
                unknown_skipped.append((cand, mrows))
                continue
            if coord is not None:
                if not coord.try_claim(org_code, cand, worker_id):
                    busy_claimed = True
                    continue
                claimed = cand
            if single_candidate_same_page:
                log(f"候选物料 {cand} 首查结果仅此一个物料且未跨页（本页 {len(mrows)} 行 / 共 {total} 行），"
                    f"直接使用首查结果，跳过按物料再查")
                bm, rows2, total2, pages2 = cand, mrows, total, pages
                break
            log(f"候选物料 {cand}（送货单 {mrows[0].get('deliveryNumber') if mrows else ''}）→ 填入 物料编码从/至 再查")
            set_item_filter(page, cand)
            found, total2, pages2 = cap.find(page)
            found = _rows_of_item(found, cand)
            log(f"物料 {cand} 再查: 本页 {len(found)} 行 / 共 {total2 or 0} 行 / {pages2 or 0} 页")
            if not found:
                log(f"物料 {cand} 按物料再查无待检数据，本轮记下跳过，继续尝试下一个物料")
                no_data_skipped.append(cand)
                _mark_no_data(cand)
                _release_claim()
                continue
            bm, rows2 = cand, found
            break
        return bm, rows2, total2, pages2, unknown_skipped, no_data_skipped, busy_claimed

    def _no_candidate_result(busy_claimed, unknown_skipped, candidates):
        """没有可处理候选物料时，按跳过/无数据情况记录并返回 (None, reason)。"""
        if coord is not None and (busy_claimed or coord.has_active_claims(org_code)):
            # 有候选正被其它标签页处理（或刚释放）：不结束本组织，交给 worker 稍后重查
            _release_claim()
            return None, "busy"
        for ubm, urows in unknown_skipped:
            _ledger_skip_row(org_code, ubm, urows, "skipped_unknown_material")
        hs_n = _hs_skipped_count()
        rs_n = _round_skipped_count()
        nd_n = _no_data_count()
        if hs_n or rs_n:
            parts = []
            if hs_n:
                parts.append(f"{hs_n} 个因跳转「HS检验管理」已跳过")
            if rs_n:
                parts.append(f"{rs_n} 个本轮失败/被占用已跳过（见失败清单）")
            extras = []
            if unknown_skipped:
                extras.append(f"{len(unknown_skipped)} 个不在脚本集清单中")
            if nd_n:
                extras.append(f"{nd_n} 个按物料再查无待检数据")
            extra = ("，另有 " + "、".join(extras)) if extras else ""
            log(f"筛选命中的物料中 {'、'.join(parts)}{extra}，本轮结束")
            return None, "skip"
        if unknown_skipped:
            extra = f"，另有 {nd_n} 个物料按物料再查无待检数据" if nd_n else ""
            log(f"筛选命中的物料中 {len(unknown_skipped)} 个不在脚本集「{set_name}」清单中（未列出不执行），不填不提交{extra}，本轮结束")
            return None, "skip"
        log(f"筛选命中的 {len(candidates)} 个物料按物料再查均无待检数据（本轮共记下 {nd_n} 个无数据物料，不再重复查询），本轮结束")
        return None, "empty"

    def _handle_submit_result(result, bm, rows2, more_pages):
        """提交/干跑结果处理：返回 ("continue", None) 表示继续主循环（续页或重试），
        否则返回 (bm_or_None, reason) 作为 one_order 的最终结果。"""
        nonlocal retry, auto_pages, auto_keep_filter, auto_item
        if dry_run:
            # 干跑只填不提交：按“已处理一批”计数返回，让 --max / 连续模式对干跑同样生效
            return bm, "done"
        if _submit_result_ok(result):
            failures.clear(org_code, bm)
            if more_pages and str(multi_page or "warn").lower() != "stop" and auto_pages < MAX_AUTO_PAGES:
                auto_pages += 1
                auto_keep_filter = True
                auto_item = bm
                log(f"物料 {bm} 命中超过单页：第 {auto_pages} 批已提交，保留筛选直接继续处理该物料剩余行…")
                _release_claim()
                goto_query(page, org_code)
                return "continue", None
            return bm, "done"
        if "已维护质检报告" in str(result):
            # 提交时平台提示该批送货单已有维护过的质检报告（并发维护/刚被他人提交）：
            # 与点「维护送货检验」时的「已维护送货检验」同样处理——回到第一步重新筛选，同一批不重复重试
            sig = (bm, tuple(sorted((r.get("deliveryNumber") or "") for r in rows2)))
            if sig not in tried and retry < RETRY_ON_MAINTAINED_MAX:
                tried.add(sig)
                retry += 1
                log(f"提交提示已有维护的质检报告，该批不再处理，回到第一步重新筛选（第 {retry}/{RETRY_ON_MAINTAINED_MAX} 次重试）")
                _release_claim()
                return "continue", None
            log(f"提交提示已有维护的质检报告，且重试仍是同一批数据或已达上限({RETRY_ON_MAINTAINED_MAX} 次)，本轮结束")
            return None, "skip"
        failures.record(org_code, bm, "提交未确认成功: " + str(result)[:120])
        failures.capture_shot(page, f"{org_code}_{bm}_failed")
        return None, "failed"

    def _fill_and_submit(bm, rows2, spec, more_pages):
        """填表+提交+HS 跳转兜底+台账：返回 ("continue", None) 继续主循环，否则 (bm_or_None, reason)。"""
        if spec.get("mode") == "noop":
            # 原脚本该物料为空操作：进表后什么都不做，不填也不提交
            log(f"物料 {bm} 为空操作（不填表、不提交），跳过并结束本轮")
            _ledger_skip_row(org_code, bm, rows2, "noop_skipped")
            return None, "skip"
        if not spec.get("rows"):
            log(f"物料 {bm} 无测量项（仅填检验员/批次后提交，与原脚本一致）")

        if not dry_run:
            try:
                from .ledger import delivery_already_submitted
                dup = delivery_already_submitted(org_code, bm, [r.get("deliveryNumber") for r in rows2])
            except Exception as exc:
                log(f"读取台账校验重复提交失败（{type(exc).__name__}: {str(exc)[:80]}），按未提交处理")
                dup = None
            if dup:
                log(f"物料 {bm} 台账显示这批送货单已提交过（{dup.get('time')} / 批次 {dup.get('batch')}），跳过该物料避免重复提交")
                _mark_round_skipped(bm)
                _release_claim()
                goto_query(page, org_code)
                return "continue", None
        from . import shared_lock
        lock_ok, lock_holder = shared_lock.try_acquire(org_code, bm)
        if not lock_ok:
            log(f"物料 {bm} 正由其它机器/进程处理中（{lock_holder}），本轮跳过该物料（多机防重）")
            _mark_round_skipped(bm)
            _release_claim()
            goto_query(page, org_code)
            return "continue", None
        t_fill = time.perf_counter()
        try:
            result = fill_form(page, spec, dry_run=dry_run, submit=not dry_run)
        except HsInspectionRedirect as exc:
            shared_lock.release(org_code, bm)
            log(f"物料 {bm} 填表过程中页面跳转到「HS检验管理」（{exc}），返回筛选页并跳过该物料，继续本组织下一个物料")
            _mark_hs_skipped(bm)
            goto_query(page, org_code)
            _release_claim()
            return "continue", None
        except Exception as exc:
            shared_lock.release(org_code, bm)
            if is_hs_inspection_page(page):
                log(f"物料 {bm} 填表过程中页面跳转到「HS检验管理」（{type(exc).__name__}: {str(exc)[:80]}），返回筛选页并跳过该物料，继续本组织下一个物料")
                _mark_hs_skipped(bm)
                goto_query(page, org_code)
                _release_claim()
                return "continue", None
            log(f"物料 {bm} 填表/校验失败（{type(exc).__name__}: {str(exc)[:120]}），跳过该物料继续本组织下一个")
            _skip_material(bm, f"填表/校验失败: {type(exc).__name__}: {str(exc)[:120]}")
            return "continue", None
        shared_lock.release(org_code, bm)
        # 兜底：提交完成后页面被平台带到「HS检验管理」也按跳转处理，回筛选页继续本组织下一个物料，
        # 不能当成已成功处理一单（否则 --max=1 时会直接切到下一个库存组织）
        if is_hs_inspection_page(page):
            log(f"物料 {bm} 提交后页面跳转到「HS检验管理」，返回筛选页并跳过该物料，继续本组织下一个物料")
            _mark_hs_skipped(bm)
            goto_query(page, org_code)
            _release_claim()
            return "continue", None
        log(f"[耗时] 填表+校验+提交 {time.perf_counter() - t_fill:.2f}s")
        log("结果: " + str(result))

        dns = ",".join((r.get("deliveryNumber") or "") for r in rows2)
        qms_before = ",".join((r.get("qmsNumber") or "") for r in rows2)
        write_ledger([datetime.now().strftime("%Y-%m-%d %H:%M:%S"), org_code, bm, dns, qms_before, result, batch_no()],
                     mode=("dry_run" if dry_run else "submit"))
        return _handle_submit_result(result, bm, rows2, more_pages)

    while True:
        t_attempt = time.perf_counter()
        if retry:
            log(f"第 {retry} 次重试：只更新有变化的筛选条件，回到第一步（恢复条件 → 送货检验=否 → 查找）")
            goto_query(page, org_code)
        reset_page1(page)
        restore_required_filters(page, org_code)
        changed = set_inspection_filter_no(page)
        if auto_keep_filter:
            # 多页续页：保留该物料的筛选值直接查剩余行（内容未变时 set_item_filter 不重写输入框）
            set_item_filter(page, auto_item)
            log(f"续页：保留物料编码筛选 {auto_item}，直接查询该物料剩余行")
        else:
            clear_item_filter(page)
        auto_keep_filter = False
        log("筛选条件: 送货检验=否" + ("" if changed else "（已选中）"))
        rows, total, pages = cap.find(page)
        log(f"送货检验=否: 本页 {len(rows)} 行 / 共 {total or 0} 行 / {pages or 0} 页")
        t_first = time.perf_counter()
        if not rows:
            log("筛选无结果")
            return None, "empty"

        n_qms = sum(1 for r in rows if (r.get("qmsNumber") or "").strip())
        if n_qms:
            log(f"筛选结果里仍有 qmsNumber 已维护的行 {n_qms}/{len(rows)}，筛选可能未生效，中止")
            failures.record(org_code, "", "筛选结果里仍有已维护的行")
            return None, "aborted"

        # 首查结果可能包含多个物料：按出现顺序逐个尝试可处理物料。
        # 首个物料不在脚本集或按物料再查无待检数据时，只跳过该物料继续试下一个；
        # 只有全部候选物料都不能处理时，才结束本组织本轮（由上层切到下一个组织）。
        candidates = _distinct_item_codes(rows)
        if not candidates:
            log("筛选结果均无物料编码，中止")
            failures.record(org_code, "", "筛选结果均无物料编码")
            return None, "aborted"

        single_candidate_same_page = False
        if len(candidates) == 1:
            try:
                t_n = int(total) if total is not None else None
            except (TypeError, ValueError):
                t_n = None
            try:
                p_n = int(pages) if pages is not None else 1
            except (TypeError, ValueError):
                p_n = 1
            if t_n is not None and t_n <= len(rows) and p_n <= 1:
                single_candidate_same_page = True

        bm, rows2, total2, pages2, unknown_skipped, no_data_skipped, busy_claimed = _pick_candidate(
            candidates, rows, total, pages, single_candidate_same_page)

        if not bm:
            return _no_candidate_result(busy_claimed, unknown_skipped, candidates)

        n_qms = sum(1 for r in rows2 if (r.get("qmsNumber") or "").strip())
        if n_qms:
            log(f"该物料结果中仍有 qmsNumber 已维护的行 {n_qms}/{len(rows2)}，跳过该物料继续本组织下一个")
            _skip_material(bm, "该物料结果中仍有已维护的行")
            continue
        more_pages = (total2 or 0) > len(rows2)
        if more_pages:
            remain = (total2 or 0) - len(rows2)
            if str(multi_page or "warn").lower() == "stop":
                log(f"警告: 该物料命中 {total2} 行超过单页 {len(rows2)} 行，已按 --multi-page stop 跳过该物料（剩余 {remain} 行），继续本组织下一个物料；如需处理可缩小筛选范围或改用逐批处理")
                _skip_material(bm, "命中超过单页，已按 --multi-page stop 跳过")
                continue
            log(f"警告: 该物料命中 {total2} 行超过单页 {len(rows2)} 行，先处理当前页 {len(rows2)} 行，提交后自动继续查询处理剩余约 {remain} 行"
                f"（单次最多自动续页 {MAX_AUTO_PAGES} 批；如需禁止部分提交可加 --multi-page stop）")

        # 等表格渲染成「本物料」的结果再勾选（ag-grid 虚拟滚动，DOM 只渲染可见行）
        first_dn = rows2[0].get("deliveryNumber")
        ok_render, _dom_rows = _wait_filtered_rows_rendered(page, bm, first_dn, len(rows2))
        if not ok_render:
            log(f"物料 {bm} 表格渲染校验未通过，跳过该物料继续本组织下一个")
            _skip_material(bm, "表格渲染校验未通过")
            continue

        # 一次性勾选全部（表头复选框；ag-grid 虚拟滚动只渲染部分行，勾选作用于全部数据行）
        if not _select_all_rows(page, len(rows2)):
            log(f"物料 {bm} 全选结果行失败，跳过该物料继续本组织下一个")
            _skip_material(bm, "全选结果行失败")
            continue

        # 维护送货检验（可能弹确认框 / 已维护提示；提示已维护时点确定后回第一步重筛）
        action, retry = _click_maintain_inspection(page, bm, rows2, tried, retry)
        if action == "restart":
            _release_claim()
            continue
        if action == "hs":
            log(f"物料 {bm} 进入检验表时页面跳转到「HS检验管理」，返回查询页并跳过该物料，继续本组织下一个")
            _mark_hs_skipped(bm)
            goto_query(page, org_code)
            _release_claim()
            continue
        if action == "skip":
            return None, "skip"
        if action == "aborted":
            log(f"物料 {bm} 点「维护送货检验」提示异常，跳过该物料继续本组织下一个")
            _skip_material(bm, "维护送货检验提示异常")
            continue
        log(f"[耗时] 筛选+首查 {t_first - t_attempt:.2f}s / 物料再查+渲染+全选+进检验表 {time.perf_counter() - t_first:.2f}s")

        res_bm, res_reason = _fill_and_submit(bm, rows2, mats[bm], more_pages)
        if res_bm == "continue":
            continue
        return res_bm, res_reason


def fill_only(page, cap, item_code, mats, org_code="INV_X01", set_name=""):
    """调试：按 --org 对应的脚本集，直接打开指定物料的检验表并按要求填值（不提交）。
    优先用未维护行构造参数；若该物料当前只有已维护行，则用其参数打开空白检验表做填表校验（不提交、不落库）。"""
    if item_code not in mats:
        log(f"脚本集「{set_name}」无此物料 {item_code}")
        return
    spec = mats[item_code]
    if spec.get("mode") == "noop":
        log(f"物料 {item_code} 为空操作（不填不提交），无表可填")
        return
    goto_query(page, org_code)
    reset_page1(page)
    ensure_filter_baseline(page)
    restore_required_filters(page, org_code)
    # 按物料编码从/至 筛选后再查：目标物料不在默认结果第 1 页时也能找到它的行
    set_item_filter(page, item_code)
    rows, total, pages = cap.find(page)
    hits = [r for r in rows if (r.get("itemCode") or "").strip() == item_code]
    pending = [r for r in hits if not (r.get("qmsNumber") or "").strip()]
    log(f"按物料编码 {item_code} 再查: 命中 {len(hits)} 行（其中未维护 {len(pending)} 行）/ 接口共 {total or 0} 行 / {pages or 0} 页")
    row = pending[0] if pending else None
    if not row:
        for r in hits:
            log(f"  已维护行: 送货单 {r.get('deliveryNumber')} / qmsNumber {r.get('qmsNumber')} / 创建日期 {r.get('createTime') or r.get('creationDate') or '-'}")
        if not hits:
            log(f"未找到物料 {item_code} 的待检行（库存组织 {org_code}、默认创建日期区间、送货单状态=打开），无法构造页面参数")
            return
        # 调试用途：没有未维护行时，用已维护行的参数直接打开一张空白检验表做填表校验（不提交，不落库）
        row = hits[0]
        log(f"无未维护行：改用已维护行 送货单 {row.get('deliveryNumber')} 的参数直接打开检验表调试（只填表校验，不提交）")
    url = _delivery_form_url(row)
    page.goto(url, wait_until="domcontentloaded")
    # fill_form 内部已按条件等表单就绪，不再固定空等 1.5s
    res = fill_form(page, spec, dry_run=True, submit=False)
    log("结果: " + str(res))


def _collect_orgs_arg(args):
    """命令行方式的 --org：逗号分隔 / 重复给出，去重后返回（默认 INV_X01）。"""
    orgs_arg = []
    for val in (args.org or ["INV_X01"]):
        for org in parse_org_list(val):
            if org not in orgs_arg:
                orgs_arg.append(org)
    return orgs_arg


def _resolve_targets(config, orgs_arg):
    """把组织编码解析成 [(org, set_name, set_obj)]，跳过不需要执行的组织并记日志。"""
    targets = []
    for org in orgs_arg:
        set_name, set_obj, skip_reason = resolve_org(config, org)
        if skip_reason:
            log(skip_reason)
            continue
        targets.append((org, set_name, set_obj))
    return targets


def _log_run_targets(config, targets, args):
    """打印本次运行计划：多组织打印每个组织的上限；单组织打印脚本集来源与物料数。"""
    tabs = int(getattr(args, "parallel_tabs", 1) or 1)
    parallel_note = f"（并行 {tabs} 个标签页）" if tabs > 1 else ""
    if len(targets) > 1:
        limit = "直到没有待处理单据" if not args.max else f"最多 {args.max} 单"
        log(f"本次运行 {len(targets)} 个库存组织（按顺序分配{parallel_note}，每个组织{limit}）: "
            + "、".join(f"{org_display(config, o)}[{n}]" for o, n, _ in targets))
    else:
        org, set_name, set_obj = targets[0]
        log(f"库存组织 {org_display(config, org)} → 脚本集「{set_name}」{parallel_note}"
            f"（来源: {set_obj.get('source', '-')}，物料 {len(set_obj['materials'])} 个）")
    if getattr(args, "loop", False):
        limit = "直到没有待处理单据" if not args.max else f"最多 {args.max} 单"
        log(f"挂机模式: 开启（每轮每个组织{limit}；一轮结束立即进入下一轮，无单或异常时等待 "
            f"{_loop_interval_of(args):g} 秒再查；按 Ctrl+C 或关闭日志窗口停止）")


def _run_org_batch(page, cap, config, targets, args, *, final=True):
    """逐组织执行 one_order：单个组织异常不影响其它组织（多组织时尝试切回查询页）；
    检测到登录失效时自动重新登录并重试当前步骤一次（每组织每单成功前最多一次）。
    打印汇总（final=True 时打印“结束/本次汇总”，挂机模式传 False 打印“本轮汇总”），
    返回 (是否全部组织均无异常, 本轮完成单数)。"""
    summary = []
    total_done = 0
    multi = len(targets) > 1
    for idx, (org, set_name, set_obj) in enumerate(targets, 1):
        mats = set_obj["materials"]
        if multi:
            log(f"===== [{idx}/{len(targets)}] 库存组织 {org_display(config, org)} → 脚本集「{set_name}」（来源: {set_obj.get('source', '-')}，物料 {len(mats)} 个）=====")
        done = 0
        err = ""
        stop_reason = ""
        relogin_used = False   # 本轮组织内已自动重登过一次；成功处理一单后重置
        org_hs_skipped = set()  # 本组织本轮因跳转「HS检验管理」跳过的物料，后续 one_order 复用避免重复撞页
        org_round_skipped = set()  # 本组织本轮填表失败/被其它机器占用而跳过的物料，避免同轮重复撞同一物料
        org_no_data = set()        # 本组织本轮按物料再查无待检数据的物料，同轮不再重复查询
        try:
            while True:
                try:
                    t_goto = time.perf_counter()
                    goto_query(page, org)
                    if page is not None:
                        # 每个查询页只整体清除一次作为基线；挂机多轮/多组织切换时后续只增量修改差异项
                        ensure_filter_baseline(page)
                    log(f"[耗时] 查询页就绪 {time.perf_counter() - t_goto:.2f}s")
                    bm, stop_reason = one_order(page, cap, org, mats, args.dry_run, set_name=set_name,
                                                hs_skipped=org_hs_skipped, round_skipped=org_round_skipped,
                                                no_data_seen=org_no_data,
                                                multi_page=getattr(args, "multi_page", "warn"))
                except Exception as exc:
                    if relogin_used or not _session_looks_expired(page, exc):
                        raise
                    log(f"检测到登录已失效（{type(exc).__name__}: {exc}），自动重新登录后重试当前步骤…")
                    prepare_session(page, args.username, args.password)
                    relogin_used = True
                    continue
                relogin_used = False
                if not bm:
                    # 本轮结束：empty=无待处理单据；skip=按设计跳过；failed=提交未确认成功；aborted=数据/页面异常中止
                    if stop_reason in ("failed", "aborted"):
                        err = {"failed": "最近一单提交未确认成功", "aborted": "流程异常中止"}[stop_reason] + "（详见上方日志与台账）"
                    else:
                        log({"empty": "已无待处理单据，本轮结束", "skip": "本轮结束（按设计跳过）"}.get(stop_reason, "本轮结束"))
                    break
                done += 1
                total_done += 1
                log(f"完成 {done} 单（物料 {bm}）")
                if args.max and done >= args.max:
                    break
        except Exception as exc:
            err = f"{type(exc).__name__}: {exc}"
            try:
                from . import console as _console
                _console.record_error(f"库存组织 {org_display(config, org)} 运行出错", exc)
            except Exception:
                pass
            log(f"库存组织 {org_display(config, org)} 运行出错: {err}")
            failures.record(org, "", err)
            failures.capture_shot(page, f"{org}_error")
            if multi:
                try:
                    goto_query(page, org)
                except Exception:
                    pass
        summary.append((org, set_name, done, err))
        log(f"----- [{idx}/{len(targets)}] {org_display(config, org)} 结束: 完成 {done} 单" + (f"，异常: {err}" if err else "") + " -----")
    if final:
        log("结束")
    log(("本次汇总: " if final else "本轮汇总: ") + "；".join(
        f"{o}[{n}] 完成 {d} 单" + (f"（异常: {e}）" if e else "") for o, n, d, e in summary
    ))
    ok_all = not any(e for *_, e in summary)
    if final:
        notify_run_end(ok_all, "本次运行结束")
    return ok_all, total_done


def _normalize_run_mode(args):
    """统一命令行/界面参数口径（在解析目标后、联网执行前调用）：
    - 挂机模式仅正式提交可用，干跑/调试填表时忽略 --loop 并提示；
    - 干跑不提交，待处理单据不会减少：连续处理（max=0）固定按每个组织 1 单执行，避免反复填同一批单据。"""
    if getattr(args, "loop", False):
        if args.fill_only:
            log("提示: 调试填表不支持挂机模式，已忽略 --loop")
            args.loop = False
        elif args.dry_run:
            log("提示: 挂机模式仅用于正式提交（干跑不提交），已忽略 --loop")
            args.loop = False
    if args.dry_run and not args.fill_only and not args.max:
        log("提示: 干跑模式不提交，待处理单据不会减少，连续处理按每个组织 1 单执行")
        args.max = 1
    if not getattr(args, "loop", False) and getattr(args, "loop_rounds", 0):
        log("提示: --loop-rounds 仅在 --loop 挂机模式下生效，本次按普通运行处理")
    return args


def _loop_interval_of(args):
    """挂机模式等待秒数：取 --loop-interval（缺省 30），非法/过小值夹到 [1, +∞)。"""
    try:
        val = float(getattr(args, "loop_interval", LOOP_IDLE_INTERVAL))
    except (TypeError, ValueError):
        val = LOOP_IDLE_INTERVAL
    if not math.isfinite(val):
        val = LOOP_IDLE_INTERVAL
    return max(LOOP_INTERVAL_MIN, val)


def _loop_rounds_of(args):
    """挂机模式最多运行轮数：取 --loop-rounds（缺省 0=不限制，一直循环直到手动停止）；非法值按 0。"""
    try:
        val = int(getattr(args, "loop_rounds", 0) or 0)
    except (TypeError, ValueError):
        val = 0
    return max(0, val)


def _recover_loop_session(page, args):
    """挂机某轮出现异常后尝试把页面/登录状态恢复到可继续执行；失败只记日志，下一轮继续重试。"""
    try:
        username = getattr(args, "username", credentials.GSC_USER)
        password = getattr(args, "password", credentials.GSC_PASS)
        prepare_session(page, username, password)
    except Exception as exc:
        log(f"挂机尝试恢复会话失败（{type(exc).__name__}: {exc}），{_loop_interval_of(args):g} 秒后继续重试")


def _run_loop(page, cap, config, targets, args, *, sleep_fn=time.sleep, batch_fn=None, recover_fn=None):
    """挂机模式：一轮处理完立即开始下一轮；本轮没有处理任何单据或出现异常时等待后重试；
    一直循环，直到手动停止（日志窗口 Ctrl+C）或关闭窗口/软件。
    sleep_fn / batch_fn / recover_fn 仅用于自检注入，正常运行使用默认实现。"""
    batch = batch_fn or _run_org_batch
    recover = recover_fn or (lambda: _recover_loop_session(page, args))
    interval = _loop_interval_of(args)
    limit = _loop_rounds_of(args)
    round_no = 0
    log("=" * 60)
    log("挂机模式已启动：持续循环运行，直到手动停止或关闭软件")
    log("停止方法：在本日志窗口按 Ctrl+C 手动停止；或直接关闭本日志窗口 / 关闭软件")
    if limit:
        log(f"挂机轮数上限：{limit} 轮（达到后自动正常结束）")
    log(f"轮询间隔：无待处理单据时等待 {min(interval, IDLE_WAIT_CAP):g} 秒再查；出现异常时从 {interval:g} 秒起指数退避（最长 16 倍）；有处理则立即开始下一轮")
    log("=" * 60)
    _set_console_title("美的送货检验 · 挂机运行中（Ctrl+C 或关闭窗口停止）")
    err_streak = 0
    try:
        while True:
            round_no += 1
            log(f"===== 挂机第 {round_no} 轮开始 {time.strftime('%H:%M:%S')} =====")
            t0 = time.time()
            try:
                ok, done = batch(page, cap, config, targets, args, final=False)
            except KeyboardInterrupt:
                raise
            except Exception as exc:
                ok, done = False, 0
                try:
                    from . import console as _console
                    _console.record_error(f"挂机第 {round_no} 轮异常中止", exc)
                except Exception:
                    pass
                log(f"挂机第 {round_no} 轮异常中止: {type(exc).__name__}: {exc}（挂机不会退出）")
            cost = time.time() - t0
            reached_limit = bool(limit and round_no >= limit)
            if ok and done > 0:
                tail = "已达到设定轮数，结束" if reached_limit else "立即开始下一轮"
                log(f"挂机第 {round_no} 轮完成 {done} 单（用时 {cost:.1f} 秒），{tail}")
            elif ok:
                idle_wait = min(interval, IDLE_WAIT_CAP)
                tail = "已达到设定轮数，结束" if reached_limit else f"{idle_wait:g} 秒后自动再查"
                log(f"挂机第 {round_no} 轮没有待处理单据（用时 {cost:.1f} 秒），{tail}")
            else:
                err_wait = min(interval * (2 ** min(err_streak, 4)), max(interval * 16, interval))
                extra = f"（本轮完成 {done} 单）" if done else ""
                tail = "已达到设定轮数，结束" if reached_limit else f"{err_wait:g} 秒后重试（挂机不会退出）"
                log(f"挂机第 {round_no} 轮存在异常{extra}（用时 {cost:.1f} 秒），{tail}")
            if reached_limit:
                log(f"挂机已达到设定轮数 {limit} 轮，自动正常结束")
                break
            if not ok:
                recover()
                err_streak += 1
                sleep_fn(min(interval * (2 ** min(err_streak - 1, 4)), max(interval * 16, interval)))
            elif done == 0:
                err_streak = 0
                sleep_fn(min(interval, IDLE_WAIT_CAP))
            else:
                err_streak = 0
    except KeyboardInterrupt:
        log(f"已手动停止挂机（共进入 {round_no} 轮），本次挂机结束")
        raise
    finally:
        _set_console_title("美的送货检验 · 运行日志")
