"""PPTX reading order, titles, lists, formatting, escapes and completeness (app/conv/pptx_md.py)."""

import re

from app.conv.markdown import clean_markdown
from app.conv.pptx_md import (
    PLAIN,
    Fmt,
    Item,
    Para,
    _inline,
    auto_label,
    column_headings,
    find_title,
    flatten,
    join_blocks,
    pair_markers,
    render_para,
    text_blocks,
)
from check_content import check_parts, compare

IN = 914400
W, H = 10 * IN, 7.5 * IN


def P(text, size=18.0, bold=False, bullet=None, level=0, mono=False):
    return Para(segs=[(text, PLAIN)], size=size, bold=bold, bullet=bullet, level=level, mono=mono)


_n = [0]


def T(x, y, w, h, *paras, kind="text"):
    """A text item at (x, y) inches, w x h inches."""
    _n[0] += 1
    return Item(kind, (x * IN, y * IN, (x + w) * IN, (y + h) * IN), _n[0], paras=list(paras))


def texts(items):
    return [it.text for it in items]


# ------------------------------------------------------------------ the sample deck

def convert(md, path):
    return clean_markdown(md.convert(str(path)).markdown)


def section(out, n):
    return out.split(f"<!-- Slide number: {n} -->\n")[1].split("<!-- Slide number:")[0].strip()


def test_slides_columns_title_and_credit(md, samples):
    s1 = section(convert(md, samples["pptx_slides"]), 1)
    assert s1 == (
        "# Pros and Cons of Remote Work\n\n"
        "## Pros\n\n- No commute\n- Flexible hours\n  - Core hours still apply\n\n"
        "## Cons\n\n- Isolation\n- Blurred boundaries\n\n"
        "Source: Remote Work Survey 2025, n = 1,200"
    )


def test_slides_marker_boxes_and_numbering(md, samples):
    s2 = section(convert(md, samples["pptx_slides"]), 2)
    assert s2 == (
        "# Setup Steps\n\n"
        "1. Install the CLI\n2. Run init in the project folder\n3. Configure the API key\n\n"
        "[Image: Architecture diagram]\n\n"
        "1. Check the version\n2. Open settings\n   - Advanced tab\n3. Save\n   - a) Option one\n   - b) Option two"
    )


def test_slides_formatting_code_and_escapes(md, samples):
    s3 = section(convert(md, samples["pptx_slides"]), 3)
    assert "Use **bold** and *italic* and ~~old~~ text; E = mc<sup>2</sup> and H<sub>2</sub>O." in s3
    assert "See [the docs](https://example.com/a_(b)) and run `npm test`." in s3
    assert "\\*not emphasis\\* and 5 * 3 and file_name_v2" in s3
    assert "\n\\# not a heading\n" in s3 and "\n1\\. not a list\n" in s3
    assert "\\<b>not html\\</b> & \\&amp;" in s3
    assert "```\ndef add(a, b):\n    return a + b\n\nprint(add(1, 2))\n```" in s3


def test_slides_group_alternate_content_smartart(md, samples):
    s4 = section(convert(md, samples["pptx_slides"]), 4)
    assert "Inside alternate content\n\nGrouped caption" in s4  # mc:AlternateContent inside a group
    assert "- Plan\n  - Design\n  - Build\n- Ship" in s4  # SmartArt nodes, nested as drawn
    assert "Name\n\nAlice\n\nRole\n\nEngineer\n\nTeam\n\nSearch" in s4  # key/value grid read by row


def test_slides_inherited_bullets_and_notes(md, samples):
    s5 = section(convert(md, samples["pptx_slides"]), 5)
    assert s5 == "# Agenda\n\n- Welcome\n  - Introductions\n- Roadmap\n\n## Notes:\n\nKeep it short."


def test_slides_no_content_lost(md, samples):
    out = convert(md, samples["pptx_slides"])
    r = compare(samples["pptx_slides"], out)
    assert not r["missing"] and not r["numbers_changed"]
    assert r["order"] >= 0.97
    p = check_parts(samples["pptx_slides"], out)
    assert not p["cells_missing"] and p["images_out"] >= p["images_src"]


def test_deck_title_slide_subtitle_not_bulleted(md, samples):
    out = convert(md, samples["pptx"])
    assert section(out, 1) == "# Product Roadmap 2026\n\nEngineering all-hands"


# ------------------------------------------------------------------ reading order

def test_columns_keep_heading_with_content():
    items = [
        T(0.5, 0.3, 9, 0.8, P("Title", 36)),
        T(5, 1.4, 4, 0.5, P("Right head", bold=True)),
        T(0.5, 1.4, 4, 0.5, P("Left head", bold=True)),
        T(0.5, 2.0, 4, 2, P("left body")),
        T(5, 2.0, 4, 2, P("right body")),
        T(0.5, 6.8, 9, 0.4, P("footer", 8)),
    ]
    assert texts(flatten(items)) == ["Title", "Left head", "left body", "Right head", "right body", "footer"]


def test_column_continues_below_a_side_picture():
    pic = T(6.5, 1.5, 2, 1, kind="picture")
    items = [T(0.5, 1.5 + k, 4, 0.6, P(f"row {k}")) for k in range(3)] + [pic]
    assert [it.text or "pic" for it in flatten(items)] == ["row 0", "row 1", "row 2", "pic"]


def test_full_width_row_ends_the_columns():
    items = [
        T(0.5, 1, 4, 1, P("a1")), T(5, 1, 4, 1, P("b1")),
        T(0.5, 3, 9, 1, P("wide")),
        T(0.5, 5, 4, 1, P("a2")), T(5, 5, 4, 1, P("b2")),
    ]
    assert texts(flatten(items)) == ["a1", "b1", "wide", "a2", "b2"]


def test_key_value_grid_reads_by_row():
    items = []
    for k, (a, b) in enumerate([("Name", "Alice"), ("Role", "Engineer")]):
        items += [T(0.5, 1 + k * 0.6, 2, 0.4, P(a)), T(3, 1 + k * 0.6, 3, 0.4, P(b))]
    assert texts(flatten(items)) == ["Name", "Alice", "Role", "Engineer"]


def test_grid_under_styled_headings_reads_by_column():
    items = [T(0.5, 1, 2, 0.4, P("Pros", bold=True)), T(3, 1, 2, 0.4, P("Cons", bold=True))]
    for k, (a, b) in enumerate([("Cheap", "Slow"), ("Fast", "Ugly")]):
        items += [T(0.5, 1.6 + k * 0.6, 2, 0.4, P(a)), T(3, 1.6 + k * 0.6, 2, 0.4, P(b))]
    assert texts(flatten(items)) == ["Pros", "Cheap", "Fast", "Cons", "Slow", "Ugly"]


def test_group_is_read_as_one_unit():
    g1 = Item("group", (0.5 * IN, 1 * IN, 4.5 * IN, 4 * IN), 90, children=[T(0.5, 1, 4, 1, P("g1 head")), T(0.5, 3, 4, 1, P("g1 body"))])
    g2 = Item("group", (5 * IN, 1 * IN, 9 * IN, 4 * IN), 91, children=[T(5, 1, 4, 1, P("g2 head")), T(5, 3, 4, 1, P("g2 body"))])
    assert texts(flatten([g2, g1])) == ["g1 head", "g1 body", "g2 head", "g2 body"]


def test_overlapping_boxes_fall_back_to_position():
    items = [T(1, 1.2, 4, 2, P("second")), T(1, 1, 4, 2, P("first"))]
    assert texts(flatten(items)) == ["first", "second"]


# ------------------------------------------------------------------ titles and subheadings

def test_title_found_when_clearly_largest():
    items = [T(0.5, 0.3, 9, 0.8, P("Big title", 36)), T(0.5, 1.5, 9, 3, P("body text here", 18))]
    assert find_title(items, H).text == "Big title"


def test_no_title_when_two_texts_are_equally_large():
    items = [T(0.5, 0.3, 4, 0.8, P("Left", 28)), T(5, 0.3, 4, 0.8, P("Right", 28)), T(0.5, 2, 9, 3, P("body", 16))]
    assert find_title(items, H) is None


def test_no_title_from_lower_half_or_long_text():
    assert find_title([T(0.5, 5, 9, 0.8, P("Low", 36)), T(0.5, 1, 9, 2, P("body"))], H) is None
    long = " ".join(["word"] * 25)
    assert find_title([T(0.5, 0.3, 9, 0.8, P(long, 36)), T(0.5, 2, 9, 2, P("body"))], H) is None


def test_title_placeholder_wins():
    t = T(0.5, 3, 9, 1, P("Placeholder title", 20))
    t.ph = "title"
    assert find_title([T(0.5, 0.3, 9, 0.8, P("Bigger", 40)), t], H) is t


def test_single_bold_line_is_not_a_subheading():
    items = [T(0.5, 1, 4, 0.5, P("Note", bold=True)), T(0.5, 1.6, 4, 2, P("text below"))]
    assert column_headings(items, None, H) == set()


def test_side_by_side_bold_lines_over_content_are_subheadings():
    a, b = T(0.5, 1, 4, 0.5, P("A", bold=True)), T(5, 1, 4, 0.5, P("B", bold=True))
    items = [a, b, T(0.5, 1.6, 4, 2, P("a text")), T(5, 1.6, 4, 2, P("b text"))]
    assert column_headings(items, None, H) == {id(a), id(b)}


# ------------------------------------------------------------------ lists

def test_numbering_continues_over_nested_items_and_restarts_after_text():
    auto = ("auto", "arabicPeriod", 1)
    paras = [
        P("one", bullet=auto), P("two", bullet=auto), P("sub", bullet=("char", "•"), level=1),
        P("three", bullet=auto), P("A paragraph."), P("again", bullet=auto),
    ]
    assert join_blocks(text_blocks(paras)) == "1. one\n2. two\n   - sub\n3. three\n\nA paragraph.\n\n1. again"


def test_numbering_start_and_schemes():
    assert auto_label("arabicParenR", 3) == "3)"
    assert auto_label("alphaUcPeriod", 2) == "B."
    assert auto_label("romanLcParenBoth", 4) == "(iv)"
    paras = [P("x", bullet=("auto", "arabicPeriod", 7)), P("y", bullet=("auto", "arabicPeriod", 7))]
    assert join_blocks(text_blocks(paras)) == "7. x\n8. y"
    assert join_blocks(text_blocks([P("x", bullet=("auto", "alphaLcParenR", 1))])) == "- a) x"


def test_marker_boxes_become_a_list():
    items = [T(0.5, 1 + k, 0.4, 0.4, P(str(k + 1))) for k in range(2)] + [T(1.1, 1 + k, 5, 0.5, P(f"step {k + 1}")) for k in range(2)]
    pair_markers(items, W)
    assert [(it.kind, it.marker, it.text) for it in items] == [("listitem", "1", "step 1"), ("listitem", "2", "step 2")]


def test_one_number_beside_text_is_not_a_list():
    items = [T(0.5, 1, 0.6, 0.6, P("5")), T(1.2, 1, 5, 0.6, P("years in business"))]
    pair_markers(items, W)
    assert [it.kind for it in items] == ["text", "text"]


def test_separate_numbered_lists_are_not_merged():
    blocks = [("li", "3. last of the first list", "a"), ("li", "1. first of the second", "b")]
    assert join_blocks(blocks) == "3. last of the first list\n\n<!-- -->\n\n1. first of the second"
    assert join_blocks([("li", "3. c", "a"), ("li", "4. d", "b")]) == "3. c\n\n4. d"


# ------------------------------------------------------------------ inline formatting and escapes

def test_overlapping_bold_and_italic_nest():
    assert _inline([("x", Fmt(b=True, i=True)), ("y", Fmt(i=True))]) == "***x**y*"
    assert _inline([("a ", Fmt(b=True)), ("b", PLAIN)]) == "**a** b"  # spaces stay outside markers


def test_escapes_only_where_markdown_would_change_the_text():
    for text, want in [
        ("# x", "\\# x"), ("1. x", "1\\. x"), ("- x", "\\- x"), ("> x", "\\> x"),
        ("*a*", "\\*a\\*"), ("5 * 3", "5 * 3"), ("snake_case", "snake_case"), ("a [b](c)", "a [b\\](c)"),
    ]:
        assert render_para(P(text)) == want, text


def test_list_item_text_is_escaped_too():
    assert join_blocks(text_blocks([P("1. inner", bullet=("char", "•"))])) == "- 1\\. inner"


def test_code_block_fence_longer_than_backticks_inside():
    paras = [P("```", mono=True), P("x = 1", mono=True)]
    assert join_blocks(text_blocks(paras)) == "````\n```\nx = 1\n````"


def test_line_breaks_inside_a_paragraph_are_kept():
    p = Para(segs=[("one", PLAIN), ("\n", PLAIN), ("# two", PLAIN)])
    assert render_para(p) == "one\\\n\\# two"


def test_small_text_is_never_filtered():
    items = [T(0.5, 0.3, 9, 0.8, P("Title", 40)), T(0.5, 2, 9, 2, P("Body", 18)), T(0.5, 7, 3, 0.2, P("Photo: J. Doe", 6))]
    leaves = flatten(items)
    assert "Photo: J. Doe" in texts(leaves)
    assert re.search("Photo", join_blocks([b for it in leaves for b in text_blocks(it.paras)]))


def test_falls_back_to_markitdown_on_unexpected_errors(md, samples, monkeypatch):
    import app.conv.converters as conv

    def boom(stream):
        raise ValueError("unexpected layout")

    monkeypatch.setattr(conv, "pptx_to_markdown", boom)
    out = convert(md, samples["pptx"])
    assert "Product Roadmap 2026" in out and "|Search|Asha|Done|" in out


# ------------------------------------------------------------------ separate marker and text boxes, two columns

def _box(slide, x, y, w, text, size=14, bold=False):
    from pptx.util import Pt

    tb = slide.shapes.add_textbox(Pt(x), Pt(y), Pt(w), Pt(19))
    run = tb.text_frame.paragraphs[0].add_run()
    run.text, run.font.size, run.font.bold = text, Pt(size), bold
    return tb


def test_marker_boxes_in_overlapping_columns_nest_by_indent(md, tmp_path):
    # every marker, number and text is its own box; the left column's boxes are far wider than
    # their text and reach into the right column; two numbered lists (1, 2, 3 and a nested 1, 2)
    from pptx import Presentation
    from pptx.util import Pt

    prs = Presentation()
    prs.slide_width, prs.slide_height = Pt(960), Pt(540)
    s = prs.slides.add_slide(prs.slide_layouts[6])
    _box(s, 54, 60, 906, "Two Lists", size=26, bold=True)
    _box(s, 54, 220, 528, "Left Group", size=16, bold=True)
    _box(s, 504, 228, 456, "Right Group", size=16, bold=True)
    left = [(0, "First root", 254), (1, "Child one", 279), (2, "Leaf a", 302), (2, "Leaf b", 321), (1, "Child two", 344), (0, "Second root", 370)]
    for lv, text, y in left:
        x = 72 + 18 * lv
        _box(s, x - 6, y - 2, 6, "•○▪"[lv])
        _box(s, x, y, 480 - 18 * lv, text)
    right = [(0, "1.", "Read the file", 262), (1, "1.", "Parse parts", 287), (1, "2.", "Drop styles", 310), (0, "2.", "Tidy spaces", 336), (0, "3.", "Write output", 362)]
    for lv, num, text, y in right:
        x = 522 + 18 * lv
        _box(s, x - 10, y - 2, 10, num)
        _box(s, x, y, 438 - 18 * lv, text)
    prs.save(tmp_path / "lists.pptx")
    out = section(convert(md, tmp_path / "lists.pptx"), 1)
    assert out.endswith(
        "**Left Group**\n\n"
        "- First root\n  - Child one\n    - Leaf a\n    - Leaf b\n  - Child two\n- Second root\n\n"
        "**Right Group**\n\n"
        "1. Read the file\n   1. Parse parts\n   2. Drop styles\n2. Tidy spaces\n3. Write output"
    )


def test_repeated_numbers_at_one_indent_are_not_a_list():
    # "1" beside every row of a grid: not a numbered list
    items = [T(0.5, 1 + k, 0.4, 0.4, P("1")) for k in range(3)] + [T(1.1, 1 + k, 5, 0.5, P(f"row {k}")) for k in range(3)]
    pair_markers(items, W)
    assert all(it.kind == "text" for it in items)


def test_a_wide_box_below_side_by_side_columns_still_ends_them():
    # the wide box's text is short, but the box spans the slide: it is not part of the left column
    items = [
        T(0.5, 1, 4, 0.5, P("left a")), T(6, 1, 2, 1.2, P("right")),
        T(0.5, 1.6, 4, 0.5, P("left b")),
        T(0.5, 3.5, 8, 2, P("below")),
    ]
    for it in items:
        it.ink = (it.box[0], it.box[0] + 1.2 * IN)
    assert texts(flatten(items)) == ["left a", "left b", "right", "below"]
