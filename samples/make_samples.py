"""Generates sample documents that exercise the hard parts of Markdown conversion:
tables (multi-line, merged, empty and pipe cells), headings (styled and unstyled),
images/charts, and text that needs (or does not need) Markdown escaping.

Usage:  python samples/make_samples.py [outdir]     (default: samples/files)
Needs:  python-docx, python-pptx, openpyxl, Pillow  (backend/requirements-dev.txt)
"""

from __future__ import annotations

import io
import re
import sys
import zipfile
from pathlib import Path

from PIL import Image, ImageDraw

SPECIAL_TEXT = (
    "Use file_name_v2.txt with C# code; 5 * 3 = 15; range 2024 - 2025; "
    "100% done; see [ref] and <tag>; cost is $1,234.50."
)


def png_bytes(color=(31, 111, 235), size=(120, 80)) -> bytes:
    img = Image.new("RGB", size, color)
    ImageDraw.Draw(img).rectangle([10, 10, size[0] - 10, size[1] - 10], outline=(255, 255, 255), width=3)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


# --------------------------------------------------------------------------- PPTX
def make_pptx(path: Path) -> bytes:
    """Returns the XML of the chart it creates, so the DOCX sample can reuse it."""
    from pptx import Presentation
    from pptx.chart.data import CategoryChartData
    from pptx.enum.chart import XL_CHART_TYPE
    from pptx.util import Inches

    prs = Presentation()
    s = prs.slides.add_slide(prs.slide_layouts[0])
    s.shapes.title.text = "Product Roadmap 2026"
    s.placeholders[1].text = "Engineering all-hands"

    s = prs.slides.add_slide(prs.slide_layouts[5])
    s.shapes.title.text = "Release Status"
    tbl = s.shapes.add_table(5, 4, Inches(0.5), Inches(1.5), Inches(9), Inches(3)).table
    data = [
        ["Feature", "Owner", "Status", "Notes"],
        ["Search", "Asha", "Done", "Shipped in v2.1\nBehind flag in EU"],
        ["Export", "Ravi", "", "Supports CSV|TSV"],
        ["Sync", "Mei", "Blocked", "Waiting on API"],
        ["Total", "", "", "3 features"],
    ]
    for r, row in enumerate(data):
        for c, val in enumerate(row):
            tbl.cell(r, c).text = val
    tbl.cell(4, 0).merge(tbl.cell(4, 2))  # "Total" spans three columns

    s = prs.slides.add_slide(prs.slide_layouts[5])
    s.shapes.title.text = "Headcount"
    cd = CategoryChartData()
    cd.categories = ["2023", "2024", "2025"]
    cd.add_series("Engineering", (40, 52, 61))
    cd.add_series("Sales", (12, 15, 21))
    gf = s.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(0.5), Inches(1.5), Inches(5), Inches(3.5), cd)
    gf.chart.has_title = True
    gf.chart.chart_title.text_frame.text = "Headcount by year"
    pic = s.shapes.add_picture(io.BytesIO(png_bytes()), Inches(6), Inches(1.5))
    pic._element.nvPicPr.cNvPr.set("descr", "Team photo from the 2025 offsite")
    s.shapes.add_picture(io.BytesIO(png_bytes((200, 60, 60))), Inches(6), Inches(3.5))  # no alt text
    s.notes_slide.notes_text_frame.text = "Mention hiring plan for Q3."
    prs.save(path)

    with zipfile.ZipFile(path) as z:
        name = next(n for n in z.namelist() if re.match(r"ppt/charts/chart\d+\.xml$", n))
        return z.read(name)


# --------------------------------------------------------------------------- DOCX
def _set_alt(run, alt: str | None):
    doc_pr = run._r.xpath(".//wp:docPr")[0]
    if alt is not None:
        doc_pr.set("descr", alt)


def _add_chart(doc, chart_xml: bytes):
    from docx.opc.constants import RELATIONSHIP_TYPE as RT
    from docx.opc.packuri import PackURI
    from docx.opc.part import Part
    from docx.oxml import parse_xml

    # drop the link to the embedded workbook, which we do not copy over
    chart_xml = re.sub(rb"<c:externalData[^>]*>.*?</c:externalData>|<c:externalData[^>]*/>", b"", chart_xml, flags=re.S)
    part = Part(
        PackURI("/word/charts/chart1.xml"),
        "application/vnd.openxmlformats-officedocument.drawingml.chart+xml",
        chart_xml,
        doc.part.package,
    )
    rid = doc.part.relate_to(part, RT.CHART)
    p = doc.add_paragraph()
    drawing = f"""
<w:r xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"
     xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
     xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
     xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart"
     xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
  <w:drawing><wp:inline><wp:extent cx="4572000" cy="2743200"/><wp:docPr id="99" name="Chart 1"/>
    <a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/chart">
      <c:chart r:id="{rid}"/>
    </a:graphicData></a:graphic></wp:inline></w:drawing>
</w:r>"""
    p._p.append(parse_xml(drawing))


def _fill_table(doc):
    t = doc.add_table(rows=6, cols=4)
    t.style = "Table Grid"
    rows = [
        ["Region", "Q1", "Q2", "Notes"],
        ["North", "1,200", "1,350.5", None],
        ["South", "980", "", "Uses A|B testing"],
        ["East", "n/a (office closed)", None, "Reopened in May"],
        [None, "450", "470", ""],
        ["Total", "2,630", "2,270.5", "Q2 excludes East"],
    ]
    for r, row in enumerate(rows):
        for c, val in enumerate(row):
            if val is not None:
                t.cell(r, c).text = val
    for c in t.rows[0].cells:
        for run in c.paragraphs[0].runs:
            run.bold = True
    # multi-paragraph cell + line break inside a paragraph
    notes = t.cell(1, 3)
    notes.text = "Strong growth"
    notes.add_paragraph("New office opened")
    notes.paragraphs[1].add_run().add_break()
    notes.paragraphs[1].add_run("(Oslo)")
    t.cell(3, 1).merge(t.cell(3, 2))  # horizontal merge
    t.cell(3, 0).merge(t.cell(4, 0))  # vertical merge ("East" spans two rows)
    t.cell(3, 0).text = "East"
    return t


def make_styled_docx(path: Path, chart_xml: bytes):
    from docx import Document

    doc = Document()
    doc.add_paragraph("Annual Operations Review", style="Title")
    doc.add_heading("Overview", level=1)
    p = doc.add_paragraph("This report covers ")
    p.add_run("fiscal year 2025").bold = True
    p.add_run(" results for all regions.")
    doc.add_paragraph("All figures are in thousands of USD.").runs[0].bold = True
    doc.add_heading("Scope", level=2)
    doc.add_paragraph("Retail stores", style="List Bullet")
    doc.add_paragraph("Online channel", style="List Bullet")
    doc.add_paragraph("Collect data", style="List Number")
    doc.add_paragraph("Validate data", style="List Number")
    doc.add_heading("Regional results", level=2)
    _fill_table(doc)
    doc.add_paragraph("Table 1: Quarterly revenue by region.")
    doc.add_heading("Figures", level=3)
    r = doc.add_paragraph().add_run()
    r.add_picture(io.BytesIO(png_bytes()))
    _set_alt(r, "Bar chart of revenue by region")
    r = doc.add_paragraph().add_run()
    r.add_picture(io.BytesIO(png_bytes((200, 60, 60))))  # no alt text
    _add_chart(doc, chart_xml)
    doc.add_heading("Notes", level=2)
    doc.add_paragraph(SPECIAL_TEXT)
    doc.add_paragraph("1. This sentence starts with a number but is not a list.")
    doc.add_paragraph("# not a heading, just a hash")
    doc.save(path)


def make_unstyled_docx(path: Path):
    """No heading styles at all: headings are only visible through formatting."""
    from docx import Document
    from docx.shared import Pt

    doc = Document()

    def para(text, bold=False, size=None):
        p = doc.add_paragraph()
        run = p.add_run(text)
        run.bold = bold
        if size:
            run.font.size = Pt(size)
        return p

    para("Quarterly Safety Report", bold=True, size=20)
    para("Prepared by the safety team")
    para("1. Introduction", bold=True, size=14)
    para("This quarter saw fewer incidents than any quarter since 2019.")
    para("1.1 Background", bold=True, size=12)
    para("Sites were audited twice. 3.5 kg of material was recovered from storage.")
    para("Key Findings", bold=True)
    para("Important: all incidents must be reported within 24 hours.", bold=True)
    p = para("Revenue", bold=True)
    p.add_run(" grew by 12% while incidents fell.")
    para("Note:", bold=True)
    para("Audits continue next quarter.")
    para("This bold line is far too long to be a heading because it keeps going on and on with many words", bold=True)
    t = doc.add_table(rows=2, cols=2)
    t.cell(0, 0).text = "Site"
    t.cell(0, 1).text = "Incidents"
    t.cell(0, 0).paragraphs[0].runs[0].bold = True
    t.cell(1, 0).text = "Plant A"
    t.cell(1, 1).text = "2"
    para("2. Results", bold=True, size=14)
    para("All sites met the target.")
    doc.save(path)


# --------------------------------------------------------------------------- XLSX
def make_xlsx(path: Path):
    from openpyxl import Workbook
    from openpyxl.chart import BarChart, Reference
    from openpyxl.styles import Alignment

    wb = Workbook()
    ws = wb.active
    ws.title = "Sales"
    ws.append(["Region", "Revenue", "Growth", "Comment"])
    ws.append(["North", 1234.5, 0.125, "Line one\nLine two"])
    ws.append(["South", 980, None, "A|B test"])
    ws.append(["West", None, -0.04, ""])
    ws.append(["Total (all regions)", None, None, None])
    ws.merge_cells("A5:C5")
    ws["D5"] = 2214.5
    ws["C2"].number_format = "0.0%"
    ws["C4"].number_format = "0.0%"
    ws["D2"].alignment = Alignment(wrap_text=True)
    chart = BarChart()
    chart.title = "Revenue by region"
    chart.add_data(Reference(ws, min_col=2, min_row=1, max_row=4), titles_from_data=True)
    chart.set_categories(Reference(ws, min_col=1, min_row=2, max_row=4))
    ws.add_chart(chart, "F2")

    ws2 = wb.create_sheet("Targets")
    ws2["B3"] = "Year"
    ws2["C3"] = "Target"
    ws2["B4"] = 2026
    ws2["C4"] = 5000
    wb.save(path)


# --------------------------------------------------------------------------- HTML
HTML = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>Field Test Results</title></head>
<body>
<h1>Field Test Results</h1>
<p>The   field test ran for <strong>six weeks</strong>.&nbsp;&nbsp;Results are below.</p>



<p>Use file_name_v2.txt with C# code; 5 * 3 = 15; range 2024 - 2025; 100% done; see [ref].</p>
<h2>Measurements</h2>
<table>
  <caption>Table 2: Sensor readings</caption>
  <thead>
    <tr><th rowspan="2">Sensor</th><th colspan="2">Temperature (°C)</th><th rowspan="2">Comment</th></tr>
    <tr><th>Min</th><th>Max</th></tr>
  </thead>
  <tbody>
    <tr><th scope="row">S-1</th><td>-4.5</td><td>31.2</td><td><p>Stable</p><p>Recalibrated once</p></td></tr>
    <tr><th scope="row">S-2</th><td></td><td>29.9</td><td>Reads A|B channel<br>intermittently</td></tr>
    <tr><th scope="row" rowspan="2">S-3</th><td>-1.0</td><td>30.0</td><td>Morning run</td></tr>
    <tr><td>-0.5</td><td>33.1</td><td>Evening run</td></tr>
  </tbody>
</table>
<h2>Sites</h2>
<table>
  <tr><td>Site</td><td>Lead</td></tr>
  <tr><td>Harbor</td><td>J. Ortiz</td></tr>
  <tr><td>Ridge</td><td>K. Lee</td></tr>
</table>
<h2>Figures</h2>
<figure><img src="https://example.com/map.png" alt="Map of the three test sites"><figcaption>Figure 1: Test sites</figcaption></figure>
<p><img src="data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==" alt="Wind rose diagram"></p>
<p><img src="https://example.com/IMG_4411.jpg" alt="IMG_4411.jpg"></p>
<p><img src="https://example.com/spacer.gif" alt=""></p>
<svg role="img" aria-label="Line chart of daily temperature" width="200" height="100"><title>Daily temperature</title><polyline points="0,50 50,40 100,60"/></svg>
<canvas aria-label="Humidity chart" width="200" height="100"></canvas>
<h2>Procedure</h2>
<ol><li>Mount sensor</li><li>Run <code>calibrate --all</code></li></ol>
<pre><code>| not | a | table |


*keep* this_exactly   as is
</code></pre>
<p>* This line starts with an asterisk and must stay text.</p>
</body></html>
"""


def make_html(path: Path):
    path.write_text(HTML, encoding="utf-8")


# Printed to report.pdf by Chrome (samples/make_pdf.mjs): a PDF has no heading
# styles, only font sizes/weights, so headings must be inferred.
REPORT_HTML = """<!DOCTYPE html><html><head><meta charset="utf-8"><style>
body { font: 11pt Arial, sans-serif; margin: 2cm; }
h1 { font-size: 22pt; } h2 { font-size: 15pt; } h3 { font-size: 12.5pt; }
table { border-collapse: collapse; } td, th { border: 1px solid #000; padding: 4px 8px; }
</style></head><body>
<h1>Warehouse Audit 2026</h1>
<p>This audit covers all three warehouses. Figures are in units unless stated.</p>
<h2>1. Inventory</h2>
<p>Stock levels were counted on 3 March. <b>Shrinkage</b> fell to 0.8% overall.</p>
<table>
<tr><th>Site</th><th>Units</th><th>Shrinkage</th></tr>
<tr><td>Leeds</td><td>12,400</td><td>0.6%</td></tr>
<tr><td>Bristol</td><td>9,850</td><td>1.1%</td></tr>
<tr><td>Glasgow</td><td>7,020</td><td></td></tr>
</table>
<h3>1.1 Method</h3>
<p>Each aisle was scanned twice and discrepancies were recounted by hand.</p>
<p><b>Counts were verified by two auditors.</b></p>
<h2>2. Recommendations</h2>
<p>Install cycle counting at Bristol before the next audit.</p>
</body></html>
"""


def make_report_html(path: Path):
    path.write_text(REPORT_HTML, encoding="utf-8")


def build_all(outdir: Path) -> dict[str, Path]:
    outdir.mkdir(parents=True, exist_ok=True)
    paths = {
        "pptx": outdir / "deck.pptx",
        "docx_styled": outdir / "styled.docx",
        "docx_unstyled": outdir / "unstyled.docx",
        "xlsx": outdir / "workbook.xlsx",
        "html": outdir / "page.html",
        "report_html": outdir / "report.html",
    }
    chart_xml = make_pptx(paths["pptx"])
    make_styled_docx(paths["docx_styled"], chart_xml)
    make_unstyled_docx(paths["docx_unstyled"])
    make_xlsx(paths["xlsx"])
    make_html(paths["html"])
    make_report_html(paths["report_html"])
    return paths


if __name__ == "__main__":
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent / "files"
    for k, v in build_all(out).items():
        print(f"{k:14} {v}")
