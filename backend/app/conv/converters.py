"""markitdown converters with structure-preserving fixes, registered ahead of the built-in ones."""

from __future__ import annotations

import csv
import dataclasses
import datetime as dt
import io
import re
from typing import Any, BinaryIO

from lxml import etree
from markitdown import DocumentConverter, DocumentConverterResult, MarkItDown, StreamInfo
from markitdown.converters import DocxConverter, HtmlConverter, PdfConverter, PptxConverter

from .html_md import patch_markitdown, prune_page
from .markdown import HSPAN, NUM_TOKEN, cell_text, decode_num_token, escape_heading, escape_inline, placeholder, render_table
from .ooxml import apply_tokens, chart_to_markdown, prepare_docx, xlsx_drawings
from .pdf import pdf_to_markdown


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

def _format_number(v: float, fmt: str) -> str:
    """Display text for common Excel number formats (General, 0.00, #,##0, 0%, currency)."""
    fmt = (fmt or "General").split(";")[0]
    plain = re.sub(r'"[^"]*"|\\.|\[[^\]]*\]|_.|\*.', "", fmt)
    m = re.search(r"0\.(0+)", plain)
    decimals = len(m.group(1)) if m else 0
    if "%" in plain:
        return f"{v * 100:.{decimals}f}%"
    if plain.strip().lower() == "general" or not re.search(r"[0#]", plain):
        if isinstance(v, float) and v.is_integer():
            return str(int(v))
        return repr(v) if isinstance(v, float) else str(v)
    text = f"{v:,.{decimals}f}" if "," in plain else f"{v:.{decimals}f}"
    prefix = re.match(r"^[^0#.,]*", plain).group(0).strip()
    return f"{prefix}{text}" if prefix and not prefix.isalpha() else text


def _cell_display(cell: Any) -> str:
    v = cell.value
    if v is None:
        return ""
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, dt.datetime):
        return v.date().isoformat() if v.time() == dt.time() else v.isoformat(sep=" ")
    if isinstance(v, (dt.date, dt.time)):
        return v.isoformat()
    if isinstance(v, (int, float)):
        return _format_number(v, cell.number_format)
    return str(v)


def _sheet_markdown(grid: list[list], merges: list[tuple[int, int, int, int]]) -> str:
    for r0, c0, r1, c1 in merges:  # value sits top-left; vertical merges repeat it
        origin = grid[r0][c0] if r0 < len(grid) and c0 < len(grid[r0]) else ""
        for r in range(r0, r1 + 1):
            while len(grid) <= r:
                grid.append([])
            while len(grid[r]) <= c1:
                grid[r].append("")
            for c in range(c0, c1 + 1):
                if (r, c) != (r0, c0):
                    grid[r][c] = origin if c == c0 else HSPAN
    while grid and all(not c or c is HSPAN for c in grid[0]):
        grid.pop(0)
    return render_table(grid)


class MdxXlsxConverter(DocumentConverter):
    def accepts(self, file_stream: BinaryIO, stream_info: StreamInfo, **kwargs: Any) -> bool:
        return _ext(stream_info) in (".xlsx", ".xlsm")

    def convert(self, file_stream: BinaryIO, stream_info: StreamInfo, **kwargs: Any) -> DocumentConverterResult:
        import openpyxl

        data = file_stream.read()
        wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=False)
        drawings = xlsx_drawings(data)
        parts = []
        for ws in wb.worksheets:
            grid = [[cell_text(escape_inline(_cell_display(c))) for c in row] for row in ws.iter_rows()]
            merges = [(m.min_row - 1, m.min_col - 1, m.max_row - 1, m.max_col - 1) for m in ws.merged_cells.ranges]
            table = _sheet_markdown(grid, merges)
            extras = drawings.get(ws.title, [])
            body = "\n\n".join(x for x in [table or ("" if extras else "*(empty sheet)*"), *extras] if x)
            parts.append(body if len(wb.worksheets) == 1 else f"## {escape_heading(ws.title)}\n\n{body}")
        return DocumentConverterResult(markdown="\n\n".join(parts))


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
                    if cell.ctype == xlrd.XL_CELL_DATE:
                        v = xlrd.xldate.xldate_as_datetime(v, book.datemode)
                        v = v.date().isoformat() if v.time() == dt.time() else v.isoformat(sep=" ")
                    elif cell.ctype == xlrd.XL_CELL_NUMBER:
                        v = str(int(v)) if float(v).is_integer() else repr(v)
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
    def _convert_table_to_markdown(self, table: Any, **kwargs: Any) -> str:
        nrows, ncols = len(table.rows), len(table.columns)
        grid: list[list] = [[None] * ncols for _ in range(nrows)]
        for r in range(nrows):
            for c in range(ncols):
                cell = table.cell(r, c)
                if cell.is_merge_origin:  # vertical merges repeat the text, horizontal ones span
                    text = cell_text(escape_inline(cell.text.replace("\v", "\n")))
                    for dr in range(cell.span_height):
                        for dc in range(cell.span_width):
                            if r + dr < nrows and c + dc < ncols:
                                grid[r + dr][c + dc] = text if dc == 0 else HSPAN
                elif not cell.is_spanned:
                    grid[r][c] = cell_text(escape_inline(cell.text.replace("\v", "\n")))
        grid = [[x if x is not None else "" for x in row] for row in grid]
        return render_table(grid) + "\n"

    def _convert_picture_to_markdown(self, shape: Any, **kwargs: Any) -> str:
        alt = ""
        try:
            alt = shape._element._nvXxPr.cNvPr.attrib.get("descr", "") or ""
        except Exception:
            pass
        return "\n" + placeholder("Image", alt) + "\n"

    def _convert_chart_to_markdown(self, chart: Any) -> str:
        try:
            return "\n" + chart_to_markdown(etree.tostring(chart._chartSpace)) + "\n"
        except Exception:
            return "\n" + placeholder("Chart", "") + "\n"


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
