# -*- coding: utf-8 -*-
from .common import *


def test_review_fixes():
    import contextlib
    import io
    import tkinter as _tk

    # --- 共享常量 / 凭据外置
    check("gsc_common 共享送货单状态常量",
          se.DELIVERY_STATUS_LABELS is mi.DELIVERY_STATUS_LABELS
          and se.normalize_delivery_status("关闭") == "CLOSED"
          and mi.normalize_delivery_status("cancel") == "CANCEL")
    check("normalize_delivery_status 空值 OPEN / 非法抛错",
          mi.normalize_delivery_status("") == "OPEN"
          and raises(lambda: mi.normalize_delivery_status("不存在"), ValueError))
    old_cp = mi.CREDENTIALS_PATH
    old_u, old_p = os.environ.get("MIDEA_GSC_USER"), os.environ.get("MIDEA_GSC_PASS")
    try:
        cp = TMP / "creds.json"
        cp.write_text(json.dumps({"username": "文件用户", "password": "文件口令"}), encoding="utf-8")
        mi_credentials.CREDENTIALS_PATH = cp
        os.environ.pop("MIDEA_GSC_USER", None)
        os.environ.pop("MIDEA_GSC_PASS", None)
        check("_load_credentials 读 credentials.json", mi._load_credentials() == ("文件用户", "文件口令"))
        os.environ["MIDEA_GSC_USER"] = "环境用户"
        os.environ["MIDEA_GSC_PASS"] = "环境口令"
        check("_load_credentials 环境变量优先", mi._load_credentials() == ("环境用户", "环境口令"))
        check("凭据文件路径为同目录 credentials.json", old_cp.name == "credentials.json")
        os.environ.pop("MIDEA_GSC_USER", None)
        os.environ.pop("MIDEA_GSC_PASS", None)
        if os.name == "nt":
            blob = mi._dpapi_protect("测试口令@123")
            check("DPAPI 加密/解密往返",
                  bool(blob) and "测试口令" not in blob and mi._dpapi_unprotect(blob) == "测试口令@123")
            check("_dpapi_unprotect 非法密文返回空串", mi._dpapi_unprotect("不是密文") == "")
            cp2 = TMP / "creds_plain.json"
            cp2.write_text(json.dumps({"username": "加密用户", "password": "加密口令"}), encoding="utf-8")
            ok_enc, msg_enc = mi.encrypt_credentials_file(cp2)
            doc2 = json.loads(cp2.read_text(encoding="utf-8"))
            check("encrypt_credentials_file 升级明文为 password_enc 并移除 password",
                  ok_enc and doc2.get("username") == "加密用户" and "password" not in doc2
                  and bool(doc2.get("password_enc")) and doc2.get("encrypted") == "dpapi-user"
                  and "加密口令" not in cp2.read_text(encoding="utf-8"),
                  f"{ok_enc} {msg_enc}")
            mi_credentials.CREDENTIALS_PATH = cp2
            check("_load_credentials 读取 DPAPI 加密凭据", mi._load_credentials() == ("加密用户", "加密口令"))
            ok_enc2, msg_enc2 = mi.encrypt_credentials_file(cp2)
            check("encrypt_credentials_file 对已加密文件幂等", ok_enc2 and "已是加密格式" in msg_enc2, msg_enc2)
            mi_credentials.CREDENTIALS_PATH = cp
            bad_doc = TMP / "creds_bad.json"
            bad_doc.write_text("{not json", encoding="utf-8")
            ok_bad, _ = mi.encrypt_credentials_file(bad_doc)
            check("encrypt_credentials_file 损坏文件返回失败不抛异常", ok_bad is False)
        else:
            check("DPAPI 加密仅 Windows 可用（函数存在）",
                  callable(mi._dpapi_protect) and callable(mi._dpapi_unprotect)
                  and callable(mi.encrypt_credentials_file))
    finally:
        mi_credentials.CREDENTIALS_PATH = old_cp
        for key, val in (("MIDEA_GSC_USER", old_u), ("MIDEA_GSC_PASS", old_p)):
            if val is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = val

    # --- 编辑器：位数校验 / 存档批量写 / BaseDialog / 缓存与去抖 / 单元格校验 / 列 key
    short = [{"row": 1, "type": "num", "lo": 1.0, "hi": 250.0, "length": 2}]
    okrow = [{"row": 1, "type": "num", "lo": 1.0, "hi": 250.0, "length": 3}]
    check("validate_material 位数不足上限整数位报错", bool(se.validate_material("123456", {"mode": "fill", "rows": short})))
    check("validate_material 位数足够通过", se.validate_material("123456", {"mode": "fill", "rows": okrow}) == [])

    d = TMP / "archive_many"
    p = d / "platform_items.json"
    p1 = {"ok": True, "org": "INV_X01", "item": "111", "items": []}
    p2 = {"ok": True, "org": "INV_X01", "item": "222", "items": []}
    w, errs = se.items_archive_save_many(p, [("INV_X01", "111", p1), ("INV_X01", "222", p2),
                                             ("INV_X01", "333", {"ok": False})])
    check("items_archive_save_many 批量写入并跳过失败项",
          w == 2 and errs == [] and se.items_archive_load(p, "INV_X01", "111") == p1
          and se.items_archive_load(p, "INV_X01", "222") == p2
          and se.items_archive_load(p, "INV_X01", "333") is None, f"{w} {errs}")
    blocker = TMP / "archive_blocker"
    blocker.write_text("x", encoding="utf-8")
    with contextlib.redirect_stdout(io.StringIO()):
        w2, errs2 = se.items_archive_save_many(blocker / "x.json", [("A", "1", p1)])
    check("items_archive_save_many 失败返回错误不抛异常", w2 == 0 and len(errs2) == 1, str(errs2))

    dialogs = [se.AddMaterialDialog, se.OrgEditDialog, se.PlatformOrgDialog, se.OrgManagerDialog,
               se.SetEditDialog, se.SetManagerDialog, se.OpenInspectionOrgDialog]
    check("7 个弹窗统一继承 BaseDialog", issubclass(se.BaseDialog, _tk.Toplevel)
          and all(issubclass(c, se.BaseDialog) for c in dialogs))
    check("BaseDialog 统一 grab/居中逻辑",
          "grab_set" in inspect.getsource(se.BaseDialog._activate)
          and "geometry" in inspect.getsource(se.BaseDialog._finish_dialog)
          and "transient" in inspect.getsource(se.BaseDialog.__init__))
    check("编辑器搜索 120ms 去抖 + 统计缓存",
          "after(120" in inspect.getsource(se.SpecEditorApp._on_search_change)
          and "_stats_cache" in inspect.getsource(se.SpecEditorApp._set_counts))
    check("物料列表含存档列", "arch" in inspect.getsource(se.SpecEditorApp._build_mid)
          and callable(getattr(se.SpecEditorApp, "_archive_keys", None)))
    check("单元格编辑拒绝 lo>=hi 与位数不足",
          "下限需小于上限" in inspect.getsource(se.SpecEditorApp._apply_cell_edit)
          and "至少需要" in inspect.getsource(se.SpecEditorApp._apply_cell_edit))
    fake = object.__new__(se.SpecEditorApp)
    fake.row_tree = {"columns": ("row", "type", "lo", "hi", "length", "value", "na")}
    check("_row_col_key 按列 key 反查",
          fake._row_col_key("#1") == "row" and fake._row_col_key("#7") == "na"
          and fake._row_col_key("#99") is None and fake._row_col_key("x") is None)
    check("字体族枚举复用与 DPI 适配函数存在",
          "fams" in inspect.signature(se._pick_font_family).parameters
          and callable(se.enable_dpi_awareness) and callable(se.apply_tk_dpi_scaling))
    src_se_ui = (inspect.getsource(se.SpecEditorApp._build_ui)
                 + inspect.getsource(se.SpecEditorApp._build_body_area))
    check("编辑器固定像素尺寸随 DPI 缩放",
          callable(getattr(se, "dpi_scale_factor", None))
          and callable(getattr(se.SpecEditorApp, "_px", None))
          and "rowheight=self._px(31)" in inspect.getsource(se.SpecEditorApp._build_style)
          and "self._px(440)" in src_se_ui and "self._px(330)" in src_se_ui
          and "weight=1" in src_se_ui
          and "self._px(138)" in inspect.getsource(se.SpecEditorApp._build_mid)
          and "self._px(width)" in inspect.getsource(se.SpecEditorApp._build_right))
    fake_sc = object.__new__(se.SpecEditorApp)
    fake_sc.ui_scale = 1.5
    fake_sc1 = object.__new__(se.SpecEditorApp)
    check("SpecEditorApp._px 按 ui_scale 换算（缺省 1.0）",
          fake_sc._px(100) == 150 and fake_sc._px(27) == 40 and fake_sc1._px(100) == 100)

    # 平台计量校验项目点击行 → 左侧行规格选中并滚动到同号行（回归：此前误用 app.items_panel.row_tree）
    class _FakeRowTree:
        def __init__(self):
            self.sel, self.foc, self.seen = [], [], []
        def exists(self, iid):
            return iid == "2"
        def selection_set(self, iid):
            self.sel.append(iid)
        def focus(self, iid):
            self.foc.append(iid)
        def see(self, iid):
            self.seen.append(iid)
    fake_rt = _FakeRowTree()
    fake_app2 = types.SimpleNamespace(
        row_tree=fake_rt, current_mat_obj=lambda: {}, _finish_pending_edit=lambda: True,
        _current_rows=lambda: [{"row": 1}, {"row": 2}, {"row": 3}],
        statuses=[], set_status=lambda text, kind="info": fake_app2.statuses.append((text, kind)),
    )
    fake_panel = object.__new__(se.ItemsPanel)
    fake_panel.app = fake_app2
    fake_panel.update_detail = lambda it: None
    fake_panel.tree = types.SimpleNamespace(selection=lambda: ("p3",))
    fake_panel.data = {"p3": {"row": 3, "name": "尺寸3"}}
    fake_panel.pick_row()
    ok_loc = (fake_rt.sel == ["2"] and fake_rt.foc == ["2"] and fake_rt.seen == ["2"]
              and fake_app2.statuses and fake_app2.statuses[-1][1] == "info"
              and "已定位到行规格第 3 行" in fake_app2.statuses[-1][0])
    fake_panel.tree = types.SimpleNamespace(selection=lambda: ("p9",))
    fake_panel.data = {"p9": {"row": 9, "name": "缺失项"}}
    fake_panel.pick_row()
    ok_loc2 = (fake_rt.sel == ["2"] and fake_app2.statuses[-1][1] == "warn"
               and "尚未配置" in fake_app2.statuses[-1][0])
    check("平台行点击定位左侧行规格（选中并滚到同号行；未配置只提示）", ok_loc and ok_loc2)

    # 反向：左侧行规格选中行变化 → 最右栏平台计量项目选中/滚动到同号行
    rev_calls, rev_detail = [], []
    fake_self = types.SimpleNamespace(
        items_panel=types.SimpleNamespace(select_platform_row=lambda n: rev_calls.append(n)),
        _selected_row_index=lambda: 2,
        _current_rows=lambda: [{"row": 1}, {"row": 2}, {"row": 3}],
    )
    se.SpecEditorApp._on_row_select(fake_self)
    fake_self.items_panel = None
    se.SpecEditorApp._on_row_select(fake_self)   # 无右栏时安全跳过
    class _FakePlatTree:
        def __init__(self):
            self.cur, self.sel, self.foc, self.seen = ("1",), [], [], []
        def exists(self, iid):
            return iid in ("1", "2")
        def selection(self):
            return self.cur
        def selection_set(self, iid):
            self.sel.append(iid); self.cur = (iid,)
        def focus(self, iid):
            self.foc.append(iid)
        def see(self, iid):
            self.seen.append(iid)
    pt = _FakePlatTree()
    rev_status = []
    fake_panel2 = object.__new__(se.ItemsPanel)
    fake_panel2.tree = pt
    fake_panel2.data = {"1": {"row": 1}, "2": {"row": 2, "name": "尺寸2"}}
    fake_panel2.update_detail = lambda it: rev_detail.append(it)
    fake_panel2.app = types.SimpleNamespace(set_status=lambda *a: rev_status.append(a))
    r1 = fake_panel2.select_platform_row(2)
    r2 = fake_panel2.select_platform_row(2)     # 已选中：不重复触发
    r3 = fake_panel2.select_platform_row(9)     # 平台无此号：返回 False
    check("行规格选中反向定位平台同号行（选中/滚动/更新详情；无匹配安全跳过）",
          rev_calls == [3]
          and "self.row_tree.bind(\"<<TreeviewSelect>>\", self._on_row_select" in inspect.getsource(se.SpecEditorApp._build_right)
          and r1 is True and r2 is True and r3 is False
          and pt.sel == ["2"] and pt.foc == ["2"] and pt.seen == ["2"]
          and len(rev_detail) == 1 and rev_detail[0].get("row") == 2
          and len(rev_status) == 1 and "平台计量项目第 2 行" in rev_status[0][0])

    src_picker = (inspect.getsource(mi._org_picker)
                  + inspect.getsource(mi._OrgPickerUI.__init__)
                  + inspect.getsource(mi._OrgPickerUI._bind_events))
    check("主程序启动界面 DPI 适配（_org_picker 含 --pick-org 非交互路径）",
          callable(getattr(mi, "enable_dpi_awareness", None))
          and callable(getattr(mi, "apply_tk_dpi_scaling", None))
          and callable(getattr(mi, "ui_px", None))
          and "enable_dpi_awareness()" in src_picker
          and "apply_tk_dpi_scaling(root)" in src_picker
          and "W = ui_px(root, 760)" in src_picker
          and "fit_window(first=True)" in src_picker
          and "if not interactive:\n            return" not in src_picker)

    class _FakeRoot:
        def winfo_fpixels(self, _spec):
            return 144.0

    check("ui_px 按屏幕 DPI 倍率换算（144dpi=1.5x）",
          mi.ui_px(_FakeRoot(), 760) == 1140 and mi.ui_px(_FakeRoot(), 110) == 165)
    check("_CLOSE_TOP_MD_JS 跳过守卫已接手关闭的弹窗",
          "__mideaLogged" in mi._CLOSE_TOP_MD_JS)
    check("死代码已清理（drain_dialog_guard / _VIS_MD_JS 无残留引用）",
          not hasattr(mi, "drain_dialog_guard") and not hasattr(mi, "_VIS_MD_JS")
          and "drain_dialog_guard" not in inspect.getsource(mi))

    old_uc = os.environ.pop("MIDEA_SEARCH_USER_CHROME", None)
    seen_cand_kw = []
    old_cands = mi_history.chrome_history_db_candidates
    mi_history.chrome_history_db_candidates = lambda **kw: (seen_cand_kw.append(kw), [])[1]
    try:
        mi.find_inspection_url_in_history("123456", "INV_X01")
        default_inc = seen_cand_kw[-1].get("include_user_chrome") if seen_cand_kw else None
        os.environ["MIDEA_SEARCH_USER_CHROME"] = "1"
        mi.find_inspection_url_in_history("123456", "INV_X01")
        env_inc = seen_cand_kw[-1].get("include_user_chrome") if len(seen_cand_kw) > 1 else None
    finally:
        mi_history.chrome_history_db_candidates = old_cands
        if old_uc is None:
            os.environ.pop("MIDEA_SEARCH_USER_CHROME", None)
        else:
            os.environ["MIDEA_SEARCH_USER_CHROME"] = old_uc
    check("历史记录默认只查 .chrome-bot，MIDEA_SEARCH_USER_CHROME=1 才含本机 Chrome",
          default_inc is False and env_inc is True
          and mi._history_roots.__defaults__ == (None, False)
          and mi_history.chrome_history_db_candidates.__defaults__ == (None, False)
          and mi._search_user_chrome_enabled() is False,
          f"{seen_cand_kw}")

    # --- 主程序：gen_value 截断 / QueryCapture / 送货单 URL / 台账锁 / 弹窗守卫 / CLI 参数
    g1_bad = raises(lambda: mi.gen_value({"hi": 1234, "lo": 1000, "length": 2}), ValueError)
    g2 = mi.gen_value({"hi": 250.9, "lo": 1, "length": 3})
    g3 = mi.gen_value({"hi": 2, "lo": 1, "length": 4})
    g4 = mi.gen_value({"hi": 2, "lo": 1, "length": 0})
    check("gen_value 结果长度不超过 length，整数位数不足直接抛 ValueError",
          g1_bad and len(g2) <= 3 and len(g3) <= 4 and len(g4) <= 1
          and g2.isdigit() and g3.replace(".", "", 1).isdigit(),
          f"{g2!r} {g3!r} {g4!r}")

    events = {}

    class _Req:
        def __init__(self, url):
            self.url = url

    class _Resp:
        def __init__(self, url, req, doc):
            self.url = url
            self.request = req
            self._doc = doc

        def json(self):
            return self._doc

    class _PageStub:
        def on(self, ev, fn):
            events[ev] = fn

    page_stub = _PageStub()
    qc = mi.QueryCapture(page_stub)
    old_req = _Req("https://x/getDelOrderInfoList?a=1")
    events["request"](old_req)                      # 发出旧请求（尚未响应）
    qc.arm()                                        # 开始新一轮查找
    events["response"](_Resp(old_req.url, old_req, {"data": {"list": ["old"]}}))
    check("QueryCapture arm 后忽略旧请求的晚到响应", qc.consume() is None)
    new_req = _Req("https://x/getDelOrderInfoList?a=2")
    new_resp = _Resp(new_req.url, new_req, {"data": {"list": ["new"]}})
    events["request"](new_req)
    events["response"](new_resp)
    check("QueryCapture 接受新请求响应并记录 last",
          qc.consume() == {"data": {"list": ["new"]}} and qc.last == {"data": {"list": ["new"]}})
    check("QueryCapture 无响应 consume 返回 None", qc.consume() is None)

    missing_ok = raises(lambda: mi._delivery_form_url({"itemCode": "1"}), RuntimeError)
    msg = ""
    try:
        mi._delivery_form_url({"itemCode": "1"})
    except RuntimeError as exc:
        msg = str(exc)
    check("_delivery_form_url 缺字段明确报错并列出缺失项",
          missing_ok and "缺少字段" in msg and "vendorCode" in msg, msg[:80])
    full = {"vendorCode": "V1", "organizationId": 9, "organizationCode": "INV_X01", "itemCode": "123456",
            "deliveryQuantity": 10, "barcodeNumber": "BC", "deliveryHeaderId": 7, "deliveryNumber": "DN1"}
    url = mi._delivery_form_url(full)
    check("_delivery_form_url 正常拼 URL", "orgId=9" in url and "itemCode=123456" in url, url[:80])

    old_ledger = mi_ledger.LEDGER
    try:
        mi_ledger.LEDGER = TMP / "ledger" / "ledger.csv"
        ok1 = mi.write_ledger(["t1", "INV_X01", "123456", "DN1", "Q1", "ok", "b1"])
        ok2 = mi.write_ledger(["t2", "INV_X01", "123456", "DN2", "Q2", "ok", "b2"])
        text = mi_ledger.LEDGER.read_text(encoding="utf-8-sig")
        check("write_ledger 追加写并返回 True",
              ok1 is True and ok2 is True and "DN1" in text and "DN2" in text, text[:80])
        check("write_ledger 保留锁文件（不删除，避免删锁竞态）",
              (TMP / "ledger" / "ledger.csv.lock").exists())
        mi_ledger.LEDGER = blocker / "sub" / "ledger.csv"
        with contextlib.redirect_stdout(io.StringIO()):
            wl_ok = mi.write_ledger(["x"])
        check("write_ledger 失败不抛异常返回 False", wl_ok is False)
    finally:
        mi_ledger.LEDGER = old_ledger

    class _GuardPage:
        def __init__(self):
            self.ev = 0
            self.init = 0

        def evaluate(self, js, *a):
            self.ev += 1
            return {}

        def add_init_script(self, js):
            self.init += 1

    gp = _GuardPage()
    mi._GUARD_INIT_PAGES.discard(id(gp))
    try:
        mi.install_dialog_guard(gp)
        mi.install_dialog_guard(gp)
        check("install_dialog_guard 每页面只 evaluate/注册一次", gp.ev == 1 and gp.init == 1, f"{gp.ev}/{gp.init}")
    finally:
        mi._GUARD_INIT_PAGES.discard(id(gp))
    check("dismiss_dialogs 单次 evaluate 聚合状态",
          "notice" in mi._DISMISS_STATE_JS and "drained" in mi._DISMISS_STATE_JS
          and "guard" in mi._DISMISS_STATE_JS
          and "_DISMISS_STATE_JS" in inspect.getsource(mi.dismiss_dialogs))

    class _FakeLoc:
        def __init__(self, path=""):
            self.path = path

        @property
        def first(self):
            return _FakeLoc(self.path + ".first")

        def filter(self, **kw):
            return _FakeLoc(self.path + ".filter")

        def nth(self, i):
            return _FakeLoc(self.path + f".nth({i})")

        def locator(self, sel):
            return _FakeLoc(self.path + f".locator({sel})")

        def count(self):
            return 0

    class _FakePage:
        def locator(self, sel, **kw):
            return _FakeLoc(f"locator({sel})")

    a, b = mi._item_code_inputs(_FakePage())
    check("_item_code_inputs 标签定位失败回退固定下标",
          a.path.endswith(".nth(15).locator(input).first") and b.path.endswith(".nth(16).locator(input).first"),
          f"{a.path} | {b.path}")

    class _FakeLoc2(_FakeLoc):
        @property
        def first(self):
            return _FakeLoc2(self.path + ".first")

        def filter(self, **kw):
            return _FakeLoc2(self.path + ".filter")

        def locator(self, sel):
            return _FakeLoc2(self.path + f".locator({sel})")

        def count(self):
            return 2

    class _FakePage2:
        def locator(self, sel, **kw):
            return _FakeLoc2(f"locator({sel})")

    a2, b2 = mi._item_code_inputs(_FakePage2())
    check("_item_code_inputs 优先按「物料编码」标签取两个输入框",
          a2.path.endswith(".locator(input:not([type=hidden])).nth(0)")
          and b2.path.endswith(".locator(input:not([type=hidden])).nth(1)"),
          f"{a2.path} | {b2.path}")

    check("_submit_text_kind / _submit_result_ok 判读",
          mi._submit_text_kind("提交成功") == "ok"
          and mi._submit_text_kind("提交成功，但存在重复数据失败") == "fail"
          and mi._submit_text_kind("请填写完整") == "fail"
          and mi._submit_text_kind("") == ""
          and mi._submit_result_ok("submitted") is True
          and mi._submit_result_ok("toast:操作成功") is True
          and mi._submit_result_ok("toast:提交失败") is False
          and mi._submit_result_ok("modal:xxx") is False)
    check("CLI 开关与参数识别",
          "--cli" in mi.CLI_OPTION_NAMES
          and "--encrypt-credentials" in mi.CLI_OPTION_NAMES
          and mi._argv_requests_cli(["--org", "INV_X01"]) is True
          and mi._argv_requests_cli(["--help"]) is True
          and mi._argv_requests_cli(["--org=INV_X01"]) is True
          and mi._argv_requests_cli(["--max", "2"]) is True
          and mi._argv_requests_cli(["误拖的文件.txt"]) is False
          and mi._argv_requests_cli([]) is False)
    args_obj = types.SimpleNamespace(org=["X01,M02", "INV_M03"])
    check("_org_codes_from_args 去重并补 INV_ 前缀",
          mi._org_codes_from_args(args_obj) == ["INV_X01", "INV_M02", "INV_M03"],
          str(mi._org_codes_from_args(args_obj)))
    args_default = types.SimpleNamespace(org=None)
    default_code = mi._default_org_code()
    check("_org_codes_from_args 默认取规格表第一个可执行组织",
          mi._org_codes_from_args(args_default) == ([default_code] if default_code else []))

    # --- 挂机模式：CLI 解析、参数归一、轮询间隔、批次返回值、循环/停止行为
    pa_loop = mi._build_arg_parser().parse_args(["--loop", "--loop-interval", "5", "--max", "0"])
    check("CLI 支持 --loop / --loop-interval 且纳入 CLI 参数识别",
          pa_loop.loop is True and pa_loop.loop_interval == 5.0 and pa_loop.max == 0
          and "--loop" in mi.CLI_OPTION_NAMES and "--loop-interval" in mi.CLI_OPTION_NAMES
          and mi._argv_requests_cli(["--loop"]) is True
          and mi._argv_requests_cli(["--loop-interval=5"]) is True)
    check("_loop_interval_of 默认 30 / 最小 1 / 非法回退 30",
          mi._loop_interval_of(types.SimpleNamespace()) == 30.0
          and mi._loop_interval_of(types.SimpleNamespace(loop_interval=0)) == 1.0
          and mi._loop_interval_of(types.SimpleNamespace(loop_interval=-5)) == 1.0
          and mi._loop_interval_of(types.SimpleNamespace(loop_interval="bad")) == 30.0
          and mi._loop_interval_of(types.SimpleNamespace(loop_interval=12.5)) == 12.5)
    a_dry = types.SimpleNamespace(dry_run=True, fill_only="", max=0, loop=True)
    with contextlib.redirect_stdout(io.StringIO()):
        mi._normalize_run_mode(a_dry)
    check("干跑模式归一：忽略 --loop + 连续处理改为每组织 1 单",
          a_dry.loop is False and a_dry.max == 1, f"{a_dry.loop} {a_dry.max}")
    a_fill = types.SimpleNamespace(dry_run=False, fill_only="123456", max=0, loop=True)
    with contextlib.redirect_stdout(io.StringIO()):
        mi._normalize_run_mode(a_fill)
    check("调试填表忽略 --loop 且不动 max", a_fill.loop is False and a_fill.max == 0)
    a_live = types.SimpleNamespace(dry_run=False, fill_only="", max=0, loop=True)
    with contextlib.redirect_stdout(io.StringIO()):
        mi._normalize_run_mode(a_live)
    check("正式模式 --loop 保留且 max=0 不被改写", a_live.loop is True and a_live.max == 0)

    cfg_batch = {"orgs": {"INV_X01": {"set": "A", "name": "一"}}, "sets": {"A": {"materials": {}}}}
    old_goto_b, old_one_b = mi_runner.goto_query, mi_runner.one_order
    seq_b = iter([("123456", "done"), (None, "empty")])
    mi_runner.goto_query = lambda page, org: None
    mi_runner.one_order = lambda page, cap, org, mats, dry_run, set_name="", **kw: next(seq_b)
    try:
        args_b = types.SimpleNamespace(dry_run=False, max=0)
        buf_batch = io.StringIO()
        with contextlib.redirect_stdout(buf_batch):
            ok_b, done_b = mi._run_org_batch(None, None, cfg_batch, [("INV_X01", "A", {"materials": {}})], args_b, final=False)
        batch_log = buf_batch.getvalue()
        check("_run_org_batch 返回 (是否全部正常, 完成单数) 且挂机轮次打印「本轮汇总」",
              ok_b is True and done_b == 1 and "本轮汇总" in batch_log and "本次汇总" not in batch_log,
              f"{ok_b} {done_b} {batch_log[-80:]!r}")
    finally:
        mi_runner.goto_query, mi_runner.one_order = old_goto_b, old_one_b

    old_title = mi_runner._set_console_title
    titles = []
    mi_runner._set_console_title = lambda t: titles.append(t)
    try:
        finals = []
        round_seq = [(True, 2), (True, 0), (False, 0)]
        def _fake_batch(page, cap, config, targets, args, final=True):
            finals.append(final)
            return round_seq[min(len(finals) - 1, len(round_seq) - 1)]
        sleeps = []
        def _fake_sleep(sec):
            sleeps.append(sec)
            if len(sleeps) >= 3:
                raise KeyboardInterrupt
        recovered = []
        args_lp = types.SimpleNamespace(loop_interval=1.5, max=1)
        buf_loop = io.StringIO()
        with contextlib.redirect_stdout(buf_loop):
            stopped = raises(lambda: mi._run_loop(None, None, cfg_batch, [], args_lp, sleep_fn=_fake_sleep,
                                                  batch_fn=_fake_batch, recover_fn=lambda: recovered.append(1)),
                             KeyboardInterrupt)
        loop_log = buf_loop.getvalue()
        check("挂机循环：有单立即下一轮、无单/异常按间隔重试、Ctrl+C 停止并还原标题",
              stopped and finals == [False, False, False, False]
              and sleeps == [1.5, 1.5, 3.0] and len(recovered) == 2
              and "挂机模式已启动" in loop_log and "Ctrl+C" in loop_log
              and "已手动停止挂机" in loop_log and "挂机不会退出" in loop_log
              and titles[0].startswith("美的送货检验 · 挂机运行中")
              and titles[-1] == "美的送货检验 · 运行日志",
              f"{finals} {sleeps} {recovered} {titles}")
    finally:
        mi_runner._set_console_title = old_title
    out_file = TMP / "emit" / "res.json"
    pay = {"ok": True, "n": 1}
    check("_emit_json_result 写文件成功", mi._emit_json_result(pay, "", out_file, "结果") is True
          and json.loads(out_file.read_text(encoding="utf-8")) == pay)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        p_ok = mi._emit_json_result(pay, "PREFIX:", "-", "结果")
    check("_emit_json_result '-' 打印带前缀 JSON",
          p_ok and buf.getvalue().strip().startswith("PREFIX:{"), buf.getvalue()[:60])
    with contextlib.redirect_stdout(io.StringIO()):
        emit_bad = mi._emit_json_result(pay, "", blocker / "x.json", "结果")
    check("_emit_json_result 写文件失败返回 False", emit_bad is False)

    src_hooks = inspect.getsource(mi._OrgPickerUI._install_test_hooks)
    check("启动界面自动化钩子已外置",
          "import picker_test_hooks" in src_hooks
          and "picker_test_hooks.install" in src_hooks)
    import picker_test_hooks  # noqa: E402
    check("picker_test_hooks.install 可调用", callable(picker_test_hooks.install))


