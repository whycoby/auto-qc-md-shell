# -*- coding: utf-8 -*-
"""只读打开检验表 / 抓取平台计量项目（规格编辑器与 --dump-items 使用）。"""
from __future__ import annotations

import time
from urllib.parse import urlencode

from gsc_common import DELIVERY_STATUS_LABELS, normalize_delivery_status

from .console import log
from .constants import FORM_HASH
from .dialogs import dismiss_dialogs, wait_for_condition
from .form import JS_FIND_MEASURE_TABLE
from .history import find_inspection_url_in_history
from .query import (ensure_filter_baseline, goto_query, reset_page1, restore_required_filters,
                    set_item_filter)

def _delivery_form_url(row):
    """由查询接口的送货单行拼出该行的检验表 URL。
    平台字段缺失时给出明确报错（列出缺失字段），不再抛裸 KeyError。"""
    required = ("vendorCode", "organizationId", "organizationCode", "itemCode",
                "deliveryQuantity", "barcodeNumber", "deliveryHeaderId")
    missing = [k for k in required if row.get(k) in (None, "")]
    if missing:
        raise RuntimeError("平台返回的送货单缺少字段: " + "、".join(missing)
                           + f"（deliveryNumber={row.get('deliveryNumber')!r} itemCode={row.get('itemCode')!r}）")
    q = {
        "supplierCode": row.get("vendorCode"),
        "orgId": str(row.get("organizationId")),
        "organizationCode": row.get("organizationCode"),
        "itemCode": row.get("itemCode"),
        "batchQty": str(row.get("deliveryQuantity")),
        "language": "ZH_CN",
        "barcodeNumber": row.get("barcodeNumber"),
        "deliveryHeaderId": str(row.get("deliveryHeaderId")),
        "buOrgId": str(row.get("buOrgId") or ""),
        "itemReportSubmitCount": str(row.get("itemReportSubmitCount") or 0),
        "pageSource": "DeliveryOrderQuery",
        "orgName": row.get("orgName") or "",
    }
    return "https://gsc.midea.com/gn/gsc.html" + FORM_HASH + "?" + urlencode(q)


_INSPECTION_READY_JS = "() => {\n" + JS_FIND_MEASURE_TABLE + r"""
  if (findMeasureTable()) return true;
  return [...document.querySelectorAll('main table')].some(t =>
    t.offsetParent && t.querySelectorAll('tbody tr td').length > 0);
}"""


def _wait_inspection_table_ready(page, timeout_s=2.0, poll_ms=120):
    """等检验表（计量表或计数/外观表）渲染出来，出现即返回；不等固定时长。
    优先用浏览器内 wait_for_function 条件等待；无该接口的测试替身自动回退 evaluate 轮询。"""
    return wait_for_condition(page, _INSPECTION_READY_JS, timeout_s)


def _open_inspection_url(page, url, timeout_s=15):
    """导航到 URL 并确认停在了检验表页面（而不是登录页/其它页）。"""
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=60000)
    except Exception as exc:
        log(f"打开检验表 URL 出错: {type(exc).__name__}: {exc}")
        return False
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if FORM_HASH in page.url:
            break
        page.wait_for_timeout(150)
    if FORM_HASH not in page.url:
        log(f"未进入检验表页面（当前地址: {page.url[:120]}）")
        return False
    # 条件就绪替代固定 1200ms：表格一出现立即返回，由后续抓取循环继续等计量行。
    _wait_inspection_table_ready(page, timeout_s=2.0)
    dismiss_dialogs(page)
    return True


def _query_inspection_hits(page, cap, item_code, org_code, status_code, tried):
    """按需更新必填条件（送货单状态=status_code，其余已相同的条件不动）并按物料编码筛选查找。
    返回 (命中本物料的行, 其中未维护的行)；本次统计追加到 tried 供结果说明。"""
    st_label = DELIVERY_STATUS_LABELS[status_code]
    restore_required_filters(page, org_code, status=status_code)
    set_item_filter(page, item_code)
    q_rows, total, pages = cap.find(page)
    q_hits = [r for r in q_rows if (r.get("itemCode") or "").strip() == item_code]
    q_pending = [r for r in q_hits if not (r.get("qmsNumber") or "").strip()]
    tried.append({
        "status": status_code, "label": st_label,
        "hits": len(q_hits), "pending": len(q_pending), "total": total or 0,
    })
    log(f"查询页按物料编码 {item_code}（送货单状态={st_label}）查找: 命中 {len(q_hits)} 行（未维护 {len(q_pending)} 行）/ 接口共 {total or 0} 行 / {pages or 0} 页")
    return q_hits, q_pending


def open_inspection_page(page, cap, item_code, org_code, use_history=True, delivery_status="OPEN"):
    """只打开指定库存组织下某物料的检验表页面（不填值、不点提交、不写台账）。
    打开顺序：
      1) Chrome 历史记录里「该组织 + 该物料」最近一次的检验表 URL（直接打开，不查询；历史链接不区分送货单状态）；
      2) 历史没有（或打开失败）：进入查询页，按所选组织、送货单状态（默认 打开，可指定 关闭/取消）恢复必填条件
         → 物料编码从/至筛选 → 查找，取命中行（优先未维护行；否则已维护行）的参数拼检验表 URL 打开。
         送货单状态=打开 查不到数据时，自动把送货单状态改为 关闭 再查一次；两次都无结果才返回失败。
    返回 dict：{ok, method(history/query/""), org, item, url, deliveryNumber, qmsNumber,
              deliveryStatus, deliveryStatusLabel, triedStatuses, statusFallback, notFound, error}。"""
    item_code = (item_code or "").strip()
    org_code = (org_code or "").strip()
    try:
        status_code = normalize_delivery_status(delivery_status)
    except ValueError as exc:
        status_code = "OPEN"
        res = {
            "ok": False, "method": "", "org": org_code, "item": item_code, "url": "",
            "deliveryNumber": "", "qmsNumber": "", "deliveryStatus": status_code,
            "deliveryStatusLabel": DELIVERY_STATUS_LABELS[status_code], "error": str(exc),
        }
        log(res["error"])
        return res
    status_label = DELIVERY_STATUS_LABELS[status_code]
    res = {
        "ok": False, "method": "", "org": org_code, "item": item_code, "url": "",
        "deliveryNumber": "", "qmsNumber": "", "deliveryStatus": status_code,
        "deliveryStatusLabel": status_label, "error": "",
    }
    if not item_code or not org_code:
        res["error"] = "缺少物料编码或库存组织。"
        return res

    if use_history:
        hit = find_inspection_url_in_history(item_code, org_code)
        if hit:
            log(f"历史记录命中: 物料 {item_code} / {org_code}（{hit.get('visited_at') or '访问时间未知'}，{hit.get('source', '')}）")
            if _open_inspection_url(page, hit["url"]):
                res.update(
                    ok=True, method="history", url=page.url,
                    deliveryNumber=hit.get("barcodes", ""), qmsNumber="",
                    history_source=hit.get("source", ""),
                    history_visited_at=hit.get("visited_at", ""),
                )
                log("已打开检验表（历史记录）: " + page.url[:150])
                return res
            log("历史记录里的检验表链接未能进入检验表，改用查询页定位")
        else:
            log(f"Chrome 历史记录中没有 {item_code} / {org_code} 的检验表链接，改用查询页定位")

    # 回退：查询页按物料编码从/至筛选 → 查找 → 取命中行参数拼 URL 打开。
    # 送货单状态=打开 查不到数据时，自动改用 送货单状态=关闭 再查一次；两次都无结果才算失败。
    goto_query(page, org_code)
    reset_page1(page)
    ensure_filter_baseline(page)
    tried = []
    hits, pending = _query_inspection_hits(page, cap, item_code, org_code, status_code, tried)
    if not hits and status_code == "OPEN":
        log(f"送货单状态=打开 未查到 {item_code} 的数据，自动改用 送货单状态=关闭 再查一次")
        status_code = "CLOSED"
        status_label = DELIVERY_STATUS_LABELS[status_code]
        res["deliveryStatus"] = status_code
        res["deliveryStatusLabel"] = status_label
        res["statusFallback"] = True
        hits, pending = _query_inspection_hits(page, cap, item_code, org_code, status_code, tried)
    res["triedStatuses"] = tried
    if not hits:
        res["notFound"] = True
        if len(tried) > 1:
            labels_text = "、".join(t["label"] for t in tried)
            res["error"] = (
                f"历史记录里没有该物料的检验表链接；查询页按物料编码 {item_code} 筛选，"
                f"送货单状态 {labels_text} 均无结果"
                f"（库存组织 {org_code}、默认创建日期范围内无此物料的送货单）。"
            )
        else:
            res["error"] = (
                f"历史记录里没有该物料的检验表链接；查询页按物料编码 {item_code} 筛选也无结果"
                f"（库存组织 {org_code}、送货单状态={status_label}、默认创建日期范围内无此物料的送货单）。"
            )
        log(res["error"])
        return res
    row = pending[0] if pending else hits[0]
    if not pending:
        log(f"无未维护行，改用已维护行 送货单 {row.get('deliveryNumber')} 的参数打开检验表（仅打开页面）")
    url = _delivery_form_url(row)
    if not _open_inspection_url(page, url):
        res["error"] = f"已拼出检验表链接但未能进入检验表页面（当前地址: {page.url[:120]}）。"
        return res
    res.update(
        ok=True, method="query", url=page.url,
        deliveryNumber=str(row.get("deliveryNumber") or ""),
        qmsNumber=str(row.get("qmsNumber") or ""),
    )
    log("已打开检验表（查询页定位）: " + page.url[:150])
    return res


_PLATFORM_ITEMS_JS = "() => {\n" + JS_FIND_MEASURE_TABLE + r"""
  const clean = s => (s || '').replace(/\u00a0/g, ' ').replace(/\s+/g, ' ').trim();
  const tables = [...document.querySelectorAll('main table')].filter(t => t.offsetParent);
  const target = findMeasureTable();
  let metering = null, otherItems = 0;
  for (const t of tables) {
    const trs = [...t.querySelectorAll('tbody tr')].filter(tr => tr.querySelectorAll('td').length > 0);
    if (!trs.length) continue;
    const tds0 = trs[0].querySelectorAll('td');
    if (t === target) {
      const wrap = t.closest('.ivu-table-wrapper') || t.parentElement;
      let headers = [];
      if (wrap) headers = [...wrap.querySelectorAll('.ivu-table-header th, thead th')].map(th => clean(th.innerText));
      if (!headers.length) headers = [...t.querySelectorAll('th')].map(th => clean(th.innerText));
      const rows = trs.map((tr, i) => {
        const tds = [...tr.querySelectorAll('td')];
        const cell = j => {
          if (!tds[j]) return '';
          const txt = clean(tds[j].innerText);
          if (txt) return txt;
          const inp = tds[j].querySelector('input, textarea');
          return inp ? clean(inp.value || '') : '';
        };
        return {
          row: i + 1, category: cell(0), name: cell(1), unit: cell(2), level: cell(3),
          tool: cell(4), inspectionLevel: cell(5), sampleQty: cell(6),
          min: cell(9), max: cell(10), base: cell(11), standard: cell(17),
          inputs: tds.slice(12, 17).filter(td => td.querySelector('input')).length,
          cells: tds.map((_, j) => cell(j))
        };
      });
      metering = {headers, rows};
    } else if (tds0.length < 18) {
      otherItems += trs.length;
    }
  }
  return {metering, otherItems};
}"""


def dump_platform_items(page, cap, item_code, org_code, use_history=True, delivery_status="OPEN"):
    """只读：打开某物料检验表并读取「计量检验」项目与顺序（不填值、不提交、不写台账）。
    返回 payload：ok/org/item/fetched_at/method/url/deliveryNumber/qmsNumber/deliveryStatus/
    deliveryStatusLabel/count/otherCount/headers/items/note/error。"""
    status_code = normalize_delivery_status(delivery_status)
    payload = {
        "ok": False, "org": org_code, "item": item_code,
        "fetched_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "method": "", "url": "", "deliveryNumber": "", "qmsNumber": "",
        "deliveryStatus": status_code,
        "deliveryStatusLabel": DELIVERY_STATUS_LABELS[status_code],
        "count": 0, "otherCount": 0, "headers": [], "items": [], "note": "", "error": "",
    }
    res = open_inspection_page(page, cap, item_code, org_code,
                               use_history=use_history, delivery_status=status_code)
    for k in ("method", "url", "deliveryNumber", "qmsNumber", "deliveryStatus",
              "deliveryStatusLabel", "error", "notFound", "statusFallback", "triedStatuses"):
        if k in res and res[k] not in (None, ""):
            payload[k] = res[k]
    if not res.get("ok"):
        payload["error"] = str(res.get("error") or "无法打开该物料的检验表")
        return payload
    # 等计量检验表渲染；无计量行时最多等 1.2 秒确认是否只有计数/外观表（submit_only 物料）
    deadline = time.time() + 15
    data = None
    t_wait = None
    while time.time() < deadline:
        try:
            dismiss_dialogs(page)
            data = page.evaluate(_PLATFORM_ITEMS_JS)
        except Exception:
            data = None
        if data:
            met = data.get("metering") or {}
            if met.get("rows"):
                break
            if (data.get("otherItems") or 0) > 0:
                if t_wait is None:
                    t_wait = time.time()
                elif time.time() - t_wait >= 1.2:
                    break
        page.wait_for_timeout(150)
    data = data or {}
    met = data.get("metering") or {}
    items = met.get("rows") or []
    payload.update(
        ok=True,
        headers=met.get("headers") or [],
        items=items,
        count=len(items),
        otherCount=int(data.get("otherItems") or 0),
    )
    if not items:
        if payload["otherCount"]:
            payload["note"] = f"该物料检验表无计量检验行（平台共 {payload['otherCount']} 项计数/外观项目，不占行规格）"
        else:
            payload["note"] = "未在页面上找到检验项目表（页面可能未加载完成或结构已变化）"
    log(f"平台计量检验项目: 物料 {item_code} 共 {payload['count']} 项计量 / {payload['otherCount']} 项计数或外观"
        + (f"（{payload['note']}）" if payload["note"] else ""))
    return payload


def run_with_org_fallback(fetch_one, org_codes, item_code, cancel_event=None):
    """按 org_codes 顺序拉取同一物料；仅当前组织明确“没找到”（notFound）才查下一个关联组织。
    fetch_one(org) 只负责查单个组织并返回 payload dict（同步函数）。
    任一组织找到立即返回，并标注 requested_org（首个组织）与 orgs_tried；
    登录/网络/页面异常等非 notFound 失败不跨组织回退，保留真实错误。
    全部组织都没找到时返回带汇总说明的 notFound 结果；中途遇非 notFound 失败则返回该失败结果。"""
    orgs = []
    for raw in (org_codes or []):
        code = str(raw or "").strip()
        if code and code not in orgs:
            orgs.append(code)
    if not orgs:
        raise RuntimeError("未指定可拉取的库存组织。")
    item = str(item_code or "").strip()
    requested = orgs[0]
    tried = []
    for idx, org in enumerate(orgs):
        if cancel_event is not None and cancel_event.is_set():
            raise RuntimeError("已取消拉取平台计量项目。")
        tried.append(org)
        payload = fetch_one(org)
        if not isinstance(payload, dict):
            raise RuntimeError("平台返回的计量项目结果格式异常。")
        if payload.get("ok"):
            out = dict(payload)
            if len(tried) > 1 or org != requested:
                out["requested_org"] = requested
                out["orgs_tried"] = tried
            return out
        not_found = bool(payload.get("notFound"))
        if not_found and idx < len(orgs) - 1:
            continue
        out = dict(payload)
        if len(tried) > 1:
            out["requested_org"] = requested
            out["orgs_tried"] = tried
            if not_found:
                base = str(payload.get("error") or "未找到该物料的送货单")
                out["org"] = requested
                out["error"] = (
                    f"关联库存组织 {'、'.join(tried)} 均未找到该物料的送货单（{base}）")
            else:
                prev = "、".join(tried[:-1])
                base = str(payload.get("error") or "拉取失败")
                out["error"] = f"在组织 {prev} 未找到该物料的送货单；改查 {org} 时拉取失败：{base}"
        return out
    raise RuntimeError("未指定可拉取的库存组织。")  # pragma: no cover
