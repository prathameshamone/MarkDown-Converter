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


@pytest.mark.parametrize("key", ["docx_styled", "docx_unstyled", "pptx", "xlsx", "html", "pdf"])
def test_no_content_lost(md, samples, key):
    if key not in samples:
        pytest.skip("report.pdf not generated (node samples/make_pdf.mjs)")
    out = convert(md, samples[key])
    r = compare(samples[key], out)
    assert not r["missing"], r["missing"]
    assert not r["numbers_changed"], r["numbers_changed"]
    assert r["order"] >= (0.85 if key == "pptx" else 0.97)  # PPTX: markitdown orders shapes by position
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
    assert "|East|450|470||" in out
    assert "[Image: Bar chart of revenue by region]" in out and "[Image not converted]" in out
    assert "**Chart: Headcount by year**\n\n|Category|Engineering|Sales|" in out
    assert "file_name_v2.txt with C# code; 5 * 3 = 15" in out
    assert re.search(r"^1\\\. This sentence", out, re.M) and re.search(r"^\\# not a heading", out, re.M)
    assert "base64" not in out


def test_unstyled_docx_headings(md, samples):
    out = convert(md, samples["docx_unstyled"])
    assert [x for x in out.split("\n") if x.startswith("#")] == [
        "# Quarterly Safety Report", "## 1. Introduction", "### 1.1 Background", "#### Key Findings", "## 2. Results",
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
    assert "## Targets\n\n|Year|Target|\n|---|---|\n|2026|5000|" in out
    assert not re.search(r"NaN|Unnamed", out)


def test_html(md, samples):
    out = convert(md, samples["html"])
    assert "|Sensor|Temperature (°C) / Min|Temperature (°C) / Max|Comment|" in out
    assert "|S-3|-0.5|33.1|Evening run|" in out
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
