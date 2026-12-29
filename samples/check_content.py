"""Checks a Markdown conversion against its source for lost, changed or reordered content.

Usage:  python samples/check_content.py <source-file> <output.md> [...more pairs]

The source text is read with an independent library (python-docx, python-pptx, openpyxl,
BeautifulSoup, pdfplumber), never with the converters under test. Reports:
  missing  - words in the source that do not appear in the output (multiset difference)
  numbers  - numbers in the source that do not appear verbatim in the output
  order    - share of source words found in the same order in the output (difflib)
  cells    - source table cells whose text is not found in any output table cell
  images   - source pictures/charts vs. images, placeholders and charts in the output
Placeholders ("[Image: ...]") and table syntax may add words; that is reported separately.
"""

from __future__ import annotations

import collections
import difflib
import re
import sys
from pathlib import Path

WORD = re.compile(r"[^\W_]+", re.UNICODE)
NUMBER = re.compile(r"(?<![\w.])-?\d[\d,]*(?:\.\d+)?%?")


def _docx_text(path: Path) -> str:
    import docx
    from docx.oxml.ns import qn

    d = docx.Document(str(path))
    parts = []
    for block in d.element.body.iterchildren():
        if block.tag == qn("w:p"):
            # a tab or line break separates words, as Word displays it
            parts.append("".join((t.text or "") if t.tag == qn("w:t") else " " for t in block.iter(qn("w:t"), qn("w:tab"), qn("w:br"))))
        elif block.tag == qn("w:tbl"):
            seen = set()
            for tc in block.iter(qn("w:tc")):
                if id(tc) in seen:
                    continue
                seen.add(id(tc))
                parts.append("\n".join("".join(t.text or "" for t in p.iter(qn("w:t"))) for p in tc.iter(qn("w:p"))))
    return "\n".join(parts)


_PNS = {
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "mc": "http://schemas.openxmlformats.org/markup-compatibility/2006",
    "c": "http://schemas.openxmlformats.org/drawingml/2006/chart",
    "dgm": "http://schemas.openxmlformats.org/drawingml/2006/diagram",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
}


def _pptx_paragraphs(root) -> list[str]:
    """Every a:p in the XML, groups and mc:AlternateContent included (its Fallback is a copy)."""
    out = []
    for p in root.iter(f"{{{_PNS['a']}}}p"):
        if any(a.tag == f"{{{_PNS['mc']}}}Fallback" for a in p.iterancestors()):
            continue
        out.append("".join(t.text or "" for t in p.iter(f"{{{_PNS['a']}}}t")))
    return out


def _pptx_text(path: Path) -> str:
    from lxml import etree
    from pptx import Presentation

    parts = []
    for slide in Presentation(str(path)).slides:
        root = slide._element
        parts += _pptx_paragraphs(root)
        for frame in root.iter(f"{{{_PNS['p']}}}graphicFrame"):
            rel = frame.find(".//dgm:relIds", _PNS)
            if rel is not None:  # SmartArt: the text lives in its data part
                part = slide.part.related_part(rel.get(f"{{{_PNS['r']}}}dm"))
                parts += _pptx_paragraphs(etree.fromstring(part.blob))
        for shape in slide.shapes:
            if getattr(shape, "has_chart", False) and shape.has_chart:
                ch = shape.chart
                if ch.has_title:
                    parts.append(ch.chart_title.text_frame.text)
                for plot in ch.plots:
                    parts.extend(str(c) for c in plot.categories)
                    for s in plot.series:
                        parts.append(s.name)
                        parts.extend(f"{v:g}" for v in s.values)
        if slide.has_notes_slide:
            parts.append(slide.notes_slide.notes_text_frame.text)
    return "\n".join(parts)


def _xlsx_text(path: Path) -> str:
    import openpyxl

    wb = openpyxl.load_workbook(str(path), data_only=True)
    parts = []
    for ws in wb.worksheets:
        parts.append(ws.title)
        for row in ws.iter_rows(values_only=True):
            parts.extend(str(v) for v in row if v is not None and not isinstance(v, (int, float)))
    return "\n".join(parts)


def _html_text(path: Path) -> str:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(path.read_text(encoding="utf-8"), "html.parser")
    for s in soup(["script", "style", "title"]):
        s.decompose()
    for img in soup.find_all("img"):
        img.replace_with(" " + (img.get("alt") or "") + " ")
    return soup.get_text("\n")


def _pdf_text(path: Path) -> str:
    import pdfplumber

    with pdfplumber.open(str(path)) as pdf:
        return "\n".join(" ".join(w["text"] for w in p.extract_words(use_text_flow=True, x_tolerance_ratio=0.15)) for p in pdf.pages)


def _docx_parts(path: Path) -> tuple[list[str], int]:
    import docx
    from docx.oxml.ns import qn

    body = docx.Document(str(path)).element.body
    cells = []
    for tc in body.iter(qn("w:tc")):
        cells.append(" ".join("".join(t.text or "" for t in p.iter(qn("w:t"))) for p in tc.iter(qn("w:p"))))
    a = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
    drawings = sum(1 for d in body.iter(qn("w:drawing")) if next(d.iter(a + "graphicData"), None) is not None)
    vml = sum(1 for _ in body.iter("{urn:schemas-microsoft-com:vml}imagedata"))
    return cells, drawings + vml


def _pptx_parts(path: Path) -> tuple[list[str], int]:
    from pptx import Presentation

    cells, images = [], 0
    for slide in Presentation(str(path)).slides:
        root = slide._element
        for tc in root.iter(f"{{{_PNS['a']}}}tc"):
            if tc.get("hMerge") != "1" and tc.get("vMerge") != "1":
                cells.append(" ".join(t.text or "" for t in tc.iter(f"{{{_PNS['a']}}}t")))
        for el in root.iter(f"{{{_PNS['p']}}}pic", f"{{{_PNS['c']}}}chart"):
            if not any(a.tag == f"{{{_PNS['mc']}}}Fallback" for a in el.iterancestors()):
                images += 1
    return cells, images


def _html_parts(path: Path) -> tuple[list[str], int]:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(path.read_text(encoding="utf-8"), "html.parser")
    cells = [td.get_text(" ") for td in soup.find_all(["td", "th"]) if td.find(["td", "th"]) is None]
    return cells, len(soup.find_all("img"))


PARTS = {".docx": _docx_parts, ".pptx": _pptx_parts, ".html": _html_parts, ".htm": _html_parts}


def _norm_words(text: str) -> str:
    return " ".join(w.lower() for w in WORD.findall(re.sub(r"\\(.)", r"\1", text.replace("<br>", " "))))


def check_parts(source: Path, markdown: str) -> dict:
    """Table cells and images: what a word count cannot see."""
    reader = PARTS.get(source.suffix.lower())
    if not reader:
        return {}
    cells, images = reader(source)
    out_cells = [_norm_words(c) for line in markdown.split("\n") if line.startswith("|") for c in re.split(r"(?<!\\)\|", line)]
    missing = [c for c in cells if _norm_words(c) and not any(_norm_words(c) in oc for oc in out_cells)]
    shown = len(re.findall(r"!\[|\[Image(?::| not converted)|\[\d+ images not converted\]|\[Chart|\*\*Chart|\[Diagram", markdown))
    return {"cells": len([c for c in cells if _norm_words(c)]), "cells_missing": missing, "images_src": images, "images_out": shown}


READERS = {".docx": _docx_text, ".pptx": _pptx_text, ".xlsx": _xlsx_text, ".html": _html_text, ".htm": _html_text, ".pdf": _pdf_text}


def source_text(path: Path) -> str:
    return READERS[path.suffix.lower()](path)


_MARKUP_TAG = re.compile(r"(?<!\\)</?(?:sup|sub)>")  # formatting markup, not content


def _md_words(md: str) -> list[str]:
    md = _MARKUP_TAG.sub("", re.sub(r"<br>", " ", md))
    md = re.sub(r"\\(.)", r"\1", md)  # escapes are not content
    return WORD.findall(md)


def compare(source: Path, markdown: str) -> dict:
    src = source_text(source)
    sw, ow = WORD.findall(src), _md_words(markdown)
    missing = collections.Counter(w.lower() for w in sw) - collections.Counter(w.lower() for w in ow)
    extra = collections.Counter(w.lower() for w in ow) - collections.Counter(w.lower() for w in sw)
    unescaped = re.sub(r"\\(.)", r"\1", _MARKUP_TAG.sub("", markdown.replace("<br>", " ")))
    numbers = [n for n in NUMBER.findall(src) if n not in unescaped]
    sm = difflib.SequenceMatcher(a=[w.lower() for w in sw], b=[w.lower() for w in ow], autojunk=False)
    in_order = sum(b.size for b in sm.get_matching_blocks())
    return {
        "source_words": len(sw),
        "missing": dict(missing),
        "extra": dict(extra),
        "numbers_changed": numbers,
        "order": in_order / len(sw) if sw else 1.0,
    }


def main(argv: list[str]) -> int:
    if len(argv) < 2 or len(argv) % 2:
        print(__doc__)
        return 2
    bad = 0
    for src, out in zip(argv[::2], argv[1::2]):
        md = Path(out).read_text(encoding="utf-8")
        r = compare(Path(src), md)
        parts = check_parts(Path(src), md)
        ok = not r["missing"] and not r["numbers_changed"] and not parts.get("cells_missing")
        ok = ok and parts.get("images_out", 0) >= parts.get("images_src", 0)
        bad += not ok
        extra = ""
        if parts:
            extra = (f" cells={parts['cells']} cells_missing={parts['cells_missing'] or '-'}"
                     f" images={parts['images_src']}->{parts['images_out']}")
        print(f"{'OK ' if ok else 'BAD'} {Path(src).name:16} words={r['source_words']:<4} in-order={r['order']:.0%} "
              f"missing={r['missing'] or '-'} numbers_changed={r['numbers_changed'] or '-'}{extra} added={r['extra'] or '-'}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
