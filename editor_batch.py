# -*- coding: utf-8 -*-
"""规格编辑器后台任务模块：midea_inspection 子进程调用、并行批次拉取与进程清理。
从原单文件 spec_editor.py 拆分而来；对外仍由 spec_editor.py 统一导出。"""
import json, os, queue, subprocess, sys, tempfile, threading, time
from pathlib import Path
from editor_core import (
    normalize_delivery_status,
)

def inspection_exe_candidates():
    """拉取平台组织时要调用的 midea_inspection.exe（.py 开发模式）候选位置。"""
    cands = []
    env = (os.environ.get("MIDEA_INSPECTION_EXE") or "").strip()
    if env:
        cands.append(Path(env))
    if getattr(sys, "frozen", False):
        cands.append(Path(sys.executable).resolve().parent / "midea_inspection.exe")
    else:
        here = Path(__file__).resolve().parent
        cands += [here / "midea_inspection.exe", here.parent / "dist" / "midea_inspection.exe"]
    return cands


def resolve_inspection_command():
    """返回 (命令前缀 list, 目标路径说明)；找不到时返回 (None, 错误说明)。
    环境变量 MIDEA_INSPECTION_EXE 可指向 exe；在源码模式下也可指向 .py 脚本用于测试。"""
    for c in inspection_exe_candidates():
        if not c.is_file():
            continue
        if c.suffix.lower() == ".py":
            if getattr(sys, "frozen", False):
                continue
            return [sys.executable, str(c)], str(c)
        return [str(c)], str(c)
    return None, (
        "找不到 midea_inspection.exe。\n\n"
        "请把 spec_editor.exe 与 midea_inspection.exe 放在同一文件夹后再试；\n"
        "或用环境变量 MIDEA_INSPECTION_EXE 指定 midea_inspection.exe 的完整路径。"
    )


# ---------------------------------------------------------------- 后台任务 / 外部命令公共封装

_ACTIVE_LOCK = threading.Lock()
_ACTIVE_PROCS = set()
_ACTIVE_JOBS = set()


def _kill_proc(proc):
    """终止子进程（Windows 下连同 PyInstaller 引导器派生的子进程一起结束：taskkill /T）。"""
    if proc is None:
        return
    try:
        if proc.poll() is not None:
            return
    except Exception:
        pass
    if os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                timeout=6, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
            )
        except (OSError, subprocess.SubprocessError):
            pass
    try:
        if proc.poll() is None:
            proc.kill()
    except OSError:
        pass
    try:
        proc.wait(timeout=3)
    except (OSError, subprocess.TimeoutExpired):
        pass


def terminate_active_inspection_procs():
    """终止本进程启动且仍在运行的所有 midea_inspection 子进程（关闭编辑器时调用）。返回终止数量。"""
    with _ACTIVE_LOCK:
        procs = list(_ACTIVE_PROCS)
    for proc in procs:
        _kill_proc(proc)
    return len(procs)


def cancel_all_background_jobs():
    """取消所有登记在册的后台任务（置位取消事件；子进程由任务内轮询负责终止）。"""
    with _ACTIVE_LOCK:
        jobs = list(_ACTIVE_JOBS)
    for job in jobs:
        try:
            job.cancel()
        except Exception:
            pass


class BackgroundJob:
    """后台线程任务 + Tk after 轮询的公共封装（替代各窗口重复的 queue + after 轮询）。
    fn(cancel_event) 在后台线程执行；抛异常走 on_error，cancel() 置位取消事件后走 on_cancel；
    子进程类任务在 fn 内部轮询 cancel_event 并终止子进程。回调均在 Tk 主线程执行。"""

    def __init__(self, widget, fn, on_done=None, on_error=None, on_cancel=None, interval_ms=120):
        self.widget = widget
        self.on_done = on_done
        self.on_error = on_error
        self.on_cancel = on_cancel
        self.cancel_event = threading.Event()
        self._q = queue.Queue()
        self._finished = False
        self._after_id = None
        with _ACTIVE_LOCK:
            _ACTIVE_JOBS.add(self)

        def runner():
            try:
                res = fn(self.cancel_event)
            except Exception as exc:   # 后台任务边界：异常交回主线程展示，同时写诊断日志
                if self.cancel_event.is_set():
                    self._q.put(("cancelled", None))
                else:
                    try:
                        from midea_core.console import record_error as _record_err
                        _record_err("后台任务失败", exc)
                    except Exception:
                        pass
                    self._q.put(("err", str(exc) or type(exc).__name__))
            else:
                if self.cancel_event.is_set():
                    self._q.put(("cancelled", None))
                else:
                    self._q.put(("ok", res))

        threading.Thread(target=runner, daemon=True).start()
        try:
            self._after_id = widget.after(interval_ms, self._poll)
        except Exception:
            self._finished = True
            with _ACTIVE_LOCK:
                _ACTIVE_JOBS.discard(self)

    @property
    def busy(self):
        return not self._finished

    def cancel(self):
        self.cancel_event.set()

    def _poll(self):
        self._after_id = None
        if self._finished:
            return
        try:
            if not self.widget.winfo_exists():
                self._finish()
                return
        except Exception:
            self._finish()
            return
        try:
            kind, data = self._q.get_nowait()
        except queue.Empty:
            try:
                self._after_id = self.widget.after(120, self._poll)
            except Exception:
                self._finish()
            return
        self._finish()
        if kind == "ok":
            if self.on_done:
                self.on_done(data)
        elif kind == "err":
            if self.on_error:
                self.on_error(data)
        else:
            if self.on_cancel:
                self.on_cancel()

    def _finish(self):
        self._finished = True
        with _ACTIVE_LOCK:
            _ACTIVE_JOBS.discard(self)


def _run_inspection_json(build_args, timeout, cancel_event, action_label, timeout_msg):
    """运行 midea_inspection.exe 只读命令，轮询等待退出并支持取消/超时终止子进程。
    返回 (returncode, payload_or_None, 合并输出尾部)。结果文件由 build_args(tmp_path) 指定。"""
    cmd, target = resolve_inspection_command()
    if not cmd:
        raise RuntimeError(target)
    fd, tmp = tempfile.mkstemp(prefix="midea_cli_", suffix=".json")
    os.close(fd)
    try:
        os.unlink(tmp)
    except OSError:
        pass
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000) if os.name == "nt" else 0
    out_f = tempfile.TemporaryFile()
    err_f = tempfile.TemporaryFile()
    proc = None
    try:
        try:
            proc = subprocess.Popen(
                cmd + list(build_args(tmp)),
                stdin=subprocess.DEVNULL, stdout=out_f, stderr=err_f,
                env=env, cwd=str(Path(target).resolve().parent), creationflags=flags,
            )
        except OSError as exc:
            raise RuntimeError(f"无法启动 midea_inspection.exe：{exc}")
        with _ACTIVE_LOCK:
            _ACTIVE_PROCS.add(proc)
        try:
            deadline = time.monotonic() + timeout
            while True:
                if cancel_event is not None and cancel_event.is_set():
                    _kill_proc(proc)
                    raise RuntimeError(f"已取消{action_label}。")
                if proc.poll() is not None:
                    break
                if time.monotonic() >= deadline:
                    _kill_proc(proc)
                    raise RuntimeError(timeout_msg)
                time.sleep(0.08)
            rc = proc.returncode
        finally:
            with _ACTIVE_LOCK:
                _ACTIVE_PROCS.discard(proc)
        out_f.seek(0)
        err_f.seek(0)
        merged = (out_f.read().decode("utf-8", "replace") + "\n"
                  + err_f.read().decode("utf-8", "replace")).strip()
        payload = None
        if os.path.isfile(tmp):
            try:
                payload = json.loads(Path(tmp).read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                raise RuntimeError(f"读取{action_label}结果失败：{exc}")
        return rc, payload, merged
    finally:
        if proc is not None:
            try:
                if proc.poll() is None:
                    _kill_proc(proc)
            except Exception:
                pass
        for f in (out_f, err_f):
            try:
                f.close()
            except Exception:
                pass
        try:
            if os.path.exists(tmp):
                os.unlink(tmp)
        except OSError:
            pass


def fetch_platform_orgs_via_inspection(timeout=300, cancel_event=None):
    """调用 midea_inspection.exe --dump-orgs <临时文件> 只读拉取平台库存组织列表。
    成功返回 payload dict（fetched_at / count / orgs）；失败抛 RuntimeError（含可读原因与输出尾部）。
    cancel_event（threading.Event）置位时终止子进程并抛 RuntimeError("已取消…")。"""
    rc, payload, merged = _run_inspection_json(
        lambda tmp: ["--dump-orgs", tmp], timeout, cancel_event, "拉取平台库存组织",
        f"拉取超时（{timeout} 秒）。请确认 Chrome 能正常打开且网络可达 GSC，然后重试。",
    )
    if rc != 0 or not isinstance(payload, dict):
        lines = [ln for ln in merged.splitlines() if ln.strip()][-8:]
        raise RuntimeError(
            f"midea_inspection.exe 拉取失败（退出码 {rc}）。"
            + ("\n\n" + "\n".join(lines) if lines else "\n\n（无输出）")
        )
    orgs = payload.get("orgs")
    if not isinstance(orgs, list) or not orgs:
        raise RuntimeError("midea_inspection.exe 返回的库存组织列表为空。")
    return payload


def executable_orgs_for_set(config, set_name):
    """返回 [(org_code, org_name)]：配置中映射到该脚本集、且非不执行的组织（按配置顺序）。"""
    out = []
    for org, info in ((config or {}).get("orgs") or {}).items():
        info = info or {}
        if info.get("skip") or info.get("set") != set_name:
            continue
        out.append((org, str(info.get("name") or "").strip()))
    return out


def normalize_org_code(value):
    """库存组织编码规范化：去首尾空白、转大写，缺 INV_ 前缀时补上；空值返回 ''。"""
    s = (value or "").strip().upper()
    if not s:
        return ""
    return s if s.startswith("INV_") else "INV_" + s


def open_inspection_via_inspection(org_code, item_code, timeout=300, delivery_status="OPEN", cancel_event=None):
    """调用同目录 midea_inspection.exe --open-inspection 只读打开某物料检验表页（不填值、不提交）。
    delivery_status 为查询页定位时恢复的送货单状态（OPEN/CLOSED/CANCEL 或 打开/关闭/取消，默认 OPEN）；
    主程序在状态=OPEN 且查询页无数据时会自动改用 CLOSED 再查一次（结果里 statusFallback/notFound/
    triedStatuses 标明回退与各状态命中数）。
    成功或业务失败都返回结果 dict（ok / method / org / item / url / deliveryNumber / qmsNumber /
    deliveryStatus / deliveryStatusLabel / triedStatuses / statusFallback / notFound / error）；
    找不到 exe、进程崩溃、超时、被取消、结果无法读取等抛 RuntimeError（附输出尾部）。"""
    status_code = normalize_delivery_status(delivery_status)
    rc, payload, merged = _run_inspection_json(
        lambda tmp: ["--org", org_code, "--open-inspection", item_code,
                     "--open-status", status_code, "--open-result", tmp],
        timeout, cancel_event, "打开检验表",
        f"打开检验表超时（{timeout} 秒）。请确认 Chrome 能正常打开且网络可达 GSC，然后重试。",
    )
    if not isinstance(payload, dict):
        lines = [ln for ln in merged.splitlines() if ln.strip()][-8:]
        raise RuntimeError(
            f"midea_inspection.exe 未能完成打开检验表（退出码 {rc}）。"
            + ("\n\n" + "\n".join(lines) if lines else "\n\n（无输出）")
        )
    return payload


def fetch_platform_items_via_inspection(org_code, item_code, timeout=120, cancel_event=None):
    """调用同目录 midea_inspection.exe --dump-items 只读拉取某物料检验表的计量检验项目与顺序。
    成功/业务失败都返回结果 dict（ok/org/item/fetched_at/method/url/deliveryNumber/qmsNumber/
    deliveryStatus/count/otherCount/headers/items/note/error）；
    找不到 exe、进程崩溃、超时、被取消、结果无法读取等抛 RuntimeError（附输出尾部）。
    只读：打开检验表页面读取表格，不填值、不提交、不写台账、不改配置。"""
    rc, payload, merged = _run_inspection_json(
        lambda tmp: ["--org", org_code, "--dump-items", item_code, "--items-result", tmp],
        timeout, cancel_event, "拉取平台计量项目",
        f"拉取平台计量项目超时（{timeout} 秒）。请确认 Chrome 能正常打开且网络可达 GSC，然后重试。",
    )
    if not isinstance(payload, dict):
        lines = [ln for ln in merged.splitlines() if ln.strip()][-8:]
        raise RuntimeError(
            f"midea_inspection.exe 未能拉取平台计量项目（退出码 {rc}）。"
            + ("\n\n" + "\n".join(lines) if lines else "\n\n（无输出）")
        )
    return payload


def fetch_platform_items_with_fallback(org_codes, item_code, timeout=120, cancel_event=None):
    """按 org_codes 顺序拉取同一物料的平台计量项目（单物料/子进程路径）。
    仅当前组织明确“没找到”（notFound）才继续查下一个关联组织；真实错误不跨组织回退。
    具体顺序回退/汇总规则见 midea_core.platform_items.run_with_org_fallback。"""
    from midea_core.platform_items import run_with_org_fallback

    def _fetch_one(org):
        return fetch_platform_items_via_inspection(
            org, item_code, timeout=timeout, cancel_event=cancel_event)

    return run_with_org_fallback(_fetch_one, org_codes, item_code, cancel_event=cancel_event)


# ---------------------------------------------------------------- 并行批量拉取（同 Chrome 多专用标签页）

ITEMS_PARALLEL_MIN = 1
ITEMS_PARALLEL_MAX = 10
ITEMS_PARALLEL_DEFAULT = 1
_BATCH_CANCEL_GRACE_SEC = 2.5


def _clamp_parallel_tabs(value, default=ITEMS_PARALLEL_DEFAULT):
    """把并行标签页数规范化到 1..10；非法值回落到默认值 1。"""
    try:
        n = int(value)
    except (TypeError, ValueError):
        n = default
    return max(ITEMS_PARALLEL_MIN, min(ITEMS_PARALLEL_MAX, n))


def split_batch_tasks(tasks, workers):
    """把批量任务轮转分片为最多 workers（1..10）个通道的初始子队列。
    实际并行拉取时另配共享队列与原子认领目录：各通道先做自己的初始分片，做完后再动态认领
    其它通道尚未开始的物料，先跑完的标签页会继续分担剩余任务而不是空闲退出。"""
    items = list(tasks or [])
    if not items:
        return []
    n = _clamp_parallel_tabs(workers, default=1)
    n = max(1, min(n, len(items)))
    return [items[i::n] for i in range(n)]


def _read_new_result_lines(result_file, offset):
    """从结果 JSONL 文件的 byte offset 起读取新增的完整行；未写完的半行留到下次轮询。
    返回 (lines, new_offset)。文件不存在或暂不可读时返回 ([], offset)。"""
    try:
        with open(result_file, "rb") as f:
            f.seek(offset)
            data = f.read()
    except OSError:
        return [], offset
    if not data:
        return [], offset
    end = data.rfind(b"\n")
    if end < 0:
        return [], offset
    complete = data[:end + 1]
    lines = [raw.decode("utf-8", "replace") for raw in complete.splitlines() if raw.strip()]
    return lines, offset + len(complete)


def _ensure_batch_chrome():
    """并行批次启动前只拉起/确认一次调试 Chrome，避免多个 worker 同时用同一 profile 启动冲突。"""
    from midea_core.browser import ensure_chrome
    ensure_chrome()


def run_batch_pull_workers(worker_specs, cancel_event=None):
    """同时启动多个只读批次 worker（midea_inspection --dump-items-batch），各自使用同一 Chrome
    里的独立专用标签页，并在本进程内统一处理超时/取消/收尾。
    worker_specs: [{"slot","jobs_file","result_file","cancel_file","tasks_count",
                    "queue_file","claim_dir","total_tasks"}]
    传入 queue_file/claim_dir 时各通道接入同一动态共享队列：做完自己的初始分片后继续认领
    其它通道尚未开始的物料，先跑完的标签页自动分担剩余任务，不提前关闭。
    返回 {"workers": [{"slot","rc","timed_out","output_tail"}]}；
    取消或启动失败抛 RuntimeError。结果文件由调用方轮询/清理，不在此处删除。"""
    specs = list(worker_specs or [])
    if not specs:
        raise RuntimeError("没有可启动的批量拉取任务。")
    cmd, target = resolve_inspection_command()
    if not cmd:
        raise RuntimeError(target)
    _ensure_batch_chrome()
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000) if os.name == "nt" else 0
    cwd = str(Path(target).resolve().parent)

    items = []
    cancel_started = None
    try:
        for spec in specs:
            slot = spec.get("slot", len(items) + 1)
            try:
                tasks_count = max(1, int(spec.get("tasks_count") or 1))
            except (TypeError, ValueError):
                tasks_count = 1
            out_f = tempfile.TemporaryFile()
            err_f = tempfile.TemporaryFile()
            args = ["--dump-items-batch", spec["jobs_file"],
                    "--batch-result", spec["result_file"],
                    "--batch-cancel", spec["cancel_file"]]
            if spec.get("queue_file") and spec.get("claim_dir"):
                args += ["--batch-queue", spec["queue_file"],
                         "--batch-claim-dir", spec["claim_dir"]]
            try:
                proc = subprocess.Popen(
                    cmd + args,
                    stdin=subprocess.DEVNULL, stdout=out_f, stderr=err_f,
                    env=env, cwd=cwd, creationflags=flags,
                )
            except OSError as exc:
                for f in (out_f, err_f):
                    try:
                        f.close()
                    except Exception:
                        pass
                raise RuntimeError(f"无法启动批量拉取进程：{exc}")
            with _ACTIVE_LOCK:
                _ACTIVE_PROCS.add(proc)
            try:
                total_tasks = max(tasks_count, int(spec.get("total_tasks") or tasks_count))
            except (TypeError, ValueError):
                total_tasks = tasks_count
            items.append({
                "slot": slot, "proc": proc, "out": out_f, "err": err_f,
                "cancel_file": spec.get("cancel_file", ""),
                "timed_out": False,
                # 动态分担时快通道可能处理超过自己初始分片数量的任务，超时按全批次规模兜底
                "deadline": time.monotonic() + max(300.0, 150.0 * total_tasks + 90.0),
            })

        while True:
            now = time.monotonic()
            if cancel_event is not None and cancel_event.is_set():
                if cancel_started is None:
                    cancel_started = now
                    for item in items:
                        cf = item.get("cancel_file")
                        if not cf:
                            continue
                        try:
                            Path(cf).write_text("cancel", encoding="utf-8")
                        except OSError:
                            pass
                if now - cancel_started >= _BATCH_CANCEL_GRACE_SEC:
                    for item in items:
                        p = item["proc"]
                        if p.poll() is None:
                            _kill_proc(p)
                    break
            alive = False
            for item in items:
                p = item["proc"]
                if p.poll() is None:
                    alive = True
                    if not item["timed_out"] and now >= item["deadline"]:
                        item["timed_out"] = True
                        _kill_proc(p)
            if not alive:
                break
            time.sleep(0.08)

        workers = []
        cancel_requested = cancel_event is not None and cancel_event.is_set()
        for item in items:
            p = item["proc"]
            rc = p.poll()
            merged = ""
            for f in (item["out"], item["err"]):
                try:
                    f.seek(0)
                    merged += f.read().decode("utf-8", "replace") + "\n"
                except Exception:
                    pass
            tail = merged.strip()[-800:]
            workers.append({
                "slot": item["slot"], "rc": rc,
                "timed_out": bool(item["timed_out"]), "output_tail": tail,
            })
        if cancel_requested:
            raise RuntimeError("已取消批量拉取。")
        return {"workers": workers}
    finally:
        for item in items:
            p = item["proc"]
            try:
                if p.poll() is None:
                    _kill_proc(p)
            except Exception:
                pass
            with _ACTIVE_LOCK:
                _ACTIVE_PROCS.discard(p)
            for f in (item["out"], item["err"]):
                try:
                    f.close()
                except Exception:
                    pass
