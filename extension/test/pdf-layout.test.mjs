// PDF structure: tables (1), headings (2), images (3), paragraphs/escaping (4).
import { test } from "node:test";
import assert from "node:assert/strict";
import { layoutToMarkdown } from "../src/lib/pdf-layout.js";

// item helper: text at (x, y) with width ~ 5.5pt per character
const it = (str, x, y, size = 11, bold = false) => ({ str, x, y, w: str.length * size * 0.5, size, bold });
const page = (items, images = 0) => ({ items, images });

test("aligned columns become one table row per line with one divider", () => {
  const y0 = 100;
  const rows = [["Site", "Units", "Shrinkage"], ["Leeds", "12,400", "0.6%"], ["Bristol", "9,850", "1.1%"], ["Glasgow", "7,020", ""]];
  const items = [it("Body text before the table.", 50, 80)];
  rows.forEach((r, k) => r.forEach((c, j) => c && items.push(it(c, 60 + j * 70, y0 + k * 19, 11, k === 0))));
  items.push(it("Body text after the table.", 50, y0 + 4 * 19 + 25));
  const md = layoutToMarkdown([page(items)]);
  assert.equal(md, "Body text before the table.\n\n|Site|Units|Shrinkage|\n|---|---|---|\n|Leeds|12,400|0.6%|\n|Bristol|9,850|1.1%|\n|Glasgow|7,020||\n\nBody text after the table.");
});

test("whitespace items spanning a column gap do not glue cells together", () => {
  const items = [
    it("Name", 60, 100), { str: " ", x: 82, y: 100, w: 40, size: 11, bold: false }, it("Qty", 130, 100),
    it("Pens", 60, 119), { str: " ", x: 82, y: 119, w: 40, size: 11, bold: false }, it("4", 130, 119),
  ];
  assert.equal(layoutToMarkdown([page(items)]), "|Name|Qty|\n|---|---|\n|Pens|4|");
});

test("a wrapped cell continues the row above instead of starting a new row", () => {
  const items = [
    it("Item", 60, 100), it("Notes", 160, 100),
    it("Alpha", 60, 120), it("first part of", 160, 120),
    it("the note", 160, 132),
    it("Beta", 60, 152), it("short", 160, 152),
  ];
  assert.equal(layoutToMarkdown([page(items)]), "|Item|Notes|\n|---|---|\n|Alpha|first part of the note|\n|Beta|short|");
});

test("wrapped lines join into paragraphs; larger text becomes headings; text keeps its order", () => {
  const items = [
    it("Audit Report", 50, 60, 22, true),
    it("The first line of a paragraph that", 50, 100), it("continues here.", 50, 113),
    it("1. Inventory", 50, 150, 15, true),
    it("1. This line starts with a number.", 50, 180),
    it("A well-", 50, 210), it("known effect.", 50, 223),
  ];
  assert.equal(
    layoutToMarkdown([page(items)]),
    "# Audit Report\n\nThe first line of a paragraph that continues here.\n\n## 1. Inventory\n\n1\\. This line starts with a number.\n\nA well-known effect.",
  );
});

test("two columns of prose are not mistaken for a table", () => {
  const long = "a sentence of ordinary prose that is long enough to be a column of text in a page";
  const items = [it(long, 50, 100, 9), it(long, 320, 100, 9), it(long, 50, 112, 9), it(long, 320, 112, 9)];
  assert.ok(!layoutToMarkdown([page(items)]).includes("|"));
});

test("images are reported per page, never dropped silently", () => {
  assert.equal(layoutToMarkdown([page([it("Caption text.", 50, 100)], 1), page([it("Next page.", 50, 100)], 2)]),
    "Caption text.\n\n[Image not converted]\n\nNext page.\n\n[2 images not converted]");
});

test("superscripts stay on their line: exponents become ^, markers stay attached", () => {
  const items = [
    it("Cost is 10", 50, 100), it("20", 105.5, 96.5, 7), it(" FLOPs per step.", 113, 100),
    it("Ada Lovelace", 50, 130, 11, true), it("∗", 116.5, 126, 7), it("Analytical Engines Ltd", 50, 143),
  ];
  assert.equal(layoutToMarkdown([page(items)]), "Cost is 10^20 FLOPs per step.\n\nAda Lovelace∗ Analytical Engines Ltd");
});

test("a line starting with a raised marker still joins its paragraph", () => {
  const items = [it("1", 50, 96, 7), it("Footnote text that wraps onto", 54, 100), it("a second line.", 50, 113)];
  assert.equal(layoutToMarkdown([page(items)]), "1Footnote text that wraps onto a second line.");
});

test("rotated text is kept in place but never a heading or table", () => {
  const body = "Body text that is long enough to be the dominant size on the page.";
  const items = [it(body, 50, 100), { ...it("arXiv:1234.5678 [cs.CL] 2 Aug", 20, 300, 20), rotated: true }, it(body, 50, 113)];
  assert.equal(layoutToMarkdown([page(items)]), `${body}\n\narXiv:1234.5678 [cs.CL] 2 Aug\n\n${body}`);
});

test("numbered headings with a gap after the number are headings, not a table", () => {
  const items = [
    it("5", 50, 100, 14, true), it("Training", 70, 100, 14, true),
    it("This section describes the training.", 50, 120),
    it("5.1", 50, 140, 11, true), it("Data", 80, 140, 11, true),
    it("We trained on data.", 50, 160),
  ];
  assert.equal(layoutToMarkdown([page(items)]), "# 5 Training\n\nThis section describes the training.\n\n## 5.1 Data\n\nWe trained on data.");
});

test("two aligned lines are a table only if both fill two or more columns", () => {
  const items = [it("Some text", 50, 100), it("x", 200, 100), it("Heading", 50, 113)];
  assert.ok(!layoutToMarkdown([page(items)]).includes("|"));
});
