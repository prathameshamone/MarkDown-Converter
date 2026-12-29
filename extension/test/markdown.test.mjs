// Problem 1 (tables) and 4 (bloat/escapes): the shared Markdown helpers.
import "./setup.mjs";
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  HSPAN, cellText, escapeInline, escapeText, lineStartEscapeIndex, meaningfulAlt, placeholder, renderTable,
  tidyMarkdown, unwrapStrong,
} from "../src/lib/markdown.js";
import { cleanMarkdown } from "../src/lib/cleanup.js";

test("escapeInline leaves text alone when Markdown would not change it", () => {
  for (const s of ["file_name_v2.txt", "5 * 3 = 15", "see [ref] here", "-4.5", "100% done", "C# and F#", "a ~ b", "x < 3", "AT&T"]) {
    assert.equal(escapeInline(s), s, s);
  }
});

test("escapeInline escapes what would render as syntax", () => {
  assert.equal(escapeInline("*bold*"), "\\*bold\\*");
  assert.equal(escapeInline("__init__"), "\\_\\_init\\_\\_");
  assert.equal(escapeInline("[a](b)"), "[a\\](b)");
  assert.equal(escapeInline("<tag>"), "\\<tag>");
  assert.equal(escapeInline("&copy;"), "\\&copy;");
  assert.equal(escapeInline("use `x`"), "use \\`x\\`");
  assert.equal(escapeInline("C:\\path\\*"), "C:\\path\\\\\\*");
  assert.equal(escapeInline("~~gone~~"), "\\~\\~gone\\~\\~");
});

test("line-start constructs are escaped only at the start of a line", () => {
  assert.equal(escapeText("1. Not a list"), "1\\. Not a list");
  assert.equal(escapeText("# not a heading"), "\\# not a heading");
  assert.equal(escapeText("- dash"), "\\- dash");
  assert.equal(escapeText("* star"), "\\* star");
  assert.equal(escapeText("> quote"), "\\> quote");
  assert.equal(escapeText("---"), "\\---");
  assert.equal(escapeText("Total 1. ok"), "Total 1. ok");
  assert.equal(escapeText("2024 - 2025"), "2024 - 2025");
  assert.equal(lineStartEscapeIndex("-4.5"), -1);
  assert.equal(lineStartEscapeIndex("3.5 kg"), -1);
});

test("cellText keeps a cell on one line and escapes pipes", () => {
  assert.equal(cellText("a\n\nb"), "a<br>b");
  assert.equal(cellText("a\\\nb"), "a<br>b"); // hard break
  assert.equal(cellText("a  \nb"), "a<br>b");
  assert.equal(cellText("A|B"), "A\\|B");
  assert.equal(cellText("A\\|B"), "A\\|B"); // already escaped: unchanged
  assert.equal(cellText("  spaced   out  "), "spaced out");
});

test("renderTable: one line per row, a single divider, consistent column count", () => {
  const md = renderTable([["H1", "H2", "H3"], ["a", "b"], ["c", "d", "e", "f"]]);
  const lines = md.split("\n");
  assert.equal(lines.length, 4);
  assert.equal(lines.filter((l) => /^\|(-+\|)+$/.test(l)).length, 1);
  const cols = lines.map((l) => l.split(/(?<!\\)\|/).length);
  assert.ok(cols.every((c) => c === cols[0]), md);
});

test("renderTable: empty cells, empty rows and empty columns", () => {
  const md = renderTable([["A", "", "B"], ["", "", ""], ["1", "", ""]]);
  assert.equal(md, "|A|B|\n|---|---|\n|1||");
});

test("renderTable: merged header rows become one header; spans repeat in headers only", () => {
  const md = renderTable(
    [["Sensor", "Temp", HSPAN], ["Sensor", "Min", "Max"], ["S-1", "wide", HSPAN]],
    { headerRows: 2 },
  );
  assert.equal(md, "|Sensor|Temp / Min|Max|\n|---|---|---|\n|S-1|wide||");
});

test("renderTable: a table without header uses its first row; bold header cells are unwrapped", () => {
  assert.equal(renderTable([["**Region**", "**Q1**"], ["North", "1"]], { headerRows: 0 }), "|Region|Q1|\n|---|---|\n|North|1|");
  assert.equal(renderTable([]), "");
  assert.equal(renderTable([["", ""]]), "");
});

test("placeholders keep meaningful alt text only", () => {
  assert.equal(placeholder("Image", "Map of sites"), "[Image: Map of sites]");
  for (const alt of ["", "image", "Picture 3", "IMG_4411.jpg", "image.png", "Content Placeholder 2", "  "]) {
    assert.equal(placeholder("Image", alt), "[Image not converted]", alt);
    assert.equal(meaningfulAlt(alt), "");
  }
  assert.equal(placeholder("Chart", "Sales [2024]"), "[Chart: Sales \\[2024\\]]");
});

test("unwrapStrong only unwraps a single bold span", () => {
  assert.equal(unwrapStrong("**Title**"), "Title");
  assert.equal(unwrapStrong("**a** and **b**"), "**a** and **b**");
  assert.equal(unwrapStrong("plain"), "plain");
});

test("tidyMarkdown removes blank lines and spaces but never touches code", () => {
  const src = "# T\n\n\n\nsome   text  \nnext\u00a0line\n\n```\na    b\n\n\n  c  \n```\n\n\n- item\n  - nested\n";
  const out = tidyMarkdown(src);
  assert.equal(out, "# T\n\nsome text\\\nnext line\n\n```\na    b\n\n\n  c  \n```\n\n- item\n  - nested\n");
});

test("tidyMarkdown keeps indented code blocks verbatim", () => {
  assert.equal(tidyMarkdown("text\n\n    x  =  1\n    y  =  2\n\nafter   x\n"), "text\n\n    x  =  1\n    y  =  2\n\nafter x\n");
  assert.equal(tidyMarkdown("- a\n    - b  c\n"), "- a\n    - b c\n"); // list continuation is not code
});

test("tidyMarkdown keeps inline code spacing", () => {
  assert.equal(tidyMarkdown("a  `x   y`  b\n"), "a `x   y` b\n");
});

test("cleanMarkdown never keeps base64 and can strip images/links", () => {
  assert.equal(cleanMarkdown("![Logo](data:image/png;base64,AAAA)"), "[Image not converted]\n");
  assert.equal(cleanMarkdown("![Map](https://x/y.png) [docs](https://d)", { stripImages: true, stripLinks: true }), "[Image: Map] docs\n");
  assert.equal(cleanMarkdown("```\n![x](data:a,b)\n```"), "```\n![x](data:a,b)\n```\n");
});

// ---- heading levels and merged cells

import { normalizeHeadingLevels } from "../src/lib/cleanup.js";
import { stripStrong } from "../src/lib/markdown.js";

test("heading levels in use are renumbered 1, 2, 3 so none are skipped", () => {
  assert.equal(normalizeHeadingLevels("## A\n\n#### B\n\n## C\n\n#### D"), "# A\n\n## B\n\n# C\n\n## D");
});

test("a heading never sits more than one level below the previous one", () => {
  assert.equal(normalizeHeadingLevels("# A\n\n### B\n\n## C\n\n### D"), "# A\n\n## B\n\n## C\n\n### D");
});

test("heading normalisation leaves code and escaped hashes alone", () => {
  const src = "## A\n\n```\n## not a heading\n```\n\n\\## not a heading either\n\n    ### indented code";
  assert.equal(normalizeHeadingLevels(src), "# A\n\n```\n## not a heading\n```\n\n\\## not a heading either\n\n    ### indented code");
});

test("bold markers inside a heading are dropped, text kept", () => {
  assert.equal(stripStrong("3.3 **Staffing**"), "3.3 Staffing");
  assert.equal(stripStrong("**All** of **it**"), "All of it");
  assert.equal(stripStrong("Use `a**b` here"), "Use `a**b` here");
  assert.equal(stripStrong("5 \\*\\* 2"), "5 \\*\\* 2");
});

test("merged cells: text written once, covered cells empty, column count unchanged", () => {
  const grid = [["H1", "H2", "H3"], ["Big", HSPAN, "x"], [HSPAN, HSPAN, "y"]];
  assert.equal(renderTable(grid), "|H1|H2|H3|\n|---|---|---|\n|Big||x|\n|||y|");
  // a column covered only by a merge is kept, so every row keeps its width
  assert.equal(renderTable([["Group", HSPAN, "C"], ["a", HSPAN, "c"]]), "|Group||C|\n|---|---|---|\n|a||c|");
});

test("bold covering a whole cell is dropped, emphasis inside a sentence kept", () => {
  const grid = [["**Item**", "**Value**"], ["**Voltage**", "Uses the **fast** range"], ["**Name**:", "**a**<br>**b**"], ["`**x**`", "**A** and **B**"]];
  assert.equal(
    renderTable(grid),
    "|Item|Value|\n|---|---|\n|Voltage|Uses the **fast** range|\n|Name:|a<br>b|\n|`**x**`|**A** and **B**|",
  );
});

test("a '<' or '&' ending a text node is escaped (the next node may complete HTML)", () => {
  assert.equal(escapeInline("<"), "\\<");
  assert.equal(escapeInline("a < b"), "a < b");
  assert.equal(escapeInline("&"), "\\&");
  assert.equal(escapeInline("R&D"), "R&D");
});

// Mirrors test_pipe_after_a_backslash_is_still_escaped in backend/tests/test_markdown.py.
const cellBreaks = (row) => (row.match(/(?<!\\)(?:\\\\)*\|/g) || []).length;

test("a pipe after a backslash is still escaped, and a trailing backslash cannot escape the cell's pipe", () => {
  assert.equal(cellText(escapeInline("must become \\|")), "must become \\\\\\|");
  assert.equal(cellText("a\\\\|b"), "a\\\\\\|b");
  assert.equal(cellText("a\\\\\\|b"), "a\\\\\\|b"); // already escaped: unchanged
  assert.equal(cellText("A\\|B"), "A\\|B");
  for (const text of ["must become \\|", "Escape | as \\|, then", "a \\\\| b", "end \\"]) {
    const row = renderTable([["H", "Next"], [cellText(escapeInline(text)), "x"]]).split("\n")[2];
    assert.equal(cellBreaks(row), 3, row); // |cell|x|
  }
});
