# -*- coding: utf-8 -*-
"""Chrome 查找/启动（调试端口 9222）、CDP 连接与标签页优先级选择。"""
from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path

from . import paths
from .console import log
from .constants import CDP_PORT, FORM_HASH, QUERY_HASH

PROFILE_DIR = paths.PROFILE_DIR

# 无头执行开关（启动界面「无头执行」勾选 / --headless）：True 时 ensure_chrome 用 --headless=new 启动，不显示浏览器窗口
HEADLESS = False


def set_headless(on=True):
    """设置无头执行开关（True=不显示浏览器窗口，后台执行）。"""
    global HEADLESS
    HEADLESS = bool(on)

CHROME_CANDIDATES = (
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    str(Path(os.environ.get("LOCALAPPDATA", "")) / "Google" / "Chrome" / "Application" / "chrome.exe"),
)


def find_chrome():
    for p in CHROME_CANDIDATES:
        if p and Path(p).exists():
            return p
    try:
        import winreg
        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                with winreg.OpenKey(hive, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe") as k:
                    p = winreg.QueryValueEx(k, "")[0].strip('"')
                    if p and Path(p).exists():
                        return p
            except OSError:
                continue
    except ImportError:
        pass
    import shutil
    return shutil.which("chrome") or shutil.which("chrome.exe")


def _cdp_alive(port=CDP_PORT):
    import http.client
    import urllib.request
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=1.5) as r:
            return r.status == 200
    except (OSError, ValueError, http.client.HTTPException):
        return False


def _cdp_version(port=CDP_PORT):
    """读 CDP /json/version 的 JSON（失败返回 None）。"""
    import json
    import urllib.request
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=1.5) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except Exception:
        return None


def _cdp_is_headless(port=CDP_PORT):
    """端口上的 Chrome 是否无头（/json/version 的 User-Agent 含 Headless）。"""
    v = _cdp_version(port) or {}
    return "headless" in str(v.get("User-Agent") or "").lower()


def _close_chrome_for_profile():
    """关闭使用本程序 profile（.chrome-bot）的 Chrome 进程（只关本程序 profile 的，不动用户自己的 Chrome）。
    返回被关闭的进程数（0 表示没找到或失败）。"""
    if os.name != "nt":
        return 0
    ps = (
        "Get-CimInstance Win32_Process -Filter \"Name='chrome.exe'\" | "
        "Where-Object { $_.CommandLine -and ($_.CommandLine -like '*--user-data-dir*') -and "
        "($_.CommandLine -like '*chrome-bot*') } | ForEach-Object { $_.ProcessId }"
    )
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps],
            capture_output=True, text=True, timeout=15,
        ).stdout or ""
    except Exception:
        return 0
    pids = [int(line.strip()) for line in out.splitlines() if line.strip().isdigit()]
    n = 0
    for pid in pids:
        try:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)],
                           capture_output=True, timeout=10)
            n += 1
        except Exception:
            pass
    return n


def _port_open(port=CDP_PORT):
    import socket
    try:
        with socket.create_connection(("127.0.0.1", int(port)), timeout=0.6):
            return True
    except OSError:
        return False


def ensure_chrome(port=CDP_PORT):
    """确保调试端口（默认 9222）的 Chrome 在跑；不在则用独立进程拉起（不随本脚本退出而关闭）。
    HEADLESS=True 时用 --headless=new 无头启动（不显示窗口）；端口上已有可见 Chrome 时先关闭本程序 profile 的 Chrome 再重启为无头。"""
    if _cdp_alive(port):
        cur_headless = _cdp_is_headless(port)
        if HEADLESS == cur_headless:
            return False
        # 现有 Chrome 与本次运行方式（无头 / 有头）不一致：关闭本程序 profile 的 Chrome 后按本次方式重启
        if not _close_chrome_for_profile():
            raise RuntimeError(
                f"调试端口 {port} 上已有{'无头' if cur_headless else '可见'} Chrome，且不是本程序 profile 启动的，"
                f"无法切换{'无头' if HEADLESS else '有头'}执行；请先手动关闭该浏览器再重试")
        log(f"已关闭端口 {port} 上的{'无头' if cur_headless else '可见'} Chrome，"
            f"按本次方式（{'无头' if HEADLESS else '有头'}）重新启动")
        deadline = time.time() + 10
        while time.time() < deadline and _cdp_alive(port):
            time.sleep(0.2)
        if _cdp_alive(port):
            raise RuntimeError(f"调试端口 {port} 上的 Chrome 未能关闭，无法切换执行方式")
    if _port_open(port):
        # 端口已监听但不是可用的 CDP：可能是刚启动的 Chrome 尚未就绪，也可能是其它程序占用
        for _ in range(4):
            time.sleep(0.4)
            if _cdp_alive(port):
                return False
        if _port_open(port):
            raise RuntimeError(
                f"调试端口 {port} 已被其它程序占用（不是可用的 Chrome 调试接口）。"
                f"请关闭占用端口 {port} 的程序，或更换端口后重试")
    exe = find_chrome()
    if not exe:
        raise RuntimeError("未找到 Google Chrome：请先在本机安装 Chrome（官网 https://www.google.com/chrome/ ，"
                           "装好后无需任何设置），或把 chrome.exe 加到 PATH 后重试")
    flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    try:
        # 新启动的 Chrome 使用全新进程：旧的会话就绪标记不再可信
        from .session_coord import clear_session_ready
        clear_session_ready()
    except Exception:
        pass
    log(f"启动 Chrome: {exe}  profile={PROFILE_DIR}" + ("（无头执行，不显示窗口）" if HEADLESS else ""))
    chrome_args = [
        exe, f"--remote-debugging-port={port}", f"--user-data-dir={PROFILE_DIR}",
        "--no-first-run", "--no-default-browser-check",
        "--disable-background-timer-throttling", "--disable-backgrounding-occluded-windows",
        "--disable-renderer-backgrounding",
        "--window-size=1600,1000", "--window-position=40,40",
    ]
    if HEADLESS:
        chrome_args.append("--headless=new")
    subprocess.Popen(
        chrome_args,
        creationflags=flags, close_fds=True,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    deadline = time.time() + 30
    while time.time() < deadline:
        if _cdp_alive(port):
            return True
        time.sleep(0.4)
    raise RuntimeError(f"Chrome 调试端口 {port} 未就绪")


def _page_priority(page):
    """选标签页用：优先复用已有的 GSC 页面（查询页 > 检验表页 > 其它 GSC 页 > 登录/统一认证页）；
    其它网页或空白页记 0。只读 page.url，不导航、不触发页面加载。"""
    try:
        raw = page.url or ""
    except Exception:
        return 0
    u = raw.lower()
    if "gsc.html" in u:
        route = _gsc_route(raw)
        if route == QUERY_HASH:
            return 4
        if route == FORM_HASH:
            return 3
        return 2
    if "gsc.midea.com" in u or "signin.midea.com" in u:
        return 1
    return 0


def connect(pw, port=CDP_PORT, new_tab=False):
    """连接本机调试 Chrome。new_tab=True 时固定新建一个独立标签页并返回（并行批次 worker 使用），
    不会抢占主程序/其它 worker 正在使用的标签页；默认仍复用已有最合适的 GSC 标签页。"""
    started = ensure_chrome(port)
    deadline = time.time() + 15
    last = None
    while time.time() < deadline:
        b = None
        try:
            b = pw.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
            ctx = b.contexts[0]
            if new_tab:
                page = ctx.new_page()
                log(f"已连接调试端口 {port} 上的 Chrome" + ("（新启动）" if started else "")
                    + "（新建独立标签页）")
                return b, ctx, page
            pages = list(ctx.pages)
            if pages:
                # 多标签时优先复用已有 GSC 页，避免把别的网页顶掉、又新开一个 GSC 页；没有 GSC 页时沿用第一个标签页
                best = max(pages, key=_page_priority)
                page = best if _page_priority(best) > 0 else pages[0]
            else:
                page = ctx.new_page()
            extra = ""
            if len(pages) > 1:
                extra = f"，共 {len(pages)} 个标签页，复用: {(page.url or '')[:100]}"
            log(f"已连接调试端口 {port} 上的 Chrome" + ("（新启动）" if started else "") + extra)
            return b, ctx, page
        except Exception as e:
            last = e
            if b is not None:
                try:
                    b.close()
                except Exception:
                    pass
            time.sleep(0.5)
    raise RuntimeError(f"连接 {port} 失败: {last}")


def _gsc_route(url):
    """取 gsc.html 单页应用的 hash 路由（去掉 ? 后的参数），如 #/purchaseDistribution/deliveryOrderQuery。
    注意：检验表链接的查询串里带有 pageSource=DeliveryOrderQuery，不能拿整条 URL 做子串判断。"""
    if not url or "#" not in url:
        return ""
    return "#" + url.split("#", 1)[1].split("?", 1)[0]
