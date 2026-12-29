# -*- coding: utf-8 -*-
"""统一剪贴板支持：Entry/Combobox/Text 复制粘贴剪切全选 + 右键菜单 + Treeview 行复制/自定义粘贴。
主程序启动界面与规格编辑器共用；敏感字段复制后定时清空剪贴板。"""
from __future__ import annotations

SECRET_CLEAR_MS = 30000

_KIND_BY_CLASS = {
    "Entry": "entry",
    "TEntry": "entry",
    "TCombobox": "entry",
    "Text": "text",
    "Treeview": "tree",
}
_CTRL_KEYS = {
    "c": "copy", "C": "copy",
    "v": "paste", "V": "paste",
    "x": "cut", "X": "cut",
    "a": "select_all", "A": "select_all",
}


def single_line_paste(text):
    """单行输入框粘贴文本规范化：换行/回车替换为空格，去掉 NUL。"""
    s = str(text or "").replace("\x00", "")
    return s.replace("\r\n", " ").replace("\r", " ").replace("\n", " ")


def widget_kind(widget):
    """返回控件类型 entry/text/tree；其它返回空串。"""
    try:
        cls = str(widget.winfo_class())
    except Exception:
        return ""
    return _KIND_BY_CLASS.get(cls, "")


def _root_of(widget):
    try:
        return widget._root()
    except Exception:
        return None


def _handlers_for(widget):
    root = _root_of(widget)
    if root is None:
        return {}
    return getattr(root, "_midea_clip_handlers", None) or {}


def clipboard_get(widget_or_root):
    """读取文本剪贴板；空或非文本返回空串。"""
    try:
        root = widget_or_root._root() if hasattr(widget_or_root, "_root") else widget_or_root
        return str(root.clipboard_get() or "")
    except Exception:
        return ""


def clipboard_set(widget_or_root, text, *, secret=False, delay_ms=SECRET_CLEAR_MS):
    """写入文本剪贴板；secret=True 时定时清空（若期间未被其它内容覆盖）。"""
    root = widget_or_root._root() if hasattr(widget_or_root, "_root") else widget_or_root
    text = str(text if text is not None else "")
    try:
        root.clipboard_clear()
        if text:
            root.clipboard_append(text)
    except Exception:
        return False
    if secret and text:
        mark_secret_clipboard(root, text, delay_ms=delay_ms)
    else:
        try:
            if getattr(root, "_midea_secret_clip", None) is not None:
                root._midea_secret_clip = None
                aid = getattr(root, "_midea_secret_after", None)
                if aid:
                    try:
                        root.after_cancel(aid)
                    except Exception:
                        pass
                root._midea_secret_after = None
        except Exception:
            pass
    return True


def mark_secret_clipboard(root, text, delay_ms=SECRET_CLEAR_MS):
    """标记剪贴板里的敏感内容：delay_ms 后若剪贴板仍是该内容则清空。"""
    if root is None or not text:
        return
    try:
        root = root._root() if hasattr(root, "_root") else root
        old = getattr(root, "_midea_secret_after", None)
        if old:
            try:
                root.after_cancel(old)
            except Exception:
                pass
        root._midea_secret_clip = str(text)

        def _clear_later():
            try:
                root._midea_secret_after = None
                secret = getattr(root, "_midea_secret_clip", None)
                cur = clipboard_get(root)
                if secret is not None and cur.replace("\r\n", "\n") == str(secret).replace("\r\n", "\n"):
                    try:
                        root.clipboard_clear()
                        root.update_idletasks()
                    except Exception:
                        pass
                root._midea_secret_clip = None
            except Exception:
                pass

        root._midea_secret_after = root.after(max(200, int(delay_ms)), _clear_later)
    except Exception:
        pass


def clear_secret_clipboard(root):
    """立即清空敏感剪贴板（关闭/隐藏账号密码时调用）。"""
    if root is None:
        return
    try:
        root = root._root() if hasattr(root, "_root") else root
        aid = getattr(root, "_midea_secret_after", None)
        if aid:
            try:
                root.after_cancel(aid)
            except Exception:
                pass
            root._midea_secret_after = None
        secret = getattr(root, "_midea_secret_clip", None)
        if secret is not None and clipboard_get(root).replace("\r\n", "\n") == str(secret).replace("\r\n", "\n"):
            try:
                root.clipboard_clear()
            except Exception:
                pass
        root._midea_secret_clip = None
    except Exception:
        pass


def _entry_state(widget):
    try:
        return str(widget.cget("state") or "normal")
    except Exception:
        return "normal"


def _entry_selected_text(widget):
    try:
        if widget.selection_present():
            return str(widget.selection_get() or "")
    except Exception:
        pass
    return ""


def _entry_copy(widget, *, secret=False):
    text = _entry_selected_text(widget)
    if not text:
        try:
            text = str(widget.get() or "")
        except Exception:
            text = ""
    if text:
        clipboard_set(widget, text, secret=secret)
    return "break"


def _entry_paste(widget, handlers):
    state = _entry_state(widget)
    if state in ("disabled", "readonly"):
        return "break"
    text = single_line_paste(clipboard_get(widget))
    if not text:
        return "break"
    try:
        if widget.selection_present():
            widget.delete("sel.first", "sel.last")
        widget.insert("insert", text)
        try:
            widget.icursor("end")
        except Exception:
            pass
        widget.focus_set()
    except Exception:
        pass
    return "break"


def _entry_cut(widget, *, secret=False):
    state = _entry_state(widget)
    if state in ("disabled", "readonly"):
        return "break"
    selected = _entry_selected_text(widget)
    text = selected
    if not text:
        try:
            text = str(widget.get() or "")
        except Exception:
            text = ""
    if not text:
        return "break"
    clipboard_set(widget, text, secret=secret)
    try:
        if selected and widget.selection_present():
            widget.delete("sel.first", "sel.last")
        else:
            widget.delete(0, "end")
    except Exception:
        pass
    return "break"


def _text_copy(widget, *, secret=False):
    try:
        text = str(widget.get("sel.first", "sel.last") or "")
    except Exception:
        text = ""
    if text:
        clipboard_set(widget, text, secret=secret)
    return "break"


def _text_paste(widget):
    try:
        if str(widget.cget("state")) == "disabled":
            return "break"
    except Exception:
        pass
    text = clipboard_get(widget).replace("\x00", "")
    if not text:
        return "break"
    try:
        if widget.tag_ranges("sel"):
            widget.delete("sel.first", "sel.last")
        widget.insert("insert", text)
        widget.see("insert")
    except Exception:
        pass
    return "break"


def _text_cut(widget, *, secret=False):
    try:
        if str(widget.cget("state")) == "disabled":
            return "break"
        if widget.tag_ranges("sel"):
            text = str(widget.get("sel.first", "sel.last") or "")
            if text:
                clipboard_set(widget, text, secret=secret)
                widget.delete("sel.first", "sel.last")
    except Exception:
        pass
    return "break"


def _tree_copy(widget):
    try:
        rows = widget.selection() or ()
    except Exception:
        rows = ()
    lines = []
    for iid in rows:
        try:
            vals = widget.item(iid, "values") or ()
        except Exception:
            vals = ()
        lines.append("\t".join("" if v is None else str(v) for v in vals))
    text = "\n".join(lines)
    if text:
        clipboard_set(widget, text)
    return "break"


def _select_all(widget, kind):
    if kind == "entry":
        try:
            widget.selection_range(0, "end")
            widget.icursor("end")
        except Exception:
            pass
    elif kind == "text":
        try:
            widget.tag_remove("sel", "1.0", "end")
            widget.tag_add("sel", "1.0", "end-1c")
            widget.mark_set("insert", "1.0")
            widget.see("insert")
        except Exception:
            pass
    elif kind == "tree":
        try:
            widget.selection_set(widget.get_children(""))
        except Exception:
            pass


def _dispatch(event, action):
    widget = event.widget
    kind = widget_kind(widget)
    if not kind:
        return None
    handlers = _handlers_for(widget)
    secret_fn = handlers.get("secret_predicate")
    try:
        is_secret = bool(getattr(widget, "_midea_secret", False))
        if not is_secret and callable(secret_fn):
            is_secret = bool(secret_fn(widget))
    except Exception:
        is_secret = bool(getattr(widget, "_midea_secret", False))
    if action == "copy":
        cb = handlers.get("on_copy")
        if callable(cb):
            try:
                if cb(widget):
                    return "break"
            except Exception:
                pass
        if kind == "entry":
            return _entry_copy(widget, secret=is_secret)
        if kind == "text":
            return _text_copy(widget, secret=is_secret)
        if kind == "tree":
            return _tree_copy(widget)
    elif action == "paste":
        cb = handlers.get("on_paste")
        if callable(cb):
            try:
                if cb(widget, clipboard_get(widget)):
                    return "break"
            except Exception:
                pass
        if kind == "entry":
            return _entry_paste(widget, handlers)
        if kind == "text":
            return _text_paste(widget)
        return "break"
    elif action == "cut":
        cb = handlers.get("on_cut")
        if callable(cb):
            try:
                if cb(widget):
                    return "break"
            except Exception:
                pass
        if kind == "entry":
            return _entry_cut(widget, secret=is_secret)
        if kind == "text":
            return _text_cut(widget, secret=is_secret)
        return "break"
    elif action == "select_all":
        _select_all(widget, kind)
        return "break"
    return None


def _show_context_menu(event):
    widget = event.widget
    kind = widget_kind(widget)
    if not kind:
        return None
    handlers = _handlers_for(widget)
    try:
        import tkinter as tk
        menu = tk.Menu(widget, tearoff=0)
        if kind == "tree":
            iid = ""
            try:
                iid = widget.identify_row(event.y) or ""
            except Exception:
                iid = ""
            if iid:
                try:
                    widget.selection_set(iid)
                except Exception:
                    pass
            has_sel = bool(widget.selection())
            menu.add_command(label="复制选中行", command=lambda: _dispatch(event, "copy"),
                             state="normal" if has_sel else "disabled")
            insert_cb = handlers.get("on_insert_before")
            if callable(insert_cb):
                menu.add_command(label="在此行前插入行",
                                 command=lambda: insert_cb(widget, iid),
                                 state="normal" if iid else "disabled")
            if callable(handlers.get("on_paste")):
                menu.add_command(label="粘贴为行", command=lambda: _dispatch(event, "paste"))
            menu.add_command(label="全选", command=lambda: _dispatch(event, "select_all"))
        else:
            state = _entry_state(widget) if kind == "entry" else str(widget.cget("state"))
            can_edit = state not in ("disabled", "readonly")
            has_content = False
            try:
                if kind == "entry":
                    has_content = bool(widget.get())
                else:
                    has_content = bool(widget.get("1.0", "end-1c"))
            except Exception:
                pass
            menu.add_command(label="复制", command=lambda: _dispatch(event, "copy"))
            if kind == "entry":
                menu.add_command(label="剪切", command=lambda: _dispatch(event, "cut"),
                                 state="normal" if can_edit and has_content else "disabled")
            else:
                menu.add_command(label="剪切", command=lambda: _dispatch(event, "cut"),
                                 state="normal" if can_edit else "disabled")
            menu.add_command(label="粘贴", command=lambda: _dispatch(event, "paste"),
                             state="normal" if can_edit else "disabled")
            menu.add_separator()
            menu.add_command(label="全选", command=lambda: _dispatch(event, "select_all"))
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            try:
                menu.grab_release()
            except Exception:
                pass
        return "break"
    except Exception:
        return None


def install_clipboard_support(root, *, on_copy=None, on_paste=None, on_cut=None,
                              on_insert_before=None, secret_predicate=None, delay_ms=SECRET_CLEAR_MS):
    """给当前 Tk 解释器安装统一剪贴板/右键菜单绑定（同一解释器只绑定一次，可重复更新回调）。
    on_paste(widget, text) 返回 True 表示已处理（例如行规格表粘贴为行）。"""
    if root is None:
        return
    try:
        root = root._root()
        old = getattr(root, "_midea_clip_handlers", None) or {}
        handlers = {
            "on_copy": on_copy,
            "on_paste": on_paste,
            "on_cut": on_cut,
            "on_insert_before": on_insert_before,
            "secret_predicate": secret_predicate,
            "delay_ms": delay_ms,
        }
        if old.get("delay_ms"):
            handlers["delay_ms"] = delay_ms or old.get("delay_ms")
        root._midea_clip_handlers = handlers
        if getattr(root, "_midea_clip_bound", False):
            return
        root._midea_clip_bound = True

        def _key_handler(action):
            def _fn(event):
                return _dispatch(event, action)
            return _fn

        def _menu_handler(event):
            return _show_context_menu(event)

        for cls in _KIND_BY_CLASS:
            for ch, action in _CTRL_KEYS.items():
                try:
                    root.bind_class(cls, f"<Control-{ch}>", _key_handler(action))
                except Exception:
                    pass
            try:
                root.bind_class(cls, "<Button-3>", _menu_handler)
            except Exception:
                pass
    except Exception:
        pass