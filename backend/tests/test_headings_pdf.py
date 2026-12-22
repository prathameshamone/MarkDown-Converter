"""Problem 2 (heading inference) and PDF layout. Mirrors headings.test.mjs / pdf-layout.test.mjs."""

from app.conv.headings import infer_headings
from app.conv.pdf import layout_to_markdown


def p(text, size=11, bold=False, kind="p"):
    return {"text": text, "size": size, "bold": bold, "kind": kind}


BODY = p("Ordinary body text that goes on for a while and ends with a full stop.")


def test_levels_by_size_then_numbering():
    blocks = [p("Report Title", 20, True), BODY, p("1. Introduction", 14, True), BODY, p("1.1 Background", 12, True), BODY, p("2. Results", 14, True), BODY]
    assert infer_headings(blocks) == [1, 0, 2, 0, 3, 0, 2, 0]


def test_ordinary_bold_is_not_heading():
    blocks = [BODY, p("Important: report incidents within 24 hours.", 11, True), BODY, p("Note:", 11, True), BODY,
              p("This bold line is far too long to be a heading because it has many many words", 11, True), BODY]
    assert infer_headings(blocks) == [0] * 7


def test_bold_line_at_body_size_is_lowest_level():
    assert infer_headings([p("Title", 18, True), BODY, p("Key Findings", 11, True), BODY, BODY]) == [1, 0, 2, 0, 0]


def test_lists_cells_last_block_never_headings():
    blocks = [p("Big List Item", 16, True, "li"), BODY, p("Cell", 16, True, "cell"), BODY, p("Trailing Bold", 16, True)]
    assert infer_headings(blocks) == [0] * 5


def test_bold_common_disables_bold_only():
    blocks = [p("Alpha", 11, True), p("Beta text here", 11, True), p("Gamma", 11, True), BODY, p("Delta", 11, True), BODY]
    assert infer_headings(blocks) == [0] * 6


def test_plain_numbered_lines_not_headings():
    assert infer_headings([BODY, p("2.1 Scope of work"), BODY, p("3.5 kg of material"), BODY]) == [0] * 5


def it(s, x, y, size=11, bold=False):
    return {"str": s, "x": x, "y": y, "w": len(s) * size * 0.5, "size": size, "bold": bold}


def test_pdf_table_rows():
    rows = [["Site", "Units", "Shrinkage"], ["Leeds", "12,400", "0.6%"], ["Bristol", "9,850", "1.1%"], ["Glasgow", "7,020", ""]]
    items = [it("Body text before the table.", 50, 80)]
    for k, r in enumerate(rows):
        for j, c in enumerate(r):
            if c:
                items.append(it(c, 60 + j * 70, 100 + k * 19, 11, k == 0))
    items.append(it("Body text after the table.", 50, 100 + 4 * 19 + 25))
    assert layout_to_markdown([{"items": items, "images": 0}]) == (
        "Body text before the table.\n\n|Site|Units|Shrinkage|\n|---|---|---|\n|Leeds|12,400|0.6%|\n|Bristol|9,850|1.1%|\n|Glasgow|7,020||\n\nBody text after the table."
    )


def test_pdf_wrapped_cell_and_paragraphs_and_headings():
    items = [it("Item", 60, 100), it("Notes", 160, 100), it("Alpha", 60, 120), it("first part of", 160, 120), it("the note", 160, 132), it("Beta", 60, 152), it("short", 160, 152)]
    assert layout_to_markdown([{"items": items, "images": 0}]) == "|Item|Notes|\n|---|---|\n|Alpha|first part of the note|\n|Beta|short|"
    items = [it("Audit Report", 50, 60, 22, True), it("The first line of a paragraph that", 50, 100), it("continues here.", 50, 113),
             it("1. Inventory", 50, 150, 15, True), it("1. This line starts with a number.", 50, 180), it("A well-", 50, 210), it("known effect.", 50, 223)]
    assert layout_to_markdown([{"items": items, "images": 0}]) == (
        "# Audit Report\n\nThe first line of a paragraph that continues here.\n\n## 1. Inventory\n\n1\\. This line starts with a number.\n\nA well-known effect."
    )


def test_pdf_images_and_prose_columns():
    out = layout_to_markdown([{"items": [it("Caption text.", 50, 100)], "images": 1}, {"items": [it("Next page.", 50, 100)], "images": 2}])
    assert out == "Caption text.\n\n[Image not converted]\n\nNext page.\n\n[2 images not converted]"
    long = "a sentence of ordinary prose that is long enough to be a column of text in a page"
    items = [it(long, 50, 100, 9), it(long, 320, 100, 9), it(long, 50, 112, 9), it(long, 320, 112, 9)]
    assert "|" not in layout_to_markdown([{"items": items, "images": 0}])


def test_repeated_text_never_heading():
    blocks = [p("Layer Label", 16), BODY, p("Layer Label", 16), BODY, p("Layer Label", 16), BODY]
    assert infer_headings(blocks) == [0] * 6


def test_pdf_superscripts_and_markers():
    items = [
        it("Cost is 10", 50, 100), it("20", 105.5, 96.5, 7), it(" FLOPs per step.", 113, 100),
        it("Ada Lovelace", 50, 130, 11, True), it("∗", 116.5, 126, 7), it("Analytical Engines Ltd", 50, 143),
    ]
    assert layout_to_markdown([{"items": items, "images": 0}]) == "Cost is 10^20 FLOPs per step.\n\nAda Lovelace∗ Analytical Engines Ltd"


def test_pdf_line_starting_with_marker_joins_paragraph():
    items = [it("1", 50, 96, 7), it("Footnote text that wraps onto", 54, 100), it("a second line.", 50, 113)]
    assert layout_to_markdown([{"items": items, "images": 0}]) == "1Footnote text that wraps onto a second line."


def test_pdf_rotated_text_kept_not_heading():
    body = "Body text that is long enough to be the dominant size on the page."
    items = [it(body, 50, 100), {**it("arXiv:1234.5678 [cs.CL] 2 Aug", 20, 300, 20), "rotated": True}, it(body, 50, 113)]
    assert layout_to_markdown([{"items": items, "images": 0}]) == f"{body}\n\narXiv:1234.5678 [cs.CL] 2 Aug\n\n{body}"


def test_pdf_numbered_headings_not_table():
    items = [
        it("5", 50, 100, 14, True), it("Training", 70, 100, 14, True),
        it("This section describes the training.", 50, 120),
        it("5.1", 50, 140, 11, True), it("Data", 80, 140, 11, True),
        it("We trained on data.", 50, 160),
    ]
    md = layout_to_markdown([{"items": items, "images": 0}])
    assert md == "# 5 Training\n\nThis section describes the training.\n\n## 5.1 Data\n\nWe trained on data."


def test_pdf_table_needs_two_filled_rows():
    items = [it("Some text", 50, 100), it("x", 200, 100), it("Heading", 50, 113)]
    assert "|" not in layout_to_markdown([{"items": items, "images": 0}])


def test_pdf_words_split_by_font_change_are_not_spaced():
    # pdfplumber splits words where the font changes (digits and "." in different math fonts)
    items = [{**it("β2 = 0", 50, 100), "word": True}, {**it(".", 83, 100), "word": True}, {**it("98 and more.", 88.5, 100), "word": True}]
    assert layout_to_markdown([{"items": items, "images": 0}]) == "β2 = 0.98 and more."
