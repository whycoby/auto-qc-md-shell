# -*- coding: utf-8 -*-
from .common import *


def test_archive():
    d = TMP / "archive"
    p = d / "platform_items.json"
    payload = {"ok": True, "org": "INV_X01", "item": "123456", "count": 1, "fetched_at": "2026-12-21 10:00:00",
               "items": [{"row": 1, "name": "外观", "category": "计量", "lo": 1, "hi": 2}]}
    se.items_archive_save(p, "INV_X01", "123456", payload)
    got = se.items_archive_load(p, "INV_X01", "123456")
    check("存档往返", got == payload, str(got)[:80])
    doc = json.loads(p.read_text(encoding="utf-8"))
    check("存档为可读 UTF-8 JSON（含 items 键）", isinstance(doc.get("items"), dict) and any("INV_X01|123456" in k for k in doc["items"]))
    check("存档写入后锁文件已清理", not (d / "platform_items.json.lock").exists())
    check("未命中返回 None", se.items_archive_load(p, "INV_M99", "000") is None)
    check("ok 不为真返回 None", se.items_archive_save(p, "INV_X01", "999999", {"ok": False}) is None
          or se.items_archive_load(p, "INV_X01", "999999") is None)

    # 损坏自愈
    p.write_text("not json", encoding="utf-8")
    check("损坏存档读取返回 None", se.items_archive_load(p, "INV_X01", "123456") is None)
    se.items_archive_save(p, "INV_X01", "123456", payload)
    check("损坏存档改名 .bad-* 后重建", any(x.name.startswith("platform_items.json.bad-") for x in d.iterdir())
          and se.items_archive_load(p, "INV_X01", "123456") == payload)

    # 锁：占用时超时失败；stale 锁自动清理
    lock_target = d / "locktest.json"
    with se._ArchiveLock(lock_target, timeout=1.0):
        lp = Path(str(lock_target) + ".lock")
        check("持锁期间锁文件存在", lp.is_file())
        check("锁被占用时超时报错", raises(lambda: se._ArchiveLock(lock_target, timeout=0.2).__enter__(), RuntimeError))
    check("释放后锁文件删除", not lp.is_file())
    old = time.time() - 120
    lp.write_text("stale", encoding="utf-8")
    os.utime(lp, (old, old))
    with se._ArchiveLock(lock_target, timeout=1.0, stale_after=30.0):
        check("stale 锁被自动清理后可获取", True)
    check("stale 锁释放后清理", not lp.is_file())


# ------------------------------------------------------------------ 4. 本机 UI 偏好

def test_ui_state():
    check("ui_state 路径受 SPEC_EDITOR_UI_STATE 控制", se.ui_state_path() == TMP / "ui_state.json")
    check("无文件时返回空 dict", se.load_ui_state() == {})
    state = {"geometry": "1400x760+100+50", "auto_fetch_items": False}
    check("save_ui_state 成功", se.save_ui_state(state) is True)
    check("load_ui_state 往返", se.load_ui_state() == state, str(se.load_ui_state()))
    se.ui_state_path().write_text("{broken", encoding="utf-8")
    check("ui_state 损坏返回空 dict", se.load_ui_state() == {})
    # 窗口几何解析：多显示器负坐标会被 Tk 写成 "+-8"（或 --8），不能直接 int()
    pg = se.parse_window_geometry
    check("几何解析 常规", pg("1400x760+100+50") == (1400, 760, 100, 50), str(pg("1400x760+100+50")))
    check("几何解析 负坐标 +-8", pg("1680x800+-8+50") == (1680, 800, -8, 50), str(pg("1680x800+-8+50")))
    check("几何解析 负坐标 --8", pg("1680x800--8+50") == (1680, 800, -8, 50), str(pg("1680x800--8+50")))
    check("几何解析 负 y", pg("1200x700+10+-20") == (1200, 700, 10, -20), str(pg("1200x700+10+-20")))
    check("几何解析 无法解析返回 None",
          pg("abc") is None and pg("") is None and pg(None) is None and pg("1400x760") is None)
    check("open_embedded 构造失败会清理并抛错", "except Exception:" in inspect.getsource(se.open_embedded))

    class _StubFont:
        def measure(self, s):
            return len(s) * 10

        def metrics(self, _k):
            return 14

    sf = _StubFont()
    wl = se._wrap_text_px
    check("_wrap_text_px 中文逐字折行", wl("中文中文中文", 20, sf) == ["中文", "中文", "中文"],
          str(wl("中文中文中文", 20, sf)))
    check("_wrap_text_px 空白处可断且去尾空格", wl("a b c", 30, sf) == ["a b", "c"],
          str(wl("a b c", 30, sf)))
    check("_wrap_text_px 超长 ASCII 串逐字符拆", wl("abcdefgh", 40, sf) == ["abcd", "efgh"],
          str(wl("abcdefgh", 40, sf)))
    check("_wrap_text_px 保留换行与空行", wl("a\n\nb", 100, sf) == ["a", "", "b"],
          str(wl("a\n\nb", 100, sf)))
    src_items = inspect.getsource(se.ItemsPanel._render_status)
    check("状态行渲染限制 2 行并提供点击查看全文",
          "len(lines) > 2" in src_items and "点击查看全文" in src_items)
    src_empty = inspect.getsource(se.ItemsPanel._refit_empty)
    check("空态提示按列表高度限制行数", "max_lines" in src_empty and "_empty_truncated" in src_empty)
    check("空态隐藏后布局变化不再重新显示", "_empty_showing" in src_empty)
    check("_hide_empty 清空文案并 place_forget",
          "_empty_full = \"\"" in inspect.getsource(se.ItemsPanel._hide_empty)
          and "place_forget" in inspect.getsource(se.ItemsPanel._hide_empty))
    src_render_items = inspect.getsource(se.ItemsPanel.render)
    check("拉取成功有数据时走 _hide_empty（不再残留旧空态）",
          "self._hide_empty()" in src_render_items and "self.empty_lbl.place_forget()" not in src_render_items)
    check("空态以列表本体为参照定位（in_=tree，不遮挡滚动条）",
          "in_=tree" in src_empty and "_empty_area_size" in src_empty
          and "lbl.place(relx=0.5, rely=0.42, anchor=\"center\")" not in src_empty)

    class _LblStub:
        def __init__(self):
            self.placed = False
            self.kw = {}
            self.place_kw = {}

        def config(self, **kw):
            self.kw.update(kw)

        def place(self, **kw):
            self.placed = True
            self.place_kw = dict(kw)

        def place_forget(self):
            self.placed = False

        def lift(self):
            pass

        def cget(self, _k):
            return ""

    class _HostStub:
        def winfo_width(self):
            return 300

        def winfo_height(self):
            return 340

    class _TreeStub:
        master = _HostStub()

        def winfo_width(self):
            return 260

        def winfo_height(self):
            return 300

    ip = object.__new__(se.ItemsPanel)
    ip.empty_lbl = _LblStub()
    ip.tree = _TreeStub()
    ip._empty_full = ""
    ip._empty_truncated = False
    ip._empty_showing = False
    ip._empty_wrap_base = 276
    ip._empty_font_obj = sf
    ip._show_empty("正在拉取平台计量项目…\n（打开该物料检验表并读取，只读）")
    check("空态 _show_empty 会显示提示", ip.empty_lbl.placed and ip._empty_showing)
    check("空态可用区域为列表本体（不含右侧滚动条）", ip._empty_area_size() == (260, 300),
          str(ip._empty_area_size()))
    check("空态以列表本体为参照定位且折行宽度不超出列表区",
          ip.empty_lbl.place_kw.get("in_") is ip.tree and ip.empty_lbl.place_kw.get("relx") == 0.5
          and int(ip.empty_lbl.kw.get("wraplength", 999)) <= 260 - 28,
          str(ip.empty_lbl.place_kw) + " wl=" + str(ip.empty_lbl.kw.get("wraplength")))
    ip._hide_empty()
    check("_hide_empty 隐藏提示并清空标志", (not ip.empty_lbl.placed) and (not ip._empty_showing)
          and ip._empty_full == "", f"placed={ip.empty_lbl.placed} showing={ip._empty_showing}")
    ip._refit_empty()
    ip._refit_empty(place=True)
    check("隐藏后 _refit_empty（布局变化回调）不会重新盖回提示", not ip.empty_lbl.placed,
          str(ip.empty_lbl.placed))
    ip._show_empty("拉取失败\n模拟错误\n\n点右上角「刷新」重试")
    ip._refit_empty()
    check("失败空态在布局变化后保持显示", ip.empty_lbl.placed and ip._empty_showing)
    ip.empty_lbl.placed = False
    ip._show_empty("")
    check("空文案不显示空态", not ip.empty_lbl.placed and not ip._empty_showing)


# ------------------------------------------------------------------ 5. 主程序

