"""Cautious heading inference for documents without (or with only some) heading styles.

Mirrors extension/src/lib/headings.js: keep the two in sync. See that file for the rules.
"""

from __future__ import annotations

import re
from typing import Iterable

_NUMBERED = re.compile(r"^(\d+(?:\.\d+)*)[.)]?\s+\S")
# "Chapter 3", "Unit No. 7: Title": up to four words (no digits) before a whole number
_SERIES = re.compile(r"^([^\W\d_][^\d\n]{0,40}?)\s*(\d{1,4})(?![\d.,]\d)")


def _round(n: float) -> float:
    return round(n * 2) / 2


def dominant_size(blocks: Iterable[dict]) -> float | None:
    weight: dict[float, int] = {}
    for b in blocks:
        if not b.get("size"):
            continue
        s = _round(b["size"])
        weight[s] = weight.get(s, 0) + len(b.get("text", ""))
    return max(weight, key=lambda s: weight[s]) if weight else None


def _mode(values: list[int]) -> int:
    """Most common value; ties go to the smallest (the higher heading level)."""
    counts: dict[int, int] = {}
    for v in values:
        counts[v] = counts.get(v, 0) + 1
    return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]


def _lead_number(text: str) -> int | None:
    m = _NUMBERED.match(text.strip())
    return int(m.group(1).split(".")[0]) if m else None


def _title_series(blocks: list[dict], is_larger) -> dict[int, str]:
    """Block index -> series key: emphasised short paragraphs sharing the words before a running
    number ("Chapter 3"), with >= 2 different numbers (see titleSeries in headings.js)."""
    groups: dict[str, list[tuple[int, int]]] = {}
    for i, b in enumerate(blocks):
        if b["kind"] not in ("p", "heading"):
            continue
        text = re.sub(r"\s+", " ", b["text"]).strip()
        if not text or len(text) > 120 or re.search(r"[.,;:!]$", text):
            continue
        if not (b.get("bold") or b["kind"] == "heading" or is_larger(b)):
            continue
        m = _SERIES.match(text)
        if not m or len(m.group(1).strip().split(" ")) > 4:
            continue
        groups.setdefault(m.group(1).strip().lower(), []).append((i, int(m.group(2))))
    out: dict[int, str] = {}
    for k, members in groups.items():
        if len({n for _, n in members}) >= 2:
            for i, _ in members:
                out[i] = k
    return out


def infer_headings(blocks: list[dict], body_size: float | None = None, repeat_guard: bool = False) -> list[int]:
    """blocks: {text, size, bold, kind: 'p'|'li'|'cell'|'other'|'heading', level?} -> level per block.

    Styled headings (kind 'heading' with a level) keep their level and anchor the others.
    """
    levels = [(b.get("level") or 0) if b["kind"] == "heading" else 0 for b in blocks]
    paras = [b for b in blocks if b["kind"] == "p" and b["text"].strip()]
    if len(paras) < 2:
        return levels
    body = body_size if body_size is not None else dominant_size(paras)
    body_paras = [b for b in paras if not body or not b.get("size") or b["size"] < body * 1.15]
    bold_share = sum(1 for b in body_paras if b.get("bold")) / len(body_paras) if body_paras else 1

    def norm(t: str) -> str:
        return re.sub(r"\s+", " ", t).strip()

    # repeat guard: text repeated 3+ times at the top or bottom of a page (block "margin": True)
    # is a running header/footer; repeated section titles in the body ("Aim", "References") are not
    # Text repeated 3+ times in different sizes is a label inside scaled figures, not a title.
    seen: dict[str, int] = {}
    count: dict[str, int] = {}
    sizes: dict[str, set] = {}
    for b in paras:
        k = norm(b["text"]).lower()
        count[k] = count.get(k, 0) + 1
        sizes.setdefault(k, set()).add(_round(b["size"]) if b.get("size") else None)
        if b.get("margin"):
            seen[k] = seen.get(k, 0) + 1

    def repeated(text: str, b: dict) -> bool:
        k = text.lower()
        return (bool(b.get("margin")) and seen.get(k, 0) >= 3) or (count.get(k, 0) >= 3 and len(sizes[k]) > 1)

    def style_of(b: dict, text: str) -> dict:
        ratio = b["size"] / body if body and b.get("size") else 1
        larger = ratio >= 1.15 or bool(b.get("bold") and ratio >= 1.05)
        m = _NUMBERED.match(text)
        return {
            "ratio": ratio,
            "larger": larger,
            "depth": len(m.group(1).split(".")) if m else 0,
            "size": _round(b["size"]) if larger else 0,
            "bold": bool(b.get("bold")),
        }

    series = _title_series(blocks, lambda b: style_of(b, norm(b["text"]))["larger"])
    cands = []
    for i, b in enumerate(blocks):
        if b["kind"] != "p":
            continue
        text = norm(b["text"])
        if not text or (repeat_guard and repeated(text, b)) or len(text) > 120:
            continue
        if not re.search(r"[^\W\d_]", text) or re.search(r"[.,;:!]$", text):
            continue
        if not any(x["text"].strip() for x in blocks[i + 1 :]):
            continue
        st = style_of(b, text)
        bold_only = not st["larger"] and st["bold"] and bold_share <= 0.5 and st["ratio"] >= 0.95
        if not st["larger"] and not bold_only:
            continue
        max_words = 20 if st["depth"] or i in series else 12 if st["larger"] else 8
        if len(text.split(" ")) > max_words:
            continue
        cands.append({"i": i, **st})

    styled = [{"level": b["level"], **style_of(b, norm(b["text"]))} for b in blocks if b["kind"] == "heading" and b.get("level")]
    # Body-size bold text without numbering is a label when headings use a larger font.
    if any(c["size"] for c in cands) or any(s_["size"] for s_ in styled):
        cands = [c for c in cands if c["size"] or c["depth"] or c["i"] in series]

    content = sum(1 for b in blocks if b["text"].strip() or b["kind"] != "p")
    if not cands or len(cands) > content * 0.5:
        return levels

    def key(c: dict) -> tuple:
        return (c["size"], max(1, c["depth"]), c["bold"])

    fixed: dict[tuple, int] = {}
    groups: dict[tuple, list[int]] = {}
    for s_ in styled:
        groups.setdefault(key(s_), []).append(s_["level"])
    for k, lv in groups.items():
        fixed[k] = _mode(lv)
    tiers = sorted({key(c) for c in styled + cands}, key=lambda k: (-k[0], k[1], not k[2]))
    rank: dict[tuple, int] = {}
    last = 0
    for k in tiers:
        last = fixed[k] if k in fixed else last + 1
        rank[k] = last
    for c in cands:
        levels[c["i"]] = rank[key(c)]

    # Decimal numbering sets nesting: depth d sits one level below depth d-1.
    numbered = [c for c in cands if c["depth"]]
    if numbered:
        min_depth = min(c["depth"] for c in numbered)
        base = _mode([levels[c["i"]] for c in numbered if c["depth"] == min_depth])
        for c in numbered:
            levels[c["i"]] = base + c["depth"] - min_depth
    # A title series keeps one level, whatever each member's formatting.
    series_level: dict[int, int] = {}
    by_series: dict[str, list[int]] = {}
    for i, k in series.items():
        by_series.setdefault(k, []).append(i)
    for members in by_series.values():
        leveled = [i for i in members if levels[i]]
        if not leveled:
            continue
        level = _mode([levels[i] for i in leveled])
        for i in members:
            if blocks[i]["kind"] == "heading":
                continue  # styled levels come from the document
            if not levels[i]:
                cands.append({"i": i, **style_of(blocks[i], norm(blocks[i]["text"]))})
            levels[i] = level
            series_level[i] = level

    # Numbering that restarts at 1 after several headings nests under those headings.
    min_depth_all = min((c["depth"] for c in numbered), default=0)
    top = [c for c in cands if c["depth"] and c["depth"] == min_depth_all and c["i"] not in series_level]
    restarts = [c for c in top if _lead_number(blocks[c["i"]]["text"]) == 1]
    if len(restarts) >= 2:
        section_keys = {key(c) for c in top}

        def parent_of(c: dict) -> int:
            for j in range(c["i"] - 1, -1, -1):
                if not levels[j] or _NUMBERED.match(norm(blocks[j]["text"])):
                    continue
                pinned = blocks[j]["kind"] == "heading" or j in series_level
                if pinned or key(style_of(blocks[j], norm(blocks[j]["text"]))) not in section_keys:
                    return j
            return -1

        parents = [j for j in (parent_of(c) for c in restarts) if j >= 0]
        if len(parents) >= 2:
            parent_level = _mode([levels[j] for j in parents])
            base = _mode([levels[c["i"]] for c in top])
            shift = parent_level + 1 - base
            if shift > 0:
                for c in numbered:
                    levels[c["i"]] += shift
            parent_set = set(parents)
            for c in cands:  # unnumbered headings formatted like the sections are their siblings
                if not c["depth"] and c["i"] not in parent_set and c["i"] not in series_level and key(c) in section_keys:
                    levels[c["i"]] = max(levels[c["i"]], base + max(0, shift))
    for c in cands:
        levels[c["i"]] = min(6, levels[c["i"]])
    return levels
