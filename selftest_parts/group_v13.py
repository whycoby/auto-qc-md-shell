# -*- coding: utf-8 -*-
"""v13：5 标签页批量拉取实跑期间完成的性能/代码质量优化自检。"""
from .common import *
from .common import TMP
import sqlite3


def test_v13_pull_perf_and_code_quality():
    """历史索引缓存、检验表条件就绪、批量存档合并与状态去重。"""
    from midea_core import platform_items
    from midea_core import editor_archive as ea
    from .group_v11 import _make_batch_panel, _make_batch_app, _append_result_lines, _FakeBGJob

    # 1) Chrome 历史索引缓存：同一进程内多物料只读一次 History 数据库
    hist_dir = TMP / "v13_history"
    hist_dir.mkdir(parents=True, exist_ok=True)
    db = hist_dir / "History"
    if db.exists():
        db.unlink()
    con = sqlite3.connect(str(db))
    try:
        con.execute("CREATE TABLE urls (url TEXT, last_visit_time INTEGER)")
        url1 = ("https://gsc.midea.com/gn/gsc.html#/qualityManagement/ShipmentInspection?"
                "itemCode=123456&organizationCode=X01&barcodeNumber=BC1&deliveryHeaderId=7")
        url2 = ("https://gsc.midea.com/gn/gsc.html#/qualityManagement/ShipmentInspection?"
                "itemCode=654321&organizationCode=X02&barcodeNumber=BC2&deliveryHeaderId=8")
        con.execute("INSERT INTO urls VALUES (?, ?)", (url1, 13300000000000000))
        con.execute("INSERT INTO urls VALUES (?, ?)", (url2, 13300000000000001))
        con.commit()
    finally:
        con.close()

    old_cands = mi_history.chrome_history_db_candidates
    old_sqlite = mi_history._history_rows_via_sqlite
    old_ttl = mi_history._HISTORY_CACHE_TTL
    old_env = os.environ.pop("MIDEA_HISTORY_CACHE_TTL", None)
    calls = {"n": 0}

    def _counting_rows(path):
        calls["n"] += 1
        return old_sqlite(path)

    mi_history.chrome_history_db_candidates = lambda **kw: [db]
    mi_history._history_rows_via_sqlite = _counting_rows
    mi_history.clear_history_cache()
    try:
        mi_history.set_history_cache_ttl(300)
        h1 = mi_history.find_inspection_url_in_history("123456", "INV_X01")
        h1b = mi_history.find_inspection_url_in_history("123456", "INV_X01")
        hm = mi_history.find_inspection_url_in_history("654321", "INV_X02")
        hnone = mi_history.find_inspection_url_in_history("123456", "INV_X07")
        check("历史索引进程内缓存：同一进程多次查询只读一次 History 数据库",
              h1 and h1.get("org") == "INV_X01" and h1.get("barcodes") == "BC1"
              and h1b and h1b.get("url") == h1.get("url") and hm and hm.get("item") == "654321"
              and hnone is None and calls["n"] == 1
              and "_visit" not in h1 and "_scan" not in h1,
              f"calls={calls['n']} h1={h1}")
        mi_history.set_history_cache_ttl(0)
        h2 = mi_history.find_inspection_url_in_history("123456", "INV_X01")
        check("历史缓存 TTL=0 时即时读取（便于测试/排障）",
              h2 and h2.get("item") == "123456" and calls["n"] == 2, f"calls={calls['n']}")
    finally:
        mi_history.clear_history_cache()
        mi_history.chrome_history_db_candidates = old_cands
        mi_history._history_rows_via_sqlite = old_sqlite
        mi_history.set_history_cache_ttl(old_ttl)
        if old_env is not None:
            os.environ["MIDEA_HISTORY_CACHE_TTL"] = old_env

    # 2) 检验表打开去掉固定 1200ms 等待，改条件就绪 + 短轮询
    pi_src = inspect.getsource(platform_items)
    check("检验表打开改为表格就绪短轮询（去掉固定 1200ms 等待）",
          "wait_for_timeout(1200)" not in pi_src
          and "_INSPECTION_READY_JS" in pi_src
          and "_wait_inspection_table_ready" in pi_src
          and "wait_for_timeout(150)" in pi_src
          and "poll_ms=120" in pi_src,
          "platform_items.py")

    # 3) 批量结果延迟合并写存档：只更新内存缓存，刷盘节流 1.5 秒/末尾强制
    arch = TMP / "v13_batch_archive.json"
    if arch.exists():
        arch.unlink()

    class _FakeApp:
        current_mat = None

        def __init__(self):
            self.refreshed = []

        def _refresh_material_row(self, code):
            self.refreshed.append(code)

    panel = object.__new__(se.ItemsPanel)
    panel.app = _FakeApp()
    panel.archive_file = lambda: arch
    panel.cache = {}
    panel.from_src = {}
    panel.archive_err = {}
    panel._batch_pending_save = []
    panel._batch_archive_last_flush = time.monotonic()
    p1 = {"ok": True, "org": "INV_A", "item": "M1", "fetched_at": "2026-12-24 15:00:00",
          "headers": list(se.PLATFORM_ITEM_HEADERS), "items": [{"row": 1, "cells": ["x"] * 18}]}
    p2 = dict(p1, item="M2")
    panel.remember_platform(("INV_A", "M1"), p1, defer_save=True)
    panel.remember_platform(("INV_A", "M2"), p2, defer_save=True)
    check("批量成功结果默认只进内存缓存与待写队列，不逐条落盘",
          panel.cache.get(("INV_A", "M1")) is p1 and len(panel._batch_pending_save) == 2
          and not se.items_archive_entries(arch),
          f"pending={len(panel._batch_pending_save)}")
    panel._batch_archive_last_flush = time.monotonic()
    w0 = panel._flush_batch_archive(force=False)
    check("批量存档刷盘按 1.5 秒节流（未到间隔不落盘）",
          w0 == 0 and len(panel._batch_pending_save) == 2 and not se.items_archive_entries(arch),
          f"w0={w0} entries={len(se.items_archive_entries(arch))}")
    w1 = panel._flush_batch_archive(force=True)
    entries = {k for o, i, _ in se.items_archive_entries(arch) for k in [(o, i)]}
    check("批量存档一次合并写入全部待写项（末尾强制刷新）",
          w1 == 2 and entries == {("INV_A", "M1"), ("INV_A", "M2")}
          and panel._batch_pending_save == [] and not panel.archive_err,
          f"w1={w1} entries={entries} err={panel.archive_err}")
    check("批量写存档成功后再刷新当前物料行，不改变内存缓存",
          panel.cache.get(("INV_A", "M1")) is p1 and se.items_archive_load(arch, "INV_A", "M1") is not None,
          str(se.items_archive_load(arch, "INV_A", "M1"))[:60])
    bad_dir = TMP / "v13_bad_archive_dir"
    bad_dir.mkdir(exist_ok=True)
    panel_bad = object.__new__(se.ItemsPanel)
    panel_bad.app = _FakeApp()
    panel_bad.archive_file = lambda: bad_dir
    panel_bad.cache = {}
    panel_bad.from_src = {}
    panel_bad.archive_err = {}
    panel_bad._batch_pending_save = []
    panel_bad._batch_archive_last_flush = time.monotonic()
    panel_bad.remember_platform(("INV_A", "M9"), p1, defer_save=True)
    w_bad = panel_bad._flush_batch_archive(force=True)
    check("批量写存档失败只记 archive_err，内存缓存仍可用",
          w_bad == 0 and ("INV_A", "M9") in panel_bad.archive_err
          and panel_bad.cache.get(("INV_A", "M9")) is p1 and panel_bad._batch_pending_save == [],
          f"w_bad={w_bad} err={panel_bad.archive_err}")

    # 3b) 存档读取按文件 stat 缓存解析结果，写入后自动刷新；返回副本避免调用方污染缓存
    arch_cache = TMP / "v13_archive_read_cache.json"
    if arch_cache.exists():
        arch_cache.unlink()
    ea.clear_archive_read_cache()
    se.items_archive_save(arch_cache, "INV_A", "M1", p1)
    got1 = se.items_archive_load(arch_cache, "INV_A", "M1")
    cache_ok = bool(getattr(ea, "_ARCHIVE_READ_CACHE", {}))
    got1["items"].clear()
    got2 = se.items_archive_load(arch_cache, "INV_A", "M1")
    se.items_archive_save(arch_cache, "INV_A", "M1", p2)
    got3 = se.items_archive_load(arch_cache, "INV_A", "M1")
    check("存档只读缓存按 stat 复用、写入自动失效，并返回副本防污染",
          cache_ok and got2 and len(got2.get("items") or []) == 1
          and got3 and got3.get("item") == "M2"
          and se.items_archive_entries(arch_cache),
          f"cache={cache_ok} got2={bool(got2)} got3_item={(got3 or {}).get('item')}")
    ea.clear_archive_read_cache()
    src_apply = inspect.getsource(se.ItemsPanel._apply_batch_result)
    check("批量结果应用缓存已知 key 集合并延迟写存档",
          "_batch_known_keys" in src_apply and "defer_save=True" in src_apply
          and "items_archive_save(" not in src_apply)

    # 4) 轮询无新结果时不重复刷新状态栏；批处理结果仍正确入档
    statuses = []
    fake_app2 = _make_batch_app(statuses, materials={"M3": {"mode": "fill"}, "M1": {"mode": "fill"}})
    arch2 = TMP / "v13_batch_archive2.json"
    fake = _make_batch_panel(fake_app2, org="INV_C", orgs=[("INV_C", "C厂")], parallel=2, archive_file=arch2)
    old_bg = se.BackgroundJob
    se.BackgroundJob = _FakeBGJob
    try:
        _FakeBGJob.last = None
        fake.pull_unarchived_clicked()
        specs = list(fake._batch_worker_specs)
        rec = {"org": "INV_C", "item": "M3", "payload": p1}
        _append_result_lines(specs[0]["result_file"], [rec])
        fake._poll_batch_results()
        n_after_first = len(statuses)
        first_msg = statuses[-1][0] if statuses else ""
        pending_after_poll = len(getattr(fake, "_batch_pending_save", []) or [])
        fake._poll_batch_results()
        flushed = fake._flush_batch_archive(force=True)
        check("批次轮询状态栏只在计数改变时刷新（无新结果不重复刷），存档按节流批量落盘",
              len(statuses) == n_after_first and "已完成 1/2" in first_msg
              and pending_after_poll == 1 and flushed == 1
              and se.items_archive_load(arch2, "INV_C", "M3") is not None,
              f"n1={n_after_first} n2={len(statuses)} pending={pending_after_poll} flushed={flushed} statuses={statuses[-2:]}")
        fake._finish_batch("done", data={"workers": [
            {"slot": 1, "rc": 0, "timed_out": False, "output_tail": ""},
            {"slot": 2, "rc": 0, "timed_out": False, "output_tail": ""},
        ]})
    finally:
        se.BackgroundJob = old_bg
        fake._cleanup_batch_tempdir()

    cli_src = inspect.getsource(mi_cli._run_dump_items_batch)
    check("批次 worker 启用历史索引长缓存（900 秒）并按通道标注日志前缀",
          "set_history_cache_ttl(900.0)" in cli_src and "set_log_prefix" in cli_src
          and "通道" in cli_src, "cli._run_dump_items_batch")