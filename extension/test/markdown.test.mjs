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
  assert.equal(md, "|Sensor|Temp / Min|Temp / Max|\n|---|---|---|\n|S-1|wide||");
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
