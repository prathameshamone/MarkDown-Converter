"""PPTX -> Markdown from the slide XML.

markitdown's converter sorts every shape on a slide by (top, left), reads only the plain text of
each shape and only treats the title placeholder as a heading. This one:

- reads shapes in visual groups: a recursive XY cut keeps a column (its heading, then its content)
  together; groups are read as one unit; shapes inside mc:AlternateContent are not skipped
- finds the slide title in the title placeholder, or else as the one clearly largest short text
  in the top half of the slide; side-by-side column headings become subheadings
- resolves bullets and auto-numbering through the shape, layout, master and presentation styles;
  numbered lists keep their numbers and nesting; "1" / "2" boxes beside text boxes become a list
- keeps bold, italic, strikethrough, sub/superscript, links; monospaced paragraphs become fenced code
- escapes only what would change how plain text renders
- never filters by size: every text run, table cell, SmartArt node, chart and picture is kept
"""

from __future__ import annotations

import collections
import math
import re
from dataclasses import dataclass, field, replace
from typing import Any, BinaryIO, Callable

from lxml import etree

from .markdown import HSPAN, cell_text, escape_inline, is_list_marker, mark_line_start, placeholder, render_table, strip_strong
from .ooxml import _letters, _roman, chart_to_markdown

NS = {
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "mc": "http://schemas.openxmlformats.org/markup-compatibility/2006",
    "c": "http://schemas.openxmlformats.org/drawingml/2006/chart",
    "dgm": "http://schemas.openxmlformats.org/drawingml/2006/diagram",
    "m": "http://schemas.openxmlformats.org/officeDocument/2006/math",
}
EMU_IN = 914400


def _q(tag: str) -> str:
    p, n = tag.split(":")
    return "{%s}%s" % (NS[p], n)


def _local(el: Any) -> str:
    return etree.QName(el).localname if isinstance(el.tag, str) else ""


def _find(el: Any, path: str) -> Any:
    return el.find(path, NS) if el is not None else None


# ------------------------------------------------------------------ text model

@dataclass(frozen=True)
class Fmt:
    b: bool = False
    i: bool = False
    s: bool = False  # strikethrough
    v: int = 0  # +1 superscript, -1 subscript
    code: bool = False
    link: str = ""


PLAIN = Fmt()
_ATTRS = ("link", "b", "i", "s", "v", "code")


@dataclass
class Para:
    segs: list  # [(text, Fmt)]; "\n" is a line break inside the paragraph
    level: int = 0
    bullet: tuple | None = None  # ("char", c) | ("auto", scheme, start)
    size: float = 18.0  # largest run size in pt (autofit applied)
    bold: bool = False  # every run with letters is bold (inherited bold counts)
    mono: bool = False  # every non-space run is monospaced
    align: str = "l"  # l, ctr, r, just, dist

    @property
    def text(self) -> str:
        return "".join(t for t, _ in self.segs)


@dataclass
class Item:
    kind: str  # text, table, picture, chart, diagram, object, group, listitem
    box: tuple  # (x0, y0, x1, y1) in slide EMU
    idx: int
    paras: list = field(default_factory=list)
    md: str = ""
    children: list = field(default_factory=list)
    ph: str = ""  # placeholder type
    marker: str = ""  # listitem: the text of the marker box
    ink: tuple | None = None  # (x0, x1): where left-aligned text actually reaches (estimated)
    text_x: float = 0.0  # listitem: left edge of its text box (sets nesting)

    @property
    def text(self) -> str:
        return "\n".join(p.text for p in self.paras)

    @property
    def nonempty(self) -> list:
        return [p for p in self.paras if p.text.strip()]

    @property
    def size(self) -> float:
        return max((p.size for p in self.nonempty), default=0.0)

    @property
    def h(self) -> float:
        return self.box[3] - self.box[1]

    @property
    def w(self) -> float:
        return self.box[2] - self.box[0]


_MONO = re.compile(r"mono|courier|consol|menlo|monaco|\bcode\b|lucida (console|sans typewriter)|andale|fixedsys|\bterminal\b|ocr[- ]a", re.I)


def _on(v: str | None) -> bool:
    return v is not None and v.lower() in ("1", "true", "on")


class _Styles:
    """Level properties of one text body, nearest first: shape lstStyle, layout and master
    placeholder lstStyles, master text style, presentation default. `own` is how many of the
    chain count as formatting the slide applies (bold/italic/font); the rest only give size,
    inherited boldness for heading detection and bullets."""

    def __init__(self, chain: list, own: int | None = None):
        self.chain = [c for c in chain if c is not None]
        self.own = len(self.chain) if own is None else min(own, len(self.chain))

    def lvl(self, level: int) -> list:
        return [x for x in (_find(c, f"a:lvl{level + 1}pPr") for c in self.chain) if x is not None]

    def own_lvl(self, level: int) -> list:
        return [x for x in (_find(c, f"a:lvl{level + 1}pPr") for c in self.chain[: self.own]) if x is not None]


def _bullet(pprs: list) -> tuple | None:
    for ppr in pprs:
        if ppr is None:
            continue
        for ch in ppr:
            t = _local(ch)
            if t == "buNone":
                return None
            if t == "buAutoNum":
                return ("auto", ch.get("type", "arabicPeriod"), int(ch.get("startAt", "1") or 1))
            if t in ("buChar", "buBlip"):
                return ("char", ch.get("char", "•"))
    return None


def _prop(rpr: Any, defs: list, attr: str) -> str | None:
    for el in (rpr, *defs):
        if el is not None and el.get(attr) is not None:
            return el.get(attr)
    return None


def _typeface(rpr: Any, defs: list) -> str:
    for el in (rpr, *defs):
        f = _find(el, "a:latin")
        if f is not None and f.get("typeface"):
            return f.get("typeface")
    return ""


def _inline_nodes(p: Any):
    """Children of a:p, with mc:AlternateContent resolved (Choice if it has text, else Fallback)."""
    for ch in p:
        if _local(ch) == "AlternateContent":
            choice = _find(ch, "mc:Choice")
            if choice is not None and "".join(choice.itertext()).strip():
                yield from _inline_nodes(choice)
            else:
                fb = _find(ch, "mc:Fallback")
                if fb is not None:
                    yield from _inline_nodes(fb)
        else:
            yield ch


def _paragraph(p: Any, styles: _Styles, link: Callable[[str], str], scale: float = 1.0) -> Para:
    ppr = _find(p, "a:pPr")
    level = int(ppr.get("lvl", "0") or 0) if ppr is not None else 0
    lvl = styles.lvl(level)
    defs = [_find(x, "a:defRPr") for x in lvl]
    own = [_find(x, "a:defRPr") for x in styles.own_lvl(level)]
    segs, sizes = [], []
    bold_all, mono_all, letters, filled = True, True, False, False
    for el in _inline_nodes(p):
        tag = _local(el)
        if tag == "br":
            segs.append(("\n", PLAIN))
            continue
        if tag in ("r", "fld"):
            text = "".join(t.text or "" for t in el.iterfind("a:t", NS))
            rpr = _find(el, "a:rPr")
        elif tag == "m" or el.find(".//m:t", NS) is not None:  # a14:m (equation): its text, in order
            text = "".join(t.text or "" for t in el.iter(_q("m:t")))
            rpr = None
        else:
            continue
        if not text:
            continue
        text = text.replace("\v", "\n").replace("\t", " ")
        sz = _prop(rpr, defs, "sz")
        if text.strip():
            filled = True
            sizes.append((int(sz) / 100 if sz else 18.0) * scale)
            face = _typeface(rpr, defs)
            mono = bool(face) and not face.startswith("+") and bool(_MONO.search(face))
            mono_all &= mono
            if re.search(r"[^\W\d_]", text):
                letters = True
                bold_all &= _on(_prop(rpr, defs, "b"))
        else:
            mono = False
        base = int(_prop(rpr, own, "baseline") or 0)
        strike = _prop(rpr, own, "strike")
        href = ""
        hl = _find(rpr, "a:hlinkClick")
        if hl is not None and hl.get(_q("r:id")):
            href = link(hl.get(_q("r:id")))
        fmt = Fmt(
            b=_on(_prop(rpr, own, "b")),
            i=_on(_prop(rpr, own, "i")),
            s=strike is not None and strike != "noStrike",
            v=(base > 0) - (base < 0),
            code=mono,
            link=href,
        )
        segs.append((text, fmt))
    if not sizes:
        sz = _prop(_find(p, "a:endParaRPr"), defs, "sz")
        sizes = [(int(sz) / 100 if sz else 18.0) * scale]
    return Para(
        segs=segs,
        level=level,
        bullet=_bullet([ppr, *lvl]) if filled else None,
        size=max(sizes),
        bold=letters and bold_all,
        mono=filled and mono_all,
        align=next((x.get("algn") for x in [ppr, *lvl] if x is not None and x.get("algn")), "l"),
    )


# ------------------------------------------------------------------ inline Markdown

def _merge(segs: list) -> list:
    out: list = []
    for t, f in segs:
        if out and out[-1][1] == f:
            out[-1] = (out[-1][0] + t, f)
        else:
            out.append((t, f))
    return out


def _code_span(s: str) -> str:
    n = max((len(x) for x in re.findall(r"`+", s)), default=0) + 1
    pad = " " if s.startswith("`") or s.endswith("`") else ""
    return "`" * n + pad + s + pad + "`" * n


def _delimit(attr: str, value: Any, inner: str, raw: str) -> str:
    m = re.match(r"^(\s*)([\s\S]*?)(\s*)$", inner)
    lead, core, trail = m.groups()
    if not core:
        return inner
    if attr == "code":
        core = _code_span(raw.strip())
    elif attr == "b":
        core = f"**{core}**"
    elif attr == "i":
        core = f"*{core}*"
    elif attr == "s":
        core = f"~~{core}~~"
    elif attr == "v":
        core = f"<sup>{core}</sup>" if value > 0 else f"<sub>{core}</sub>"
    elif attr == "link":
        url = re.sub(r"[\s<>]", lambda x: "%%%02X" % ord(x.group(0)), value)
        depth = 0
        for ch in url:
            depth += (ch == "(") - (ch == ")")
            if depth < 0:
                break
        if depth:  # unbalanced parentheses would end the link early
            url = re.sub(r"[()]", lambda x: "%%%02X" % ord(x.group(0)), url)
        core = "[" + re.sub(r"(?<!\\)([\[\]])", r"\\\1", core) + "](" + url + ")"
    return lead + core + trail


def _inline(segs: list, attrs: tuple = _ATTRS) -> str:
    """Formatted segments to Markdown. At each level the attribute covering the most text wraps
    outermost, so overlapping bold/italic nest instead of breaking each other."""
    active = [a for a in attrs if any(getattr(f, a) for _, f in segs)]
    if not active:
        return escape_inline("".join(t for t, _ in segs))
    attr = max(active, key=lambda a: sum(len(t) for t, f in segs if getattr(f, a)))
    rest = tuple(a for a in active if a != attr)
    out = []
    i = 0
    while i < len(segs):
        val = getattr(segs[i][1], attr)
        j = i
        while j < len(segs) and getattr(segs[j][1], attr) == val:
            j += 1
        grp = segs[i:j]
        raw = "".join(t for t, _ in grp)
        if not val:
            out.append(_inline(grp, rest))
        elif attr == "code":
            out.append(_delimit("code", val, raw, raw))
        else:
            out.append(_delimit(attr, val, _inline(grp, rest), raw))
        i = j
    return "".join(out)


def _lines(segs: list) -> list[list]:
    lines: list[list] = [[]]
    for t, f in segs:
        parts = t.split("\n")
        for k, part in enumerate(parts):
            if k:
                lines.append([])
            if part:
                lines[-1].append((part, f))
    return lines


def _strip_line(line: list) -> list:
    line = list(line)
    while line and not line[0][0].strip():
        line.pop(0)
    while line and not line[-1][0].strip():
        line.pop()
    if line:
        line[0] = (line[0][0].lstrip(), line[0][1])
        line[-1] = (line[-1][0].rstrip(), line[-1][1])
    return line


def _render_line(line: list, line_start: bool) -> str:
    line = _merge(_strip_line(line))
    if not line:
        return ""
    if line_start and line[0][1] == PLAIN:
        line[0] = (mark_line_start(line[0][0]), PLAIN)
    return _inline(line)


def render_para(p: Para, indent: str = "", line_start: bool = True) -> str:
    """A paragraph's lines; line breaks become hard breaks, each line escaped as a line start."""
    lines = [x for x in (_render_line(ln, line_start) for ln in _lines(p.segs)) if x]
    return ("\\\n" + indent).join(lines)


def heading_text(paras: list) -> str:
    segs = []
    for p in paras:
        if p.text.strip():
            segs += [(t.replace("\n", " "), f) for t, f in p.segs] + [(" ", PLAIN)]
    s = strip_strong(_render_line([(t, f) for t, f in _merge(segs)], line_start=False))
    return re.sub(r"(\s)(#+)$", lambda m: m.group(1) + "\\" + m.group(2), s)


# ------------------------------------------------------------------ lists

def auto_label(scheme: str, n: int) -> str:
    if scheme.startswith("alphaLc"):
        s = _letters(n)
    elif scheme.startswith("alphaUc"):
        s = _letters(n).upper()
    elif scheme.startswith("romanLc"):
        s = _roman(n).lower()
    elif scheme.startswith("romanUc"):
        s = _roman(n)
    else:
        s = str(n)
    if "ParenBoth" in scheme:
        return f"({s})"
    if "ParenR" in scheme:
        return f"{s})"
    if scheme.endswith("Plain") and not s.isdigit():
        return s
    return f"{s}."


_CHECKS = "✓✔✗✘☐☑☒"
_GLYPHS = "•●○◦▪▫■□◆◇►▶▸▹➢➣➤→⇒-–—*·"
MARKER = re.compile(rf"^(?:\(?(\d{{1,3}}|[A-Za-z]|[ivxlcdmIVXLCDM]{{2,6}})[.):]?\)?|([{re.escape(_GLYPHS + _CHECKS)}]))$")


def marker_label(text: str) -> str:
    """A marker box's text as a list label: "1"/"1."/"1)" -> "1." etc.; bullet glyphs -> ""."""
    t = text.strip()
    if t and t in _GLYPHS:
        return ""
    if re.fullmatch(r"\d{1,3}", t):
        return t + "."
    return t


def list_line(label: str, body: str, indent: str) -> tuple[str, str]:
    """(first line, continuation indent) for an item with the given label ("" = bullet)."""
    if is_list_marker(label):
        marker = label
    else:
        marker = "-"
        body = (label + " " + body) if label else body
    return indent + marker + " " + body, indent + " " * (len(marker) + 1)


class _Lists:
    """Numbering counters and nesting for consecutive list paragraphs."""

    def __init__(self):
        self.counters: dict[int, tuple] = {}
        self.stack: list[tuple[int, int]] = []

    def reset(self):
        self.counters.clear()
        self.stack.clear()

    def line(self, p: Para) -> tuple[str, str]:
        for lv in [k for k in self.counters if k > p.level]:
            del self.counters[lv]
        if p.bullet[0] == "auto":
            _, scheme, start = p.bullet
            prev = self.counters.get(p.level)
            n = prev[1] + 1 if prev and prev[0] == scheme else start
            self.counters[p.level] = (scheme, n)
            label = auto_label(scheme, n)
        else:
            self.counters.pop(p.level, None)
            label = "" if p.bullet[1] not in _CHECKS else p.bullet[1]
        while self.stack and self.stack[-1][0] >= p.level:
            self.stack.pop()
        indent = " " * sum(w for _, w in self.stack)
        marker = label if is_list_marker(label) else "-"
        cont = indent + " " * (len(marker) + 1)
        first, cont = list_line(label, render_para(p, cont), indent)
        self.stack.append((p.level, len(marker) + 1))
        return first, cont


def _fence(lines: list[str]) -> str:
    body = "\n".join(lines)
    n = max(3, max((len(x) for x in re.findall(r"`{3,}", body)), default=0) + 1)
    return "`" * n + "\n" + body + "\n" + "`" * n


def text_blocks(paras: list) -> list[tuple[str, str]]:
    """(kind, markdown) blocks of one text body: "li" lines join tightly, others need a blank line."""
    blocks: list[tuple[str, str]] = []
    lists = _Lists()
    i = 0
    while i < len(paras):
        p = paras[i]
        if not p.text.strip():
            i += 1
            continue
        if p.mono and not p.bullet:
            j, code = i, []
            while j < len(paras) and (not paras[j].text.strip() or (paras[j].mono and not paras[j].bullet)):
                code += paras[j].text.split("\n")
                j += 1
            while code and not code[-1].strip():
                code.pop()
            if len(code) > 1:
                blocks.append(("code", _fence([x.rstrip() for x in code])))
                lists.reset()
                i = j
                continue
        if p.bullet:
            first, _ = lists.line(p)
            blocks.append(("li", first))
        else:
            lists.reset()
            md = render_para(p)
            if md:
                blocks.append(("p", md))
        i += 1
    return blocks


_OL = re.compile(r"^(\d{1,9})[.)] ")


def join_blocks(blocks: list) -> str:
    """Blocks are (kind, markdown) or (kind, markdown, source). List lines from one source join
    tightly. A numbered list from another source that does not continue the numbering above is
    kept apart with an empty comment, or Markdown would renumber it as part of the list above."""
    out = ""
    prev = None
    last_num = None
    for b in blocks:
        kind, md = b[0], b[1]
        src = b[2] if len(b) > 2 else None
        if not md:
            continue
        if out:
            if kind == "li" and prev and prev[0] == "li" and src == prev[1]:
                out += "\n"
            else:
                m = _OL.match(md)
                if kind == "li" and prev and prev[0] == "li" and m and last_num is not None and int(m.group(1)) != last_num + 1:
                    out += "\n\n<!-- -->"
                out += "\n\n"
        out += md
        if kind == "li":
            top = [x for x in md.split("\n") if _OL.match(x)]
            if _OL.match(md) or top:
                last_num = int(_OL.match(top[-1]).group(1)) if top else last_num
        else:
            last_num = None
        prev = (kind, src)
    return out


# ------------------------------------------------------------------ slide shapes

def _xfrm_box(xfrm: Any) -> tuple | None:
    off, ext = _find(xfrm, "a:off"), _find(xfrm, "a:ext")
    if off is None or ext is None:
        return None
    x, y = int(off.get("x", 0)), int(off.get("y", 0))
    w, h = int(ext.get("cx", 0)), int(ext.get("cy", 0))
    rot = int(xfrm.get("rot", "0") or 0) / 60000 % 180
    if 45 < rot < 135:  # turned on its side: the box it covers is the swapped one
        cx, cy = x + w / 2, y + h / 2
        x, y, w, h = cx - h / 2, cy - w / 2, h, w
    return (x, y, x + w, y + h)


def _apply(tf: tuple, box: tuple) -> tuple:
    sx, sy, tx, ty = tf
    return (box[0] * sx + tx, box[1] * sy + ty, box[2] * sx + tx, box[3] * sy + ty)


_WIDE = re.compile(r"[\u1100-\u115f\u2e80-\ua4cf\uac00-\ud7a3\uf900-\ufaff\ufe30-\ufe4f\uff00-\uff60\uffe0-\uffe6]")


def _ink(box: tuple, paras: list, body_pr: Any, sx: float = 1.0) -> tuple | None:
    """(x0, x1) the text of a left-aligned box reaches: boxes are often drawn much wider than
    their text, and the full width would make a column overlap its neighbour. The width is
    estimated generously (0.6 em a character, 1 em for wide CJK ones), never past the box."""
    ne = [p for p in paras if p.text.strip()]
    if not ne or any(p.align != "l" for p in ne):
        return None
    ins = body_pr.get("lIns") if body_pr is not None else None
    left = box[0] + (int(ins) if ins and ins.lstrip("-").isdigit() else 91440) * sx
    widest = 0.0
    for p in ne:
        for line in p.text.split("\n"):
            wide = len(_WIDE.findall(line))
            widest = max(widest, (0.6 * (len(line) - wide) + wide) * p.size * 12700 * sx)
    return (box[0], min(box[2], left + widest))


def _union(boxes: list) -> tuple:
    return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))


_TITLE_PH = ("title", "ctrTitle")


class _Slide:
    def __init__(self, slide: Any, width: int, height: int, default_style: Any):
        self.slide = slide
        self.W, self.H = width, height
        self.part = slide.part
        self.default_style = default_style
        self.n = 0
        layout = slide.slide_layout
        master = layout.slide_master
        self.layout_ph = self._placeholders(layout._element)
        self.master_ph = self._placeholders(master._element)
        tx = master._element.find("p:txStyles", NS)
        self.tx = {k: _find(tx, f"p:{k}Style") for k in ("title", "body", "other")}

    @staticmethod
    def _placeholders(root: Any) -> dict:
        by: dict = {}
        for sp in root.iter(_q("p:sp")):
            ph = sp.find("./*/p:nvPr/p:ph", NS)
            if ph is not None:
                t = ph.get("type", "obj")
                by.setdefault(("idx", ph.get("idx", "0")), sp)
                by.setdefault(("type", "title" if t in _TITLE_PH else t), sp)
        return by

    def _bases(self, el: Any) -> tuple[str, list]:
        """(placeholder type, [layout shape, master shape]) for a placeholder shape."""
        ph = el.find("./*/p:nvPr/p:ph", NS)
        if ph is None:
            return "", []
        t = ph.get("type", "obj")
        key = "title" if t in _TITLE_PH else t
        lay = self.layout_ph.get(("idx", ph.get("idx", "0"))) if ph.get("idx") else None
        if lay is None:
            lay = self.layout_ph.get(("type", key))
        lt = key
        if lay is not None:
            lph = lay.find("./*/p:nvPr/p:ph", NS)
            lt = lph.get("type", "obj") if lph is not None else key
            lt = "title" if lt in _TITLE_PH else lt
        mkey = lt if lt in ("title", "dt", "ftr", "sldNum", "hdr") else "body"
        mas = self.master_ph.get(("type", mkey))
        return t, [x for x in (lay, mas) if x is not None]

    def link(self, rid: str) -> str:
        try:
            rel = self.part.rels[rid]
            return rel.target_ref if rel.is_external else ""
        except Exception:
            return ""

    def _box(self, el: Any, tf: tuple, bases: list) -> tuple:
        x = el.find("./p:spPr/a:xfrm", NS)
        if x is None:
            x = el.find("./p:xfrm", NS)
        if x is None:
            x = el.find("./p:grpSpPr/a:xfrm", NS)
        box = _xfrm_box(x)
        for b in bases:
            if box is None:
                box = _xfrm_box(b.find("./p:spPr/a:xfrm", NS))
        if box is None:  # unknown position: keep document order at the end
            self.n += 1
            return (0, self.H * 4 + self.n, self.W, self.H * 4 + self.n + 1)
        return _apply(tf, box)

    def _text_styles(self, el: Any, ph: str, bases: list) -> _Styles:
        own = _find(el, "p:txBody/a:lstStyle")
        chain = [own] + [_find(b, "p:txBody/a:lstStyle") for b in bases]
        n_own = len([c for c in chain if c is not None])
        if ph:
            kind = "title" if ph in _TITLE_PH else "other" if ph in ("dt", "ftr", "sldNum", "hdr") else "body"
            chain.append(self.tx.get(kind))
        else:
            chain.append(self.tx.get("other"))
        chain.append(self.default_style)
        return _Styles(chain, own=n_own)

    def _next(self) -> int:
        self.n += 1
        return self.n

    def walk(self, container: Any, tf: tuple = (1, 1, 0, 0)) -> list[Item]:
        items: list[Item] = []
        for el in container:
            tag = _local(el)
            if tag == "AlternateContent":
                choice = _find(el, "mc:Choice")
                sub = self.walk(choice, tf) if choice is not None else []
                if not sub:
                    fb = _find(el, "mc:Fallback")
                    sub = self.walk(fb, tf) if fb is not None else []
                items += sub
            elif tag in ("sp", "cxnSp"):
                it = self._shape(el, tf)
                if it:
                    items.append(it)
            elif tag == "pic":
                items.append(self._picture(el, tf))
            elif tag == "graphicFrame":
                it = self._frame(el, tf)
                if it:
                    items.append(it)
            elif tag == "grpSp":
                it = self._group(el, tf)
                if it:
                    items.append(it)
        return items

    def _shape(self, el: Any, tf: tuple) -> Item | None:
        body = _find(el, "p:txBody")
        if body is None or not "".join(body.itertext()).strip():
            return None
        ph, bases = self._bases(el)
        styles = self._text_styles(el, ph, bases)
        fit = _find(body, "a:bodyPr/a:normAutofit")
        scale = int(fit.get("fontScale", "100000")) / 100000 if fit is not None else 1.0
        paras = [_paragraph(p, styles, self.link, scale) for p in body.iterfind("a:p", NS)]
        box = self._box(el, tf, bases)
        return Item("text", box, self._next(), paras=paras, ph=ph, ink=_ink(box, paras, _find(body, "a:bodyPr"), tf[0]))

    def _picture(self, el: Any, tf: tuple) -> Item:
        ph, bases = self._bases(el)
        nv = el.find("./p:nvPicPr/p:cNvPr", NS)
        alt = (nv.get("descr") or "") if nv is not None else ""
        kind = "Image"
        media = el.find("./p:nvPicPr/p:nvPr", NS)
        if media is not None and media.find("a:videoFile", NS) is not None:
            kind = "Video"
        elif media is not None and media.find("a:audioFile", NS) is not None:
            kind = "Audio"
        return Item("picture", self._box(el, tf, bases), self._next(), md=placeholder(kind, alt), ph=ph)

    def _frame(self, el: Any, tf: tuple) -> Item | None:
        ph, bases = self._bases(el)
        box = self._box(el, tf, bases)
        data = el.find("./a:graphic/a:graphicData", NS)
        if data is None:
            return None
        nv = el.find("./p:nvGraphicFramePr/p:cNvPr", NS)
        alt = (nv.get("descr") or "") if nv is not None else ""
        tbl = data.find("a:tbl", NS)
        if tbl is not None:
            return Item("table", box, self._next(), md=self._table(tbl))
        chart = data.find("c:chart", NS)
        if chart is not None:
            try:
                md = chart_to_markdown(self.part.related_part(chart.get(_q("r:id"))).blob)
            except Exception:
                md = placeholder("Chart", alt)
            return Item("chart", box, self._next(), md=md)
        rel = data.find("dgm:relIds", NS)
        if rel is not None:
            md = ""
            try:
                md = self._diagram(self.part.related_part(rel.get(_q("r:dm"))).blob)
            except Exception:
                pass
            return Item("diagram", box, self._next(), md=md or placeholder("Diagram", alt))
        ole = next(data.iter(_q("p:oleObj")), None)
        label = alt or (ole.get("progId", "") if ole is not None else "")
        return Item("object", box, self._next(), md=placeholder("Object", label))

    def _group(self, el: Any, tf: tuple) -> Item | None:
        x = el.find("./p:grpSpPr/a:xfrm", NS)
        child_tf = tf
        if x is not None:
            off, ext, choff, chext = (_find(x, f"a:{k}") for k in ("off", "ext", "chOff", "chExt"))
            if None not in (off, ext, choff, chext):
                kx = int(ext.get("cx")) / (int(chext.get("cx")) or 1)
                ky = int(ext.get("cy")) / (int(chext.get("cy")) or 1)
                sx, sy, tx, ty = tf
                child_tf = (
                    kx * sx,
                    ky * sy,
                    (int(off.get("x")) - int(choff.get("x")) * kx) * sx + tx,
                    (int(off.get("y")) - int(choff.get("y")) * ky) * sy + ty,
                )
        children = self.walk(el, child_tf)
        if not children:
            return None
        return Item("group", _union([c.box for c in children]), self._next(), children=children)

    def _table(self, tbl: Any) -> str:
        grid = []
        for tr in tbl.iterfind("a:tr", NS):
            row: list = []
            for tc in tr.iterfind("a:tc", NS):
                if _on(tc.get("hMerge")) or _on(tc.get("vMerge")):
                    row.append(HSPAN)  # covered by a merged cell: its text is written once
                    continue
                styles = _Styles([_find(tc, "a:txBody/a:lstStyle")])
                paras = [_paragraph(p, styles, self.link) for p in tc.iterfind("a:txBody/a:p", NS)]
                lines = [render_para(p, line_start=False) for p in paras if p.text.strip()]
                row.append(cell_text("\n".join(lines)))
            grid.append(row)
        return render_table(grid)

    def _diagram(self, blob: bytes) -> str:
        root = etree.fromstring(blob)
        pts = {pt.get("modelId"): pt for pt in root.iterfind(".//dgm:ptLst/dgm:pt", NS)}
        kids = collections.defaultdict(list)
        for cxn in root.iterfind(".//dgm:cxnLst/dgm:cxn", NS):
            if cxn.get("type", "parOf") == "parOf":
                kids[cxn.get("srcId")].append((int(cxn.get("srcOrd", "0") or 0), cxn.get("destId")))
        lines: list[str] = []
        seen: set = set()

        def visit(mid: str, depth: int):
            for _, cid in sorted(kids.get(mid, [])):
                pt = pts.get(cid)
                if pt is None or cid in seen or pt.get("type", "node") not in ("node", "asst"):
                    continue
                seen.add(cid)
                paras = [_paragraph(p, _Styles([]), self.link) for p in pt.iterfind("dgm:t/a:p", NS)]
                text = " ".join(x for x in (render_para(replace(p, segs=[(t.replace("\n", " "), f) for t, f in p.segs])) for p in paras) if x)
                if text:
                    lines.append("  " * depth + "- " + text)
                visit(cid, depth + 1 if text else depth)

        for mid, pt in pts.items():
            if pt.get("type") == "doc":
                visit(mid, 0)
        for mid, pt in pts.items():  # nodes not reached from the root are still kept
            if mid not in seen and pt.get("type", "node") in ("node", "asst"):
                seen.add(mid)
                paras = [_paragraph(p, _Styles([]), self.link) for p in pt.iterfind("dgm:t/a:p", NS)]
                text = " ".join(x for x in (render_para(p) for p in paras) if x)
                if text:
                    lines.append("- " + text)
        return "\n".join(lines)


# ------------------------------------------------------------------ reading order

def _spans(items: list, axis: int, ink: bool = False) -> list[list]:
    """Groups items whose extent on `axis` (0 = x, 1 = y) overlaps; boxes are shrunk a little
    first, since text boxes are often drawn taller or wider than their text. ink: on x, where
    left-aligned text actually reaches instead of its whole box."""
    spans = []
    for it in items:
        lo, hi = (((it.ink if ink else None) or it.box[::2]) if axis == 0 else (it.box[1], it.box[3]))
        d = min((hi - lo) * (0.1 if axis == 0 else 0.2), EMU_IN * 0.1)
        spans.append((lo + d, max(lo + d, hi - d), it.idx, it))
    spans.sort(key=lambda s: (s[0], s[1], s[2]))
    groups: list[list] = []
    end = -math.inf
    for lo, hi, _, it in spans:
        if groups and lo < end:
            groups[-1].append(it)
            end = max(end, hi)
        else:
            groups.append([it])
            end = hi
    return groups


def _short_line(it: Item) -> bool:
    ne = it.nonempty
    return it.kind == "text" and len(ne) == 1 and "\n" not in ne[0].text.strip() and len(ne[0].text.split()) <= 8


def _row_wise(bands: list[list]) -> bool:
    """Bands of single short lines in matching columns (a key/value grid built from text boxes)
    read row by row, unless the first band is styled as column headings."""
    items = [it for b in bands for it in b]
    if not all(_short_line(it) for it in items):
        return False
    if len({len(_spans(b, 0)) for b in bands}) != 1:
        return False
    head, rest = bands[0], [it for b in bands[1:] for it in b]
    styled = all(it.nonempty[0].bold for it in head) and not all(it.nonempty[0].bold for it in rest)
    bigger = min(it.size for it in head) >= 1.15 * max(it.size for it in rest)
    return not (styled or bigger)


def order(items: list) -> list:
    """Reading order of sibling items (recursive XY cut). Rows are read top to bottom; a run of
    rows that split into the same columns is read column by column, so a column's heading and
    its content stay together."""
    if len(items) <= 1:
        return list(items)
    bands = _spans(items, 1)
    if len(bands) == 1:
        # side by side: columns by where their text reaches (a wide, mostly empty box must not
        # swallow the column next to it)
        cols = _spans(items, 0, ink=True)
        if len(cols) == 1:
            return sorted(items, key=lambda it: (it.box[1], it.box[0], it.idx))
        return [x for c in cols for x in order(c)]
    runs: list[list] = []
    inks: list[bool] = []
    for b in bands:
        prev = [it for bb in runs[-1] for it in bb] if runs else []
        # a row continues the columns above it when the rows together still split into
        # columns (a full-width row does not), and one of them has columns of its own. A row
        # whose text stands side by side (though its boxes overlap) is split by where the text
        # reaches; a lone wide box still spans its whole width.
        ink = len(_spans(b, 0, ink=True)) > 1
        if prev and len(_spans(prev + b, 0, ink)) > 1 and (len(_spans(prev, 0, ink)) > 1 or len(_spans(b, 0, ink)) > 1):
            runs[-1].append(b)
            inks[-1] = inks[-1] or ink
        else:
            runs.append([b])
            inks.append(ink)
    out: list = []
    for run, ink in zip(runs, inks):
        if len(run) == 1 or _row_wise(run):
            for b in run:
                out += order(b)
        else:
            out += [x for c in _spans([it for b in run for it in b], 0, ink) for x in order(c)]
    return out


def flatten(items: list) -> list:
    out = []
    for it in order(items):
        out += flatten(it.children) if it.kind == "group" else [it]
    return out


# ------------------------------------------------------------------ marker boxes -> list items

def _marker_kind(it: Item) -> tuple | None:
    if not _short_line(it):
        return None
    m = MARKER.match(it.nonempty[0].text.strip())
    if not m:
        return None
    if m.group(2):
        return ("glyph", m.group(2)), m.group(2)
    v = m.group(1)
    kind = "num" if v.isdigit() else "alpha" if len(v) == 1 else "roman"
    return (kind,), v.lower()


def pair_markers(top: list, W: float) -> None:
    """A narrow box holding only "1" / "a." / "•" beside a text box (repeated at least twice,
    with distinct numbers) is that list item's marker: the two become one list item."""
    found: list = []

    def scan(items: list):
        used: set = set()
        for m in items:
            mk = _marker_kind(m)
            if not mk or m.w > W * 0.25:
                continue
            best, best_gap = None, math.inf
            for t in items:
                if t is m or t.kind != "text" or id(t) in used or _marker_kind(t):
                    continue
                if t.box[0] < m.box[0] + m.w * 0.5:
                    continue
                ov = min(m.box[3], t.box[3]) - max(m.box[1], t.box[1])
                if ov < 0.5 * min(m.h, t.h):
                    continue
                gap = t.box[0] - m.box[2]
                if gap > max(2 * m.w, W * 0.08) or gap >= best_gap:
                    continue
                best, best_gap = t, gap
            if best is not None:
                used.add(id(best))
                found.append((items, m, best, mk))
        for it in items:
            if it.kind == "group":
                scan(it.children)

    scan(top)
    by_kind = collections.defaultdict(list)
    for f in found:
        by_kind[f[3][0]].append(f)
    for kind, fs in by_kind.items():
        if len(fs) < 2 or (kind[0] != "glyph" and not _numbered_lists(fs)):
            continue
        for items, m, t, _ in fs:
            ink = (m.box[0], max(m.box[2], (t.ink or t.box[::2])[1]))
            li = Item("listitem", _union([m.box, t.box]), min(m.idx, t.idx), paras=t.paras,
                      marker=m.nonempty[0].text.strip(), ink=ink, text_x=t.box[0])
            items[items.index(m)] = li
            items.remove(t)


def _marker_value(kind: str, v: str) -> int | None:
    if kind == "num":
        return int(v)
    if kind == "alpha":
        return ord(v) - 96
    n = _roman_value(v)
    return n or None


def _roman_value(v: str) -> int:
    vals = {"i": 1, "v": 5, "x": 10, "l": 50, "c": 100, "d": 500, "m": 1000}
    total = 0
    for a, b in zip(v, v[1:] + " "):
        n = vals.get(a, 0)
        total += -n if n < vals.get(b, 0) else n
    return total


def _numbered_lists(fs: list) -> bool:
    """Numbered marker boxes form lists: at each indent (their text's left edge), read top to
    bottom, every number follows the one before, or starts again at 1 under a new parent item.
    Repeated or random numbers (a grid of labels) are not lists."""
    cols: list[list] = []
    for f in sorted(fs, key=lambda f: f[2].box[0]):
        x = f[2].box[0]
        if cols and x - cols[-1][0][2].box[0] <= EMU_IN * 0.1:
            cols[-1].append(f)
        else:
            cols.append([f])
    for col in cols:
        col.sort(key=lambda f: f[1].box[1])
        prev = None
        for k, f in enumerate(col):
            n = _marker_value(f[3][0][0], f[3][1])
            if n is None:
                return False
            if prev is not None and n != prev + 1:
                # starting again at 1 is a new nested list: an item further left lies between
                y0, y1, x = col[k - 1][1].box[1], f[1].box[1], f[2].box[0]
                if n != 1 or not any(y0 < g[1].box[1] < y1 and g[2].box[0] < x - EMU_IN * 0.1 for g in fs):
                    return False
            prev = n
    return True


def listitem_md(it: Item, indent: str = "") -> str:
    blocks = text_blocks(it.paras)
    label = marker_label(it.marker)
    marker = label if is_list_marker(label) else "-"
    cont = indent + " " * (len(marker) + 1)
    if not blocks:
        return list_line(label, "", indent)[0].rstrip()
    kind, md = blocks[0]
    first, cont = list_line(label, md.replace("\n", "\n" + cont), indent)
    out = first
    for kind, md in blocks[1:]:
        md = md.replace("\n", "\n" + cont)
        out += ("\\\n" + cont + md) if kind == "p" else ("\n" + cont + md)
    return out


# ------------------------------------------------------------------ titles and subheadings

def _dominant_size(paras: list) -> float:
    w = collections.Counter()
    for p in paras:
        if p.text.strip():
            w[round(p.size, 1)] += len(p.text.strip())
    return max(w, key=lambda s: (w[s], -s)) if w else 0.0


def find_title(leaves: list, H: float) -> Item | None:
    for it in leaves:
        if it.kind == "text" and it.ph in _TITLE_PH and it.text.strip():
            return it
    cands = []
    for it in leaves:
        ne = it.nonempty
        if it.kind != "text" or not ne or len(ne) > 3 or it.box[1] >= H * 0.5:
            continue
        if any(p.bullet or p.mono for p in ne) or sum(len(p.text.split()) for p in ne) > 20:
            continue
        cands.append(it)
    if not cands:
        return None
    best = max(cands, key=lambda it: (it.size, -it.box[1], -it.idx))
    others = [it for it in leaves if it is not best and it.kind in ("text", "listitem")]
    if not others:
        return best if best.size >= 24 else None
    if any(o.size >= best.size / 1.1 for o in others):
        return None  # not one clearly largest text
    body = _dominant_size([p for o in others for p in o.paras])
    return best if best.size >= 1.2 * body else None


def column_headings(leaves: list, title: Item | None, H: float) -> set:
    """Short, emphasised lines directly above content, with another such line beside them."""
    cands = []
    for it in leaves:
        if it is title or not _short_line(it):
            continue
        p = it.nonempty[0]
        if p.bullet or p.mono:
            continue
        below = None
        for b in leaves:
            if b is it or b.box[1] < it.box[3] - 0.25 * it.h:
                continue
            ov = min(it.box[2], b.box[2]) - max(it.box[0], b.box[0])
            if ov < 0.5 * min(it.w, b.w):
                continue
            if below is None or b.box[1] < below.box[1]:
                below = b
        if below is None or below.box[1] - it.box[3] > max(1.5 * it.h, 0.1 * H):
            continue
        size_below = _dominant_size(below.paras) if below.paras else 0.0
        if p.bold or (size_below and p.size >= 1.15 * size_below):
            cands.append(it)
    out = set()
    for a in cands:
        for b in cands:
            if a is b:
                continue
            yov = min(a.box[3], b.box[3]) - max(a.box[1], b.box[1])
            if yov > 0.5 * min(a.h, b.h) and (a.box[2] <= b.box[0] or b.box[2] <= a.box[0]):
                out |= {id(a), id(b)}
    return out


# ------------------------------------------------------------------ slides

def slide_markdown(slide: Any, W: int, H: int, default_style: Any) -> str:
    ctx = _Slide(slide, W, H, default_style)
    tree = slide._element.find("p:cSld/p:spTree", NS)
    items = ctx.walk(tree) if tree is not None else []
    pair_markers(items, W)
    leaves = flatten(items)
    title = find_title(leaves, H)
    heads = column_headings(leaves, title, H)
    if title is not None:  # the title leads, after anything drawn entirely above it
        tol = 0.1 * title.h
        above = [it for it in leaves if it is not title and it.box[3] <= title.box[1] + tol]
        leaves = above + [title] + [it for it in leaves if it is not title and it not in above]
    blocks: list[tuple[str, str]] = []
    stack: list[tuple[float, int]] = []  # (text left edge, marker width) of the open list items
    for it in leaves:
        if it.kind != "listitem":
            stack = []
        if it is title:
            blocks.append(("h", "# " + heading_text(it.paras)))
        elif id(it) in heads:
            blocks.append(("h", "## " + heading_text(it.paras)))
        elif it.kind == "text":
            blocks += [(k, md, id(it)) for k, md in text_blocks(it.paras)]
        elif it.kind == "listitem":
            # nesting from the indent: an item further right than the one above is its child
            while stack and stack[-1][0] >= it.text_x - EMU_IN * 0.05:
                stack.pop()
            label = marker_label(it.marker)
            blocks.append(("li", listitem_md(it, " " * sum(w for _, w in stack)), "markers"))
            stack.append((it.text_x, len(label if is_list_marker(label) else "-") + 1))
        else:
            blocks.append(("x", it.md))
    return join_blocks(blocks)


def notes_markdown(slide: Any) -> str:
    if not slide.has_notes_slide:
        return ""
    root = slide.notes_slide._element
    for sp in root.iter(_q("p:sp")):
        ph = sp.find("./*/p:nvPr/p:ph", NS)
        if ph is None or ph.get("type") != "body":
            continue
        styles = _Styles([_find(sp, "p:txBody/a:lstStyle")])
        part = slide.notes_slide.part

        def link(rid: str) -> str:
            try:
                rel = part.rels[rid]
                return rel.target_ref if rel.is_external else ""
            except Exception:
                return ""

        paras = [_paragraph(p, styles, link) for p in sp.iterfind("p:txBody/a:p", NS)]
        return join_blocks(text_blocks(paras))
    return ""


def pptx_to_markdown(stream: BinaryIO) -> str:
    from pptx import Presentation

    prs = Presentation(stream)
    W, H = prs.slide_width or 9144000, prs.slide_height or 6858000
    default_style = prs.part._element.find("p:defaultTextStyle", NS)
    parts = []
    for n, slide in enumerate(prs.slides, 1):
        body = slide_markdown(slide, W, H, default_style)
        notes = notes_markdown(slide)
        md = f"<!-- Slide number: {n} -->"
        if body:
            md += "\n" + body
        if notes:
            md += "\n\n## Notes:\n\n" + notes
        parts.append(md)
    return "\n\n".join(parts)
