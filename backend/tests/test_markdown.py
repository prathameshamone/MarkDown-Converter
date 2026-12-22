"""Problem 1 (tables) and 4 (bloat/escapes): shared helpers. Mirrors extension/test/markdown.test.mjs."""

import re

import pytest

from app.conv.markdown import (
    HSPAN,
    cell_text,
    clean_markdown,
    escape_inline,
    escape_text,
    line_start_escape_index,
    meaningful_alt,
    placeholder,
    render_table,
    tidy_markdown,
    unwrap_strong,
)


@pytest.mark.parametrize("s", ["file_name_v2.txt", "5 * 3 = 15", "see [ref] here", "-4.5", "100% done", "C# and F#", "a ~ b", "x < 3", "AT&T"])
def test_no_unnecessary_escapes(s):
    assert escape_inline(s) == s


@pytest.mark.parametrize(
    "src,out",
    [
        ("*bold*", r"\*bold\*"),
        ("__init__", r"\_\_init\_\_"),
        ("[a](b)", r"[a\](b)"),
        ("<tag>", r"\<tag>"),
        ("&copy;", r"\&copy;"),
        ("use `x`", r"use \`x\`"),
        ("C:\\path\\*", "C:\\path\\\\\\*"),
        ("~~gone~~", r"\~\~gone\~\~"),
    ],
)
def test_escapes_what_would_render(src, out):
    assert escape_inline(src) == out


def test_line_start_escapes():
    assert escape_text("1. Not a list") == r"1\. Not a list"
    assert escape_text("# not a heading") == r"\# not a heading"
    assert escape_text("- dash") == r"\- dash"
    assert escape_text("* star") == r"\* star"
    assert escape_text("> quote") == r"\> quote"
    assert escape_text("---") == r"\---"
    assert escape_text("Total 1. ok") == "Total 1. ok"
    assert escape_text("2024 - 2025") == "2024 - 2025"
    assert line_start_escape_index("-4.5") == -1
    assert line_start_escape_index("3.5 kg") == -1


def test_cell_text():
    assert cell_text("a\n\nb") == "a<br>b"
    assert cell_text("a\\\nb") == "a<br>b"
    assert cell_text("a  \nb") == "a<br>b"
    assert cell_text("A|B") == r"A\|B"
    assert cell_text(r"A\|B") == r"A\|B"
    assert cell_text("  spaced   out  ") == "spaced out"


def test_render_table_one_line_per_row_single_divider():
    md = render_table([["H1", "H2", "H3"], ["a", "b"], ["c", "d", "e", "f"]])
    lines = md.split("\n")
    assert len(lines) == 4
    assert sum(bool(re.fullmatch(r"\|(-+\|)+", x)) for x in lines) == 1
    assert len({len(re.split(r"(?<!\\)\|", x)) for x in lines}) == 1


def test_render_table_empty_cells_rows_columns():
    assert render_table([["A", "", "B"], ["", "", ""], ["1", "", ""]]) == "|A|B|\n|---|---|\n|1||"


def test_render_table_merged_header_rows():
    md = render_table([["Sensor", "Temp", HSPAN], ["Sensor", "Min", "Max"], ["S-1", "wide", HSPAN]], header_rows=2)
    assert md == "|Sensor|Temp / Min|Temp / Max|\n|---|---|---|\n|S-1|wide||"


def test_render_table_without_header_and_bold_header():
    assert render_table([["**Region**", "**Q1**"], ["North", "1"]], header_rows=0) == "|Region|Q1|\n|---|---|\n|North|1|"
    assert render_table([]) == ""
    assert render_table([["", ""]]) == ""


@pytest.mark.parametrize("alt", ["", "image", "Picture 3", "IMG_4411.jpg", "image.png", "Content Placeholder 2", "  "])
def test_placeholder_generic_alt(alt):
    assert placeholder("Image", alt) == "[Image not converted]"
    assert meaningful_alt(alt) == ""


def test_placeholder_meaningful_alt():
    assert placeholder("Image", "Map of sites") == "[Image: Map of sites]"
    assert placeholder("Chart", "Sales [2024]") == r"[Chart: Sales \[2024\]]"


def test_unwrap_strong():
    assert unwrap_strong("**Title**") == "Title"
    assert unwrap_strong("**a** and **b**") == "**a** and **b**"


def test_tidy_never_touches_code():
    src = "# T\n\n\n\nsome   text  \nnext\u00a0line\n\n```\na    b\n\n\n  c  \n```\n\n\n- item\n  - nested\n"
    assert tidy_markdown(src) == "# T\n\nsome text\\\nnext line\n\n```\na    b\n\n\n  c  \n```\n\n- item\n  - nested\n"
    assert tidy_markdown("a  `x   y`  b\n") == "a `x   y` b\n"


def test_tidy_keeps_indented_code():
    assert tidy_markdown("text\n\n    x  =  1\n    y  =  2\n\nafter   x\n") == "text\n\n    x  =  1\n    y  =  2\n\nafter x\n"
    assert tidy_markdown("- a\n    - b  c\n") == "- a\n    - b c\n"


def test_clean_markdown_base64_and_strip_options():
    assert clean_markdown("![Logo](data:image/png;base64,AAAA)") == "[Image not converted]\n"
    assert clean_markdown("![Map](https://x/y.png) [docs](https://d)", strip_images=True, strip_links=True) == "[Image: Map] docs\n"
    assert clean_markdown("```\n![x](data:a,b)\n```") == "```\n![x](data:a,b)\n```\n"
