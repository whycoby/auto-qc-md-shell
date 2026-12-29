# -*- coding: utf-8 -*-
"""v14：5 标签页并行拉取时，先跑完的标签页动态分担剩余任务（共享队列 + 原子认领）自检。"""
from .common import *
from .common import TMP
import subprocess
import threading


def test_v14_dynamic_work_stealing():
    """编辑器批量拉取动态分担：共享队列、原子认领、快通道抢占慢通道未开始任务、跨进程不重复。"""
    from midea_core import cli as cli_mod
    from .group_v11 import _make_batch_panel, _make_batch_app, _FakeBGJob

    # 1) 原子认领：同一任务只能被一个通道认领；超时残留锁可被重新认领
    cdir = TMP / "v14_claim_basic"
    if cdir.exists():
        shutil.rmtree(cdir)
    first = cli_mod._batch_claim_task(str(cdir), 0, 1)
    second = cli_mod._batch_claim_task(str(cdir), 0, 2)
    claim_file = cdir / "00000.claim"
    info = json.loads(claim_file.read_text(encoding="utf-8")) if claim_file.exists() else {}
    check("原子认领：同一任务仅首个通道认领成功，锁文件记录通道与进程信息",
          first is True and second is False and info.get("slot") == 1 and info.get("pid"),
          f"first={first} second={second} info={info}")
    old = time.time() - 1000
    os.utime(claim_file, (old, old))
    reclaimed = cli_mod._batch_claim_task(str(cdir), 0, 3, stale_s=300.0)
    info2 = json.loads(claim_file.read_text(encoding="utf-8"))
    check("残留认领锁超过时限后可被其它通道抢占重试（避免通道崩溃漏任务）",
          reclaimed is True and info2.get("slot") == 3, f"reclaimed={reclaimed} info={info2}")

    # 2) 单通道做完自己的分片后继续认领其它通道任务，直到全部认领完
    tasks = [{"item": f"M{i}", "org_chain": [f"INV_{i % 3}"]} for i in range(7)]
    chunks = se.split_batch_tasks(tasks, 3)
    cdir2 = TMP / "v14_claim_single"
    if cdir2.exists():
        shutil.rmtree(cdir2)
    got = list(cli_mod._iter_batch_claimable_tasks(chunks[0], tasks, str(cdir2), 1))
    got2 = list(cli_mod._iter_batch_claimable_tasks(chunks[1], tasks, str(cdir2), 2))
    check("快通道做完自己的轮转分片后自动分担剩余任务，慢通道不重复处理",
          [t["item"] for t in got] == [f"M{i}" for i in (0, 3, 6, 1, 2, 4, 5)]
          and got2 == []
          and len(list(cdir2.glob("*.claim"))) == 7,
          f"got={[t['item'] for t in got]} got2={[t['item'] for t in got2]}")

    # 3) 取消/停止时不会再多认领下一个任务
    cdir3 = TMP / "v14_claim_cancel"
    if cdir3.exists():
        shutil.rmtree(cdir3)
    state = {"n": 0}

    def _cancel_after_three():
        state["n"] += 1
        return state["n"] > 3

    got_cancel = list(cli_mod._iter_batch_claimable_tasks(
        tasks, tasks, str(cdir3), 1, cancelled=_cancel_after_three))
    check("取消后不再认领新任务（只处理已认领的前 3 项）",
          len(got_cancel) == 3 and len(list(cdir3.glob("*.claim"))) == 3,
          f"got={len(got_cancel)} claims={len(list(cdir3.glob('*.claim')))}")

    # 4) 线程并发竞争认领 24 个任务：覆盖全部且无重复
    race_dir = TMP / "v14_claim_race"
    if race_dir.exists():
        shutil.rmtree(race_dir)
    race_tasks = [{"item": f"R{i:02d}", "org_chain": ["INV_A"]} for i in range(24)]
    race_chunks = se.split_batch_tasks(race_tasks, 4)
    barrier = threading.Barrier(4)

    def _race(slot, chunk):
        barrier.wait(timeout=3)
        return [t["item"] for t in cli_mod._iter_batch_claimable_tasks(
            chunk, race_tasks, str(race_dir), slot)]

    outs = []
    ths = [threading.Thread(target=lambda s=s, c=c: outs.append(_race(s, c)))
           for s, c in enumerate(race_chunks, 1)]
    for th in ths:
        th.start()
    for th in ths:
        th.join(timeout=5)
    flat = [x for group in outs for x in group]
    check("多通道并发原子认领：任务全部覆盖且无重复",
          len(flat) == 24 and sorted(flat) == sorted(t["item"] for t in race_tasks)
          and not any(th.is_alive() for th in ths),
          f"len={len(flat)} uniq={len(set(flat))}")

    # 5) 编辑器启动并行批次时写出共享队列 jobs_all.json 与 claims 目录，并传给各通道
    statuses = []
    app = _make_batch_app(statuses, materials={f"M{i}": {"mode": "fill"} for i in range(7)})
    p = _make_batch_panel(app, org="INV_C", orgs=[("INV_C", "C厂")], parallel=3, archive_file=TMP / "v14_arch.json")
    old_bg = se.BackgroundJob
    se.BackgroundJob = _FakeBGJob
    try:
        _FakeBGJob.last = None
        p._start_batch_pull([("INV_C", f"M{i}") for i in range(7)], "unarchived")
        specs = list(p._batch_worker_specs)
        shared_tasks = json.loads(Path(specs[0]["queue_file"]).read_text(encoding="utf-8"))["tasks"]
        flat_specs = [t["item"] for sp in specs
                      for t in json.loads(Path(sp["jobs_file"]).read_text(encoding="utf-8"))["tasks"]]
        check("编辑器并行批次写出全量共享队列与认领目录，并随通道参数下发",
              len(specs) == 3
              and [t["item"] for t in shared_tasks] == [f"M{i}" for i in range(7)]
              and sorted(flat_specs) == sorted(f"M{i}" for i in range(7))
              and all(sp.get("queue_file") and sp.get("claim_dir") and sp.get("total_tasks") == 7 for sp in specs)
              and Path(specs[0]["claim_dir"]).is_dir()
              and len({sp["queue_file"] for sp in specs}) == 1
              and len({sp["claim_dir"] for sp in specs}) == 1,
              f"specs={specs}")
        wd = p.batch_workdir
        p._finish_batch("cancelled", detail="测试收尾")
        check("动态共享队列模式取消收尾后清理临时目录",
              not Path(wd).exists() and p.batch_stats is None,
              f"wd={wd}")
    finally:
        se.BackgroundJob = old_bg

    # 6) 批次管理器真实启动子进程时把 --batch-queue / --batch-claim-dir 传给 CLI
    script = TMP / "v14_fake_worker.py"
    script.write_text(
        "import argparse, json\n"
        "from pathlib import Path\n"
        "ap = argparse.ArgumentParser()\n"
        "for name in ('--dump-items-batch', '--batch-result', '--batch-cancel', '--batch-queue', '--batch-claim-dir'):\n"
        "    ap.add_argument(name, default='')\n"
        "a = ap.parse_args()\n"
        "Path(a.batch_result + '.args.json').write_text(json.dumps(vars(a), ensure_ascii=False), encoding='utf-8')\n",
        encoding="utf-8")
    wd = TMP / "v14_worker_args"
    if wd.exists():
        shutil.rmtree(wd)
    wd.mkdir(parents=True)
    jf, rf, cf = wd / "jobs_1.json", wd / "result_1.jsonl", wd / "cancel_1.flag"
    qf, cd = wd / "jobs_all.json", wd / "claims"
    cd.mkdir()
    jf.write_text(json.dumps({"tasks": [{"org_chain": ["INV_A"], "item": "M1"}]}), encoding="utf-8")
    qf.write_text(json.dumps({"tasks": [{"org_chain": ["INV_A"], "item": "M1"}]}), encoding="utf-8")
    rf.write_text("", encoding="utf-8")
    orig_resolve = se.resolve_inspection_command
    orig_chrome = se._ensure_batch_chrome
    se.resolve_inspection_command = lambda: ([sys.executable, str(script)], str(script))
    se._ensure_batch_chrome = lambda: None
    try:
        spec = {"slot": 1, "jobs_file": str(jf), "result_file": str(rf), "cancel_file": str(cf),
                "tasks_count": 1, "queue_file": str(qf), "claim_dir": str(cd), "total_tasks": 1}
        out = se.run_batch_pull_workers([spec], cancel_event=threading.Event())
        rec = json.loads(Path(str(rf) + ".args.json").read_text(encoding="utf-8"))
        workers = out.get("workers") or []
        check("批次管理器向每个通道传递共享队列与认领目录参数并正常回收",
              len(workers) == 1 and workers[0]["rc"] == 0
              and rec.get("batch_queue") == str(qf) and rec.get("batch_claim_dir") == str(cd),
              f"workers={workers} rec={rec}")
    finally:
        se.resolve_inspection_command = orig_resolve
        se._ensure_batch_chrome = orig_chrome

    # 7) CLI 参数、worker 接入共享队列函数、文档说明
    ap = cli_mod._build_arg_parser()
    args = ap.parse_args(["--dump-items-batch", "jobs.json", "--batch-result", "out.jsonl",
                          "--batch-queue", "jobs_all.json", "--batch-claim-dir", "claims"])
    src_worker = inspect.getsource(cli_mod._run_dump_items_batch)
    src_mgr = inspect.getsource(se.run_batch_pull_workers)
    check("CLI 新增 --batch-queue/--batch-claim-dir 参数并在批次 worker 循环中按认领结果处理",
          args.batch_queue == "jobs_all.json" and args.batch_claim_dir == "claims"
          and "--batch-queue" in cli_mod.CLI_OPTION_NAMES
          and "--batch-claim-dir" in cli_mod.CLI_OPTION_NAMES
          and "_iter_batch_claimable_tasks" in src_worker
          and "cancelled=_cancelled" in src_worker
          and "已处理 {processed}" in src_worker
          and "--batch-queue" in src_mgr and "--batch-claim-dir" in src_mgr
          and "先跑完的标签页会继续分担剩余任务" in inspect.getsource(se.split_batch_tasks),
          "cli.py / spec_editor.py")

    # 8) 跨进程真实验证：1 号通道先做完自己的分片后，趁 2/3 号通道还没开始，
    #    通过同一认领目录把它们的任务全部分担掉（使用真实 cli._iter_batch_claimable_tasks）。
    mp_dir = TMP / "v14_multiproc"
    if mp_dir.exists():
        shutil.rmtree(mp_dir)
    mp_dir.mkdir(parents=True)
    mp_tasks = [{"item": f"P{i}", "org_chain": ["INV_A"]} for i in range(12)]
    mp_chunks = se.split_batch_tasks(mp_tasks, 3)
    shared_path = mp_dir / "jobs_all.json"
    shared_path.write_text(json.dumps({"tasks": mp_tasks}, ensure_ascii=False), encoding="utf-8")
    claims = mp_dir / "claims"
    claims.mkdir()
    child_code = (
        "import json, sys, time\n"
        "from pathlib import Path\n"
        "root, slot, shared_path, claims, own_path, out_path, gate, ready = sys.argv[1:9]\n"
        "sys.path.insert(0, root)\n"
        "from midea_core import cli\n"
        "own = json.loads(Path(own_path).read_text(encoding='utf-8'))['tasks']\n"
        "shared = json.loads(Path(shared_path).read_text(encoding='utf-8'))['tasks']\n"
        "Path(ready).write_text('1', encoding='utf-8')\n"
        "while not Path(gate).exists():\n"
        "    time.sleep(0.005)\n"
        "if str(slot) != '1':\n"
        "    time.sleep(0.4)\n"
        "with open(out_path, 'w', encoding='utf-8', newline='\\n') as f:\n"
        "    for t in cli._iter_batch_claimable_tasks(own, shared, claims, int(slot)):\n"
        "        time.sleep(0.004)\n"
        "        f.write(json.dumps([int(slot), t['item']], ensure_ascii=False) + '\\n')\n"
        "        f.flush()\n")
    child = mp_dir / "worker_sim.py"
    child.write_text(child_code, encoding="utf-8")
    root_dir = str(HERE)
    gate = mp_dir / "gate"
    procs = []
    try:
        for slot in (1, 2, 3):
            own_path = mp_dir / f"own_{slot}.json"
            own_path.write_text(json.dumps({"tasks": mp_chunks[slot - 1]}, ensure_ascii=False), encoding="utf-8")
            procs.append(subprocess.Popen(
                [sys.executable, str(child), root_dir, str(slot), str(shared_path), str(claims),
                 str(own_path), str(mp_dir / f"out_{slot}.jsonl"), str(gate), str(mp_dir / f"ready_{slot}")],
                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE))
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if all((mp_dir / f"ready_{s}").exists() for s in (1, 2, 3)):
                break
            time.sleep(0.02)
        gate.write_text("go", encoding="utf-8")
        for proc in procs:
            proc.wait(timeout=15)
        outs = {}
        for slot in (1, 2, 3):
            lines = (mp_dir / f"out_{slot}.jsonl").read_text(encoding="utf-8").splitlines()
            outs[slot] = [json.loads(ln) for ln in lines if ln.strip()]
        flat_mp = [x[1] for s in (1, 2, 3) for x in outs[s]]
        check("跨进程动态分担：1 号标签页跑完自己的分片后把另外两个标签页的任务全部认领完成，全量不重不漏",
              all(p.returncode == 0 for p in procs)
              and sorted(flat_mp) == sorted(t["item"] for t in mp_tasks)
              and len(flat_mp) == 12
              and len(outs[1]) == 12 and len(outs[2]) == 0 and len(outs[3]) == 0,
              f"codes={[p.returncode for p in procs]} counts={[len(outs[s]) for s in (1, 2, 3)]} flat={sorted(flat_mp)}")
    finally:
        for proc in procs:
            if proc.poll() is None:
                proc.kill()