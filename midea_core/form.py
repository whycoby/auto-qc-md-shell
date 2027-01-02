# -*- coding: utf-8 -*-
"""检验表页面：表格定位、弹窗关闭、逐行填值（NA/随机值/固定值）、校验与提交结果判定。"""
from __future__ import annotations

import math
import random
import re
import time

from .browser import _gsc_route
from .config import batch_no, inspector_name
from .console import log
from .constants import FORM_HASH, QUERY_HASH
from .dialogs import (dismiss_dialogs, fill_bounded, focus_bounded, input_value_bounded,
                      safe_click, wait_for_condition)

JS_FIND_MEASURE_TABLE = r"""
const findMeasureTable = () => {
  const ts = [...document.querySelectorAll('main table')].filter(t => t.offsetParent);
  for (const x of ts) {
    const tr0 = x.querySelector('tbody tr');
    if (!tr0) continue;
    const td = tr0.querySelectorAll('td');
    if (td.length >= 18 && td[7] && td[7].querySelector('.m-select, .m-select-selection, .m-select-input')) return x;
  }
  return null;
};
"""


def pick_table(page):
    """在页面所有可见 table 中找检验表：首行 >= 18 列且 td8 含 m-select。"""
    idx = page.evaluate(
        "() => {\n" + JS_FIND_MEASURE_TABLE + r"""
             const t = findMeasureTable();
             if (!t) return -1;
             return [...document.querySelectorAll('main table')].filter(x => x.offsetParent).indexOf(t);
           }"""
    )
    if idx < 0:
        raise RuntimeError("未找到检验项目表格")
    return page.locator("main table:visible").nth(idx)


_JS_FILL_HEADER = r"""(vals) => {
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
  const out = {};
  for (const label of Object.keys(vals)) {
    const item = [...document.querySelectorAll('main .m-form-item')].find(
      el => el.offsetParent && (el.innerText || '').includes(label));
    if (!item) { out[label] = null; continue; }
    const inp = [...item.querySelectorAll('input')].find(i => i.type !== 'hidden' && i.offsetParent !== null);
    if (!inp) { out[label] = null; continue; }
    inp.focus();
    setter.call(inp, vals[label]);
    inp.dispatchEvent(new Event('input', {bubbles: true}));
    inp.dispatchEvent(new Event('change', {bubbles: true}));
    out[label] = String(inp.value || '');
  }
  try { if (document.activeElement && document.activeElement.blur) document.activeElement.blur(); } catch (e) {}
  return out;
}"""


def fill_header_fields(page, inspector, batch_text):
    """一次 evaluate 写「检验员」「批次信息」两个表头输入框并回读；任一不符时回退逐字段 fill_by_label。
    返回 {"检验员": 值, "批次信息": 值}。"""
    dismiss_dialogs(page)
    want = {"检验员": str(inspector), "批次信息": str(batch_text)}
    res = None
    try:
        res = page.evaluate(_JS_FILL_HEADER, want)
    except Exception:
        res = None
    if isinstance(res, dict) and all(str(res.get(k) or "") == v for k, v in want.items()):
        return {k: str(res.get(k)) for k in want}
    return {
        "检验员": fill_by_label(page, "检验员", want["检验员"]),
        "批次信息": fill_by_label(page, "批次信息", want["批次信息"]),
    }


def fill_by_label(page, label, value):
    dismiss_dialogs(page)
    item = page.locator("main .m-form-item:visible").filter(has_text=label).first
    inp = item.locator("input:not([type=hidden])").first
    if not safe_click(page, inp, f"{label}输入框", timeout=2500):
        focus_bounded(inp, timeout_ms=2500)
    fill_bounded(inp, value, timeout_ms=2500)
    return input_value_bounded(inp, timeout_ms=2500)


MODAL_OK_LABELS = ("确定", "确认", "我知道了", "知道了", "关闭")


MODAL_MAX_CLOSE = 4


CONST_MODAL_WAIT_S = 1.5
# 首个固定值行未出现提示框时，后续固定值行只短等一下（提示框若出现仍会即时应答，不再每行干等 1.5 秒）
CONST_MODAL_WAIT_SHORT_S = 0.25


_VISIBLE_MODAL_JS = r"""() => [...document.querySelectorAll('.m-modal')].some(m => {
  const r = m.getBoundingClientRect(); const s = getComputedStyle(m);
  return r.width > 0 && r.height > 0 && s.display !== 'none' && s.visibility !== 'hidden';
})"""


class HsInspectionRedirect(RuntimeError):
    """进入/填写检验表过程中，页面被平台跳转到「HS检验管理」页面。"""


HS_PAGE_TEXT = "HS检验管理"


_HS_URL_RE = re.compile(
    r"(?i)hs(?:inspect|check|manage|quality|report|pc)|(?:^|[/_-])hs(?:[/_-]|$)"
)


_HS_PAGE_DETECT_JS = r"""
  const __hsVis = (el) => {
    if (!el || !el.getBoundingClientRect) return false;
    const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.display !== 'none' && s.visibility !== 'hidden';
  };
  const __isHsPage = () => {
    const norm = (s) => (s || '').replace(/\s+/g, '');
    if (document.querySelector('#queryMain')) return false;   // 查询页不是 HS 页
    const ts = [...document.querySelectorAll('main table')].filter(t => t.offsetParent);
    for (const t of ts) {
      const tr = t.querySelector('tbody tr');
      if (tr && tr.querySelectorAll('td').length >= 18
          && tr.querySelectorAll('td')[7].querySelector('.m-select, .m-select-selection, .m-select-input')) {
        return false;   // 正常检验表仍在，不是 HS 页
      }
    }
    if ([...document.querySelectorAll('main .m-form-item')].some(el => __hsVis(el)
        && (el.innerText || '').includes('检验员'))) return false;
    if (norm(document.title || '').includes('HS检验管理')) return true;
    const main = document.querySelector('main');
    if (main && norm(main.innerText || '').includes('HS检验管理')) return true;
    const sels = ['main h1', 'main h2', 'main h3', 'h1', 'h2',
      '.m-breadcrumb', '.page-title', '.m-page-header', '.m-tabs-tab-active'];
    for (const sel of sels) {
      for (const el of document.querySelectorAll(sel)) {
        if (__hsVis(el) && norm(el.innerText || '').includes('HS检验管理')) return true;
      }
    }
    return false;
  };
"""


_HS_PAGE_JS = "() => {\n" + _HS_PAGE_DETECT_JS + "\n  return __isHsPage();\n}"


def is_hs_inspection_page(page):
    """当前页面是否已跳到平台「HS检验管理」页：优先看 hash 路由，再兜底看标题/页面可见正文。"""
    try:
        url = page.url or ""
    except Exception:
        url = ""
    if QUERY_HASH not in url:
        route = _gsc_route(url)
        if route and _HS_URL_RE.search(route):
            return True
    try:
        return bool(page.evaluate(_HS_PAGE_JS))
    except Exception:
        return False


def _visible_modals(page):
    """当前可见的 .m-modal 列表（按 DOM 顺序，最后一个在最上层）：[{text, buttons}]。"""
    try:
        return page.evaluate(
            r"""() => [...document.querySelectorAll('.m-modal')].filter(m => {
                 const r = m.getBoundingClientRect(); const s = getComputedStyle(m);
                 return r.width > 0 && r.height > 0 && s.display !== 'none' && s.visibility !== 'hidden';
               }).map(m => ({
                 text: (m.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 140),
                 buttons: [...m.querySelectorAll('button')].filter(b => {
                   const r = b.getBoundingClientRect();
                   return r.width > 0 && r.height > 0;
                 }).map(b => (b.innerText || '').trim()),
               }))"""
        ) or []
    except Exception:
        return []


def _modal_ok_button(buttons):
    """在白名单里按优先级找按钮：返回 (原始按钮文本, 规范化名称) 或 (None, None)。
    规范化 = 去掉全部空白（兼容按钮字间被插入空格的渲染，如「确 定」）。"""
    squeezed = [re.sub(r"\s+", "", b or "") for b in buttons]
    for want in MODAL_OK_LABELS:
        for raw, sq in zip(buttons, squeezed):
            if sq == want:
                return raw, want
    return None, None


def _click_modal_button(page, raw_label, norm_label):
    """点最上层可见 m-modal 里的目标按钮：先 Playwright 点击；失败再关遮挡框并用 JS 直接触发。"""
    pat = re.compile(r"^\s*" + r"\s*".join(re.escape(ch) for ch in norm_label) + r"\s*$")
    try:
        btn = page.locator(".m-modal:visible").last.locator("button:visible").filter(has_text=pat).first
        btn.click(timeout=2500)
        return True
    except Exception:
        pass
    # 仍被遮挡/不稳：关掉遮挡框后用 JS 直接触发最上层提示框里的同名按钮
    dismiss_dialogs(page)
    try:
        return bool(page.evaluate(
            r"""([want, raw]) => {
                 const ms = [...document.querySelectorAll('.m-modal')].filter(m => {
                   const r = m.getBoundingClientRect(); const s = getComputedStyle(m);
                   return r.width > 0 && r.height > 0 && s.display !== 'none' && s.visibility !== 'hidden';
                 });
                 const m = ms[ms.length - 1];
                 if (!m) return false;
                 const sq = s => (s || '').replace(/\s+/g, '');
                 const bs = [...m.querySelectorAll('button')];
                 const b = bs.find(x => (x.innerText || '').trim() === raw)
                        || bs.find(x => sq(x.innerText) === want);
                 if (!b) return false;
                 b.click();
                 return true;
               }""",
            [norm_label, raw_label],
        ))
    except Exception:
        return False


def _wait_modals_gone(page, timeout_s=1.2, prev_count=None):
    """点完按钮后等“被点的那个”提示框退场（动画/接口返回）。
    prev_count: 点击前可见 .m-modal 数；页面同时叠着多个时，只要数量减少即视为已关闭；
    不传则要求全部消失。返回是否已退场。"""
    def count_now():
        try:
            return len(_visible_modals(page))
        except Exception:
            return 0

    def is_done(cur):
        return cur == 0 if prev_count is None else cur < prev_count

    cur = count_now()
    if is_done(cur):
        return True
    if prev_count is None:
        js = r"""() => [...document.querySelectorAll('.m-modal')].every(m => {
          const r = m.getBoundingClientRect(); const s = getComputedStyle(m);
          return !(r.width > 0 && r.height > 0 && s.display !== 'none' && s.visibility !== 'hidden');
        })"""
    else:
        js = r"""() => {
          const n = [...document.querySelectorAll('.m-modal')].filter(m => {
            const r = m.getBoundingClientRect(); const s = getComputedStyle(m);
            return r.width > 0 && r.height > 0 && s.display !== 'none' && s.visibility !== 'hidden';
          }).length;
          return n < %d;
        }""" % max(0, int(prev_count))
    wait_for_condition(page, js, timeout_s)
    return is_done(count_now())


def dismiss_modal(page, wait_ms=0, wait_s=0.0):
    """处理填表过程中弹出的业务提示框（.m-modal，如固定值行 500×5 触发的“填写数据一样”）。
    - wait_ms: 调用后先固定等这么久（旧调用兼容）；
    - wait_s: 最多等这么久让首个提示框出现（条件等待，出现即处理，不空等到满）；没有则到时返回 False；
    - wait_s 只约束“等首个提示框出现”；关掉一个后马上复查是否还有已出现的提示框：
      有就接着关，没有就立即返回，不再固定等链式提示；
    - 先关掉可能盖在上面的「重点事项待办」等 md-dialog（z-index 比 m-modal 高），否则确定按钮点不到；
    - 只点白名单按钮（确定/确认/我知道了/知道了/关闭），绝不点取消类；弹窗存在但没有白名单按钮时
      只记日志并保持原样返回，留给调用方/人工处理；
    - 同一时刻可能叠着多个提示框，关掉一个后继续查，最多连续关 MODAL_MAX_CLOSE 个；
    - 返回是否至少关掉了一个提示框。"""
    closed = 0
    try:
        if wait_ms:
            page.wait_for_timeout(wait_ms)
        deadline = time.time() + max(wait_s or 0.0, 0.0)
        while True:
            dismiss_dialogs(page)
            mods = _visible_modals(page)
            if not mods:
                remain = deadline - time.time()
                if remain <= 0:
                    return bool(closed)
                # 等提示框出现：wait_for_function 命中即返回，避免 100ms 轮询空耗
                if not wait_for_condition(page, _VISIBLE_MODAL_JS, remain):
                    dismiss_dialogs(page)
                    if not _visible_modals(page):
                        return bool(closed)
                continue
            top = mods[-1]
            txt = (top.get("text") or "")[:70]
            btns = top.get("buttons") or []
            raw, norm = _modal_ok_button(btns)
            if not raw:
                log(f"提示框无可点按钮(需 {'/'.join(MODAL_OK_LABELS)} 之一): 按钮={btns[:6]} 文本={txt[:60]}")
                return bool(closed)
            ok = _click_modal_button(page, raw, norm)
            gone = _wait_modals_gone(page, 1.2, len(mods))
            note = "" if gone else ("（已点击但弹窗未消失）" if ok else "（点击失败）")
            log(f"已关闭提示[{norm}]: {txt[:60]}{note}")
            if not gone:
                return bool(closed or ok)
            closed += 1
            if closed >= MODAL_MAX_CLOSE:
                return True
            # 关掉后立即继续：马上复查是否还有已出现的提示框（有则继续关，没有则立刻返回）；
            # 稍晚才出现的提示框由下一步的 dismiss_dialogs/dismiss_modal 兜底处理。
            deadline = time.time()
    except Exception as e:
        log("关闭提示失败: " + str(e)[:80])
        return bool(closed)


def gen_value(spec):
    """按 (hi-lo)*Rnd+lo 生成数值并保证结果字符长度不超过 length。
    区间含负数时为负号预留 1 个字符；整数部分位数超过 length 时直接抛 ValueError
    （旧实现截断文本会让返回值落到区间外，例如 hi=1234/length=2 得到 "12"）。"""
    hi, lo, ln = spec["hi"], spec["lo"], spec["length"]
    ln = max(1, min(12, int(ln)))
    negative = lo < 0 or hi < 0
    sign_chars = 1 if negative else 0
    digits = len(str(abs(int(hi))))
    if digits + sign_chars > ln:
        raise ValueError(f"位数 length={ln} 无法表示数值区间 [{lo}, {hi}]（整数部分至少需 {digits + sign_chars} 位）")
    decimals = max(0, ln - digits - 1 - sign_chars)
    raw = lo + (hi - lo) * random.random()
    scale = 10 ** decimals
    val = math.floor(raw * scale) / scale
    if val == 0:
        val = 0.0
    text = f"{val:.{decimals}f}"
    if len(text) > ln:
        if negative and ln <= sign_chars:
            raise ValueError(f"位数 length={ln} 无法表示含负号的数值区间 [{lo}, {hi}]")
        text = text[:ln]
        if text.endswith("."):
            text = text[:-1]
        if text in ("", "-"):
            raise ValueError(f"位数 length={ln} 无法表示含负号的数值区间 [{lo}, {hi}]")
    return text


JS_PICK_NA_ROWS = "async (rowNos) => {\n" + JS_FIND_MEASURE_TABLE + r"""
  const sleep = (ms) => new Promise(r => setTimeout(r, ms));
  const waitFor = async (fn, tries, ms) => {
    for (let i = 0; i < tries; i++) {
      const v = fn();
      if (v) return v;
      await sleep(ms);
    }
    return fn();
  };
  const table = findMeasureTable();
  if (!table) return {ok: false, row: rowNos[0], err: 'no table'};
  const pickOne = async (rowNo) => {
    const tb = findMeasureTable();
    if (!tb) return {ok: false, row: rowNo, err: 'no table'};
    const tr = tb.querySelectorAll('tbody tr')[rowNo - 1];
    if (!tr) return {ok: false, row: rowNo, err: 'no row'};
    const cell = tr.querySelector('td:nth-child(8)');
    const wrap = cell && cell.querySelector('.m-select');
    if (!wrap) return {ok: false, row: rowNo, err: 'no select'};
    const dd = () => wrap.querySelector('.m-select-dropdown');
    const ddOpen = () => !!(dd() && dd().offsetParent !== null);
    const valOf = () => {
      const v = wrap.querySelector('.m-select-selected-value');
      if (!v || v.offsetParent === null) return '';
      return v.innerText.replace(/\s+/g, ' ').trim();
    };
    const sel = wrap.querySelector('.m-select-selection');
    for (let attempt = 1; attempt <= 3; attempt++) {
      if (valOf() === 'NA' && !ddOpen()) return {ok: true, row: rowNo, attempt, already: true};
      if (ddOpen()) { sel.click(); await waitFor(() => !ddOpen(), 20, 10); }
      sel.click();
      const opened = await waitFor(ddOpen, 80, 15);
      if (!opened) continue;
      const opt = await waitFor(() => [...wrap.querySelectorAll('.m-select-dropdown li.m-select-item')]
        .find(li => li.offsetParent !== null && li.innerText.trim() === 'NA'), 80, 15);
      if (!opt) {
        if (ddOpen()) { sel.click(); await waitFor(() => !ddOpen(), 20, 10); }
        continue;
      }
      opt.click();
      const done = await waitFor(() => valOf() === 'NA' && !ddOpen(), 80, 15);
      if (done) return {ok: true, row: rowNo, attempt};
    }
    return {ok: false, row: rowNo, err: 'val=' + JSON.stringify(valOf()) + ' ddOpen=' + ddOpen()};
  };
  const results = [];
  for (const rowNo of rowNos) {
    const r = await pickOne(rowNo);
    if (!r.ok) return {ok: false, row: r.row, err: r.err, results};
    results.push(r);
  }
  return {ok: true, results};
}
"""


def gen_row_values(spec, n=5):
    """为同一数值行生成 n 个互不相同的测量值（区间内可取的值不足时允许重复，最多重抽 20 次）。
    避免 5 格出现相同值触发平台「填写数据一样 / 疑似数据作假」提示。"""
    vals = []
    for _ in range(int(n)):
        v = gen_value(spec)
        for _try in range(200):
            if v not in vals:
                break
            v = gen_value(spec)
        vals.append(v)
    return vals


def js_pick_na_rows(page, row_nos):
    """批量在连续多行的 td8 下拉里选 NA：一次 evaluate 顺序处理，逐行校验值与收起状态；
    任一行失败抛 RuntimeError 并指出具体行号。"""
    rows = [int(r) for r in row_nos]
    if not rows:
        return
    dismiss_dialogs(page)
    res = page.evaluate(JS_PICK_NA_ROWS, rows) or {}
    if not res.get("ok"):
        row = res.get("row", rows[0])
        raise RuntimeError(f"第 {row} 行 NA 选择失败: {res.get('err', res)}")
    for item in res.get("results") or []:
        if item.get("attempt", 1) > 1:
            log(f"  第 {item.get('row')} 行 NA 重试 {item['attempt']} 次后成功")


def js_pick_na(page, row_no):
    """在本行 td8 下拉里选 NA：只在本行 .m-select 内部找选项，选后校验值与收起状态。"""
    js_pick_na_rows(page, [row_no])


JS_FILL_ROWS = "(rows) => {\n" + JS_FIND_MEASURE_TABLE + r"""
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
  const out = [];
  for (const [rowNo, pairs] of rows) {
    const t = findMeasureTable();
    if (!t) throw new Error('no inspection table');
    const tr = t.querySelectorAll('tbody tr')[rowNo - 1];
    if (!tr) throw new Error('no row ' + rowNo);
    let last = null;
    const vals = [];
    for (const [col, val] of pairs) {
      const inp = tr.querySelector('td:nth-child(' + col + ') input');
      if (!inp) continue;
      inp.focus();
      setter.call(inp, val);
      inp.dispatchEvent(new Event('input', {bubbles: true}));
      last = inp;
      vals.push(inp.value);
    }
    if (last) { last.dispatchEvent(new Event('change', {bubbles: true})); last.blur(); }
    out.push([rowNo, vals]);
  }
  return out;
}"""


def js_fill_rows(page, rows_pairs):
    """一次 evaluate 批量写多行多个输入框（原生 setter + input 事件，Vue v-model 生效）。
    返回 [[rowNo, [写入后回读值...]], ...]（页面不支持返回时为 None）。"""
    if not rows_pairs:
        return None
    dismiss_dialogs(page)
    try:
        return page.evaluate(JS_FILL_ROWS, rows_pairs)
    except Exception:
        raise


def js_fill_row(page, row_no, pairs):
    """用原生 setter + input 事件一次性写一只行的多个输入框（Vue v-model 生效）。"""
    js_fill_rows(page, [[row_no, pairs]])


def form_state(page):
    """读取当前检验表每行的 检验结果文本、测量值 1–5 及「该列是否有输入框」，用于填后校验。
    注意：不同物料的测量值列数不同——多数物料 5 列都有输入框；部分物料（如 99000000000002）
    只有前 2 列是输入框，td15–td17 页面渲染为 "-"（非 input），校验只应比对实际存在的输入框。"""
    return page.evaluate(
        "() => {\n" + JS_FIND_MEASURE_TABLE + r"""
             const t = findMeasureTable();
             if (!t) return null;
             const openDd = document.querySelectorAll('.m-select-visible').length;
             return {openDd, rows: [...t.querySelectorAll('tbody tr')].map(tr => {
               const tds = tr.querySelectorAll('td');
               const v = tds[7] && tds[7].querySelector('.m-select-selected-value');
               const sel = (v && v.offsetParent !== null) ? v.innerText.replace(/\s+/g, ' ').trim() : '';
               const vals = [], has = [];
               for (let j = 12; j <= 16; j++) {
                 const inp = tds[j] && tds[j].querySelector('input');
                 vals.push(inp ? inp.value : null);
                 has.push(!!inp);
               }
               return {sel, vals, has};
             })};
           }"""
    )


def _check_rows(rows, rows_spec):
    bad = []
    for s in rows_spec:
        r = s["row"]
        if r > len(rows):
            # 配置了行号但页面没有这一行：判为不一致，避免缺行仍提交
            bad.append((r, "missing", f"页面仅有 {len(rows)} 行"))
            continue
        cur = rows[r - 1]
        typ = s.get("type")
        has = cur.get("has") or [v is not None for v in cur["vals"]]
        if typ == "na":
            if cur["sel"] != "NA":
                bad.append((r, "na", cur["sel"]))
        elif typ == "num":
            # 只校验页面上真实存在的测量值输入框（列数随物料不同，可能是 5 列也可能是 2 列）
            cols = [v for v, h in zip(cur["vals"], has) if h]
            if not cols or any(not str(v or "").strip() for v in cols):
                bad.append((r, "num", cur["vals"]))
            else:
                lo_v, hi_v, ln_v = s.get("lo"), s.get("hi"), s.get("length")
                for v in cols:
                    txt = str(v).strip()
                    try:
                        num = float(txt)
                    except ValueError:
                        bad.append((r, "num", cur["vals"]))
                        break
                    if lo_v is not None and hi_v is not None and not (float(lo_v) - 1e-9 <= num <= float(hi_v) + 1e-9):
                        bad.append((r, "num", cur["vals"]))
                        break
                    if ln_v and len(txt) > int(ln_v):
                        bad.append((r, "num", cur["vals"]))
                        break
        elif typ == "const":
            # 固定值行必须至少有一个真实输入框且值全部等于固定值；无输入框同样判不一致
            present = [v for v, h in zip(cur["vals"], has) if h]
            if not present or any(v != s.get("value") for v in present):
                bad.append((r, "const", cur["vals"]))
    return bad


def _reconcile_rows_spec(page, rows_spec, n_dom):
    """规格与页面行数不一致时对齐（平台检验项增减导致）：
    - 页面比规格多行：多出的行若都无测量值输入框（NA 行），补为 NA 行参与填写与校验；若有输入框则报规格过期。
    - 页面比规格少行：多出的规格行若都是 NA 行则忽略（平台删了 NA 行）；若含数值/固定值行则报规格过期。
    返回对齐后的规格（行号仍为页面行号）。"""
    if n_dom > len(rows_spec):
        st = form_state(page)
        if not st:
            raise RuntimeError("行数对齐时未找到检验表")
        texts = page.evaluate(
            "() => {\n" + JS_FIND_MEASURE_TABLE + r"""
             const t = findMeasureTable();
             if (!t) return [];
             return [...t.querySelectorAll('tbody tr')].map(tr => (tr.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 100));
           }"""
        ) or []
        extra = []
        for r in range(len(rows_spec) + 1, n_dom + 1):
            cur = st["rows"][r - 1]
            txt = texts[r - 1] if r - 1 < len(texts) else ""
            log(f"  多出第 {r} 行（规格无此行，按 NA 行补填）: {txt!r}")
            extra.append({"row": r, "type": "na", "na": True})
        log(f"页面比规格多 {len(extra)} 行，按 NA 行补填并纳入校验: 行 {len(rows_spec) + 1}-{n_dom}")
        return list(rows_spec) + extra
    missing = [s for s in rows_spec if s["row"] > n_dom]
    non_na = [s["row"] for s in missing if s.get("type") != "na"]
    if non_na:
        raise RuntimeError(
            f"规格过期: 页面仅 {n_dom} 行，缺少规格中的测量/固定值行 {non_na}（规格 {len(rows_spec)} 行）")
    log(f"页面比规格少 {len(missing)} 行（均为 NA 行，忽略）: 行 {n_dom + 1}-{len(rows_spec)}")
    return [s for s in rows_spec if s["row"] <= n_dom]


def verify_form(page, rows_spec, fix_na=True):
    """对照规格逐行校验已填结果；NA 行不符合时用 js_pick_na 重试一次。返回 (不一致行, 最终状态)。"""
    st = form_state(page)
    if not st:
        raise RuntimeError("校验时未找到检验表")
    bad = _check_rows(st["rows"], rows_spec)
    if bad and fix_na:
        spec_by_row = {s.get("row"): s for s in rows_spec}
        na_rows, refill_rows = [], []
        for r, typ, _ in bad:
            if typ == "na":
                na_rows.append(r)
            elif typ in ("num", "const") and r in spec_by_row:
                refill_rows.append((r, typ))
        for r in na_rows:
            js_pick_na(page, r)
        for r, typ in refill_rows:
            sp = spec_by_row[r]
            if typ == "num":
                js_fill_row(page, r, [[col, v] for col, v in zip(range(13, 18), gen_row_values(sp))])
            else:
                js_fill_row(page, r, [[col, sp.get("value", "")] for col in range(13, 18)])
        if refill_rows:
            try:
                dismiss_modal(page, wait_s=0.4)
            except Exception:
                pass
        if na_rows or refill_rows:
            log(f"  校验不一致已自动重试一次: NA 行 {len(na_rows)} / 重填行 {len(refill_rows)}")
            st = form_state(page)
            bad = _check_rows(st["rows"], rows_spec)
    if st["openDd"]:
        log(f"  校验时仍有 {st['openDd']} 个下拉未收起")
    return bad, st


_SUBMIT_BTN_JS = r"""() => {
  const norm = s => (s || '').replace(/\s+/g, '');
  const vis = el => {
    const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.display !== 'none' && s.visibility !== 'hidden';
  };
  const dis = b => !!(b.disabled || b.getAttribute('aria-disabled') === 'true' || /(^|\s)\S*disabled\S*(\s|$)/.test(b.className || ''));
  document.querySelectorAll('[data-midea-submit]').forEach(b => b.removeAttribute('data-midea-submit'));
  const all = [...document.querySelectorAll('button')].filter(vis);
  // 只认「去掉全部空白后 === 提交」的可见按钮：平台按钮 innerText 可能夹空格（提 交），textContent 还可能带注释留下的前导空白
  const cands = all.filter(b => norm(b.innerText || b.textContent) === '提交');
  const enabled = cands.filter(b => !dis(b));
  const pick = enabled.find(b => /m-btn-primary/.test(b.className || '')) || enabled[0] || cands[0];
  if (pick) pick.setAttribute('data-midea-submit', '1');
  return {
    found: !!pick,
    disabled: pick ? dis(pick) : false,
    n: cands.length,
    enabled: enabled.length,
    texts: all.map(b => (b.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 14)).filter(Boolean).slice(0, 40),
  };
}"""


SUBMIT_FAIL_WORDS = ("失败", "错误", "异常", "不能为空", "不允许", "已维护", "重复", "超时", "无权限", "无数据")


SUBMIT_RESULT_TIMEOUT_S = 20


def _submit_text_kind(txt):
    """把提交后提示文本归类为 'ok' / 'fail' / ''。"""
    t = re.sub(r"\s+", "", txt or "")
    if not t:
        return ""
    if "成功" in t and not any(k in t for k in SUBMIT_FAIL_WORDS):
        return "ok"
    if any(k in t for k in SUBMIT_FAIL_WORDS) or "请" in t:
        return "fail"
    return ""


def _submit_result_ok(result):
    """one_order 判断本次提交是否算成功：submitted* 或「成功」toast；失败类 toast 不算。"""
    if not result:
        return False
    if result.startswith("submitted"):
        return True
    if result.startswith("toast:"):
        return _submit_text_kind(result[len("toast:"):]) == "ok"
    return False


def find_submit_button(page):
    """定位检验表页的「提交」按钮（打上 data-midea-submit 标记），返回 (locator 或 None, 诊断信息)。
    - 用 innerText 去空白后精确匹配「提交」，兼容「提 交」及 textContent 带前导空白/注释节点；
    - 多个匹配时优先可用且 m-btn-primary 的那个；
    - 找不到时把当前可见按钮文本带回去记日志，便于平台改版后排查。"""
    try:
        info = page.evaluate(_SUBMIT_BTN_JS) or {}
    except Exception as e:
        info = {"err": str(e)[:80]}
    if not info.get("found"):
        return None, info
    return page.locator('button[data-midea-submit="1"]').first, info


def fill_form(page, mat_spec, dry_run=False, submit=False):
    """填写检验表并（可选）提交。mat_spec["rows"] 每项 {row, type, ...}，type: na/num/const。
    dry_run 且不 submit 时填完即返回 "filled_dry_run"；否则返回提交结果字符串。
    进入或填写过程中若页面跳转到「HS检验管理」，抛 HsInspectionRedirect 供上层返回查询页继续下一个。"""
    rows_spec = list(mat_spec["rows"])
    n_expected = len(rows_spec)
    t_start = time.perf_counter()
    dismiss_dialogs(page)
    if is_hs_inspection_page(page):
        raise HsInspectionRedirect("进入填表前页面已跳转到「HS检验管理」")
    tbl = _wait_form_ready(page, rows_spec)
    t_ready = time.perf_counter()
    tbody = tbl.locator("tbody tr") if tbl is not None else None
    n_dom = tbody.count() if tbody is not None else 0
    if rows_spec:
        log(f"表单行数: DOM={n_dom} 规格={n_expected}")
        if n_dom and n_dom != n_expected:
            rows_spec = _reconcile_rows_spec(page, rows_spec, n_dom)

    try:
        hdr = fill_header_fields(page, inspector_name(), batch_no())
        log("检验员: " + str(hdr.get("检验员")))
        log("批次信息: " + str(hdr.get("批次信息")))
    except Exception:
        if is_hs_inspection_page(page):
            raise HsInspectionRedirect("填写检验员/批次信息时页面跳转到「HS检验管理」")
        raise
    if is_hs_inspection_page(page):
        raise HsInspectionRedirect("填写表头后页面跳转到「HS检验管理」")
    t_header = time.perf_counter()

    written = {}
    try:
        written = _fill_spec_rows(page, rows_spec, n_dom) or {}
    except Exception:
        if is_hs_inspection_page(page):
            raise HsInspectionRedirect("填写行规格时页面跳转到「HS检验管理」")
        raise
    if is_hs_inspection_page(page):
        raise HsInspectionRedirect("填写行规格后页面跳转到「HS检验管理」")
    t_rows = time.perf_counter()

    # 收尾：最后一行触发、稍晚才出现的提示框（若有）等出来并关掉，再校验
    if rows_spec:
        dismiss_modal(page, wait_s=0.5)
    if is_hs_inspection_page(page):
        raise HsInspectionRedirect("收尾检查时页面跳转到「HS检验管理」")
    t_tail = time.perf_counter()

    # 填后逐行校验（NA 缺失/数值或固定值不一致时重试一次）
    if rows_spec:
        fast_bad = None
        if written and all(s.get("row") in written for s in rows_spec):
            # 快路径：所有规格行都是数值/固定值行且写入回读成功，直接用回读值核对，省一次整表 form_state
            max_r = max(s["row"] for s in rows_spec)
            state_rows = []
            for r in range(1, max_r + 1):
                vals = written.get(r)
                state_rows.append({"sel": "", "vals": vals if vals is not None else [None] * 5,
                                   "has": [vals is not None] * 5})
            fast_bad = _check_rows(state_rows, rows_spec)
        if fast_bad is not None and not fast_bad:
            log(f"校验: 用写入回读值核对 {len(rows_spec)} 行，全部一致（跳过整表读取）")
        else:
            bad, st = verify_form(page, rows_spec)
            n_na = sum(1 for r in st["rows"] if r["sel"] == "NA")
            log(f"校验: NA 行={n_na} 不一致={len(bad)} 未收起下拉={st['openDd']}")
            if bad:
                for r, typ, cur in bad:
                    log(f"  不一致 row={r} type={typ} 当前={cur}")
                raise RuntimeError(f"表单校验未通过: {len(bad)} 行")
    else:
        log("校验: 无测量项，跳过行校验")
    log("表单填写完成")
    t_verify = time.perf_counter()
    ready_s, header_s = t_ready - t_start, t_header - t_ready
    rows_s, tail_s = t_rows - t_header, t_tail - t_rows
    verify_s = t_verify - t_tail
    if dry_run and not submit:
        log(f"[耗时] 就绪 {ready_s:.2f}s / 表头 {header_s:.2f}s / 填行 {rows_s:.2f}s / 收尾 {tail_s:.2f}s / 校验 {verify_s:.2f}s / 合计 {time.perf_counter() - t_start:.2f}s")
        return "filled_dry_run"

    result = _submit_form_and_wait(page)
    if is_hs_inspection_page(page):
        raise HsInspectionRedirect("提交完成后页面跳转到「HS检验管理」")
    submit_s = time.perf_counter() - t_verify
    log(f"[耗时] 就绪 {ready_s:.2f}s / 表头 {header_s:.2f}s / 填行 {rows_s:.2f}s / 收尾 {tail_s:.2f}s / 校验 {verify_s:.2f}s / 提交 {submit_s:.2f}s / 合计 {time.perf_counter() - t_start:.2f}s")
    return result


def _wait_form_ready(page, rows_spec):
    """等检验表渲染就绪。有测量项：等计量检验表出现并返回该表格对象；
    无测量项（submit_only，只点提交）：等表头表单（检验员）出现并返回 None。
    等待期间若页面跳到「HS检验管理」，立即抛 HsInspectionRedirect，不再空等 15 秒。"""
    if rows_spec:
        table_ready_js = r"""() => {
             const ts = [...document.querySelectorAll('main table')].filter(t => t.offsetParent);
             for (const t of ts) {
               const tr = t.querySelector('tbody tr');
               if (tr && tr.querySelectorAll('td').length >= 18 && tr.querySelectorAll('td')[7].querySelector('.m-select, .m-select-selection, .m-select-input'))
                 return t.querySelectorAll('tbody tr').length > 0;
             }
             """ + _HS_PAGE_DETECT_JS + r"""
             return __isHsPage();
           }"""
        ready = wait_for_condition(page, table_ready_js, 15.0)
        if is_hs_inspection_page(page):
            raise HsInspectionRedirect("等待检验表加载时页面跳转到「HS检验管理」")
        if not ready:
            raise RuntimeError("检验表未加载")
        return pick_table(page)
    # 原脚本该物料无测量项（submit_only，只点提交）：页面没有检验项目行，等表头表单（检验员）出现即可
    inspector_ready_js = r"""() => {
         const ts = [...document.querySelectorAll('main .m-form-item')].filter(el => {
           const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
           return r.width > 0 && r.height > 0 && s.display !== 'none' && s.visibility !== 'hidden'
             && (el.innerText || '').includes('检验员');
         });
         if (ts.length) return true;
         """ + _HS_PAGE_DETECT_JS + r"""
         return __isHsPage();
       }"""
    ready = wait_for_condition(page, inspector_ready_js, 15.0)
    if is_hs_inspection_page(page):
        raise HsInspectionRedirect("等待检验表加载时页面跳转到「HS检验管理」")
    if not ready:
        raise RuntimeError("检验表未加载（未找到检验员表单项）")
    dismiss_dialogs(page)
    log("该物料在原脚本无测量项（只填检验员/批次后提交），页面无检验项目行")
    return None


def _fill_spec_rows(page, rows_spec, n_dom):
    """按规格逐行填表（na 选 NA / num 填生成值 / const 填固定值）：
    连续的数值/固定值行合并为一次 evaluate 批量写（固定值提示框在批末统一处理），连续 NA 行合并一次 evaluate 顺序选；
    页面无此行则跳过。返回 {row: [写入回读值...]}（供校验快路径使用，页面未返回时为空 dict）。"""
    i, n = 0, len(rows_spec)
    const_rows_seen = 0
    const_modal_seen = False
    written = {}
    while i < n:
        s = rows_spec[i]
        r = s["row"]
        if r > n_dom:
            log(f"  跳过第 {r} 行（页面无此行，DOM 仅 {n_dom} 行；校验阶段将判失败）")
            i += 1
            continue
        typ = s.get("type")
        if typ in ("num", "const"):
            batch, j, const_cnt = [], i, 0
            while j < n:
                sj = rows_spec[j]
                rj = sj["row"]
                if rj > n_dom or sj.get("type") not in ("num", "const"):
                    break
                if sj.get("type") == "num":
                    pairs = [[col, v] for col, v in zip(range(13, 18), gen_row_values(sj))]
                else:
                    val = sj.get("value", "")
                    pairs = [[col, val] for col in range(13, 18)]
                    const_cnt += 1
                batch.append([rj, pairs])
                j += 1
            res = js_fill_rows(page, batch)
            for item in (res or []):
                try:
                    written[int(item[0])] = list(item[1])
                except Exception:
                    pass
            # 固定值行 5 格相同会触发“填写数据一样 / 疑似数据作假”提示框；首行完整等待探测平台是否还会弹框，
            # 若首行没有提示框，后续批次改为短等待；整批写完统一查一次提示框。
            if const_cnt:
                wait_s = (CONST_MODAL_WAIT_S if (const_rows_seen == 0 or const_modal_seen)
                          else CONST_MODAL_WAIT_SHORT_S)
                if dismiss_modal(page, wait_s=wait_s):
                    const_modal_seen = True
                const_rows_seen += const_cnt
            else:
                dismiss_modal(page)
            i = j
            continue
        if typ == "na":
            row_nos, j = [], i
            while j < n:
                sj = rows_spec[j]
                rj = sj["row"]
                if rj > n_dom or sj.get("type") != "na":
                    break
                row_nos.append(rj)
                j += 1
            js_pick_na_rows(page, row_nos)
            dismiss_modal(page)  # 连续 NA 行选完统一查一次提示框
            i = j
            continue
        log(f"  未知类型 row={r} type={typ}")
        dismiss_modal(page)
        i += 1
    return written


def _submit_poll_state(page):
    """一次 evaluate 同时取“最上层可见提示框文本”和“可见 toast 文本”，减少提交后轮询往返。"""
    try:
        return page.evaluate(
            r"""() => {
                 const vis = m => {
                   const r = m.getBoundingClientRect(); const s = getComputedStyle(m);
                   return r.width > 0 && r.height > 0 && s.display !== 'none' && s.visibility !== 'hidden';
                 };
                 const ms = [...document.querySelectorAll('.m-modal')].filter(vis);
                 const modal = ms.length ? (ms[ms.length - 1].innerText || '').replace(/\n/g, ' ').trim() : '';
                 const txts = [...document.querySelectorAll('.m-message, .m-notification, .m-toast')]
                   .filter(e => e.offsetParent).map(e => e.innerText.trim()).filter(Boolean);
                 return {modal, toasts: txts.join(' / ')};
               }"""
        ) or {}
    except Exception:
        return {}


def _wait_submit_landing(page, timeout_s=0.8):
    """提交成功（弹窗/toast）后等待页面落点：出现「HS检验管理」立即抛 HsInspectionRedirect；
    回到查询页立即返回 "query"；超时未跳转返回 "stayed"（成功提示本身已确认提交成功）。"""
    end = time.time() + max(0.0, float(timeout_s))
    while True:
        if is_hs_inspection_page(page):
            raise HsInspectionRedirect("提交后页面跳转到「HS检验管理」")
        if _gsc_route(page.url) == QUERY_HASH:
            return "query"
        if time.time() >= end:
            return "stayed"
        page.wait_for_timeout(40)


def _submit_form_and_wait(page):
    """点提交并等结果：跳回查询页/成功提示/成功 toast 返回 "submitted"；
    失败提示返回 "modal:…"/"toast:…"；超时返回 "submit_unknown:…"。
    若期间（含关闭成功提示后/toast 成功后）页面被平台跳转到「HS检验管理」，
    抛 HsInspectionRedirect 交给上层返回筛选页继续本组织下一个物料。"""
    # ---- 提交
    if is_hs_inspection_page(page):
        raise HsInspectionRedirect("提交前页面已跳转到「HS检验管理」")
    dismiss_modal(page, wait_s=0.2)  # 提交前确认没有提示框挡住（条件等，不固定空等）
    btn, btn_info = find_submit_button(page)
    if btn is None:
        raise RuntimeError("未找到提交按钮（可见按钮: " + "、".join(btn_info.get("texts") or []) + "）")
    if btn_info.get("disabled"):
        log("注意: 提交按钮当前为禁用状态（页面校验未通过？），仍尝试等待其可用…")
    if not safe_click(page, btn, "提交", timeout=4000):
        raise RuntimeError("提交按钮点击失败")
    log("已点击提交，等待结果…")
    deadline = time.time() + SUBMIT_RESULT_TIMEOUT_S
    toast = ""
    while time.time() < deadline:
        page.wait_for_timeout(80)
        if is_hs_inspection_page(page):
            raise HsInspectionRedirect("提交后页面跳转到「HS检验管理」")
        if _gsc_route(page.url) == QUERY_HASH:
            return "submitted"
        st = _submit_poll_state(page)
        if st.get("modal"):
            txt = st["modal"]
            kind = _submit_text_kind(txt)
            if kind == "ok":
                # 平台把「提交成功」放在提示框里：确认并关掉，再等它跳查询页/HS 页；没跳也按成功记
                log("提交成功提示: " + txt[:120])
                dismiss_modal(page)
                _wait_submit_landing(page, 0.8)
                return "submitted"
            if kind == "fail":
                # 提交前校验/接口失败提示：记下原文并关掉，避免残余遮罩挡住下一轮查询页操作
                log("提交失败提示: " + txt[:120])
                dismiss_modal(page)
                return "modal:" + txt[:120]
        toast_now = st.get("toasts") or ""
        if toast_now:
            toast = toast_now
            kind = _submit_text_kind(toast)
            if kind in ("ok", "fail"):
                log("提交提示(toast): " + toast[:120])
                if kind == "ok":
                    # toast 成功后平台仍可能紧接着跳「HS检验管理」：等落点，命中则抛异常回筛选页继续下一个物料
                    _wait_submit_landing(page, 0.8)
                return "toast:" + toast[:120]
    return "submit_unknown:" + toast[:120]
