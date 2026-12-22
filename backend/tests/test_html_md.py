"""HTML -> Markdown on the server. Mirrors extension/test/html.test.mjs."""

import re

from app.conv.html_md import html_to_markdown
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
    assert out == "|Sensor|Temp / Min|Temp / Max|\n|---|---|---|\n|S1|1|2|\n|S2|3|4|"
    assert dividers(out) == 1


def test_rowspan_and_colspan():
    out = md(
        """<table><tr><th>K</th><th>A</th><th>B</th></tr>
        <tr><td rowspan="2">East</td><td colspan="2">closed</td></tr>
        <tr><td>1</td><td>2</td></tr></table>"""
    )
    assert out == "|K|A|B|\n|---|---|---|\n|East|closed||\n|East|1|2|"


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
    assert md("<h2><strong>Results</strong></h2><p>x</p>") == "## Results\n\nx"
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
