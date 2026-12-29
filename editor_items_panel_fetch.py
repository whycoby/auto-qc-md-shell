# -*- coding: utf-8 -*-
"""规格编辑器右栏模块：_ItemsFetchMixin（从 editor_items_panel.py 按职责拆出）。数据访问、单条拉取与上下文同步"""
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


class _ItemsFetchMixin:

    def archive_file(self):
        try:
            path = self.app.path
            cached = getattr(self, "_archive_file_cache", None)
            if cached and cached[0] == path:
                return cached[1]
            p = items_archive_path_for(path)
            self._archive_file_cache = (path, p)
            return p
        except Exception:
            return None

    def key(self):
        cur = self.app.current_mat
        if not cur or not self.org:
            return None
        return (self.org, cur)

    def lookup(self, key):
        """先查内存缓存，再查本地存档文件；存档命中时回填内存缓存并标记来源为 db。"""
        if key in self.cache:
            return self.cache[key]
        dbp = self.archive_file()
        if dbp is None:
            return None
        payload = items_archive_load(dbp, key[0], key[1])
        if payload is None:
            return None
        self.cache[key] = payload
        self.from_src[key] = "db"
        return payload

    def org_search_chain(self, org=None):
        """某个物料拉取时的库存组织查询顺序：先查当前组织，再按配置顺序查当前脚本集映射的其余组织。"""
        first = str(org if org is not None else getattr(self, "org", "") or "").strip()
        chain = [first] if first else []
        for code, _name in (getattr(self, "orgs", None) or []):
            code = str(code or "").strip()
            if code and code not in chain:
                chain.append(code)
        return chain

    def _schedule_archive_flush(self, delay_ms=350):
        """单条刷新也走 350ms 去抖合并写存档：窗口内多次刷新/自动拉取只落盘一次；
        关闭/重新加载/导出前由 clear_state 或显式 flush 强制落盘。"""
        if getattr(self, "_single_flush_id", None) is not None:
            return
        root = getattr(self, "root", None)
        if root is None or not hasattr(root, "after"):
            self._flush_batch_archive(force=True)
            return

        def _do_flush():
            self._single_flush_id = None
            try:
                self._flush_batch_archive(force=True)
            except Exception:
                pass

        try:
            self._single_flush_id = root.after(max(0, int(delay_ms)), _do_flush)
        except Exception:
            self._single_flush_id = None
            self._flush_batch_archive(force=True)

    def remember_platform(self, key, payload, defer_save=False):
        """保存本次新拉取的成功结果：写内存缓存 + 写本地存档文件（写入失败不影响界面使用）。
        defer_save=True 由批量拉取按批次合并写存档；单条刷新/自动拉取也进入同一待写队列并
        350ms 去抖合并落盘，避免每次刷新都整份读/写/fsync 存档文件。"""
        self.cache[key] = payload
        self.from_src[key] = "platform"
        self.archive_err.pop(key, None)
        pending = getattr(self, "_batch_pending_save", None)
        if pending is None:
            pending = []
            self._batch_pending_save = pending
        pending.append((key[0], key[1], payload))
        if defer_save:
            return
        self._schedule_archive_flush()

    def set_org_values(self, orgs):
        labels = [f"{c} {n}".strip() for c, n in orgs]
        self.org_combo.config(values=labels)
        if not orgs:
            try:
                self.org_combo.set("")
            except Exception:
                pass
            self.org_combo.config(state="disabled")
            return
        self.org_combo.config(state="readonly")
        for c, n in orgs:
            if c == self.org:
                lab = f"{c} {n}".strip()
                if self.org_var.get() != lab:
                    self.org_var.set(lab)
                break

    def _cancel_debounce(self):
        if self.after_id:
            try:
                self.root.after_cancel(self.after_id)
            except Exception:
                pass
            self.after_id = None

    def sync_context(self):
        """当前物料/组织变化时同步平台参考栏：缓存/存档优先；未命中且开启自动拉取时去抖 350ms 拉取。"""
        app = self.app
        self._cancel_debounce()
        if app.current_mat_obj() is None or not app.current_set:
            self.orgs = []
            self.org = ""
            self.set_org_values([])
            self.shown_key = None
            self._set_status("未拉取", MUTED)
            self.render(empty_text="请先在左侧选择库存组织与物料", status_text="未拉取")
            return
        orgs = executable_orgs_for_set(app.data, app.current_set)
        codes = [o for o, _ in orgs]
        ctx = (app.current_set, app.current_org)
        follow_org = False
        if self.ctx != ctx:
            follow_org = True
            self.ctx = ctx
        if follow_org and app.current_org in codes:
            self.org = app.current_org
        elif self.org not in codes:
            self.org = app.current_org if app.current_org in codes else (codes[0] if codes else "")
        self.orgs = orgs
        self.set_org_values(orgs)
        key = self.key()
        if not key:
            self.shown_key = None
            self.render(
                empty_text="当前脚本集未映射库存组织\n无法确定拉取组织（可先在「管理组织…」中映射）",
                status_text="未拉取",
            )
            return
        if self.lookup(key) is not None:
            self.render()
            return
        if self.batch_stats is not None:
            # 批量拉取进行中：不插入单条自动拉取，等批量队列处理到该物料即可
            self.render()
            return
        if key in self.manual_only:
            self.render(
                empty_text="手动新增 · 未从平台拉取\n需要参考时点右上角「刷新」",
                status_text="未拉取（手动新增）",
            )
            return
        if not self.auto_fetch:
            self.render(
                empty_text="自动拉取已关闭 · 未从平台拉取\n需要参考时点右上角「刷新」",
                status_text="未拉取（自动拉取已关闭）",
            )
            return
        # 未缓存：立即显示等待态，去抖后再拉取，避免连续切换物料时反复打开检验表
        self.render()
        self.after_id = self.root.after(350, self._auto_fetch)

    def _auto_fetch(self):
        self.after_id = None
        key = self.key()
        if not key:
            return
        if self.lookup(key) is not None or key in self.manual_only:
            self.render()
            return
        if not self.auto_fetch:
            self.render()
            return
        self.start_fetch(key[0], key[1], force=False)

    def _on_org_change(self, _event=None):
        lab = self.org_var.get()
        code = next((c for c, n in self.orgs if f"{c} {n}".strip() == lab), "")
        if not code or code == self.org:
            return
        self.org = code
        key = self.key()
        if not key:
            return
        self.start_fetch(key[0], key[1], force=False)
        self.render()

    def _on_auto_toggle(self):
        self.auto_fetch = bool(self.auto_var.get())
        self.app._save_ui_prefs()
        self.sync_context()
        self.app.set_status(
            "已开启自动拉取：选中物料且本地存档未命中时才从平台拉取。"
            if self.auto_fetch else
            "已关闭自动拉取：选中物料只读本地存档，未存档时需点最右栏「刷新」手动拉取。",
            "info",
        )

    def refresh_clicked(self):
        key = self.key()
        if not key:
            self.app.set_status(
                "当前无法拉取：请先选中物料，并确保当前脚本集已映射库存组织（可在「管理组织…」中映射）。", "warn")
            return
        if self.busy:
            return
        self.manual_only.discard(key)
        self.cancelled.discard(key)
        self.start_fetch(key[0], key[1], force=True)
        self.render()

    def cancel_clicked(self):
        if self.batch_stats is not None:
            self.batch_cancel_requested = True
            if self.job is None:
                self._finish_batch("cancelled", detail="已取消批量拉取")
                return
            self.job.cancel()
            self._set_status("正在取消批量拉取（等待当前物料结束或终止通道）…", AMBER)
            try:
                self.cancel_btn.config(state="disabled", text="取消中…")
            except Exception:
                pass
            return
        if not self.busy or self.job is None:
            return
        self.job.cancel()
        self._set_status("正在取消拉取（终止后台进程）…", AMBER)
        try:
            self.cancel_btn.config(state="disabled", text="取消中…")
        except Exception:
            pass

    def start_fetch(self, org, item, force=False, draft=False):
        key = (org, item)
        if not org or not item:
            return
        if self.batch_stats is not None:
            self.app.set_status("批量拉取进行中，请等待完成或先取消后再单独刷新物料。", "warn")
            return
        # draft 可为 True（=当前脚本集）或脚本集名；空=普通参考拉取
        draft_set = self.app.current_set if draft is True else (draft or "")
        if not force:
            cached = self.lookup(key)
            if cached is not None:
                if draft_set:
                    self.apply_draft(key, cached, draft_set)
                if key == self.key():
                    self.render()
                return
        if self.busy:
            if self.fetch_key == key:
                if draft_set and not self.fetch_draft:
                    self.fetch_draft = draft_set
                if force:
                    self.pending = (key, True, draft_set or self.fetch_draft)
                return
            if self.pending and self.pending[0] == key:
                pkey, pforce, pdraft = self.pending
                self.pending = (key, pforce or force, pdraft or draft_set)
            else:
                self.pending = (key, force, draft_set)
            if key == self.key():
                self.render()
            return
        self.manual_only.discard(key)
        self.last_err.pop(key, None)
        self.cancelled.discard(key)
        self.busy = True
        self.fetch_key = key
        self.fetch_draft = draft_set
        self._set_busy_ui(True)
        if key == self.key():
            self.render()
        org_chain = self.org_search_chain(org) or [org]
        self.job = BackgroundJob(
            self.root,
            lambda ev: fetch_platform_items_with_fallback(org_chain, item, cancel_event=ev),
            on_done=self._on_fetch_done, on_error=self._on_fetch_error, on_cancel=self._on_fetch_cancel,
        )

    def _on_fetch_done(self, data):
        self._finish_fetch("ok", data)

    def _on_fetch_error(self, msg):
        self._finish_fetch("err", msg)

    def _on_fetch_cancel(self):
        self._finish_fetch("cancelled", None)

    def _finish_fetch(self, kind, data):
        key = self.fetch_key
        draft = self.fetch_draft
        self.job = None
        self.busy = False
        self.fetch_key = None
        self.fetch_draft = ""
        self._set_busy_ui(False)
        if kind == "err":
            payload = {
                "ok": False, "org": key[0] if key else "", "item": key[1] if key else "",
                "error": str(data)[:500],
            }
            cancelled = False
        elif kind == "cancelled":
            payload = {"ok": False, "org": key[0] if key else "", "item": key[1] if key else "",
                       "error": "已取消拉取"}
            cancelled = True
        elif isinstance(data, dict):
            payload = data
            cancelled = False
        else:
            payload = {"ok": False, "error": "平台返回结果格式异常"}
            cancelled = False
        if key:
            if payload.get("ok"):
                self.last_err.pop(key, None)
                self.cancelled.discard(key)
                self.remember_platform(key, payload)
                if draft:
                    self.apply_draft(key, payload, draft)
            else:
                if cancelled:
                    self.cancelled.add(key)
                    self.last_err.pop(key, None)
                else:
                    self.last_err[key] = str(payload.get("error") or "拉取失败")
                if draft:
                    if cancelled:
                        self.app.set_status(
                            f"已取消拉取平台数据：物料 {key[1]} 未生成行规格草稿（可点右侧「刷新」重试，或手动添加行规格）。",
                            "warn",
                        )
                    else:
                        self.app.set_status(
                            f"拉取平台数据失败，物料 {key[1]} 未生成行规格草稿：{self.last_err[key]}"
                            "（可点右侧「刷新」重试，或手动添加行规格）。",
                            "error",
                        )
        if key == self.key():
            self.render()
        pend = self.pending
        self.pending = None
        if pend:
            pkey, pforce, pdraft = pend
            if pkey == self.key():
                if not pforce and self.lookup(pkey) is not None:
                    self.render()
                else:
                    self.start_fetch(pkey[0], pkey[1], force=pforce, draft=pdraft)

    def apply_draft(self, key, payload, set_name=None):
        """新增物料选择「从平台摘取」后：把平台计量项目按规则生成行规格草稿（仅内存，不覆盖已有行）。"""
        app = self.app
        org, code = key
        sets = app.data.get("sets") or {}
        mats = ((sets.get(set_name or app.current_set) or {}).get("materials")) or {}
        mat = mats.get(code)
        if not isinstance(mat, dict):
            return
        items = payload.get("items") or []
        if not items:
            note = payload.get("note") or "平台未返回计量检验项目"
            app.set_status(f"已新增物料 {code}，但{note}；未生成行规格草稿，请手动配置模式 / 行规格。", "warn")
            return
        if mat.get("mode") != "fill":
            app.set_status(
                f"已新增物料 {code}（{MODE_LABELS.get(mat.get('mode'), str(mat.get('mode')))}）；"
                f"平台计量项目 {len(items)} 项已载入右侧参考栏（该模式不使用行规格）。",
                "info",
            )
            return
        existing = mat.get("rows") or []
        if existing:
            app.set_status(
                f"物料 {code} 已有 {len(existing)} 行规格，未覆盖；平台 {len(items)} 项已载入右侧参考栏。",
                "info",
            )
            return
        rows = rows_from_platform_items(items)
        mat["rows"] = rows
        app._mark_dirty()
        app._refresh_rows()
        app._refresh_material_row(code)
        app._refresh_org_cards()
        c = Counter(r.get("type") for r in rows)
        from_db = self.from_src.get(key) == "db"
        src_label = "本地存档" if from_db else "平台"
        tail = (
            "；数据来自本地存档 platform_items.json，需要最新项时点右侧「刷新」重新拉取"
            if from_db else ""
        )
        app.set_status(
            f"已新增物料 {code} 并从{src_label}摘取 {len(rows)} 行草稿（数值 {c['num']} / NA {c['na']}）："
            f"上下限取自平台最小值/最大值（单边下限按 +5%，仅基准值按 ±1%）；草稿尚未保存，请逐行核对后保存{tail}。",
            "warn",
        )

    def _current_payload_items(self):
        items = []
        for iid in self.tree.get_children():
            it = self.data.get(iid)
            if it:
                items.append(it)
        return items
