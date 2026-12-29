# -*- coding: utf-8 -*-
"""v16：C 方案 22 项审查改造回归自检（跨午夜日期、负值 gen_value、QueryCapture 清理、
BOM/设置、单条存档去抖、CLI 新参数、凭据默认加密、懒加载与文档模块清单等）。"""
from .common import *
from .common import _mini_cfg
from datetime import date, datetime, timedelta


def test_v16_review_c_fixes():
    from midea_core import config as mi_config
    from midea_core import form as mi_form
    from midea_core import query as mi_query
    import midea_core as mi_core

    # 1) 挂机跨午夜：默认日期窗口按相对偏移实时计算，跨天后自动滚动
    old_date = mi_query.date
    old_off = mi_query._DEFAULT_DATE_OFFSETS
    old_last = mi_query._LAST_DEFAULT_WINDOW

    class _FakeDate:
        cur = date(2026, 12, 25)

        @classmethod
        def today(cls):
            return cls.cur

    try:
        mi_query.date = _FakeDate
        mi_query._DEFAULT_DATE_OFFSETS = (10, 0)
        mi_query._LAST_DEFAULT_WINDOW = None
        w1 = mi_query._default_date_window()
        _FakeDate.cur = date(2026, 12, 26)
        w2 = mi_query._default_date_window()
        check("跨午夜默认日期窗口随日期自动滚动",
              w1 == (date(2026, 12, 15), date(2026, 12, 25))
              and w2 == (date(2026, 12, 16), date(2026, 12, 26)),
              f"w1={w1} w2={w2}")
    finally:
        mi_query.date = old_date
        mi_query._DEFAULT_DATE_OFFSETS = old_off
        mi_query._LAST_DEFAULT_WINDOW = old_last

    # 2) gen_value 负数区间不再截出 "-1." 这类残值；位数不足明确抛 ValueError
    old_rand = mi_form.random.random
    try:
        mi_form.random.random = lambda: 0.999
        outs = [mi_form.gen_value({"lo": -5, "hi": -1, "length": 3}) for _ in range(10)]
        check("gen_value 负数区间为负号预留长度、不出现截断残值",
              all(len(x) <= 3 and not x.endswith(".") and -5 <= float(x) <= -1 for x in outs),
              f"outs={outs[:3]}")
        bad_len = raises(lambda: mi_form.gen_value({"lo": -5, "hi": -1, "length": 1}), ValueError)
        check("gen_value 负数区间位数不足抛 ValueError", bad_len)
    finally:
        mi_form.random.random = old_rand

    # 3) 编辑器校验：下限负数被拒绝；settings 合法/非法校验
    cfg_bad_lo = {"mode": "fill", "rows": [{"row": 1, "type": "num", "lo": -1, "hi": 5, "length": 3}]}
    check("validate_material 拒绝负数下限 lo",
          any("不能为负数" in e for e in se.validate_material("123456", cfg_bad_lo)),
          str(se.validate_material("123456", cfg_bad_lo)))
    base_cfg = _mini_cfg()
    base_cfg["settings"] = {"inspector": "张三", "batch_suffix": "Z9"}
    cfg_bad_settings = _mini_cfg()
    cfg_bad_settings["settings"] = {"inspector": " ", "batch_suffix": "坏 后缀"}
    check("validate_config 接受合法 settings 并拒绝非法值",
          not se.validate_config(base_cfg) and len(se.validate_config(cfg_bad_settings)) >= 2,
          str(se.validate_config(cfg_bad_settings)))

    # 4) QueryCapture：requestfailed 清理；arm() 清理旧请求；响应事件未被误接受
    class _FakeCapPage:
        def __init__(self):
            self.handlers = {}

        def on(self, event, fn):
            self.handlers.setdefault(event, []).append(fn)
            return self

    fp = _FakeCapPage()
    cap = mi_query.QueryCapture(fp)
    cap.arm()
    req = types.SimpleNamespace(url="https://gsc.midea.com/api/getDelOrderInfoList?x=1")
    cap._on_req(req)
    check("QueryCapture 登记请求编号", len(cap._req_seq) == 1)
    for fn in fp.handlers.get("requestfailed", []):
        fn(req)
    check("QueryCapture 收到 requestfailed 后清理请求条目", len(cap._req_seq) == 0)
    req2 = types.SimpleNamespace(url="https://gsc.midea.com/api/getDelOrderInfoList?x=2")
    cap._on_req(req2)
    resp2 = types.SimpleNamespace(url=req2.url, request=req2, json=lambda: {"data": {"list": [1], "total": 1, "pages": 1}})
    cap._on_resp(resp2)
    got_doc = cap.consume()
    check("QueryCapture 新请求响应可正常捕获并消费",
          isinstance(got_doc, dict) and cap._req_seq == {}, f"doc={got_doc}")
    req3 = types.SimpleNamespace(url="https://gsc.midea.com/api/getDelOrderInfoList?x=3")
    cap._on_req(req3)
    cap.arm()
    check("QueryCapture arm() 清理上轮未结束请求", len(cap._req_seq) == 0)

    # 5) 配置 BOM 兼容 + 顶层 settings 读取（检验员/批次后缀）
    tmp_dir = TMP / "v16_settings"
    tmp_dir.mkdir(exist_ok=True)
    bom_spec = tmp_dir / "material_specs.json"
    bom_doc = {
        "version": 2,
        "settings": {"inspector": "李四", "batch_suffix": "A1B2"},
        "orgs": {"INV_X01": {"name": "测试组织", "set": "A"}},
        "sets": {"A": {"source": "s", "materials": {}}},
    }
    bom_spec.write_text(json.dumps(bom_doc, ensure_ascii=False), encoding="utf-8-sig")
    old_spec_path = mi_config.SPEC_PATH
    try:
        mi_config.SPEC_PATH = bom_spec
        loaded = mi_config.load_config()
        settings = mi_config.app_settings(refresh=True)
        ins = mi_config.inspector_name()
        bno = mi_config.batch_no()
        today_tag = "CP" + datetime.now().strftime("%y%m%d") + "A1B2"
        check("config.load_config 兼容 UTF-8 BOM 并读取顶层 settings",
              loaded.get("sets", {}).get("A") is not None
              and settings == {"inspector": "李四", "batch_suffix": "A1B2"}
              and ins == "李四" and bno == today_tag,
              f"settings={settings} ins={ins} bno={bno}")
    finally:
        mi_config.SPEC_PATH = old_spec_path
        mi_config.app_settings(refresh=True)

    # 6) CLI 新参数 --multi-page / --password-stdin
    ap = mi_cli._build_arg_parser()
    a_warn = ap.parse_args(["--cli"])
    a_stop = ap.parse_args(["--cli", "--multi-page", "stop", "--password-stdin"])
    check("CLI 支持 --multi-page（默认 warn/可 stop）与 --password-stdin",
          a_warn.multi_page == "warn" and a_stop.multi_page == "stop"
          and a_stop.password_stdin is True
          and "--multi-page" in mi_cli.CLI_OPTION_NAMES
          and "--password-stdin" in mi_cli.CLI_OPTION_NAMES,
          f"warn={a_warn.multi_page} stop={a_stop.multi_page}")

    # 7) 单条刷新/自动拉取：350ms 去抖合并写存档（不再每次整份读改写）
    class _FakeTkRoot:
        def __init__(self):
            self.timers = []

        def after(self, delay, fn):
            self.timers.append((delay, fn))
            return "v16-timer"

        def after_cancel(self, _tid):
            pass

    class _FakeApp:
        current_mat = "M1"

        def __init__(self):
            self.refreshed = []

        def _refresh_material_row(self, code):
            self.refreshed.append(code)

    arch = tmp_dir / "debounce_archive.json"
    if arch.exists():
        arch.unlink()
    panel = object.__new__(se.ItemsPanel)
    panel.app = _FakeApp()
    panel.root = _FakeTkRoot()
    panel.archive_file = lambda: arch
    panel.cache = {}
    panel.from_src = {}
    panel.archive_err = {}
    panel._batch_pending_save = []
    panel._batch_archive_last_flush = time.monotonic()
    payload = {"ok": True, "org": "INV_A", "item": "M1", "headers": list(se.PLATFORM_ITEM_HEADERS),
               "items": [{"row": 1, "cells": ["x"] * 18}]}
    panel.remember_platform(("INV_A", "M1"), payload)
    check("单条拉取成功先入待写队列并预约 350ms 去抖落盘",
          len(panel._batch_pending_save) == 1 and len(panel.root.timers) == 1
          and panel.root.timers[0][0] == 350 and not se.items_archive_entries(arch),
          f"pending={len(panel._batch_pending_save)} timers={len(panel.root.timers)}")
    panel.remember_platform(("INV_A", "M1"), payload)
    check("去抖窗口内再次拉取不重复预约定时器", len(panel.root.timers) == 1)
    panel.root.timers[0][1]()
    entries = {k for o, i, _ in se.items_archive_entries(arch) for k in [(o, i)]}
    check("去抖定时器触发后合并写入存档并刷新当前物料行",
          entries == {("INV_A", "M1")} and panel._batch_pending_save == []
          and panel._single_flush_id is None and panel.app.refreshed == ["M1"],
          f"entries={entries} err={panel.archive_err}")

    # 8) 凭据默认策略：新文件在 Windows 默认 DPAPI 加密；已有明文文件保存时沿用明文（保留可移植性）
    creds_new = tmp_dir / "creds_new.json"
    creds_plain = tmp_dir / "creds_plain.json"
    for fp in (creds_new, creds_plain):
        if fp.exists():
            fp.unlink()
    ok_new, _ = mi_credentials.save_credentials("新账号", "新密码", path=creds_new, encrypt=None)
    doc_new = json.loads(creds_new.read_text(encoding="utf-8"))
    if os.name == "nt":
        check("新凭据文件默认 DPAPI 加密保存（不含明文 password）",
              ok_new and "password" not in doc_new and bool(doc_new.get("password_enc"))
              and mi_credentials.read_credentials(creds_new)["password"] == "新密码",
              str(list(doc_new.keys())))
    else:
        check("非 Windows 新凭据文件按明文保存", ok_new and doc_new.get("password") == "新密码")
    creds_plain.write_text(json.dumps({"username": "老账号", "password": "老密码"}), encoding="utf-8")
    ok_keep_plain, _ = mi_credentials.save_credentials("老账号2", "老密码2", path=creds_plain, encrypt=None)
    doc_plain = json.loads(creds_plain.read_text(encoding="utf-8"))
    check("已有明文凭据保存时沿用明文格式（不破坏异机拷贝）",
          ok_keep_plain and doc_plain == {"username": "老账号2", "password": "老密码2"})

    # 9) 界面入口：账号条/弹窗提供加密保存选项；全局设置只保留启动界面入口
    se_src = "\n".join(
        (Path(se.__file__).parent / name).read_text(encoding="utf-8")
        for name in ("spec_editor.py", "editor_core.py", "editor_core_validate.py", "editor_core_config.py", "editor_batch.py",
                     "editor_dialogs.py", "editor_dialogs_base.py", "editor_dialogs_material.py",
                     "editor_dialogs_org.py", "editor_dialogs_set.py", "editor_items_panel.py",
                     "editor_items_panel_ui.py", "editor_items_panel_fetch.py",
                     "editor_items_panel_batch.py", "editor_items_panel_tools.py", "editor_app.py",
                     "editor_app_ui.py", "editor_app_left.py", "editor_app_materials.py",
                     "editor_app_rows.py", "editor_app_io.py")
    )
    au_src = (HERE / "midea_core" / "account_ui.py").read_text(encoding="utf-8")
    check("账号修改只在启动界面提供（编辑器不再重复账号条），且支持「加密保存」",
          "加密保存" in au_src and "acct_encrypt_var" not in se_src
          and "保存账号" not in se_src and "acct_user_entry" not in se_src)
    picker_src = "\n".join(
        (HERE / "midea_core" / name).read_text(encoding="utf-8")
        for name in ("picker.py", "picker_ui.py", "settings_bar.py")
    )
    check("全局设置只保留启动界面一个入口（编辑器不再重复提供）",
          "全局设置…" not in se_src and "_on_edit_settings" not in se_src
          and "全局设置" in picker_src and "on_edit_settings" in picker_src)

    # 10) midea_core 懒加载 + midea_inspection 模块清单补全
    init_src = (HERE / "midea_core" / "__init__.py").read_text(encoding="utf-8")
    check("midea_core 包按需懒加载模块（__getattr__ + importlib）",
          "def __getattr__" in init_src and "importlib.import_module" in init_src
          and "from . import picker" not in init_src)
    names = set(mi._MODULE_NAMES)
    need = {"parallel_run", "session_coord", "single_instance", "account_ui", "about_dialog",
            "ui_clipboard", "diagnostics", "editor_archive", "editor_export", "bootstrap"}
    check("midea_inspection._MODULE_NAMES 补全全部 midea_core 模块",
          need.issubset(names), f"missing={sorted(need - names)}")
    check("midea_core 懒加载属性可正常访问子模块",
          hasattr(mi_core, "constants") and hasattr(mi_core, "parallel_run"))