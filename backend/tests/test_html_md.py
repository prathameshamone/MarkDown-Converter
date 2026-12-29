"""HTML -> Markdown on the server. Mirrors extension/test/html.test.mjs."""

import re

from app.conv.html_md import HIDDEN_MARK, html_to_markdown
from app.conv.markdown import clean_markdown


def md(html: str) -> str:
    return clean_markdown(html_to_markdown(html)).strip()


def dividers(s: str) -> int:
    return sum(bool(re.fullmatch(r"\|(-+\|)+", x)) for x in s.split("\n"))


def test_multiline_cells_stay_on_one_line():
    out = md("<table><tr><th>A</th><th>B</th></tr><tr><td><p>one</p><p>two</p></td><td>x<br>y</td></tr></table>")
    assert out == "|A|B|\n|---|---|\n|one<br>two|x<br>y|"


def test_multirow_thead_single_header_and_divider():
    out = md(
        """<table><thead>
        <tr><th rowspan="2">Sensor</th><th colspan="2">Temp</th></tr>
        <tr><th>Min</th><th>Max</th></tr></thead>
        <tbody><tr><td>S1</td><td>1</td><td>2</td></tr><tr><td>S2</td><td>3</td><td>4</td></tr></tbody></table>"""
    )
    assert out == "|Sensor|Temp / Min|Max|\n|---|---|---|\n|S1|1|2|\n|S2|3|4|"
    assert dividers(out) == 1


def test_rowspan_and_colspan():
    out = md(
        """<table><tr><th>K</th><th>A</th><th>B</th></tr>
        <tr><td rowspan="2">East</td><td colspan="2">closed</td></tr>
        <tr><td>1</td><td>2</td></tr></table>"""
    )
    assert out == "|K|A|B|\n|---|---|---|\n|East|closed||\n||1|2|"


def test_no_empty_header_row_for_td_only_tables():
    out = md("<table><tr><td><strong>Site</strong></td><td>Lead</td></tr><tr><td>Harbor</td><td>J. Ortiz</td></tr></table>")
    assert out == "|Site|Lead|\n|---|---|\n|Harbor|J. Ortiz|"


def test_pipes_empty_and_ragged_rows():
    out = md("<table><tr><th>A</th><th>B</th><th>C</th></tr><tr><td>A|B</td><td></td></tr><tr><td>x</td><td>y</td><td>z</td></tr></table>")
    assert out == "|A|B|C|\n|---|---|---|\n|A\\|B|||\n|x|y|z|"


def test_caption_and_single_column_tables():
    assert md("<table><caption>Table 2: Readings</caption><tr><th>A</th><th>B</th></tr><tr><td>1</td><td>2</td></tr></table>") == (
        "Table 2: Readings\n\n|A|B|\n|---|---|\n|1|2|"
    )
    assert md("<table><tr><td><p>Intro</p><p>More text</p></td></tr></table>") == "Intro\n\nMore text"


def test_nested_table_flattened():
    out = md("<table><tr><th>Outer</th><th>B</th></tr><tr><td><table><tr><th>i</th><th>j</th></tr><tr><td>1</td><td>2</td></tr></table></td><td>z</td></tr></table>")
    assert dividers(out) == 1 and "i\\|j" in out


def test_headings_unwrapped():
    assert md("<h1>T</h1><h2><strong>Results</strong></h2><p>x</p>") == "# T\n\n## Results\n\nx"
    assert md("<h1>Two<br>lines</h1>") == "# Two lines"


def test_images():
    assert md('<p><img src="data:image/png;base64,AAAA" alt="Wind rose"></p>') == "[Image: Wind rose]"
    assert md('<p><img src="data:image/png;base64,AAAA" alt="image1.png"></p>') == "[Image not converted]"
    assert md('<p><img src="media/x.emf"></p>') == "[Image not converted]"
    assert md('<p><img src="https://e.com/a.png" alt="Map"></p>') == "![Map](https://e.com/a.png)"


def test_graphics():
    assert md('<svg role="img" aria-label="Line chart of sales"><path d="M0 0"/></svg>') == "[Image: Line chart of sales]"
    assert md('<svg width="200" height="100"><title>Daily temperature</title></svg>') == "[Image: Daily temperature]"
    assert md('<canvas width="300" height="200"></canvas>') == "[Image not converted]"
    assert md('<p>Go <svg aria-hidden="true" width="16"><path d="M0 0"/></svg> now</p>') == "Go now"


def test_escapes_only_where_needed():
    assert md("<p>file_name_v2 and 5 * 3 and [ref] and -4.5</p>") == "file_name_v2 and 5 * 3 and [ref] and -4.5"
    assert md("<p>1. Not a list</p><p># Not a heading</p>") == "1\\. Not a list\n\n\\# Not a heading"
    assert md("<p><strong>1. Intro</strong></p>") == "**1. Intro**"
    assert md("<p>line<br>2. second</p>") == "line\\\n2\\. second"


def test_lists_and_code():
    assert md("<ul><li>a<ul><li>b</li></ul></li></ul><ol start='3'><li>c</li></ol>") == "- a\n  - b\n\n3. c"
    assert md("<pre><code>| x |\n\n\n*keep*   as is\n</code></pre>") == "```\n| x |\n\n\n*keep*   as is\n```"


def test_rowspan_colspan_block_written_once():
    out = md(
        "<table><tr><th>A</th><th>B</th><th>C</th></tr>"
        "<tr><td rowspan='2' colspan='2'>Big</td><td>1</td></tr><tr><td>2</td></tr>"
        "<tr><td>x</td><td>y</td><td>3</td></tr></table>"
    )
    assert out == "|A|B|C|\n|---|---|---|\n|Big||1|\n|||2|\n|x|y|3|"


def test_merged_header_cell_written_once():
    out = md("<table><tr><th colspan='2'>Sales</th><th>Note</th></tr><tr><td>1</td><td>2</td><td>n</td></tr></table>")
    assert out == "|Sales||Note|\n|---|---|---|\n|1|2|n|"


def test_link_title_repeating_text_dropped():
    out = md("<p><a href='https://x.org/a' title='Alpha'>Alpha</a> <a href='https://x.org/c' title='More about C'>C</a></p>")
    assert out == '[Alpha](https://x.org/a) [C](https://x.org/c "More about C")'


def test_html_split_across_spans_stays_text():
    assert md("<p>x <span>&lt;</span><span>b&gt;</span> y</p>") == "x \\<b> y"


# ------------------------------------------------------------------ hidden text and page clutter (HTML files)
# Mirrors the prunePage tests in extension/test/html.test.mjs.

BODY = "<p>" + " ".join(f"word{k}" for k in range(30)) + "</p>"


def page_md(md_conv, tmp_path, html: str) -> str:
    path = tmp_path / "page.html"
    path.write_text(html, encoding="utf-8")
    return clean_markdown(md_conv.convert(str(path)).markdown)


def test_hidden_elements_are_kept_and_marked(md, tmp_path):
    html = (
        "<html><head><style>.gone{display:none} #nope { color: red; display: none !important }"
        " .wide-only{display:none} @media (min-width: 600px) { .wide-only { display: block } }"
        " @media print { .screen { display: none } }</style></head><body><main>" + BODY +
        "<div class='gone'>CSS_CLASS</div><p id='nope'>CSS_ID</p><div hidden>ATTR</div>"
        "<p><span style='display: none'>INLINE_NONE</span> and <span style='color:red;visibility:hidden'>INLINE_VIS</span></p>"
        "<div class='wide-only'>SHOWN_ON_WIDE</div><div class='screen'>SCREEN_ONLY</div>"
        "<details><summary>More</summary><p>CLOSED_DETAILS</p></details></main></body></html>"
    )
    out = page_md(md, tmp_path, html)
    for hidden in ("CSS_CLASS", "CSS_ID", "ATTR"):
        assert f"{HIDDEN_MARK} {hidden}" in out.splitlines()
    assert f"{HIDDEN_MARK} INLINE_NONE and {HIDDEN_MARK} INLINE_VIS" in out
    for shown in ("SHOWN_ON_WIDE", "SCREEN_ONLY", "CLOSED_DETAILS"):
        assert shown in out.splitlines()  # visible somewhere: no mark
    assert out.count(HIDDEN_MARK) == 5


def test_hidden_mark_once_per_block_at_its_first_line(md, tmp_path):
    html = (
        "<body><main>" + BODY + "<div hidden><p>OUTER</p><div style='display:none'>INNER</div></div>"
        "<table hidden><tr><th>H1</th><th>H2</th></tr><tr><td>a</td><td>b</td></tr></table>"
        "<ul style='visibility:hidden'><li>L1</li><li>L2</li></ul>"
        "<section hidden><h2>Sec</h2><p>para</p></section><div hidden> </div></main></body>"
    )
    lines = page_md(md, tmp_path, html).splitlines()
    assert f"{HIDDEN_MARK} OUTER" in lines and "INNER" in lines  # nested: marked once
    assert f"|{HIDDEN_MARK} H1|H2|" in lines and "|a|b|" in lines
    assert f"- {HIDDEN_MARK} L1" in lines and "- L2" in lines
    assert any(l.endswith(f"{HIDDEN_MARK} Sec") and l.startswith("#") for l in lines) and "para" in lines
    assert "\n".join(lines).count(HIDDEN_MARK) == 4  # the empty hidden div gets none


def test_scripts_styles_and_hidden_or_password_fields_stay_out(md, tmp_path):
    html = (
        "<body><main>" + BODY + "<script>SCRIPT_TEXT</script><style>.x{color:red}</style>"
        "<form><input type='hidden' name='t' value='HIDDEN_FIELD'><input type='password' value='PASSWORD'></form>"
        "</main></body>"
    )
    out = page_md(md, tmp_path, html)
    for gone in ("SCRIPT_TEXT", "color:red", "HIDDEN_FIELD", "PASSWORD", HIDDEN_MARK):
        assert gone not in out


def test_page_navigation_header_and_banners_go_around_main_content(md, tmp_path):
    html = (
        "<body><a href='#main'>Skip to main content</a><header><nav><a href='/a'>Menu A</a></nav>"
        "<div class='cookie-banner'>COOKIES</div></header><div id='promo-box'>PROMO</div>"
        "<main id='main'><article><header><h1>Article Title</h1></header>" + BODY + "</article></main>"
        "<footer><p>FOOTER_TEXT</p></footer></body>"
    )
    out = page_md(md, tmp_path, html)
    for gone in ("Skip to main", "Menu A", "COOKIES", "PROMO"):
        assert gone not in out
    assert out.startswith("# Article Title") and "FOOTER_TEXT" in out


def test_navigation_stays_without_main_content(md, tmp_path):
    html = "<body><header><nav><a href='/a'>Menu A</a></nav></header>" + BODY + "</body>"
    assert "Menu A" in page_md(md, tmp_path, html)


def test_nothing_is_removed_when_little_text_would_be_left(md, tmp_path):
    # most of the page's text sits outside <main>: keep the page as it is
    html = "<body><main>" + BODY + "</main><div class='ads'>" + BODY * 4 + "<p>PROMO_END</p></div></body>"
    assert "PROMO_END" in page_md(md, tmp_path, html)


def test_superscript_and_subscript_keep_their_meaning():
    assert md("<p>E = mc<sup>2</sup> and H<sub>2</sub>O</p>") == "E = mc<sup>2</sup> and H<sub>2</sub>O"
