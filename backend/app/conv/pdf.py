"""PDF -> Markdown with structure (mirrors extension/src/lib/pdf-layout.js + pdf-extract.js).

Words come from pdfplumber in the order the PDF draws them (use_text_flow), so text is never
reordered. Per page: tables drawn with borders are rebuilt from their ruled lines (words go to
cells by position); running headers/footers are taken off the pages and given once per version
(without the page number) at the start or end; lines become paragraphs, "- " list items, tables
with aligned columns (no borders) and inferred headings. A table that continues
on the next page is joined to the part before it.
"""

from __future__ import annotations

import bisect
import math
import re
from typing import Any, BinaryIO

from .headings import dominant_size, infer_headings
from .markdown import HSPAN, cell_text, escape_heading, escape_inline, escape_text, render_table

_BOLD_FONT = re.compile(r"bold|black|heavy|semibold|demibold|demi\b|extrabold|ultrabold|\bmedi\b", re.I)  # "-Medi": URW/Nimbus bold


def extract_pages(stream: BinaryIO) -> list[dict]:
    import pdfplumber

    pages = []
    with pdfplumber.open(stream) as pdf:
        for page in pdf.pages:
            # x tolerance relative to font size: some PDFs space words with small positioning gaps only
            words = page.extract_words(
                use_text_flow=True, keep_blank_chars=False, x_tolerance_ratio=0.15, extra_attrs=["size", "fontname"]
            )
            items = [
                {
                    "str": w["text"],
                    "x": float(w["x0"]),
                    "y": float(w["bottom"]),
                    "w": float(w["x1"] - w["x0"]),
                    "size": float(w.get("size") or 10),
                    "bold": bool(_BOLD_FONT.search(w.get("fontname") or "")),
                    "word": True,
                    "rotated": not w.get("upright", True),
                }
                for w in words
            ]
            pages.append({
                "items": items,
                "images": len(page.images),
                "image_boxes": [(float(im["top"]), float(im["bottom"])) for im in page.images],
                "rules": _page_rules(page),
                "top": 0.0,
                "bottom": float(page.height),
            })
    return pages


def _white(color: Any) -> bool:
    if color is None:
        return False
    if isinstance(color, (int, float)):
        color = (color,)
    try:
        vals = [float(v) for v in color]
    except (TypeError, ValueError):
        return False
    if len(vals) == 4:  # CMYK
        return all(v <= 0.02 for v in vals)
    return bool(vals) and all(v >= 0.98 for v in vals)


def _page_rules(page: Any) -> list[dict]:
    """Straight lines the page draws (table borders): stroked lines, thin filled rectangles and
    the edges of outlined or coloured boxes. Invisible white boxes (page backgrounds) are skipped.
    Mirrors drawnRules in pdf-extract.js."""
    area = float(page.width) * float(page.height)
    rules: list[dict] = []
    for ln in page.lines:
        rules.append({"x0": ln["x0"], "y0": ln["top"], "x1": ln["x1"], "y1": ln["bottom"]})
    for c in page.curves:
        if not c.get("stroke"):
            continue
        pts = c.get("pts") or []
        for (ax, ay), (bx, by) in zip(pts, pts[1:]):
            if abs(ax - bx) < 0.5 or abs(ay - by) < 0.5:
                rules.append({"x0": ax, "y0": ay, "x1": bx, "y1": by})
    for r in page.rects:
        x0, y0, x1, y1 = r["x0"], r["top"], r["x1"], r["bottom"]
        if x1 - x0 <= 2 or y1 - y0 <= 2:
            rules.append({"x0": x0, "y0": y0, "x1": x1, "y1": y1})
        elif (r.get("stroke") or (r.get("fill") and not _white(r.get("non_stroking_color")))) and (x1 - x0) * (y1 - y0) < area * 0.5:
            rules += [
                {"x0": x0, "y0": y0, "x1": x1, "y1": y0},
                {"x0": x0, "y0": y1, "x1": x1, "y1": y1},
                {"x0": x0, "y0": y0, "x1": x0, "y1": y1},
                {"x0": x1, "y0": y0, "x1": x1, "y1": y1},
            ]
    return rules


# ------------------------------------------------------------------ layout (port of pdf-layout.js)

# Bullet glyphs (incl. Symbol/Wingdings private-use code points). Dashes and "*" count only when
# set apart from the text by a gap, so a sentence starting with a dash stays a sentence.
BULLETS = "•●○◦▪▫■□◆◇►▶▸‣⁃∙➢➣➤✓✔❖\uf0b7\uf0a7\uf0d8\uf076\uf0fc\uf0a8\uf06e\uf071\uf0e8"
DASHES = "-–—*"
_NUM_MARK = re.compile(r"^\(?\d{1,3}[.)]$")
_NUM_INLINE = re.compile(r"^(\(?\d{1,3}[.)])\s+(?=\S)")


def build_lines(items: list[dict]) -> list[dict]:
    """See buildLines in pdf-layout.js: super/subscripts stay in their line; rotated runs are own
    lines; whitespace items never move the line's right edge; a {"table": ...} item is its own line."""
    lines: list[dict] = []
    cur: dict | None = None
    for it in items:
        if it.get("table"):
            lines.append({"table": it["table"], "y": it["table"]["top"]})
            cur = None
            continue
        if not it["str"]:
            continue
        size = it["size"] or 10
        rotated = bool(it.get("rotated"))
        if cur is None or rotated != cur["rotated"]:
            new_line = True
        elif rotated:
            new_line = False
        else:
            dy = abs(it["y"] - cur["y"])
            adjacent = cur["lastX1"] - size <= it["x"] <= cur["lastX1"] + size * 1.5
            same_baseline = dy <= size * 0.5 or (adjacent and dy <= max(size, cur["size"]) * 0.5)
            new_line = not same_baseline or it["x"] < cur["lastX1"] - size * 2
        if new_line:
            if not it["str"].strip():
                continue
            cur = {"y": it["y"], "size": size, "rotated": rotated, "items": [], "lastX1": float("-inf")}
            lines.append(cur)
        if it["str"].strip() and size > cur["size"] + 0.01 and not rotated:
            cur["size"] = size
            cur["y"] = it["y"]
        cur["items"].append(it)
        if it["str"].strip():  # a space item can be as wide as a column gap
            cur["lastX1"] = max(cur["lastX1"], it["x"] + it["w"])
    out = []
    for x in lines:
        ln = x if x.get("table") else _finish_line(x)
        if ln.get("table") or ln["text"] or ln.get("bullet"):
            out.append(ln)
    return out


def _finish_line(line: dict) -> dict:
    if line["rotated"]:
        live = [it for it in line["items"] if it["str"].strip()]
        text = " ".join(it["str"].strip() for it in live)
        size = max((it["size"] or 10) for it in line["items"])
        bold = all(it["bold"] for it in live)
        return {"y": line["y"], "size": size, "bold": bold, "rotated": True, "segments": [{"x0": 0, "x1": 0, "text": text}], "text": text, "x0": 0}
    segs: list[dict] = []
    seg: dict | None = None
    prev_end = float("-inf")
    pending_space = False
    prev_sup = False
    for it in line["items"]:
        size = it["size"] or 10
        if not it["str"].strip():
            pending_space = True
            continue
        gap = it["x"] - prev_end
        st = it["str"].strip()
        sup = size < line["size"] * 0.85 and line["y"] - it["y"] > size * 0.2
        if (
            sup and seg is not None and not pending_space and gap <= size * 0.8
            and re.fullmatch(r"[^\W_]+|[\w+\-\u2212()]+", st)
            and (prev_sup or re.search(r"[^\W_)]$|\)$", seg["text"]))
        ):
            seg["text"] += ("" if prev_sup else "^") + st
            prev_sup = True
            seg["x1"] = max(seg["x1"], it["x"] + it["w"])
            prev_end = max(prev_end, it["x"] + it["w"])
            continue
        prev_sup = False
        if seg is None or gap > size * 0.8:
            seg = {"x0": it["x"], "x1": it["x"] + it["w"], "text": "", "chars": []}
            segs.append(seg)
        elif (pending_space or gap > size * 0.15) and not seg["text"].endswith((" ", "\t")):
            seg["text"] += " "
        pending_space = False
        seg["text"] += it["str"]
        seg["chars"].append((len(st), line["size"] if sup else size, it["bold"], bool(re.search(r"[^\W\d_]", st))))
        seg["x1"] = max(seg["x1"], it["x"] + it["w"])
        prev_end = max(prev_end, it["x"] + it["w"])
    for s in segs:
        s["text"] = re.sub(r"\s+", " ", s["text"]).strip()
    segs = [s for s in segs if s["text"]]
    # a bullet glyph starts a list item; it is not a column of its own
    bullet = None
    bx = segs[0]["x0"] if segs else 0
    if segs:
        first = segs[0]["text"]
        g = first[:1]
        if g in BULLETS and (len(first) == 1 or first[1] == " "):
            bullet = g
        elif g in DASHES and len(first) == 1 and len(segs) > 1:
            bullet = g
        if bullet:
            rest = first[1:].strip()
            if rest:
                segs[0] = {**segs[0], "text": rest, "chars": segs[0]["chars"][1:] or segs[0]["chars"]}
            else:
                segs = segs[1:]
    chars = [c for s in segs for c in s["chars"] if c[0]]
    total = sum(c[0] for c in chars) or 1
    size = sum(c[0] * c[1] for c in chars) / total if chars else line["size"]
    worded = [c for c in chars if c[3]]  # only text with letters decides boldness
    bold = bool(worded) and all(c[2] for c in worded)
    segments = [{"x0": s["x0"], "x1": s["x1"], "text": s["text"]} for s in segs]
    out = {
        "y": line["y"],
        "size": size,
        "bold": bold,
        "segments": segments,
        "text": " ".join(s["text"] for s in segments),
        "x0": segments[0]["x0"] if segments else bx,
    }
    if bullet:
        out["bullet"] = bullet
        out["bx"] = bx
    elif len(segments) >= 2 and _NUM_MARK.match(segments[0]["text"]):
        out["num"] = segments[0]["text"]  # "1." set apart by a gap: maybe a numbered item
        out["bx"] = segments[0]["x0"]
    elif segments:
        m = _NUM_INLINE.match(segments[0]["text"])
        if m:  # "1. text" in one run: a numbered item only if its wrapped lines hang (see _list_start)
            out["num"], out["num_inline"], out["bx"] = m.group(1), True, segments[0]["x0"]
    return out


def _join_lines(texts: list[str]) -> str:
    out = ""
    for t in texts:
        if not out:
            out = t
        elif re.search(r"[^\W\d_]-$", out) and t[:1].islower():
            out += t
        else:
            out += " " + t
    return out


# ------------------------------------------------------------------ tables drawn with borders

def _cluster(vals: list[float], tol: float = 2.0) -> list[float]:
    out: list[list[float]] = []
    for v in sorted(vals):
        if out and v - out[-1][0] <= tol:
            out[-1].append(v)
        else:
            out.append([v])
    return [sum(g) / len(g) for g in out]


def _merge_rules(rules: list[list[float]]) -> list[list[float]]:
    """[pos, a, b] rules on the same line (pos within 1pt) whose spans touch become one."""
    out: list[list[float]] = []
    groups: list[list[list[float]]] = []
    for r in sorted(rules, key=lambda r: r[0]):
        if groups and r[0] - groups[-1][0][0] <= 1:
            groups[-1].append(r)
        else:
            groups.append([r])
    for g in groups:
        pos = sum(r[0] for r in g) / len(g)
        cur = None
        for _, a, b in sorted(g, key=lambda r: r[1]):
            if cur and a <= cur[2] + 2:
                cur[2] = max(cur[2], b)
            else:
                cur = [pos, a, b]
                out.append(cur)
    return out


def _split_rules(rules: list[dict]) -> tuple[list, list]:
    hs, vs = [], []
    for r in rules:
        x0, x1 = sorted((r["x0"], r["x1"]))
        y0, y1 = sorted((r["y0"], r["y1"]))
        if y1 - y0 <= 2 and x1 - x0 >= 3:
            hs.append([(y0 + y1) / 2, x0, x1])
        elif x1 - x0 <= 2 and y1 - y0 >= 3:
            vs.append([(x0 + x1) / 2, y0, y1])
    return _merge_rules(hs), _merge_rules(vs)


def _cell_markdown(lines: list[dict]) -> str:
    parts: list[list[str]] = []
    for ln in lines:
        text = ln["text"]
        if ln.get("bullet"):
            parts.append([ln["bullet"] + " " + text])
        elif parts:
            parts[-1].append(text)
        else:
            parts.append([text])
    return cell_text(escape_inline("\n".join(_join_lines(p) for p in parts)))


def _hidden_grid(cell_lines: dict, origin: list[list[tuple]], xs: list[float]) -> bool:
    """The drawn rules are only part of the table's structure (rules between groups of rows or
    columns, as in many papers): cells hold their own columns (wide gaps inside a line), or cells
    side by side hold the same number of short lines on shared baselines (rows with no rule
    between them). Wrapped text fills its cell, so it does not count. The aligned-column method
    then reads the table instead."""
    if sum(1 for ls in cell_lines.values() if any(len(ln["segments"]) >= 2 for ln in ls)) >= 2:
        return True

    def width(o: tuple) -> float:
        r, c = o
        end = c
        while end + 1 < len(origin[r]) and origin[r][end + 1] == o:
            end += 1
        return xs[end + 1] - xs[c]

    def stacked(o: tuple, ls: list[dict]) -> bool:
        w = width(o)
        return len(ls) >= 2 and all(ln["segments"][-1]["x1"] - ln["segments"][0]["x0"] < w * 0.6 for ln in ls[:-1] if ln["segments"])

    by_row: dict[int, list] = {}
    for o, ls in cell_lines.items():
        if stacked(o, ls):
            by_row.setdefault(o[0], []).append(sorted(ln["y"] for ln in ls))
    for group in by_row.values():
        for a in range(len(group)):
            for b in range(a + 1, len(group)):
                ya, yb = group[a], group[b]
                if len(ya) == len(yb) and all(abs(p - q) <= 2 for p, q in zip(ya, yb)):
                    return True
    return False


def ruled_tables(rules: list[dict], items: list[dict], page_height: float | None = None) -> list[dict]:
    """Tables from drawn borders. Horizontal and vertical rules that touch form a grid; a missing
    border inside it is a merged cell. Words go to the cell under their centre. A grid is a table
    only with >= 2 rows and >= 2 columns holding text (a box around a figure or a paragraph is not),
    and not when it frames the whole page. Mirrors ruledTables in pdf-layout.js."""
    hs, vs = _split_rules(rules)
    if len(hs) < 2 or len(vs) < 2:
        return []
    allr = [("h", r) for r in hs] + [("v", r) for r in vs]
    parent = list(range(len(allr)))

    def find(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for i, (_, h) in enumerate(allr[: len(hs)]):
        for j in range(len(hs), len(allr)):
            v = allr[j][1]
            if h[1] - 2 <= v[0] <= h[2] + 2 and v[1] - 2 <= h[0] <= v[2] + 2:
                parent[find(i)] = find(j)
    comps: dict[int, list] = {}
    for k, r in enumerate(allr):
        comps.setdefault(find(k), []).append(r)
    used: set[int] = set()
    tables = []
    for comp in sorted(comps.values(), key=lambda c: min(r[1][0] if r[0] == "h" else r[1][1] for r in c)):
        ch = [r for t, r in comp if t == "h"]
        cv = [r for t, r in comp if t == "v"]
        if len(ch) < 2 or len(cv) < 2:
            continue
        xs = _cluster([v[0] for v in cv] + [min(h[1] for h in ch), max(h[2] for h in ch)])
        ys = _cluster([h[0] for h in ch] + [min(v[1] for v in cv), max(v[2] for v in cv)])
        nr, nc = len(ys) - 1, len(xs) - 1
        if nr < 1 or nc < 2:
            continue
        if page_height and ys[-1] - ys[0] > page_height * 0.9:
            continue  # a frame around the page

        def has_v(x: float, y: float) -> bool:
            return any(abs(v[0] - x) <= 2 and v[1] - 2 <= y <= v[2] + 2 for v in cv)

        def has_h(y: float, x: float) -> bool:
            return any(abs(h[0] - y) <= 2 and h[1] - 2 <= x <= h[2] + 2 for h in ch)

        origin: list[list[tuple]] = [[(0, 0)] * nc for _ in range(nr)]
        for r in range(nr):
            ym = (ys[r] + ys[r + 1]) / 2
            for c in range(nc):
                xm = (xs[c] + xs[c + 1]) / 2
                if c > 0 and not has_v(xs[c], ym):
                    origin[r][c] = origin[r][c - 1]
                elif r > 0 and not has_h(ys[r], xm):
                    origin[r][c] = origin[r - 1][c]
                else:
                    origin[r][c] = (r, c)
        cells: dict[tuple, list] = {}
        members = []
        for k, it in enumerate(items):
            if k in used or it.get("table") or not it["str"].strip() or it.get("rotated"):
                continue
            cx, cy = it["x"] + it["w"] / 2, it["y"] - (it["size"] or 10) * 0.35
            if not (xs[0] - 1 <= cx <= xs[-1] + 1 and ys[0] - 1 <= cy <= ys[-1] + 1):
                continue
            r = min(max(bisect.bisect_right(ys, cy) - 1, 0), nr - 1)
            c = min(max(bisect.bisect_right(xs, cx) - 1, 0), nc - 1)
            cells.setdefault(origin[r][c], []).append(k)
            members.append(k)
        cell_lines = {o: [ln for ln in build_lines([items[k] for k in ks]) if not ln.get("table")] for o, ks in cells.items()}
        if _hidden_grid(cell_lines, origin, xs):
            continue
        text = {o: _cell_markdown(ls) for o, ls in cell_lines.items()}
        text = {o: t for o, t in text.items() if t}
        rows_used = sorted({o[0] for o in text})
        cols_used = sorted({o[1] for o in text})
        origins = {o for row in origin for o in row}
        if len(rows_used) < 2 or len(cols_used) < 2 or len(text) < 0.3 * len(origins):
            continue
        keep_rows = [r for r in range(nr) if any(o[0] == r for o in text)]
        keep_cols = [c for c in range(nc) if any(origin[r][c] != (r, c) or (r, c) in text for r in keep_rows)]
        grid = [
            [text.get((r, c), "") if origin[r][c] == (r, c) else HSPAN for c in keep_cols]
            for r in keep_rows
        ]
        used.update(members)
        tables.append({
            "rows": grid,
            "bounds": [xs[c] for c in keep_cols] + [xs[keep_cols[-1] + 1]],
            "ruled": True,
            "items": members,
            "top": ys[0],
            "bottom": ys[-1],
        })
    return tables


def _page_flow(page: dict) -> list[dict]:
    """The page's items with each bordered table's words replaced by one table item, placed
    where the table's first word was drawn."""
    items = page["items"]
    tables = ruled_tables(page.get("rules") or [], items, (page.get("bottom") or 0) - (page.get("top") or 0) or None)
    if not tables:
        return items
    owner = {k: t for t, tb in enumerate(tables) for k in tb["items"]}
    flow, placed = [], set()
    for k, it in enumerate(items):
        t = owner.get(k)
        if t is None:
            flow.append(it)
        elif t not in placed:
            placed.add(t)
            flow.append({"table": tables[t]})
    return flow


# ------------------------------------------------------------------ running headers and footers

HEADER_MARK = "(page header)"
FOOTER_MARK = "(page footer)"

def _key(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"\d+", "#", text.lower())).strip()


def _mark_edges(lines: list[dict], page: dict) -> None:
    """Marks the first/last two text lines of a page when they sit in its top/bottom margin."""
    top, bottom = page.get("top"), page.get("bottom")
    if top is None or bottom is None:
        return
    margin = (bottom - top) * 0.12
    text = sorted((ln for ln in lines if not ln.get("table") and not ln.get("rotated") and ln.get("text")), key=lambda ln: ln["y"])
    for ln in text[:2]:
        if ln["y"] - top <= margin:
            ln["edge"] = "top"
    for ln in text[-2:]:
        if bottom - ln["y"] <= margin:
            ln["edge"] = "bottom"


def _running_lines(lines: list[dict], npages: int, body_size: float | None) -> list[list[dict]]:
    """Groups of running header/footer lines (one group per text, in page order): the same text (digits ignored, so "Page 3" matches
    "Page 4") at about the same height in the top or bottom margin of many pages, no larger than
    body text and not bold at body size (a section title that starts every page is kept).
    (Documents under four pages are left alone: the caller only marks these lines there.)"""
    groups: dict[tuple, list[dict]] = {}
    for ln in lines:
        if not ln.get("edge"):
            continue
        if body_size and (ln["size"] > body_size * 1.05 or (ln["bold"] and ln["size"] >= body_size * 0.95)):
            continue
        if ln.get("edge"):
            groups.setdefault((ln["edge"], _key(ln["text"])), []).append(ln)
    need = max(3, math.ceil(npages * 0.25))
    out: list[list[dict]] = []
    for g in groups.values():
        if len({ln["page"] for ln in g}) < need:
            continue
        ys = sorted(ln["y"] for ln in g)
        med = ys[len(ys) // 2]
        near = [ln for ln in g if abs(ln["y"] - med) <= max(4.0, ln["size"] * 0.5)]
        if len({ln["page"] for ln in near}) >= need:
            out.append(near)
    return out


_SEP = "|·•–—/:,-"
_PAGE_LABEL = re.compile(r"(?:\bpages?|\bpg\.?|\bp\.)\s*\x00", re.I)


def running_versions(texts: list[str]) -> list[str]:
    """The different texts of one running header/footer (its lines in page order, all alike but
    for their digits), without the page number: a number that changes on most pages goes, with a
    "Page" label before it and an "of 12" after it; a number that stays the same for a while (a
    unit or year) is kept, one version per value."""
    parts = [re.split(r"(\d+)", t) for t in texts]
    nslots = min(len(p) for p in parts) // 2
    n = len(texts)
    page = [len({p[2 * k + 1] for p in parts}) > n / 2 for k in range(nslots)]
    for k in range(1, nslots):  # "Page 3 of 12": the total goes with the page number
        if page[k - 1] and re.fullmatch(r"\s*(?:of|/)\s*", parts[0][2 * k], re.I):
            page[k] = True
    out: list[str] = []
    seen: set[str] = set()
    for p in parts:
        bits = []
        for j, bit in enumerate(p):
            if j % 2 and j // 2 < nslots and page[j // 2]:
                bits.append("\x00")
            elif j % 2 == 0 and 0 < j // 2 < nslots and page[j // 2] and page[j // 2 - 1] \
                    and re.fullmatch(r"\s*(?:of|/)\s*", bit, re.I):
                continue  # the "of" between page number and total
            else:
                bits.append(bit)
        text = _PAGE_LABEL.sub("\x00", "".join(bits))
        text = re.sub(r"[(\[]\s*\x00\s*[)\]]", "\x00", text)
        text = re.sub(r"\s+", " ", text.replace("\x00", " "))
        text = re.sub(rf"\s*([{re.escape(_SEP)}])\s*(?:[{re.escape(_SEP)}]\s*)+", r" \1 ", text)
        text = re.sub(rf"^[\s{re.escape(_SEP)}]+|[\s{re.escape(_SEP)}]+$", "", text)
        key = text.lower()
        if text and key not in seen:
            seen.add(key)
            out.append(text)
    return out


# ------------------------------------------------------------------ tables without borders

def _columns(lines: list[dict]) -> list[dict]:
    segs = sorted((s for ln in lines for s in ln["segments"]), key=lambda s: s["x0"])
    cols: list[dict] = []
    for s in segs:
        if cols and s["x0"] < cols[-1]["x1"] - 1:
            cols[-1]["x1"] = max(cols[-1]["x1"], s["x1"])
        else:
            cols.append({"x0": s["x0"], "x1": s["x1"]})
    return cols


def _plain(ln: dict) -> bool:
    return not (ln.get("images") or ln.get("rotated") or ln.get("table") or ln.get("bullet"))


def _detect_table(lines: list[dict], start: int, body_size: float | None) -> dict | None:
    first = lines[start] if start < len(lines) else None
    if not first or not _plain(first) or len(first["segments"]) < 2:
        return None
    run: list[dict] = []
    j = start
    while j < len(lines):
        ln = lines[j]
        if not _plain(ln) or ln["page"] != first["page"]:
            break
        prev = run[-1] if run else None
        if prev and ln["y"] - prev["y"] > max(prev["size"], ln["size"]) * 3:
            break
        if prev and abs(ln["size"] - prev["size"]) > max(ln["size"], prev["size"]) * 0.12:
            break  # table rows share a font size
        if len(ln["segments"]) >= 2:
            run.append(ln)
        elif prev and j + 1 < len(lines) and len(lines[j + 1].get("segments") or []) >= 2:
            run.append(ln)
        else:
            break
        j += 1
    multi = [ln for ln in run if len(ln["segments"]) >= 2]
    if len(multi) < 2:
        return None
    segs = [s for ln in multi for s in ln["segments"]]
    if sum(len(s["text"]) for s in segs) / len(segs) > 60:
        return None  # two text columns, not a table
    cols = _columns(multi)
    if len(cols) < 2:
        return None

    def col_of(s: dict) -> int:
        best, best_score = 0, float("-inf")
        for k, c in enumerate(cols):
            overlap = min(s["x1"], c["x1"]) - max(s["x0"], c["x0"])
            score = overlap if overlap > 0 else -min(abs(s["x0"] - c["x0"]), abs(s["x1"] - c["x1"]))
            if score > best_score:
                best, best_score = k, score
        return best

    rows: list[list[str]] = []
    prev_line = None
    for ln in run:
        cells: list[list[str]] = [[] for _ in cols]
        for s in ln["segments"]:
            cells[col_of(s)].append(s["text"])
        tight = prev_line is not None and ln["y"] - prev_line["y"] < max(ln["size"], body_size or 0) * 1.4
        if rows and not cells[0] and tight:
            row = rows[-1]
            for k, c in enumerate(cells):
                if c:
                    row[k] = f"{row[k]} {' '.join(c)}" if row[k] else " ".join(c)
        else:
            rows.append([" ".join(c) for c in cells])
        prev_line = ln
    # a real table has at least two rows that fill two or more columns
    if sum(1 for r in rows if sum(1 for c in r if c) >= 2) < 2:
        return None
    grid = [[re.sub(r"(?<!\\)\|", r"\\|", escape_inline(c)) for c in r] for r in rows]
    block = {"kind": "table", "rows": grid, "text": "", "bounds": [c["x0"] for c in cols], "ruled": False, "page": first["page"]}
    return {"block": block, "end": start + len(run)}


# ------------------------------------------------------------------ lists

def _hangs(lines: list[dict], i: int) -> bool:
    """The line after lines[i] continues it with a hanging indent (to the right of its start)."""
    ln = lines[i]
    nxt = lines[i + 1] if i + 1 < len(lines) else None
    if nxt is None or not _plain(nxt) or not nxt.get("text") or nxt.get("num") or nxt["page"] != ln["page"]:
        return False
    dy = nxt["y"] - ln["y"]
    return 0 < dy <= ln["size"] * 1.45 and abs(nxt["size"] - ln["size"]) < 0.6 and nxt["x0"] >= ln["x0"] + ln["size"] * 0.8


def _numbered_neighbour(lines: list[dict], i: int) -> bool:
    ln = lines[i]
    for k in (i - 1, i + 1):
        o = lines[k] if 0 <= k < len(lines) else None
        if (
            o is not None and o.get("num_inline") and o.get("page") == ln["page"] and not o.get("bold")
            and abs(o["x0"] - ln["x0"]) <= 1 and abs(o["size"] - ln["size"]) < 0.6 and 0 < abs(o["y"] - ln["y"]) <= ln["size"] * 3
        ):
            return True
    return False


def _list_start(lines: list[dict], i: int, body_size: float | None) -> bool:
    ln = lines[i]
    if ln.get("images") or ln.get("table") or ln.get("rotated"):
        return False
    if ln.get("bullet"):
        return True
    if not ln.get("num") or ln["bold"] or (body_size and ln["size"] >= body_size * 1.1):
        return False  # a larger or bold "1. Aim" is a heading
    if ln.get("num_inline"):  # wrapped lines hang, or more "N. text" lines at the same indent
        return _hangs(lines, i) or _numbered_neighbour(lines, i)
    return len(ln["segments"]) == 2  # "1."  text, set apart by a gap


def _list_item(lines: list[dict], i: int, body_size: float | None) -> tuple[dict, int]:
    ln = lines[i]
    num = None if ln.get("bullet") else ln["num"]
    if num is None:
        first_text, tx = ln["text"], ln["x0"]
    elif ln.get("num_inline"):
        first_text = ln["text"][len(num):].strip()
        tx = lines[i + 1]["x0"] if _hangs(lines, i) else ln["x0"] + ln["size"]
    else:
        first_text, tx = " ".join(s["text"] for s in ln["segments"][1:]), ln["segments"][1]["x0"]
    item = {"kind": "li", "num": num, "bx": ln["bx"], "lines": [ln], "texts": [first_text], "size": ln["size"], "bold": False, "page": ln["page"], "margin": False}
    j = i + 1
    while j < len(lines):
        prev, nxt = item["lines"][-1], lines[j]
        if not _plain(nxt) or _list_start(lines, j, body_size) or not nxt.get("text"):
            break
        if abs(nxt["size"] - prev["size"]) >= 0.6:
            break
        # wrapped lines hang to the right of the marker (not back at the left margin); the first
        # line's text may start further right, after a tab
        if nxt["x0"] <= item["bx"] + prev["size"] * 0.3 or nxt["x0"] > tx + prev["size"] * 2:
            break
        if nxt["page"] != prev["page"]:
            if nxt["page"] != prev["page"] + 1 or not prev.get("last") or not nxt.get("first"):
                break
        else:
            dy = nxt["y"] - prev["y"]
            if dy <= 0 or dy > prev["size"] * 1.45:
                break
        item["lines"].append(nxt)
        item["texts"].append(nxt["text"])
        j += 1
    item["text"] = _join_lines(item["texts"])
    return item, j


def _render_lists(run: list[dict]) -> str:
    out = []
    stack: list[float] = []
    for b in run:
        tol = b["size"] * 0.5
        while stack and b["bx"] < stack[-1] - tol:
            stack.pop()
        if not stack or b["bx"] > stack[-1] + tol:
            stack.append(b["bx"])
        indent = "  " * (len(stack) - 1)
        marker = b["num"] if b["num"] and re.fullmatch(r"\d{1,9}[.)]", b["num"]) else "-"
        text = escape_text(b["text"])
        if b["num"] and marker == "-":
            text = escape_inline(b["num"]) + " " + text
        out.append(f"{indent}{marker} {text}")
    return "\n".join(out)


# ------------------------------------------------------------------ tables across pages

def _norm_row(row: list) -> str:
    return " | ".join(re.sub(r"\s+", " ", c).strip().lower() for c in row if c is not HSPAN)


def _same_columns(a: dict, b: dict) -> bool:
    if len(a["bounds"]) != len(b["bounds"]) or not a["rows"] or not b["rows"] or len(a["rows"][0]) != len(b["rows"][0]):
        return False
    tol = 4 if a["ruled"] and b["ruled"] else 15
    return all(abs(x - y) <= tol for x, y in zip(a["bounds"], b["bounds"]))


def _merge_page_tables(blocks: list[dict]) -> list[dict]:
    """A table that ends a page and one that starts the next page with matching columns are one
    table. The second part's first row is dropped when it repeats the header; a first row with an
    empty first cell continues the row split by the page break."""
    out: list[dict] = []
    for k, b in enumerate(blocks):
        prev = out[-1] if out else None
        if (
            b["kind"] == "table" and prev is not None and prev["kind"] == "table"
            and b["page"] == prev.get("page_end", prev["page"]) + 1
            and (k == 0 or blocks[k - 1] is prev or prev.get("merged_from") is blocks[k - 1])
            and _same_columns(prev, b)
        ):
            rows = b["rows"]
            if rows and _norm_row(rows[0]) == _norm_row(prev["rows"][0]):
                rows = rows[1:]
            if rows and prev["rows"]:
                head, last = rows[0], prev["rows"][-1]
                if head and head[0] == "" and any(c for c in head[1:] if c is not HSPAN):
                    for c, v in enumerate(head):
                        if v and v is not HSPAN and last[c] is not HSPAN:
                            last[c] = f"{last[c]} {v}" if last[c] else v
                    rows = rows[1:]
            prev["rows"] = prev["rows"] + rows
            prev["page_end"] = b["page"]
            prev["merged_from"] = b
            continue
        out.append(b)
    return out


def _line_top(ln: dict) -> float:
    return ln["y"] if ln.get("table") else ln["y"] - (ln.get("size") or 10)


def _place_images(plines: list[dict], page: dict, pi: int) -> list[dict]:
    """Image placeholders go before the first line drawn below the image's middle; images at the
    same place share one placeholder. Without image positions: after the page's text."""
    boxes = page.get("image_boxes")
    if boxes is None:
        if page.get("images"):
            return plines + [{"page": pi, "images": page["images"], "segments": [], "text": ""}]
        return plines
    at: dict[int, int] = {}
    for top, bottom in boxes:
        mid = (top + bottom) / 2
        k = next((k for k, ln in enumerate(plines) if _line_top(ln) > mid), len(plines))
        at[k] = at.get(k, 0) + 1
    out: list[dict] = []
    for k in range(len(plines) + 1):
        if k in at:
            out.append({"page": pi, "images": at[k], "segments": [], "text": ""})
        if k < len(plines):
            out.append(plines[k])
    return out


def layout_to_markdown(pages: list[dict]) -> str:
    lines: list[dict] = []
    for pi, page in enumerate(pages):
        plines = build_lines(_page_flow(page))
        for ln in plines:
            ln["page"] = pi
        _mark_edges(plines, page)
        lines += _place_images(plines, page, pi)
    sized = [ln for ln in lines if not ln.get("images") and not ln.get("rotated") and not ln.get("table")]
    groups = _running_lines(lines, len(pages), dominant_size({"size": ln["size"], "text": ln["text"]} for ln in sized))
    running = {id(ln) for g in groups for ln in g}
    margins: dict[str, list[str]] = {"top": [], "bottom": []}
    if len(pages) >= 4:  # each running header/footer is said once (per version), not on every page
        lines = [ln for ln in lines if id(ln) not in running]
        for g in sorted(groups, key=lambda g: (g[0]["page"], g[0]["y"])):
            margins[g[0]["edge"]] += [t for t in running_versions([ln["text"] for ln in g]) if t not in margins[g[0]["edge"]]]
    else:  # short document: kept, but never a heading
        for ln in lines:
            ln["running"] = id(ln) in running
    for k, ln in enumerate(lines):  # first/last line of its page (for lists that cross a page)
        ln["first"] = k == 0 or lines[k - 1]["page"] != ln["page"]
        ln["last"] = k == len(lines) - 1 or lines[k + 1]["page"] != ln["page"]
    text_lines = [ln for ln in lines if not ln.get("images") and not ln.get("rotated") and not ln.get("table")]
    body_size = dominant_size({"size": ln["size"], "text": ln["text"]} for ln in text_lines)

    blocks: list[dict] = []
    i = 0
    while i < len(lines):
        ln = lines[i]
        if ln.get("images"):
            blocks.append({"kind": "image", "count": ln["images"], "text": "", "page": ln["page"]})
            i += 1
            continue
        if ln.get("table"):
            t = ln["table"]
            blocks.append({"kind": "table", "rows": t["rows"], "text": "", "bounds": t["bounds"], "ruled": True, "page": ln["page"]})
            i += 1
            continue
        if _list_start(lines, i, body_size):
            item, i = _list_item(lines, i, body_size)
            blocks.append(item)
            continue
        table = _detect_table(lines, i, body_size)
        if table:
            blocks.append(table["block"])
            i = table["end"]
            continue
        para = {"kind": "p", "lines": [ln], "size": ln["size"], "bold": ln["bold"], "page": ln["page"], "margin": bool(ln.get("running"))}
        j = i + 1
        while j < len(lines):
            prev, nxt = para["lines"][-1], lines[j]
            if not _plain(nxt) or prev.get("rotated") or nxt["page"] != prev["page"] or _list_start(lines, j, body_size):
                break
            dy = nxt["y"] - prev["y"]
            same = abs(nxt["size"] - prev["size"]) < 0.6 and nxt["bold"] == prev["bold"]
            if not same or dy <= 0 or dy > prev["size"] * 1.45 or _detect_table(lines, j, body_size):
                break
            para["lines"].append(nxt)
            j += 1
        para["text"] = _join_lines([x["text"] for x in para["lines"]])
        para["rotated"] = bool(ln.get("rotated"))
        blocks.append(para)
        i = j
    blocks = _merge_page_tables(blocks)

    levels = infer_headings(
        [
            {
                "text": b.get("text", ""),
                "size": b.get("size"),
                "bold": bool(b.get("bold")),
                "kind": "p" if b["kind"] == "p" and not b.get("rotated") else "li" if b["kind"] == "li" else "other",
                "margin": b.get("margin", False),
            }
            for b in blocks
        ],
        body_size=body_size,
        repeat_guard=True,  # text repeated in the page margins is a running header/footer
    )
    out = []
    k = 0
    while k < len(blocks):
        b, lvl = blocks[k], levels[k]
        if b["kind"] == "li":
            run = [b]
            while k + 1 < len(blocks) and blocks[k + 1]["kind"] == "li":
                k += 1
                run.append(blocks[k])
            out.append(_render_lists(run))
        elif b["kind"] == "image":
            out.append("[Image not converted]" if b["count"] == 1 else f"[{b['count']} images not converted]")
        elif b["kind"] == "table":
            out.append(render_table(b["rows"]))
        elif lvl:
            out.append("#" * lvl + " " + escape_heading(b["text"]))
        else:
            out.append(escape_text(b["text"]))
        k += 1
    out = [f"{HEADER_MARK} {escape_inline(t)}" for t in margins["top"]] + out
    out += [f"{FOOTER_MARK} {escape_inline(t)}" for t in margins["bottom"]]
    return "\n\n".join(x for x in out if x)


def pdf_to_markdown(stream: BinaryIO) -> str:
    return layout_to_markdown(extract_pages(stream))


__all__: list[Any] = ["pdf_to_markdown", "layout_to_markdown", "build_lines", "ruled_tables"]
