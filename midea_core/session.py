# -*- coding: utf-8 -*-
"""会话与登录：当前页面状态检测、自动登录、进入「送货单打印及质检录入」模块与登录失效判断。"""
from __future__ import annotations

import re
import time
from collections import OrderedDict

from . import credentials, session_coord
from .browser import _gsc_route
from .console import log
from .constants import FORM_HASH, LOGIN_URL, MENU_TARGET, QUERY_HASH, QUERY_URL
from .credentials import credentials_help_text
from .dialogs import (_CLOSE_NOTICE_JS, check_bounded, dismiss_dialogs, fill_bounded,
                      inner_text_bounded, install_dialog_guard, is_checked_bounded,
                      safe_click, wait_for_condition)
from .query import _QUERY_READY_JS, _capture_default_dates

def _page_text(page, n=200):
    try:
        return inner_text_bounded(page.locator("body"), timeout_ms=1500).replace("\n", " ")[:n]
    except Exception:
        return ""


def _login_state(page):
    """判定 GSC 登录状态: signin(统一认证页) / workbench(已进工作台) / logged_in(登录页已登录面板) /
    guest(登录页游客，有「登录」按钮) / unknown。"""
    low = page.url.lower()
    if "signin.midea.com" in low:
        return "signin"
    try:
        if "gsc.html" in low:
            route = _gsc_route(page.url) or ""
            if "login" not in route.lower():
                return "workbench"
        tool = page.locator(".login-panel-tool button:visible")
        if tool.filter(has_text="进入工作台").count() or page.locator(".login-panel-links a:visible").filter(has_text="注销登录").count():
            return "logged_in"
        if tool.filter(has_text=re.compile(r"^\s*登录\s*$")).count():
            return "guest"
        if page.locator("#username").count():
            return "signin"
    except Exception:
        pass
    return "unknown"


PAGE_STATE_LABELS = OrderedDict([
    ("query", "查询页（已登录）"),
    ("form", "检验表页（已登录）"),
    ("gsc_other", "GSC 其它页面（已登录）"),
    ("login_ready", "登录页（已登录面板）"),
    ("login_guest", "登录页（未登录）"),
    ("signin", "统一认证页"),
    ("other", "其它页面/无法识别"),
])


PAGE_STATE_PLAN = {
    "query": "跳过登录与进入模块，直接从查询页开始",
    "form": "跳过登录，用 hash 路由切回查询页（不重载）",
    "gsc_other": "跳过登录，用 hash 路由切回查询页（不重载）",
    "login_ready": "从登录页「进入工作台」继续",
    "login_guest": "从登录页「登录」按钮继续",
    "signin": "在统一认证页直接填账号密码登录",
    "other": "完整流程（打开登录页 → 自动登录 → 进入模块）",
}


def _detect_page_state(page, query_wait_ms=2000):
    """只读检测当前标签页停在 GSC 流程的哪一步（不导航、不点击）：
    query=查询页就绪 / form=检验表页 / gsc_other=GSC 其它页面（三者均已登录）/
    login_ready=登录页已登录面板 / login_guest=登录页游客 / signin=统一认证页 / other=其它页面。
    查询页刚切换过来时 #queryMain 可能还在渲染，最多等 query_wait_ms。"""
    try:
        url = page.url or ""
    except Exception:
        return "other"
    low = url.lower()
    if "gsc.html" in low:
        try:
            route = _gsc_route(url)
            if route == QUERY_HASH:
                if page.locator("#queryMain").count() > 0:
                    return "query"
                if query_wait_ms:
                    try:
                        page.wait_for_selector("#queryMain", timeout=query_wait_ms)
                    except Exception:
                        pass
                    if page.locator("#queryMain").count() > 0:
                        return "query"
                return "gsc_other"
            if route == FORM_HASH:
                return "form"
            if not (route and "login" in route.lower()):
                return "gsc_other"
        except Exception:
            return "gsc_other"
    try:
        st = _login_state(page)
    except Exception:
        return "other"
    if st == "unknown" and "gsc.midea.com" in low and "login" in low:
        # /gn/#/gn/login 登录落地页的面板由前端异步渲染：短暂轮询到面板状态，
        # 避免把“正在渲染的登录页”误判为其它页面再去反复打开登录地址。
        deadline = time.time() + 1.2
        while st == "unknown" and time.time() < deadline:
            try:
                page.wait_for_timeout(100)
            except Exception:
                time.sleep(0.1)
            try:
                st = _login_state(page)
            except Exception:
                st = "unknown"
    if st == "signin":
        return "signin"
    if st == "logged_in":
        return "login_ready"
    if st == "guest":
        return "login_guest"
    if st == "workbench":
        return "gsc_other"
    return "other"


def _wait_state(page, timeout, want=None):
    """轮询登录状态直到满足条件或超时。
    guest 必须连续 2 秒都是游客态才确认（登录页面板先渲染「游客/登录」占位，
    用户信息稍后才填上，读一次就下结论会把已登录误判成未登录）。
    其它状态（logged_in / workbench / signin）立即确认。"""
    deadline = time.time() + timeout
    guest_since = None
    last = "unknown"
    while time.time() < deadline:
        page.wait_for_timeout(120)
        st = _login_state(page)
        last = st
        if st == "guest":
            if guest_since is None:
                guest_since = time.time()
            confident = time.time() - guest_since >= 1.5
        else:
            guest_since = None
            confident = st != "unknown"
        if confident and (want is None or st in want):
            return st
    return last


def _submit_signin(page, username, password):
    """在美的统一认证页填账号密码、勾选协议并提交，等跳回 GSC。"""
    log(f"统一认证页：自动输入账号 {username} 并登录")
    try:
        page.wait_for_selector("#username", timeout=15000)
        fill_bounded(page.locator("#username"), username, timeout_ms=5000)
        fill_bounded(page.locator("#password"), password, timeout_ms=5000)
        for name in ("mas_remember_me", "private_url_a"):
            cb = page.locator(f"input[name={name}]")
            try:
                if cb.count() and not is_checked_bounded(cb.first, timeout_ms=2500):
                    check_bounded(cb.first, force=True, timeout_ms=2500)
            except Exception:
                pass
        btn = page.locator("button.login-button:visible").first
        if not btn.count():
            btn = page.locator("button:visible").filter(has_text=re.compile(r"^\s*登录\s*$")).first
        btn.click(timeout=5000)
    except Exception as e:
        raise RuntimeError("自动登录表单操作失败: " + str(e)[:100])

    deadline = time.time() + 40
    last_url = ""
    while time.time() < deadline:
        page.wait_for_timeout(120)
        last_url = page.url
        low = last_url.lower()
        if "signin.midea.com" not in low and "gsc.midea.com" in low:
            log("登录成功: " + page.url[:100])
            dismiss_dialogs(page)
            return
    raise RuntimeError("自动登录未成功（仍停留在统一认证页）: " + _page_text(page, 160) + " @ " + last_url[:100])


def auto_login(page, username=None, password=None):
    """确保处于已登录状态：先检测当前页面，已登录或已在登录流程中途时从当前步骤继续；
    只有当前页面与 GSC 登录无关/无法识别时，才打开 GSC 登录地址走完整流程。
    - 已在 GSC 内（gsc.html 查询页/检验表页/其它页）：直接通过；
    - 登录页显示用户面板（「进入工作台」）：已是登录状态，直接通过；
    - 登录页游客态：点「登录」→ 统一认证页自动填 #username / #password、勾选协议 →
      点登录并等跳回 GSC；若点登录后被既有 SSO 会话直接弹回已登录面板，则直接通过；
    - 已在统一认证页（signin.midea.com）：直接填账号密码提交，不再回登录页。"""
    if username is None:
        username = credentials.GSC_USER
    if password is None:
        password = credentials.GSC_PASS
    if not username or not password:
        log("提示: " + (credentials_help_text() or "未配置登录账号或密码").replace("\n", " "))
    state = _detect_page_state(page)
    opened = False
    for _ in range(5):
        if state in ("query", "form", "gsc_other"):
            log(f"已在 GSC 内（{PAGE_STATE_LABELS[state]}），无需登录")
            dismiss_dialogs(page)
            return
        if state == "login_ready":
            log("已是登录状态（登录页显示「进入工作台」）")
            dismiss_dialogs(page)
            return
        if state == "login_guest":
            log("未登录：点击登录页「登录」进入统一认证…")
            btn = page.locator(".login-panel-tool button:visible").filter(has_text=re.compile(r"^\s*登录\s*$")).first
            if not safe_click(page, btn, "登录按钮", timeout=5000):
                raise RuntimeError("点击登录页「登录」按钮失败")
            # 正常会跳到 signin；若浏览器还持有 SSO 会话，会被直接弹回已登录面板
            _wait_state(page, 25, want=("signin", "logged_in", "workbench"))
            state = _detect_page_state(page)
            continue
        if state == "signin":
            # 给 SSO 自动弹回 GSC 留一个短暂观察窗口（条件满足立即结束，不固定空等满）
            bounce_deadline = time.time() + 0.8
            cur = "signin"
            while time.time() < bounce_deadline:
                page.wait_for_timeout(120)
                cur = _login_state(page)
                if cur in ("logged_in", "workbench"):
                    break
            if cur in ("logged_in", "workbench"):
                state = _detect_page_state(page)  # 被 SSO 弹回 GSC，已有登录态
                continue
            _submit_signin(page, username, password)
            return
        if opened:
            raise RuntimeError("未识别的登录页状态: " + page.url[:100] + " | " + _page_text(page, 120))
        log("打开 GSC 登录页: " + LOGIN_URL)
        page.goto(LOGIN_URL, wait_until="domcontentloaded", timeout=60000)
        opened = True
        _wait_state(page, 15)
        state = _detect_page_state(page)
    raise RuntimeError("自动登录流程未收敛: state=" + state + " url=" + page.url[:100])


def _close_workbench_notice(page, wait_s=4):
    """工作台上的通知类弹窗（如「开票系统切换通知」）可能比页面晚一点弹出来：
    在 wait_s 内反复检查，出现即点「取消」关闭；已关过就不再等。"""
    deadline = time.time() + wait_s
    while True:
        try:
            nt = page.evaluate(_CLOSE_NOTICE_JS) or ""
        except Exception:
            nt = ""
        if nt:
            log("已关闭工作台通知弹窗: " + nt)
            page.wait_for_timeout(400)
            return True
        if time.time() >= deadline:
            return False
        page.wait_for_timeout(120)


def _click_module_menu(page):
    """在工作台左侧菜单点击 物流配送 → 送货单打印及质检录入（模组化大菜单用 JS click，避免悬停丢失）。"""
    js = r"""() => {
        const sp = [...document.querySelectorAll('span.level3-tilte')]
            .find(s => s.innerText.trim() === '送货单打印及质检录入');
        if (!sp) return 'nospan';
        sp.click();
        return 'clicked';
    }"""
    for _ in range(5):
        try:
            # 先「点/悬停」一级菜单 物流配送，让二级大菜单渲染出来
            page.evaluate(
                r"""() => {
                    const li = [...document.querySelectorAll('li.md-submenu')]
                        .find(l => (l.innerText || '').includes('物流配送'));
                    if (!li) return false;
                    const t = li.querySelector('.md-submenu__title') || li;
                    t.click();
                    return true;
                }"""
            )
            # 二级菜单渲染是异步的：短轮询出现即点，代替固定 500ms 等待
            sub_deadline = time.time() + 1.0
            while True:
                if page.evaluate(js) == "clicked":
                    return True
                if time.time() >= sub_deadline:
                    break
                page.wait_for_timeout(80)
        except Exception:
            pass
        page.wait_for_timeout(80)
    return False


def _route_to_query(page, wait_s=10):
    """已在 gsc.html 单页应用内时，用 hash 路由切到查询页（不重载文档，等同 goto_query 的做法）。
    成功（到达查询页且 #queryMain 已渲染）返回 True；失败返回 False（不抛错，由调用方决定回退）。"""
    try:
        if _gsc_route(page.url) != QUERY_HASH:
            page.evaluate("() => { location.hash = '#/purchaseDistribution/deliveryOrderQuery'; }")
    except Exception as exc:
        log("hash 路由切换查询页出错: " + str(exc)[:100])
        return False
    deadline = time.time() + wait_s
    while time.time() < deadline:
        try:
            low = (page.url or "").lower()
            if "signin.midea.com" in low or "/login" in low:
                return False
            if _gsc_route(page.url) == QUERY_HASH and page.locator("#queryMain").count() > 0:
                return True
        except Exception:
            pass
        page.wait_for_timeout(80)
    return False


def _wait_query_or_login(page, timeout_s=12.0):
    """等待页面进入查询页或识别为登录页（短间隔轮询，条件满足立即返回）。
    返回 "query" / "login" / "timeout"。"""
    deadline = time.time() + max(0.0, float(timeout_s))
    while time.time() < deadline:
        try:
            low = (page.url or "").lower()
            if "signin.midea.com" in low:
                return "login"
            try:
                route = _gsc_route(page.url) or ""
            except Exception:
                route = ""
            if route and "login" in route.lower():
                return "login"
            if _gsc_route(page.url) == QUERY_HASH:
                try:
                    if page.evaluate(_QUERY_READY_JS):
                        return "query"
                except Exception:
                    pass
                try:
                    if page.locator("#queryMain").count() > 0:
                        return "query"
                except Exception:
                    pass
            if "gsc.midea.com" in low and "login" in low and "gsc.html" not in low:
                return "login"
        except Exception:
            pass
        try:
            page.wait_for_timeout(100)
        except Exception:
            time.sleep(0.1)
    return "timeout"


def _wait_query_page_ready(page, timeout_s=3.0):
    """等查询页关键筛选控件可用（满足立即返回）；超时退回检查 #queryMain 是否存在。"""
    try:
        if wait_for_condition(page, _QUERY_READY_JS, timeout_s):
            return True
    except Exception:
        pass
    try:
        return page.locator("#queryMain").count() > 0
    except Exception:
        return False


def _enter_workbench_from_login_page(page, button_timeout=12.0, nav_timeout=20.0):
    """从登录落地页（如 /gn/#/gn/login）进入工作台 gsc.html：
    - 已登录面板（有「进入工作台」按钮）：按钮出现立即点，随后轮询到 gsc.html 立即返回；
    - 未登录（游客「登录」按钮 / 统一认证页）：识别后立刻抛出“需先登录”，
      交给 prepare_session 走自动登录，不再先干等 15 秒按钮再干等 25 秒跳转。"""
    guest_since = None
    deadline = time.time() + button_timeout
    clicked = False
    while time.time() < deadline:
        low = (page.url or "").lower()
        if "gsc.html" in low and not ("login" in (_gsc_route(page.url) or "").lower()):
            return
        if "signin.midea.com" in low:
            raise RuntimeError("当前为统一认证登录页，需要先完成登录")
        try:
            st = _login_state(page)
        except Exception:
            st = "unknown"
        if st == "guest":
            if guest_since is None:
                guest_since = time.time()
            elif time.time() - guest_since >= 1.0:
                raise RuntimeError("当前为未登录登录页，需要先登录: " + page.url[:100])
        else:
            guest_since = None
        try:
            btn = page.locator("button:visible").filter(has_text="进入工作台")
            if btn.count():
                log("点击「进入工作台」…")
                safe_click(page, btn.first, "进入工作台", timeout=5000)
                clicked = True
                break
        except Exception:
            pass
        try:
            page.wait_for_timeout(100)
        except Exception:
            time.sleep(0.1)
    if "gsc.html" in (page.url or "") and not ("login" in (_gsc_route(page.url) or "").lower()):
        return
    if not clicked:
        if guest_since is not None:
            raise RuntimeError("当前为未登录登录页，需要先登录: " + page.url[:100])
        raise RuntimeError("未进入 GSC 工作台: " + page.url[:100] + "（未找到「进入工作台」按钮）")
    end = time.time() + nav_timeout
    while time.time() < end:
        if "gsc.html" in (page.url or "") and not ("login" in (_gsc_route(page.url) or "").lower()):
            break
        try:
            st = _login_state(page)
        except Exception:
            st = "unknown"
        if st in ("guest", "signin"):
            raise RuntimeError("点击「进入工作台」后回到登录页: " + page.url[:100])
        try:
            page.wait_for_timeout(100)
        except Exception:
            time.sleep(0.1)
    if not ("gsc.html" in (page.url or "") and not ("login" in (_gsc_route(page.url) or "").lower())):
        raise RuntimeError("未进入 GSC 工作台: " + page.url[:100])


def enter_module(page):
    """进入「物流配送 → 送货单打印及质检录入」模块（到查询页）。
    - 已在查询页：直接返回；
    - 已在 gsc.html 单页应用内（检验表页/工作台/其它模块）：跳过「进入工作台」与菜单点击，
      先用 hash 路由切回查询页（不重载；筛选未改动时顺带抓一次默认日期）；未成功再走原菜单/直达地址流程；
    - 不在 GSC 应用内（登录页已登录面板）：点「进入工作台」→ 关通知 → 点菜单 → 抓默认日期；
    - 登录页未登录/统一认证页：立即抛错交给登录流程（不等待固定 15+25 秒）。"""
    if _gsc_route(page.url) == QUERY_HASH and page.locator("#queryMain").count():
        _wait_query_page_ready(page, 2.0)
        _capture_default_dates(page)
        return
    if "gsc.html" in page.url:
        dismiss_dialogs(page)
        log("已在 GSC 单页应用内，用 hash 路由切回查询页（不重载）…")
        if _route_to_query(page):
            dismiss_dialogs(page)
            _close_workbench_notice(page, wait_s=1)
            _wait_query_page_ready(page, 2.0)
            _capture_default_dates(page)
            log("已进入模块: 物流配送 → " + MENU_TARGET + " (" + page.url[:90] + ")")
            return
        if "gsc.html" not in page.url:
            raise RuntimeError("未能回到查询页（页面已跳转到: " + page.url[:100] + "）")
        log("hash 路由未到查询页，改用菜单/直达地址进入")
    else:
        _enter_workbench_from_login_page(page)
        dismiss_dialogs(page)
        _close_workbench_notice(page, wait_s=2.5)   # 通知弹窗可能晚 1~3 秒才弹出，出现即关

    clicked = _click_module_menu(page)
    if clicked:
        deadline = time.time() + 12
        while time.time() < deadline:
            if _gsc_route(page.url) == QUERY_HASH and page.locator("#queryMain").count():
                break
            page.wait_for_timeout(120)
    if _gsc_route(page.url) != QUERY_HASH or not page.locator("#queryMain").count():
        log("菜单进入未生效，改为直达查询页地址")
        page.goto(QUERY_URL, wait_until="domcontentloaded", timeout=60000)
        status = _wait_query_or_login(page, 15.0)
        if status == "login":
            raise RuntimeError("未能进入查询页（页面跳转到登录页）: " + page.url[:100])
        if status != "query":
            page.wait_for_selector("#queryMain", timeout=5000)
    log("已进入模块: 物流配送 → " + MENU_TARGET + " (" + page.url[:90] + ")")
    # 页面加载完即开始，不等弹窗；「重点事项待办」由常驻守卫自动关闭，通知弹窗顺手关一次
    dismiss_dialogs(page)
    _close_workbench_notice(page, wait_s=1)
    _wait_query_page_ready(page, 2.0)
    _capture_default_dates(page)


def _use_ready_session(page):
    """已有其它标签页/进程完成登录（会话就绪标记有效）时，让当前标签页直接进入查询页并跳过登录。"""
    state = _detect_page_state(page, query_wait_ms=600)
    if state == "query":
        install_dialog_guard(page)
        dismiss_dialogs(page)
        _wait_query_page_ready(page, 2.0)
        _capture_default_dates(page)
        return True
    if state in ("form", "gsc_other"):
        install_dialog_guard(page)
        dismiss_dialogs(page)
        try:
            enter_module(page)
            log("复用已登录会话（其它标签页已完成登录），直接开始操作")
            return True
        except Exception:
            pass
    try:
        page.goto(QUERY_URL, wait_until="domcontentloaded", timeout=25000)
    except Exception:
        return False
    if _wait_query_or_login(page, 12.0) != "query":
        return False
    install_dialog_guard(page)
    dismiss_dialogs(page)
    _wait_query_page_ready(page, 2.0)
    _capture_default_dates(page)
    log("复用已登录会话（其它标签页已完成登录），直接开始操作")
    return True


def coordinated_prepare_session(page, username=None, password=None, wait_timeout=60.0):
    """多标签/多进程共用的会话准备：
    - 当前页已在查询页：立即确认就绪并写标记；
    - 标记显示其它标签页刚完成登录：直接复用登录态进入查询页，不再登录；
    - 否则只让一个标签页/进程拿到引导锁执行 prepare_session，其余等待标记；
      登录失效时先清标记，再由拿到锁的一个标签页重新登录并更新标记。
    短轮询 + 条件就绪，不等待固定秒数。"""
    if username is None:
        username = credentials.GSC_USER
    if password is None:
        password = credentials.GSC_PASS
    state = _detect_page_state(page, query_wait_ms=600)
    if state == "query":
        install_dialog_guard(page)
        dismiss_dialogs(page)
        _wait_query_page_ready(page, 2.0)
        _capture_default_dates(page)
        session_coord.mark_session_ready()
        return
    if session_coord.session_ready_fresh() and _use_ready_session(page):
        return
    for _attempt in range(2):
        lock, status = session_coord.acquire_bootstrap_lock(
            wait_timeout, should_reuse=session_coord.session_ready_fresh)
        if lock is None:
            if status == "ready":
                if session_coord.session_ready_fresh() and _use_ready_session(page):
                    return
                session_coord.clear_session_ready()
                continue
            log("等待其它标签页登录超时，改为当前标签页自行登录")
            prepare_session(page, username, password)
            session_coord.mark_session_ready()
            return
        try:
            if session_coord.session_ready_fresh() and _use_ready_session(page):
                return
            log("当前标签页负责预登录（其它并行标签页将复用登录态）")
            prepare_session(page, username, password)
            session_coord.mark_session_ready()
        finally:
            lock.release()
        return
    # 标记就绪但当前页无法复用：清掉标记后本页自行登录一次
    prepare_session(page, username, password)
    session_coord.mark_session_ready()


def prepare_session(page, username=None, password=None):
    """先检测当前标签页状态，再决定从哪一步开始（不再每次都从登录页重来）：
    - 查询页（已登录）：跳过登录与进入模块，直接开始业务；
    - 检验表页 / GSC 其它页（已登录）：跳过登录，用 hash 路由切回查询页（不重载）；
    - 登录页（已登录面板/游客）或统一认证页：从对应步骤继续登录，不再重复打开登录页；
    - 其它页面：完整流程（打开登录页 → 自动登录 → 进入模块）。
    复用页面时若登录已失效（路由/进入时被带到登录/统一认证页），自动改从登录流程重来一次。
    username/password 为 None 时取 credentials 模块当前加载的账号密码。"""
    if username is None:
        username = credentials.GSC_USER
    if password is None:
        password = credentials.GSC_PASS
    for attempt in (1, 2):
        state = _detect_page_state(page)
        if attempt == 1:
            log(f"当前页面检测: {PAGE_STATE_LABELS.get(state, state)} → {PAGE_STATE_PLAN.get(state, '')}")
        else:
            log(f"重新检测当前页面: {PAGE_STATE_LABELS.get(state, state)} → 改从登录流程开始")
        if state == "query":
            install_dialog_guard(page)
            dismiss_dialogs(page)
            _wait_query_page_ready(page, 2.0)
            _capture_default_dates(page)
            return
        if state in ("form", "gsc_other"):
            install_dialog_guard(page)
            dismiss_dialogs(page)
            try:
                enter_module(page)
                return
            except Exception as exc:
                nxt = _detect_page_state(page)
                if attempt == 1 and nxt in ("login_ready", "login_guest", "signin", "other"):
                    log(f"页面当前无法直接回到查询页（{type(exc).__name__}: {exc}），改从登录流程开始")
                    continue
                raise
        auto_login(page, username, password)
        enter_module(page)
        return


def _session_looks_expired(page, exc=None):
    """判断异常是否由登录态失效引起：页面被带到登录/统一认证页，或报错信息含「未登录」。"""
    try:
        low = (page.url or "").lower()
    except Exception:
        low = ""
    if "signin.midea.com" in low or "/login" in low:
        return True
    return bool(exc is not None and re.search(r"未登录", str(exc)))
