# -*- coding: utf-8 -*-
from .common import *


def test_platform_export():
    """平台计量校验项目导出 Excel：网页同款表头/顺序、全列还原、标准库 xlsx 文件结构。"""
    from midea_core import platform_items as mi_plat
    headers = list(se.PLATFORM_ITEM_HEADERS)
    old_payload = {
        "ok": True, "org": "INV_X01", "item": "99000000000005", "fetched_at": "2026-12-22 10:00:00",
        "count": 2, "otherCount": 3, "headers": headers,
        "items": [
            {"row": 1, "category": "尺寸", "name": "长度", "unit": "mm", "level": "B",
             "tool": "游标卡尺", "inspectionLevel": "固定样本", "sampleQty": "13",
             "min": "≥5.9", "max": "≤6.1", "base": "6", "standard": "QM-J030.0008", "inputs": 5},
            {"row": 2, "category": "外观", "name": "毛刺", "unit": "", "level": "C",
             "tool": "目视", "inspectionLevel": "一般", "sampleQty": "5",
             "min": "", "max": "", "base": "", "standard": "QM-X", "inputs": 0},
        ],
    }
    hdr, rows = se.platform_items_export_rows(old_payload)
    check("导出表头按网页 18 列及原顺序",
          hdr == headers and len(rows) == 2 and all(len(r) == 18 for r in rows))
    check("旧存档按网页列位置还原（留空未采集列）",
          rows[0][0] == "尺寸" and rows[0][1] == "长度" and rows[0][2] == "mm"
          and rows[0][3] == "B" and rows[0][4] == "游标卡尺" and rows[0][5] == "固定样本"
          and rows[0][6] == "13" and rows[0][7] == "" and rows[0][8] == ""
          and rows[0][9] == "≥5.9" and rows[0][10] == "≤6.1" and rows[0][11] == "6"
          and rows[0][12:17] == ["", "", "", "", ""] and rows[0][17] == "QM-J030.0008"
          and rows[1][1] == "毛刺", str(rows[0]))
    cells_payload = {
        "ok": True, "org": "INV_X01", "item": "X", "headers": headers,
        "items": [
            {"row": 1, "category": "A", "name": "N1", "cells": [f"c{i}" for i in range(18)]},
            {"row": 2, "category": "B", "name": "N2", "cells": [f"d{i}" for i in range(18)]},
        ],
    }
    _, rows_c = se.platform_items_export_rows(cells_payload)
    check("新拉取行有 cells 时原样保留网页 18 列与行顺序",
          rows_c == [[f"c{i}" for i in range(18)], [f"d{i}" for i in range(18)]])
    hdr2, rows2 = se.platform_items_export_rows({"items": [{"name": "只有名称"}]})
    check("旧存档无 headers 时回退标准 18 列网页表头", hdr2 == headers and len(rows2[0]) == 18)
    raw = se.build_platform_items_xlsx(old_payload, org_label="INV_X01 测试组织")
    zf = zipfile.ZipFile(io.BytesIO(raw))
    names = set(zf.namelist())
    required = {"[Content_Types].xml", "_rels/.rels", "xl/workbook.xml",
                "xl/_rels/workbook.xml.rels", "xl/styles.xml", "xl/worksheets/sheet1.xml"}
    check("xlsx 含全部必要 OOXML 部件", required <= names, str(sorted(names)))
    parsed_ok = True
    try:
        for name in required:
            ET.fromstring(zf.read(name))
    except Exception:
        parsed_ok = False
    check("xlsx 各 XML 部件格式合法可解析", parsed_ok)
    sheet_xml = zf.read("xl/worksheets/sheet1.xml").decode("utf-8")
    check("工作表按网页列顺序输出表头、数据行与合并/筛选/冻结",
          all(h in sheet_xml for h in headers) and "≥5.9" in sheet_xml and "QM-J030.0008" in sheet_xml
          and "平台计量校验项目" in sheet_xml and "A1:R1" in sheet_xml and "A7:R9" in sheet_xml
          and "ySplit=\"7\"" in sheet_xml and 'r="R7"' in sheet_xml and 'r="R9"' in sheet_xml)
    out = TMP / "platform_items_export"
    p = out / "demo"
    n = se.export_platform_items_xlsx(p, old_payload, org_label="INV_X01 测试组织")
    p2 = out / "demo.xlsx"
    check("export_platform_items_xlsx 自动补 .xlsx 并返回条数",
          n == 2 and p2.is_file() and zipfile.is_zipfile(p2)
          and not list(out.glob("*.tmp")))
    src_bar = inspect.getsource(se.ItemsPanel._build_header)
    src_exp = inspect.getsource(se.ItemsPanel.export_clicked)
    check("右栏提供导出Excel按钮并调用导出函数",
          "导出Excel" in src_bar and "export_platform_items_xlsx" in src_exp
          and "asksaveasfilename" in src_exp)
    js_src = inspect.getsource(mi_plat)
    check("平台抓取新增保存网页整行 cells（含输入框值回退）",
          "cells: tds.map" in js_src and "querySelector('input, textarea')" in js_src)

