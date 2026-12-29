// PDF structure: tables (1), headings (2), images (3), paragraphs/escaping (4).
import { test } from "node:test";
import assert from "node:assert/strict";
import { layoutToMarkdown } from "../src/lib/pdf-layout.js";
import * as pdfjs from "pdfjs-dist/legacy/build/pdf.mjs";
import { drawing } from "../src/lib/pdf-extract.js";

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
    it("Ada Lovelace", 50, 130), it("∗", 116.5, 126, 7), it("Analytical Engines Ltd", 50, 143),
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

test("a plain-weight number before a bold title is still a bold heading", () => {
  const body = "Body text that is long enough to be the dominant size on the page, and ends.";
  const items = [
    it("Title of the paper", 50, 60, 18, true), it(body, 50, 90),
    it("3.3", 50, 120, 11, false), it("Staffing", 75, 120, 11, true), it(body, 50, 140),
  ];
  assert.ok(layoutToMarkdown([page(items)]).includes("## 3.3 Staffing"));
});

// ---------------------------------------------------------------- PDF regressions (problems 1-6)
// Mirrors the same tests in backend/tests/test_headings_pdf.py.

const pg = (items, rules = [], imageBoxes = null, top = 0, bottom = 800) => {
  const p = { items, images: imageBoxes ? imageBoxes.length : 0, rules, top, bottom };
  if (imageBoxes) p.imageBoxes = imageBoxes;
  return p;
};
const grid = (xs, ys) => [
  ...ys.map((y) => ({ x0: xs[0], y0: y, x1: xs[xs.length - 1], y1: y })),
  ...xs.map((x) => ({ x0: x, y0: ys[0], x1: x, y1: ys[ys.length - 1] })),
];
const dividers = (md) => md.split("\n").filter((l) => l.startsWith("|---")).length;

test("space items wider than the column gap keep cells in one row (problem 1)", () => {
  const space = (x, y) => ({ str: " ", x, y, w: 300, size: 11, bold: false });
  const items = [it("Basis", 60, 100), space(88, 100), it("Job (Employment)", 200, 100),
    it("Income", 60, 119), space(94, 119), it("Fixed salary", 200, 119)];
  assert.equal(layoutToMarkdown([pg(items)]), "|Basis|Job (Employment)|\n|---|---|\n|Income|Fixed salary|");
});

test("bordered table with wrapped, vertically centred cells (problem 2)", () => {
  const items = [
    it("Table 0.1: Master assumptions", 50, 90),
    it("Item", 60, 115, 11, true), it("Value", 260, 115, 11, true),
    it("Average clients per month", 60, 136), it("(Year 1 / 2 / 3)", 60, 150), it("6 / 10 / 14", 260, 143),
    it("Payback", 60, 175), it("About 14 to 15 months", 260, 175),
    it("Text after the table.", 50, 210),
  ];
  assert.equal(layoutToMarkdown([pg(items, grid([50, 250, 500], [100, 120, 160, 182]))]),
    "Table 0.1: Master assumptions\n\n|Item|Value|\n|---|---|\n" +
    "|Average clients per month (Year 1 / 2 / 3)|6 / 10 / 14|\n|Payback|About 14 to 15 months|\n\n" +
    "Text after the table.");
});

test("a merged bordered cell is written once", () => {
  let rules = grid([50, 150, 250, 350], [100, 120, 140]);
  rules = rules.filter((r) => !(r.x0 === 250 && r.x1 === 250)).concat([{ x0: 250, y0: 100, x1: 250, y1: 120 }]);
  const items = [it("A", 60, 115), it("B", 160, 115), it("C", 260, 115), it("x", 60, 135), it("spans two", 160, 135)];
  assert.equal(layoutToMarkdown([pg(items, rules)]), "|A|B|C|\n|---|---|---|\n|x|spans two||");
});

test("boxes around text or figures are not tables", () => {
  const text = [it("A boxed note that is an ordinary paragraph of text.", 50, 110), it("It continues here.", 50, 124)];
  assert.ok(!layoutToMarkdown([pg(text, grid([40, 560], [90, 200]))]).includes("|"));
  const figure = grid([40, 560], [90, 300, 330]);
  assert.ok(!layoutToMarkdown([pg([it("Figure 1: Caption.", 50, 320)], figure, [[95, 295]])]).includes("|"));
});

test("rules only between row groups fall back to aligned columns", () => {
  const rules = grid([50, 200, 350], [100, 120, 170]);
  const items = [it("Name", 60, 115), it("Score", 210, 115), it("Ann", 60, 138), it("90", 210, 138), it("Bob", 60, 157), it("85", 210, 157)];
  assert.equal(layoutToMarkdown([pg(items, rules)]), "|Name|Score|\n|---|---|\n|Ann|90|\n|Bob|85|");
});

test("bullets become list items, not table rows (problem 3)", () => {
  const items = [
    it("Traits of an entrepreneur:", 50, 80),
    it("•", 65, 100), it("Innovation: creating something new or improving", 86, 100), it("what already exists.", 79, 114),
    it("•", 65, 132), it("Risk-taking: investing time and money.", 86, 132),
    it("•", 85, 150), it("A nested point.", 100, 150),
    it("Back to body text after the list.", 50, 175),
  ];
  assert.equal(layoutToMarkdown([pg(items)]),
    "Traits of an entrepreneur:\n\n" +
    "- Innovation: creating something new or improving what already exists.\n" +
    "- Risk-taking: investing time and money.\n  - A nested point.\n\n" +
    "Back to body text after the list.");
});

test("numbered items keep the source numbers", () => {
  const items = [
    it("1.", 61, 100), it("First step of the plan.", 79, 100),
    it("3.", 61, 118), it("Third step, numbered as in the source.", 79, 118),
    it("Between the lists.", 50, 136),
    it("1.", 61, 160), it("Set apart by a wide gap.", 90, 160),
    it("1. Atal Mission and AIC The mission is", 61, 182), it("a programme with a hanging indent.", 79, 196),
    it("A paragraph.", 50, 220),
    it("1. A sentence that starts with a number.", 50, 240),
  ];
  assert.equal(layoutToMarkdown([pg(items)]),
    "1. First step of the plan.\n3. Third step, numbered as in the source.\n\nBetween the lists.\n\n" +
    "1. Set apart by a wide gap.\n1. Atal Mission and AIC The mission is a programme with a hanging indent.\n\n" +
    "A paragraph.\n\n1\\. A sentence that starts with a number.");
});

const reportPages = (n, footer = true) => Array.from({ length: n }, (_, i) => {
  const k = i + 1;
  const items = [
    it(`Practical No. ${k}: Topic ${k}`, 50, 60, 16, true),
    it("1. Aim", 50, 90, 13, true), it("Ordinary body text that explains the aim of the practical.", 50, 110),
    it("A second paragraph about the aim, with more ordinary words.", 50, 135),
    it("2. Introduction", 50, 165, 13, true), it("More ordinary body text for the introduction part.", 50, 185),
    it("Another paragraph of the introduction that ends here.", 50, 210),
  ];
  if (footer) items.push(it(`Studio | Journal | Page ${k}`, 50, 780, 9));
  return pg(items);
});

test("running footers are removed and repeated sections are headings (problems 4, 5)", () => {
  const out = layoutToMarkdown(reportPages(5));
  assert.ok(!out.includes("Page"));
  assert.equal(out.split("Studio | Journal").length - 1, 1); // once, without the page number
  assert.ok(out.endsWith("\n\n(page footer) Studio | Journal"));
  const heads = out.split("\n").filter((l) => l.startsWith("#"));
  assert.deepEqual(heads, [1, 2, 3, 4, 5].flatMap((k) => [`# Practical No. ${k}: Topic ${k}`, "## 1. Aim", "## 2. Introduction"]));
});

test("each version of a running header is kept once, without page numbers", () => {
  const pages = Array.from({ length: 8 }, (_, i) => {
    const k = i + 1;
    return pg([
      it(`Unit ${k <= 4 ? 1 : 2} | Physics 400100`, 50, 30, 9),
      it(`Body text of page ${k}, which goes on for a while.`, 50, 200),
      it(`Page ${k} of 8`, 50, 780, 9),
      it(String(k), 300, 800, 9),
    ]);
  });
  const out = layoutToMarkdown(pages);
  assert.ok(out.startsWith("(page header) Unit 1 | Physics 400100\n\n(page header) Unit 2 | Physics 400100\n\n"));
  for (const gone of ["Page", "of 8", "(page footer)"]) assert.ok(!out.includes(gone), gone); // only page numbers there
  assert.equal(out.split("Body text of page").length - 1, 8);
});

test("a running footer does not split a table across pages", () => {
  const head = ["Basis", "Job", "Venture"];
  const [ai, ar] = tablePage([head, ["Income", "Fixed salary", "Variable"], ["Risk", "Low", "High"]], 600);
  const [bi, br] = tablePage([head, ["Growth", "Promotion", "Depends"]], 50);
  const foot = (k) => it(`Course 400100 - ${k}`, 50, 790, 9);
  const pages = [pg([it("Body before the table.", 50, 300), ...ai, foot(1)], ar), pg([...bi, it("Body after.", 50, 200), foot(2)], br),
    ...[3, 4].map((k) => pg([it(`More body ${k}.`, 50, 200), foot(k)]))];
  const out = layoutToMarkdown(pages);
  assert.ok(out.includes("|Risk|Low|High|\n|Growth|Promotion|Depends|"));
  assert.ok(out.endsWith("More body 4.\n\n(page footer) Course 400100"));
});

test("short documents keep their footers", () => {
  assert.equal(layoutToMarkdown(reportPages(3)).split("Page").length - 1, 3);
});

test("a section title at the top of every page is kept", () => {
  const out = layoutToMarkdown(reportPages(6, false));
  assert.equal(out.split("Practical No.").length - 1, 6);
  assert.equal(out.split("## 1. Aim").length - 1, 6);
});

test("repeated body text is not a footer", () => {
  const pages = Array.from({ length: 5 }, () => pg([it("Body line one of the page.", 50, 100), it("Same sentence in every page body.", 50, 400)]));
  assert.equal(layoutToMarkdown(pages).split("Same sentence in every page body.").length - 1, 5);
});

const tablePage = (rows, y0, step = 20, xs = [50, 200, 350, 500]) => {
  const items = [];
  rows.forEach((row, r) => row.forEach((v, c) => v && items.push(it(v, xs[c] + 8, y0 + r * step + 15))));
  return [items, grid(xs, rows.map((_, r) => y0 + r * step).concat(y0 + rows.length * step))];
};

test("a table continued on the next page is one table (problem 6)", () => {
  const head = ["Basis", "Job", "Venture"];
  const [ai, ar] = tablePage([head, ["Income", "Fixed salary", "Variable"], ["Risk", "Low", "High"]], 700);
  const [bi, br] = tablePage([head, ["", "", "and uncertain"], ["Growth", "Promotion", "Depends"]], 50);
  const pages = [pg([it("Body before the table.", 50, 680), ...ai], ar), pg([...bi, it("Body after.", 50, 140)], br)];
  assert.equal(layoutToMarkdown(pages),
    "Body before the table.\n\n|Basis|Job|Venture|\n|---|---|---|\n|Income|Fixed salary|Variable|\n" +
    "|Risk|Low|High and uncertain|\n|Growth|Promotion|Depends|\n\nBody after.");
});

test("tables are not joined across pages when something lies between or columns differ", () => {
  const head = ["Basis", "Job", "Venture"];
  const [ai, ar] = tablePage([head, ["Income", "Fixed", "Variable"]], 700);
  const [bi, br] = tablePage([head, ["Growth", "Promotion", "Depends"]], 50);
  assert.equal(dividers(layoutToMarkdown([pg(ai, ar), pg([it("A paragraph between.", 50, 30), ...bi], br)])), 2);
  const [ci, cr] = tablePage([["One", "Two"], ["1", "2"]], 50, 20, [50, 300, 500]);
  assert.equal(dividers(layoutToMarkdown([pg(ai, ar), pg(ci, cr)])), 2);
});

test("drawing() reads borders and image boxes from a pdf.js operator list", () => {
  const O = pdfjs.OPS;
  const [M, L, C] = [0, 1, 4]; // pdf.js DrawOPS: moveTo, lineTo, closePath
  const rect = (x, y, w, h) => [M, x, y, L, x + w, y, L, x + w, y + h, L, x, y + h, C];
  const ops = { fnArray: [], argsArray: [] };
  const op = (fn, args = null) => { ops.fnArray.push(fn); ops.argsArray.push(args); };
  op(O.transform, [1, 0, 0, -1, 0, 842]); // top-down page space, as in Word exports
  op(O.setFillRGBColor, ["#ffffff"]);
  op(O.constructPath, [O.fill, [Float32Array.from(rect(0, 0, 595, 842))], null]); // white page background
  op(O.constructPath, [O.stroke, [Float32Array.from([M, 50, 100, L, 300, 100])], null]); // a border
  op(O.setFillRGBColor, ["#000000"]);
  op(O.constructPath, [O.fill, [Float32Array.from(rect(50, 120, 250, 0.75))], null]); // a thin filled rule
  op(O.save);
  op(O.transform, [100, 0, 0, 50, 60, 200]);
  op(O.paintImageXObject, ["img", 100, 50]);
  op(O.restore);
  const { rules, imageBoxes } = drawing(O, ops, 595 * 842);
  const r = (v) => Math.round(v * 100) / 100;
  // layout y is -pdfY: user-space y 100 maps to pdf y 742 and layout y -742
  assert.deepEqual(rules.map((q) => [q.x0, q.y0, q.x1, q.y1].map(r)), [[50, -742, 300, -742], [50, -722, 300, -721.25]]);
  assert.deepEqual(imageBoxes.map((b) => b.map(r)), [[-642, -592]]);
});
