# -*- coding: utf-8 -*-
"""查询页：组织/状态下拉、默认日期、必填筛选恢复、查找响应捕获（QueryCapture）与平台组织拉取。"""
from __future__ import annotations

import re
import time
import weakref
from datetime import date, timedelta

from gsc_common import DELIVERY_STATUS_LABELS, normalize_delivery_status

from . import paths
from .browser import _gsc_route
from .console import log
from .constants import QUERY_HASH, QUERY_URL
from .dialogs import (dismiss_dialogs, fill_bounded, get_attribute_bounded, safe_click,
                      wait_for_condition)

PROFILE_DIR = paths.PROFILE_DIR


_QUERY_READY_JS = r"""() => {
  const q = document.querySelector('#queryMain');
  if (!q) return false;
  const vis = el => {
    const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.display !== 'none' && s.visibility !== 'hidden';
  };
  const hasItem = [...q.querySelectorAll('.m-form-item')].some(vis);
  const hasBtn = [...document.querySelectorAll('.form-table-btns button')].some(vis);
  return hasItem && hasBtn;
}"""


def _input_value_bounded(inp, timeout_ms=300):
    """带短超时读取输入框的值。
    Playwright 的 locator.input_value() 默认会等 30 秒；日期面板切换/下拉关闭动画里元素可能
    短暂不在 DOM，若用默认超时会把一次普通轮询卡成 30 秒。测试替身的 input_value 不接受 timeout，
    退回到无参调用。"""
    try:
        return inp.input_value(timeout=timeout_ms)
    except TypeError:
        return inp.input_value()


def _wait_input_value(page, inp, expected, timeout_s=2.0, poll_ms=40):
    """等输入框的值变成 expected（条件满足立即返回），超时返回 False。每次读取都用短超时，不会空等 30 秒。"""
    end = time.time() + max(0.0, timeout_s)
    while True:
        try:
            cur = (_input_value_bounded(inp) or "").strip()
        except Exception:
            cur = ""
        if cur == expected:
            return True
        if time.time() >= end:
            return False
        page.wait_for_timeout(poll_ms)


def _wait_locator_gone(page, loc, timeout_s=0.8, poll_ms=30):
    """等浮层元素从 :visible 中消失（收起动画结束）。超时返回 False。"""
    end = time.time() + max(0.0, timeout_s)
    while True:
        try:
            if loc.count() == 0:
                return True
        except Exception:
            return True
        if time.time() >= end:
            return False
        page.wait_for_timeout(poll_ms)


def choose_dropdown(page, open_loc, opt_loc, what, tries=4):
    """打开自定义下拉并点选目标选项；返回是否点中。
    若点选过程中被「重点事项待办」等弹窗打断、导致下拉收起/选项消失，
    下一轮会重新打开下拉再选（只重试点选项本身修不回来）。"""
    for attempt in range(tries):
        dismiss_dialogs(page)
        if opt_loc.count() == 0:
            if not safe_click(page, open_loc, what + "下拉"):
                page.wait_for_timeout(80)
                continue
            deadline = time.time() + 3
            while time.time() < deadline and opt_loc.count() == 0:
                page.wait_for_timeout(40)
        if opt_loc.count():
            if safe_click(page, opt_loc.first, what + "选项", timeout=2500):
                # 等选项浮层收起（slide-up-leave 动画约 120ms），避免下一次点击/面板定位命中还在消失的旧浮层
                _wait_locator_gone(page, opt_loc, 0.8)
                return True
        page.wait_for_timeout(100)
    return False


def select_org(page, org_code):
    """确保 库存组织 已选中 org_code（如 INV_X01 对应 X01）；返回是否发生了修改。"""
    f = page.locator("#queryMain > div > *").nth(0)
    inp = f.locator("input").first
    expected = org_code.replace("INV_", "")
    try:
        cur = (_input_value_bounded(inp) or "").strip()
    except Exception:
        cur = ""
    if cur == expected:
        return False
    opt = page.locator("li.m-select-item:visible", has_text=org_code).first
    choose_dropdown(page, f.locator(".m-select-selection").first, opt, "库存组织")
    if not _wait_input_value(page, inp, expected, 2.0):
        try:
            cur = (_input_value_bounded(inp) or "").strip()
        except Exception:
            cur = ""
        raise RuntimeError(f"库存组织选择失败: {cur!r} != {org_code}")
    return True


def goto_query(page, org_code):
    """确保停在查询页，全程不重载页面：
    - 已在本页（提交后自动返回 / 同一次运行内 / 重试）直接返回，不 reload；
    - 不在本页且已在 GSC 单页应用内时用 hash 路由切回（不重载文档）；
    - 只有在未加载 GSC 时才用地址进入（仅首次兜底）。
    进入后首次由 ensure_filter_baseline 整体清除一次作为基线，后续切换条件只增量修改差异项。"""
    on_query = _gsc_route(page.url) == QUERY_HASH and page.locator("#queryMain").count() > 0
    if not on_query:
        if "gsc.html" in page.url:
            page.evaluate("() => { location.hash = '#/purchaseDistribution/deliveryOrderQuery'; }")
            wait_for_condition(page, "() => !!document.querySelector('#queryMain')", 10)
        if not page.locator("#queryMain").count():
            page.goto(QUERY_URL, wait_until="domcontentloaded")
    # 轮询查询页是否就绪；被重定向到登录页时立刻抛错交给上层重登，不再干等 30 秒
    login_msg = ("该 Chrome 窗口未登录 GSC：请在已打开的 Chrome 窗口里完成登录，然后重新运行本程序"
                 "（登录状态保存在 " + str(PROFILE_DIR) + "，同一台电脑只需登录一次）")
    deadline = time.time() + 30
    while True:
        try:
            if page.locator("#queryMain").count() > 0:
                break
        except Exception:
            pass
        try:
            low = (page.url or "").lower()
        except Exception:
            low = ""
        if "signin" in low or "passport" in low or "login" in (_gsc_route(page.url) or "").lower() \
                or ("login" in low and "gsc.html" not in low):
            raise RuntimeError(login_msg)
        if time.time() >= deadline:
            if "signin" in low or "login" in low or "passport" in low \
                    or "login" in (_gsc_route(page.url) or "").lower():
                raise RuntimeError(login_msg)
            raise RuntimeError(f"GSC 查询页未加载（当前地址: {page.url[:120]}），请检查网络/VPN")
        page.wait_for_timeout(100)
    # 条件等待查询表单/按钮真正可用（满足立即返回，替代原固定 600ms）
    if not wait_for_condition(page, _QUERY_READY_JS, 5.0):
        page.wait_for_timeout(120)
    # 页面加载完即开始，不等弹窗；常驻守卫随时自动关闭「重点事项待办」
    dismiss_dialogs(page)


_ORG_OPTION_JS = r"""
() => {
  const lists = [...document.querySelectorAll('ul.m-select-dropdown-list')];
  for (const ul of lists) {
    const dd = ul.closest('.m-select-dropdown');
    if (!dd || !dd.offsetParent) continue;
    const lis = [...ul.querySelectorAll('li.m-select-item')];
    if (lis.length < 2) continue;
    const texts = lis.map(x => (x.innerText || '').trim().replace(/\s+/g, ' '));
    if (texts.some(t => /^INV_[A-Za-z0-9]+_/.test(t))) return texts;
  }
  return null;
}
"""


def fetch_platform_orgs(page):
    """读取 GSC「送货单打印及质检录入」查询页「库存组织」下拉里的全部可选组织。
    返回 [{"code": "INV_X01", "name": "广东美的制冷设备-顺德工厂_制造"}, ...]
    （按平台下拉顺序，已去重；只读操作，不提交、不改业务数据）。"""
    goto_query(page, "INV_X01")
    dismiss_dialogs(page)
    f = page.locator("#queryMain > div > *").nth(0)
    sel = f.locator(".m-select-selection").first
    texts = None
    for _attempt in range(5):
        dismiss_dialogs(page)
        # 若下拉已展开（残留状态）直接读取，避免再点一次把它收起
        cls = ""
        try:
            cls = get_attribute_bounded(f.locator(".m-select").first, "class", timeout_ms=1200) or ""
        except Exception:
            pass
        if "m-select-visible" not in cls:
            safe_click(page, sel, "库存组织下拉")
        deadline = time.time() + 2.5
        while time.time() < deadline:
            try:
                texts = page.evaluate(_ORG_OPTION_JS)
            except Exception:
                texts = None
            if texts:
                break
            page.wait_for_timeout(120)
        if texts:
            break
        page.wait_for_timeout(200)
    try:
        page.keyboard.press("Escape")
    except Exception:
        pass
    if not texts:
        raise RuntimeError("未能读取平台「库存组织」下拉选项（可能未登录、页面结构变化或网络异常）")
    orgs = []
    seen = set()
    for t in texts:
        m = re.match(r"^(INV_[A-Za-z0-9]+)_(.*)$", t)
        if not m:
            continue
        code, name = m.group(1), m.group(2).strip()
        if not name or code in seen:
            continue
        seen.add(code)
        orgs.append({"code": code, "name": name})
    if not orgs:
        raise RuntimeError("平台「库存组织」下拉里没有读到 INV_ 开头的组织")
    return orgs


_DEFAULT_DATES = None
# 相对今天的偏移天数 (from_days_back, to_days_back)：挂机跨午夜后仍能跟随日期自动滚动
_DEFAULT_DATE_OFFSETS = None
_DEFAULT_DATES_WARNED = False
_LAST_DEFAULT_WINDOW = None


def _form_item(page, label_text):
    """按标签文字精确匹配 #queryMain 里的表单项。"""
    return page.locator("#queryMain .m-form-item").filter(
        has=page.locator("label.m-form-item-label", has_text=re.compile(rf"^\s*{re.escape(label_text)}\s*$"))
    ).first


def _item_code_inputs(page):
    """查询页「物料编码 从/至」两个输入框：优先按表单项标签「物料编码」定位（同标签两个输入框），
    平台表单结构变化取不到时回退到原固定下标（#queryMain > div > * 第 16/17 项），避免整体失效。"""
    try:
        item = _form_item(page, "物料编码")
        if item.count():
            inputs = item.locator("input:not([type=hidden])")
            if inputs.count() >= 2:
                return inputs.nth(0), inputs.nth(1)
    except Exception as exc:
        log(f"按标签定位物料编码输入框失败，回退固定下标: {type(exc).__name__}: {exc}")
    f = page.locator("#queryMain > div > *")
    return f.nth(15).locator("input").first, f.nth(16).locator("input").first


def _default_date_window():
    global _DEFAULT_DATES_WARNED, _LAST_DEFAULT_WINDOW
    today = date.today()
    if _DEFAULT_DATE_OFFSETS is not None:
        from_days, to_days = _DEFAULT_DATE_OFFSETS
        window = (today - timedelta(days=from_days), today - timedelta(days=to_days))
    else:
        if not _DEFAULT_DATES_WARNED:
            _DEFAULT_DATES_WARNED = True
            log("未能读取页面默认创建日期，暂按 今天-10天 ~ 今天 作为默认区间（如与平台不一致请反馈）")
        window = (today - timedelta(days=10), today)
    if _LAST_DEFAULT_WINDOW is not None and _LAST_DEFAULT_WINDOW != window:
        log(f"创建日期默认窗口随日期更新: {window[0]} ~ {window[1]}")
    _LAST_DEFAULT_WINDOW = window
    return window


_DATE_PANEL_STATE_JS = r"""(day) => {
  const isVis = (el) => {
    if (!el || !el.getBoundingClientRect) return false;
    const r = el.getBoundingClientRect();
    const s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.display !== 'none' && s.visibility !== 'hidden';
  };
  const panels = [...document.querySelectorAll('.m-date-picker-transfer')].filter(
    el => isVis(el) && el.querySelector('.m-date-picker-header-label') && el.querySelector('.m-date-picker-cells-cell')
  );
  if (!panels.length) return {open: false, count: 0, y: 0, m: 0, cellIndex: -1};
  // 若有多个可见面板（旧面板正在 slide-up 收起、新面板刚打开），取 DOM 靠后的新面板
  const p = panels[panels.length - 1];
  const labels = [...p.querySelectorAll('.m-date-picker-header-label')];
  const y = parseInt(((labels[0] && labels[0].innerText) || '').replace(/\D/g, ''), 10) || 0;
  const m = parseInt(((labels[1] && labels[1].innerText) || '').replace(/\D/g, ''), 10) || 0;
  let cellIndex = -1;
  if (day !== null && day !== undefined) {
    const cells = [...p.querySelectorAll('.m-date-picker-cells-cell')];
    cellIndex = cells.findIndex(
      c => (c.innerText || '').trim() === String(day) && !/prev-month|next-month/.test(c.className || '')
    );
  }
  return {open: true, count: panels.length, y, m, cellIndex};
}"""


def _date_panel_state(page, day=None):
    """读取当前可见日期面板状态（页头年月、目标日单元格下标），不存在时 open=False。
    直接走 page.evaluate（不等 locator），面板关闭/重绘时不会触发 Playwright 30 秒自动等待。"""
    empty = {"open": False, "count": 0, "y": 0, "m": 0, "cellIndex": -1}
    try:
        st = page.evaluate(_DATE_PANEL_STATE_JS, day)
    except TypeError:
        try:
            st = page.evaluate(_DATE_PANEL_STATE_JS)
        except Exception:
            return dict(empty)
    except Exception:
        return dict(empty)
    if not isinstance(st, dict):
        return dict(empty)
    out = dict(empty)
    out.update(st)
    return out


def _wait_date_panel_closed(page, timeout_s=1.0, poll_ms=30):
    """等日期面板彻底收起（含 slide-up-leave 关闭动画）；超时返回 False。"""
    end = time.time() + max(0.0, timeout_s)
    while True:
        if not _date_panel_state(page).get("open"):
            return True
        if time.time() >= end:
            return False
        page.wait_for_timeout(poll_ms)


def _ensure_date_panel_closed(page):
    """下一次点日期前确保没有残留的可见日期面板；必要时按 Esc 收起。"""
    if _wait_date_panel_closed(page, 0.8):
        return True
    try:
        page.keyboard.press("Escape")
    except Exception:
        pass
    return _wait_date_panel_closed(page, 0.5)


def _visible_date_panel(page):
    """当前可见的日期面板（排除空壳 transfer 容器，多面板时取最后一个新打开的面板）。"""
    return page.locator(".m-date-picker-transfer:visible").filter(
        has=page.locator(".m-date-picker-header-label")
    ).last


def _wait_date_panel_open(page, day=None, timeout_s=1.6, poll_ms=30):
    """等日期面板出现且页头年月可读；返回面板状态或 None。"""
    end = time.time() + max(0.0, timeout_s)
    last = None
    while True:
        last = _date_panel_state(page, day)
        if last.get("open") and last.get("y") and last.get("m"):
            return last
        if time.time() >= end:
            return last if last.get("open") else None
        page.wait_for_timeout(poll_ms)


def _wait_date_settled(page, inp, expected, timeout_s=1.5, poll_ms=30):
    """选日之后同时等：输入框值变成 expected，且日期面板关闭动画结束。
    只等输入框值会立即返回，但旧面板还在 slide-up-leave（约 120ms）里算 :visible，
    下一段日期会误选到正在消失的旧面板。超时按输入值是否已更新返回。"""
    end = time.time() + max(0.0, timeout_s)
    cur = ""
    while True:
        try:
            cur = (_input_value_bounded(inp) or "").strip()
        except Exception:
            cur = ""
        if cur == expected and not _date_panel_state(page).get("open"):
            return True
        if time.time() >= end:
            return cur == expected
        page.wait_for_timeout(poll_ms)


def _read_date_values(item):
    vals = []
    for i in range(2):
        try:
            vals.append((_input_value_bounded(item.locator("input").nth(i)) or "").strip())
        except Exception:
            vals.append("")
    return vals


_DATE_MODEL_JS = r"""() => {
  const di = [...document.querySelectorAll('#queryMain .m-form-item')].find(it => {
    const lb = it.querySelector('label.m-form-item-label');
    return lb && ((lb.innerText || '').trim() === '创建日期');
  });
  if (!di) return {ok: false, vals: []};
  const fmt = (v) => {
    if (!v) return '';
    const d = new Date(v);
    if (isNaN(d.getTime())) return '';
    const p = n => String(n).padStart(2, '0');
    return d.getFullYear() + '-' + p(d.getMonth() + 1) + '-' + p(d.getDate());
  };
  let el = di;
  for (let i = 0; i < 8 && el; i++, el = el.parentElement) {
    const vm = el.__vue__;
    if (!vm) continue;
    const fm = vm.form || vm.model || vm.fields;
    const items = fm && Array.isArray(fm.items) ? fm.items : null;
    if (!items) continue;
    const get = f => { const it = items.find(x => x && x.field === f); return it ? it.value : ''; };
    return {ok: true, vals: [fmt(get('beginCreationDate')), fmt(get('endCreationDate'))]};
  }
  return {ok: false, vals: []};
}"""


def _read_date_model(page):
    """读取平台表单模型里「创建日期」的两个绑定值（yyyy-MM-dd，页面时区）。
    输入框显示值只是 DOM；平台点「查找」校验的是表单模型，两者可能不同步，恢复完必须交叉校验。
    读不到（页面结构变化/测试替身）返回 None，调用方降级为只看输入框。"""
    try:
        st = page.evaluate(_DATE_MODEL_JS)
    except Exception:
        return None
    if not isinstance(st, dict) or not st.get("ok"):
        return None
    vals = st.get("vals") or []
    if len(vals) != 2:
        return None
    return [str(vals[0] or "").strip(), str(vals[1] or "").strip()]


def _dates_committed(page, item, expected):
    """输入框显示值与平台表单模型值都等于 expected 才算真正填好。"""
    if _read_date_values(item) != list(expected):
        return False
    model = _read_date_model(page)
    return model is None or model == list(expected)


def _wait_dates_committed(page, item, expected, timeout_s=1.2, poll_ms=40):
    end = time.time() + max(0.0, timeout_s)
    while True:
        if _dates_committed(page, item, expected):
            return True
        if time.time() >= end:
            return False
        page.wait_for_timeout(poll_ms)


_CLEAR_DATE_TIPS_JS = r"""() => {
  const di = [...document.querySelectorAll('#queryMain .m-form-item')].find(it => {
    const lb = it.querySelector('label.m-form-item-label');
    return lb && ((lb.innerText || '').trim() === '创建日期');
  });
  if (!di) return 0;
  let n = 0;
  for (const it of [di, ...di.querySelectorAll('.m-form-item')]) {
    const vm = it.__vue__;
    if (!vm || typeof vm.validate !== 'function') continue;
    const isErr = it.classList.contains('m-form-item-error') || vm.validateState === 'error';
    if (!isErr) continue;
    const msg = String(vm.validateMessage || '');
    const prop = String(vm.prop || '');
    if (!/创建日期/.test(msg) && !/CreationDate/.test(prop)) continue;
    try { vm.validate('change', function () {}); n++; } catch (e) {}
  }
  return n;
}"""


def _clear_date_validation_error(page, timeout_s=2.0):
    """清掉创建日期下方残留的红色「创建日期不能为空」。
    平台在只选了开始日期时会对结束日期做必填校验并显示红字，结束日期随后填好也不会自动消失；
    恢复流程改成先填结束再填开始可避免产生，此函数用平台表单项自身的 validate('change')
    按当前已填好的值重新校验，把历史/残留红字消掉（不改任何业务值）。"""
    if "创建日期" not in _visible_form_errors(page):
        return
    try:
        page.evaluate(_CLEAR_DATE_TIPS_JS)
    except Exception:
        return
    end = time.time() + max(0.0, timeout_s)
    while time.time() < end:
        if "创建日期" not in _visible_form_errors(page):
            return
        page.wait_for_timeout(40)


def _capture_default_dates(page):
    """记下页面默认创建日期区间的相对偏移（供「清除」后恢复与跨午夜自动滚动）。
    已抓到则不再重复抓。仅在日期看起来是「截止今天/昨天、起始在最近 31 天内」时才采用，
    避免把上次运行/用户手工改过的日期误当成平台默认值。返回是否抓取成功。"""
    global _DEFAULT_DATES, _DEFAULT_DATE_OFFSETS
    if _DEFAULT_DATE_OFFSETS is not None:
        return True
    try:
        di = _form_item(page, "创建日期")
        vals = _read_date_values(di)
        if not (all(re.match(r"^\d{4}-\d{2}-\d{2}$", v) for v in vals) and vals[0] <= vals[1]):
            return False
        d_from, d_to = date.fromisoformat(vals[0]), date.fromisoformat(vals[1])
        today = date.today()
        gap = (today - d_from).days
        to_gap = (today - d_to).days
        if not (0 <= to_gap <= 1 and 1 <= gap <= 31):
            log(f"页面创建日期 {vals[0]} ~ {vals[1]} 不像平台默认区间，不记为默认值")
            return False
        _DEFAULT_DATE_OFFSETS = (gap, to_gap)
        _DEFAULT_DATES = (vals[0], vals[1])
        log(f"页面默认创建日期: {vals[0]} ~ {vals[1]}（相对窗口: 今天-{gap}天 ~ 今天-{to_gap}天）")
        return True
    except Exception as exc:
        log(f"读取页面默认创建日期失败: {type(exc).__name__}: {exc}")
        return False


def _set_date_value(page, item, idx, target, force=False):
    """点开创建日期的「日期从/至」面板，翻到目标月份并点选目标日（真实鼠标点击，不填只读输入框）。
    关键：选完一个日期要等旧面板关闭动画结束再操作另一个，否则 :visible 的 .first 会命中
    正在消失的旧面板，导致点击空等/重试，表现为卡在「创建日期」。
    force=True：输入框显示值已是目标但平台表单模型没同步时，先选相邻一天再选回目标日，
    强制日期组件重新触发 change 提交模型值。"""
    inp = item.locator("input").nth(idx)
    target_s = target.isoformat()
    for _ in range(3):
        dismiss_dialogs(page)
        try:
            cur = (_input_value_bounded(inp) or "").strip()
        except Exception:
            cur = ""
        if cur == target_s:
            if not force:
                return True
            # 只改了显示值、模型没提交：先选相邻一天，错开当前值后再选回目标日
            alt_day = target.day - 1 if target.day > 1 else target.day + 1
            alt = date(target.year, target.month, alt_day)
            log(f"创建日期显示值已是 {target_s} 但平台模型未同步，先改选 {alt.isoformat()} 再选回")
            if not _set_date_value(page, item, idx, alt):
                return False
        _ensure_date_panel_closed(page)
        if not safe_click(page, inp, "创建日期输入框", timeout=2500):
            continue
        st = _wait_date_panel_open(page, target.day, 1.6)
        if not st:
            _wait_date_panel_closed(page, 0.6)
            continue
        try:
            panel = _visible_date_panel(page)
            reached = False
            for _ in range(36):
                st = _date_panel_state(page, target.day)
                if not st.get("open"):
                    break
                y, m = int(st.get("y") or 0), int(st.get("m") or 0)
                if (y, m) == (target.year, target.month):
                    reached = True
                    break
                if (y, m) > (target.year, target.month):
                    if not safe_click(page, panel.locator(".m-date-picker-prev-btn-arrow").first, "上一月", timeout=2000):
                        break
                else:
                    if not safe_click(page, panel.locator(".m-date-picker-next-btn-arrow").first, "下一月", timeout=2000):
                        break
                # 等页头月份真正翻过去（代替固定 150ms；满足立即继续）
                end = time.time() + 1.0
                while time.time() < end:
                    st2 = _date_panel_state(page)
                    if not st2.get("open") or (int(st2.get("y") or 0), int(st2.get("m") or 0)) != (y, m):
                        break
                    page.wait_for_timeout(30)
            if not reached:
                continue
            idx_cell = int(_date_panel_state(page, target.day).get("cellIndex", -1))
            if idx_cell < 0:
                continue
            cell = panel.locator(".m-date-picker-cells-cell").nth(idx_cell)
            if not safe_click(page, cell, f"日期 {target_s}", timeout=2500):
                continue
            if _wait_date_settled(page, inp, target_s, 1.5):
                _ensure_date_panel_closed(page)
                return True
        except Exception as exc:
            log("选择日期出错: " + str(exc)[:80])
            _ensure_date_panel_closed(page)
        try:
            cur = (_input_value_bounded(inp) or "").strip()
        except Exception:
            cur = ""
        if cur == target_s:
            _ensure_date_panel_closed(page)
            return True
        _wait_date_panel_closed(page, 0.5)
    return False


def clear_filter(page):
    """用查询页右上角的「清除」按钮清掉全部筛选条件（不重载页面，纯前端复位）。
    本函数只用于每个查询页首次建立筛选基线（ensure_filter_baseline），清掉用户或上次遗留的
    未知条件；「清除」会把必填项一起清空，之后由 restore_required_filters 补回。"""
    dismiss_dialogs(page)
    btn = page.locator(".form-table-btns button:visible").filter(has_text=re.compile(r"^\s*清除\s*$")).first
    if not btn.count():
        raise RuntimeError("未找到查询页右上角的「清除」按钮")
    if not safe_click(page, btn, "清除", timeout=3000):
        raise RuntimeError("点击「清除」按钮失败")
    # 条件等待清空完成（代替固定 300ms）：送货检验/物料编码 均回到空值
    end = time.time() + 2.0
    while True:
        try:
            isq = (_input_value_bounded(_form_item(page, "送货检验").locator("input[type=hidden]").first) or "").strip()
        except Exception:
            isq = ""
        in_a, in_b = _item_code_inputs(page)
        try:
            codes = [(_input_value_bounded(in_a) or "").strip(), (_input_value_bounded(in_b) or "").strip()]
        except Exception:
            codes = ["", ""]
        if not isq and not any(codes):
            break
        if time.time() >= end:
            break
        page.wait_for_timeout(40)
    if isq or any(codes):
        raise RuntimeError(f"点击「清除」后筛选条件未清空: 送货检验={isq!r} 物料编码={codes}")
    log("已点「清除」整体重置筛选条件")


_FILTER_BASELINE_PAGES = weakref.WeakSet()
_FILTER_BASELINE_IDS = set()
_FILTER_BASELINE_READY_JS = "() => window.__mideaFilterBaselineReady === true"
_FILTER_BASELINE_MARK_JS = "() => { window.__mideaFilterBaselineReady = true; return true; }"


def _filter_baseline_tracked(page):
    """当前进程内是否已记录该查询页已经建立过筛选基线。"""
    try:
        return page in _FILTER_BASELINE_PAGES
    except TypeError:
        return id(page) in _FILTER_BASELINE_IDS


def _remember_filter_baseline(page):
    try:
        _FILTER_BASELINE_PAGES.add(page)
    except TypeError:
        _FILTER_BASELINE_IDS.add(id(page))


def _inspection_filter_blank(page):
    """查询页「送货检验」当前是否为空（基线清除后的状态；主流程会按需改成 否）。
    编辑器/命令行拉取是多进程逐个物料执行，跨进程沿用基线时必须确认该项未被改成 否/是，
    否则拉取查询会漏掉已维护/未维护单据；读取失败按“非空”处理（安全退回整体清除）。"""
    try:
        hid = _form_item(page, "送货检验").locator("input[type=hidden]").first
        return (_input_value_bounded(hid) or "").strip() == ""
    except Exception:
        return False


def ensure_filter_baseline(page):
    """每个查询页的同一文档只整体点一次「清除」作为基线，清掉用户或上次遗留的未知筛选条件。
    之后切换组织、物料、送货单状态、创建日期或流程重试时，均由各 set_* / restore_required_filters
    只修改与目标不一致的项，不再每次整体清除后重复填写。
    同一文档的基线标记写在页面 window 上，因此编辑器/命令行逐个物料拉取（每次新进程连接同一标签页）
    也会沿用已建立的基线，只改物料编码等有差异的项；页面刷新/重新加载后标记消失，会自动重建一次基线。
    返回本次是否执行了基线清除。"""
    if page is None:
        return False
    if _filter_baseline_tracked(page):
        return False
    reused_document_baseline = False
    try:
        if page.evaluate(_FILTER_BASELINE_READY_JS) and _inspection_filter_blank(page):
            reused_document_baseline = True
    except Exception:
        reused_document_baseline = False
    if reused_document_baseline:
        log("当前查询页文档此前已建立筛选基线：沿用现有条件，只更新有变化的项")
        _remember_filter_baseline(page)
        return False
    log("首次进入查询页：整体重置一次筛选条件作为基线（之后只更新有变化的项）")
    clear_filter(page)
    try:
        page.evaluate(_FILTER_BASELINE_MARK_JS)
    except Exception:
        pass
    _remember_filter_baseline(page)
    return True


def _reset_filter_baseline_tracking():
    """仅供自检使用：清空「查询页已建立筛选基线」的记录。"""
    _FILTER_BASELINE_PAGES.clear()
    _FILTER_BASELINE_IDS.clear()


def restore_required_filters(page, org_code, dates=None, status="OPEN"):
    """按需确保查询必填项符合要求，只改动与目标不一致的项：
    库存组织=org_code、创建日期=页面默认区间（近 10 天）、送货单状态=status（默认 打开；
    「打开检验表」调试可选 关闭/取消，供只读查看已关闭/已取消的送货单）。
    （送货检验=否 由 set_inspection_filter_no 负责，物料编码由 set_item_filter 负责。）"""
    status_code = normalize_delivery_status(status)
    status_label = DELIVERY_STATUS_LABELS[status_code]
    changed = []
    dismiss_dialogs(page)
    if select_org(page, org_code):
        changed.append(f"库存组织={org_code}")
    st = _form_item(page, "送货单状态")
    hid = st.locator("input[type=hidden]").first
    try:
        cur_status = (_input_value_bounded(hid) or "").strip()
    except Exception:
        cur_status = ""
    if cur_status != status_code:
        opt = page.locator("body > .m-select-dropdown-transfer li.m-select-item:visible").filter(
            has_text=re.compile(rf"^\s*{re.escape(status_label)}\s*$"))
        ok = choose_dropdown(page, st.locator(".m-select-selection").first, opt, "送货单状态", tries=5)
        if ok:
            _wait_input_value(page, hid, status_code, 2.0)
        try:
            cur_status = (_input_value_bounded(hid) or "").strip()
        except Exception:
            cur_status = ""
        if not ok or cur_status != status_code:
            raise RuntimeError(f"恢复「送货单状态={status_label}」失败: hidden={cur_status!r}")
        changed.append(f"送货单状态={status_label}")
    d_from, d_to = dates or _default_date_window()
    di = _form_item(page, "创建日期")
    expected = [d_from.isoformat(), d_to.isoformat()]
    dates_changed = False
    if not _dates_committed(page, di, expected):
        # 关键：先填「结束日期」(idx=1) 再填「开始日期」(idx=0)。
        # 若先填开始日期，平台会立刻对仍为空的结束日期做必填校验，在字段下方留下红色
        # “创建日期不能为空”；之后即使结束日期填好，这条红字也不会自动消失（用户看到的就是这个）。
        model = _read_date_model(page)
        for i in (1, 0):
            target = (d_from, d_to)[i]
            cur = _read_date_values(di)[i]
            if cur == expected[i] and (model is None or model[i] == expected[i]):
                continue
            # 输入框显示值已对但模型没同步时，强制重选触发 change
            force = cur == expected[i]
            if not _set_date_value(page, di, i, target, force=force):
                cur_vals = _read_date_values(di)
                cur_model = _read_date_model(page)
                raise RuntimeError(f"恢复创建日期失败: 输入框={cur_vals} 表单模型={cur_model} != {expected}")
            dates_changed = True
        if not _wait_dates_committed(page, di, expected, 1.2):
            # 仍不一致（例如第二个日期提交时被旧面板/动画干扰）：两个日期都强制重选一遍
            log("创建日期输入框与平台表单模型不一致，强制重新选择两个日期")
            ok_both = True
            for i in (1, 0):
                target = (d_from, d_to)[i]
                if not _set_date_value(page, di, i, target, force=True):
                    ok_both = False
                    break
                dates_changed = True
            if not (ok_both and _wait_dates_committed(page, di, expected, 1.2)):
                cur_vals = _read_date_values(di)
                cur_model = _read_date_model(page)
                raise RuntimeError(f"恢复创建日期失败: 输入框={cur_vals} 表单模型={cur_model} != {expected}")
    if dates_changed:
        changed.append(f"创建日期={d_from}~{d_to}")
    _ensure_date_panel_closed(page)
    _clear_date_validation_error(page)
    if changed:
        log("筛选条件已按需更新: " + "、".join(changed) + "（其余条件保持不变）")
    else:
        log(f"筛选条件已符合要求（未重复填写）: 库存组织={org_code} 创建日期={d_from}~{d_to} 送货单状态={status_label}")


_SET_ITEM_JS = r"""(target) => {
  const item = [...document.querySelectorAll('#queryMain .m-form-item')]
    .find(el => el.offsetParent && (el.innerText || '').includes('物料编码'));
  if (!item) return null;
  const inputs = [...item.querySelectorAll('input')].filter(i => i.type !== 'hidden' && !i.disabled && i.offsetParent !== null);
  if (inputs.length < 2) return null;
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
  const out = [];
  for (const inp of inputs.slice(0, 2)) {
    inp.focus();
    setter.call(inp, target);
    inp.dispatchEvent(new Event('input', {bubbles: true}));
    inp.dispatchEvent(new Event('change', {bubbles: true}));
    out.push(String(inp.value || ''));
  }
  for (const inp of inputs.slice(0, 2)) inp.blur();
  return out;
}"""


def set_item_filter(page, bm):
    """把查询页「物料编码 从/至」按需改为 bm（bm 为空串表示只清空物料编码条件）。
    只修改当前值与目标不一致的输入框；两框都需要修改时优先用一次 JS evaluate 同时写入
    （原生 setter + input/change，Vue v-model 生效），失败或结果不符再回退逐框点击填写。返回是否发生了修改。"""
    target = (bm or "").strip()
    inputs = _item_code_inputs(page)
    need = []
    for idx, inp in enumerate(inputs):
        try:
            cur = (_input_value_bounded(inp) or "").strip()
        except Exception:
            cur = ""
        if cur != target:
            need.append((idx, inp))
    if not need:
        return False
    changed = []
    if len(need) == 2:
        res = None
        try:
            res = page.evaluate(_SET_ITEM_JS, target)
        except Exception:
            res = None
        if isinstance(res, list) and len(res) == 2 and all(str(x).strip() == target for x in res):
            try:
                page.wait_for_timeout(20)
                if all((_input_value_bounded(inp) or "").strip() == target for _i, inp in need):
                    changed = ["从", "至"]
                    need = []
            except Exception:
                pass
    for idx, inp in need:
        dismiss_dialogs(page)
        safe_click(page, inp, "物料编码输入框", timeout=2500)
        fill_bounded(inp, target, timeout_ms=2500)
        if not _wait_input_value(page, inp, target, 1.0):
            try:
                now = (_input_value_bounded(inp) or "").strip()
            except Exception:
                now = ""
            side = "从" if idx == 0 else "至"
            raise RuntimeError(f"物料编码（{side}）设置失败: {now!r} != {target!r}")
        changed.append("从" if idx == 0 else "至")
    if changed:
        page.wait_for_timeout(30)
        if target:
            log(f"物料编码筛选已按需更新为 {target}（修改: {'/'.join(changed)}）")
        else:
            log("已按需清空物料编码筛选（其余条件保持不变）")
        return True
    return False


def clear_item_filter(page):
    """只按需清空「物料编码 从/至」两个输入框，不清库存组织/创建日期/送货单状态/送货检验。"""
    return set_item_filter(page, "")


_FORM_TIPS_JS = r"""() => {
  const vis = el => {
    const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.display !== 'none' && s.visibility !== 'hidden';
  };
  return [...document.querySelectorAll('#queryMain .m-form-item-error-tip')]
    .filter(vis).map(el => (el.innerText || '').trim()).filter(Boolean);
}"""


def _visible_form_errors(page):
    """查询页当前可见的表单校验错误文字（如「创建日期不能为空」）。"""
    try:
        tips = page.evaluate(_FORM_TIPS_JS)
    except Exception:
        return ""
    if isinstance(tips, (list, tuple)):
        return " / ".join(str(t) for t in tips if str(t).strip())
    return str(tips or "").strip()


class QueryCapture:
    """抓取 /getDelOrderInfoList 的返回数据。
    给请求编号：find()/arm() 之后只接受本次新发出的请求对应的响应，晚到的旧响应会被忽略；
    响应只在事件回调里登记，JSON 解析放到轮询循环中，避免同步回调里解析大响应阻塞事件循环。
    _req_seq 在响应/requestfailed 时清理，并在 arm() 与超量时裁剪，长时间挂机不会无限增长。"""

    _REQ_MAX = 512
    _REQ_KEEP = 256

    def __init__(self, page):
        self.last = None
        self._seq = 0
        self._arm_seq = 0
        self._req_seq = {}
        self._resp = None
        page.on("request", self._on_req)
        page.on("response", self._on_resp)
        try:
            page.on("requestfailed", self._on_req_failed)
        except Exception:
            pass

    def arm(self):
        """开始一次新查找：清空上次结果，并只接受此后发出的请求的响应。"""
        self.last = None
        self._resp = None
        self._arm_seq = self._seq
        # 上一轮尚未结束的请求已不可能被接受，顺手清理；残留的极晚响应会因不在表内被忽略
        stale = [k for k, v in self._req_seq.items() if v <= self._arm_seq]
        for k in stale:
            self._req_seq.pop(k, None)

    def _on_req(self, req):
        try:
            if "getDelOrderInfoList" in req.url:
                self._seq += 1
                self._req_seq[id(req)] = self._seq
                if len(self._req_seq) > self._REQ_MAX:
                    while len(self._req_seq) > self._REQ_KEEP:
                        self._req_seq.pop(next(iter(self._req_seq)), None)
        except Exception:
            pass

    def _on_req_failed(self, req):
        try:
            if "getDelOrderInfoList" in req.url:
                self._req_seq.pop(id(req), None)
        except Exception:
            pass

    def _on_resp(self, resp):
        try:
            if "getDelOrderInfoList" not in resp.url:
                return
            seq = self._req_seq.pop(id(resp.request), None)
            if seq is None or seq <= self._arm_seq:
                return
            self._resp = resp
        except Exception as exc:
            log(f"捕获 getDelOrderInfoList 响应事件出错: {type(exc).__name__}: {exc}")

    def consume(self):
        """解析已登记的响应并返回数据字典；暂无响应返回 None，解析失败记日志并返回 None。"""
        resp, self._resp = self._resp, None
        if resp is None:
            return None
        try:
            doc = resp.json()
        except Exception as exc:
            log(f"解析 getDelOrderInfoList 响应失败: {type(exc).__name__}: {exc}")
            return None
        self.last = doc
        return doc

    def find(self, page, wait_s=15):
        self.arm()
        ok = safe_click(page, page.get_by_role("button", name="查找", exact=True), "查找")
        if not ok:
            raise RuntimeError("查找 按钮点击失败")
        deadline = time.time() + wait_s
        doc = None
        err_since = None
        while time.time() < deadline:
            doc = self.consume()
            if doc is not None:
                break
            # 没有发出请求且页面出现可见校验错误 → 说明被表单校验拦住，快速失败，别干等 15 秒
            if self._seq <= self._arm_seq:
                tips = _visible_form_errors(page)
                if tips:
                    if err_since is None:
                        err_since = time.time()
                    elif time.time() - err_since >= 0.4:
                        raise RuntimeError("查找被表单校验拦截: " + tips[:120])
                else:
                    err_since = None
            page.wait_for_timeout(40)
        if doc is None:
            doc = self.last
        if doc is None:
            raise RuntimeError("查找 未返回 getDelOrderInfoList 响应")
        d = doc.get("data") or {}
        return d.get("list") or [], d.get("total"), d.get("pages")


def set_inspection_filter_no(page):
    """把查询条件「送货检验」设为 否（接口字段 isqms=N），对应原按键精灵的筛选前置。
    开下拉→选项→校验为整组重试：选项点不到多半是弹窗打断导致下拉收起。"""
    item = _form_item(page, "送货检验")
    hid = item.locator("input[type=hidden]").first
    try:
        cur = (_input_value_bounded(hid) or "").strip()
    except Exception:
        cur = ""
    if cur == "N":
        return False
    opt = page.locator("body > .m-select-dropdown-transfer li.m-select-item:visible").filter(
        has_text=re.compile(r"^\s*否\s*$"))
    ok = choose_dropdown(page, item.locator("input.m-select-input").first, opt, "送货检验", tries=5)
    if ok:
        _wait_input_value(page, hid, "N", 2.0)
    try:
        cur = (_input_value_bounded(hid) or "").strip()
    except Exception:
        cur = ""
    if not ok or cur != "N":
        raise RuntimeError(f"「送货检验」选择 否 失败: hidden={cur!r}")
    return True


def reset_page1(page):
    """把表格分页拨回第 1 页（查询不会自动复位页码）。"""
    items = page.locator("li.m-page-item")
    if not items.count():
        return
    first = items.filter(has_text=re.compile(r"^\s*1\s*$")).first
    try:
        cls = first.get_attribute("class", timeout=1000) or ""
        if "active" not in cls:
            safe_click(page, first, "第 1 页", timeout=2500)
            end = time.time() + 1.5
            while time.time() < end:
                try:
                    cls2 = first.get_attribute("class", timeout=500) or ""
                except Exception:
                    cls2 = ""
                if "active" in cls2:
                    break
                page.wait_for_timeout(40)
            page.wait_for_timeout(80)
    except Exception:
        pass
