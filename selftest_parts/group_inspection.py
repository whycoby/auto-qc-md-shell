# -*- coding: utf-8 -*-
from .common import *


def test_inspection():
    # _check_rows
    spec = [
        {"row": 1, "type": "num", "lo": 1, "hi": 2},
        {"row": 2, "type": "num", "lo": 1, "hi": 2},
        {"row": 3, "type": "const", "value": "500"},
        {"row": 4, "type": "const", "value": "500"},
        {"row": 5, "type": "na"},
        {"row": 9, "type": "num", "lo": 1, "hi": 2},
    ]
    page_rows = [
        {"vals": ["1.5", "2.0"], "has": [True, True], "sel": ""},          # 1 ok
        {"vals": [None, None], "has": [False, False], "sel": ""},          # 2 num 无输入框 -> bad
        {"vals": [None, None], "has": [False, False], "sel": ""},          # 3 const 无输入框 -> bad
        {"vals": ["500", "500"], "has": [True, True], "sel": ""},          # 4 const ok
        {"vals": [None], "has": [False], "sel": "NA"},                     # 5 na ok
    ]
    bad = mi._check_rows(page_rows, spec)
    by = {r: (t, v) for r, t, v in bad}
    check("_check_rows 超页行判 missing", 9 in by and by[9][0] == "missing", str(bad))
    check("_check_rows 固定值无输入框判不一致", 3 in by and by[3][0] == "const", str(bad))
    check("_check_rows 数值无输入框判不一致", 2 in by and by[2][0] == "num", str(bad))
    check("_check_rows 正确行不误报", 1 not in by and 4 not in by and 5 not in by, str(bad))
    # const 有输入框但值不同 -> bad；na 行选错 -> bad；值部分为空 -> bad
    bad2 = mi._check_rows(
        [{"vals": ["501", "500"], "has": [True, True]}, {"vals": ["1", ""], "has": [True, True]},
         {"vals": [None], "has": [False], "sel": "数值"}],
        [{"row": 1, "type": "const", "value": "500"}, {"row": 2, "type": "num", "lo": 1, "hi": 2},
         {"row": 3, "type": "na"}])
    check("_check_rows 固定值不相等 / 数值为空 / NA 未选", [x[0] for x in bad2] == [1, 2, 3], str(bad2))

    # picker_catalog 现场统计（不读 stats）
    cfg = {"orgs": {"INV_X01": {"set": "A", "name": "一"}, "INV_M02": {"set": "A", "name": "二"},
                    "INV_M03": {"skip": "业务确认不执行", "name": "三"}},
           "sets": {"A": {"materials": {"123456": {"mode": "fill", "rows": [{"row": 1}, {"row": 2}]},
                                        "223456": {"mode": "noop", "rows": []}},
                          "stats": {"materials": 999, "rows": 999}}}}
    groups, allowed, skipped, n_orgs = mi.picker_catalog(cfg)
    org0 = groups[0]["orgs"][0]
    check("picker_catalog 行数现场统计", org0["materials"] == 2 and org0["rows"] == 2 and n_orgs == 2,
          f"{org0} n_orgs={n_orgs}")
    check("picker_catalog allowed/skipped", allowed == ["INV_X01", "INV_M02"] and len(skipped) == 1, str(skipped))

    # 路径与入口
    check("非冻结态 ROOT 同目录优先", getattr(mi, "_SCRIPT_DIR", None) == HERE and mi.ROOT == HERE, f"ROOT={mi.ROOT}")
    check("SPEC_PATH 指向同目录 material_specs.json", mi.SPEC_PATH == HERE / "material_specs.json", str(mi.SPEC_PATH))
    from midea_core import paths as mi_paths
    check("规格路径统一解析：源码态指向项目同目录",
          mi_paths.resolve_spec_path() == HERE / "material_specs.json",
          str(mi_paths.resolve_spec_path()))
    check("规格编辑器默认配置路径统一复用 resolve_spec_path",
          se.default_config_path() == mi_paths.resolve_spec_path()
          and "resolve_spec_path" in inspect.getsource(se.default_config_path),
          str(se.default_config_path()))

    # 冻结态外置规格表（单文件版）：首次原子复制、已有不覆盖、不可写回退
    case_dir = TMP / "spec_path_case"
    if case_dir.exists():
        shutil.rmtree(case_dir, ignore_errors=True)
    app_dir = case_dir / "release"
    outer_dir = case_dir / "outer"
    app_dir.mkdir(parents=True)
    outer_dir.mkdir(parents=True)
    local_spec = app_dir / "material_specs.json"
    local_spec.write_text('{"from":"local"}', encoding="utf-8")
    old_launcher_env = os.environ.get("MIDEA_LAUNCHER_DIR")
    try:
        os.environ["MIDEA_LAUNCHER_DIR"] = str(outer_dir)
        got = mi_paths.resolve_spec_path(app_dir=app_dir, frozen=True)
        ext_spec = outer_dir / "material_specs.json"
        check("MIDEA_LAUNCHER_DIR 指向外层 exe 目录时首次复制外置规格表",
              got == ext_spec.resolve() and ext_spec.is_file()
              and ext_spec.read_text(encoding="utf-8") == '{"from":"local"}',
              str(got))
        local_spec.write_text('{"from":"local-new"}', encoding="utf-8")
        ext_spec.write_text('{"from":"external"}', encoding="utf-8")
        got2 = mi_paths.resolve_spec_path(app_dir=app_dir, frozen=True)
        check("外置规格表已存在时绝不覆盖",
              got2 == ext_spec.resolve()
              and ext_spec.read_text(encoding="utf-8") == '{"from":"external"}',
              str(got2))
    finally:
        if old_launcher_env is None:
            os.environ.pop("MIDEA_LAUNCHER_DIR", None)
        else:
            os.environ["MIDEA_LAUNCHER_DIR"] = old_launcher_env
    blocked = case_dir / "not_a_dir"
    blocked.write_text("x", encoding="utf-8")
    got3 = mi_paths.resolve_spec_path(app_dir=app_dir, launcher_dir=blocked, frozen=True)
    check("外层目录不可写/不可用时回退释放目录规格表",
          got3 == local_spec.resolve(), str(got3))
    check("LEDGER 与脚本同目录", mi.LEDGER.parent == HERE, str(mi.LEDGER))
    check("report_fatal_error 存在", callable(mi.report_fatal_error)
          and "title" in inspect.signature(mi.report_fatal_error).parameters)
    src_main = inspect.getsource(mi.main)
    check("main() 加载配置失败走 report_fatal_error", "report_fatal_error" in src_main)

    # spec_stats_text 摘要（不依赖 stats 字段）
    txt = mi.spec_stats_text(cfg)
    check("spec_stats_text 摘要格式", txt == "1 脚本集 · 2 组织 · 2 物料 · 2 行", txt)

    # 控制台辅助（GUI 子系统 exe 双击时无 stdout，需要占位流/延迟开控制台）
    check("控制台辅助函数齐全", all(callable(getattr(mi, n, None)) for n in
          ("_init_console_streams", "_has_console", "_open_log_console", "_open_conout")))
    check("日志控制台窗口图标设置函数齐全并接入新建控制台流程",
          callable(getattr(mi, "_set_console_icon", None))
          and "_set_console_icon()" in inspect.getsource(mi._open_log_console))
    ns = mi._NullStream()
    check("_NullStream 吞掉输出且不可 fileno",
          ns.write("abc") == 3 and ns.flush() is None and ns.isatty() is False and raises(ns.fileno, OSError),
          str(ns.encoding))
    check("_has_console 返回布尔", isinstance(mi._has_console(), bool), str(mi._has_console()))
    old_out, old_err = sys.stdout, sys.stderr
    try:
        sys.stdout, sys.stderr = ns, ns
        check("_init_console_streams 保留可用 stdout（占位流）", mi._init_console_streams() is True)
    finally:
        sys.stdout, sys.stderr = old_out, old_err

    # 单 exe / GUI 子系统 / 内嵌编辑器入口
    exe = HERE / "midea_inspection.exe"
    if exe.is_file():
        with exe.open("rb") as f:
            head = f.read(0x400)
        pe_off = struct.unpack_from("<I", head, 0x3C)[0] if head[:2] == b"MZ" else 0
        sub = (struct.unpack_from("<H", head, pe_off + 24 + 68)[0]
               if pe_off and head[pe_off:pe_off + 4] == b"PE\x00\x00" else -1)
        check("midea_inspection.exe 为 GUI 子系统（双击无 CMD 黑框）", sub == 2, f"subsystem={sub}")
        check("已合并为单 exe（同目录无 spec_editor.exe）", not (HERE / "spec_editor.exe").exists())
    else:
        # 源码仓库/首次一键构建前目录里没有运行引擎 exe 属正常情况；打包后由构建产物验证。
        print("  [跳过] 当前目录没有 midea_inspection.exe（源码目录正常）；构建后的 GUI 子系统检查单独在产物上验证")
    check("spec_editor.open_embedded 存在", callable(getattr(se, "open_embedded", None)))
    sig_se = inspect.signature(se.SpecEditorApp.__init__).parameters
    check("SpecEditorApp 支持嵌入参数", "embedded" in sig_se and "on_closed" in sig_se, str(list(sig_se)))
    # 启动界面：把 _OrgPickerUI 当轻量对象直接驱动回调，验证行为而非只查整段源码文字
    import contextlib as _contextlib
    import io as _io
    check("启动界面有「编辑规格表」入口",
          callable(getattr(mi._OrgPickerUI, "on_edit_spec", None))
          and "编辑规格表" in inspect.getsource(mi._OrgPickerUI._build_header))

    class _EditRoot:
        def __init__(self):
            self.calls = []
        def grab_release(self): self.calls.append("grab_release")
        def withdraw(self): self.calls.append("withdraw")
        def deiconify(self): self.calls.append("deiconify")
        def lift(self): self.calls.append("lift")
        def grab_set(self): self.calls.append("grab_set")
        def focus_force(self): self.calls.append("focus_force")
        def wait_window(self, top): self.calls.append("wait_window")
        def after(self, ms, fn): self.calls.append("after")

    ui_edit = object.__new__(mi._OrgPickerUI)
    ui_edit.root = _EditRoot()
    refresh_n = []
    ui_edit._refresh_from_config = lambda: refresh_n.append(1) or True
    fake_se = types.ModuleType("spec_editor")
    fake_se.open_embedded = lambda root, path: (types.SimpleNamespace(destroy=lambda: None),
                                                 types.SimpleNamespace(_on_close=lambda: None))
    old_se_mod = sys.modules.get("spec_editor")
    old_auto_close = os.environ.get("MIDEA_PICK_EDIT_AUTOCLOSE_MS")
    sys.modules["spec_editor"] = fake_se
    os.environ["MIDEA_PICK_EDIT_AUTOCLOSE_MS"] = "0"
    try:
        ui_edit.on_edit_spec()
    finally:
        os.environ.pop("MIDEA_PICK_EDIT_AUTOCLOSE_MS", None)
        if old_auto_close is not None:
            os.environ["MIDEA_PICK_EDIT_AUTOCLOSE_MS"] = old_auto_close
        if old_se_mod is None:
            sys.modules.pop("spec_editor", None)
        else:
            sys.modules["spec_editor"] = old_se_mod
    check("关闭编辑器后刷新启动界面并恢复主窗口",
          refresh_n == [1] and "wait_window" in ui_edit.root.calls
          and "withdraw" in ui_edit.root.calls and "deiconify" in ui_edit.root.calls,
          f"{refresh_n} {ui_edit.root.calls}")

    class _FakeVar:
        def __init__(self, v): self._v = v
        def get(self): return self._v
        def set(self, v): self._v = v

    ui_run = object.__new__(mi._OrgPickerUI)
    ui_run.run_btn = {"state": "normal"}
    ui_run.allowed = ["INV_X01", "INV_X07"]
    ui_run.vars_by_org = {"INV_X01": _FakeVar(True), "INV_X07": _FakeVar(False)}
    ui_run.interactive = True
    ui_run.mode_var = _FakeVar("dry")
    ui_run.max_var = _FakeVar(2)
    ui_run.item_var = _FakeVar("")
    ui_run.loop_var = _FakeVar(False)
    ui_run.result = {"orgs": None}
    ui_run.config = {"sets": {}, "orgs": {}}
    destroyed = []
    ui_run.root = types.SimpleNamespace(destroy=lambda: destroyed.append(1))
    ui_run.on_run()
    check("启动界面点开始运行：结果携带勾选组织与最新 config",
          ui_run.result.get("orgs") == ["INV_X01"] and ui_run.result.get("config") is ui_run.config
          and ui_run.result.get("dry_run") is True and ui_run.result.get("max") == 2
          and ui_run.result.get("loop") is False and bool(destroyed),
          str(ui_run.result))

    # 启动界面挂机模式：仅正式模式生效；切到干跑时取消挂机、连续处理归一为 1 单、控件禁用
    class _FakeUIWidget:
        def __init__(self):
            self.cfg = {"state": "normal"}
            self.focused = 0
            self.packed = None
            self.text = ""
            self.disabled = set()
        def cget(self, k):
            return self.cfg.get(k, "")
        def config(self, **kw):
            self.cfg.update(kw)
        def focus_set(self):
            self.focused += 1
        def pack(self, **kw):
            self.packed = True
        def pack_forget(self):
            self.packed = False
        def set(self, v):
            self.text = v
        def set_disabled_values(self, values):
            self.disabled = set(values)

    ui_loop = object.__new__(mi._OrgPickerUI)
    ui_loop.run_btn = {"state": "normal"}
    ui_loop.allowed = ["INV_X01"]
    ui_loop.vars_by_org = {"INV_X01": _FakeVar(True)}
    ui_loop.interactive = True
    ui_loop.fam = "Segoe UI"
    ui_loop.mode_var = _FakeVar("live")
    ui_loop.max_var = _FakeVar(1)
    ui_loop.item_var = _FakeVar("")
    ui_loop.loop_var = _FakeVar(True)
    ui_loop.result = {"orgs": None}
    ui_loop.config = {"sets": {}, "orgs": {}}
    ui_loop.root = types.SimpleNamespace(destroy=lambda: None)
    from midea_core import picker_ui as mi_picker_ui
    _orig_ask = mi_picker_ui._confirm_alert
    mi_picker_ui._confirm_alert = lambda *a, **k: True
    try:
        ui_loop.on_run()
    finally:
        mi_picker_ui._confirm_alert = _orig_ask
    check("启动界面正式模式勾选挂机：结果 loop=True 且非干跑",
          ui_loop.result.get("loop") is True and ui_loop.result.get("dry_run") is False
          and ui_loop.result.get("max") == 1 and ui_loop.result.get("orgs") == ["INV_X01"],
          str(ui_loop.result))

    # 正式模式开始运行前二次确认：选「否」不运行（窗口不关闭、result 无组织）
    ui_confirm = object.__new__(mi._OrgPickerUI)
    ui_confirm.run_btn = {"state": "normal"}
    ui_confirm.allowed = ["INV_X01"]
    ui_confirm.vars_by_org = {"INV_X01": _FakeVar(True)}
    ui_confirm.interactive = True
    ui_confirm.fam = "Segoe UI"
    ui_confirm.mode_var = _FakeVar("live")
    ui_confirm.max_var = _FakeVar(0)
    ui_confirm.item_var = _FakeVar("")
    ui_confirm.loop_var = _FakeVar(False)
    ui_confirm.parallel_var = _FakeVar("1")
    ui_confirm.result = {"orgs": None}
    ui_confirm.config = {"sets": {}, "orgs": {}}
    destroyed2 = []
    ui_confirm.root = types.SimpleNamespace(destroy=lambda: destroyed2.append(1))
    mi_picker_ui._confirm_alert = lambda *a, **k: False
    try:
        ui_confirm.on_run()
    finally:
        mi_picker_ui._confirm_alert = _orig_ask
    check("启动界面正式模式：确认框选「否」不运行（窗口不关闭、result 无组织）",
          ui_confirm.result.get("orgs") is None and not destroyed2, str(ui_confirm.result))

    ui_guard = object.__new__(mi._OrgPickerUI)
    ui_guard.interactive = True
    ui_guard.allowed = ["INV_X01"]
    ui_guard.vars_by_org = {"INV_X01": _FakeVar(True)}
    ui_guard.mode_var = _FakeVar("live")
    ui_guard.max_var = _FakeVar(0)
    ui_guard.item_var = _FakeVar("")
    ui_guard.loop_var = _FakeVar(True)
    ui_guard.mode_desc_var = _FakeUIWidget()
    ui_guard.loop_chk = _FakeUIWidget()
    ui_guard.loop_row = _FakeUIWidget()
    ui_guard.item_row = _FakeUIWidget()
    ui_guard.item_entry = _FakeUIWidget()
    ui_guard.max_seg = _FakeUIWidget()
    ui_guard.all_btn = _FakeUIWidget()
    ui_guard.count_var = _FakeUIWidget()
    ui_guard.run_btn = _FakeUIWidget()
    ui_guard.row_widgets = {}
    ui_guard.root = types.SimpleNamespace(after_idle=lambda fn: fn())
    ui_guard.fit_window = lambda: None
    ui_guard.mode_var.set("dry")
    ui_guard.on_mode_change()
    check("切到干跑：自动取消挂机、连续处理归一为 1 单、挂机复选框禁用并隐藏挂机行",
          ui_guard.loop_var.get() is False and ui_guard.max_var.get() == 1
          and ui_guard.loop_chk.cfg.get("state") == "disabled" and ui_guard.loop_row.packed is False
          and "0" in ui_guard.max_seg.disabled
          and "只填表" in ui_guard.mode_desc_var.text,
          f"{ui_guard.loop_var.get()} {ui_guard.max_var.get()} {ui_guard.loop_chk.cfg} {ui_guard.max_seg.disabled}")
    ui_guard.mode_var.set("live")
    ui_guard.on_mode_change()
    check("切回正式模式：挂机复选框恢复可用并显示挂机行、保持未勾选，数量默认选「连续」",
          ui_guard.loop_chk.cfg.get("state") == "normal" and ui_guard.loop_var.get() is False
          and ui_guard.loop_row.packed is True
          and ui_guard.max_seg.disabled == set() and ui_guard.max_var.get() == 0,
          f"{ui_guard.loop_chk.cfg} {ui_guard.max_seg.disabled} max={ui_guard.max_var.get()}")
    ui_guard.loop_var.set(True)
    ui_guard.on_loop_change()
    check("正式模式勾选挂机：按钮文案切为「开始挂机运行」、计数提示含挂机",
          "开始挂机运行" in ui_guard.run_btn.cfg.get("text", "")
          and "挂机循环" in ui_guard.count_var.text and "Ctrl+C" in ui_guard.mode_desc_var.text,
          f"{ui_guard.run_btn.cfg.get('text')} | {ui_guard.count_var.text} | {ui_guard.mode_desc_var.text}")

    fake_desc = object.__new__(mi._OrgPickerUI)
    fake_desc.interactive = False
    fake_desc.init_mode = "live"
    fake_desc.init_loop = True
    desc_loop = fake_desc._mode_desc_text()
    check("挂机模式说明含循环/轮询间隔/停止方式",
          "挂机" in desc_loop and "30" in desc_loop and "Ctrl+C" in desc_loop and "关闭窗口" in desc_loop,
          desc_loop)

    # 防呆：搜索过滤时「全选」只勾选可见组织
    ui_sel = object.__new__(mi._OrgPickerUI)
    ui_sel.interactive = True
    ui_sel.allowed = ["INV_X01", "INV_X07"]
    ui_sel.vars_by_org = {"INV_X01": _FakeVar(False), "INV_X07": _FakeVar(False)}
    ui_sel.mode_var = _FakeVar("live")
    ui_sel.search_var = _FakeVar("X07")
    ui_sel.group_frames = [("gf", None, [("INV_X01", None, {"name": "顺德"}), ("INV_X07", None, {"name": "开利"})])]
    ui_sel.refresh = lambda: None
    ui_sel.select_all()
    check("启动界面防呆：搜索过滤后「全选」只勾选可见组织",
          ui_sel.vars_by_org["INV_X07"].get() is True and ui_sel.vars_by_org["INV_X01"].get() is False,
          str({k: v.get() for k, v in ui_sel.vars_by_org.items()}))

    # 防呆：调试填表物料编码需为 6–24 位数字
    ui_fill_guard = object.__new__(mi._OrgPickerUI)
    ui_fill_guard.interactive = True
    ui_fill_guard.allowed = ["INV_X01"]
    ui_fill_guard.vars_by_org = {"INV_X01": _FakeVar(True)}
    ui_fill_guard.mode_var = _FakeVar("fill")
    ui_fill_guard.max_var = _FakeVar(1)
    ui_fill_guard.item_var = _FakeVar("abc")
    ui_fill_guard.loop_var = _FakeVar(False)
    ui_fill_guard.count_var = _FakeUIWidget()
    ui_fill_guard.run_btn = _FakeUIWidget()
    ui_fill_guard.mode_desc_var = _FakeUIWidget()
    ui_fill_guard.item_row = _FakeUIWidget()
    ui_fill_guard.item_entry = _FakeUIWidget()
    ui_fill_guard.max_seg = _FakeUIWidget()
    ui_fill_guard.all_btn = _FakeUIWidget()
    ui_fill_guard.loop_chk = None
    ui_fill_guard.row_widgets = {}
    ui_fill_guard.parallel_combo = None
    ui_fill_guard.root = types.SimpleNamespace(after_idle=lambda fn: fn())
    ui_fill_guard.fit_window = lambda: None
    ui_fill_guard.refresh()
    check("启动界面防呆：调试填表物料编码非法时禁用「开始运行」并提示",
          ui_fill_guard.run_btn.cfg.get("state") == "disabled" and "6–24" in ui_fill_guard.count_var.text,
          f"{ui_fill_guard.run_btn.cfg} | {ui_fill_guard.count_var.text}")
    ui_fill_guard.item_var.set("17400401000051")
    ui_fill_guard.refresh()
    check("启动界面防呆：调试填表物料编码合法（6–24 位数字）后可开始运行",
          ui_fill_guard.run_btn.cfg.get("state") == "normal",
          f"{ui_fill_guard.run_btn.cfg} | {ui_fill_guard.count_var.text}")

    # 防呆：勾选「仅重跑上次失败项」自动勾选失败清单涉及的组织
    from midea_core import failures as mi_failures
    ui_retry = object.__new__(mi._OrgPickerUI)
    ui_retry.interactive = True
    ui_retry.allowed = ["INV_X01", "INV_X07"]
    ui_retry.vars_by_org = {"INV_X01": _FakeVar(True), "INV_X07": _FakeVar(False)}
    ui_retry.retry_var = _FakeVar(True)
    ui_retry.refresh = lambda: None
    old_fail_load = mi_failures.load
    mi_failures.load = lambda: [{"org": "INV_X07", "item": "123456"}]
    try:
        ui_retry.on_retry_change()
    finally:
        mi_failures.load = old_fail_load
    check("启动界面防呆：勾选「仅重跑上次失败项」自动勾选失败清单涉及的组织",
          ui_retry.vars_by_org["INV_X07"].get() is True and ui_retry.vars_by_org["INV_X01"].get() is False,
          str({k: v.get() for k, v in ui_retry.vars_by_org.items()}))

    # 无头执行：browser.set_headless 开关、_cdp_is_headless 判断、启动界面 headless 结果与接线
    from midea_core import browser as mi_browser
    old_headless = mi_browser.HEADLESS
    mi_browser.set_headless(True)
    check("无头执行: set_headless(True) 打开无头开关", mi_browser.HEADLESS is True)
    mi_browser.set_headless(False)
    check("无头执行: set_headless(False) 关闭无头开关", mi_browser.HEADLESS is False)
    mi_browser.HEADLESS = old_headless

    old_ver = mi_browser._cdp_version
    try:
        mi_browser._cdp_version = lambda port=9222: {"User-Agent": "Mozilla/5.0 HeadlessChrome/159.0.0.0 Safari/537.36"}
        hl1 = mi_browser._cdp_is_headless(9222)
        mi_browser._cdp_version = lambda port=9222: {"User-Agent": "Mozilla/5.0 Chrome/159.0.0.0 Safari/537.36"}
        hl2 = mi_browser._cdp_is_headless(9222)
    finally:
        mi_browser._cdp_version = old_ver
    check("无头执行: _cdp_is_headless 按 User-Agent 判断无头/有头", hl1 is True and hl2 is False)

    ui_headless = object.__new__(mi._OrgPickerUI)
    ui_headless.run_btn = {"state": "normal"}
    ui_headless.allowed = ["INV_X01"]
    ui_headless.vars_by_org = {"INV_X01": _FakeVar(True)}
    ui_headless.interactive = True
    ui_headless.fam = "Segoe UI"
    ui_headless.mode_var = _FakeVar("live")
    ui_headless.max_var = _FakeVar(1)
    ui_headless.item_var = _FakeVar("")
    ui_headless.loop_var = _FakeVar(False)
    ui_headless.headless_var = _FakeVar(True)
    ui_headless.parallel_var = _FakeVar("1")
    ui_headless.result = {"orgs": None}
    ui_headless.config = {"sets": {}, "orgs": {}}
    ui_headless.root = types.SimpleNamespace(destroy=lambda: None)
    mi_picker_ui._confirm_alert = lambda *a, **k: True
    try:
        ui_headless.on_run()
    finally:
        mi_picker_ui._confirm_alert = _orig_ask
    check("无头执行: 启动界面勾选「无头执行」后 result.headless=True",
          ui_headless.result.get("headless") is True and ui_headless.result.get("orgs") == ["INV_X01"],
          str(ui_headless.result))

    br_src = inspect.getsource(mi_browser)
    cli_src = inspect.getsource(mi_cli)
    check("无头执行: ensure_chrome 无头时加 --headless=new；cli 提供 --headless 并传给 browser.set_headless",
          '"--headless=new"' in br_src and "set_headless" in cli_src
          and '"--headless"' in cli_src and 'picked_launch.get("headless")' in cli_src)

    # _launch_gui_flow 把启动界面的挂机选择带入 args.loop
    old_pick_launch, old_stdout_usable = mi_cli.pick_launch, mi_console._STDOUT_USABLE
    from midea_core import run_window as _mi_rw
    old_start_rw = _mi_rw.start_run_window
    try:
        mi_cli.pick_launch = lambda config, parallel_tabs=1: {"orgs": ["INV_X01"], "dry_run": False, "max": 1,
                                             "fill_only": "", "loop": True, "parallel_tabs": 1, "config": config}
        _mi_rw.start_run_window = lambda mode_text="", start_dt=None, log_path=None: None
        mi_console._STDOUT_USABLE = True
        args_gl = types.SimpleNamespace()
        orgs_gl, cfg_gl = mi._launch_gui_flow(cfg, args_gl, [], False)
    finally:
        mi_cli.pick_launch, mi_console._STDOUT_USABLE = old_pick_launch, old_stdout_usable
        _mi_rw.start_run_window = old_start_rw
    check("_launch_gui_flow 把启动界面的挂机选择带入 args.loop",
          orgs_gl == ["INV_X01"] and args_gl.loop is True and args_gl.dry_run is False
          and args_gl.max == 1 and args_gl.fill_only == "" and cfg_gl is cfg,
          f"{orgs_gl} {vars(args_gl) if hasattr(args_gl, '__dict__') else args_gl}")

    seen_cfg = []
    old_argv, old_load_cfg = sys.argv[:], mi_cli.load_config
    old_resolve_targets, old_launch_gui = mi_cli._resolve_targets, mi_cli._launch_gui_flow
    new_cfg = {"sets": {}, "orgs": {}}
    try:
        sys.argv = ["midea_inspection", "--gui"]
        mi_cli.load_config = lambda: {"sets": {}, "orgs": {}}
        mi_cli._launch_gui_flow = lambda config, args, argv, frozen: (["INV_X01"], new_cfg)
        mi_cli._resolve_targets = lambda config, orgs_arg: (seen_cfg.append((config, list(orgs_arg))), [])[1]
        with _contextlib.redirect_stdout(_io.StringIO()):
            mi.main()
    finally:
        sys.argv = old_argv
        mi_cli.load_config = old_load_cfg
        mi_cli._resolve_targets = old_resolve_targets
        mi_cli._launch_gui_flow = old_launch_gui
    check("main() 使用启动界面返回的最新配置",
          bool(seen_cfg) and seen_cfg[0][0] is new_cfg and seen_cfg[0][1] == ["INV_X01"], str(seen_cfg))

    # 真实配置只读校验
    real = HERE / "material_specs.json"
    if real.is_file():
        data = json.loads(real.read_text(encoding="utf-8-sig"))
        errs = se.validate_config(data)
        check("真实 material_specs.json 校验通过（只读）", errs == [], str(errs[:3]))
        loaded = mi.load_config()
        check("主程序 load_config 可读真实配置", isinstance(loaded, dict) and "sets" in loaded and "orgs" in loaded)
    else:
        check("真实 material_specs.json 存在", False, str(real))


# ------------------------------------------------------------------ 6. 审查修复回归

