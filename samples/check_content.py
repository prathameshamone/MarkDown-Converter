"""Checks a Markdown conversion against its source for lost, changed or reordered content.

Usage:  python samples/check_content.py <source-file> <output.md> [...more pairs]

The source text is read with an independent library (python-docx, python-pptx, openpyxl,
BeautifulSoup, pdfplumber), never with the converters under test. Reports:
  missing  - words in the source that do not appear in the output (multiset difference)
  numbers  - numbers in the source that do not appear verbatim in the output
  order    - share of source words found in the same order in the output (difflib)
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
            parts.append("".join(t.text or "" for t in block.iter(qn("w:t"))))
        elif block.tag == qn("w:tbl"):
            seen = set()
            for tc in block.iter(qn("w:tc")):
                if id(tc) in seen:
                    continue
                seen.add(id(tc))
                parts.append("\n".join("".join(t.text or "" for t in p.iter(qn("w:t"))) for p in tc.iter(qn("w:p"))))
    return "\n".join(parts)


def _pptx_text(path: Path) -> str:
    from pptx import Presentation

    parts = []
    for slide in Presentation(str(path)).slides:
        for shape in slide.shapes:
            if shape.has_text_frame:
                parts.append(shape.text_frame.text)
            if getattr(shape, "has_table", False) and shape.has_table:
                for row in shape.table.rows:
                    for cell in row.cells:
                        if not cell.is_spanned:
                            parts.append(cell.text)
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


READERS = {".docx": _docx_text, ".pptx": _pptx_text, ".xlsx": _xlsx_text, ".html": _html_text, ".htm": _html_text, ".pdf": _pdf_text}


def source_text(path: Path) -> str:
    return READERS[path.suffix.lower()](path)


def _md_words(md: str) -> list[str]:
    md = re.sub(r"<br>", " ", md)
    md = re.sub(r"\\(.)", r"\1", md)  # escapes are not content
    return WORD.findall(md)


def compare(source: Path, markdown: str) -> dict:
    src = source_text(source)
    sw, ow = WORD.findall(src), _md_words(markdown)
    missing = collections.Counter(w.lower() for w in sw) - collections.Counter(w.lower() for w in ow)
    extra = collections.Counter(w.lower() for w in ow) - collections.Counter(w.lower() for w in sw)
    unescaped = re.sub(r"\\(.)", r"\1", markdown.replace("<br>", " "))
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
        r = compare(Path(src), Path(out).read_text(encoding="utf-8"))
        ok = not r["missing"] and not r["numbers_changed"]
        bad += not ok
        print(f"{'OK ' if ok else 'BAD'} {Path(src).name:16} words={r['source_words']:<4} in-order={r['order']:.0%} "
              f"missing={r['missing'] or '-'} numbers_changed={r['numbers_changed'] or '-'} added={r['extra'] or '-'}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
