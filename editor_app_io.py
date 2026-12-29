# -*- coding: utf-8 -*-
"""规格编辑器主界面 mixin：_IoMixin（从 editor_app.py 按职责拆出）。"""
import copy, json
from pathlib import Path
import tkinter.filedialog as filedialog
import tkinter.messagebox as messagebox
import tkinter.ttk as ttk
from editor_core import (
    ConfigError, DELIVERY_STATUS_LABELS, _clipboard, items_archive_save_many,
    read_config_file, save_config_to,
)
from editor_batch import (
    BackgroundJob, cancel_all_background_jobs, executable_orgs_for_set, normalize_org_code,
    open_inspection_via_inspection, terminate_active_inspection_procs,
)
from editor_dialogs import (
    BackgroundJob, DELIVERY_STATUS_LABELS, OpenInspectionOrgDialog,
)
from editor_items_panel import (
    BackgroundJob, executable_orgs_for_set, items_archive_save_many,
)


class _IoMixin:
    def _items_key(self):
        return self.items_panel.key() if self.items_panel else None

    def _items_archive_file(self):
        return self.items_panel.archive_file() if self.items_panel else None

    def _items_lookup(self, key):
        return self.items_panel.lookup(key) if self.items_panel else None

    def _sync_items_context(self):
        if self.items_panel is not None:
            self.items_panel.sync_context()

    def _refresh_items_marks(self):
        if self.items_panel is not None:
            self.items_panel.refresh_marks()

    def _start_items_fetch(self, org, item, force=False, draft=False):
        if self.items_panel is not None:
            self.items_panel.start_fetch(org, item, force=force, draft=draft)

    def _open_inspection(self, code=None):
        """选中物料后点「打开检验表」：选择/自定义库存组织与送货单状态 → 后台调用主程序只读打开该物料检验表页。"""
        if self._open_job is not None and self._open_job.busy:
            self.set_status("正在打开检验表，请稍候（完成后会提示）。", "info")
            return
        if not self._finish_pending_edit():
            return
        code = code or self.current_mat
        mats = (self.current_set_obj() or {}).get("materials") or {}
        if not code or code not in mats:
            self.set_status("请先在物料列表选中一个物料，再点「打开检验表」。", "muted")
            return
        orgs = self.data.get("orgs") or {}
        cand = executable_orgs_for_set(self.data, self.current_set)
        default_org = (
            normalize_org_code(self.current_org or "")
            or self._last_open_org
            or (cand[0][0] if cand else "")
            or next(iter(orgs), "")
        )
        dlg = OpenInspectionOrgDialog(
            self.root, self.fam, self.mono, code, orgs,
            default_org=default_org, set_name=self.current_set or "",
        )
        self.root.wait_window(dlg)
        org = dlg.result
        status = getattr(dlg, "result_status", None) or "OPEN"
        if not org:
            return
        status_label = DELIVERY_STATUS_LABELS.get(status, status)
        self._last_open_org = org
        info = orgs.get(org) or {}
        org_label = f"{org}（{info.get('name')}）" if info.get("name") else org
        try:
            self.open_btn.config(state="disabled", text="正在打开…")
        except Exception:
            pass
        fallback_hint = "（无数据会自动改用 关闭 再查）" if status == "OPEN" else ""
        self.set_status(
            f"正在连接 GSC 并打开检验表：{org_label} · 物料 {code} · 送货单状态 {status_label}{fallback_hint}"
            f"（优先历史记录，其次查询页定位；只打开不填表）…",
            "info",
        )
        ctx = {"org": org, "code": code}
        self._open_job = BackgroundJob(
            self.root,
            lambda ev: open_inspection_via_inspection(
                org, code, delivery_status=status, cancel_event=ev),
            on_done=lambda payload: self._on_open_done(payload, ctx),
            on_error=lambda err: self._on_open_error(err, ctx),
            on_cancel=lambda: self._on_open_cancel(ctx),
        )

    def _restore_open_btn(self):
        try:
            self.open_btn.config(state="normal", text="打开检验表")
        except Exception:
            pass

    def _on_open_cancel(self, ctx):
        self._open_job = None
        self._restore_open_btn()
        self.set_status(
            f"已取消打开检验表（{ctx.get('org', '')} · 物料 {ctx.get('code', '')}）；已终止后台子进程。",
            "warn",
        )

    def _on_open_error(self, err, ctx):
        self._open_job = None
        self._restore_open_btn()
        self.set_status("打开检验表失败，详情见弹窗。", "error")
        messagebox.showerror("打开检验表失败", str(err)[:2500], parent=self.root)

    def _on_open_done(self, data, ctx):
        self._open_job = None
        self._restore_open_btn()
        payload = data if isinstance(data, dict) else {}
        org = normalize_org_code(str(payload.get("org") or ctx.get("org") or ""))
        info = (self.data.get("orgs") or {}).get(org) or {}
        org_label = f"{org}（{info.get('name')}）" if info.get("name") else org
        item_text = str(payload.get("item") or ctx.get("code") or self.current_mat or "")
        if not payload.get("ok"):
            msg = str(payload.get("error") or "未知原因")
            if payload.get("notFound"):
                # 查询页按各送货单状态都没查到（打开无数据时会自动改 关闭 再查），弹窗明确提示
                labels = [
                    str(t.get("label") or t.get("status") or "")
                    for t in (payload.get("triedStatuses") or []) if isinstance(t, dict)
                ]
                labels = [x for x in labels if x]
                tried_text = "、".join(labels) if labels else "打开、关闭"
                how = (f"已依次按送货单状态 {tried_text} 查找，均无结果"
                       if len(labels) > 1 else f"已按送货单状态 {tried_text} 查找，无结果")
                self.set_status(f"未找到送货单：送货单状态 {tried_text} 均无结果（{org_label} · 物料 {item_text}）。", "error")
                messagebox.showwarning(
                    "未找到送货单",
                    f"未找到该物料的送货单，无法打开检验表。\n\n"
                    f"物料：{item_text}\n库存组织：{org_label}\n"
                    f"查询页{how}（默认创建日期范围内没有该物料的送货单）。\n\n{msg}",
                    parent=self.root,
                )
            else:
                self.set_status(f"打开检验表失败：{msg}", "error")
                messagebox.showerror("打开检验表失败", msg[:2500], parent=self.root)
            return
        is_history = payload.get("method") == "history"
        method = "历史记录" if is_history else "查询页定位"
        extras = []
        if not is_history:
            status_code = str(payload.get("deliveryStatus") or "OPEN")
            status_label = payload.get("deliveryStatusLabel") or DELIVERY_STATUS_LABELS.get(status_code, status_code)
            status_text = f"送货单状态 {status_label}"
            if payload.get("statusFallback"):
                status_text += "（打开无结果，已自动改用关闭）"
            extras.append(status_text)
        if payload.get("deliveryNumber"):
            extras.append(("条码 " if is_history else "送货单 ") + str(payload["deliveryNumber"]))
        if payload.get("qmsNumber"):
            extras.append(f"qmsNumber {payload['qmsNumber']}")
        extra_text = (" · " + " · ".join(extras)) if extras else ""
        self.set_status(
            f"已打开检验表（{method}）：{org_label} · 物料 {item_text}{extra_text}；仅打开页面，未填值、未提交、未改动配置。",
            "success",
        )

    def _on_save(self):
        if not self._finish_pending_edit():
            return False
        return self._save_to(self.path, save_as=False)

    def _save_to(self, path, save_as=False):
        try:
            info = save_config_to(self.data, path)
        except ConfigError as exc:
            self._show_validation_errors(exc.errors)
            return False
        except (OSError, ValueError, TypeError, KeyError, RuntimeError) as exc:
            messagebox.showerror("保存失败", f"写入配置文件失败：\n{path}\n\n{exc}", parent=self.root)
            self.set_status(f"保存失败：{exc}", "error")
            return False
        old_db = self._items_archive_file()
        self.path = Path(path)
        new_db = self._items_archive_file()
        migration_errs = []
        if old_db and new_db and old_db != new_db and self.items_panel is not None:
            # 另存为到其它目录：把本次已载入内存的平台计量项目一次性批量写入新目录存档
            # （一次加锁、读一次、写一次，避免逐条 O(N²) I/O）；失败汇总后弹窗并写状态栏。
            entries = [(k[0], k[1], payload) for k, payload in list(self.items_panel.cache.items())
                       if isinstance(payload, dict) and payload.get("ok")]
            if entries:
                _written, errs = items_archive_save_many(new_db, entries)
                migration_errs.extend(f"{org}|{item}：{msg}" for org, item, msg in errs)
        self._set_clean()
        self._refresh_org_cards()
        self._update_summary()
        verb = "另存为" if save_as else "保存"
        msg = f"已{verb}：{self.path.name}（{info['bytes']:,} 字节；校验通过）"
        if info.get("backup"):
            msg += f"；旧版已备份为 {info['backup'].name}"
        if migration_errs:
            detail = "\n".join("· " + x for x in migration_errs[:8])
            if len(migration_errs) > 8:
                detail += f"\n· …其余 {len(migration_errs) - 8} 项"
            messagebox.showwarning(
                "配置已保存，但平台项目存档迁移失败",
                f"配置已另存为：\n{self.path}\n\n以下 {len(migration_errs)} 项平台计量项目写入新目录存档"
                f"（{Path(new_db).name}）失败：\n{detail}\n\n"
                "配置本身不受影响，仅新目录缺少这些平台参考数据（需要时可在右栏点「刷新」重新拉取）。",
                parent=self.root,
            )
            self.set_status(msg + f"；平台项目存档迁移失败 {len(migration_errs)} 项（详见弹窗）", "warn")
            return True
        self.set_status(msg, "success")
        return True

    def _show_validation_errors(self, errors):
        lines = []
        for s, code, msg in errors[:8]:
            where = ""
            if s:
                where += f"脚本集「{s}」"
            if code:
                where += (" " if where else "") + f"物料 {code}"
            lines.append(("· " + (where + "：" if where else "") + msg))
        text = f"保存前校验未通过，共 {len(errors)} 处：\n\n" + "\n".join(lines)
        if len(errors) > 8:
            text += f"\n· …其余 {len(errors) - 8} 处未列出"
        text += "\n\n配置未写入文件，请修正后重试。"
        try:
            self.root.bell()
        except Exception:
            pass
        messagebox.showerror("校验未通过，未保存", text, parent=self.root)
        self.set_status(f"校验未通过：{errors[0][2]}（共 {len(errors)} 处，未保存）", "error")
        s, code, _ = errors[0]
        if s in (self.data.get("sets") or {}) and code in ((self.data["sets"][s].get("materials")) or {}):
            self._navigate_to(s, code)

    def _on_save_as(self):
        if not self._finish_pending_edit():
            return False
        filename = filedialog.asksaveasfilename(
            parent=self.root, title="另存为新的配置文件", defaultextension=".json",
            initialdir=str(self.path.parent), initialfile=self.path.name,
            filetypes=[("JSON 配置文件", "*.json"), ("所有文件", "*.*")],
        )
        if not filename:
            return False
        return self._save_to(Path(filename), save_as=True)

    def _on_open_file(self):
        """打开其它配置文件（选择 JSON 文件后载入；丢弃当前内存状态）。"""
        if not self._finish_pending_edit():
            return False
        if self.dirty:
            if not messagebox.askyesno(
                "打开配置文件", "当前有未保存的修改，打开其它文件将丢弃这些修改。继续？", parent=self.root):
                return False
        filename = filedialog.askopenfilename(
            parent=self.root, title="打开配置文件",
            initialdir=str(self.path.parent),
            filetypes=[("JSON 配置文件", "*.json"), ("所有文件", "*.*")],
        )
        if not filename:
            return False
        target = Path(filename)
        try:
            data = read_config_file(target)
        except ConfigError as exc:
            lines = []
            for s, code, msg in exc.errors[:6]:
                where = " / ".join(x for x in (f"脚本集「{s}」" if s else "", f"物料 {code}" if code else "") if x)
                lines.append("· " + (where + "：" if where else "") + msg)
            messagebox.showerror("打开失败", "配置文件校验未通过：\n\n" + "\n".join(lines), parent=self.root)
            return False
        except Exception as exc:
            messagebox.showerror("打开失败", f"无法读取：\n{target}\n\n{exc}", parent=self.root)
            return False
        self.path = target
        self.last_mat_by_set = {}
        self.data = data
        self._undo_stack.clear()
        self._redo_stack.clear()
        self._update_undo_btn()
        if self.items_panel is not None:
            self.items_panel.clear_state()
        self._after_load()
        self._set_clean()
        self.set_status(f"已打开：{self.path.name}（{self.path.stat().st_size:,} 字节）", "info")
        return True

    def _on_reload(self):
        if not self._finish_pending_edit():
            return
        if self.dirty:
            if not messagebox.askyesno(
                "重新加载", "当前有未保存的修改，重新加载将丢弃这些修改。继续？", parent=self.root):
                return
        try:
            data = read_config_file(self.path)
        except ConfigError as exc:
            lines = []
            for s, code, msg in exc.errors[:6]:
                where = " / ".join(x for x in (f"脚本集「{s}」" if s else "", f"物料 {code}" if code else "") if x)
                lines.append("· " + (where + "：" if where else "") + msg)
            messagebox.showerror("重新加载失败", "配置文件校验未通过：\n\n" + "\n".join(lines), parent=self.root)
            return
        except Exception as exc:
            messagebox.showerror("重新加载失败", f"无法读取：\n{self.path}\n\n{exc}", parent=self.root)
            return
        keep_org = self.current_org
        keep_mat = self.current_mat
        keep_set = self.current_set
        self.last_mat_by_set = {}
        self.data = data
        # 清空右栏全部内存状态（缓存 / 错误 / 手动新增标记 / 待处理拉取），
        # 让重载后重新按磁盘存档 platform_items.json 读取，而不是显示重载前的旧缓存。
        self._undo_stack.clear()
        self._redo_stack.clear()
        self._update_undo_btn()
        if self.items_panel is not None:
            self.items_panel.clear_state()
        self._after_load(keep_org=keep_org, keep_mat=keep_mat, keep_set=keep_set)
        self._set_clean()
        self.set_status(
            f"已重新加载：{self.path.name}（{self.path.stat().st_size:,} 字节）；右栏平台数据缓存已清空，将重新读取本地存档。",
            "info",
        )

    def _snapshot_state(self):
        """捕获当前完整配置与选中上下文，供撤销/重做恢复（配置以 JSON 文本保存，比 deepcopy 省内存）。"""
        return {
            "data_json": json.dumps(self.data, ensure_ascii=False),
            "org": self.current_org,
            "set": self.current_set,
            "mat": self.current_mat,
        }

    def _record_undo(self, label, *, snapshot_data=None, snapshot=None, org=None, set_name=None, mat=None):
        """记录一次可撤销操作（必须在修改 self.data 之前调用；或传入修改前抓取的 snapshot_data）。"""
        if snapshot is None:
            if snapshot_data is not None:
                snap = {"data_json": json.dumps(snapshot_data, ensure_ascii=False),
                        "org": org, "set": set_name, "mat": mat}
            else:
                snap = self._snapshot_state()
        else:
            snap = snapshot
        snap["label"] = str(label or "操作")
        self._undo_stack.append(snap)
        if len(self._undo_stack) > self.UNDO_LIMIT:
            self._undo_stack.pop(0)
        self._redo_stack.clear()
        self._update_undo_btn()
        return snap

    def _update_undo_btn(self):
        try:
            n = len(self._undo_stack)
            self.undo_btn.config(
                state="normal" if n else "disabled",
                text=f"撤销（{n}）" if n else "撤销",
            )
        except Exception:
            pass
        try:
            r = len(self._redo_stack)
            self.redo_btn.config(
                state="normal" if r else "disabled",
                text=f"重做（{r}）" if r else "重做",
            )
        except Exception:
            pass

    def _restore_snapshot(self, snap):
        data_json = snap.get("data_json")
        if data_json is not None:
            self.data = json.loads(data_json)
        else:
            self.data = copy.deepcopy(snap.get("data") or {})
        self._after_load(keep_org=snap.get("org"), keep_set=snap.get("set"), keep_mat=snap.get("mat"))
        self._refresh_org_cards()
        self._update_summary()

    def _undo_delete(self):
        if not self._undo_stack:
            self.set_status("没有可撤销的操作。", "muted")
            return
        if not self._finish_pending_edit():
            return
        snap = self._undo_stack.pop()
        current = self._snapshot_state()
        current["label"] = snap.get("label") or "操作"
        try:
            self._restore_snapshot(snap)
        except Exception as exc:
            self._undo_stack.append(snap)
            self._update_undo_btn()
            self.set_status(f"撤销失败：{exc}", "error")
            return
        self._redo_stack.append(current)
        if len(self._redo_stack) > self.UNDO_LIMIT:
            self._redo_stack.pop(0)
        self._update_undo_btn()
        self._mark_dirty()
        self.set_status(f"已撤销：{snap.get('label')}（尚未保存；Ctrl+Y 可重做）", "success")

    def _redo(self):
        if not self._redo_stack:
            self.set_status("没有可重做的操作。", "muted")
            return
        if not self._finish_pending_edit():
            return
        snap = self._redo_stack.pop()
        current = self._snapshot_state()
        current["label"] = snap.get("label") or "操作"
        try:
            self._restore_snapshot(snap)
        except Exception as exc:
            self._redo_stack.append(snap)
            self._update_undo_btn()
            self.set_status(f"重做失败：{exc}", "error")
            return
        self._undo_stack.append(current)
        if len(self._undo_stack) > self.UNDO_LIMIT:
            self._undo_stack.pop(0)
        self._update_undo_btn()
        self._mark_dirty()
        self.set_status(f"已重做：{snap.get('label')}（尚未保存）", "success")

    def _on_close(self):
        if self._edit:
            if not self._try_commit(keep_on_error=True):
                self.set_status("当前单元格输入无效：请修正后按 Enter，或按 Esc 取消编辑后再关闭窗口。", "error")
                return
        if self.dirty:
            ans = messagebox.askyesnocancel(
                "退出", "有未保存的修改，是否保存后再退出？", parent=self.root)
            if ans is None:
                return
            if ans and not self._on_save():
                return
        try:
            geom = self.root.winfo_geometry()
        except Exception:
            geom = None
        self._save_ui_prefs(geometry=geom)
        # 关闭窗口：取消全部后台任务并终止仍在运行的 midea_inspection 子进程，避免关窗后仍操作 Chrome
        cancel_all_background_jobs()
        if self.items_panel is not None:
            self.items_panel.clear_state()
        if self._open_job is not None:
            self._open_job.cancel()
            self._open_job = None
        terminate_active_inspection_procs()
        try:
            _clipboard.clear_secret_clipboard(self.root)
            _clipboard.install_clipboard_support(self.root)   # 清掉编辑器自定义粘贴回调，避免嵌入返回后指向已关闭窗口
        except Exception:
            pass
        if self.embedded:
            # 嵌入主程序时：先恢复本窗口打开前的 Tk 全局滚轮绑定（有则还原脚本，无则清除），
            # 再恢复 ttk 主题、销毁子窗口并通知主程序刷新；避免误清同进程其它 bind_all 绑定。
            try:
                if self._mw_bind_id:
                    if self._prev_all_mw:
                        self.root.tk.call("bind", "all", "<MouseWheel>", self._prev_all_mw)
                    else:
                        self.root.unbind_all("<MouseWheel>")
            except Exception:
                pass
            try:
                if self._prev_ttk_theme:
                    ttk.Style(self.root).theme_use(self._prev_ttk_theme)
            except Exception:
                pass
        try:
            self.root.destroy()
        finally:
            if self.embedded and self._on_closed_cb is not None:
                try:
                    self._on_closed_cb()
                except Exception:
                    pass
