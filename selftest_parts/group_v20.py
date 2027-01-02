# -*- coding: utf-8 -*-
"""v20 规格编辑器「与平台行数核对」提醒自检：纯函数 row_count_check、物料列表 ⚠ 标记、右栏状态提醒与「行数核对」按钮。"""
from __future__ import annotations

import inspect
from pathlib import Path
import io

from selftest_parts.common import check

import spec_editor as se
import editor_app as _editor_app
import editor_items_panel as _items_panel
import editor_items_panel_ui as _items_panel_ui
import editor_items_panel_fetch as _items_panel_fetch
import editor_items_panel_batch as _items_panel_batch
import editor_items_panel_tools as _items_panel_tools


def test_row_count_check():
    f = se.row_count_check
    ok = f([{}, {}], {"ok": True, "count": 2})
    check("行数核对: 规格与平台一致返回 ok", ok["status"] == "ok" and ok["spec"] == 2 and ok["platform"] == 2,
          str(ok))
    more = f([{}] * 39, {"ok": True, "count": 36})
    check("行数核对: 规格比平台多 → mismatch 并给出多出行数",
          more["status"] == "mismatch" and more["diff"] == 3 and "多 3 行" in more["text"], str(more))
    less = f([{}], {"ok": True, "items": [{}, {}, {}]})
    check("行数核对: 无 count 字段时按 items 长度计；规格更少提示少填风险",
          less["status"] == "mismatch" and less["platform"] == 3 and "少 2 行" in less["text"], str(less))
    unk = f([{}] * 5, None)
    check("行数核对: 无平台存档返回 unknown 不影响编辑", unk["status"] == "unknown" and unk["spec"] == 5, str(unk))
    bad = f([{}], {"ok": False, "error": "x"})
    check("行数核对: 拉取失败 payload 视作无法核对", bad["status"] == "unknown", str(bad))

    # 真实案例回归：99000000000002 规格 39 行 / 平台存档 36 行
    real = f([{}] * 39, {"ok": True, "count": 36})
    check("行数核对: 真实案例（39 行规格 vs 36 行平台）判定不一致", real["status"] == "mismatch" and real["diff"] == 3)


def test_material_list_marker():
    class _Stub:
        def __init__(self, plat):
            self.plat = plat

        def _platform_count_for(self, code, orgs):
            return self.plat

        def _current_orgs_for_set(self):
            return ["INV_X01"]

    mat = {"mode": "fill", "rows": [{}] * 39}
    vals = _editor_app.SpecEditorApp._mat_row_values(_Stub(36), "99000000000002", mat, {"99000000000002"})
    check("物料列表「存档」列：已存档且行数不一致显示 ⚠",
          vals[2] == 39 and vals[3] == "⚠", str(vals))
    vals_ok = _editor_app.SpecEditorApp._mat_row_values(_Stub(39), "99000000000002", mat, {"99000000000002"})
    check("物料列表「存档」列：行数一致显示 ●", vals_ok[3] == "●", str(vals_ok))
    vals_none = _editor_app.SpecEditorApp._mat_row_values(_Stub(None), "X", mat, {"X"})
    check("物料列表「存档」列：平台行数未知按已存档显示 ●", vals_none[3] == "●", str(vals_none))
    vals_noarch = _editor_app.SpecEditorApp._mat_row_values(_Stub(36), "99000000000002", mat, set())
    check("物料列表「存档」列：未存档显示 —", vals_noarch[3] == "—", str(vals_noarch))


def test_revise_rows_by_diff():
    f = se.revise_rows_by_diff
    plat = [{"row": i, "name": f"项目{i}"} for i in range(1, 37)]   # 平台 36 行（无数值 → 草稿为 NA 行）
    existing = [{"row": i, "type": "num", "lo": 1.0, "hi": 2.0, "length": 4} for i in range(1, 37)]
    existing += [{"row": 37, "type": "na", "na": True}, {"row": 38, "type": "na", "na": True},
                 {"row": 39, "type": "na", "na": True}]
    new_rows, added, removed = f(existing, plat)
    check("差异修订: 规格 39 行 vs 平台 36 行 → 只删 37/38/39，1~36 原样保留",
          len(new_rows) == 36 and removed == [37, 38, 39] and added == []
          and new_rows[0] is existing[0] and new_rows[-1] is existing[35], f"len={len(new_rows)} {added} {removed}")

    plat4 = [{"row": i, "min": "1.0", "max": "2.0"} for i in range(1, 5)]
    existing2 = [{"row": 1, "type": "na", "na": True}, {"row": 2, "type": "na", "na": True}]
    new2, added2, removed2 = f(existing2, plat4)
    check("差异修订: 规格 2 行 vs 平台 4 行 → 只补 3/4 两行，原有行不动",
          len(new2) == 4 and added2 == [3, 4] and removed2 == []
          and new2[0] is existing2[0] and new2[1] is existing2[1]
          and new2[2].get("type") == "num" and new2[3].get("type") == "num", str(new2))

    # 全量重建（生成行规格）同源：rows_from_platform_items
    full = se.rows_from_platform_items(plat)
    check("全覆盖重建: 行数与平台项目一致（36 行）", len(full) == 36 and all(r.get("type") == "na" for r in full))
    new3, added3, removed3 = f([], plat4)
    check("差异修订: 规格 0 行 vs 平台 4 行 → 补齐 4 行", len(new3) == 4 and added3 == [1, 2, 3, 4] and removed3 == [])


def test_align_rows_to_platform():
    f = se.align_rows_to_platform
    plat = [{"row": i, "name": f"项目{i}"} for i in range(1, 37)]
    existing = [{"row": i, "type": "num", "lo": 1.0, "hi": 2.0, "length": 4} for i in range(1, 37)]
    existing += [{"row": i, "type": "na", "na": True} for i in (37, 38, 39)]
    res = f(existing, plat)
    check("NA 对齐: 规格 39 行 vs 平台 36 行（多出为 NA 行）→ 删 37/38/39，1~36 原样保留",
          res["ok"] and len(res["rows"]) == 36 and res["removed"] == [37, 38, 39] and res["added"] == []
          and res["rows"][0] is existing[0], str(res)[:120])

    plat27 = [{"row": i, "name": f"项目{i}", "min": "≥1", "max": "≤2"} for i in range(1, 28)]
    existing17 = [{"row": i, "type": "na", "na": True} for i in range(1, 18)]
    res2 = f(existing17, plat27)
    check("NA 对齐: 规格 17 行 vs 平台 27 行 → 补 18~27 共 10 行 NA，原有行保留",
          res2["ok"] and len(res2["rows"]) == 27 and res2["added"] == list(range(18, 28))
          and res2["removed"] == [] and all(r.get("type") == "na" for r in res2["rows"][17:])
          and res2["rows"][0] is existing17[0], str(res2)[:120])

    stale_rows = [{"row": i, "type": "na", "na": True} for i in range(1, 37)]
    stale_rows.append({"row": 37, "type": "num", "lo": 1.0, "hi": 2.0, "length": 4})
    res3 = f(stale_rows, plat)
    check("NA 对齐: 多出的行含数值/固定值行 → 规格过期（ok=False，stale 指出行号），不改动",
          res3["ok"] is False and res3["stale"] == [37] and len(res3["rows"]) == 37, str(res3)[:120])


def test_items_panel_wiring():
    src = "\n".join(inspect.getsource(m) for m in (
        _items_panel, _items_panel_ui, _items_panel_fetch, _items_panel_batch, _items_panel_tools))
    check("右栏: 新增「行数核对」按钮并绑定 row_count_check_clicked",
          '"行数核对"' in src and "self.row_count_check_clicked" in src and "def row_count_check_clicked" in src)
    check("右栏: 状态文本在行数不一致时给出 ⚠ 提醒（并转为警示色）",
          "row_count_check(rows, payload)" in src and "mismatch_note" in src
          and "AMBER if (mismatch_note or range_note)" in src)
    check("右栏: 状态文本在数值超出平台上下限时给出 ⚠ 数值范围核对提醒",
          "range_check_rows(rows, items)" in src and "数值范围核对" in src and "range_note" in src)
    dlg_src = inspect.getsource(_items_panel.ItemsPanel._open_row_check_dialog)
    apply_src = inspect.getsource(_items_panel.ItemsPanel._apply_row_revision)
    check("核对弹框: 提供「按平台全覆盖重建」与「仅修订差异行（补/删）」两个选项",
          "按平台全覆盖重建" in dlg_src and "仅修订差异行" in dlg_src
          and '"full"' in dlg_src and '"diff"' in dlg_src)
    check("核对弹框: 清单单选，两个修订动作只作用于选中的物料",
          'selectmode="browse"' in dlg_src and "tree.selection()" in dlg_src
          and "showwarning" in dlg_src and "_apply_row_revision(targets, mode)" in dlg_src
          and "全选" not in dlg_src and "可多选" not in dlg_src, dlg_src[:0])
    check("核对弹框: 未选中任何物料时默认修订左侧当前物料",
          'getattr(app, "current_mat", "")' in dlg_src and "sel = [cur]" in dlg_src)
    check("右栏工具条: 两行按钮各用竖线分组（生成行规格 | 导出…；拉取… | 行数核对）",
          src.count('tk.Frame(tools_row1, bg=LINE, width=1, height=16)') == 1
          and src.count('tk.Frame(tools_row2, bg=LINE, width=1, height=16)') == 1)
    check("修订应用: 全覆盖走 rows_from_platform_items，差异修订走 revise_rows_by_diff，并记撤销/标脏/刷新",
          "rows_from_platform_items(items)" in apply_src and "revise_rows_by_diff" in apply_src
          and "_record_undo" in apply_src and "_mark_dirty" in apply_src
          and "_refresh_material_list" in apply_src)
    check("核对弹框: 提供「按 NA 对齐」选项（运行时规则，走 align_rows_to_platform）",
          "按 NA 对齐" in dlg_src and '"align"' in dlg_src and "align_rows_to_platform" in apply_src
          and "align_rows_to_platform" in inspect.getsource(_items_panel_tools))




def test_apply_row_revision_method():
    class _App:
        def __init__(self):
            self.calls = []
            self.current_mat = None
            self.items_panel = None

        def _record_undo(self, label):
            self.calls.append(("undo", label))

        def _mark_dirty(self):
            self.calls.append(("dirty",))

        def _refresh_material_list(self):
            self.calls.append(("list",))

        def _refresh_detail(self):
            self.calls.append(("detail",))

        def _refresh_rows(self):
            self.calls.append(("rows",))

        def _refresh_org_cards(self):
            self.calls.append(("orgs",))

    class _Stub:
        def __init__(self, mats):
            self.mats = mats
            self.app = _App()

        def current_set_materials(self):
            return self.mats

    payload = {"ok": True, "count": 1, "items": [{"row": 1, "name": "尺寸"}]}
    mats = {"123456": {"mode": "fill", "rows": [{"row": i, "type": "na", "na": True} for i in (1, 2, 3)]}}
    stub = _Stub(mats)
    mismatch = [{"code": "123456", "payload": payload, "chk": {"status": "mismatch"}}]
    n, added, removed, skipped, fixed_n, stale = _items_panel.ItemsPanel._apply_row_revision(stub, mismatch, "diff")
    calls = [c[0] for c in stub.app.calls]
    check("修订应用（真实方法）: 差异修订只删多余行并记撤销/标脏/刷新",
          n == 1 and added == 0 and removed == 2 and fixed_n == 0 and len(mats["123456"]["rows"]) == 1
          and "undo" in calls and "dirty" in calls and "list" in calls,
          f"{n} add={added} rem={removed} calls={calls}")
    mats2 = {"123456": {"mode": "noop", "rows": []}, "654321": {"mode": "fill", "rows": [{"row": 1, "type": "na"}]}}
    stub2 = _Stub(mats2)
    mismatch2 = [{"code": "123456", "payload": payload, "chk": {"status": "mismatch"}}]
    n2, _a2, _r2, _s2, _f2, _st2 = _items_panel.ItemsPanel._apply_row_revision(stub2, mismatch2, "full")
    check("修订应用（真实方法）: 全覆盖按平台重设行规格并切回正常填表",
          n2 == 1 and len(mats2["123456"]["rows"]) == 1 and mats2["123456"]["mode"] == "fill"
          and len(mats2["654321"]["rows"]) == 1,
          str(mats2))
    mats3 = {"123456": {"mode": "fill", "rows": [{"row": 1, "type": "na", "na": True},
                                                  {"row": 2, "type": "na", "na": True},
                                                  {"row": 3, "type": "na", "na": True}]}}
    stub3 = _Stub(mats3)
    n3, a3, r3, _s3, _f3, st3 = _items_panel.ItemsPanel._apply_row_revision(stub3, mismatch, "align")
    check("修订应用（真实方法）: 按 NA 对齐只删多余 NA 行、不改动原有行",
          n3 == 1 and a3 == 0 and r3 == 2 and st3 == [] and len(mats3["123456"]["rows"]) == 1
          and mats3["123456"]["rows"][0].get("row") == 1, str(mats3))
    mats4 = {"123456": {"mode": "fill", "rows": [{"row": 1, "type": "num", "lo": 1.0, "hi": 2.0, "length": 4},
                                                  {"row": 2, "type": "num", "lo": 1.0, "hi": 2.0, "length": 4}]}}
    stub4 = _Stub(mats4)
    n4, _a4, _r4, _s4, _f4, st4 = _items_panel.ItemsPanel._apply_row_revision(stub4, mismatch, "align")
    check("修订应用（真实方法）: 按 NA 对齐遇到平台删掉测量/固定值行 → 规格过期不改动",
          n4 == 0 and st4 and st4[0][0] == "123456" and len(mats4["123456"]["rows"]) == 2, str(st4))


def test_range_check():
    f = se.row_range_check
    item = {"row": 1, "name": "尺寸", "min": "≥5.9", "max": "≤6.1"}
    ok_num = {"row": 1, "type": "num", "lo": 5.9, "hi": 6.1, "length": 4}
    r = f(ok_num, item)
    check("数值范围: 生成区间落在平台上/下限内 → ok", r["ok"] is True, str(r))
    out_num = {"row": 1, "type": "num", "lo": 1.0, "hi": 2.0, "length": 4}
    r2 = f(out_num, item)
    check("数值范围: 生成区间低于平台下限 → 报问题并写明平台下限",
          r2["ok"] is False and any("5.9" in m for m in r2["issues"]), str(r2))
    hi_num = {"row": 1, "type": "num", "lo": 6.05, "hi": 6.2, "length": 4}
    r3 = f(hi_num, item)
    check("数值范围: 可能生成的最大值超过平台上限 → 报问题并写明平台上限",
          r3["ok"] is False and any("6.1" in m for m in r3["issues"]), str(r3))
    na_row = {"row": 2, "type": "na", "na": True}
    check("数值范围: NA 行不判错（平台下拉本就允许 NA）", f(na_row, item)["ok"] is True)
    const_bad = {"row": 1, "type": "const", "value": 9.9, "length": 4}
    check("数值范围: 固定值超出平台上下限 → 报问题", f(const_bad, item)["ok"] is False)
    const_ok = {"row": 1, "type": "const", "value": 6.0, "length": 4}
    check("数值范围: 固定值在范围内 → ok", f(const_ok, item)["ok"] is True)
    no_limit = {"row": 1, "name": "外观"}
    check("数值范围: 数值行但平台未设上下限 → 报问题（应为 NA）", f(out_num, no_limit)["ok"] is False)
    bad_num = {"row": 1, "type": "num", "lo": "x", "hi": 2.0, "length": 4}
    check("数值范围: 数值区间非法 → 报问题", f(bad_num, item)["ok"] is False)

    rows = [out_num, na_row, {"row": 3, "type": "num", "lo": 5.9, "hi": 6.1, "length": 4}]
    items = [{"row": 1, "min": "≥5.9", "max": "≤6.1"}, {"row": 2}, {"row": 3, "min": "≥5.9", "max": "≤6.1"}]
    agg = se.range_check_rows(rows, items)
    check("数值范围: range_check_rows 汇总越界行号", agg["ok"] is False and len(agg["issues"]) == 1
          and "第 1 行" in agg["issues"][0] and agg["checked"] == 3, str(agg))
    agg_ok = se.range_check_rows([na_row], [{"row": 1}])
    check("数值范围: 全部合规（含 NA）→ ok", agg_ok["ok"] is True, str(agg_ok))

    fixed_rows, added, removed = se.revise_rows_by_diff(rows, items, fix_range=True)
    check("数值范围: 差异修订 fix_range 把越界数值行收拢回平台上下限内",
          se.range_check_rows(fixed_rows, items)["ok"] is True and added == [] and removed == [],
          str(fixed_rows))
    plain, _a, _r = se.revise_rows_by_diff([out_num], items, fix_range=False)
    check("数值范围: fix_range=False 保持原值不动", plain[0].get("lo") == 1.0, str(plain))


def test_row_range_red_marks():
    build_src = inspect.getsource(_editor_app.SpecEditorApp._build_right)
    rows_src = inspect.getsource(_editor_app.SpecEditorApp._refresh_rows)
    marks_src = inspect.getsource(_editor_app.SpecEditorApp._refresh_row_range_tags)
    check("行规格表: 越界行标签 range_bad 用红色（DANGER）显示",
          'tag_configure("range_bad", foreground=DANGER)' in build_src)
    check("行规格表: 渲染时按平台上下限给越界行打 range_bad 标签",
          "_range_bad_row_indexes(rows)" in rows_src and '"range_bad"' in rows_src)
    check("行规格表: 平台存档刷新后只重刷红字标签（不重建表格）",
          "_range_bad_row_indexes(rows)" in marks_src and "_range_bad_row_indexes" in marks_src)
    panel_src = inspect.getsource(_items_panel.ItemsPanel.render)
    check("右栏: 平台数据渲染完成后同步刷新行规格表红字标记",
          "app._refresh_row_range_tags()" in panel_src)

    class _Stub:
        current_mat = "123456"

        def __init__(self, payload):
            self.payload = payload

        def _items_key(self):
            return ("INV_T1", "123456")

        def _items_lookup(self, key):
            return self.payload

    rows = [
        {"row": 1, "type": "num", "lo": 1.0, "hi": 2.0, "length": 4},
        {"row": 2, "type": "num", "lo": 5.9, "hi": 6.1, "length": 4},
        {"row": 3, "type": "na", "na": True},
    ]
    payload = {"items": [{"row": 1, "min": "≥5.9", "max": "≤6.1"},
                         {"row": 2, "min": "≥5.9", "max": "≤6.1"},
                         {"row": 3, "min": "≥5.9", "max": "≤6.1"}]}
    bad = _editor_app.SpecEditorApp._range_bad_row_indexes(_Stub(payload), rows)
    check("行规格表: 只标出越界的第 1 行（合规数值行与 NA 行不标红）", bad == {0}, str(bad))
    none_bad = _editor_app.SpecEditorApp._range_bad_row_indexes(_Stub(None), rows)
    check("行规格表: 无平台存档时不标红", none_bad == set(), str(none_bad))


def test_toplevel_icon_hook():
    import tkinter as tk
    import editor_core as ec
    check("弹窗图标: editor_core 提供 gsc_icon_path / install_toplevel_icon_hook",
          callable(getattr(ec, "gsc_icon_path", None))
          and callable(getattr(ec, "install_toplevel_icon_hook", None)))
    ico = ec.gsc_icon_path()
    check("弹窗图标: 能找到主程序图标文件 gsc_icon.ico", ico is not None and ico.is_file(), str(ico))
    called = []
    orig = tk.Wm.iconbitmap
    root = tk.Tk()
    root.withdraw()
    try:
        tk.Wm.iconbitmap = lambda self, *a, **k: called.append(a) or None
        ec._TOPLEVEL_ICON_HOOKED = False
        ec.install_toplevel_icon_hook()
        t = tk.Toplevel(root)
        before_map = list(called)
        t.update()
        check("弹窗图标: 安装钩子后新建的 Toplevel 在首次显示（<Map>）时带上主程序图标",
              not before_map
              and any(a and str(a[0]).replace("\\", "/").endswith("gsc_icon.ico") for a in called),
              f"before={before_map} after={called}")
        check("弹窗图标: 设置图标不会提前把未显示的窗口弹出来（iconbitmap 只在 <Map> 后调用）",
              not before_map, str(before_map))
    finally:
        tk.Wm.iconbitmap = orig
        try:
            root.destroy()
        except Exception:
            pass
    root_py = io.open(str(Path(__file__).resolve().parent.parent / "editor_app.py"), encoding="utf-8").read()
    picker_py = io.open(str(Path(__file__).resolve().parent.parent / "midea_core" / "picker.py"), encoding="utf-8").read()
    check("弹窗图标: 规格编辑器（内嵌/独立）与启动界面都在启动时安装钩子",
          root_py.count("install_toplevel_icon_hook()") >= 2
          and "install_toplevel_icon_hook(root)" in picker_py and "def install_toplevel_icon_hook" in picker_py)


def test_v20_all():
    test_row_count_check()
    test_material_list_marker()
    test_revise_rows_by_diff()
    test_align_rows_to_platform()
    test_items_panel_wiring()
    test_apply_row_revision_method()
    test_range_check()
    test_row_range_red_marks()
    test_toplevel_icon_hook()
