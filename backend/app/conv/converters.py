"""markitdown converters with structure-preserving fixes, registered ahead of the built-in ones."""

from __future__ import annotations

import csv
import dataclasses
import io
import re
import zipfile
from typing import Any, BinaryIO

from lxml import etree
from markitdown import DocumentConverter, DocumentConverterResult, MarkItDown, StreamInfo
from markitdown.converters import DocxConverter, HtmlConverter, PdfConverter, PptxConverter

from .html_md import patch_markitdown, prune_page
from .markdown import HSPAN, NUM_TOKEN, cell_text, decode_num_token, escape_heading, escape_inline, placeholder, render_table
from .numfmt import format_cell
from .ooxml import apply_tokens, chart_to_markdown, prepare_docx, xlsx_drawings
from .pdf import pdf_to_markdown
from .pptx_md import pptx_to_markdown


def _ext(stream_info: StreamInfo) -> str:
    return (stream_info.extension or "").lower()


# ------------------------------------------------------------------ DOCX

class MdxDocxConverter(DocxConverter):
    """Adds heading styles/inference, chart tables and object placeholders before mammoth runs."""

    def convert(self, file_stream: BinaryIO, stream_info: StreamInfo, **kwargs: Any) -> DocumentConverterResult:
        prepared, style_map, tokens = prepare_docx(file_stream.read())
        caller = kwargs.pop("style_map", None)
        kwargs["style_map"] = "\n".join(x for x in [caller, *style_map] if x)
        result = super().convert(io.BytesIO(prepared), stream_info, **kwargs)
        md = apply_tokens(result.markdown, tokens)
        # a list number outside a list item (rare) still keeps its label as text
        result.markdown = NUM_TOKEN.sub(lambda m: decode_num_token(m.group(1)) + " ", md)
        return result


# ------------------------------------------------------------------ spreadsheets

def _cell_display(cell: Any, epoch1904: bool = False) -> str:
    """The text Excel shows for a cell, in its number format, with the stored value in brackets
    when the format hides some of its digits (see numfmt)."""
    return format_cell(cell.value, cell.number_format, epoch1904)


# a formula cell with no saved result: <f>..</f> (or a shared <f .../>) then nothing or an empty <v>
_NO_RESULT = re.compile(rb"<(?:\w+:)?f\b[^>]*?(?:/>|>[^<]*</(?:\w+:)?f>)\s*(?:<(?:\w+:)?v\s*/>|<(?:\w+:)?v>\s*</(?:\w+:)?v>)?\s*</(?:\w+:)?c>")


def _has_formulas_without_results(data: bytes) -> bool:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            return any(
                _NO_RESULT.search(z.read(n)) for n in z.namelist() if n.startswith("xl/worksheets/") and n.endswith(".xml")
            )
    except (zipfile.BadZipFile, KeyError):
        return False


def _formula_text(value: Any) -> str | None:
    """The formula as written (=C2+D2), from a cell loaded with data_only=False."""
    text = getattr(value, "text", value)  # ArrayFormula / DataTableFormula keep it in .text
    if isinstance(text, str) and text.startswith("="):
        return text
    return None


def _sheet_markdown(grid: list[list], merges: list[tuple[int, int, int, int]]) -> str:
    for r0, c0, r1, c1 in merges:  # value sits top-left and is written once
        for r in range(r0, r1 + 1):
            while len(grid) <= r:
                grid.append([])
            while len(grid[r]) <= c1:
                grid[r].append("")
            for c in range(c0, c1 + 1):
                if (r, c) != (r0, c0):
                    grid[r][c] = HSPAN
    while grid and all(not c or c is HSPAN for c in grid[0]):
        grid.pop(0)
    return render_table(grid)


class MdxXlsxConverter(DocumentConverter):
    def accepts(self, file_stream: BinaryIO, stream_info: StreamInfo, **kwargs: Any) -> bool:
        return _ext(stream_info) in (".xlsx", ".xlsm")

    def convert(self, file_stream: BinaryIO, stream_info: StreamInfo, **kwargs: Any) -> DocumentConverterResult:
        import openpyxl
        from openpyxl.utils.datetime import CALENDAR_MAC_1904

        data = file_stream.read()
        wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=False)
        # A formula without a saved result (the file was never recalculated) shows its text, not a
        # blank cell. data_only hides formulas, so they are loaded a second time, only when needed.
        formulas = openpyxl.load_workbook(io.BytesIO(data), data_only=False) if _has_formulas_without_results(data) else None
        epoch1904 = wb.epoch == CALENDAR_MAC_1904
        drawings = xlsx_drawings(data)
        parts = []
        for ws in wb.worksheets:
            fws = formulas[ws.title] if formulas is not None and ws.title in formulas.sheetnames else None

            def show(c):
                # (a saved empty-string result, t="str" with an empty value, stays blank)
                if c.value is None and fws is not None and getattr(c, "row", None) and c.data_type not in ("s", "str", "inlineStr"):
                    f = _formula_text(fws.cell(row=c.row, column=c.column).value)
                    if f:
                        return f
                return _cell_display(c, epoch1904)

            grid = [[cell_text(escape_inline(show(c))) for c in row] for row in ws.iter_rows()]
            merges = [(m.min_row - 1, m.min_col - 1, m.max_row - 1, m.max_col - 1) for m in ws.merged_cells.ranges]
            table = _sheet_markdown(grid, merges)
            extras = drawings.get(ws.title, [])
            body = "\n\n".join(x for x in [table or ("" if extras else "*(empty sheet)*"), *extras] if x)
            parts.append(body if len(wb.worksheets) == 1 else f"## {escape_heading(ws.title)}\n\n{body}")
        return DocumentConverterResult(markdown="\n\n".join(parts))


def _xls_format(book: Any, cell: Any) -> str:
    try:
        return book.format_map[book.xf_list[cell.xf_index].format_key].format_str
    except (IndexError, KeyError, AttributeError, TypeError):
        return "General"


class MdxXlsConverter(DocumentConverter):
    def accepts(self, file_stream: BinaryIO, stream_info: StreamInfo, **kwargs: Any) -> bool:
        return _ext(stream_info) == ".xls"

    def convert(self, file_stream: BinaryIO, stream_info: StreamInfo, **kwargs: Any) -> DocumentConverterResult:
        import xlrd

        book = xlrd.open_workbook(file_contents=file_stream.read(), formatting_info=True)
        parts = []
        for sh in book.sheets():
            grid = []
            for r in range(sh.nrows):
                row = []
                for c in range(sh.ncols):
                    cell = sh.cell(r, c)
                    v = cell.value
                    if cell.ctype in (xlrd.XL_CELL_DATE, xlrd.XL_CELL_NUMBER):
                        v = format_cell(float(v), _xls_format(book, cell), book.datemode == 1)
                    elif cell.ctype == xlrd.XL_CELL_BOOLEAN:
                        v = "TRUE" if v else "FALSE"
                    elif cell.ctype in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK, xlrd.XL_CELL_ERROR):
                        v = ""
                    row.append(cell_text(escape_inline(str(v))))
                grid.append(row)
            merges = [(r0, c0, r1 - 1, c1 - 1) for r0, r1, c0, c1 in sh.merged_cells]
            body = _sheet_markdown(grid, merges) or "*(empty sheet)*"
            parts.append(body if book.nsheets == 1 else f"## {escape_heading(sh.name)}\n\n{body}")
        return DocumentConverterResult(markdown="\n\n".join(parts))


class MdxCsvConverter(DocumentConverter):
    def accepts(self, file_stream: BinaryIO, stream_info: StreamInfo, **kwargs: Any) -> bool:
        return _ext(stream_info) in (".csv", ".tsv")

    def convert(self, file_stream: BinaryIO, stream_info: StreamInfo, **kwargs: Any) -> DocumentConverterResult:
        raw = file_stream.read()
        text = raw.decode(stream_info.charset or "utf-8", errors="replace").lstrip("\ufeff")
        delim = "\t" if _ext(stream_info) == ".tsv" else ","
        rows = [[cell_text(escape_inline(c)) for c in row] for row in csv.reader(io.StringIO(text), delimiter=delim)]
        return DocumentConverterResult(markdown=render_table(rows))


# ------------------------------------------------------------------ HTML pages

class MdxHtmlConverter(HtmlConverter):
    """HTML files and web pages: hidden text, skip links and the page's navigation, header and
    banners are removed first (prune_page; the page's <style> rules are read before markitdown
    drops them). DOCX and the other formats that go through HTML are not affected."""

    def convert(self, file_stream: BinaryIO, stream_info: StreamInfo, **kwargs: Any) -> DocumentConverterResult:
        from bs4 import BeautifulSoup

        soup = BeautifulSoup(file_stream, "html.parser", from_encoding=stream_info.charset or "utf-8")
        body = soup.find("body")
        if body is not None:
            prune_page(body, [st.get_text() for st in soup("style")])
        data = io.BytesIO(str(soup).encode("utf-8"))
        return super().convert(data, stream_info.copy_and_update(charset="utf-8"), **kwargs)


# ------------------------------------------------------------------ PPTX

class MdxPptxConverter(PptxConverter):
    """Slides in visual reading order, with titles, lists, formatting and every text kept."""

    def convert(self, file_stream: BinaryIO, stream_info: StreamInfo, **kwargs: Any) -> DocumentConverterResult:
        data = file_stream.read()
        try:
            return DocumentConverterResult(markdown=pptx_to_markdown(io.BytesIO(data)))
        except Exception:  # an unexpected file layout: markitdown's own reading is better than none
            return super().convert(io.BytesIO(data), stream_info, **kwargs)


# ------------------------------------------------------------------ PDF

class MdxPdfConverter(PdfConverter):
    def convert(self, file_stream: BinaryIO, stream_info: StreamInfo, **kwargs: Any) -> DocumentConverterResult:
        data = file_stream.read()
        try:
            md = pdf_to_markdown(io.BytesIO(data))
        except Exception:
            md = ""
        if md.replace("[Image not converted]", "").strip():
            return DocumentConverterResult(markdown=md)
        return super().convert(io.BytesIO(data), stream_info, **kwargs)  # fallback: markitdown's own


# ------------------------------------------------------------------ factory

class _KeepCodeResult(DocumentConverterResult):
    """markitdown rewrites every result (strips line ends, collapses blank lines), even inside
    code blocks. clean_markdown() does that tidy-up safely, so this result ignores the rewrite."""

    @property  # type: ignore[override]
    def text_content(self) -> str:
        return self.markdown

    @text_content.setter
    def text_content(self, value: str) -> None:
        pass


class _Protected(DocumentConverter):
    def __init__(self, inner: DocumentConverter):
        self._inner = inner

    def accepts(self, file_stream: BinaryIO, stream_info: StreamInfo, **kwargs: Any) -> bool:
        return self._inner.accepts(file_stream, stream_info, **kwargs)

    def convert(self, file_stream: BinaryIO, stream_info: StreamInfo, **kwargs: Any) -> DocumentConverterResult:
        r = self._inner.convert(file_stream, stream_info, **kwargs)
        return _KeepCodeResult(markdown=r.markdown, title=r.title)


def build_markitdown() -> MarkItDown:
    patch_markitdown()
    md = MarkItDown(enable_plugins=False)
    # Registered last at the same priority, so they are tried before the built-in converters.
    for conv in (MdxCsvConverter(), MdxXlsConverter(), MdxXlsxConverter(), MdxPptxConverter(), MdxDocxConverter(), MdxPdfConverter(), MdxHtmlConverter()):
        md.register_converter(conv, priority=0.0)
    md._converters = [  # noqa: SLF001 - see _KeepCodeResult
        dataclasses.replace(reg, converter=_Protected(reg.converter)) for reg in md._converters
    ]
    return md
