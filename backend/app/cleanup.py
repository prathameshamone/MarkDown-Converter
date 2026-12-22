"""Token-saving post-processing for Markdown output."""

from __future__ import annotations

import re

_IMG = re.compile(r"!\[([^\]]*)\]\([^)]*\)")
_DATA_URI_IMG = re.compile(r"!\[([^\]]*)\]\(data:[^)]*\)")
_LINK = re.compile(r"(?<!!)\[([^\]]+)\]\([^)]*\)")
_TRAILING_WS = re.compile(r"[ \t]+$", re.MULTILINE)
_MANY_BLANKS = re.compile(r"\n{3,}")


def clean_markdown(text: str, strip_images: bool = False, strip_links: bool = False) -> str:
    # Embedded base64 images are pure token waste: always replace them.
    text = _DATA_URI_IMG.sub(lambda m: f"[image: {m.group(1)}]" if m.group(1) else "[image]", text)
    if strip_images:
        text = _IMG.sub(lambda m: f"[image: {m.group(1)}]" if m.group(1) else "", text)
    if strip_links:
        text = _LINK.sub(r"\1", text)
    text = _TRAILING_WS.sub("", text)
    text = _MANY_BLANKS.sub("\n\n", text)
    return text.strip() + "\n"
