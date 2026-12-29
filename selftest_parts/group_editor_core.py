# -*- coding: utf-8 -*-
from .common import *
from .common import _mini_cfg


def test_pure_logic():
    check("fmt_num", se.fmt_num(1.0) == "1" and se.fmt_num(1.25) == "1.25" and se.fmt_num(None) == "")
    check("parse_type_label", se.parse_type_label("数值 (num)") == "num"
          and se.parse_type_label("NA (na)") == "na"
          and se.parse_type_label("固定值 (const)") == "const"
          and se.parse_type_label("?") is None)
    row = {"row": 3, "type": "num", "lo": 1.0, "hi": 2.0, "length": 4}
    se.convert_row_type(row, "const")
    check("convert num->const", row == {"row": 3, "type": "const", "value": "500"})
    se.convert_row_type(row, "na")
    check("convert const->na", row == {"row": 3, "type": "na", "na": True})
    se.convert_row_type(row, "num")
    check("convert na->num", row == {"row": 3, "type": "num", "lo": 1.0, "hi": 2.0, "length": 4})
    check("range_bound_number", se.range_bound_number("≥19.5") == 19.5
          and se.range_bound_number("≤") is None and se.range_bound_number("") is None)
    check("platform_item_range_text",
          se.platform_item_range_text({"min": "≥1.0", "max": "≤2.0"}) == "1~2"
          and se.platform_item_range_text({"min": "≥", "max": "≤"}) == "—")
    check("platform_item_range_full",
          se.platform_item_range_full({"min": "≥1.0", "max": "≤2.0", "unit": "mm"}) == "最小值 ≥1.0 · 最大值 ≤2.0 · 单位 mm")


def test_draft_rules():
    items = [
        {"row": 1, "min": "≥19.5", "max": "≤20.5"},
        {"row": 2, "min": "≥5"},
        {"row": 3, "max": "≤10"},
        {"row": 4, "base": "50"},
        {"row": 5, "min": "≥", "max": "≤"},
        {"row": 0, "min": "≥1", "max": "≤2"},       # 行号缺失按顺序补
    ]
    rows = se.rows_from_platform_items(items)
    check("draft: 生成行数", len(rows) == 6, str(len(rows)))
    r1, r2, r3, r4, r5, r6 = rows
    check("draft: 双边", r1["type"] == "num" and r1["lo"] == 19.5 and r1["hi"] == 20.509 and r1["length"] == 5, str(r1))
    check("draft: 仅下限 +5%", r2["type"] == "num" and r2["lo"] == 5 and r2["hi"] == 5.259 and r2["length"] == 4, str(r2))
    check("draft: 仅上限 -5%", r3["type"] == "num" and r3["lo"] == 9.5 and r3["hi"] == 10.009 and r3["length"] == 5, str(r3))
    check("draft: 基准 ±1%", r4["type"] == "num" and r4["lo"] == 49.5 and r4["hi"] == 50.509 and r4["length"] == 5, str(r4))
    check("draft: 无数字 -> NA", r5 == {"row": 5, "type": "na", "na": True}, str(r5))
    check("draft: 行号缺失补序", r6["row"] == 6 and r6["type"] == "num", str(r6))
    mat = {"mode": "fill", "rows": rows}
    check("draft: 生成结果可通过校验", se.validate_material("123456789012", mat) == [], str(se.validate_material("123456789012", mat)))
    # 每个 num 行 lo < hi 且可被主程序接受
    check("draft: 所有数值行 lo < hi", all(r["lo"] < r["hi"] for r in rows if r["type"] == "num"))


def test_validation():
    good_row = {"row": 1, "type": "num", "lo": 1.0, "hi": 2.0, "length": 4}
    check("validate_material 正常", se.validate_material("123456", {"mode": "fill", "rows": [good_row]}) == [])
    check("validate_material 坏编码", bool(se.validate_material("12ab", {"mode": "fill", "rows": [good_row]})))
    check("validate_material fill 无行", bool(se.validate_material("123456", {"mode": "fill", "rows": []})))
    check("validate_material noop 带行", bool(se.validate_material("123456", {"mode": "noop", "rows": [good_row]})))
    dup = [good_row, dict(good_row)]
    check("validate_material 行号重复", bool(se.validate_material("123456", {"mode": "fill", "rows": dup})))
    bad_range = [{"row": 1, "type": "num", "lo": 2.0, "hi": 1.0, "length": 4}]
    check("validate_material lo>=hi", bool(se.validate_material("123456", {"mode": "fill", "rows": bad_range})))
    check("validate_material const 合法",
          se.validate_material("123456", {"mode": "fill", "rows": [{"row": 1, "type": "const", "value": "500"}]}) == [])
    check("validate_material const 非法",
          bool(se.validate_material("123456", {"mode": "fill", "rows": [{"row": 1, "type": "const", "value": "abc"}]})))
    check("validate_material na 缺 na=true",
          bool(se.validate_material("123456", {"mode": "fill", "rows": [{"row": 1, "type": "na"}]})))

    cfg = {"sets": {"A": {"materials": {"123456": {"mode": "fill", "rows": [good_row]}}}},
           "orgs": {"INV_X01": {"set": "A", "name": "测试"}}}
    check("validate_config 正常", se.validate_config(cfg) == [], str(se.validate_config(cfg)))
    bad = {"sets": {"A": {"materials": {}}},
           "orgs": {"INV_X01": {"set": "NOPE", "name": "x"},
                    "INV_M02": {"skip": "业务确认不执行", "set": "A"}}}
    errs = se.validate_config(bad)
    check("validate_config 捕获指向不存在脚本集/同时 skip+set", len(errs) >= 2, str(errs))
    check("validate_config 非对象", se.validate_config([]) != [])

    check("validate_org_fields 合法", se.validate_org_fields("INV_M99", "新组织", "exec", "A", "", {"A": {}}, {}) == "")
    check("validate_org_fields 重复编码", se.validate_org_fields("INV_X01", "x", "exec", "A", "", {"A": {}}, {"INV_X01": {}}) != "")
    check("validate_org_fields 不执行需说明", se.validate_org_fields("INV_M99", "x", "skip", "", "", {"A": {}}, {}) != "")
    check("make_org_info", se.make_org_info(" 名称 ", "exec", "A") == {"set": "A", "name": "名称"}
          and se.make_org_info("名称", "skip", skip_reason=" 不执行 ") == {"skip": "不执行", "name": "名称"})

    rows, ignored = se.classify_platform_orgs(
        {"INV_X01": {"set": "A", "name": "旧名"}},
        [{"code": "INV_X01", "name": "新名"}, {"code": "INV_M02", "name": "二号"}, {"code": "bad code!", "name": "坏"}])
    check("classify_platform_orgs 排序/忽略", ignored == 1 and [r["action"] for r in rows] == ["new", "rename"]
          and rows[0]["code"] == "INV_M02" and rows[1]["old_name"] == "旧名", str(rows))
    check("config_orgs_missing_on_platform",
          se.config_orgs_missing_on_platform({"INV_X01": {}, "INV_X08": {}}, [{"code": "INV_X01"}]) == ["INV_X08"])


# ------------------------------------------------------------------ 2. 保存与备份

def test_save_backup():
    d = TMP / "save"
    p = d / "material_specs.json"
    r1 = se.save_config_to(_mini_cfg("123456"), p)
    check("首次保存无备份", r1["backup"] is None and r1["history"] is None and p.is_file() and r1["bytes"] > 0, str(r1))
    r2 = se.save_config_to(_mini_cfg("123456"), p)
    check("第二次保存生成 .bak", r2["backup"] is not None and r2["backup"].name == "material_specs.json.bak"
          and r2["backup"].is_file() and r2["history"] is None, str(r2))
    r3 = se.save_config_to(_mini_cfg("123456"), p)
    check("第三次保存轮转时间戳历史备份", r3["history"] is not None
          and r3["history"].name.startswith("material_specs.json.bak-") and r3["history"].is_file(), str(r3))
    for _ in range(4):
        se.save_config_to(_mini_cfg("123456"), p)
    hist = sorted(d.glob("material_specs.json.bak-*"))
    check("历史备份只保留 2 份", len(hist) == 2, str([h.name for h in hist]))
    check(".bak 始终存在", (d / "material_specs.json.bak").is_file())

    # 校验失败不落盘、不覆盖旧文件
    before = p.read_bytes()
    bad = _mini_cfg("123456")
    bad["sets"]["A"]["materials"]["123456"]["rows"][0]["lo"] = 99.0   # lo >= hi
    check("校验失败抛 ConfigError", raises(lambda: se.save_config_to(bad, p), se.ConfigError))
    check("校验失败不改动文件", p.read_bytes() == before)

    # 往返：重算 stats
    data = se.read_config_file(p)
    st = data["sets"]["A"].get("stats") or {}
    check("保存后 stats 已重算", st.get("materials") == 1 and st.get("rows") == 1, str(st))

    # 损坏的旧配置：读取应报错；重新保存时旧坏文件仍被转存 .bak，新配置可正常读回
    d2 = TMP / "heal"
    p2 = d2 / "material_specs.json"
    p2.parent.mkdir(parents=True)
    p2.write_text("{broken", encoding="utf-8")
    check("读取损坏配置抛异常", raises(lambda: se.read_config_file(p2), (ValueError, se.ConfigError)))
    se.save_config_to(_mini_cfg(), p2)
    check("损坏旧文件转存 .bak", (d2 / "material_specs.json.bak").is_file()
          and (d2 / "material_specs.json.bak").read_text(encoding="utf-8") == "{broken")
    healed = se.read_config_file(p2)
    check("损坏配置重写成功", set(healed["sets"].keys()) == {"A"}
          and set(healed["orgs"].keys()) == {"INV_X01"}
          and healed["sets"]["A"]["materials"].get("123456", {}).get("rows"))


# ------------------------------------------------------------------ 3. 平台项目存档 + 锁

