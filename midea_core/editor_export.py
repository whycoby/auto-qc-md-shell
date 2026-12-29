# -*- coding: utf-8 -*-
"""平台计量校验项目导出（纯标准库 OOXML，支持单物料与整组批量工作簿）。"""
from __future__ import annotations

import io
import math
import os
import re
import zipfile
from pathlib import Path

# 平台检验表「计量检验」网页表头（按网页从左到右顺序）；旧存档无 headers 时用它兜底
PLATFORM_ITEM_HEADERS = [
    "项目类别", "项目名称", "单位", "特性分级", "检验工具", "检验水平", "样本数",
    "检验结果", "不良数", "最小值", "最大值", "基准值",
    "测量值1", "测量值2", "测量值3", "测量值4", "测量值5", "检验依据",
]
_PLATFORM_ITEM_COL_KEYS = {
    0: "category", 1: "name", 2: "unit", 3: "level", 4: "tool", 5: "inspectionLevel",
    6: "sampleQty", 9: "min", 10: "max", 11: "base", 17: "standard",
}


def platform_items_export_rows(payload):
    """按平台网页表格的列顺序与行顺序组装导出数据，返回 (headers, rows)。
    - 表头取 payload.headers（网页原始表头），缺失时用 18 列标准表头；
    - 行顺序保持 payload.items 顺序（即网页项目顺序）；
    - 新拉取的行带 cells（网页 18 列原文）直接使用；旧存档没有 cells 时按字段位置还原，
      网页上本来为空/不参与行规格的列（检验结果、不良数、测量值1-5）留空。"""
    payload = payload if isinstance(payload, dict) else {}
    raw_headers = payload.get("headers") or []
    headers = [str(h or "").strip() for h in raw_headers] if isinstance(raw_headers, list) else []
    if not headers or not any(headers):
        headers = list(PLATFORM_ITEM_HEADERS)
    headers = [h if h else f"列{i + 1}" for i, h in enumerate(headers)]
    width = len(headers)
    rows = []
    for it in payload.get("items") or []:
        if not isinstance(it, dict):
            continue
        cells = it.get("cells")
        if isinstance(cells, list) and len(cells) == width:
            row = [str(c if c is not None else "") for c in cells]
        elif isinstance(cells, list) and len(cells) == len(PLATFORM_ITEM_HEADERS):
            row = [str(c if c is not None else "") for c in cells]
            row = (row + [""] * width)[:width]
        else:
            row = [""] * width
            for idx, key in _PLATFORM_ITEM_COL_KEYS.items():
                if idx < width:
                    row[idx] = str(it.get(key) if it.get(key) is not None else "")
        rows.append(row)
    return headers, rows


def _xlsx_col_letter(idx):
    """1 基列号 -> Excel 列字母（1=A, 18=R, 27=AA）。"""
    out = ""
    while idx > 0:
        idx, rem = divmod(idx - 1, 26)
        out = chr(65 + rem) + out
    return out


def _xlsx_xml_text(value):
    """转义 XML 文本并去掉 XML 1.0 不允许的控制字符。"""
    s = str(value if value is not None else "")
    s = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", s)
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _xlsx_xml_attr(value):
    """转义 XML 属性值（用于工作表名等）。"""
    return _xlsx_xml_text(value).replace('"', "&quot;")


def _xlsx_display_width(value):
    """按 Excel 字符宽度粗估显示宽度（中文/全角按 2 个字符计）。"""
    return sum(2 if ord(ch) > 127 else 1 for ch in str(value if value is not None else ""))


def _xlsx_cell_xml(ref, value, style):
    text = str(value if value is not None else "")
    if text == "":
        return f'<c r="{ref}" s="{style}"/>'
    return f'<c r="{ref}" s="{style}" t="inlineStr"><is><t xml:space="preserve">{_xlsx_xml_text(text)}</t></is></c>'


_XLSX_ROOT_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
    '</Relationships>'
)
_XLSX_STYLES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
    '<fonts count="4">'
    '<font><sz val="10"/><name val="微软雅黑"/><family val="2"/><charset val="134"/></font>'
    '<font><b/><sz val="14"/><color rgb="FF1F4E79"/><name val="微软雅黑"/><family val="2"/><charset val="134"/></font>'
    '<font><b/><sz val="10"/><color rgb="FFFFFFFF"/><name val="微软雅黑"/><family val="2"/><charset val="134"/></font>'
    '<font><b/><sz val="10"/><color rgb="FF1F4E79"/><name val="微软雅黑"/><family val="2"/><charset val="134"/></font>'
    '</fonts>'
    '<fills count="4">'
    '<fill><patternFill patternType="none"/></fill>'
    '<fill><patternFill patternType="gray125"/></fill>'
    '<fill><patternFill patternType="solid"><fgColor rgb="FF1F4E79"/><bgColor indexed="64"/></patternFill></fill>'
    '<fill><patternFill patternType="solid"><fgColor rgb="FFDCE6F1"/><bgColor indexed="64"/></patternFill></fill>'
    '</fills>'
    '<borders count="2">'
    '<border><left/><right/><top/><bottom/><diagonal/></border>'
    '<border><left style="thin"><color rgb="FF9DB7D9"/></left><right style="thin"><color rgb="FF9DB7D9"/></right>'
    '<top style="thin"><color rgb="FF9DB7D9"/></top><bottom style="thin"><color rgb="FF9DB7D9"/></bottom><diagonal/></border>'
    '</borders>'
    '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
    '<cellXfs count="7">'
    '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
    '<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf>'
    '<xf numFmtId="0" fontId="3" fillId="3" borderId="0" xfId="0" applyFont="1" applyFill="1" applyAlignment="1"><alignment horizontal="left" vertical="center"/></xf>'
    '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0" applyAlignment="1"><alignment horizontal="left" vertical="center" wrapText="1"/></xf>'
    '<xf numFmtId="0" fontId="2" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>'
    '<xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1" applyAlignment="1"><alignment horizontal="left" vertical="center" wrapText="1"/></xf>'
    '<xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>'
    '</cellXfs>'
    '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'
    '</styleSheet>'
)


def _platform_items_sheet_xml(payload, org_label=""):
    """生成单个工作表的 sheet XML（标题+信息行+网页同款表头+按网页顺序数据行）。"""
    payload = payload if isinstance(payload, dict) else {}
    headers, rows = platform_items_export_rows(payload)
    width = max(1, len(headers))
    last_col = _xlsx_col_letter(width)
    last_data_row = 7 + len(rows)

    widths = []
    for ci in range(width):
        wmax = _xlsx_display_width(headers[ci]) if ci < len(headers) else 0
        for row in rows:
            if ci < len(row):
                wmax = max(wmax, _xlsx_display_width(row[ci]))
        widths.append(max(10, min(42, wmax + 2)))

    org_code = str(payload.get("org") or "").strip()
    item_code = str(payload.get("item") or "").strip()
    fetched_at = str(payload.get("fetched_at") or "").strip()
    count = payload.get("count")
    if count is None:
        count = len(rows)
    other = int(payload.get("otherCount") or 0)
    summary = [f"计量检验 {count} 项"]
    if other:
        summary.append(f"计数/外观 {other} 项（不占行规格）")
    if payload.get("deliveryNumber"):
        summary.append(f"送货单 {payload.get('deliveryNumber')}")
    if payload.get("qmsNumber"):
        summary.append(f"qmsNumber {payload.get('qmsNumber')}")
    note = str(payload.get("note") or "").strip()
    if note:
        summary.append(note)
    meta = [
        ("库存组织", org_label or org_code or "—"),
        ("物料编码", item_code or "—"),
        ("拉取时间", fetched_at or "—"),
        ("项目概况", " · ".join(summary)),
    ]

    rows_xml = [
        '<row r="1" ht="28" customHeight="1">'
        + _xlsx_cell_xml("A1", "平台计量校验项目", 1) + "</row>"
    ]
    for i, (label, value) in enumerate(meta):
        r = 2 + i
        rows_xml.append(
            f'<row r="{r}" ht="20" customHeight="1">'
            + _xlsx_cell_xml(f"A{r}", label, 2)
            + _xlsx_cell_xml(f"B{r}", value, 3) + "</row>"
        )
    rows_xml.append('<row r="6"/>')
    hdr_cells = [_xlsx_cell_xml(f"{_xlsx_col_letter(ci + 1)}7", h, 4) for ci, h in enumerate(headers)]
    rows_xml.append('<row r="7" ht="26" customHeight="1">' + "".join(hdr_cells) + "</row>")
    left_cols = {ci for ci, h in enumerate(headers)
                 if any(k in h for k in ("项目名称", "检验工具", "检验依据"))}
    for ri, row in enumerate(rows):
        r = 8 + ri
        cells = []
        max_lines = 1
        for ci in range(width):
            val = row[ci] if ci < len(row) else ""
            style = 5 if ci in left_cols else 6
            cells.append(_xlsx_cell_xml(f"{_xlsx_col_letter(ci + 1)}{r}", val, style))
            if val:
                max_lines = max(max_lines, int(math.ceil(_xlsx_display_width(val) / max(1.0, widths[ci] - 1))))
        ht = max(18, min(120, 16 * max_lines + 2))
        rows_xml.append(f'<row r="{r}" ht="{ht}" customHeight="1">' + "".join(cells) + "</row>")

    cols_xml = "".join(
        f'<col min="{i + 1}" max="{i + 1}" width="{widths[i]}" customWidth="1"/>'
        for i in range(width)
    )
    merges = [f"A1:{last_col}1"] + [f"B{r}:{last_col}{r}" for r in range(2, 6)]
    merges_xml = "".join(f'<mergeCell ref="{ref}"/>' for ref in merges)
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<sheetViews><sheetView workbookViewId="0">'
        '<pane ySplit="7" topLeftCell="A8" activePane="bottomLeft" state="frozen"/>'
        '<selection pane="bottomLeft" activeCell="A8" sqref="A8"/>'
        '</sheetView></sheetViews>'
        '<sheetFormatPr defaultRowHeight="18"/>'
        f'<cols>{cols_xml}</cols>'
        f'<sheetData>{"".join(rows_xml)}</sheetData>'
        f'<autoFilter ref="A7:{last_col}{last_data_row}"/>'
        f'<mergeCells count="{len(merges)}">{merges_xml}</mergeCells>'
        '</worksheet>'
    )


def _xlsx_zip_bytes(sheets):
    """sheets: [(sheet_name, sheet_xml)] -> xlsx 字节。"""
    count = len(sheets)
    types = [
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
    ]
    for i in range(1, count + 1):
        types.append(
            f'<Override PartName="/xl/worksheets/sheet{i}.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        )
    types.append(
        '<Override PartName="/xl/styles.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        '</Types>'
    )
    sheet_tags = "".join(
        f'<sheet name="{_xlsx_xml_attr(name)}" sheetId="{i}" r:id="rId{i}"/>'
        for i, (name, _xml) in enumerate(sheets, 1)
    )
    workbook = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<sheets>{sheet_tags}</sheets></workbook>'
    )
    rel_items = [
        f'<Relationship Id="rId{i}" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
        f'Target="worksheets/sheet{i}.xml"/>'
        for i in range(1, count + 1)
    ]
    rel_items.append(
        f'<Relationship Id="rId{count + 1}" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
    )
    workbook_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        + "".join(rel_items) + '</Relationships>'
    )
    files = {
        "[Content_Types].xml": "".join(types),
        "_rels/.rels": _XLSX_ROOT_RELS,
        "xl/workbook.xml": workbook,
        "xl/_rels/workbook.xml.rels": workbook_rels,
        "xl/styles.xml": _XLSX_STYLES,
    }
    for i, (_name, xml) in enumerate(sheets, 1):
        files[f"xl/worksheets/sheet{i}.xml"] = xml
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, text in files.items():
            zf.writestr(name, text.encode("utf-8"))
    return buf.getvalue()


def build_platform_items_xlsx(payload, org_label=""):
    """生成单物料平台计量校验项目 xlsx 文件的字节内容（纯标准库，不依赖 openpyxl）。"""
    sheet = _platform_items_sheet_xml(payload, org_label=org_label)
    return _xlsx_zip_bytes([("平台计量校验项目", sheet)])


def _sanitize_sheet_name(raw, used=None):
    """把任意文本转为 Excel 合法且不重名的工作表名（≤31 字符，去非法字符）。"""
    name = re.sub(r"[\[\]:*?/\\]", "_", str(raw or "")).strip().strip("'")
    if not name:
        name = "物料"
    name = name[:31]
    used = used if used is not None else set()
    base = name
    idx = 2
    while name.lower() in used:
        suffix = f"_{idx}"
        name = base[:max(1, 31 - len(suffix))] + suffix
        idx += 1
    used.add(name.lower())
    return name


def build_platform_items_batch_xlsx(entries):
    """把多条平台计量项目导出到同一工作簿（每个物料一个工作表）。
    entries: iterable of dict(payload=..., org_label=..., sheet_name=...) 或 (payload, org_label, sheet_name)。
    仅包含 payload 非空且 ok 为真、items 为 list 的条目；返回 (bytes, 导出条目数, 总数据行数)。"""
    norm = []
    for ent in entries or []:
        if isinstance(ent, dict):
            payload, org_label, sheet_name = ent.get("payload"), ent.get("org_label", ""), ent.get("sheet_name", "")
        elif isinstance(ent, (tuple, list)) and ent:
            payload = ent[0]
            org_label = ent[1] if len(ent) > 1 else ""
            sheet_name = ent[2] if len(ent) > 2 else ""
        else:
            continue
        if not isinstance(payload, dict) or not payload.get("ok") or not isinstance(payload.get("items"), list) or not payload.get("items"):
            continue
        norm.append((payload, str(org_label or ""), str(sheet_name or "")))
    if not norm:
        raise ValueError("没有可导出的平台计量检验项目")
    used = set()
    sheets = []
    total_rows = 0
    for payload, org_label, sheet_name in norm:
        item_code = str(payload.get("item") or "").strip()
        title = sheet_name or (item_code if item_code else (org_label or "项目"))
        title = _sanitize_sheet_name(title, used)
        sheets.append((title, _platform_items_sheet_xml(payload, org_label=org_label)))
        _hdr, rows = platform_items_export_rows(payload)
        total_rows += len(rows)
    return _xlsx_zip_bytes(sheets), len(sheets), total_rows


def _atomic_write_bytes(path, data):
    p = Path(path)
    tmp = p.with_name(p.name + f".{os.getpid()}.tmp")
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_bytes(data)
        os.replace(tmp, p)
    except OSError:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        raise


def export_platform_items_xlsx(path, payload, org_label=""):
    """把平台计量校验项目导出为 .xlsx（先写同目录临时文件再原子替换）。返回导出条数。"""
    p = Path(path)
    if p.suffix.lower() != ".xlsx":
        p = p.with_name(p.name + ".xlsx")
    data = build_platform_items_xlsx(payload, org_label=org_label)
    _atomic_write_bytes(p, data)
    _, rows = platform_items_export_rows(payload)
    return len(rows)


def export_platform_items_batch_xlsx(path, entries):
    """把多条平台计量项目批量导出到同一 .xlsx（每物料一个工作表）。返回 (工作表数, 总数据行数)。"""
    p = Path(path)
    if p.suffix.lower() != ".xlsx":
        p = p.with_name(p.name + ".xlsx")
    data, n_sheets, n_rows = build_platform_items_batch_xlsx(entries)
    _atomic_write_bytes(p, data)
    return n_sheets, n_rows