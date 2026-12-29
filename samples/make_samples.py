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


# --------------------------------------------------------------------------- PPTX layouts
_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
_MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"


def _runs(tf, paras):
    """paras: [(runs, props)]; runs: [(text, {b, i, sz, font, strike, sup, sub, link})];
    props: {lvl, bullet: "char" | "<autonum scheme>" | None}."""
    from lxml import etree
    from pptx.util import Pt

    for k, (runs, props) in enumerate(paras):
        p = tf.paragraphs[0] if k == 0 else tf.add_paragraph()
        p.level = props.get("lvl", 0)
        b = props.get("bullet")
        if b:
            ppr = p._p.get_or_add_pPr()
            if b == "char":
                etree.SubElement(ppr, f"{{{_A}}}buChar", char="•")
            else:
                etree.SubElement(ppr, f"{{{_A}}}buAutoNum", type=b)
        for text, f in runs:
            r = p.add_run()
            r.text = text
            if f.get("b"):
                r.font.bold = True
            if f.get("i"):
                r.font.italic = True
            if f.get("sz"):
                r.font.size = Pt(f["sz"])
            if f.get("font"):
                r.font.name = f["font"]
            rpr = r._r.get_or_add_rPr()
            if f.get("strike"):
                rpr.set("strike", "sngStrike")
            if f.get("sup"):
                rpr.set("baseline", "30000")
            if f.get("sub"):
                rpr.set("baseline", "-25000")
            if f.get("link"):
                r.hyperlink.address = f["link"]


def _box(shapes, x, y, w, h, paras, shape=None):
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.util import Inches

    if shape:
        sh = shapes.add_shape(MSO_SHAPE.OVAL, Inches(x), Inches(y), Inches(w), Inches(h))
    else:
        sh = shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = sh.text_frame
    tf.word_wrap = True
    _runs(tf, [(([(t, f)] if isinstance(t, str) else t), props) for t, f, props in paras])
    return sh


def _line(text, **f):
    return (text, f, {})


def make_slides_pptx(path: Path):
    """Layouts markitdown reads out of order or drops: columns with their own headings, a title
    in a plain text box, number/marker boxes beside text, auto-numbered and nested lists, inline
    formatting, a code block, text needing escapes, a group with mc:AlternateContent, SmartArt,
    a key/value grid of text boxes, inherited placeholder bullets and small source credits."""
    import copy

    from lxml import etree
    from pptx import Presentation
    from pptx.opc.packuri import PackURI
    from pptx.opc.package import Part
    from pptx.util import Inches

    prs = Presentation()
    blank, title_only, content = prs.slide_layouts[6], prs.slide_layouts[5], prs.slide_layouts[1]

    # 1: title in a plain text box, two columns each with a heading and a list, small credit
    s = prs.slides.add_slide(blank)
    sh = s.shapes
    _box(sh, 0.5, 0.3, 9, 0.8, [_line("Pros and Cons of Remote Work", sz=36)])
    _box(sh, 0.5, 1.4, 4, 0.5, [_line("Pros", b=True, sz=20)])
    _box(sh, 5.0, 1.4, 4, 0.5, [_line("Cons", b=True, sz=20)])
    _box(sh, 0.5, 2.0, 4, 2.5, [
        ("No commute", {"sz": 16}, {"bullet": "char"}),
        ("Flexible hours", {"sz": 16}, {"bullet": "char"}),
        ("Core hours still apply", {"sz": 14}, {"bullet": "char", "lvl": 1}),
    ])
    _box(sh, 5.0, 2.0, 4, 2.5, [
        ("Isolation", {"sz": 16}, {"bullet": "char"}),
        ("Blurred boundaries", {"sz": 16}, {"bullet": "char"}),
    ])
    _box(sh, 0.5, 6.9, 6, 0.3, [_line("Source: Remote Work Survey 2025, n = 1,200", sz=8)])

    # 2: number circles beside text boxes, a picture, auto-numbering across a nested bullet
    s = prs.slides.add_slide(title_only)
    s.shapes.title.text = "Setup Steps"
    for k, text in enumerate(["Install the CLI", "Run init in the project folder", "Configure the API key"]):
        _box(s.shapes, 0.5, 1.5 + k * 0.9, 0.5, 0.5, [_line(str(k + 1), sz=14)], shape="oval")
        _box(s.shapes, 1.2, 1.45 + k * 0.9, 4.5, 0.6, [_line(text, sz=16)])
    pic = s.shapes.add_picture(io.BytesIO(png_bytes()), Inches(6.5), Inches(1.5))
    pic._element.nvPicPr.cNvPr.set("descr", "Architecture diagram")
    _box(s.shapes, 0.5, 4.6, 8, 2.2, [
        ("Check the version", {"sz": 14}, {"bullet": "arabicPeriod"}),
        ("Open settings", {"sz": 14}, {"bullet": "arabicPeriod"}),
        ("Advanced tab", {"sz": 12}, {"bullet": "char", "lvl": 1}),
        ("Save", {"sz": 14}, {"bullet": "arabicPeriod"}),
        ("Option one", {"sz": 14}, {"bullet": "alphaLcParenR", "lvl": 1}),
        ("Option two", {"sz": 14}, {"bullet": "alphaLcParenR", "lvl": 1}),
    ])

    # 3: inline formatting, links, inline code, a code block, text that needs escapes
    s = prs.slides.add_slide(title_only)
    s.shapes.title.text = "Formatting"
    _box(s.shapes, 0.5, 1.4, 9, 3.2, [
        ([("Use ", {}), ("bold", {"b": True}), (" and ", {}), ("italic", {"i": True}), (" and ", {}),
          ("old", {"strike": True}), (" text; E = mc", {}), ("2", {"sup": True}), (" and H", {}),
          ("2", {"sub": True}), ("O.", {})], {}, {}),
        ([("See ", {}), ("the docs", {"link": "https://example.com/a_(b)"}), (" and run ", {}),
          ("npm test", {"font": "Consolas"}), (".", {})], {}, {}),
        ([("*not emphasis* and 5 * 3 and file_name_v2", {})], {}, {}),
        ([("# not a heading", {})], {}, {}),
        ([("1. not a list", {})], {}, {}),
        ([("<b>not html</b> & &amp;", {})], {}, {}),
    ])
    _box(s.shapes, 0.5, 4.8, 9, 2, [
        _line(x, font="Consolas", sz=12) for x in ["def add(a, b):", "    return a + b", "", "print(add(1, 2))"]
    ])

    # 4: a group holding mc:AlternateContent, SmartArt, a key/value grid of text boxes
    s = prs.slides.add_slide(title_only)
    s.shapes.title.text = "Hidden Places"
    grp = s.shapes.add_group_shape()
    alt = _box(grp.shapes, 0.5, 1.4, 4, 0.5, [_line("Inside alternate content", sz=14)])
    _box(grp.shapes, 0.5, 2.0, 4, 0.5, [_line("Grouped caption", sz=10)])
    ac = etree.Element(f"{{{_MC}}}AlternateContent", nsmap={"mc": _MC})
    choice = etree.SubElement(ac, f"{{{_MC}}}Choice", Requires="a14")
    fallback = etree.SubElement(ac, f"{{{_MC}}}Fallback")
    el = alt._element
    el.addprevious(ac)
    choice.append(el)
    fb = copy.deepcopy(el)
    for t in fb.iter(f"{{{_A}}}t"):
        t.text = "Inside alternate content"
    fallback.append(fb)

    pts = [("0", "doc", ""), ("1", "node", "Plan"), ("2", "node", "Design"), ("3", "node", "Build"),
           ("4", "node", "Ship"), ("9", "pres", "")]
    cxns = [("0", "1", 0), ("1", "2", 0), ("1", "3", 1), ("0", "4", 1)]
    D = "http://schemas.openxmlformats.org/drawingml/2006/diagram"
    xml = f'<dgm:dataModel xmlns:dgm="{D}" xmlns:a="{_A}"><dgm:ptLst>'
    for mid, typ, text in pts:
        body = f"<a:r><a:t>{text}</a:t></a:r>" if text else ""
        tattr = "" if typ == "node" else f' type="{typ}"'
        xml += f'<dgm:pt modelId="{mid}"{tattr}><dgm:t><a:bodyPr/><a:p>{body}</a:p></dgm:t></dgm:pt>'
    xml += "</dgm:ptLst><dgm:cxnLst>"
    for k, (src, dst, o) in enumerate(cxns):
        xml += f'<dgm:cxn modelId="c{k}" srcId="{src}" destId="{dst}" srcOrd="{o}"/>'
    xml += "</dgm:cxnLst></dgm:dataModel>"
    part = Part(PackURI("/ppt/diagrams/data1.xml"),
                "application/vnd.openxmlformats-officedocument.drawingml.diagramData+xml",
                s.part.package, xml.encode())
    rid = s.part.relate_to(part, "http://schemas.openxmlformats.org/officeDocument/2006/relationships/diagramData")
    frame = etree.fromstring(
        f'<p:graphicFrame xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" xmlns:a="{_A}"'
        f' xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" xmlns:dgm="{D}">'
        '<p:nvGraphicFramePr><p:cNvPr id="90" name="Diagram 1"/><p:cNvGraphicFramePr/><p:nvPr/></p:nvGraphicFramePr>'
        f'<p:xfrm><a:off x="{Inches(5.5)}" y="{Inches(1.4)}"/><a:ext cx="{Inches(4)}" cy="{Inches(2)}"/></p:xfrm>'
        f'<a:graphic><a:graphicData uri="{D}"><dgm:relIds r:dm="{rid}" r:lo="" r:qs="" r:cs=""/></a:graphicData></a:graphic>'
        "</p:graphicFrame>"
    )
    s.shapes._spTree.append(frame)
    for k, (key, val) in enumerate([("Name", "Alice"), ("Role", "Engineer"), ("Team", "Search")]):
        _box(s.shapes, 0.5, 4.2 + k * 0.6, 2, 0.4, [_line(key, sz=14)])
        _box(s.shapes, 2.7, 4.2 + k * 0.6, 3, 0.4, [_line(val, sz=14)])

    # 5: a content placeholder whose bullets come from the master, notes with a list
    s = prs.slides.add_slide(content)
    s.shapes.title.text = "Agenda"
    tf = s.placeholders[1].text_frame
    tf.text = "Welcome"
    for text, lvl in [("Introductions", 1), ("Roadmap", 0)]:
        p = tf.add_paragraph()
        p.text = text
        p.level = lvl
    s.notes_slide.notes_text_frame.text = "Keep it short."
    prs.save(path)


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


def make_headings_docx(path: Path):
    """Headings that look the same but are built differently: one Word heading style, the rest
    direct formatting; a tab after the number; text split across runs; a plain-weight number;
    a long numbered heading; a slightly different font size; plus bold labels that must stay text."""
    from docx import Document
    from docx.oxml import OxmlElement
    from docx.shared import Pt

    doc = Document()
    doc.styles["Normal"].font.size = Pt(11)
    body = "This paragraph is ordinary body text, long enough to read like a real paragraph of prose."

    def head(parts, size=14, plain_first=False):
        p = doc.add_paragraph()
        for k, t in enumerate(parts):
            r = p.add_run()
            if t == "\t":
                r._r.append(OxmlElement("w:tab"))
            else:
                r.text = t
            r.bold = not (plain_first and k == 0)
            r.font.size = Pt(size)
        doc.add_paragraph(body)

    doc.add_paragraph("Overview", style="Heading 1")  # the only styled heading
    doc.add_paragraph(body)
    head(["1 Scope"])
    head(["2", "\t", "Methods"])  # tab after the number
    head(["3 Results"])
    head(["3.1 Regional results of the customer satisfaction survey for the northern sales region"], 12)  # 14 words
    head(["3.", "2 Co", "sts"], 12)  # split across runs
    head(["3.3 ", "Staffing"], 12, plain_first=True)  # number in plain weight
    head(["3.4 Risks"], 13)  # slightly different size, same numbering depth
    head(["4 Discussion"])
    head(["Appendix"])  # unnumbered sibling of the numbered sections
    r = doc.add_paragraph().add_run("Total")  # bold label line
    r.bold = True
    doc.add_paragraph("Twelve sites in all.")
    p = doc.add_paragraph()
    p.add_run("Note:").bold = True
    p.add_run(" labels inside a sentence stay inline.")
    t = doc.add_table(rows=2, cols=2)
    t.cell(0, 0).paragraphs[0].add_run("Owner").bold = True
    t.cell(0, 1).text = "Team"
    t.cell(1, 0).text = "Ana"
    t.cell(1, 1).text = "Ops"
    doc.add_paragraph("End of report.")
    doc.save(path)


def make_manual_docx(path: Path):
    """A lab-manual layout: a series of "Experiment No. N" chapters whose formatting drifts;
    sections numbered by Word's list numbering (restarting per chapter) plus typed subsections;
    repeated "References"; a steps list interrupted by text, with a nested lettered item; and a
    table with bold header, bold label column and bold inside a sentence."""
    from docx import Document
    from docx.oxml import parse_xml
    from docx.oxml.ns import nsdecls, qn
    from docx.shared import Pt

    doc = Document()
    doc.styles["Normal"].font.size = Pt(11)
    numbering = doc.part.numbering_part.element

    def lvl(ilvl, fmt, text):
        return (f'<w:lvl w:ilvl="{ilvl}"><w:start w:val="1"/><w:numFmt w:val="{fmt}"/>'
                f'<w:lvlText w:val="{text}"/><w:lvlJc w:val="left"/></w:lvl>')

    abstracts = {
        80: lvl(0, "decimal", "%1.") + lvl(1, "decimal", "%1.%2"),  # section headings
        81: lvl(0, "decimal", "%1.") + lvl(1, "lowerLetter", "%2)"),  # procedure steps
    }
    first_num = numbering.find(qn("w:num"))
    for aid, body in abstracts.items():
        el = parse_xml(f'<w:abstractNum {nsdecls("w")} w:abstractNumId="{aid}">{body}</w:abstractNum>')
        if first_num is not None:
            first_num.addprevious(el)
        else:
            numbering.append(el)

    def new_num(num_id, abstract_id, restart=True):
        override = '<w:lvlOverride w:ilvl="0"><w:startOverride w:val="1"/></w:lvlOverride>' if restart else ""
        numbering.append(parse_xml(
            f'<w:num {nsdecls("w")} w:numId="{num_id}"><w:abstractNumId w:val="{abstract_id}"/>{override}</w:num>'))

    def numbered(p, num_id, ilvl=0):
        p._p.get_or_add_pPr().append(parse_xml(
            f'<w:numPr {nsdecls("w")}><w:ilvl w:val="{ilvl}"/><w:numId w:val="{num_id}"/></w:numPr>'))
        return p

    def para(text, bold=False, size=None):
        p = doc.add_paragraph()
        r = p.add_run(text)
        r.bold = bold
        if size:
            r.font.size = Pt(size)
        return p

    body = "This paragraph is ordinary body text that explains the step in a full sentence."
    doc.add_paragraph("Lab Manual", style="Title")
    para(body)
    titles = {1: ("Measuring Resistance", 16), 2: ("Ohm's Law", 16), 3: ("Series Circuits", 14), 4: ("Parallel Circuits", 11)}
    for k, (title, size) in titles.items():
        para(f"Experiment No. {k}: {title}", bold=True, size=size)  # formatting drifts per chapter
        sec = 100 + k
        new_num(sec, 80)  # section numbering restarts in every chapter
        numbered(para("Aim", bold=True, size=12), sec)
        para(body)
        numbered(para("Theory", bold=True, size=12), sec)
        para(body)
        if k == 2:
            para("2.1 Background", bold=True, size=12)  # typed subsection under a Word-numbered section
            para(body)
        numbered(para("Procedure", bold=True, size=12), sec)
        steps = 200 + k
        new_num(steps, 81)
        for t in ["Connect the meter", "Switch on the supply", "Record the reading"]:
            numbered(para(t), steps)
        para("Wait until the reading is stable.")  # interrupts the list: numbering continues
        numbered(para("Repeat three times"), steps)
        numbered(para("Use the lowest range first"), steps, ilvl=1)
        numbered(para("Switch off the supply"), steps)
        para("References", bold=True, size=12)
        para("Lab handbook, chapter " + str(k) + ".")

    t = doc.add_table(rows=3, cols=3)
    cells = [["Item", "Value", "Notes"], ["Voltage", "5 V", "Uses the fast range"], ["Current", "2 mA", "Line one\nLine two"]]
    for r, row in enumerate(cells):
        for c, v in enumerate(row):
            cell = t.cell(r, c)
            lines = v.split("\n")
            par = cell.paragraphs[0]
            for n, line in enumerate(lines):
                if n:
                    par = cell.add_paragraph()
                if v == "Uses the fast range":
                    par.add_run("Uses the ")
                    par.add_run("fast").bold = True  # emphasis inside a sentence: kept
                    par.add_run(" range")
                else:
                    par.add_run(line).bold = r == 0 or c == 0 or v.startswith("Line")
    para("End of manual.")
    doc.save(path)


def build_all(outdir: Path) -> dict[str, Path]:
    outdir.mkdir(parents=True, exist_ok=True)
    paths = {
        "pptx": outdir / "deck.pptx",
        "pptx_slides": outdir / "slides.pptx",
        "docx_styled": outdir / "styled.docx",
        "docx_unstyled": outdir / "unstyled.docx",
        "docx_headings": outdir / "headings.docx",
        "docx_manual": outdir / "manual.docx",
        "xlsx": outdir / "workbook.xlsx",
        "html": outdir / "page.html",
        "report_html": outdir / "report.html",
    }
    chart_xml = make_pptx(paths["pptx"])
    make_slides_pptx(paths["pptx_slides"])
    make_styled_docx(paths["docx_styled"], chart_xml)
    make_unstyled_docx(paths["docx_unstyled"])
    make_headings_docx(paths["docx_headings"])
    make_manual_docx(paths["docx_manual"])
    make_xlsx(paths["xlsx"])
    make_html(paths["html"])
    make_report_html(paths["report_html"])
    return paths


if __name__ == "__main__":
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent / "files"
    for k, v in build_all(out).items():
        print(f"{k:14} {v}")
