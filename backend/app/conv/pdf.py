"""PDF -> Markdown with structure (mirrors extension/src/lib/pdf-layout.js + pdf-extract.js).

Words come from pdfplumber in the order the PDF draws them (use_text_flow), so text is never
reordered; lines become paragraphs, tables (aligned columns) and inferred headings.
"""

from __future__ import annotations

import re
from typing import Any, BinaryIO

from .headings import dominant_size, infer_headings
from .markdown import escape_heading, escape_inline, escape_text, render_table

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
            pages.append({"items": items, "images": len(page.images)})
    return pages


# ------------------------------------------------------------------ layout (port of pdf-layout.js)

def build_lines(items: list[dict]) -> list[dict]:
    """See buildLines in pdf-layout.js: super/subscripts stay in their line; rotated runs are own lines."""
    lines: list[dict] = []
    cur: dict | None = None
    for it in items:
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
        cur["lastX1"] = max(cur["lastX1"], it["x"] + it["w"])
    return [ln for ln in (_finish_line(x) for x in lines) if ln["text"]]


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
        seg["chars"].append((len(st), line["size"] if sup else size, it["bold"]))
        seg["x1"] = max(seg["x1"], it["x"] + it["w"])
        prev_end = max(prev_end, it["x"] + it["w"])
    for s in segs:
        s["text"] = re.sub(r"\s+", " ", s["text"]).strip()
    chars = [c for s in segs for c in s["chars"] if c[0]]
    total = sum(c[0] for c in chars) or 1
    size = sum(c[0] * c[1] for c in chars) / total
    bold = bool(chars) and all(c[2] for c in chars)
    segments = [{"x0": s["x0"], "x1": s["x1"], "text": s["text"]} for s in segs if s["text"]]
    return {
        "y": line["y"],
        "size": size,
        "bold": bold,
        "segments": segments,
        "text": " ".join(s["text"] for s in segments),
        "x0": segments[0]["x0"] if segments else 0,
    }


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


def _columns(lines: list[dict]) -> list[dict]:
    segs = sorted((s for ln in lines for s in ln["segments"]), key=lambda s: s["x0"])
    cols: list[dict] = []
    for s in segs:
        if cols and s["x0"] < cols[-1]["x1"] - 1:
            cols[-1]["x1"] = max(cols[-1]["x1"], s["x1"])
        else:
            cols.append({"x0": s["x0"], "x1": s["x1"]})
    return cols


def _detect_table(lines: list[dict], start: int, body_size: float | None) -> dict | None:
    first = lines[start] if start < len(lines) else None
    if not first or first.get("images") or first.get("rotated") or len(first["segments"]) < 2:
        return None
    run: list[dict] = []
    j = start
    while j < len(lines):
        ln = lines[j]
        if ln.get("images") or ln.get("rotated") or ln["page"] != first["page"]:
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
    return {"block": {"kind": "table", "rows": grid, "text": ""}, "end": start + len(run)}


def layout_to_markdown(pages: list[dict]) -> str:
    lines: list[dict] = []
    for pi, page in enumerate(pages):
        for ln in build_lines(page["items"]):
            ln["page"] = pi
            lines.append(ln)
        if page.get("images"):
            lines.append({"page": pi, "images": page["images"], "segments": [], "text": ""})
    text_lines = [ln for ln in lines if not ln.get("images") and not ln.get("rotated")]
    body_size = dominant_size({"size": ln["size"], "text": ln["text"]} for ln in text_lines)

    blocks: list[dict] = []
    i = 0
    while i < len(lines):
        ln = lines[i]
        if ln.get("images"):
            blocks.append({"kind": "image", "count": ln["images"], "text": ""})
            i += 1
            continue
        table = _detect_table(lines, i, body_size)
        if table:
            blocks.append(table["block"])
            i = table["end"]
            continue
        para = {"kind": "p", "lines": [ln], "size": ln["size"], "bold": ln["bold"]}
        j = i + 1
        while j < len(lines):
            prev, nxt = para["lines"][-1], lines[j]
            if nxt.get("images") or nxt.get("rotated") or prev.get("rotated") or nxt["page"] != prev["page"]:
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

    levels = infer_headings(
        [{"text": b.get("text", ""), "size": b.get("size"), "bold": bool(b.get("bold")), "kind": "p" if b["kind"] == "p" and not b.get("rotated") else "other"} for b in blocks],
        body_size=body_size,
    )
    out = []
    for b, lvl in zip(blocks, levels):
        if b["kind"] == "image":
            out.append("[Image not converted]" if b["count"] == 1 else f"[{b['count']} images not converted]")
        elif b["kind"] == "table":
            out.append(render_table(b["rows"]))
        elif lvl:
            out.append("#" * lvl + " " + escape_heading(b["text"]))
        else:
            out.append(escape_text(b["text"]))
    return "\n\n".join(x for x in out if x)


def pdf_to_markdown(stream: BinaryIO) -> str:
    return layout_to_markdown(extract_pages(stream))


__all__: list[Any] = ["pdf_to_markdown", "layout_to_markdown", "build_lines"]
