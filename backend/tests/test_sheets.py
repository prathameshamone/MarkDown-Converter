"""Excel display values (app/conv/numfmt.py), formulas without saved results, emoji entities.
Mirrors the spreadsheet tests in extension/test/sheets.test.mjs."""

import datetime as dt
import io
import zipfile

import pytest

from app.conv.markdown import clean_markdown
from app.conv.numfmt import format_value, hides_digits, stored


def convert(md, path) -> str:
    return clean_markdown(md.convert(str(path)).markdown)


# ------------------------------------------------------------------ number formats (problem 1)

@pytest.mark.parametrize(
    "value, fmt, shown",
    [
        (125450.75, "₹#,##0.00", "₹125,450.75"),
        (125450.75, '"₹"#,##0.00', "₹125,450.75"),
        (-4500.5, "$#,##0.00;($#,##0.00)", "($4,500.50)"),
        (4500.5, "$#,##0.00;($#,##0.00)", "$4,500.50"),
        (-4500.5, "$#,##0.00", "-$4,500.50"),
        (0, '0.00;(0.00);"-"', "-"),
        ("abc", '0;-0;0;"Text: "@', "Text: abc"),
        (0.8754, "0.00%", "87.54%"),
        (4.52e-07, "0.00E+00", "4.52E-07"),
        (12345, "##0.0E+0", "12.3E+3"),
        (98765432101234, "0", "98765432101234"),
        (0.375, "# ?/?", "3/8"),
        (2.5, "# ?/?", "2 1/2"),
        (0.3, "?/8", "2/8"),
        (3.14159265358979, "0.0000000000", "3.1415926536"),
        (1234567, '#,##0,,"M"', "1M"),
        (1234.5, "[$€-407] #,##0.00", "€ 1,234.50"),
        (5, "[Red]0.00", "5.00"),
        (dt.datetime(2026, 3, 15), "mm/dd/yyyy", "03/15/2026"),
        (dt.datetime(2026, 12, 28), "yyyy-mm-dd", "2026-12-28"),
        (dt.datetime(2026, 10, 14), "dddd, mmmm dd, yyyy", "Wednesday, October 14, 2026"),
        (dt.datetime(2026, 10, 14), "d-mmm-yy", "14-Oct-26"),
        (dt.time(20, 45, 30), "hh:mm:ss AM/PM", "08:45:30 PM"),
        (dt.time(9, 5), "h:mm", "9:05"),
        (dt.datetime(2026, 1, 2, 14, 30), "m/d/yyyy h:mm", "1/2/2026 14:30"),
        (dt.timedelta(days=1, hours=12, minutes=15), "[h]:mm:ss", "36:15:00"),
        (dt.timedelta(minutes=90), "[mm]:ss", "90:00"),
        (1.5104166666666667, "[h]:mm:ss", "36:15:00"),  # a serial number, as .xls gives it
        (True, "General", "TRUE"),
        (0.1, "General", "0.1"),
        (7.0, "General", "7"),
    ],
)
def test_display_values_match_excel(value, fmt, shown):
    assert format_value(value, fmt).strip() == shown


def test_unsupported_formats_show_the_unrounded_value():
    # never a wrong value: an unknown token, or a sign in a [condition] section, falls back
    assert format_value(1234.5678, "0.00 Q") == "1234.5678"
    assert format_value(-3.25, '[<0]"neg";0') == "-3.25"
    assert format_value(1e300, "yyyy-mm-dd") == "1e+300"


def test_1904_dates():
    assert format_value(0, "yyyy-mm-dd", epoch1904=True) == "1904-01-01"


# ------------------------------------------------------------------ a raw workbook (problems 1-3)

_CT = """<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/></Types>"""
_RELS = """<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>"""
_WB = """<?xml version="1.0" encoding="UTF-8"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
<sheets><sheet name="Data" sheetId="1" r:id="rId1"/></sheets></workbook>"""
_WB_RELS = """<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>
<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>"""
_STYLES = """<?xml version="1.0" encoding="UTF-8"?><styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
<numFmts count="2"><numFmt numFmtId="164" formatCode="&#8377;#,##0.00"/><numFmt numFmtId="165" formatCode="[h]:mm:ss"/></numFmts>
<fonts count="1"><font><sz val="11"/></font></fonts><fills count="1"><fill><patternFill patternType="none"/></fill></fills>
<borders count="1"><border/></borders><cellStyleXfs count="1"><xf/></cellStyleXfs>
<cellXfs count="3"><xf numFmtId="0"/><xf numFmtId="164" applyNumberFormat="1"/><xf numFmtId="165" applyNumberFormat="1"/></cellXfs></styleSheet>"""
_SHEET = """<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>
<row r="1"><c r="A1" t="inlineStr"><is><t>Item</t></is></c><c r="B1" t="inlineStr"><is><t>Value</t></is></c></row>
<row r="2"><c r="A2" t="inlineStr"><is><t>Status: &#128640; Done | &#x1F4CA; Data | &#9989; ok</t></is></c><c r="B2" s="1"><v>125450.75</v></c></row>
<row r="3"><c r="A3" t="inlineStr"><is><t>Sum</t></is></c><c r="B3"><f>B2+1</f><v></v></c></row>
<row r="4"><c r="A4" t="inlineStr"><is><t>Saved</t></is></c><c r="B4"><f>2+5</f><v>7</v></c></row>
<row r="5"><c r="A5" t="inlineStr"><is><t>Empty text</t></is></c><c r="B5" t="str"><f>IF(1,"","x")</f><v></v></c></row>
<row r="6"><c r="A6" t="inlineStr"><is><t>Duration</t></is></c><c r="B6" s="2"><v>1.5104166666666667</v></c></row>
</sheetData></worksheet>"""


def raw_xlsx(path, sheet=_SHEET):
    with zipfile.ZipFile(path, "w") as z:
        for name, text in [("[Content_Types].xml", _CT), ("_rels/.rels", _RELS), ("xl/workbook.xml", _WB),
                           ("xl/_rels/workbook.xml.rels", _WB_RELS), ("xl/styles.xml", _STYLES), ("xl/worksheets/sheet1.xml", sheet)]:
            z.writestr(name, text)
    return path


RAW_EXPECTED = (
    "|Item|Value|\n|---|---|\n"
    "|Status: 🚀 Done \\| 📊 Data \\| ✅ ok|₹125,450.75|\n"
    "|Sum|=B2+1|\n"
    "|Saved|7|\n"
    "|Empty text||\n"
    "|Duration|36:15:00|"
)


def test_raw_workbook_values_formulas_and_emojis(md, tmp_path):
    # the same file and expected text as the extension's test
    assert convert(md, raw_xlsx(tmp_path / "raw.xlsx")).strip() == RAW_EXPECTED


def test_formulas_without_results_show_their_text(md, tmp_path):
    # openpyxl saves formulas without results, like a file that was never recalculated
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.append(["A", "B", "Sum"])
    ws.append([2, 3, "=A2+B2"])
    ws.append([1, 1, "=SUM(A2:B3)"])
    wb.save(tmp_path / "f.xlsx")
    assert convert(md, tmp_path / "f.xlsx").strip() == "|A|B|Sum|\n|---|---|---|\n|2|3|=A2+B2|\n|1|1|=SUM(A2:B3)|"


def test_second_load_only_when_a_formula_has_no_result(md, tmp_path, monkeypatch):
    import openpyxl

    calls = []
    real = openpyxl.load_workbook
    monkeypatch.setattr(openpyxl, "load_workbook", lambda *a, **k: calls.append(k.get("data_only")) or real(*a, **k))
    sheet = _SHEET.replace("<f>B2+1</f><v></v>", "<f>B2+1</f><v>125451.75</v>").replace('<c r="B5" t="str"><f>IF(1,"","x")</f><v></v></c>', "")
    convert(md, raw_xlsx(tmp_path / "saved.xlsx", sheet))
    assert calls == [True]
    convert(md, raw_xlsx(tmp_path / "unsaved.xlsx"))
    assert calls == [True, True, False]


def test_xls_uses_the_number_formats(md, tmp_path, monkeypatch):
    # .xls (xlrd): no writer is installed, so a minimal book stands in for xlrd's
    import xlrd

    class Cell:
        def __init__(self, ctype, value, xf):
            self.ctype, self.value, self.xf_index = ctype, value, xf

    class Sheet:
        name, nrows, ncols, merged_cells = "S", 2, 3, []
        rows = [[Cell(xlrd.XL_CELL_TEXT, "Amount", 0), Cell(xlrd.XL_CELL_TEXT, "Day", 0), Cell(xlrd.XL_CELL_TEXT, "Ratio", 0)],
                [Cell(xlrd.XL_CELL_NUMBER, -4500.5, 1), Cell(xlrd.XL_CELL_DATE, 46096.0, 2), Cell(xlrd.XL_CELL_NUMBER, 0.375, 3)]]

        def cell(self, r, c):
            return self.rows[r][c]

    class Fmt:
        def __init__(self, s):
            self.format_str = s

    class XF:
        def __init__(self, key):
            self.format_key = key

    class Book:
        datemode, nsheets = 0, 1
        xf_list = [XF(0), XF(1), XF(2), XF(3)]
        format_map = {0: Fmt("General"), 1: Fmt("$#,##0.00;($#,##0.00)"), 2: Fmt("mm/dd/yyyy"), 3: Fmt("# ?/?")}

        def sheets(self):
            return [Sheet()]

    monkeypatch.setattr(xlrd, "open_workbook", lambda **k: Book())
    path = tmp_path / "old.xls"
    path.write_bytes(b"\xd0\xcf\x11\xe0" + b"\0" * 60)
    assert convert(md, path).strip() == "|Amount|Day|Ratio|\n|---|---|---|\n|($4,500.50)|03/15/2026|3/8|"


def test_zip_uses_the_same_sheet_converter(md, tmp_path):
    raw = raw_xlsx(tmp_path / "inner.xlsx")
    zpath = tmp_path / "bundle.zip"
    with zipfile.ZipFile(zpath, "w") as z:
        z.write(raw, "inner.xlsx")
    assert "|Sum|=B2+1|" in convert(md, zpath) and "₹125,450.75" in convert(md, zpath)


# one row per format of the suite's Data_Types_Formatting sheet; the extension's test uses the
# same rows and expects the same text
FORMAT_ROWS = [
    (125450.75, 164, "&#8377;#,##0.00", "₹125,450.75"),
    (-4500.5, 165, "$#,##0.00;($#,##0.00)", "($4,500.50)"),
    (0.8754, 10, None, "87.54%"),
    (4.52e-07, 11, None, "4.52E-07"),
    (98765432101234, 1, None, "98765432101234"),
    (46096, 166, "mm/dd/yyyy", "03/15/2026"),
    (46309, 167, "dddd, mmmm dd, yyyy", "Wednesday, October 14, 2026"),
    (0.8649305555555555, 168, "hh:mm:ss AM/PM", "08:45:30 PM"),
    (0, 3, None, "0"),
    (0.375, 12, None, "3/8"),
    (3.14159265358979, 169, "0.0000000000", "3.1415926536 (3.14159265358979)"),  # digits hidden: stored value too
    (1.5104166666666667, 170, "[h]:mm:ss", "36:15:00"),
    (0.125, 9, None, "13% (0.125)"),
    (0.30000000000000004, 171, "0.0", "0.3"),  # floating-point noise is not a hidden digit
    (1234.5, 172, "$#,##0.00", "$1,234.50"),
    (1234.567, 173, "$#,##0.00", "$1,234.57 (1234.567)"),
    (2.7, 174, "# ?/4", "2 3/4 (2.7)"),
    (0.5, 12, None, "1/2"),
    (-5, 175, "0;0", "5 (-5)"),  # the negative section drops the sign
    (1234567, 176, '#,##0,"K"', "1,235K (1234567)"),
    (-0.004, 2, None, "-0.00 (-0.004)"),
]


def formats_xlsx(path):
    custom = "".join(f'<numFmt numFmtId="{i}" formatCode="{c.replace(chr(34), "&quot;")}"/>' for _, i, c, _ in FORMAT_ROWS if c)
    xfs = "<xf numFmtId=\"0\"/>" + "".join(f'<xf numFmtId="{i}" applyNumberFormat="1"/>' for _, i, _, _ in FORMAT_ROWS)
    styles = (_STYLES.split("<numFmts")[0] + f"<numFmts>{custom}</numFmts>" + _STYLES.split("</numFmts>")[1].split("<cellXfs")[0]
              + f"<cellXfs>{xfs}</cellXfs></styleSheet>")
    rows = "".join(f'<row r="{k + 1}"><c r="A{k + 1}" s="{k + 1}"><v>{v!r}</v></c></row>' for k, (v, _, _, _) in enumerate(FORMAT_ROWS))
    sheet = _SHEET.split("<sheetData>")[0] + f"<sheetData>{rows}</sheetData></worksheet>"
    with zipfile.ZipFile(path, "w") as z:
        for name, text in [("[Content_Types].xml", _CT), ("_rels/.rels", _RELS), ("xl/workbook.xml", _WB),
                           ("xl/_rels/workbook.xml.rels", _WB_RELS), ("xl/styles.xml", styles), ("xl/worksheets/sheet1.xml", sheet)]:
            z.writestr(name, text)
    return path


def test_suite_formats_show_what_excel_shows(md, tmp_path):
    out = convert(md, formats_xlsx(tmp_path / "formats.xlsx")).strip().split("\n")
    assert [x.strip("|") for x in out if not x.startswith("|---")] == [shown for *_, shown in FORMAT_ROWS]


def test_numbers_in_general_format_are_never_rounded(md, tmp_path):
    # same rows and text as the extension's test
    rows = "".join(f'<row r="{k + 1}"><c r="A{k + 1}"><v>{v}</v></c></row>'
                   for k, v in enumerate(["98765432101234", "3.14159265358979", "4.52e-7", "0.1", "7", "-12.5", "1E+20", "0.00001"]))
    sheet = _SHEET.split("<sheetData>")[0] + f"<sheetData>{rows}</sheetData></worksheet>"
    out = [x for x in convert(md, raw_xlsx(tmp_path / "g.xlsx", sheet)).strip().split("\n") if not x.startswith("|---")]
    assert out == ["|98765432101234|", "|3.14159265358979|", "|4.52e-07|", "|0.1|", "|7|", "|-12.5|", "|1e+20|", "|1e-05|"]


# same rows as the extension's test: (value, format, hides digits)
HIDES_ROWS = [
    (3.14159265358979, "0.0000000000", True),
    (3.14159265358979, "0.00000000000000", False),
    (0.30000000000000004, "0.0", False),
    (0.125, "0%", True),
    (0.125, "0.0%", False),
    (1234.5, "$#,##0.00", False),
    (1234.567, "$#,##0.00", True),
    (1234567, '#,##0,"K"', True),
    (1234000, '#,##0,"K"', False),
    (1 / 3, "# ?/?", False),
    (2.7, "# ?/4", True),
    (0.123, "# ???/???", True),
    (123456, "0.00E+00", True),
    (123000, "0.00E+00", False),
    (12345, "##0.0E+0", True),
    (-5, "0;0", True),
    (-5, "0;(0)", False),
    (5, '"Yes"', True),
    (0, '"Yes"', False),
    (45000.5, "yyyy-mm-dd", False),
    (1.5, "[h]:mm", False),
    (2.5, "General", False),
    (2.5, "@", False),
    (7.25, "[<10]0.0;0", True),
    (-7.25, "[<10]0.0;0", False),
]


@pytest.mark.parametrize("v,fmt,hidden", HIDES_ROWS)
def test_hides_digits(v, fmt, hidden):
    assert hides_digits(v, fmt) is hidden


def test_stored_value_text():
    assert [stored(v) for v in (3.14159265358979, 0.1 + 0.2, 1234567.891, 1e20, 1.5e-5, -0.004, 0, 120)] == [
        "3.14159265358979", "0.3", "1234567.891", "1e+20", "1.5e-05", "-0.004", "0", "120"]
