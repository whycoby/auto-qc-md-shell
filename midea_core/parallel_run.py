# -*- coding: utf-8 -*-
"""主流程填质检表的多标签并行执行（同一 Chrome 多专用标签页 + 共享任务认领）。

设计：
  - 并行数 <= 1 时主程序仍走 runner 原有串行逻辑，这里不参与；
  - 并行数 > 1 时启动 N 个工作线程，每个线程有自己的 Playwright 连接与专用标签页；
  - 登录由 session.coordinated_prepare_session 协调：只让一个标签页完成登录，其余复用登录态；
  - 任务以 (库存组织, 物料) 为单位原子认领，同一物料同一时间只允许一个标签页处理，避免重复提交；
  - 每个组织 --max 的完成数量由所有标签页共享计数（用“处理名额”预占，严格不超上限）；
  - 跳转 HS 检验管理的物料放进共享跳过集合，其它标签页不再重复撞页；
  - 挂机模式下复用同一组标签页，每轮所有标签页处理完再进入下一轮/等待；
  - 结束、取消（Ctrl+C）或关闭窗口时统一关闭所有专用标签页。
"""
from __future__ import annotations

import threading
import time

from .browser import connect, ensure_chrome
from .config import org_display
from .console import _set_console_title, log, notify_run_end, record_error, set_log_prefix
from .constants import (LOOP_IDLE_INTERVAL, PARALLEL_TABS_DEFAULT, QUERY_URL,
                        clamp_parallel_tabs)
from .query import QueryCapture, ensure_filter_baseline, goto_query
from .runner import _loop_interval_of, _loop_rounds_of, one_order
from .progress_ui import ProgressState, start_progress
from . import failures
from .session import _session_looks_expired, coordinated_prepare_session


class ParallelCoordinator:
    """一轮并行任务内的共享状态：任务认领、组织名额/完成数、错误与 HS 跳过集合（线程安全）。"""

    def __init__(self, targets, max_orders=0, dry_run=False):
        self.targets = list(targets)
        self.max_orders = int(max_orders or 0)
        self.dry_run = bool(dry_run)
        self.lock = threading.RLock()
        self.claims = {}          # (org, item) -> worker_id
        self.done = {org: 0 for org, _n, _o in self.targets}
        self.inflight = {org: 0 for org, _n, _o in self.targets}
        self.done_orgs = set()
        self.done_reasons = {}
        self.errors = {}
        self.hs_skipped = {org: set() for org, _n, _o in self.targets}
        self.round_skipped = {org: set() for org, _n, _o in self.targets}   # 本轮单物料失败/被占用跳过
        self.no_data = {org: set() for org, _n, _o in self.targets}         # 本轮按物料再查无待检数据
        self.total_done = 0

    def try_acquire_slot(self, org, worker_id=""):
        """为某组织预占一个处理名额（并行时严格保证完成数不超过每个组织上限）。"""
        with self.lock:
            if org in self.done_orgs:
                return False
            if self.max_orders and self.done.get(org, 0) + self.inflight.get(org, 0) >= self.max_orders:
                return False
            self.inflight[org] = self.inflight.get(org, 0) + 1
            return True

    def release_slot(self, org, success=False):
        """释放名额；success=True 时给该组织完成数 +1（达到上限则自动标记该组织本轮结束）。"""
        with self.lock:
            self.inflight[org] = max(0, self.inflight.get(org, 0) - 1)
            if success:
                self.done[org] = self.done.get(org, 0) + 1
                self.total_done += 1
                if self.max_orders and self.done[org] >= self.max_orders:
                    self.done_orgs.add(org)
                    self.done_reasons.setdefault(org, "max")
            return self.done.get(org, 0)

    def done_count(self, org):
        with self.lock:
            return self.done.get(org, 0)

    def try_claim(self, org, item, worker_id):
        with self.lock:
            if org in self.done_orgs:
                return False
            key = (org, item)
            if key in self.claims:
                return False
            self.claims[key] = worker_id
            return True

    def release_claim(self, org, item, worker_id):
        with self.lock:
            key = (org, item)
            if self.claims.get(key) == worker_id:
                self.claims.pop(key, None)
                return True
            return False

    def release_worker_claims(self, org, worker_id):
        """释放某 worker 在指定组织下仍持有的全部物料认领（异常/退出兜底）。"""
        with self.lock:
            keys = [k for k, v in self.claims.items() if k[0] == org and v == worker_id]
            for k in keys:
                self.claims.pop(k, None)
            return len(keys)

    def has_active_claims(self, org):
        with self.lock:
            return any(k[0] == org for k in self.claims)

    def is_hs_skipped(self, org, item):
        with self.lock:
            return item in self.hs_skipped.get(org, set())

    def mark_hs_skipped(self, org, item):
        with self.lock:
            self.hs_skipped.setdefault(org, set()).add(item)

    def hs_skipped_count(self, org):
        with self.lock:
            return len(self.hs_skipped.get(org, set()))

    def is_round_skipped(self, org, item):
        with self.lock:
            return item in self.round_skipped.get(org, set())

    def mark_round_skipped(self, org, item):
        with self.lock:
            self.round_skipped.setdefault(org, set()).add(item)

    def round_skipped_count(self, org):
        with self.lock:
            return len(self.round_skipped.get(org, set()))

    def is_no_data(self, org, item):
        with self.lock:
            return item in self.no_data.get(org, set())

    def mark_no_data(self, org, item):
        with self.lock:
            self.no_data.setdefault(org, set()).add(item)

    def no_data_count(self, org):
        with self.lock:
            return len(self.no_data.get(org, set()))

    def mark_org_done(self, org, reason="", err=""):
        """标记组织本轮结束；返回是否是本次首次标记。"""
        with self.lock:
            if err:
                self.add_error(org, err)
            if org in self.done_orgs:
                return False
            self.done_orgs.add(org)
            self.done_reasons[org] = reason
            return True

    def add_error(self, org, err):
        with self.lock:
            if not err:
                return
            old = self.errors.get(org)
            if not old:
                self.errors[org] = err
            elif err not in old:
                self.errors[org] = old + "；" + err

    def is_org_done(self, org):
        with self.lock:
            return org in self.done_orgs

    def all_done(self):
        with self.lock:
            return all(org in self.done_orgs for org, _n, _o in self.targets)

    def summary(self):
        """返回 [(org, set_name, done, err)]，按 targets 顺序。"""
        with self.lock:
            return [(org, set_name, self.done.get(org, 0), self.errors.get(org, ""))
                    for org, set_name, _obj in self.targets]


class WorkerSession:
    """单个并行标签页会话：独立 Playwright 连接 + 专用标签页 + QueryCapture。"""

    def __init__(self, worker_id, args):
        self.worker_id = worker_id
        self.args = args
        self._cm = None
        self.page = None
        self.cap = None

    def open(self):
        from playwright.sync_api import sync_playwright
        self._cm = sync_playwright()
        pw = self._cm.__enter__()
        _b, _ctx, page = connect(pw, new_tab=True)
        self.page = page
        self.cap = QueryCapture(page)
        try:
            page.goto(QUERY_URL, wait_until="domcontentloaded", timeout=25000)
        except Exception as exc:
            log(f"新标签页打开查询页未完成（交由登录流程继续）: {type(exc).__name__}: {exc}")
        coordinated_prepare_session(page, self.args.username, self.args.password)
        return self

    def recover(self):
        """登录失效后重新协调登录并回到查询页（多个标签页同时过期时只登录一次）。"""
        coordinated_prepare_session(self.page, self.args.username, self.args.password)

    def close(self):
        try:
            if self.page is not None:
                self.page.close()
        except Exception:
            pass
        try:
            if self._cm is not None:
                self._cm.__exit__(None, None, None)
        except Exception:
            pass
        self.page = None
        self.cap = None
        self._cm = None


class ParallelFillPool:
    """固定 N 个专用标签页的并行执行池，可单轮运行也可在挂机模式下多轮复用。"""

    def __init__(self, workers, targets, config, args, *,
                 session_factory=None, one_order_fn=None):
        self.workers = clamp_parallel_tabs(workers, default=PARALLEL_TABS_DEFAULT)
        self.targets = list(targets)
        self.config = config
        self.args = args
        self._session_factory = session_factory or (lambda wid: WorkerSession(wid, args))
        self._one_order_fn = one_order_fn or one_order
        self._cond = threading.Condition()
        self._stop = threading.Event()
        self._round_serial = 0
        self._current_coord = None
        self._pending_workers = 0
        self._active_workers = 0
        self._setup_failed = 0
        self._setup_errors = []
        self._worker_errors = []
        self._sessions = {}
        self._threads = []
        self._started = False
        self.progress = ProgressState(range(1, self.workers + 1))

    # ---------------- 启动/关闭
    def start(self):
        if self._started:
            return self
        self._started = True
        ensure_chrome()   # 先只拉起/确认一次 Chrome，避免多个线程同时启动同一 profile 冲突
        for wid in range(1, self.workers + 1):
            t = threading.Thread(target=self._thread_main, args=(wid,),
                                 name=f"midea-tab-{wid}", daemon=True)
            self._threads.append(t)
            t.start()
        deadline = time.time() + 180
        with self._cond:
            while self._active_workers + self._setup_failed < self.workers and time.time() < deadline:
                self._cond.wait(0.2)
            ready = self._active_workers
            failed = self._setup_failed
        if ready <= 0:
            detail = self._setup_errors[0] if self._setup_errors else "未知原因"
            self.close()
            raise RuntimeError(f"并行标签页初始化失败（{failed}/{self.workers}）: {detail}")
        if failed:
            log(f"提示: {failed} 个并行标签页初始化失败，使用其余 {ready} 个标签页继续")
        log(f"并行标签页已就绪: {ready}/{self.workers} 个（同一 Chrome 多专用标签页）")
        return self

    def close(self, timeout_s=8.0):
        with self._cond:
            self._stop.set()
            self._round_serial += 1   # 唤醒等待中的 worker
            self._cond.notify_all()
            threads = list(self._threads)
        deadline = time.time() + max(0.0, timeout_s)
        for t in threads:
            left = max(0.0, deadline - time.time())
            t.join(timeout=left)
        alive = [t for t in threads if t.is_alive()]
        if alive:
            # join 超时：记录仍在运行的 worker，并对其会话做一次尽力而为的关闭（Playwright 有线程归属，
            # 跨线程 close 可能失败，捕获忽略；正常路径下应为空，持续超时需要排查未设超时的阻塞调用）
            names = "、".join(getattr(t, "name", str(t)) for t in alive)
            log(f"警告: 并行标签页关闭超时，仍有 {len(alive)} 个 worker 未退出（{names}），尝试关闭其会话")
            with self._cond:
                sessions = dict(self._sessions)
            for t in alive:
                name = getattr(t, "name", "")
                wid = None
                if name.startswith("midea-tab-"):
                    try:
                        wid = int(name.rsplit("-", 1)[1])
                    except ValueError:
                        wid = None
                session = sessions.get(wid)
                if session is not None:
                    try:
                        session.close()
                    except Exception:
                        pass
            alive = [t for t in threads if t.is_alive()]
            if alive:
                log(f"警告: 仍有 {len(alive)} 个并行标签页 worker 未退出，进程退出后由其专用 Chrome 标签页关闭兜底")
        self._threads = alive
        if not alive:
            self._started = False

    # ---------------- 单轮执行
    def run_round(self):
        if not self._started:
            self.start()
        coord = ParallelCoordinator(self.targets, getattr(self.args, "max", 0),
                                    getattr(self.args, "dry_run", False))
        with self._cond:
            if self._active_workers <= 0:
                raise RuntimeError("没有可用的并行标签页")
            self._current_coord = coord
            self._pending_workers = self._active_workers
            self._round_serial += 1
            self._cond.notify_all()
            while self._pending_workers > 0 and not self._stop.is_set():
                try:
                    self._cond.wait(0.2)
                except KeyboardInterrupt:
                    self._stop.set()
                    self._cond.notify_all()
                    raise
            if self._stop.is_set() and self._pending_workers > 0:
                # 中止时给仍未完成的组织记上“已停止”，供汇总显示
                for org, _n, _o in self.targets:
                    if not coord.is_org_done(org):
                        coord.mark_org_done(org, reason="stopped", err="已手动停止")
            elif not self._stop.is_set():
                # 正常等待结束时仍有组织未完成：说明所有可用标签页本轮都异常/不可用，
                # 不能误报成“没有待处理单据”，要把未能完成的原因汇总出来供挂机重试。
                with self._cond:
                    last_err = self._worker_errors[-1] if self._worker_errors else ""
                for org, _n, _o in self.targets:
                    if not coord.is_org_done(org):
                        detail = "本轮没有可用标签页完成该组织" + (f": {last_err}" if last_err else "")
                        coord.mark_org_done(org, reason="failed", err=detail[:180])
        return coord.summary()

    # ---------------- 工作线程
    def _thread_main(self, wid):
        set_log_prefix(f"[标签{wid}] ")
        session = None
        try:
            try:
                session = self._session_factory(wid)
                session.open()
            except Exception as exc:
                err = f"{type(exc).__name__}: {exc}"
                log(f"并行标签页初始化失败: {err}")
                try:
                    record_error(f"并行标签页 {wid} 初始化失败", exc)
                except Exception:
                    pass
                with self._cond:
                    self._setup_failed += 1
                    self._setup_errors.append(err)
                    self._cond.notify_all()
                    self.progress.set(wid, status="初始化失败")
                if session is not None:
                    try:
                        session.close()
                    except Exception:
                        pass
                return
            with self._cond:
                self._sessions[wid] = session
                self._active_workers += 1
                self._cond.notify_all()
            seen = 0
            try:
                while True:
                    with self._cond:
                        while self._round_serial == seen and not self._stop.is_set():
                            self._cond.wait()
                        if self._stop.is_set():
                            break
                        seen = self._round_serial
                        coord = self._current_coord
                    try:
                        self._worker_round(wid, session, coord)
                    except Exception as exc:
                        err = f"{type(exc).__name__}: {exc}"
                        log(f"本标签页本轮意外异常，本轮跳过（其它标签页继续处理剩余组织）: {err}")
                        try:
                            record_error(f"并行标签页 {wid} 本轮异常", exc)
                        except Exception:
                            pass
                        with self._cond:
                            self._worker_errors.append(f"标签{wid} {err}")
                            if len(self._worker_errors) > 8:
                                del self._worker_errors[:-8]
                    finally:
                        with self._cond:
                            self._pending_workers = max(0, self._pending_workers - 1)
                            self._cond.notify_all()
            finally:
                try:
                    session.close()
                except Exception:
                    pass
                with self._cond:
                    self._sessions.pop(wid, None)
                    self._active_workers = max(0, self._active_workers - 1)
                    self._cond.notify_all()
        finally:
            set_log_prefix("")

    def _worker_round(self, wid, session, coord):
        args = self.args
        relogin_used = set()
        # 每轮开始确认会话可用（挂机上一轮若出现登录失效/异常，这里由协调器统一恢复）
        try:
            session.recover()
        except Exception as exc:
            err = f"{type(exc).__name__}: {exc}"
            log(f"本轮开始前恢复会话失败，本标签页本轮跳过（不影响其它标签页）: {err}")
            self.progress.set(wid, status="会话恢复失败")
            try:
                record_error(f"并行标签页 {wid} 恢复会话失败", exc)
            except Exception:
                pass
            with self._cond:
                self._worker_errors.append(f"标签{wid} 会话恢复失败 {err}")
                if len(self._worker_errors) > 8:
                    del self._worker_errors[:-8]
            return

        ordered_targets = self.targets
        if len(self.targets) > 1:
            start_idx = (wid - 1) % len(self.targets)
            ordered_targets = self.targets[start_idx:] + self.targets[:start_idx]
        idle_backoff = 0.1
        while not self._stop.is_set() and not coord.all_done():
            progress = False
            for org, set_name, set_obj in ordered_targets:
                if self._stop.is_set():
                    break
                if coord.is_org_done(org):
                    continue
                if not coord.try_acquire_slot(org, wid):
                    continue
                mats = set_obj["materials"]
                bm, reason, exc = None, "", None
                self.progress.set(wid, status="处理中", org=org, item="")
                try:
                    goto_query(session.page, org)
                    ensure_filter_baseline(session.page)
                    call_kwargs = dict(set_name=set_name, coord=coord, worker_id=wid)
                    if self._one_order_fn is one_order:
                        call_kwargs["multi_page"] = getattr(args, "multi_page", "warn")
                    bm, reason = self._one_order_fn(
                        session.page, session.cap, org, mats, args.dry_run, **call_kwargs)
                except Exception as e:
                    exc = e
                finally:
                    coord.release_worker_claims(org, wid)
                success = bool(bm) and reason == "done"
                done_n = coord.release_slot(org, success=success)
                if success:
                    relogin_used.discard(org)

                if exc is not None:
                    if _session_looks_expired(session.page, exc) and org not in relogin_used:
                        relogin_used.add(org)
                        log(f"检测到登录已失效（{type(exc).__name__}: {str(exc)[:80]}），由并行标签页协调重新登录后重试…")
                        try:
                            session.recover()
                        except Exception as re_exc:
                            err = f"{type(re_exc).__name__}: {re_exc}"
                            log(f"自动重新登录失败: {err}")
                            try:
                                record_error(f"库存组织 {org_display(self.config, org)} 自动重新登录失败", re_exc)
                            except Exception:
                                pass
                            coord.mark_org_done(org, reason="failed", err=err)
                        progress = True
                        break
                    err = f"{type(exc).__name__}: {exc}"
                    try:
                        record_error(f"库存组织 {org_display(self.config, org)} 运行出错", exc)
                    except Exception:
                        pass
                    log(f"库存组织 {org_display(self.config, org)} 运行出错: {err}")
                    failures.record(org, "", err)
                    try:
                        failures.capture_shot(session.page, f"{org}_parallel_error")
                    except Exception:
                        pass
                    self.progress.set(wid, status="异常", org=org)
                    coord.mark_org_done(org, reason="failed", err=err)
                    progress = True
                    break

                if bm:
                    log(f"完成 {done_n} 单（物料 {bm}）")
                    self.progress.set(wid, status="完成", org=org, item=bm)
                    self.progress.add_done(wid)
                    if args.max and done_n >= args.max and not coord.is_org_done(org):
                        coord.mark_org_done(org, reason="max")
                    progress = True
                    break

                if reason == "busy":
                    # 候选物料正被别的标签页处理：不占着不动，交给外层稍后重试/让别的组织先做
                    break
                if reason in ("failed", "aborted"):
                    err = {"failed": "最近一单提交未确认成功", "aborted": "流程异常中止"}.get(reason, "流程异常") + "（详见上方日志与台账）"
                    if coord.mark_org_done(org, reason=reason, err=err):
                        log(f"库存组织 {org_display(self.config, org)} {err}")
                    progress = True
                    break
                if reason in ("empty", "skip"):
                    if coord.mark_org_done(org, reason=reason):
                        log({"empty": "已无待处理单据，本轮结束", "skip": "本轮结束（按设计跳过）"}.get(reason, "本轮结束"))
                    progress = True
                    break
                # 其它未知原因按结束处理，防止死循环
                if coord.mark_org_done(org, reason="skip"):
                    log("本轮结束")
                progress = True
                break
            if not progress:
                if coord.all_done():
                    break
                self._stop.wait(idle_backoff)
                idle_backoff = min(idle_backoff * 1.5, 1.0)
            else:
                idle_backoff = 0.1


def _summary_ok_done(summary):
    done = sum(d for _o, _s, d, _e in summary)
    ok = not any(e for _o, _s, _d, e in summary)
    return ok, done


def log_parallel_summary(summary, *, final=True):
    if final:
        log("结束")
    log(("本次汇总: " if final else "本轮汇总: ") + "；".join(
        f"{o}[{n}] 完成 {d} 单" + (f"（异常: {e}）" if e else "") for o, n, d, e in summary
    ))
    if final:
        notify_run_end(not any(e for _o, _s, _d, e in summary), "本次并行运行结束")


def _log_parallel_targets_preamble(config, targets):
    multi = len(targets) > 1
    if multi:
        for idx, (org, set_name, set_obj) in enumerate(targets, 1):
            log(f"===== [{idx}/{len(targets)}] 库存组织 {org_display(config, org)} → 脚本集「{set_name}」"
                f"（来源: {set_obj.get('source', '-')}，物料 {len(set_obj['materials'])} 个）=====")


def run_parallel_loop(pool, config, targets, args, *, sleep_fn=time.sleep):
    """并行挂机模式：复用同一组并行标签页持续循环，直到 Ctrl+C 或关闭软件。"""
    interval = _loop_interval_of(args)
    limit = _loop_rounds_of(args)
    round_no = 0
    log("=" * 60)
    log("挂机模式已启动：持续循环运行，直到手动停止或关闭软件")
    log("停止方法：在本日志窗口按 Ctrl+C 手动停止；或直接关闭本日志窗口 / 关闭软件")
    log(f"并行标签页：{pool.workers} 个（每轮标签页共享认领任务；完成数按组织合计）")
    if limit:
        log(f"挂机轮数上限：{limit} 轮（达到后自动正常结束）")
    idle_cap = 10.0
    log(f"轮询间隔：无待处理单据时等待 {min(interval, idle_cap):g} 秒再查；出现异常时从 {interval:g} 秒起指数退避（最长 16 倍）；有处理则立即开始下一轮")
    log("=" * 60)
    _set_console_title("美的送货检验 · 挂机运行中（Ctrl+C 或关闭窗口停止）")
    err_streak = 0
    try:
        while True:
            round_no += 1
            log(f"===== 挂机第 {round_no} 轮开始 {time.strftime('%H:%M:%S')} =====")
            t0 = time.time()
            try:
                summary = pool.run_round()
                ok, done = _summary_ok_done(summary)
                log_parallel_summary(summary, final=False)
            except KeyboardInterrupt:
                raise
            except Exception as exc:
                ok, done = False, 0
                try:
                    record_error(f"并行挂机第 {round_no} 轮异常中止", exc)
                except Exception:
                    pass
                log(f"并行挂机第 {round_no} 轮异常中止: {type(exc).__name__}: {exc}（挂机不会退出）")
            cost = time.time() - t0
            reached_limit = bool(limit and round_no >= limit)
            if ok and done > 0:
                tail = "已达到设定轮数，结束" if reached_limit else "立即开始下一轮"
                log(f"并行挂机第 {round_no} 轮完成 {done} 单（用时 {cost:.1f} 秒），{tail}")
            elif ok:
                idle_wait = min(interval, idle_cap)
                tail = "已达到设定轮数，结束" if reached_limit else f"{idle_wait:g} 秒后自动再查"
                log(f"并行挂机第 {round_no} 轮没有待处理单据（用时 {cost:.1f} 秒），{tail}")
            else:
                err_wait = min(interval * (2 ** min(err_streak, 4)), max(interval * 16, interval))
                extra = f"（本轮完成 {done} 单）" if done else ""
                tail = "已达到设定轮数，结束" if reached_limit else f"{err_wait:g} 秒后重试（挂机不会退出）"
                log(f"并行挂机第 {round_no} 轮存在异常{extra}（用时 {cost:.1f} 秒），{tail}")
            if reached_limit:
                log(f"并行挂机已达到设定轮数 {limit} 轮，自动正常结束")
                break
            if not ok:
                err_streak += 1
                sleep_fn(min(interval * (2 ** min(err_streak - 1, 4)), max(interval * 16, interval)))
            elif done == 0:
                err_streak = 0
                sleep_fn(min(interval, idle_cap))
            else:
                err_streak = 0
    except KeyboardInterrupt:
        log(f"已手动停止挂机（共进入 {round_no} 轮），本次挂机结束")
        raise
    finally:
        _set_console_title("美的送货检验 · 运行日志")


def run_parallel_fill(config, targets, args):
    """并行填表入口（args.parallel_tabs > 1）：一次性运行或挂机循环。返回是否全部组织无异常。"""
    tabs = clamp_parallel_tabs(getattr(args, "parallel_tabs", PARALLEL_TABS_DEFAULT))
    args.parallel_tabs = tabs
    log(f"并行标签页: {tabs} 个（同一 Chrome 多专用标签页，按组织和物料共享认领任务）")
    _log_parallel_targets_preamble(config, targets)
    pool = ParallelFillPool(tabs, targets, config, args)
    stop_evt = threading.Event()
    handle = None
    try:
        pool.start()
        handle = start_progress("美的质检 · 并行填表进度", pool.progress.snapshot, stop_evt)
        if getattr(args, "loop", False):
            run_parallel_loop(pool, config, targets, args)
            return True
        summary = pool.run_round()
        ok, _done = _summary_ok_done(summary)
        log_parallel_summary(summary, final=True)
        return ok
    finally:
        stop_evt.set()
        if handle is not None:
            handle.stop()
        pool.close()