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
    NUM_TOKEN,
    cell_text,
    decode_num_token,
    is_list_marker,
    escape_inline,
    line_start_escape_index,
    meaningful_alt,
    placeholder,
    render_table,
    strip_strong,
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
        # E = mc<sup>2</sup>, H<sub>2</sub>O: without the tags "mc2" would change the meaning
        options.setdefault("sup_symbol", "<sup>")
        options.setdefault("sub_symbol", "<sub>")
        super().__init__(**options)

    # ---------------------------------------------------------------- text & escaping
    def convert_soup(self, soup: Any) -> str:
        _mark_line_starts(soup)
        return super().convert_soup(soup).replace(LS, "")

    def escape(self, text: str, parent_tags: Any = None) -> str:  # type: ignore[override]
        return escape_inline(text) if text else ""

    # ---------------------------------------------------------------- headings
    def convert_a(self, el: Any, text: str, *args: Any, **kwargs: Any) -> str:  # type: ignore[override]
        """A link title that only repeats the link text is dropped (see linkReplacement in html.js)."""
        title = el.get("title")
        if title:
            def norm(t: str) -> str:
                return re.sub(r"\s+", " ", re.sub(r"[*_`]", "", re.sub(r"\\(.)", r"\1", t))).strip().lower()

            if norm(title) == norm(text or ""):
                del el.attrs["title"]
        return super().convert_a(el, text, *args, **kwargs)

    def convert_li(self, el: Any, text: str, parent_tags: Any) -> str:  # type: ignore[override]
        """Word list numbers (see ooxml.py): the real label replaces the position-based one."""
        stripped = (text or "").strip()
        m = NUM_TOKEN.match(stripped)
        if not m:
            return super().convert_li(el, text, parent_tags)
        label = decode_num_token(m.group(1))
        rest = stripped[m.end():].lstrip(" \t")
        if is_list_marker(label):
            bullet = label + " "
        else:
            bullet = self.options["bullets"][0] + " "
            rest = f"{label} {rest}"
        indent = " " * len(bullet)
        lines = rest.split("\n")
        return bullet + lines[0] + "".join("\n" + (indent + ln if ln.strip() else "") for ln in lines[1:]) + "\n"

    def convert_hN(self, n: int, el: Any, text: str, parent_tags: Any) -> str:  # noqa: N802
        if "_inline" in parent_tags:
            return text
        text = strip_strong(re.sub(r"\s+", " ", re.sub(r"\\?\n+", " ", text)).strip())  # headings render bold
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
                        row[col + dc] = value if dr == 0 and dc == 0 else HSPAN  # merged text written once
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


# ------------------------------------------------------------------ page clutter and hidden text

_HIDDEN_STYLE = re.compile(r"(?:^|;)\s*(?:display\s*:\s*none|visibility\s*:\s*hidden)\s*(?:!\s*important\s*)?(?=;|$)", re.I)
_DISPLAY = re.compile(r"(?:^|;)\s*display\s*:\s*([a-z-]+)", re.I)
_SIMPLE_SEL = re.compile(r"^([a-z][a-z0-9-]*)?([.#])([A-Za-z_][\w-]*)$")
_TOKEN = re.compile(r"[.#][A-Za-z_][\w-]*")
_SKIP_LINK = re.compile(r"^\s*skip\b", re.I)
_CLUTTER = re.compile(r"(?:^|[-_])(?:cookies?|consent|gdpr|advert|advertisement|ads?|promo|sponsor(?:ed)?)(?:[-_]|$)", re.I)


def _css_rules(css: str, top: bool = True):
    """(selector, declarations, top level) of every rule; at-rule blocks (@media) are nested."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    i, n = 0, len(css)
    while i < n:
        j = css.find("{", i)
        if j < 0:
            return
        sel = css[i:j].rsplit(";", 1)[-1].strip()  # after "@import ...;" statements
        depth, k = 1, j + 1
        while k < n and depth:
            depth += {"{": 1, "}": -1}.get(css[k], 0)
            k += 1
        body = css[j + 1 : k - 1]
        if sel.startswith("@"):
            yield from _css_rules(body, False)
        else:
            yield sel, body, top
        i = k


def hidden_selectors(css_texts: list[str]) -> set[tuple[str, str, str]]:
    """(tag or "", "." or "#", name) that the page's own CSS hides with a simple top-level rule
    (.menu { display: none }) and no rule anywhere shows again (@media ... { .menu { display: block } })."""
    hidden, shown = set(), set()
    for css in css_texts:
        for sel, body, top in _css_rules(css):
            m = _DISPLAY.findall(body)
            if not m:
                continue
            if m[-1].lower() == "none":
                if top:
                    for part in sel.split(","):
                        sm = _SIMPLE_SEL.match(part.strip())
                        if sm:
                            hidden.add(((sm.group(1) or "").lower(), sm.group(2), sm.group(3)))
            else:
                shown |= set(_TOKEN.findall(sel))
    return {h for h in hidden if h[1] + h[2] not in shown}


def _is_hidden(el: Tag, rules: set) -> bool:
    if el.has_attr("hidden") and str(el.get("hidden")).lower() != "until-found":
        return True
    if _HIDDEN_STYLE.search(el.get("style") or ""):
        return True
    if rules:
        tag = el.name.lower()
        names = [(".", c) for c in el.get("class") or []] + ([("#", el["id"])] if el.get("id") else [])
        for kind, name in names:
            if (tag, kind, name) in rules or ("", kind, name) in rules:
                return True
    return False


def _text_len(el: Any) -> int:
    return len(re.sub(r"\s+", "", el.get_text() if isinstance(el, Tag) else str(el)))


def _under(el: Tag, ids: set) -> bool:
    """el or one of its ancestors is in ids (element identities)."""
    return id(el) in ids or any(id(p) in ids for p in el.parents)


HIDDEN_MARK = "(hidden on the page)"
_FIRST_INSIDE = {"table": ("td", "th"), "thead": ("td", "th"), "tbody": ("td", "th"), "tfoot": ("td", "th"),
                 "tr": ("td", "th"), "ul": ("li",), "ol": ("li",), "menu": ("li",), "dl": ("dt", "dd")}


# elements the mark goes in front of (no text of their own, or text that must stay as is)
_BEFORE = {"img", "br", "hr", "input", "pre", "code", "svg", "canvas", "video", "audio", "picture", "iframe",
           "object", "embed", "select", "textarea", "math"}
# blocks the mark goes into (so it starts their first line) rather than in front of
_INTO = {"p", "div", "section", "article", "aside", "main", "header", "footer", "blockquote", "figure",
         "figcaption", "details", "summary", "h1", "h2", "h3", "h4", "h5", "h6", "li", "dt", "dd", "td", "th",
         "span", "a", "strong", "b", "em", "i", "label", "center", "font", "small"}


def _mark_hidden(el: Tag) -> None:
    """Puts HIDDEN_MARK at the start of the first line of a hidden block that holds text or an image."""
    if not el.get_text().strip() and el.name != "img" and not el.find("img"):
        return  # nothing a reader could lose
    if el.name in _BEFORE:
        el.insert_before(NavigableString(" " + HIDDEN_MARK + " "))
        return
    target = el
    while True:
        if target.name in _FIRST_INSIDE:
            cell = target.find(_FIRST_INSIDE[target.name])
            if cell is None:
                target.insert_before(NavigableString(" " + HIDDEN_MARK + " "))
                return
            target = cell
            continue
        first = next((c for c in target.children
                      if isinstance(c, Tag) or (isinstance(c, NavigableString) and str(c).strip())), None)
        if isinstance(first, Tag) and (first.name in _INTO or first.name in _FIRST_INSIDE) \
                and (first.get_text().strip() or first.find("img")):
            target = first
            continue
        target.insert(0, NavigableString(HIDDEN_MARK + " "))
        return


def prune_page(body: Tag, css_texts: list[str]) -> Tag:
    """Removes skip links and, when the page marks its content with <main> or <article>, the
    page's navigation, header and cookie or ad banners around it (unless that would leave
    little text). Hidden elements (hidden attribute, display:none, visibility:hidden, also by a
    simple rule in the page's own CSS) are kept, marked HIDDEN_MARK once per hidden block, so
    nothing in the file is lost. Mirrors prunePage in html.js."""
    rules = hidden_selectors(css_texts)
    drop: list[Tag] = []
    dropped: set[int] = set()

    def mark(el: Tag) -> None:
        if not _under(el, dropped):
            drop.append(el)
            dropped.add(id(el))

    for el in body.find_all("a"):
        if (el.get("href") or "").startswith("#") and _SKIP_LINK.match(el.get_text()):
            mark(el)
    mains = body.find_all(lambda t: t.name in ("main", "article") or (t.get("role") or "").lower() == "main")
    if any(len(el.get_text().split()) >= 20 for el in mains):
        content = {id(m) for m in mains}
        around = {id(p) for m in mains for p in m.parents}
        for el in body.find_all(True):
            if id(el) in around or _under(el, content):
                continue  # the content, inside it, or around it
            role = (el.get("role") or "").lower()
            tokens = list(el.get("class") or []) + ([el["id"]] if el.get("id") else [])
            if el.name in ("nav", "header") or role in ("navigation", "banner") or any(_CLUTTER.search(t) for t in tokens):
                mark(el)
    total = _text_len(body)
    removed = sum(_text_len(el) for el in drop)
    if not (total and total - removed < 0.25 * total):  # else most of the page would go: keep it
        for el in drop:
            el.decompose()
    hidden: set[int] = set()
    blocks = []
    for el in body.find_all(True):
        if _is_hidden(el, rules) and not _under(el, hidden):
            hidden.add(id(el))
            blocks.append(el)
    for el in blocks:
        _mark_hidden(el)
    return body


def html_to_markdown(html: str) -> str:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    for s in soup(["script", "style"]):
        s.extract()
    body = soup.find("body") or soup
    return MdxMarkdownify().convert_soup(body)
