"""Cautious heading inference for documents without heading styles (DOCX direct formatting, PDF).

Mirrors extension/src/lib/headings.js: keep the two in sync. See that file for the rules.
"""

from __future__ import annotations

import re
from typing import Iterable

_NUMBERED = re.compile(r"^(\d+(?:\.\d+)*)[.)]?\s+\S")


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


def infer_headings(blocks: list[dict], body_size: float | None = None) -> list[int]:
    """blocks: {text, size, bold, kind: 'p'|'li'|'cell'|'other'} -> heading level per block (0 = none)."""
    levels = [0] * len(blocks)
    paras = [b for b in blocks if b["kind"] == "p" and b["text"].strip()]
    if len(paras) < 2:
        return levels
    body = body_size if body_size is not None else dominant_size(paras)
    body_paras = [b for b in paras if not body or not b.get("size") or b["size"] < body * 1.15]
    bold_share = sum(1 for b in body_paras if b.get("bold")) / len(body_paras) if body_paras else 1

    seen: dict[str, int] = {}
    for b in paras:
        k = re.sub(r"\s+", " ", b["text"]).strip().lower()
        seen[k] = seen.get(k, 0) + 1

    cands = []
    for i, b in enumerate(blocks):
        if b["kind"] != "p":
            continue
        text = re.sub(r"\s+", " ", b["text"]).strip()
        if not text or seen.get(text.lower(), 0) >= 3 or len(text) > 120 or not re.search(r"[^\W\d_]", text) or re.search(r"[.,;:!]$", text):
            continue
        if not any(x["text"].strip() for x in blocks[i + 1 :]):
            continue
        words = len(text.split(" "))
        ratio = b["size"] / body if body and b.get("size") else 1
        larger = ratio >= 1.15 or (b.get("bold") and ratio >= 1.05)
        bold_only = not larger and b.get("bold") and bold_share <= 0.5 and ratio >= 0.95
        if (words > 12) if larger else (not bold_only or words > 8):
            continue
        m = _NUMBERED.match(text)
        depth = len(m.group(1).split(".")) if m else 0
        cands.append({"i": i, "size": _round(b["size"]) if larger else 0, "bold": bool(b.get("bold")), "depth": depth})

    content = sum(1 for b in blocks if b["text"].strip() or b["kind"] != "p")
    if not cands or len(cands) > content * 0.5:
        return levels

    def key(c):
        return (c["size"], c["depth"], c["bold"])

    tiers = sorted({key(c) for c in cands}, key=lambda k: (-k[0], k[1], not k[2]))
    rank = {k: min(6, n + 1) for n, k in enumerate(tiers)}
    for c in cands:
        levels[c["i"]] = rank[key(c)]
    return levels
