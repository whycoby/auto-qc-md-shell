# -*- coding: utf-8 -*-
"""页面常驻弹窗守卫（重点事项待办/通知弹窗）、通用点击与弹窗内按钮点击。"""
from __future__ import annotations

import time

from .console import log


def _call_with_timeout(method, *args, timeout_ms=2500, **kwargs):
    """调用 Playwright locator 方法时传短超时，避免默认 30 秒卡死。
    测试替身的方法可能不接受 timeout 关键字，捕获 TypeError 后按原参数重试。"""
    try:
        return method(*args, timeout=timeout_ms, **kwargs)
    except TypeError:
        return method(*args, **kwargs)


def fill_bounded(loc, value, timeout_ms=2500):
    return _call_with_timeout(loc.fill, value, timeout_ms=timeout_ms)


def focus_bounded(loc, timeout_ms=2500):
    return _call_with_timeout(loc.focus, timeout_ms=timeout_ms)


def input_value_bounded(loc, timeout_ms=2500):
    return _call_with_timeout(loc.input_value, timeout_ms=timeout_ms)


def inner_text_bounded(loc, timeout_ms=2500):
    return _call_with_timeout(loc.inner_text, timeout_ms=timeout_ms)


def get_attribute_bounded(loc, name, timeout_ms=1500):
    return _call_with_timeout(loc.get_attribute, name, timeout_ms=timeout_ms)


def check_bounded(loc, force=False, timeout_ms=2500):
    return _call_with_timeout(loc.check, force=force, timeout_ms=timeout_ms)


def is_checked_bounded(loc, timeout_ms=2500):
    return _call_with_timeout(loc.is_checked, timeout_ms=timeout_ms)


def _eval_condition(page, condition_js, arg=None):
    """执行 JS 条件；arg 不为 None 时作为第二个参数传给 evaluate（兼容旧测试替身）。"""
    if arg is None:
        return bool(page.evaluate(condition_js))
    try:
        return bool(page.evaluate(condition_js, arg))
    except TypeError:
        return bool(page.evaluate(condition_js))


def wait_for_condition(page, condition_js, timeout_s=5.0, poll_ms=40, arg=None):
    """等浏览器内 JS 条件成立（优先 Playwright wait_for_function，满足立即返回，不空等）。
    condition_js 形如 "() => ..."；arg 不为 None 时作为参数传入（如 "(x) => ..."）。
    超时/接口不可用返回 False；页面正在切换文档时用剩余时间重试。"""
    deadline = time.time() + max(0.0, float(timeout_s))
    fn = getattr(page, "wait_for_function", None)
    if callable(fn):
        while True:
            remain = deadline - time.time()
            if remain <= 0:
                try:
                    return _eval_condition(page, condition_js, arg)
                except Exception:
                    return False
            try:
                if arg is None:
                    fn(condition_js, timeout=max(1, int(remain * 1000)))
                else:
                    fn(condition_js, arg=arg, timeout=max(1, int(remain * 1000)))
                return True
            except TypeError:
                if arg is None:
                    raise
                # 测试替身的 wait_for_function 不支持 arg：退回 Python 侧轮询
                break
            except Exception as exc:
                low = str(exc).lower()
                if any(k in low for k in ("execution context", "destroyed", "navigation", "frame was detached")):
                    # 页面正在切文档：稍等后按剩余时间重试，避免把“正在加载”误判成超时
                    try:
                        page.wait_for_timeout(60)
                    except Exception:
                        time.sleep(0.06)
                    continue
                try:
                    return _eval_condition(page, condition_js, arg)
                except Exception:
                    return False
    # 兼容只实现 evaluate/wait_for_timeout 的测试替身
    while True:
        try:
            if _eval_condition(page, condition_js, arg):
                return True
        except Exception:
            pass
        remain_ms = int((deadline - time.time()) * 1000)
        if remain_ms <= 0:
            return False
        try:
            page.wait_for_timeout(min(poll_ms, max(1, remain_ms)))
        except Exception:
            return False


DIALOG_GUARD_JS = r"""
(() => {
  if (window.__mideaDialogGuard) return 'exists';
  window.__mideaDialogGuardLog = window.__mideaDialogGuardLog || [];
  const CLOSE_SEL = '.md-dialog__headerbtn, .md-dialog__close';
  const isVis = (el) => {
    if (!el || !el.getBoundingClientRect) return false;
    const r = el.getBoundingClientRect();
    if (r.width <= 0 || r.height <= 0) return false;
    const s = getComputedStyle(el);
    return s.display !== 'none' && s.visibility !== 'hidden';
  };
  const titleOf = (w) => {
    const t = w.querySelector('.md-dialog__title');
    return ((t && t.innerText) || '').replace(/\s+/g, ' ').trim();
  };
  const isTodo = (w) => w.classList.contains('todo-dialog') || titleOf(w).includes('重点事项待办');
  const last = new WeakMap();
  const sweep = () => {
    const now = Date.now();
    for (const w of document.querySelectorAll('.md-dialog__wrapper')) {
      if (!isTodo(w) || !isVis(w)) continue;
      if (now - (last.get(w) || 0) < 400) continue;   // 同一次弹出最多每 400ms 点一次，等关闭动画
      last.set(w, now);
      const title = titleOf(w) || '重点事项待办';
      if (!w.__mideaLogged) {
        w.__mideaLogged = true;
        window.__mideaDialogGuardLog.push({t: now, title});
        if (window.__mideaDialogGuardLog.length > 50) window.__mideaDialogGuardLog.shift();
      }
      const btn = w.querySelector(CLOSE_SEL);
      if (btn) btn.click(); else w.style.display = 'none';
    }
  };
  window.__mideaDialogGuardSweep = sweep;
  let scheduled = false;
  const kick = () => {
    if (scheduled) return;
    scheduled = true;
    setTimeout(() => { scheduled = false; try { sweep(); } catch (e) {} }, 40);
  };
  try {
    new MutationObserver(kick).observe(document.documentElement, {
      childList: true, subtree: true, attributes: true, attributeFilter: ['class', 'style']
    });
  } catch (e) {}
  window.__mideaDialogGuardTimer = setInterval(kick, 250);
  window.__mideaDialogGuard = true;
  kick();
  return 'installed';
})()
"""


_GUARD_INIT_PAGES = set()


def install_dialog_guard(page):
    """常驻弹窗守卫：页面文档里 Node 一出现「重点事项待办」(.todo-dialog) 立即点关闭按钮。
    - 点击前由 MutationObserver + 250ms 轮询触发，不等 Python 侧动作；
    - 同时注册为 init script，reload/goto 之后的新文档同样自动生效；
    - 每个页面对象只安装一次（当前文档 evaluate 一次 + 注册 init script），之后不再重复 evaluate。"""
    key = id(page)
    if key in _GUARD_INIT_PAGES:
        return
    try:
        page.evaluate(DIALOG_GUARD_JS)
    except Exception:
        pass
    try:
        page.add_init_script(DIALOG_GUARD_JS)
        _GUARD_INIT_PAGES.add(key)
    except Exception:
        pass


_CLOSE_TOP_MD_JS = r"""() => {
  const ws = [...document.querySelectorAll('.md-dialog__wrapper')].filter(w => {
    if (w.__mideaLogged) return false;   // 守卫已接手关闭的重点事项待办（等它退场即可，不重复点）
    const r = w.getBoundingClientRect(); const s = getComputedStyle(w);
    return r.width > 0 && r.height > 0 && s.display !== 'none' && s.visibility !== 'hidden';
  });
  const el = ws[ws.length - 1];
  if (!el) return '';
  const t = el.querySelector('.md-dialog__title');
  const b = el.querySelector('.md-dialog__headerbtn, .md-dialog__close');
  if (b) b.click(); else el.style.display = 'none';
  return ((t && t.innerText) || '').trim() || 'md-dialog';
}"""


_CLOSE_NOTICE_JS = r"""() => {
  const ms = [...document.querySelectorAll('.m-modal')].filter(m => {
    const r = m.getBoundingClientRect(); return r.width > 0 && r.height > 0;
  });
  for (const m of ms) {
    const t = (m.innerText || '').replace(/\s+/g, ' ').trim();
    if (!(t.includes('通知') || t.includes('公告'))) continue;
    const btns = [...m.querySelectorAll('button')];
    const b = btns.find(x => x.innerText.trim() === '取消')
           || btns.find(x => ['我知道了', '关闭'].includes(x.innerText.trim()));
    if (!b) continue;
    b.click();
    return t.slice(0, 40);
  }
  return '';
}"""


_DISMISS_STATE_JS = r"""(closeNotice) => {
  const vis = (el) => {
    if (!el || !el.getBoundingClientRect) return false;
    const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.display !== 'none' && s.visibility !== 'hidden';
  };
  const titleOf = (w) => ((w.querySelector('.md-dialog__title') || {}).innerText || '').trim() || 'md-dialog';
  const isTodo = (w) => w.classList.contains('todo-dialog') || titleOf(w).includes('重点事项待办');
  const isNotice = (m) => {
    const t = (m.innerText || '').replace(/\s+/g, ' ').trim();
    return t.includes('通知') || t.includes('公告');
  };
  const out = {guard: !!window.__mideaDialogGuard, drained: [], notice: '',
               noticeVisible: false, todoVisible: false, visible: []};
  try { if (window.__mideaDialogGuardSweep) window.__mideaDialogGuardSweep(); } catch (e) {}
  try {
    const a = window.__mideaDialogGuardLog || [];
    window.__mideaDialogGuardLog = [];
    out.drained = a;
  } catch (e) {}
  if (closeNotice) {
    for (const m of [...document.querySelectorAll('.m-modal')].filter(vis)) {
      if (!isNotice(m)) continue;
      const t = (m.innerText || '').replace(/\s+/g, ' ').trim();
      const btns = [...m.querySelectorAll('button')];
      const b = btns.find(x => x.innerText.trim() === '取消')
             || btns.find(x => ['我知道了', '关闭'].includes(x.innerText.trim()));
      if (!b) continue;
      b.click();
      out.notice = t.slice(0, 40);
      break;
    }
  }
  out.noticeVisible = [...document.querySelectorAll('.m-modal')].filter(vis).some(m => {
    if (!isNotice(m)) return false;
    const btns = [...m.querySelectorAll('button')];
    return btns.some(x => x.innerText.trim() === '取消'
      || ['我知道了', '关闭'].includes(x.innerText.trim()));
  });
  for (const w of document.querySelectorAll('.md-dialog__wrapper')) {
    if (!vis(w)) continue;
    if (isTodo(w)) out.todoVisible = true;
    if (w.__mideaLogged) continue;
    out.visible.push(titleOf(w));
  }
  return out;
}"""


_NO_TODO_VISIBLE_JS = r"""() => ![...document.querySelectorAll('.md-dialog__wrapper')].some(w => {
  const t = w.querySelector('.md-dialog__title');
  if (!(w.classList.contains('todo-dialog') || ((t && t.innerText) || '').includes('重点事项待办'))) return false;
  const r = w.getBoundingClientRect(); const s = getComputedStyle(w);
  return r.width > 0 && r.height > 0 && s.display !== 'none' && s.visibility !== 'hidden';
})"""


_NO_NOTICE_VISIBLE_JS = r"""() => ![...document.querySelectorAll('.m-modal')].some(m => {
  const r = m.getBoundingClientRect(); const s = getComputedStyle(m);
  if (!(r.width > 0 && r.height > 0 && s.display !== 'none' && s.visibility !== 'hidden')) return false;
  const t = (m.innerText || '').replace(/\s+/g, ' ').trim();
  if (!(t.includes('通知') || t.includes('公告'))) return false;
  return [...m.querySelectorAll('button')].some(x => x.innerText.trim() === '取消'
    || ['我知道了', '关闭'].includes(x.innerText.trim()));
})"""


def _md_dialog_gone_js(prev_count):
    """等未登录的可见 md-dialog 数量少于 prev_count（刚关掉的那一个退场即可，叠着多个不空等）。"""
    return r"""() => {
      const n = [...document.querySelectorAll('.md-dialog__wrapper')].filter(w => {
        if (w.__mideaLogged) return false;
        const r = w.getBoundingClientRect(); const s = getComputedStyle(w);
        return r.width > 0 && r.height > 0 && s.display !== 'none' && s.visibility !== 'hidden';
      }).length;
      return n < %d;
    }""" % max(0, int(prev_count))


def _log_drained(items):
    for it in items or []:
        log("已关闭弹窗(自动): " + str((it or {}).get("title") or "重点事项待办")[:40])
    return bool(items)


def dismiss_dialogs(page, max_n=6, wait_s=0):
    """关闭「重点事项待办」等 md-dialog 遮挡框，以及通知/公告类 m-modal（不关业务模态框）。
    - 每个页面对象只安装一次 JS 常驻守卫（init script 保证新文档也自动生效）；
    - 每轮用一次 evaluate 完成「守卫扫描 + 取自动关闭日志 + 关通知 + 查可见弹窗」；
    - 其余可见 md-dialog 用纯 JS 关闭（不经过 locator 解析：元素若在关闭动画中消失，
      locator.element_handle() 会空等默认 30 秒，之前就是这样卡住过）；
    - wait_s>0 时最多等这么久让弹窗出现（或等守卫自动关掉它）；
    - 守卫自动关闭的弹窗补记为日志；
    - 关闭后不再固定 sleep：只在弹窗仍可见时用条件等待退场（已消失立即返回），随后马上继续。"""
    install_dialog_guard(page)
    wait_until = time.time() + max(wait_s, 0)
    closed_any = False
    closed = 0
    first = True
    while True:
        try:
            state = page.evaluate(_DISMISS_STATE_JS, bool(first)) or {}
        except Exception:
            state = {}
        first = False
        if not state.get("guard"):
            # 当前文档里没有守卫（例如新文档 init script 尚未执行）：补注入一次
            try:
                page.evaluate(DIALOG_GUARD_JS)
            except Exception:
                pass
        if _log_drained(state.get("drained")):
            closed_any = True
            if state.get("todoVisible"):
                # 等守卫关掉的待办框退场：条件满足立即返回（已消失则 0 等待）
                wait_for_condition(page, _NO_TODO_VISIBLE_JS, 0.8)
                try:
                    state = page.evaluate(_DISMISS_STATE_JS, False) or {}
                except Exception:
                    state = {}
                _log_drained(state.get("drained"))
        notice = state.get("notice") or ""
        if notice:
            log("已关闭通知弹窗: " + notice)
            closed_any = True
            if state.get("noticeVisible"):
                wait_for_condition(page, _NO_NOTICE_VISIBLE_JS, 0.8)
                try:
                    state = page.evaluate(_DISMISS_STATE_JS, False) or {}
                except Exception:
                    state = {}
                _log_drained(state.get("drained"))
        titles = state.get("visible") or []
        if titles:
            if closed >= max_n:
                return
            try:
                title = page.evaluate(_CLOSE_TOP_MD_JS) or titles[-1]
            except Exception:
                title = titles[-1]
            closed += 1
            log("已关闭弹窗: " + str(title)[:40])
            # 只等刚关的这一个退场（条件满足立即返回）；叠着多个时马上关下一个
            wait_for_condition(page, _md_dialog_gone_js(len(titles)), 1.5)
            wait_until = time.time()  # 关掉一个后只对后续已出现的做快查，不再等满
            continue
        # 当前没有可见遮挡框：立即返回，不再固定等待复查
        if closed_any or closed or time.time() >= wait_until:
            return
        page.wait_for_timeout(100)


def safe_click(page, loc, what="元素", timeout=3000, tries=3):
    """点击元素；若被「重点事项待办」等 md-dialog 遮挡，先关遮挡框再重试。"""
    for attempt in range(tries):
        dismiss_dialogs(page)
        try:
            loc.click(timeout=timeout)
            return True
        except Exception as e:
            if attempt == tries - 1:
                log(f"点击{what}失败: " + str(e)[:80])
                return False
            page.wait_for_timeout(200)
    return False


def click_in_modal(page, name="确定", timeout=2500, tries=3):
    """点击当前可见 m-modal 中文字为 name 的按钮；被 md-dialog 遮挡时先关闭遮挡框再试。"""
    for attempt in range(tries):
        dismiss_dialogs(page)
        m = page.locator(".m-modal:visible").last
        btn = m.get_by_role("button", name=name).first
        try:
            if not btn.count():
                return False
        except Exception:
            return False
        try:
            btn.click(timeout=timeout)
            return True
        except Exception as e:
            if attempt == tries - 1:
                log(f"点击提示框「{name}」失败: " + str(e)[:80])
                return False
            page.wait_for_timeout(200)
    return False
