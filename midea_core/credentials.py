# -*- coding: utf-8 -*-
"""GSC 登录凭据读取（环境变量 / credentials.json，支持明文与 Windows DPAPI 加密）。"""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

from . import paths

CREDENTIALS_PATH = paths.CREDENTIALS_PATH
CREDENTIALS_DECRYPT_FAILED = False   # True = credentials.json 是其它电脑/用户 DPAPI 加密的，本机解不开

def _dpapi_protect(text):
    """用 Windows DPAPI（当前用户作用域）加密字符串，返回 Base64 文本；失败抛异常。"""
    import base64
    import ctypes
    from ctypes import wintypes

    class _Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    raw = text.encode("utf-8")
    buf = ctypes.create_string_buffer(raw, len(raw))
    blob_in = _Blob(len(raw), buf)
    blob_out = _Blob()
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    ok = crypt32.CryptProtectData(ctypes.byref(blob_in), None, None, None, None, 0,
                                  ctypes.byref(blob_out))
    if not ok:
        raise OSError(f"CryptProtectData 失败: winerror={ctypes.get_last_error()}")
    try:
        data = ctypes.string_at(blob_out.pbData, blob_out.cbData)
        return base64.b64encode(data).decode("ascii")
    finally:
        ctypes.windll.kernel32.LocalFree(blob_out.pbData)


def _dpapi_unprotect(b64_text):
    """解密 _dpapi_protect 生成的 Base64 文本；非本机/非当前用户或格式损坏返回空串。"""
    import base64
    import ctypes
    from ctypes import wintypes

    class _Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    try:
        raw = base64.b64decode(str(b64_text or "").encode("ascii"), validate=True)
        if not raw:
            return ""
        buf = ctypes.create_string_buffer(raw, len(raw))
        blob_in = _Blob(len(raw), buf)
        blob_out = _Blob()
        crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
        ok = crypt32.CryptUnprotectData(ctypes.byref(blob_in), None, None, None, None, 0,
                                        ctypes.byref(blob_out))
        if not ok:
            return ""
        try:
            return ctypes.string_at(blob_out.pbData, blob_out.cbData).decode("utf-8")
        finally:
            ctypes.windll.kernel32.LocalFree(blob_out.pbData)
    except (ValueError, OSError, AttributeError, ctypes.ArgumentError):
        return ""


def read_credentials(path=None):
    """只读读取凭据文件（不应用环境变量）。返回 dict：
    exists / username / password（加密时为本机解密后的明文，解不开为空串）/
    encrypted（文件使用 password_enc）/ decrypt_failed（加密密码本机无法解密）。"""
    p = Path(path) if path else CREDENTIALS_PATH
    exists = True
    try:
        doc = json.loads(p.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        doc = {}
        exists = False
    except (OSError, ValueError):
        doc = {}
    if not isinstance(doc, dict):
        doc = {}
    user = str(doc.get("username") or "").strip()
    pwd = str(doc.get("password") or "")
    encrypted = False
    decrypt_failed = False
    if not pwd and doc.get("password_enc"):
        encrypted = True
        pwd = _dpapi_unprotect(str(doc.get("password_enc") or ""))
        decrypt_failed = not pwd
    return {
        "exists": exists, "username": user, "password": pwd,
        "encrypted": encrypted, "decrypt_failed": decrypt_failed,
    }


def _restrict_credential_file(p):
    """尽量收紧凭据文件权限：Windows 用 icacls 去掉继承并只授权当前用户，其它系统 chmod 600。
    失败不影响保存结果（凭据安全主要依赖 DPAPI 加密或用户目录 ACL）。"""
    try:
        os.chmod(p, 0o600)
    except OSError:
        pass
    if os.name != "nt":
        return
    try:
        user = os.environ.get("USERNAME", "").strip()
        if not user:
            return
        domain = os.environ.get("USERDOMAIN", "").strip()
        who = f"{domain}\\{user}" if domain else user
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.run(
            ["icacls", str(p), "/inheritance:r", "/grant:r", f"{who}:F"],
            capture_output=True, timeout=8, check=False, creationflags=creationflags,
        )
    except (OSError, ValueError, subprocess.SubprocessError):
        pass


def save_credentials(username, password, path=None, encrypt=None):
    """保存账号密码到 credentials.json（先写临时文件再原子替换）。返回 (是否成功, 说明文字)。
    encrypt=None 时：原文件已存在则沿用原文件格式；原文件不存在时 Windows 默认 DPAPI 加密
    （仅当前用户本机可解），其它系统写明文；encrypt=True/False 可强制加密或明文。"""
    user = str(username or "").strip()
    pwd = str(password or "")
    if not user:
        return False, "平台用户名不能为空"
    if not pwd:
        return False, "平台密码不能为空"
    p = Path(path) if path else CREDENTIALS_PATH
    if encrypt is None:
        if p.exists():
            old = read_credentials(p)
            encrypt = bool(old.get("encrypted"))
        else:
            encrypt = (os.name == "nt")
    if encrypt:
        if os.name != "nt":
            return False, "当前系统不支持 Windows DPAPI 加密，无法按原加密格式保存"
        try:
            out = {"username": user, "password_enc": _dpapi_protect(pwd), "encrypted": "dpapi-user"}
        except (OSError, AttributeError, ValueError) as exc:
            return False, f"加密失败: {type(exc).__name__}: {exc}"
    else:
        out = {"username": user, "password": pwd}
    tmp = p.with_name(p.name + f".{os.getpid()}.tmp")
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        os.replace(tmp, p)
    except OSError as exc:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        return False, f"写入凭据文件失败: {type(exc).__name__}: {exc}"
    _restrict_credential_file(p)
    return True, f"已保存平台账号: {p}"


def reload_credentials():
    """重新读取账号密码并刷新本模块的 GSC_USER / GSC_PASS（编辑器保存账号后调用，使主程序立即生效）。"""
    global GSC_USER, GSC_PASS
    GSC_USER, GSC_PASS = _load_credentials()
    return GSC_USER, GSC_PASS


def _load_credentials():
    """读取登录账号密码：环境变量优先，其次同目录 credentials.json（明文 password 或 DPAPI 加密 password_enc）。"""
    global CREDENTIALS_DECRYPT_FAILED
    CREDENTIALS_DECRYPT_FAILED = False
    user = os.environ.get("MIDEA_GSC_USER", "").strip()
    pwd = os.environ.get("MIDEA_GSC_PASS", "")
    if user and pwd:
        return user, pwd
    info = read_credentials()
    user = user or info["username"]
    if not pwd:
        pwd = info["password"]
        CREDENTIALS_DECRYPT_FAILED = bool(info["decrypt_failed"])
    return user, pwd


def credentials_help_text():
    """账号配置不可用时的中文说明（普通用户也能照做）；配置正常时返回空串。"""
    if CREDENTIALS_DECRYPT_FAILED:
        return ("credentials.json 里的密码是用其它电脑/其它 Windows 用户加密的（DPAPI），本机无法解密。\n"
                "请把 credentials.json 改回明文：{\"username\": \"账号\", \"password\": \"密码\"}；"
                "或在本机执行 midea_inspection.exe --encrypt-credentials 重新加密；"
                "也可设置环境变量 MIDEA_GSC_USER / MIDEA_GSC_PASS。")
    if not GSC_USER or not GSC_PASS:
        return ("未找到登录账号密码：请确认同目录有 credentials.json（{\"username\": \"账号\", \"password\": \"密码\"}），"
                "或设置环境变量 MIDEA_GSC_USER / MIDEA_GSC_PASS；若 Chrome 里已经登录过 GSC，可忽略此项。")
    return ""


def encrypt_credentials_file(path=None):
    """把明文 credentials.json 的 password 就地升级为 Windows DPAPI 加密的 password_enc（仅当前用户可解）。
    已是加密格式时不做改动、直接返回成功。返回 (是否成功, 说明文字)。"""
    p = Path(path) if path else CREDENTIALS_PATH
    try:
        doc = json.loads(p.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return False, f"未找到凭据文件: {p}"
    except (OSError, ValueError) as exc:
        return False, f"读取凭据文件失败: {type(exc).__name__}: {exc}"
    if not isinstance(doc, dict):
        return False, "凭据文件内容不是 JSON 对象"
    user = str(doc.get("username") or "").strip()
    pwd = str(doc.get("password") or "")
    if not pwd and doc.get("password_enc"):
        return True, f"凭据文件已是加密格式，无需改动: {p}"
    if not user or not pwd:
        return False, "凭据文件缺少 username 或 password，无法加密"
    try:
        enc = _dpapi_protect(pwd)
    except (OSError, AttributeError, ValueError) as exc:
        return False, f"加密失败（仅支持 Windows）: {type(exc).__name__}: {exc}"
    out = {"username": user, "password_enc": enc, "encrypted": "dpapi-user"}
    tmp = p.with_name(p.name + f".{os.getpid()}.tmp")
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        os.replace(tmp, p)
    except OSError as exc:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        return False, f"写入凭据文件失败: {type(exc).__name__}: {exc}"
    _restrict_credential_file(p)
    return True, f"已加密写入: {p}（DPAPI 当前用户；仅本机同一 Windows 用户可解密）"



GSC_USER, GSC_PASS = _load_credentials()
