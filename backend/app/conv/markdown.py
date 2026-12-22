"""Shared Markdown helpers (mirrors extension/src/lib/markdown.js and cleanup.js).

- minimal escaping: only characters that would otherwise change how the text renders
- one table renderer (one line per row, one divider, consistent column count)
- placeholders for images/charts that cannot be converted
- tidy-up of whitespace that never touches code blocks
"""

from __future__ import annotations

import re

LS = "\ue000"  # "escape the next character" (line-start constructs found while walking a DOM)

_ASCII_PUNCT = re.compile(r"[!-/:-@\[-`{-~]")
_ENTITY = re.compile(r"&(#\d+|#x[0-9a-f]+|[a-z][a-z0-9]*);", re.I)


def _is_space(c: str | None) -> bool:
    return c is not None and c.isspace()


def _is_word(c: str | None) -> bool:
    return c is not None and c.isalnum()


def escape_inline(text: str) -> str:
    """Escapes inline Markdown syntax only where it would take effect.

    `5 * 3`, `file_name_v2`, `[ref]`, `-4.5`, `100%` stay as they are; `*word*`, `__init__`,
    `[a](b)`, `<tag>` and `&copy;` are escaped. A character after LS is always escaped.
    """
    out: list[str] = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c == LS:
            if i + 1 < n:
                out.append("\\" + text[i + 1])
            i += 2
            continue
        prev = text[i - 1] if i > 0 else None
        nxt = text[i + 1] if i + 1 < n else None
        if c == "\\":
            out.append("\\\\" if nxt is not None and (_ASCII_PUNCT.match(nxt) or nxt == LS) else "\\")
        elif c == "`":
            out.append("\\`")
        elif c in "*~":
            out.append(c if _is_space(prev) and _is_space(nxt) else "\\" + c)
        elif c == "_":
            ok = (_is_word(prev) and _is_word(nxt)) or (_is_space(prev) and _is_space(nxt))
            out.append("_" if ok else "\\_")
        elif c == "]":
            out.append("\\]" if nxt == "(" else "]")
        elif c == "<":
            out.append("\\<" if nxt is not None and re.match(r"[A-Za-z/!?]", nxt) else "<")
        elif c == "&":
            out.append("\\&" if _ENTITY.match(text, i, min(n, i + 40)) else "&")
        else:
            out.append(c)
        i += 1
    return "".join(out)


def line_start_escape_index(line: str) -> int:
    """Index of the character to escape so the line is not read as block syntax, or -1."""
    lead = len(line) - len(line.lstrip(" \t"))
    rest = line[lead:]
    if (
        re.match(r"#{1,6}(\s|$)", rest)
        or re.match(r"[-+*](\s|$)", rest)
        or rest.startswith(">")
        or re.match(r"(=+|-{2,}|_{3,}|\*{3,})\s*$", rest)
        or rest.startswith(("~~~", "```"))
        or re.match(r"\[[^\]]*\]:", rest)
    ):
        return lead
    m = re.match(r"(\d{1,9})[.)](\s|$)", rest)
    return lead + len(m.group(1)) if m else -1


def mark_line_start(line: str) -> str:
    i = line_start_escape_index(line)
    return line if i < 0 else line[:i] + LS + line[i:]


def escape_text(text: str) -> str:
    """Escapes plain text whose lines each start a Markdown line."""
    return escape_inline("\n".join(mark_line_start(x) for x in text.split("\n")))


def escape_heading(text: str) -> str:
    return re.sub(r"(\s)(#+)$", lambda m: m.group(1) + "\\" + m.group(2), escape_inline(text))


# ------------------------------------------------------------------ placeholders

_GENERIC_ALT = re.compile(
    r"^(?:image|img|picture|pic|photo|photograph|graphic|figure|fig|chart|logo|icon|untitled|screenshot|"
    r"screen ?shot|bild|grafik|imagen|object|shape|drawing|diagram|content placeholder|placeholder)?[\s_\-.#]*\d*$",
    re.I,
)
_FILE_ALT = re.compile(r"^\S+\.(png|jpe?g|gif|bmp|svg|webp|tiff?|emf|wmf|heic|ico)$", re.I)


def meaningful_alt(alt: str | None) -> str:
    a = re.sub(r"\s+", " ", alt or "").strip()
    return "" if not a or _GENERIC_ALT.match(a) or _FILE_ALT.match(a) else a


def placeholder(kind: str, label: str | None) -> str:
    """`[Image: alt]` or `[Image not converted]` (kind may be "Chart", "Diagram"...)."""
    a = meaningful_alt(label)
    if not a:
        return f"[{kind} not converted]"
    return f"[{kind}: " + re.sub(r"(?<!\\)[\[\]]", lambda m: "\\" + m.group(0), escape_inline(a)) + "]"


# ------------------------------------------------------------------ tables

HSPAN = object()  # grid position covered by a horizontally merged cell


def cell_text(md: str | None) -> str:
    """Turns a cell's Markdown into one line: line breaks become <br>, pipes are escaped."""
    s = (md or "").replace("\u00a0", " ").strip()
    s = re.sub(r"(?:(?<!\\)\\|[ \t]{2,})?[ \t]*\n\s*", "<br>", s)
    s = re.sub(r"(?<!\\)\|", r"\\|", s)
    return re.sub(r"[ \t]{2,}", " ", s)


def unwrap_strong(s: str) -> str:
    """`**text**` -> `text` when the whole string is one bold span (headings, header cells)."""
    m = re.match(r"^\*\*([^*](?:[\s\S]*?[^*\\])?)\*\*$", s)
    return m.group(1) if m and "**" not in m.group(1) else s


def render_table(grid: list[list], header_rows: int = 1) -> str:
    """Renders single-line cell strings as a GFM table (see markdown.js renderTable)."""
    width = max((len(r) for r in grid), default=0)
    if not width:
        return ""

    def resolve(row: list, in_header: bool) -> list[str]:
        out: list[str] = []
        for i in range(width):
            v = row[i] if i < len(row) else None
            if v is HSPAN:
                out.append(out[i - 1] if in_header and i > 0 else "")
            else:
                out.append((v or "").strip())
        return out

    head = [r for r in (resolve(r, True) for r in grid[:header_rows]) if any(r)]
    body = [r for r in (resolve(r, False) for r in grid[header_rows:]) if any(r)]
    if not head:
        if not body:
            return ""
        head = [body.pop(0)]
    keep = [i for i in range(width) if any(r[i] for r in head) or any(r[i] for r in body)]
    head = [[r[i] for i in keep] for r in head]
    body = [[r[i] for i in keep] for r in body]
    header = []
    for j in range(len(keep)):
        parts: list[str] = []
        for r in head:
            v = unwrap_strong(r[j])
            if v and (not parts or parts[-1] != v):
                parts.append(v)
        header.append(" / ".join(parts))

    def line(cells: list[str]) -> str:
        # Compact rows (`|a|b|`): renders the same as `| a | b |` and costs fewer tokens.
        return "|" + "|".join(cells) + "|"

    return "\n".join([line(header), "|" + "|".join("---" for _ in header) + "|", *map(line, body)])


# ------------------------------------------------------------------ tidy-up / final cleanup

_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")


def _collapse_spaces(s: str) -> str:
    if "`" not in s:
        return re.sub(r"[ \t]{2,}", " ", s)
    parts = re.split(r"(`+[^`]*?`+)", s)
    return "".join(p if i % 2 else re.sub(r"[ \t]{2,}", " ", p) for i, p in enumerate(parts))


def tidy_markdown(md: str) -> str:
    """Removes whitespace that does not change rendering; fenced and indented code is untouched."""
    lines = (md or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out: list[str] = []
    fence: str | None = None
    indented = False
    for i, line in enumerate(lines):
        if fence:
            out.append(line)
            if re.match(rf"^ {{0,3}}{re.escape(fence[0])}{{{len(fence)},}}\s*$", line):
                fence = None
            continue
        f = _FENCE.match(line)
        if f:
            fence = f.group(1)
            indented = False
            out.append(line.rstrip())
            continue
        # Indented code block (4+ spaces after a blank line or more indented code): keep verbatim.
        if re.match(r"^( {4}|\t)", line) and line.strip() and (not out or out[-1] == "" or indented):
            indented = True
            out.append(line)
            continue
        indented = False
        line = line.replace("\u200b", "").replace("\ufeff", "").replace("\u00a0", " ")
        nxt = lines[i + 1] if i + 1 < len(lines) else ""
        hard_break = bool(re.search(r" {2,}$", line)) and nxt.strip() != "" and not re.match(r"^\s*(\||#)", line)
        lead = line[: len(line) - len(line.lstrip(" \t"))]
        body = _collapse_spaces(line[len(lead):]).rstrip()
        if hard_break and body:
            body += "\\"
        line = lead + body if body else ""
        if not line and (not out or out[-1] == ""):
            continue
        out.append(line)
    while out and out[-1] == "":
        out.pop()
    return "\n".join(out) + "\n"


_DATA_URI_IMG = re.compile(r"!\[([^\]]*)\]\(data:[^)]*\)")
_IMG = re.compile(r"!\[((?:\\.|[^\]\\])*)\]\([^)]*\)")
_LINK = re.compile(r"(?<!!)\[((?:\\.|[^\]\\])+)\]\([^)]*\)")


def _outside_code(md: str, fn) -> str:
    out: list[str] = []
    buf: list[str] = []
    fence: str | None = None

    def flush():
        if buf:
            out.append(fn("\n".join(buf)))
            buf.clear()

    for line in md.split("\n"):
        if fence:
            out.append(line)
            if re.match(rf"^ {{0,3}}{re.escape(fence[0])}{{{len(fence)},}}\s*$", line):
                fence = None
            continue
        f = _FENCE.match(line)
        if f:
            flush()
            fence = f.group(1)
            out.append(line)
            continue
        buf.append(line)
    flush()
    return "\n".join(out)


def clean_markdown(text: str, strip_images: bool = False, strip_links: bool = False) -> str:
    t = (text or "").replace("\r\n", "\n").replace("\r", "\n")

    def fix(s: str) -> str:
        s = _DATA_URI_IMG.sub(lambda m: placeholder("Image", m.group(1)), s)  # never keep base64
        if strip_images:
            s = _IMG.sub(lambda m: placeholder("Image", re.sub(r"\\(.)", r"\1", m.group(1))), s)
        if strip_links:
            s = _LINK.sub(r"\1", s)
        return s

    return tidy_markdown(_outside_code(t, fix))
