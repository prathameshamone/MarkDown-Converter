// Problem 2: cautious heading inference.
import { test } from "node:test";
import assert from "node:assert/strict";
import { inferHeadings } from "../src/lib/headings.js";

const p = (text, size = 11, bold = false, kind = "p") => ({ text, size, bold, kind });
const body = (t = "Ordinary body text that goes on for a while and ends with a full stop.") => p(t);

test("larger and numbered lines become headings, ranked by size then numbering depth", () => {
  const blocks = [p("Report Title", 20, true), body(), p("1. Introduction", 14, true), body(), p("1.1 Background", 12, true), body(), p("2. Results", 14, true), body()];
  assert.deepEqual(inferHeadings(blocks), [1, 0, 2, 0, 3, 0, 2, 0]);
});

test("ordinary bold text is not a heading", () => {
  const blocks = [
    body(), p("Important: report incidents within 24 hours.", 11, true), body(),
    p("Note:", 11, true), body(),
    p("This bold line is far too long to be a heading because it has many many words", 11, true), body(),
  ];
  assert.deepEqual(inferHeadings(blocks), [0, 0, 0, 0, 0, 0, 0]);
});

test("a short standalone bold line at body size is the lowest heading level", () => {
  const blocks = [p("Title", 18, true), body(), p("Key Findings", 11, true), body(), body()];
  assert.deepEqual(inferHeadings(blocks), [1, 0, 2, 0, 0]);
});

test("list items, table cells and the last block are never headings", () => {
  const blocks = [p("Big List Item", 16, true, "li"), body(), p("Cell", 16, true, "cell"), body(), p("Trailing Bold", 16, true)];
  assert.deepEqual(inferHeadings(blocks), [0, 0, 0, 0, 0]);
});

test("bold-only lines are ignored when most body paragraphs are bold", () => {
  const blocks = [p("Alpha", 11, true), p("Beta text here", 11, true), p("Gamma", 11, true), body(), p("Delta", 11, true), body()];
  assert.deepEqual(inferHeadings(blocks), [0, 0, 0, 0, 0, 0]);
});

test("nothing is inferred when most blocks would become headings", () => {
  const blocks = [p("A", 16, true), p("B", 16, true), p("C", 16, true), body()];
  assert.deepEqual(inferHeadings(blocks), [0, 0, 0, 0]);
});

test("plain numbered lines without emphasis are not headings", () => {
  const blocks = [body(), p("2.1 Scope of work"), body(), p("3.5 kg of material"), body()];
  assert.deepEqual(inferHeadings(blocks), [0, 0, 0, 0, 0]);
});

test("text repeated 3+ times (running headers, figure labels) is never a heading", () => {
  const blocks = [p("Layer Label", 16), body(), p("Layer Label", 16), body(), p("Layer Label", 16), body()];
  assert.deepEqual(inferHeadings(blocks), [0, 0, 0, 0, 0, 0]);
});
