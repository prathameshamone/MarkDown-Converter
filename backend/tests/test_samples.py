"""End-to-end on generated sample documents, plus a content check against each source."""

import io
import re

import pytest

from app.conv.markdown import clean_markdown
from check_content import compare


def convert(md, path) -> str:
    return clean_markdown(md.convert(str(path)).markdown)


def dividers(block: str) -> int:
    return sum(bool(re.fullmatch(r"\|(-+\|)+", x)) for x in block.split("\n"))


def tables(s: str) -> list[str]:
    return [b for b in re.split(r"\n{2,}", s) if b.startswith("|")]


@pytest.mark.parametrize("key", ["docx_styled", "docx_unstyled", "pptx", "pptx_slides", "xlsx", "html", "pdf"])
def test_no_content_lost(md, samples, key):
    if key not in samples:
        pytest.skip("report.pdf not generated (node samples/make_pdf.mjs)")
    out = convert(md, samples[key])
    r = compare(samples[key], out)
    assert not r["missing"], r["missing"]
    assert not r["numbers_changed"], r["numbers_changed"]
    assert r["order"] >= (0.85 if key == "pptx" else 0.97)  # deck.pptx: chart data is written row by row
    for t in tables(out):
        assert dividers(t) == 1


def test_styled_docx(md, samples):
    out = convert(md, samples["docx_styled"])
    for h in ["# Annual Operations Review", "# Overview", "## Scope", "## Regional results", "### Figures"]:
        assert re.search(rf"^{re.escape(h)}$", out, re.M), h
    assert "<table" not in out
    assert "|North|1,200|1,350.5|Strong growth<br>New office opened<br>(Oslo)|" in out
    assert "|South|980||Uses A\\|B testing|" in out
    assert "|East|n/a (office closed)||Reopened in May|" in out
    assert "||450|470||" in out  # merged "East" written once, in the row above
    assert "[Image: Bar chart of revenue by region]" in out and "[Image not converted]" in out
    assert "**Chart: Headcount by year**\n\n|Category|Engineering|Sales|" in out
    assert "file_name_v2.txt with C# code; 5 * 3 = 15" in out
    assert re.search(r"^1\\\. This sentence", out, re.M) and re.search(r"^\\# not a heading", out, re.M)
    assert "base64" not in out


def test_unstyled_docx_headings(md, samples):
    out = convert(md, samples["docx_unstyled"])
    assert [x for x in out.split("\n") if x.startswith("#")] == [
        "# Quarterly Safety Report", "## 1. Introduction", "### 1.1 Background", "## 2. Results",
    ]
    assert "**Important: all incidents must be reported within 24 hours.**" in out
    assert "**Note:**" in out and "**Revenue** grew by 12%" in out


def test_pptx(md, samples):
    out = convert(md, samples["pptx"])
    assert "|Search|Asha|Done|Shipped in v2.1<br>Behind flag in EU|" in out
    assert "|Export|Ravi||Supports CSV\\|TSV|" in out
    assert "|Total|||3 features|" in out
    assert "**Chart: Headcount by year**" in out and "|2023|40|12|" in out  # values as stored, not 40.0
    assert "[Image: Team photo from the 2025 offsite]" in out and "[Image not converted]" in out
    assert ".jpg)" not in out  # no invented image file names


def test_xlsx(md, samples):
    out = convert(md, samples["xlsx"])
    assert "|North|1234.5|12.5%|Line one<br>Line two|" in out
    assert "|South|980||A\\|B test|" in out
    assert "|West||-4.0%||" in out
    assert "|Total (all regions)|||2214.5|" in out
    assert "[Chart: Revenue by region]" in out
    assert "# Targets\n\n|Year|Target|\n|---|---|\n|2026|5000|" in out
    assert not re.search(r"NaN|Unnamed", out)


def test_html(md, samples):
    out = convert(md, samples["html"])
    assert "|Sensor|Temperature (°C) / Min|Max|Comment|" in out
    assert "||-0.5|33.1|Evening run|" in out
    assert "[Image: Line chart of daily temperature]" in out and "[Image: Humidity chart]" in out
    assert "```\n| not | a | table |\n\n\n*keep* this_exactly   as is\n```" in out


def test_pdf(md, samples):
    if "pdf" not in samples:
        pytest.skip("report.pdf not generated")
    out = convert(md, samples["pdf"])
    assert [x for x in out.split("\n") if x.startswith("#")] == ["# Warehouse Audit 2026", "## 1. Inventory", "### 1.1 Method", "## 2. Recommendations"]
    assert "|Site|Units|Shrinkage|\n|---|---|---|\n|Leeds|12,400|0.6%|\n|Bristol|9,850|1.1%|\n|Glasgow|7,020||" in out


def test_csv_and_other_formats_still_work(md, tmp_path):
    (tmp_path / "a.csv").write_text("name,note\nAsha,A|B\nRavi,\n", encoding="utf-8")
    assert convert(md, tmp_path / "a.csv") == "|name|note|\n|---|---|\n|Asha|A\\|B|\n|Ravi||\n"
    (tmp_path / "a.json").write_text('{"k": [1, 2]}', encoding="utf-8")
    assert '"k"' in convert(md, tmp_path / "a.json")
    (tmp_path / "a.txt").write_text("plain   text\n\n\n\nmore", encoding="utf-8")
    assert convert(md, tmp_path / "a.txt") == "plain text\n\nmore\n"


def test_api_end_to_end(samples):
    from fastapi.testclient import TestClient

    from app.main import app

    client = TestClient(app)
    with open(samples["docx_styled"], "rb") as f:
        r = client.post("/convert", files={"file": ("styled.docx", f)})
    assert r.status_code == 200
    assert "|Region|Q1|Q2|Notes|" in r.json()["markdown"]
    r = client.post("/convert", files={"file": ("x.png", io.BytesIO(b"not really a png"))})
    assert r.status_code in (200, 422)


def test_headings_docx_consistent(md, samples):
    out = convert(md, samples["docx_headings"])
    headings = [ln for ln in out.split("\n") if ln.startswith("#")]
    assert headings == [
        "# Overview", "# 1 Scope", "# 2 Methods", "# 3 Results",
        "## 3.1 Regional results of the customer satisfaction survey for the northern sales region",
        "## 3.2 Costs", "## 3.3 Staffing", "## 3.4 Risks", "# 4 Discussion", "# Appendix",
    ]
    assert "\n**Total**\n" in out
    assert "**Note:** labels inside a sentence stay inline." in out
    assert "|Owner|Team|" in out


def test_xlsx_merges_written_once(md, tmp_path):
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    for row in [["Region", "Q1", "Q2"], ["North", 1, 2], [None, 3, 4], ["Total", None, 10]]:
        ws.append(row)
    ws.merge_cells("A2:A3")
    ws.merge_cells("A4:B4")
    path = tmp_path / "merges.xlsx"
    wb.save(path)
    assert convert(md, path).strip() == "|Region|Q1|Q2|\n|---|---|---|\n|North|1|2|\n||3|4|\n|Total||10|"


def test_pptx_merges_written_once(md, tmp_path):
    from pptx import Presentation
    from pptx.util import Inches

    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    table = slide.shapes.add_table(4, 3, Inches(1), Inches(1), Inches(6), Inches(2)).table
    for r, row in enumerate([["A", "B", "C"], ["Big", "", "1"], ["", "", "2"], ["x", "y", "3"]]):
        for c, v in enumerate(row):
            table.cell(r, c).text = v
    table.cell(1, 0).merge(table.cell(2, 1))
    path = tmp_path / "merges.pptx"
    prs.save(path)
    out = convert(md, path)
    assert "|A|B|C|\n|---|---|---|\n|Big||1|\n|||2|\n|x|y|3|" in out


MANUAL_TITLES = ["Measuring Resistance", "Ohm's Law", "Series Circuits", "Parallel Circuits"]
MANUAL_HEADINGS = ["# Lab Manual"] + [
    h
    for k in range(1, 5)
    for h in [f"## Experiment No. {k}: {MANUAL_TITLES[k - 1]}", "### 1. Aim", "### 2. Theory"]
    + (["#### 2.1 Background"] if k == 2 else [])
    + ["### 3. Procedure", "### References"]
]


def test_manual_docx(md, samples):
    out = convert(md, samples["docx_manual"])
    assert [ln for ln in out.split("\n") if ln.startswith("#")] == MANUAL_HEADINGS
    steps = (
        "1. Connect the meter\n2. Switch on the supply\n3. Record the reading\n\nWait until the reading is stable.\n\n"
        "4. Repeat three times\n   - a) Use the lowest range first\n5. Switch off the supply"
    )
    assert out.count(steps) == 4  # interrupted list continues at 4; nested item keeps "a)"
    assert "**Aim**" not in out and "**References**" not in out
    assert "|Item|Value|Notes|" in out
    assert "|Voltage|5 V|Uses the **fast** range|" in out  # emphasis in a sentence kept
    assert "|Current|2 mA|Line one<br>Line two|" in out  # whole-cell bold dropped
