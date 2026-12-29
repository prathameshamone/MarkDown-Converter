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
  // headings here use a larger font, so a bold body-size line is a label, not a heading
  const blocks = [p("Title", 18, true), body(), p("Key Findings", 11, true), body(), body()];
  assert.deepEqual(inferHeadings(blocks), [1, 0, 0, 0, 0]);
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

test("repeated text in the page margins (running headers) is not a heading", () => {
  const m = (text) => ({ ...p(text, 16), margin: true });
  const blocks = [m("Company Report"), body(), m("Company Report"), body(), m("Company Report"), body()];
  assert.deepEqual(inferHeadings(blocks, { repeatGuard: true }), [0, 0, 0, 0, 0, 0]); // PDF
});

test("repeated section titles in the body stay headings (problem 4)", () => {
  const blocks = [p("1. Aim", 14, true), body(), p("1. Aim", 14, true), body(), p("1. Aim", 14, true), body(), p("References", 14, true), body()];
  assert.deepEqual(inferHeadings(blocks, { repeatGuard: true }), [1, 0, 1, 0, 1, 0, 1, 0]);
  assert.deepEqual(inferHeadings(blocks), [1, 0, 1, 0, 1, 0, 1, 0]); // DOCX: no guard at all
});

test("repeated text in different sizes is a figure label, not a heading", () => {
  const blocks = [p("Layer Label", 16), body(), p("Layer Label", 19.5), body(), p("Layer Label", 18), body()];
  assert.deepEqual(inferHeadings(blocks, { repeatGuard: true }), [0, 0, 0, 0, 0, 0]);
});

// ---- consistency: siblings share a level, numbering sets nesting, no bold labels

test("numbered and unnumbered headings with the same formatting are siblings", () => {
  const blocks = [p("Abstract", 14, true), body(), p("1 Introduction", 14, true), body(), p("1.1 Scope", 12, true), body(), p("References", 14, true), body()];
  assert.deepEqual(inferHeadings(blocks), [1, 0, 1, 0, 2, 0, 1, 0]);
});

test("decimal numbering sets nesting even when the font size varies", () => {
  const blocks = [
    p("1 Alpha", 14, true), body(), p("1.1 Beta", 12, true), body(), p("1.2 Gamma", 13, true), body(),
    p("1.2.1 Delta", 12, true), body(), p("2 Epsilon", 14, true), body(),
  ];
  assert.deepEqual(inferHeadings(blocks), [1, 0, 2, 0, 2, 0, 3, 0, 1, 0]);
});

test("a long numbered heading is still a heading like its siblings", () => {
  const long = "3.1 Regional results of the customer satisfaction survey for the northern sales region";
  const blocks = [p("3 Results", 14, true), body(), p(long, 12, true), body(), p("3.2 Costs", 12, true), body()];
  assert.deepEqual(inferHeadings(blocks), [1, 0, 2, 0, 2, 0]);
});

test("styled headings anchor inferred levels", () => {
  const styled = (text, level, size) => ({ text, size, bold: true, kind: "heading", level });
  const same = [styled("Overview", 1, 14), body(), p("1 Scope", 14, true), body(), p("1.1 Detail", 12, true), body()];
  assert.deepEqual(inferHeadings(same), [1, 0, 1, 0, 2, 0]);
  const below = [styled("Report", 1, 20), body(), p("Scope", 14, true), body(), p("Method", 14, true), body()];
  assert.deepEqual(inferHeadings(below), [1, 0, 2, 0, 2, 0]);
});

test("bold body-size lines are headings when the document has no larger headings", () => {
  const blocks = [p("Background", 11, true), body(), p("Method", 11, true), body(), body()];
  assert.deepEqual(inferHeadings(blocks), [1, 0, 1, 0, 0]);
});

test("labels are never headings: colon, table cell, list item, too many words", () => {
  const blocks = [
    p("Title", 18, true), body(), p("Note:", 11, true), body(), p("Owner", 11, true, "cell"), body(),
    p("First step", 11, true, "li"), body(), p("A bold line that is much too long to be any kind of heading here", 11, true), body(),
  ];
  assert.deepEqual(inferHeadings(blocks), [1, 0, 0, 0, 0, 0, 0, 0, 0, 0]);
});

test("a title series keeps one level even when its formatting drifts", () => {
  const blocks = [
    p("Report", 22, true), body(),
    p("Unit 1: Basics", 16, true), body(), p("Unit 2: Tools", 16, true), body(),
    p("Unit 3: Practice", 14, true), body(), p("Unit 4: Review", 11, true), body(),
  ];
  assert.deepEqual(inferHeadings(blocks), [1, 0, 2, 0, 2, 0, 2, 0, 2, 0]);
});

test("numbering that restarts under each title nests below it; same-format siblings join", () => {
  const blocks = [
    p("Unit 1", 12, true), body(), p("1. Aim", 12, true), body(), p("2. Method", 12, true), body(), p("2.1 Setup", 11, true), body(), p("References", 12, true), body(),
    p("Unit 2", 12, true), body(), p("1. Aim", 12, true), body(), p("2. Method", 12, true), body(), p("References", 12, true), body(),
  ];
  assert.deepEqual(inferHeadings(blocks), [1, 0, 2, 0, 2, 0, 3, 0, 2, 0, 1, 0, 2, 0, 2, 0, 2, 0]);
});

test("a series of bold labels is not promoted when no member is a heading candidate", () => {
  const blocks = [p("Title", 18, true), body(), p("Step 1: mix the flour.", 11, true), body(), p("Step 2: add water.", 11, true), body()];
  assert.deepEqual(inferHeadings(blocks), [1, 0, 0, 0, 0, 0]);
});
