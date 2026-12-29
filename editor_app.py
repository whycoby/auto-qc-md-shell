# -*- coding: utf-8 -*-
"""规格编辑器主界面模块：SpecEditorApp、嵌入主程序入口 open_embedded 与命令行入口 main。
从原单文件 spec_editor.py 拆分而来；对外仍由 spec_editor.py 统一导出。"""
import editor_core as _core
import sys
from pathlib import Path
import tkinter.messagebox as messagebox
import tkinter as tk
import tkinter.ttk as ttk
from editor_core import (
    ConfigError, _apply_window_icon, apply_tk_dpi_scaling,
    default_config_path, dpi_scale_factor, enable_dpi_awareness,
    load_ui_state, read_config_file,
)
from editor_app_ui import _UiMixin
from editor_app_left import _LeftMixin
from editor_app_materials import _MaterialsMixin
from editor_app_rows import _RowsMixin
from editor_app_io import _IoMixin


class SpecEditorApp(_UiMixin, _LeftMixin, _MaterialsMixin, _RowsMixin, _IoMixin):
    def __init__(self, root, path, embedded=False, on_closed=None):
        self.root = root
        self.path = Path(path)
        self.embedded = bool(embedded)      # True=从主程序启动界面以子窗口方式嵌入打开
        self._on_closed_cb = on_closed      # 嵌入模式关闭子窗口后的回调（主程序刷新启动界面）
        self._prev_ttk_theme = None         # 嵌入前主窗口的 ttk 主题，关闭时恢复
        self._mw_bind_id = None             # bind_all 鼠标滚轮绑定
        self.data = None
        self.dirty = False
        self._syncing = False
        self.current_set = None
        self.current_org = None
        self.current_mat = None
        self.last_mat_by_set = {}
        self._hovered_org = None
        self._edit = None
        self._org_cards = {}
        self._set_cards = {}
        self._hovered_set = None
        self._group_meta = {}
        self._shown_codes = []
        self._open_job = None
        self._last_open_org = ""
        self._undo_stack = []             # 快照式撤销栈（单元格/行增删改/粘贴/物料/组织/脚本集）
        self._redo_stack = []             # 快照式重做栈
        self.ui_state = load_ui_state()   # 本机界面偏好（窗口几何）
        self._body_hsb_shown = None
        self._body_min_w = 1538
        self.items_panel = None
        self._stats_cache = {}            # 脚本集 -> (物料数, 行数)，编辑/重载时失效
        self._filter_job = None           # 搜索去抖定时器
        self._prev_all_mw = None          # 打开编辑器前 Tk "all" 标签上已有的 <MouseWheel> 绑定
        self._archive_keys_cache = None   # 存档标识缓存 ((路径, mtime_ns, size) -> {(org,item)})

        # 构建期间先隐藏窗口：等全部控件建好、_center_window() 定好尺寸后再显示，
        # 避免打开时看到窗体被内容撑着一路变大变小。
        try:
            self.root.withdraw()
        except Exception:
            pass

        # 先读配置（校验失败直接抛错，不再白建上百个控件），再构建界面。
        # DPI 适配：先把 Tk 缩放调好再建样式/控件（字体按“点”定义，须在控件创建前缩放才生效），
        # 再用同一倍率（self.ui_scale）换算布局里写死的像素尺寸（栏宽 / 列宽 / 行高 / 最小窗口）。
        self.data = read_config_file(self.path)
        apply_tk_dpi_scaling(self.root)
        self.ui_scale = dpi_scale_factor(self.root)
        self._build_style()
        self._build_ui()

        self._after_load()
        self._update_header_meta()
        self.set_status("就绪：选择左侧组织与中间物料，双击物料或右侧单元格修改；最右栏只读显示平台计量校验项目与顺序，点击平台行可定位同号行规格。", "info")

        root.protocol("WM_DELETE_WINDOW", self._on_close)
        root.bind("<Control-s>", lambda e: self._on_save())
        root.bind("<Control-S>", lambda e: self._on_save())
        root.bind("<Control-z>", lambda e: self._undo_delete())
        root.bind("<Control-Z>", lambda e: self._undo_delete())
        root.bind("<Control-y>", lambda e: self._redo())
        root.bind("<Control-Y>", lambda e: self._redo())
        root.bind("<Control-Shift-Z>", lambda e: self._redo())
        root.bind("<Control-Shift-z>", lambda e: self._redo())
        root.bind("<F5>", lambda e: self._on_reload())
        root.bind("<Shift-MouseWheel>", self._on_body_shift_wheel)
        try:
            self._prev_all_mw = root.bind_all("<MouseWheel>")
        except Exception:
            self._prev_all_mw = None
        self._mw_bind_id = root.bind_all("<MouseWheel>", self._on_mousewheel, add="+")

        self._center_window()

    UNDO_LIMIT = 30


# ---------------------------------------------------------------- 入口

def open_embedded(parent, path, on_closed=None):
    """在主程序的同一 Tk 进程内以子窗口方式打开规格编辑器（启动界面右上角「编辑规格表」调用）。
    parent 为主程序 Tk 根；返回 (toplevel, app)。关闭子窗口时只销毁该子窗口并回调 on_closed，
    主程序根窗口保持存在，可在回调/关闭后刷新规格表数据继续使用。"""
    top = tk.Toplevel(parent)
    top.withdraw()
    _apply_window_icon(top)
    _core.install_toplevel_icon_hook()
    try:
        prev_theme = ttk.Style(top).theme_use()
    except Exception:
        prev_theme = None
    try:
        app = SpecEditorApp(top, path, embedded=True, on_closed=on_closed)
        return top, app
    except Exception:
        try:
            top.unbind_all("<MouseWheel>")
        except Exception:
            pass
        if prev_theme:
            try:
                ttk.Style(parent).theme_use(prev_theme)
            except Exception:
                pass
        try:
            top.destroy()
        except Exception:
            pass
        raise


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    path = None
    if argv and not argv[0].startswith("-"):
        path = Path(argv[0]).expanduser().resolve()
    if path is None:
        path = default_config_path()
    enable_dpi_awareness()
    root = tk.Tk()
    root.withdraw()
    apply_tk_dpi_scaling(root)
    _apply_window_icon(root)
    _core.install_toplevel_icon_hook()
    try:
        SpecEditorApp(root, path)
    except ConfigError as exc:
        lines = []
        for s, code, msg in exc.errors[:8]:
            where = " / ".join(x for x in (f"脚本集「{s}」" if s else "", f"物料 {code}" if code else "") if x)
            lines.append("· " + (where + "：" if where else "") + msg)
        messagebox.showerror(
            "无法打开配置文件",
            f"配置校验未通过：\n{path}\n\n" + "\n".join(lines) +
            (f"\n…其余 {len(exc.errors) - 8} 处" if len(exc.errors) > 8 else ""),
            parent=root,
        )
        root.destroy()
        return 1
    except Exception as exc:
        messagebox.showerror(
            "无法打开配置文件",
            f"读取失败：\n{path}\n\n{type(exc).__name__}: {exc}",
            parent=root,
        )
        root.destroy()
        return 1
    root.deiconify()
    try:
        root.lift()
        root.focus_force()
    except Exception:
        pass
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
