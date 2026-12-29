# -*- coding: utf-8 -*-
"""规格编辑器右栏模块：ItemsPanel（平台计量校验项目只读面板、自动/手动拉取、并行批次与存档刷新）。
从原单文件 spec_editor.py 拆分而来；对外仍由 spec_editor.py 统一导出。"""
import editor_core as _core
import json, math, os, re, shutil, tempfile, time
from collections import Counter
from pathlib import Path
import tkinter as tk
import tkinter.filedialog as filedialog
import tkinter.font as tkfont
import tkinter.messagebox as messagebox
import tkinter.ttk as ttk
from editor_core import (
    AMBER, BLUE, CARD, CARD_ALT,
    DANGER, DEEP_BLUE, GREEN, HINT,
    INK, ITEMS_CACHE_TTL_DAYS, LINE, MODE_LABELS,
    MUTED, SOFT_BG, TEXT2, _wrapped_label,
    export_platform_items_batch_xlsx, export_platform_items_xlsx, items_archive_entries, items_archive_load,
    items_archive_path_for, items_archive_save_many, items_archive_stale_keys, platform_cache_status,
    platform_item_range_full, platform_item_range_text, rows_from_platform_items,
)
from editor_batch import (
    BackgroundJob, ITEMS_PARALLEL_DEFAULT, ITEMS_PARALLEL_MAX, ITEMS_PARALLEL_MIN,
    _clamp_parallel_tabs, _read_new_result_lines, executable_orgs_for_set, fetch_platform_items_with_fallback,
    run_batch_pull_workers, split_batch_tasks,
)
from editor_dialogs import (
    _ghost_btn, _wrap_text_px,
)
from editor_items_panel_ui import _ItemsUiMixin
from editor_items_panel_fetch import _ItemsFetchMixin
from editor_items_panel_batch import _ItemsBatchMixin
from editor_items_panel_tools import _ItemsToolsMixin


class ItemsPanel(_ItemsUiMixin, _ItemsFetchMixin, _ItemsBatchMixin, _ItemsToolsMixin):
    """最右栏「平台计量校验项目」独立面板（只读参考）。
    负责：拉取组织下拉、自动/手动拉取（优先读本地存档 platform_items.json，未命中才联网）、
    后台任务与取消、错误与存档状态展示、平台行详情（只读可滚动文本）、点击定位左侧行规格。
    通过 self.app 访问主界面（当前物料/脚本集、状态栏、行规格刷新）。"""

    def __init__(self, app, card):
        self.app = app
        self.root = app.root
        self.fam = app.fam
        self.cache = {}            # (org, item) -> 成功 payload
        self.last_err = {}         # (org, item) -> 最近一次失败原因（不清除旧成功结果）
        self.from_src = {}         # (org, item) -> "db"（读自本地存档）/ "platform"（本次新拉取）
        self.archive_err = {}      # (org, item) -> 最近一次写本地存档失败的原因
        self.manual_only = set()   # 新增时选择「手动新增」的 (org, item)：不自动拉取，只能点刷新
        self.cancelled = set()     # 最近一次拉取被用户取消的 (org, item)
        self.org = ""              # 当前拉取组织（面板顶部下拉）
        self.orgs = []             # 当前脚本集可执行组织 [(code, name)]
        self.ctx = None            # 上一次 (set, org)，用于判断是否跟随左栏组织切换
        self.busy = False
        self.fetch_key = None
        self.fetch_draft = ""      # 非空=本次拉取结果用于给该脚本集的物料生成草稿（值为脚本集名）
        self.pending = None        # 排队中的最新请求 (key, force, draft)
        self.job = None            # 当前 BackgroundJob
        self.after_id = None       # 去抖自动拉取定时器
        self.batch_queue = []      # 批量拉取剩余任务 [(org, item)]
        self.batch_stats = None    # 批量拉取统计 dict(total/done/ok/failed/cancelled/tabs)
        self.batch_mode = ""       # 批量模式："unarchived"=拉取未存档物料；"stale"=刷新过期/旧版存档
        self.batch_tasks = []      # 本次批量任务 [{"key","org","item","org_chain"}]
        self.batch_processed = set()  # 已收到结果的 key
        self.batch_worker_files = []  # 各并行通道结果文件与读取偏移
        self.batch_poll_id = None     # Tk after 轮询增量结果的定时器 id
        self.batch_workdir = ""       # 本次批量临时目录
        self._batch_worker_specs = []
        self.batch_cancel_requested = False
        self.batch_done_detail = ""
        self.parallel_tabs = ITEMS_PARALLEL_DEFAULT   # 不记忆：每次打开编辑器默认 1
        self.data = {}             # iid -> 平台行 dict
        self.shown_key = None
        self.auto_fetch = False   # 不记忆：每次打开编辑器默认不自动拉取（需要时手动勾选或点「刷新」）
        self._detail_raw = ""
        self._status_full = ""         # 状态行完整文本（超过 2 行时状态行省略，点击可看全文）
        self._status_truncated = False
        self._status_rendering = False
        self._empty_full = ""          # 列表区空态完整文本（超过列表高度时省略，点击可看全文）
        self._empty_truncated = False
        self._empty_showing = False   # 空态提示是否应显示（成功后隐藏，布局变化不会重新盖回）
        self._empty_wrap_base = 276
        self._detail_font_obj = None     # 详情区字体对象（缓存，避免每次刷新新建 tkfont.Font）
        self._build(card)

    def render(self, empty_text=None, status_text=None):
        app = self.app
        tree = self.tree
        prev_sel = tree.selection()[0] if tree.selection() else None
        key = self.key()
        self.shown_key = key
        payload = self.lookup(key) if key else None
        err = self.last_err.get(key, "") if key else ""
        if not key:
            for iid in tree.get_children():
                tree.delete(iid)
            self.data = {}
            self._show_empty(empty_text or "请先在左侧选择物料")
            self._set_status(status_text or "未拉取", MUTED)
            self.update_detail(None)
            return
        if payload is None:
            for iid in tree.get_children():
                tree.delete(iid)
            self.data = {}
            if self.busy and self.fetch_key == key:
                cancelling = bool(self.job and self.job.cancel_event.is_set())
                chain = self.org_search_chain(key[0])
                hint = (f"\n（{chain[0]} 未找到时自动查 {'、'.join(chain[1:])}）"
                        if len(chain) > 1 else "")
                self._show_empty("正在拉取平台计量项目…\n（打开该物料检验表并读取，只读）" + hint)
                self._set_status("正在取消…" if cancelling else "拉取中…", AMBER)
            elif self.pending and self.pending[0] == key:
                self._show_empty("排队中：等待上一个物料拉取完成…")
                self._set_status("排队中…", AMBER)
            elif key in self.cancelled:
                self._show_empty(empty_text or "已取消拉取\n需要时点右上角「刷新」重试")
                self._set_status(status_text or "已取消拉取", MUTED)
            elif err:
                self._show_empty(f"拉取失败\n{err}\n\n点右上角「刷新」重试")
                self._set_status("拉取失败：" + err, DANGER)
            elif key in self.manual_only:
                self._show_empty(empty_text or "手动新增 · 未从平台拉取\n需要参考时点右上角「刷新」")
                self._set_status(status_text or "未拉取（手动新增）", MUTED)
            elif not self.auto_fetch:
                self._show_empty(empty_text or "自动拉取已关闭 · 未从平台拉取\n需要参考时点右上角「刷新」")
                self._set_status(status_text or "未拉取（自动拉取已关闭）", MUTED)
            else:
                self._show_empty(empty_text or "未拉取\n选中物料后自动从平台拉取")
                self._set_status(status_text or "未拉取", MUTED)
            self.update_detail(None)
            return
        items = payload.get("items") or []
        rows = app._current_rows() if app.current_mat_obj() is not None else []
        have = {r.get("row") for r in rows if isinstance(r, dict)}
        # 差分更新：按 iid 更新已有行、删除多余行、插入新行（避免每次整表删除重建导致闪烁）
        want = []
        new_data = {}
        for it in items:
            iid = str(it.get("row"))
            paired = it.get("row") in have
            new_data[iid] = it
            want.append((iid, (
                it.get("row"), it.get("name") or "—", it.get("category") or "—",
                platform_item_range_text(it), "已配" if paired else "未配",
            ), ("paired" if paired else "missing",)))
        want_ids = {w[0] for w in want}
        for iid in list(tree.get_children()):
            if iid not in want_ids:
                tree.delete(iid)
        for idx, (iid, vals, tags) in enumerate(want):
            if tree.exists(iid):
                old_vals = tuple(str(x) for x in (tree.item(iid, "values") or ()))
                if old_vals != tuple(str(x) for x in vals) or tuple(tree.item(iid, "tags") or ()) != tags:
                    tree.item(iid, values=vals, tags=tags)
                if tree.index(iid) != idx:
                    tree.move(iid, "", idx)
            else:
                tree.insert("", idx, iid=iid, values=vals, tags=tags)
        self.data = new_data
        ts = str(payload.get("fetched_at") or "").strip()
        cnt = int(payload.get("count") if payload.get("count") is not None else len(items))
        other = int(payload.get("otherCount") or 0)
        src = self.from_src.get(key, "")
        found_org = str(payload.get("org") or "").strip()
        req_org = str(payload.get("requested_org") or key[0] or "").strip()
        origin_note = f" · 来源组织 {found_org}" if found_org and req_org and found_org != req_org else ""
        if src == "db":
            meta = f"本地存档 {ts or '日期未知'} · 计量 {cnt} 项 / 共 {cnt + other} 项{origin_note}"
        else:
            meta = f"已拉取 {ts} · 计量 {cnt} 项 / 共 {cnt + other} 项{origin_note}"
        db_err = self.archive_err.get(key, "")
        chk = _core.row_count_check(rows, payload)
        self.row_check_result = chk
        mismatch_note = chk["text"] if chk.get("status") == "mismatch" else ""
        if mismatch_note:
            meta += " · " + mismatch_note
        rchk = _core.range_check_rows(rows, items)
        self.range_check_result = rchk
        range_note = ""
        if not rchk["ok"]:
            range_note = f"⚠ 数值范围核对：{len(rchk['issues'])} 行可能超出平台范围（{rchk['issues'][0]}）"
            meta += " · " + range_note
        if self.busy and self.fetch_key == key:
            cancelling = bool(self.job and self.job.cancel_event.is_set())
            self._set_status(meta + (" · 正在取消…" if cancelling else " · 刷新中…"), AMBER)
        elif self.pending and self.pending[0] == key:
            self._set_status(meta + " · 等待刷新…", AMBER)
        elif err:
            self._set_status(f"刷新失败，显示上次结果（{ts or '存档日期未知'}）：{err}", DANGER)
        else:
            color = AMBER if (mismatch_note or range_note) else (BLUE if src == "db" else GREEN)
            text = meta
            cache_info = platform_cache_status(payload)
            if cache_info.get("note"):
                text += " · " + cache_info["note"]
                color = AMBER
            if db_err:
                text += f" · 存档写入失败：{db_err}"
                color = AMBER
            self._set_status(text, color)
        if items:
            self._hide_empty()
            target = prev_sel if prev_sel in self.data else str(items[0].get("row"))
            tree.selection_set(target)
            tree.focus(target)
            tree.see(target)
            self.update_detail(self.data.get(target))
        else:
            note = payload.get("note") or "该物料平台无计量检验行（仅计数/外观项目）"
            self._show_empty(note)
            self.update_detail(None)
        try:
            app._refresh_row_range_tags()
        except Exception:
            pass

    def refresh_marks(self):
        """行规格增删改后，只刷新参考栏「行规格」列的 已配/未配 状态（不重新拉取平台数据）。"""
        app = self.app
        key = self.key()
        if not key or key != self.shown_key:
            return
        rows = app._current_rows() if app.current_mat_obj() is not None else []
        have = {r.get("row") for r in rows if isinstance(r, dict)}
        for iid, it in list(self.data.items()):
            if not self.tree.exists(iid):
                continue
            vals = list(self.tree.item(iid, "values"))
            if len(vals) >= 5:
                paired = it.get("row") in have
                vals[4] = "已配" if paired else "未配"
                self.tree.item(iid, values=vals, tags=("paired" if paired else "missing",))

    def _on_click(self, event):
        region = self.tree.identify_region(event.x, event.y)
        if region not in ("cell", "tree"):
            return
        self.pick_row()

    def _on_key(self, event):
        if event.keysym in ("Up", "Down", "Prior", "Next", "Home", "End", "Return", "space"):
            self.pick_row()

    def pick_row(self):
        app = self.app
        sel = self.tree.selection()
        if not sel:
            return
        it = self.data.get(sel[0])
        if not it:
            return
        self.update_detail(it)
        n = it.get("row")
        name = it.get("name") or f"第 {n} 行"
        if not app._finish_pending_edit():
            return
        rows = app._current_rows() if app.current_mat_obj() is not None else []
        idx = next((i for i, r in enumerate(rows) if isinstance(r, dict) and r.get("row") == n), None)
        if idx is None:
            app.set_status(
                f"平台第 {n} 行「{name}」在行规格中尚未配置（行号 {n} 无对应行）；仅提示，未修改数据。", "warn")
            return
        row_tree = getattr(app, "row_tree", None)
        if row_tree is None or not row_tree.exists(str(idx)):
            app.set_status(
                f"平台第 {n} 行「{name}」在左侧行规格中暂未就绪（可能正在编辑）；请先结束当前编辑后重试。", "warn")
            return
        try:
            row_tree.selection_set(str(idx))
            row_tree.focus(str(idx))
            row_tree.see(str(idx))
        except Exception as exc:
            app.set_status(f"定位行规格第 {n} 行失败：{type(exc).__name__}: {exc}", "warn")
            return
        app.set_status(f"已定位到行规格第 {n} 行（平台项目：{name}）；仅定位，未修改数据。", "info")

    def select_platform_row(self, row_no):
        """行规格选中变化时反向对应：在最右栏选中并滚动到同号平台行（已选中则跳过）。"""
        iid = str(row_no)
        try:
            tree = self.tree
            if not tree.exists(iid):
                return False
            if tuple(tree.selection()) == (iid,):
                return True
            tree.selection_set(iid)
            tree.focus(iid)
            tree.see(iid)
            it = self.data.get(iid)
            if it is not None:
                self.update_detail(it)
            app = getattr(self, "app", None)
            if app is not None and hasattr(app, "set_status"):
                app.set_status(
                    f"已对应定位平台计量项目第 {row_no} 行（行规格第 {row_no} 行）；仅定位，未修改数据。",
                    "info",
                )
            return True
        except Exception:
            return False

    def clear_state(self):
        """重新加载配置时清空右栏全部内存状态（缓存、错误、手动新增标记、待处理请求等）。"""
        # 先把去抖队列里的存档写入落盘，再清空内存
        try:
            self._flush_batch_archive(force=True)
        except Exception:
            pass
        flush_id = getattr(self, "_single_flush_id", None)
        self._single_flush_id = None
        if flush_id is not None:
            try:
                self.root.after_cancel(flush_id)
            except Exception:
                pass
        self._cancel_debounce()
        poll_id = getattr(self, "batch_poll_id", None)
        self.batch_poll_id = None
        if poll_id:
            try:
                self.root.after_cancel(poll_id)
            except Exception:
                pass
        if self.job is not None:
            self.job.cancel()
        self.job = None
        self.busy = False
        self.fetch_key = None
        self.fetch_draft = ""
        self.pending = None
        self.batch_queue = []
        self.batch_stats = None
        self.batch_tasks = []
        self.batch_processed = set()
        self.batch_worker_files = []
        self._batch_worker_specs = []
        self.batch_cancel_requested = False
        self.batch_mode = ""
        self._cleanup_batch_tempdir()
        self.cache.clear()
        self.last_err.clear()
        self.from_src.clear()
        self.archive_err.clear()
        self.manual_only.clear()
        self.cancelled.clear()
        self.data = {}
        self.shown_key = None
        self.ctx = None
        self._set_busy_ui(False)
