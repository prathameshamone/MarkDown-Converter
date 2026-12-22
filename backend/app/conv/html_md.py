"""HTML -> Markdown on the server (mirrors extension/src/lib/html.js).

A subclass of markitdown's markdownify converter with:
- tables rebuilt from a cell grid (colspan/rowspan, multi-line cells, pipes, one header)
- minimal escaping, plus escaping of line-start syntax only where a line really starts
- placeholders for images/graphics instead of dropping them or inlining base64
`patch_markitdown()` makes every markitdown converter that goes through HTML use it
(HTML, DOCX, XLSX/XLS, PPTX tables, EPUB, RSS, Wikipedia...).
"""

from __future__ import annotations

import re
from typing import Any

from bs4 import Comment, NavigableString, Tag
from markitdown.converters._markdownify import _CustomMarkdownify

from .markdown import (
    HSPAN,
    LS,
    cell_text,
    escape_inline,
    line_start_escape_index,
    meaningful_alt,
    placeholder,
    render_table,
    unwrap_strong,
)

_BLOCKS = {
    "address", "article", "aside", "blockquote", "body", "caption", "center", "dd", "details", "dialog", "dir",
    "div", "dl", "dt", "fieldset", "figcaption", "figure", "footer", "form", "h1", "h2", "h3", "h4", "h5", "h6",
    "header", "hgroup", "hr", "li", "main", "menu", "nav", "ol", "p", "pre", "section", "summary", "table",
    "tbody", "td", "tfoot", "th", "thead", "tr", "ul",
}
_LINE_CONTAINERS = {
    "address", "article", "aside", "blockquote", "body", "caption", "center", "dd", "details", "dialog", "div",
    "dt", "fieldset", "figcaption", "figure", "footer", "form", "header", "li", "main", "nav", "p", "section",
    "summary", "[document]", "html",
}
_TRANSPARENT = {
    "span", "font", "u", "ins", "mark", "small", "big", "abbr", "cite", "dfn", "time", "data", "label",
    "bdi", "bdo", "q", "var", "sub", "sup", "wbr", "nobr", "o:p",
}
_SKIP_LINE_START = {"pre", "code", "td", "th", "h1", "h2", "h3", "h4", "h5", "h6"}


def _is_blank_text(n: Any) -> bool:
    return isinstance(n, NavigableString) and (isinstance(n, Comment) or not n.strip())


def _is_line_start(node: NavigableString) -> bool:
    n: Any = node
    while True:
        prev = n.previous_sibling
        while prev is not None and _is_blank_text(prev):
            prev = prev.previous_sibling
        if prev is not None:
            return isinstance(prev, Tag) and (prev.name == "br" or prev.name in _BLOCKS)
        parent = n.parent
        if parent is None or parent.name in _LINE_CONTAINERS:
            return True
        if parent.name not in _TRANSPARENT:
            return False
        n = parent


def _mark_line_starts(root: Tag) -> None:
    for s in list(root.find_all(string=True)):
        if isinstance(s, Comment) or not s.strip():
            continue
        if any(p.name in _SKIP_LINE_START for p in s.parents) or not _is_line_start(s):
            continue
        text = str(s)
        lead = len(text) - len(text.lstrip())
        i = line_start_escape_index(text[lead:])
        if i >= 0:
            s.replace_with(NavigableString(text[: lead + i] + LS + text[lead + i :]))


def _span(el: Tag, attr: str) -> int:
    try:
        n = int(str(el.get(attr, "1")).strip() or "1")
    except ValueError:
        return 1
    return min(n, 1000) if n > 0 else 1


def _own_rows(table: Tag) -> list[Tag]:
    rows: list[Tag] = []
    for child in table.find_all(["tr", "thead", "tbody", "tfoot"], recursive=False):
        if child.name == "tr":
            rows.append(child)
        else:
            rows.extend(child.find_all("tr", recursive=False))
    return rows


class MdxMarkdownify(_CustomMarkdownify):
    def __init__(self, **options: Any):
        options.setdefault("bullets", "-")
        options.setdefault("newline_style", "backslash")
        options.setdefault("escape_misc", False)
        super().__init__(**options)

    # ---------------------------------------------------------------- text & escaping
    def convert_soup(self, soup: Any) -> str:
        _mark_line_starts(soup)
        return super().convert_soup(soup).replace(LS, "")

    def escape(self, text: str, parent_tags: Any = None) -> str:  # type: ignore[override]
        return escape_inline(text) if text else ""

    # ---------------------------------------------------------------- headings
    def convert_hN(self, n: int, el: Any, text: str, parent_tags: Any) -> str:  # noqa: N802
        if "_inline" in parent_tags:
            return text
        text = unwrap_strong(re.sub(r"\s+", " ", re.sub(r"\\?\n+", " ", text)).strip())
        return f"\n\n{'#' * max(1, min(6, n))} {text}\n\n" if text else ""

    def convert_hn(self, n: int, el: Any, text: str, convert_as_inline: bool = False, **kwargs: Any) -> str:
        return self.convert_hN(n, el, text, {"_inline"} if convert_as_inline else set())

    # ---------------------------------------------------------------- images & graphics
    def convert_img(self, el: Any, text: str, parent_tags: Any = None, **kwargs: Any) -> str:  # type: ignore[override]
        alt = el.attrs.get("alt") or ""
        src = el.attrs.get("src") or ""
        data_src = el.attrs.get("data-src") or ""
        if (not src or src.lower().startswith("data:")) and re.match(r"https?:", data_src, re.I):
            src = data_src
        if re.match(r"https?://", src, re.I):
            title = el.attrs.get("title") or ""
            t = ' "%s"' % title.replace('"', r"\"") if title else ""
            a = re.sub(r"([\[\]\\])", r"\\\1", re.sub(r"\s+", " ", alt).strip())
            return "![%s](%s%s)" % (a, re.sub(r"[()\s]", lambda m: "%%%02X" % ord(m.group(0)), src), t)
        return placeholder("Image", alt)  # embedded/data/relative images: never inline base64

    def _graphic(self, el: Any) -> str:
        if el.get("aria-hidden") == "true" or (el.get("role") or "") in ("presentation", "none"):
            return ""
        label = el.get("aria-label") or ""
        if not label:
            t = el.find("title", recursive=False)
            label = t.get_text() if t else ""
        if meaningful_alt(label):
            return f"\n\n{placeholder('Image', label)}\n\n"

        def num(v: Any) -> float:
            try:
                return float(str(v).rstrip("px"))
            except (TypeError, ValueError):
                return 0.0

        big = max(num(el.get("width")), num(el.get("height"))) >= 100
        return f"\n\n{placeholder('Image', '')}\n\n" if el.name == "canvas" or big else ""

    def convert_svg(self, el: Any, text: str, parent_tags: Any = None, **kwargs: Any) -> str:
        return self._graphic(el)

    def convert_canvas(self, el: Any, text: str, parent_tags: Any = None, **kwargs: Any) -> str:
        return self._graphic(el)

    def _drop(self, el: Any, text: str, parent_tags: Any = None, **kwargs: Any) -> str:
        return ""

    convert_noscript = convert_template = convert_button = convert_select = convert_textarea = _drop
    convert_iframe = convert_object = convert_embed = _drop

    # ---------------------------------------------------------------- tables
    def _children_md(self, el: Tag, parent_tags: set) -> str:
        tags = set(parent_tags) | {el.name}
        tags.discard("_inline")
        return "".join(
            self.process_element(c, parent_tags=tags) for c in el.children if not isinstance(c, Comment)
        )

    def convert_table(self, el: Any, text: str, parent_tags: Any = None, **kwargs: Any) -> str:  # type: ignore[override]
        parent_tags = set(parent_tags or ())
        trs = _own_rows(el)
        grid: list[list] = []
        raw_cells: list[str] = []
        for r, tr in enumerate(trs):
            while len(grid) <= r:
                grid.append([])
            col = 0
            for cell in tr.find_all(["td", "th"], recursive=False):
                while col < len(grid[r]) and grid[r][col] is not None:
                    col += 1
                md = self._children_md(cell, parent_tags)
                raw_cells.append(md)
                value = cell_text(md)
                cs = _span(cell, "colspan")
                rs = min(_span(cell, "rowspan"), len(trs) - r)
                for dr in range(rs):
                    while len(grid) <= r + dr:
                        grid.append([])
                    row = grid[r + dr]
                    while len(row) < col + cs:
                        row.append(None)
                    for dc in range(cs):
                        row[col + dc] = value if dc == 0 else HSPAN  # vertical merges repeat the text
                col += cs

        cap = el.find("caption", recursive=False)
        cap_text = cell_text(self._children_md(cap, parent_tags)).replace("<br>", " ") if cap else ""
        width = max((len(r) for r in grid), default=0)
        if width <= 1:  # single-column / layout table: keep its content as ordinary blocks
            blocks = [b.strip() for b in raw_cells if b.strip()]
            return "\n\n" + "\n\n".join(([cap_text] if cap_text else []) + blocks) + "\n\n"

        in_thead = [tr.parent is not None and tr.parent.name == "thead" for tr in trs]
        header_rows = 0
        if in_thead and in_thead[0]:
            while header_rows < len(trs) and in_thead[header_rows]:
                header_rows += 1
        else:
            while header_rows < len(trs) and all(
                c.name == "th" for c in trs[header_rows].find_all(["td", "th"], recursive=False)
            ):
                header_rows += 1
        if header_rows >= len(trs):
            header_rows = 1
        grid = [[c if c is not None else "" for c in row] for row in grid]
        table = render_table(grid, header_rows=header_rows)
        return "\n\n" + (cap_text + "\n\n" if cap_text else "") + table + "\n\n"

    def convert_caption(self, el: Any, text: str, parent_tags: Any = None, **kwargs: Any) -> str:  # type: ignore[override]
        return ""  # emitted by convert_table


_PATCHED = False


def patch_markitdown() -> None:
    """Use MdxMarkdownify wherever markitdown converts HTML."""
    global _PATCHED
    if _PATCHED:
        return
    import importlib

    for mod in ("_html_converter", "_rss_converter", "_wikipedia_converter", "_bing_serp_converter"):
        try:
            m = importlib.import_module(f"markitdown.converters.{mod}")
        except ImportError:
            continue
        if hasattr(m, "_CustomMarkdownify"):
            m._CustomMarkdownify = MdxMarkdownify
    _PATCHED = True


def html_to_markdown(html: str) -> str:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    for s in soup(["script", "style"]):
        s.extract()
    body = soup.find("body") or soup
    return MdxMarkdownify().convert_soup(body)
