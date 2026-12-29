// HTML -> Markdown: tables (1), headings (2), images/graphics (3), escapes & spacing (4).
import "./setup.mjs";
import { test } from "node:test";
import assert from "node:assert/strict";
import { htmlToMarkdown } from "../src/lib/html.js";
import { cleanMarkdown } from "../src/lib/cleanup.js";

const md = (html) => cleanMarkdown(htmlToMarkdown(html)).trim();
const tableLines = (s) => s.split("\n").filter((l) => l.startsWith("|"));
const dividers = (s) => tableLines(s).filter((l) => /^\|(-+\|)+$/.test(l));
const colCounts = (s) => tableLines(s).map((l) => l.split(/(?<!\\)\|/).length);

test("table cells with paragraphs and <br> stay on one line", () => {
  const out = md("<table><tr><th>A</th><th>B</th></tr><tr><td><p>one</p><p>two</p></td><td>x<br>y</td></tr></table>");
  assert.equal(out, "|A|B|\n|---|---|\n|one<br>two|x<br>y|");
});

test("a multi-row <thead> gives a single header row and a single divider", () => {
  const out = md(`<table><thead>
    <tr><th rowspan="2">Sensor</th><th colspan="2">Temp</th></tr>
    <tr><th>Min</th><th>Max</th></tr></thead>
    <tbody><tr><td>S1</td><td>1</td><td>2</td></tr><tr><td>S2</td><td>3</td><td>4</td></tr></tbody></table>`);
  assert.equal(out, "|Sensor|Temp / Min|Max|\n|---|---|---|\n|S1|1|2|\n|S2|3|4|");
  assert.equal(dividers(out).length, 1);
});

test("rowspan repeats the value, colspan keeps the column count", () => {
  const out = md(`<table><tr><th>K</th><th>A</th><th>B</th></tr>
    <tr><td rowspan="2">East</td><td colspan="2">closed</td></tr>
    <tr><td>1</td><td>2</td></tr></table>`);
  assert.equal(out, "|K|A|B|\n|---|---|---|\n|East|closed||\n||1|2|");
  assert.ok(new Set(colCounts(out)).size === 1);
});

test("tables without <th> are converted (not kept as raw HTML) with no empty header row", () => {
  const out = md("<table><tr><td><strong>Site</strong></td><td>Lead</td></tr><tr><td>Harbor</td><td>J. Ortiz</td></tr></table>");
  assert.equal(out, "|Site|Lead|\n|---|---|\n|Harbor|J. Ortiz|");
  assert.ok(!out.includes("<table"));
});

test("pipes, empty cells and ragged rows", () => {
  const out = md("<table><tr><th>A</th><th>B</th><th>C</th></tr><tr><td>A|B</td><td></td></tr><tr><td>x</td><td>y</td><td>z</td></tr></table>");
  assert.equal(out, "|A|B|C|\n|---|---|---|\n|A\\|B|||\n|x|y|z|");
});

test("caption is kept above the table; single-column tables become plain blocks", () => {
  assert.equal(md("<table><caption>Table 2: Readings</caption><tr><th>A</th><th>B</th></tr><tr><td>1</td><td>2</td></tr></table>"),
    "Table 2: Readings\n\n|A|B|\n|---|---|\n|1|2|");
  assert.equal(md("<table><tr><td><p>Intro</p><p>More text</p></td></tr></table>"), "Intro\n\nMore text");
});

test("nested tables are flattened into their cell", () => {
  const out = md("<table><tr><th>Outer</th><th>B</th></tr><tr><td><table><tr><th>i</th><th>j</th></tr><tr><td>1</td><td>2</td></tr></table></td><td>z</td></tr></table>");
  assert.equal(dividers(out).length, 1);
  assert.ok(out.includes("i\\|j"));
  assert.ok(new Set(colCounts(out)).size === 1);
});

test("headings: bold-only headings are unwrapped and line breaks removed", () => {
  assert.equal(md("<h1>T</h1><h2><strong>Results</strong></h2><p>x</p>"), "# T\n\n## Results\n\nx");
  assert.equal(md("<h1>Two<br>lines</h1>"), "# Two lines");
});

test("images: meaningful alt kept, generic alt marked not converted, never base64", () => {
  assert.equal(md('<p><img src="data:image/png;base64,AAAA" alt="Wind rose"></p>'), "[Image: Wind rose]");
  assert.equal(md('<p><img src="data:image/png;base64,AAAA" alt="image1.png"></p>'), "[Image not converted]");
  assert.equal(md('<p><img src="media/x.emf"></p>'), "[Image not converted]");
  assert.equal(md('<p><img src="https://e.com/a.png" alt="Map"></p>'), "![Map](https://e.com/a.png)");
});

test("svg and canvas charts leave a placeholder; decorative icons do not", () => {
  assert.equal(md('<svg role="img" aria-label="Line chart of sales"><path d="M0 0"/></svg>'), "[Image: Line chart of sales]");
  assert.equal(md('<svg width="200" height="100"><title>Daily temperature</title></svg>'), "[Image: Daily temperature]");
  assert.equal(md('<canvas width="300" height="200"></canvas>'), "[Image not converted]");
  assert.equal(md('<p>Go <svg aria-hidden="true" width="16"><path d="M0 0"/></svg> now</p>'), "Go now");
  // adjacent graphics become separate blocks (never "[a][b]", which reads as a reference link)
  assert.equal(md('<svg aria-label="Wind rose"></svg><canvas aria-label="Humidity chart"></canvas>'), "[Image: Wind rose]\n\n[Image: Humidity chart]");
});

test("no unnecessary escapes; necessary ones only where a line starts", () => {
  assert.equal(md("<p>file_name_v2 and 5 * 3 and [ref] and -4.5</p>"), "file_name_v2 and 5 * 3 and [ref] and -4.5");
  assert.equal(md("<p>1. Not a list</p><p># Not a heading</p>"), "1\\. Not a list\n\n\\# Not a heading");
  assert.equal(md("<p><strong>1. Intro</strong></p>"), "**1. Intro**");
  assert.equal(md("<p>line<br>2. second</p>"), "line\\\n2\\. second");
  assert.equal(md("<table><tr><th>N</th></tr><tr><td>-4.5</td></tr></table>"), "N\n\n-4.5");
});

test("lists use one space after the marker; code blocks are untouched", () => {
  assert.equal(md("<ul><li>a<ul><li>b</li></ul></li></ul><ol start='3'><li>c</li></ol>"), "- a\n  - b\n\n3. c");
  assert.equal(md("<pre><code>| x |\n\n\n*keep*   as is\n</code></pre>"), "```\n| x |\n\n\n*keep*   as is\n```");
});

test("whitespace and nbsp runs collapse", () => {
  assert.equal(md("<p>a&nbsp;&nbsp;b    c</p>\n\n\n<p>d</p>"), "a b c\n\nd");
});

test("rowspan + colspan block: text once, other covered cells empty, same width", () => {
  const out = md(
    "<table><tr><th>A</th><th>B</th><th>C</th></tr>" +
      "<tr><td rowspan='2' colspan='2'>Big</td><td>1</td></tr><tr><td>2</td></tr>" +
      "<tr><td>x</td><td>y</td><td>3</td></tr></table>",
  );
  assert.equal(out, "|A|B|C|\n|---|---|---|\n|Big||1|\n|||2|\n|x|y|3|");
  assert.equal(new Set(colCounts(out)).size, 1);
});

test("a merged header cell is written once", () => {
  const out = md("<table><tr><th colspan='2'>Sales</th><th>Note</th></tr><tr><td>1</td><td>2</td><td>n</td></tr></table>");
  assert.equal(out, "|Sales||Note|\n|---|---|---|\n|1|2|n|");
});

test("links: balanced parentheses unescaped, titles that repeat the text dropped", () => {
  const out = md("<p><a href='https://x.org/wiki/A_(b)' title='A (b)'>A (b)</a> <a href='https://x.org/a(b'>B</a> <a href='https://x.org/c' title='More about C'>C</a></p>");
  assert.equal(out, '[A (b)](https://x.org/wiki/A_(b)) [B](<https://x.org/a(b>) [C](https://x.org/c "More about C")');
});

test("<pre> without <code> becomes a fenced block (lines kept, no escapes); HTML split across spans stays text", () => {
  assert.equal(md("<pre><span>&lt;</span><span>h1</span><span>&gt;</span>Hi\n  *keep*</pre>"), "```\n<h1>Hi\n  *keep*\n```");
  assert.equal(md("<p>x <span>&lt;</span><span>b&gt;</span> y</p>"), "x \\<b> y");
});

// ---------------------------------------------------------------- hidden text and page clutter (HTML files)
// Mirrors the prune_page tests in backend/tests/test_html_md.py.
import { HIDDEN_MARK, htmlStringToMarkdown } from "../src/lib/html.js";

const BODY = "<p>" + Array.from({ length: 30 }, (_, k) => `word${k}`).join(" ") + "</p>";
const pageMd = (html) => cleanMarkdown(htmlStringToMarkdown(html, null, { readability: false }).markdown).trim();

test("hidden elements are kept and marked in an HTML file", () => {
  const out = pageMd(
    "<html><head><style>.gone{display:none} #nope { color: red; display: none !important }" +
      " .wide-only{display:none} @media (min-width: 600px) { .wide-only { display: block } }" +
      " @media print { .screen { display: none } }</style></head><body><main>" + BODY +
      "<div class='gone'>CSS_CLASS</div><p id='nope'>CSS_ID</p><div hidden>ATTR</div>" +
      "<p><span style='display: none'>INLINE_NONE</span> and <span style='color:red;visibility:hidden'>INLINE_VIS</span></p>" +
      "<div class='wide-only'>SHOWN_ON_WIDE</div><div class='screen'>SCREEN_ONLY</div>" +
      "<details><summary>More</summary><p>CLOSED_DETAILS</p></details></main></body></html>",
  );
  const lines = out.split("\n");
  for (const hidden of ["CSS_CLASS", "CSS_ID", "ATTR"]) assert.ok(lines.includes(`${HIDDEN_MARK} ${hidden}`), hidden);
  assert.ok(out.includes(`${HIDDEN_MARK} INLINE_NONE and ${HIDDEN_MARK} INLINE_VIS`));
  for (const shown of ["SHOWN_ON_WIDE", "SCREEN_ONLY", "CLOSED_DETAILS"]) assert.ok(lines.includes(shown), shown);
  assert.equal(out.split(HIDDEN_MARK).length - 1, 5);
});

test("the hidden mark comes once per block, at its first line", () => {
  const lines = pageMd(
    "<body><main>" + BODY + "<div hidden><p>OUTER</p><div style='display:none'>INNER</div></div>" +
      "<table hidden><tr><th>H1</th><th>H2</th></tr><tr><td>a</td><td>b</td></tr></table>" +
      "<ul style='visibility:hidden'><li>L1</li><li>L2</li></ul>" +
      "<section hidden><h2>Sec</h2><p>para</p></section><div hidden> </div></main></body>",
  ).split("\n");
  assert.ok(lines.includes(`${HIDDEN_MARK} OUTER`) && lines.includes("INNER")); // nested: marked once
  assert.ok(lines.includes(`|${HIDDEN_MARK} H1|H2|`) && lines.includes("|a|b|"));
  assert.ok(lines.includes(`- ${HIDDEN_MARK} L1`) && lines.includes("- L2"));
  assert.ok(lines.some((l) => l.startsWith("#") && l.endsWith(`${HIDDEN_MARK} Sec`)) && lines.includes("para"));
  assert.equal(lines.join("\n").split(HIDDEN_MARK).length - 1, 4); // the empty hidden div gets none
});

test("scripts, styles and hidden or password fields stay out", () => {
  const out = pageMd(
    "<body><main>" + BODY + "<script>SCRIPT_TEXT</script><style>.x{color:red}</style>" +
      "<form><input type='hidden' name='t' value='HIDDEN_FIELD'><input type='password' value='PASSWORD'></form>" +
      "</main></body>",
  );
  for (const gone of ["SCRIPT_TEXT", "color:red", "HIDDEN_FIELD", "PASSWORD", HIDDEN_MARK]) assert.ok(!out.includes(gone), gone);
});

test("page navigation, header and banners go around the main content", () => {
  const out = pageMd(
    "<body><a href='#main'>Skip to main content</a><header><nav><a href='/a'>Menu A</a></nav>" +
      "<div class='cookie-banner'>COOKIES</div></header><div id='promo-box'>PROMO</div>" +
      "<main id='main'><article><header><h1>Article Title</h1></header>" + BODY + "</article></main>" +
      "<footer><p>FOOTER_TEXT</p></footer></body>",
  );
  for (const gone of ["Skip to main", "Menu A", "COOKIES", "PROMO"]) assert.ok(!out.includes(gone), gone);
  assert.ok(out.startsWith("# Article Title") && out.includes("FOOTER_TEXT"));
});

test("navigation stays when the page has no main content", () => {
  assert.ok(pageMd("<body><header><nav><a href='/a'>Menu A</a></nav></header>" + BODY + "</body>").includes("Menu A"));
});

test("nothing is removed when little text would be left", () => {
  // most of the page's text sits outside <main>: keep the page as it is
  assert.ok(pageMd("<body><main>" + BODY + "</main><div class='ads'>" + BODY.repeat(4) + "<p>PROMO_END</p></div></body>").includes("PROMO_END"));
});

test("DOCX-style HTML fragments are never pruned", () => {
  assert.equal(md("<nav><p>Kept nav</p></nav><main>" + BODY + "</main>").split("\n")[0], "Kept nav");
});

test("superscript and subscript keep their meaning", () => {
  assert.equal(md("<p>E = mc<sup>2</sup> and H<sub>2</sub>O</p>"), "E = mc<sup>2</sup> and H<sub>2</sub>O");
});
