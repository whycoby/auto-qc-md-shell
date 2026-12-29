# -*- coding: utf-8 -*-
"""规格编辑器右栏模块：_ItemsBatchMixin（从 editor_items_panel.py 按职责拆出）。批量拉取调度"""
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


class _ItemsBatchMixin:

    def unarchived_material_keys(self):
        """当前脚本集在当前拉取组织下还没有成功本地存档的 [(org, item)]，按物料列表顺序。
        只把 platform_items.json 中 ok 为真的有效条目视为「已有档案」；过期/旧格式也算已有档案，
        由「刷新过期」负责。存档不存在或损坏时按全部未存档处理。"""
        if not self.org:
            return []
        dbp = self.archive_file()
        archived = set()
        if dbp is not None:
            try:
                archived = {(o, i) for o, i, _ in items_archive_entries(dbp)}
            except (OSError, ValueError):
                archived = set()
        org = self.org
        return [(org, str(c)) for c in self.current_set_materials()
                if (org, str(c)) not in archived]

    def pull_unarchived_clicked(self):
        """拉取未存档：只补拉当前脚本集、当前拉取组织下还没有成功本地存档的物料
        （按物料列表顺序逐个拉取并写回存档；已有档案的物料跳过；可随时点「取消」中止）。"""
        app = self.app
        if self.busy or self.batch_stats is not None:
            app.set_status("当前正在拉取中，请等待完成或先取消后再拉取未存档物料。", "warn")
            return
        if not self.org or not app.current_set:
            app.set_status("当前无法拉取未存档物料：请先选择脚本集/物料并确认已映射拉取组织。", "warn")
            return
        mats = self.current_set_materials()
        if not mats:
            app.set_status(f"当前脚本集「{app.current_set}」没有物料可拉取。", "warn")
            return
        keys = self.unarchived_material_keys()
        if not keys:
            app.set_status(
                f"当前脚本集在组织 {self.org} 下的 {len(mats)} 个物料均已有本地存档，无需补拉"
                f"（过期或旧版存档可点「刷新过期」；单个物料可点右上角「刷新」）。", "info")
            return
        self._start_batch_pull(keys, "unarchived")

    def refresh_expired_clicked(self):
        """批量刷新当前组织、当前脚本集下已过期或旧版（缺少 cells）的本地存档。"""
        if self.busy or self.batch_stats is not None:
            self.app.set_status("当前正在拉取中，请等待完成或先取消后再批量刷新过期缓存。", "warn")
            return
        app = self.app
        dbp = self.archive_file()
        if dbp is None or not self.org or not app.current_set:
            self.app.set_status("当前无法批量刷新：请先选择脚本集/物料并确认已映射拉取组织。", "warn")
            return
        mats = self.current_set_materials()
        mat_codes = set(str(c) for c in mats)
        try:
            stale = items_archive_stale_keys(dbp, orgs=[self.org])
        except (OSError, ValueError) as exc:
            self.app.set_status(f"读取本地存档失败，无法批量刷新：{exc}", "error")
            return
        keys = [(o, i) for o, i in stale if i in mat_codes]
        if not keys:
            self.app.set_status(
                f"当前脚本集在组织 {self.org} 下没有过期或旧版存档（缓存有效期 {ITEMS_CACHE_TTL_DAYS:g} 天）。", "info")
            return
        self._start_batch_pull(keys, "stale")

    def _start_batch_pull(self, keys, mode):
        """启动批量并行拉取：mode='unarchived' 拉取未存档物料；mode='stale' 刷新过期/旧版存档。
        按右栏「并行标签页」数（1-10，默认 1）把任务轮转拆分为各通道的初始分片，同时写入全量共享队列
        jobs_all.json 与原子认领目录 claims：各通道先做自己的分片，做完后继续认领其它通道尚未开始的
        物料，先跑完的标签页自动分担剩余任务，不提前空闲退出。"""
        self._cancel_debounce()
        clean_keys = []
        seen = set()
        for raw in keys or []:
            if not isinstance(raw, (tuple, list)) or len(raw) < 2:
                continue
            org = str(raw[0] or "").strip()
            item = str(raw[1] or "").strip()
            if org and item and (org, item) not in seen:
                seen.add((org, item))
                clean_keys.append((org, item))
        if not clean_keys:
            return
        self.pending = None
        self.batch_cancel_requested = False
        tasks = []
        for org, item in clean_keys:
            chain = self.org_search_chain(org) or [org]
            tasks.append({"key": (org, item), "org": org, "item": item, "org_chain": list(chain)})
        workers_n = min(_clamp_parallel_tabs(getattr(self, "parallel_tabs", ITEMS_PARALLEL_DEFAULT)), len(tasks))
        chunks = split_batch_tasks(tasks, workers_n)
        try:
            workdir = tempfile.mkdtemp(prefix="midea_batch_")
        except OSError as exc:
            self.app.set_status(f"无法创建批量拉取临时目录：{exc}", "error")
            return
        worker_specs = []
        try:
            shared_jobs_path = os.path.join(workdir, "jobs_all.json")
            claim_dir = os.path.join(workdir, "claims")
            os.makedirs(claim_dir, exist_ok=True)
            shared_payload = {"tasks": [{"org_chain": t["org_chain"], "item": t["item"]} for t in tasks]}
            Path(shared_jobs_path).write_text(json.dumps(shared_payload, ensure_ascii=False), encoding="utf-8")
            for slot, chunk in enumerate(chunks, 1):
                jobs_path = os.path.join(workdir, f"jobs_{slot}.json")
                result_path = os.path.join(workdir, f"result_{slot}.jsonl")
                cancel_path = os.path.join(workdir, f"cancel_{slot}.flag")
                payload = {"tasks": [{"org_chain": t["org_chain"], "item": t["item"]} for t in chunk]}
                Path(jobs_path).write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
                Path(result_path).write_text("", encoding="utf-8")
                worker_specs.append({
                    "slot": slot, "jobs_file": jobs_path, "result_file": result_path,
                    "cancel_file": cancel_path, "tasks_count": len(chunk),
                    "queue_file": shared_jobs_path, "claim_dir": claim_dir,
                    "total_tasks": len(tasks),
                })
        except OSError as exc:
            shutil.rmtree(workdir, ignore_errors=True)
            self.app.set_status(f"写入批量拉取任务文件失败：{exc}", "error")
            return
        self.batch_tasks = tasks
        self.batch_queue = [t["key"] for t in tasks]
        self.batch_processed = set()
        self._batch_known_keys = {t["key"] for t in tasks}
        self._batch_pending_save = []
        self._batch_archive_last_flush = time.monotonic()
        self._batch_last_status_sig = None
        self.batch_worker_files = [
            {"slot": w["slot"], "result_file": w["result_file"], "offset": 0} for w in worker_specs
        ]
        self._batch_worker_specs = worker_specs
        self.batch_workdir = workdir
        self.batch_mode = mode
        self.batch_stats = {
            "total": len(tasks), "done": 0, "ok": 0, "failed": 0,
            "cancelled": 0, "tabs": len(worker_specs),
        }
        self.busy = True
        self.fetch_key = None
        self.fetch_draft = ""
        self._set_busy_ui(True)
        for task in tasks:
            self.manual_only.discard(task["key"])
        label = "拉取未存档物料" if mode == "unarchived" else "批量刷新过期缓存"
        tabs_note = f"（{len(worker_specs)} 个标签页并行）" if len(worker_specs) > 1 else "（串行，1 个标签页）"
        self.app.set_status(f"正在{label}：共 {len(tasks)} 个物料{tabs_note}…", "info")
        try:
            self.job = BackgroundJob(
                self.root,
                lambda ev: run_batch_pull_workers(worker_specs, cancel_event=ev),
                on_done=self._on_batch_done, on_error=self._on_batch_error,
                on_cancel=self._on_batch_cancel,
            )
        except Exception as exc:
            self._finish_batch("error", detail=f"无法启动并行拉取：{exc}")
            return
        try:
            self.batch_poll_id = self.root.after(200, self._poll_batch_results)
        except Exception:
            self.batch_poll_id = None

    def _flush_batch_archive(self, force=False):
        """把本批次累计的成功结果合并写入存档（每 1.5 秒最多一次，批次结束强制刷新）。
        返回实际写入条数；单条写入失败只记录到 archive_err，不影响其它成功项与界面使用。"""
        pending = getattr(self, "_batch_pending_save", None)
        if not pending:
            return 0
        now = time.monotonic()
        if not force and now - getattr(self, "_batch_archive_last_flush", 0.0) < 1.5:
            return 0
        self._batch_pending_save = []
        self._batch_archive_last_flush = now
        dbp = self.archive_file()
        if dbp is None:
            return 0
        errs_map = {}
        written = 0
        try:
            written, errs = items_archive_save_many(dbp, pending)
            errs_map = {(str(o), str(i)): (str(e) or "存档写入失败")[:120] for o, i, e in errs}
        except (OSError, ValueError, TypeError) as exc:
            msg = (str(exc) or type(exc).__name__)[:120]
            errs_map = {(org, item): msg for org, item, _payload in pending}
        refresh_needed = False
        current_mat = getattr(self.app, "current_mat", None)
        for org, item, _payload in pending:
            key = (org, item)
            if key in errs_map:
                self.archive_err[key] = errs_map[key]
            else:
                self.archive_err.pop(key, None)
                if item == current_mat:
                    refresh_needed = True
        if refresh_needed:
            try:
                self.app._refresh_material_row(current_mat)   # 更新物料列表「存档」标识
            except Exception:
                pass
        return written

    def _poll_batch_results(self):
        """Tk 主线程定时轮询各通道结果 JSONL：增量写存档/更新统计/刷新进度，不阻塞界面。"""
        self.batch_poll_id = None
        if self.batch_stats is None:
            return
        self._drain_batch_results()
        stats = self.batch_stats
        if stats is None:
            return
        self._flush_batch_archive(force=(stats.get("done", 0) >= stats.get("total", 0)))
        if not self.batch_cancel_requested:
            sig = (stats.get("done", 0), stats.get("ok", 0), stats.get("failed", 0), stats.get("tabs", 1))
            if sig != getattr(self, "_batch_last_status_sig", None):
                self._batch_last_status_sig = sig
                label = "正在拉取未存档物料" if self.batch_mode == "unarchived" else "正在批量刷新过期缓存"
                tabs = int(stats.get("tabs") or 1)
                parallel_note = f"，{tabs} 个标签页并行" if tabs > 1 else ""
                self.app.set_status(
                    f"{label}：已完成 {stats['done']}/{stats['total']}"
                    f"（成功 {stats['ok']}，失败 {stats['failed']}{parallel_note}）…", "info")
        if self.batch_stats is not None and self.batch_poll_id is None:
            try:
                self.batch_poll_id = self.root.after(200, self._poll_batch_results)
            except Exception:
                self.batch_poll_id = None

    def _apply_batch_result(self, org, item, payload):
        """把一条通道结果并入当前批次统计与内存/磁盘存档；返回是否为新结果。"""
        stats = self.batch_stats
        if stats is None:
            return False
        key = (org, item)
        known = getattr(self, "_batch_known_keys", None)
        if known is None:
            known = {t["key"] for t in (self.batch_tasks or [])}
            self._batch_known_keys = known
        if key not in known or key in self.batch_processed:
            return False
        self.batch_processed.add(key)
        try:
            self.batch_queue.remove(key)
        except ValueError:
            pass
        if payload.get("ok"):
            self.last_err.pop(key, None)
            self.cancelled.discard(key)
            self.remember_platform(key, payload, defer_save=True)
            stats["ok"] = stats.get("ok", 0) + 1
        else:
            self.last_err[key] = str(payload.get("error") or "拉取失败")
            stats["failed"] = stats.get("failed", 0) + 1
        stats["done"] = stats.get("done", 0) + 1
        return True

    def _drain_batch_results(self):
        """读取所有并行通道新增的完整结果行并应用；返回本次有新结果的 key 集合。"""
        changed = set()
        for wf in list(self.batch_worker_files or []):
            lines, new_off = _read_new_result_lines(wf["result_file"], wf.get("offset", 0))
            wf["offset"] = new_off
            for line in lines:
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(rec, dict):
                    continue
                org = str(rec.get("org") or "").strip()
                item = str(rec.get("item") or "").strip()
                payload = rec.get("payload")
                if not org or not item or not isinstance(payload, dict):
                    continue
                if self._apply_batch_result(org, item, payload):
                    changed.add((org, item))
        if changed:
            try:
                self.app._refresh_material_list()
            except Exception:
                pass
            try:
                cur = self.key()
                if cur is not None and cur in changed:
                    self.render()
            except Exception:
                pass
        return changed

    def _cleanup_batch_tempdir(self):
        workdir = getattr(self, "batch_workdir", "")
        self.batch_workdir = ""
        if workdir:
            shutil.rmtree(workdir, ignore_errors=True)

    def _on_batch_done(self, data):
        self._finish_batch("done", data=data)

    def _on_batch_error(self, msg):
        self._finish_batch("error", detail=msg)

    def _on_batch_cancel(self):
        self._finish_batch("cancelled", detail="已取消批量拉取")

    def _finish_batch(self, kind, data=None, detail=""):
        """收尾批量并行拉取：最后一次读取结果、处理未返回任务、清理临时目录并显示汇总。"""
        poll_id = self.batch_poll_id
        self.batch_poll_id = None
        if poll_id:
            try:
                self.root.after_cancel(poll_id)
            except Exception:
                pass
        self.job = None
        if self.batch_stats is None:
            self.busy = False
            self.fetch_key = None
            self.fetch_draft = ""
            self._set_busy_ui(False)
            self._cleanup_batch_tempdir()
            return
        self._drain_batch_results()
        self._flush_batch_archive(force=True)
        stats = self.batch_stats
        mode = self.batch_mode
        detail_msg = str(detail or "").strip()[:300]
        cancelled_requested = bool(self.batch_cancel_requested) or kind == "cancelled"
        if kind == "done" and isinstance(data, dict):
            parts = []
            for w in data.get("workers") or []:
                if not isinstance(w, dict):
                    continue
                slot = w.get("slot", "?")
                if w.get("timed_out"):
                    parts.append(f"通道 {slot} 超时被终止")
                elif w.get("rc") not in (0, None):
                    tail = str(w.get("output_tail") or "").strip()
                    last_line = tail.splitlines()[-1] if tail else ""
                    if len(last_line) > 120:
                        last_line = last_line[:117] + "..."
                    parts.append(f"通道 {slot} 异常退出（退出码 {w.get('rc')}）"
                                 + (f"：{last_line}" if last_line else ""))
            if parts:
                detail_msg = "；".join(parts)[:300]
        remaining = list(self.batch_queue)
        if cancelled_requested:
            stats["cancelled"] = stats.get("cancelled", 0) + len(remaining)
            stats["done"] = stats.get("done", 0) + len(remaining)
            for key in remaining:
                self.cancelled.add(key)
                self.last_err.pop(key, None)
        else:
            err_detail = detail_msg or "拉取进程未返回该物料结果（可能被中断或超时）"
            for key in remaining:
                self.last_err[key] = err_detail
                stats["failed"] = stats.get("failed", 0) + 1
                stats["done"] = stats.get("done", 0) + 1
        self.batch_queue = []
        self.batch_tasks = []
        self.batch_processed = set()
        self.batch_worker_files = []
        self._batch_worker_specs = []
        self.batch_stats = None
        self.batch_mode = ""
        self.batch_cancel_requested = False
        self.batch_done_detail = detail_msg
        self.busy = False
        self.fetch_key = None
        self.fetch_draft = ""
        self._set_busy_ui(False)
        self._cleanup_batch_tempdir()
        label = "拉取未存档物料完成" if mode == "unarchived" else "批量刷新过期缓存完成"
        msg = (f"{label}：成功 {stats['ok']} 个，失败 {stats['failed']} 个"
               + (f"，取消 {stats.get('cancelled', 0)} 个" if stats.get("cancelled") else "")
               + f"（共 {stats['total']} 个）")
        tabs = int(stats.get("tabs") or 1)
        if tabs > 1:
            msg += f"；使用 {tabs} 个标签页并行"
        if detail_msg and not cancelled_requested:
            msg += f"（{detail_msg}）"
        msg += "。"
        if kind == "error":
            self.app.set_status(
                f"批量拉取失败：{detail_msg or '未知错误'}（成功 {stats['ok']} 个，失败 {stats['failed']} 个，共 {stats['total']} 个）",
                "error")
        else:
            self.app.set_status(msg, "success" if not stats["failed"] and not stats.get("cancelled") else "warn")
        try:
            self.app._refresh_material_list()
        except Exception:
            pass
        try:
            cur = self.key()
            if cur is not None and (self.lookup(cur) is not None or cur in self.last_err
                                    or cur in self.cancelled):
                self.render()
        except Exception:
            pass
