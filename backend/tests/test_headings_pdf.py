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
    # headings here use a larger font, so a bold body-size line is a label, not a heading
    assert infer_headings([p("Title", 18, True), BODY, p("Key Findings", 11, True), BODY, BODY]) == [1, 0, 0, 0, 0]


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


def test_repeated_text_in_page_margins_is_not_a_heading():
    def m(text, size=16):
        return {**p(text, size), "margin": True}

    blocks = [m("Company Report"), BODY, m("Company Report"), BODY, m("Company Report"), BODY]
    assert infer_headings(blocks, repeat_guard=True) == [0] * 6  # PDF: a running header


def test_repeated_section_titles_in_the_body_stay_headings():
    # problem 4: "1. Aim" / "References" repeat once per practical; they are not running headers
    blocks = [p("1. Aim", 14, True), BODY, p("1. Aim", 14, True), BODY, p("1. Aim", 14, True), BODY, p("References", 14, True), BODY]
    assert infer_headings(blocks, repeat_guard=True) == [1, 0, 1, 0, 1, 0, 1, 0]
    assert infer_headings(blocks) == [1, 0, 1, 0, 1, 0, 1, 0]  # DOCX: no guard at all


def test_repeated_text_in_different_sizes_is_a_figure_label():
    blocks = [p("Layer Label", 16), BODY, p("Layer Label", 19.5), BODY, p("Layer Label", 18), BODY]
    assert infer_headings(blocks, repeat_guard=True) == [0] * 6


def test_pdf_superscripts_and_markers():
    items = [
        it("Cost is 10", 50, 100), it("20", 105.5, 96.5, 7), it(" FLOPs per step.", 113, 100),
        it("Ada Lovelace", 50, 130), it("∗", 116.5, 126, 7), it("Analytical Engines Ltd", 50, 143),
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


# ---- consistency: siblings share a level, numbering sets nesting, no bold labels


def test_numbered_and_unnumbered_siblings():
    blocks = [p("Abstract", 14, True), BODY, p("1 Introduction", 14, True), BODY, p("1.1 Scope", 12, True), BODY, p("References", 14, True), BODY]
    assert infer_headings(blocks) == [1, 0, 1, 0, 2, 0, 1, 0]


def test_numbering_sets_nesting_despite_font_size():
    blocks = [
        p("1 Alpha", 14, True), BODY, p("1.1 Beta", 12, True), BODY, p("1.2 Gamma", 13, True), BODY,
        p("1.2.1 Delta", 12, True), BODY, p("2 Epsilon", 14, True), BODY,
    ]
    assert infer_headings(blocks) == [1, 0, 2, 0, 2, 0, 3, 0, 1, 0]


def test_long_numbered_heading_kept():
    long = "3.1 Regional results of the customer satisfaction survey for the northern sales region"
    blocks = [p("3 Results", 14, True), BODY, p(long, 12, True), BODY, p("3.2 Costs", 12, True), BODY]
    assert infer_headings(blocks) == [1, 0, 2, 0, 2, 0]


def test_styled_headings_anchor_levels():
    def styled(text, level, size):
        return {"text": text, "size": size, "bold": True, "kind": "heading", "level": level}

    same = [styled("Overview", 1, 14), BODY, p("1 Scope", 14, True), BODY, p("1.1 Detail", 12, True), BODY]
    assert infer_headings(same) == [1, 0, 1, 0, 2, 0]
    below = [styled("Report", 1, 20), BODY, p("Scope", 14, True), BODY, p("Method", 14, True), BODY]
    assert infer_headings(below) == [1, 0, 2, 0, 2, 0]


def test_bold_lines_are_headings_without_larger_headings():
    assert infer_headings([p("Background", 11, True), BODY, p("Method", 11, True), BODY, BODY]) == [1, 0, 1, 0, 0]


def test_labels_never_headings():
    blocks = [
        p("Title", 18, True), BODY, p("Note:", 11, True), BODY, p("Owner", 11, True, "cell"), BODY,
        p("First step", 11, True, "li"), BODY, p("A bold line that is much too long to be any kind of heading here", 11, True), BODY,
    ]
    assert infer_headings(blocks) == [1] + [0] * 9


def test_pdf_plain_weight_number_before_bold_title():
    body = "Body text that is long enough to be the dominant size on the page, and ends."
    items = [
        it("Title of the paper", 50, 60, 18, True), it(body, 50, 90),
        it("3.3", 50, 120, 11, False), it("Staffing", 75, 120, 11, True), it(body, 50, 140),
    ]
    out = layout_to_markdown([{"items": items, "images": 0}])
    assert "## 3.3 Staffing" in out


def test_title_series_one_level():
    blocks = [
        p("Report", 22, True), BODY,
        p("Unit 1: Basics", 16, True), BODY, p("Unit 2: Tools", 16, True), BODY,
        p("Unit 3: Practice", 14, True), BODY, p("Unit 4: Review", 11, True), BODY,
    ]
    assert infer_headings(blocks) == [1, 0, 2, 0, 2, 0, 2, 0, 2, 0]


def test_numbering_restart_nests_under_titles():
    blocks = [
        p("Unit 1", 12, True), BODY, p("1. Aim", 12, True), BODY, p("2. Method", 12, True), BODY, p("2.1 Setup", 11, True), BODY, p("References", 12, True), BODY,
        p("Unit 2", 12, True), BODY, p("1. Aim", 12, True), BODY, p("2. Method", 12, True), BODY, p("References", 12, True), BODY,
    ]
    assert infer_headings(blocks) == [1, 0, 2, 0, 2, 0, 3, 0, 2, 0, 1, 0, 2, 0, 2, 0, 2, 0]


def test_label_series_not_promoted():
    blocks = [p("Title", 18, True), BODY, p("Step 1: mix the flour.", 11, True), BODY, p("Step 2: add water.", 11, True), BODY]
    assert infer_headings(blocks) == [1, 0, 0, 0, 0, 0]


# ------------------------------------------------------------------ PDF regressions (problems 1-6)

def page(items, rules=None, images=None, top=0.0, bottom=800.0):
    pg = {"items": items, "images": len(images or []), "rules": rules or [], "top": top, "bottom": bottom}
    if images is not None:
        pg["image_boxes"] = images
    return pg


def grid(xs, ys):
    """Borders of a full grid: horizontal rules at ys, vertical rules at xs."""
    return [{"x0": xs[0], "y0": y, "x1": xs[-1], "y1": y} for y in ys] + [{"x0": x, "y0": ys[0], "x1": x, "y1": ys[-1]} for x in xs]


def test_space_items_wider_than_the_column_gap_keep_cells_in_one_row():
    # problem 1: a space item is not text; it must not move the line's right edge past the next cell
    space = lambda x, y: {"str": " ", "x": x, "y": y, "w": 300, "size": 11, "bold": False}
    items = [it("Basis", 60, 100), space(88, 100), it("Job (Employment)", 200, 100),
             it("Income", 60, 119), space(94, 119), it("Fixed salary", 200, 119)]
    assert layout_to_markdown([page(items)]) == "|Basis|Job (Employment)|\n|---|---|\n|Income|Fixed salary|"


def test_bordered_table_with_wrapped_vertically_centred_cells():
    # problem 2: cells arrive one by one; the right cell is centred, so y goes back up within a row
    items = [
        it("Table 0.1: Master assumptions", 50, 90),
        it("Item", 60, 115, bold=True), it("Value", 260, 115, bold=True),
        it("Average clients per month", 60, 136), it("(Year 1 / 2 / 3)", 60, 150), it("6 / 10 / 14", 260, 143),
        it("Payback", 60, 175), it("About 14 to 15 months", 260, 175),
        it("Text after the table.", 50, 210),
    ]
    out = layout_to_markdown([page(items, grid([50, 250, 500], [100, 120, 160, 182]))])
    assert out == (
        "Table 0.1: Master assumptions\n\n|Item|Value|\n|---|---|\n"
        "|Average clients per month (Year 1 / 2 / 3)|6 / 10 / 14|\n|Payback|About 14 to 15 months|\n\n"
        "Text after the table."
    )


def test_merged_bordered_cell_is_written_once():
    rules = grid([50, 150, 250, 350], [100, 120, 140])
    rules = [r for r in rules if not (r["x0"] == r["x1"] == 250)] + [{"x0": 250, "y0": 100, "x1": 250, "y1": 120}]
    items = [it("A", 60, 115), it("B", 160, 115), it("C", 260, 115), it("x", 60, 135), it("spans two", 160, 135)]
    assert layout_to_markdown([page(items, rules)]) == "|A|B|C|\n|---|---|---|\n|x|spans two||"


def test_boxes_around_text_or_figures_are_not_tables():
    box = grid([40, 560], [90, 200])
    text = [it("A boxed note that is an ordinary paragraph of text.", 50, 110), it("It continues here.", 50, 124)]
    assert "|" not in layout_to_markdown([page(text, box)])
    figure = grid([40, 560], [90, 300, 330])  # image area above, caption row below: one column
    assert "|" not in layout_to_markdown([page([it("Figure 1: Caption.", 50, 320)], figure, images=[(95, 295)])])


def test_rules_between_row_groups_fall_back_to_aligned_columns():
    # rules only between groups: one ruled "cell" holds several rows; read by aligned columns instead
    rules = grid([50, 200, 350], [100, 120, 170])
    items = [it("Name", 60, 115), it("Score", 210, 115), it("Ann", 60, 138), it("90", 210, 138), it("Bob", 60, 157), it("85", 210, 157)]
    out = layout_to_markdown([page(items, rules)])
    assert out == "|Name|Score|\n|---|---|\n|Ann|90|\n|Bob|85|"


def test_bullets_become_list_items_not_table_rows():
    # problem 3: the gap after the glyph is not a column; wrapped lines join their bullet
    items = [
        it("Traits of an entrepreneur:", 50, 80),
        it("•", 65, 100), it("Innovation: creating something new or improving", 86, 100), it("what already exists.", 79, 114),
        it("•", 65, 132), it("Risk-taking: investing time and money.", 86, 132),
        it("•", 85, 150), it("A nested point.", 100, 150),
        it("Back to body text after the list.", 50, 175),
    ]
    assert layout_to_markdown([page(items)]) == (
        "Traits of an entrepreneur:\n\n"
        "- Innovation: creating something new or improving what already exists.\n"
        "- Risk-taking: investing time and money.\n  - A nested point.\n\n"
        "Back to body text after the list."
    )


def test_numbered_items_keep_the_source_numbers():
    # source numbering is kept as is, even when it skips (1, 2, 3 where 2, 4, 7 belonged)
    items = [
        it("1.", 61, 100), it("First step of the plan.", 79, 100),
        it("3.", 61, 118), it("Third step, numbered as in the source.", 79, 118),
        it("Between the lists.", 50, 136),
        it("1.", 61, 160), it("Set apart by a wide gap.", 90, 160),
        it("1. Atal Mission and AIC The mission is", 61, 182), it("a programme with a hanging indent.", 79, 196),
        it("A paragraph.", 50, 220),
        it("1. A sentence that starts with a number.", 50, 240),
    ]
    out = layout_to_markdown([page(items)])
    assert out == (
        "1. First step of the plan.\n3. Third step, numbered as in the source.\n\nBetween the lists.\n\n"
        "1. Set apart by a wide gap.\n1. Atal Mission and AIC The mission is a programme with a hanging indent.\n\n"
        "A paragraph.\n\n1\\. A sentence that starts with a number."
    )


def _report_pages(n, footer=True):
    pages = []
    for k in range(1, n + 1):
        items = [
            it(f"Practical No. {k}: Topic {k}", 50, 60, 16, True),
            it("1. Aim", 50, 90, 13, True), it("Ordinary body text that explains the aim of the practical.", 50, 110),
            it("A second paragraph about the aim, with more ordinary words.", 50, 135),
            it("2. Introduction", 50, 165, 13, True), it("More ordinary body text for the introduction part.", 50, 185),
            it("Another paragraph of the introduction that ends here.", 50, 210),
        ]
        if footer:
            items.append(it(f"Studio | Journal | Page {k}", 50, 780, 9))
        pages.append(page(items))
    return pages


def test_running_footers_removed_and_repeated_sections_are_headings():
    # problems 4 and 5: the footer repeats in the bottom margin; "1. Aim" repeats in the body
    out = layout_to_markdown(_report_pages(5))
    assert "Page" not in out
    assert out.count("Studio | Journal") == 1 and out.endswith("\n\n(page footer) Studio | Journal")  # once, no page number
    heads = [x for x in out.split("\n") if x.startswith("#")]
    assert heads == [h for k in range(1, 6) for h in (f"# Practical No. {k}: Topic {k}", "## 1. Aim", "## 2. Introduction")]


def test_each_version_of_a_running_header_is_kept_once_without_page_numbers():
    pages = []
    for k in range(1, 9):
        unit = 1 if k <= 4 else 2
        pages.append(page([
            it(f"Unit {unit} | Physics 400100", 50, 30, 9),
            it(f"Body text of page {k}, which goes on for a while.", 50, 200),
            it(f"Page {k} of 8", 50, 780, 9),
            it(str(k), 300, 800, 9),
        ]))
    out = layout_to_markdown(pages)
    assert out.startswith("(page header) Unit 1 | Physics 400100\n\n(page header) Unit 2 | Physics 400100\n\n")
    assert "Page" not in out and "of 8" not in out and "(page footer)" not in out  # only page numbers there
    assert out.count("Body text of page") == 8


def test_running_footer_does_not_split_a_table_across_pages():
    head = ["Basis", "Job", "Venture"]
    a_items, a_rules = _table_page([head, ["Income", "Fixed salary", "Variable"], ["Risk", "Low", "High"]], 600)
    b_items, b_rules = _table_page([head, ["Growth", "Promotion", "Depends"]], 50)
    foot = lambda k: it(f"Course 400100 - {k}", 50, 790, 9)
    pages = [page([it("Body before the table.", 50, 300)] + a_items + [foot(1)], a_rules),
             page(b_items + [it("Body after.", 50, 200), foot(2)], b_rules)]
    pages += [page([it(f"More body {k}.", 50, 200), foot(k)]) for k in (3, 4)]
    out = layout_to_markdown(pages)
    assert "|Risk|Low|High|\n|Growth|Promotion|Depends|" in out
    assert out.endswith("More body 4.\n\n(page footer) Course 400100")


def test_short_documents_keep_their_footers():
    assert layout_to_markdown(_report_pages(3)).count("Page") == 3


def test_section_title_at_the_top_of_every_page_is_kept():
    # same words at the same height on every page, but larger/bold: a heading, never a header
    out = layout_to_markdown(_report_pages(6, footer=False))
    assert out.count("Practical No.") == 6 and out.count("## 1. Aim") == 6


def test_repeated_body_text_is_not_a_footer():
    pages = [page([it("Body line one of the page.", 50, 100), it("Same sentence in every page body.", 50, 400)]) for _ in range(5)]
    assert layout_to_markdown(pages).count("Same sentence in every page body.") == 5


def _table_page(rows, y0, ys_step=20, xs=(50, 200, 350, 500)):
    items = []
    for r, row in enumerate(rows):
        for c, v in enumerate(row):
            if v:
                items.append(it(v, xs[c] + 8, y0 + r * ys_step + 15))
    ys = [y0 + r * ys_step for r in range(len(rows) + 1)]
    return items, grid(list(xs), ys)


def test_table_continued_on_next_page_is_one_table():
    # problem 6: repeated header dropped; a row split by the page break is joined
    head = ["Basis", "Job", "Venture"]
    a_items, a_rules = _table_page([head, ["Income", "Fixed salary", "Variable"], ["Risk", "Low", "High"]], 700)
    b_items, b_rules = _table_page([head, ["", "", "and uncertain"], ["Growth", "Promotion", "Depends"]], 50)
    pages = [page([it("Body before the table.", 50, 680)] + a_items, a_rules), page(b_items + [it("Body after.", 50, 140)], b_rules)]
    assert layout_to_markdown(pages) == (
        "Body before the table.\n\n|Basis|Job|Venture|\n|---|---|---|\n|Income|Fixed salary|Variable|\n"
        "|Risk|Low|High and uncertain|\n|Growth|Promotion|Depends|\n\nBody after."
    )


def test_tables_are_not_joined_across_pages_when_something_lies_between_or_columns_differ():
    head = ["Basis", "Job", "Venture"]
    a_items, a_rules = _table_page([head, ["Income", "Fixed", "Variable"]], 700)
    b_items, b_rules = _table_page([head, ["Growth", "Promotion", "Depends"]], 50)
    between = [page(a_items, a_rules), page([it("A paragraph between.", 50, 30)] + b_items, b_rules)]
    assert dividers(layout_to_markdown(between)) == 2
    c_items, c_rules = _table_page([["One", "Two"], ["1", "2"]], 50, xs=(50, 300, 500))
    assert dividers(layout_to_markdown([page(a_items, a_rules), page(c_items, c_rules)])) == 2


def dividers(md):
    return sum(1 for x in md.split("\n") if x.startswith("|---"))
