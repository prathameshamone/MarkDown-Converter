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
  assert.equal(out, "|Sensor|Temp / Min|Temp / Max|\n|---|---|---|\n|S1|1|2|\n|S2|3|4|");
  assert.equal(dividers(out).length, 1);
});

test("rowspan repeats the value, colspan keeps the column count", () => {
  const out = md(`<table><tr><th>K</th><th>A</th><th>B</th></tr>
    <tr><td rowspan="2">East</td><td colspan="2">closed</td></tr>
    <tr><td>1</td><td>2</td></tr></table>`);
  assert.equal(out, "|K|A|B|\n|---|---|---|\n|East|closed||\n|East|1|2|");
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
  assert.equal(md("<h2><strong>Results</strong></h2><p>x</p>"), "## Results\n\nx");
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
