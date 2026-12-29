// End-to-end on the generated sample files (python samples/make_samples.py; report.pdf via make_pdf.mjs).
import "./setup.mjs";
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import * as pdfjs from "pdfjs-dist/legacy/build/pdf.mjs";
import { docxToMarkdown, sheetToMarkdown } from "../src/lib/office.js";
import { htmlStringToMarkdown } from "../src/lib/html.js";
import { pdfToMarkdownWith } from "../src/lib/pdf-extract.js";
import { cleanMarkdown } from "../src/lib/cleanup.js";

const dir = new URL("../../samples/files/", import.meta.url);
const has = (f) => fs.existsSync(new URL(f, dir));
const buf = (f) => {
  const b = fs.readFileSync(new URL(f, dir));
  return b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength);
};
const skip = (f) => (has(f) ? false : `${f} missing: run python samples/make_samples.py`);
const dividerCount = (s) => s.split("\n").filter((l) => /^\|(-+\|)+$/.test(l)).length;
const tables = (s) => s.split(/\n{2,}/).filter((b) => b.startsWith("|"));

test("styled DOCX: heading styles, tables, images, chart data, escapes", { skip: skip("styled.docx") }, async () => {
  const md = cleanMarkdown((await docxToMarkdown(buf("styled.docx"))).markdown);
  assert.match(md, /^# Annual Operations Review$/m); // Title style
  assert.match(md, /^# Overview$/m);
  assert.match(md, /^## Scope$/m);
  assert.match(md, /^### Figures$/m);
  assert.ok(!md.includes("<table"), "no raw HTML tables");
  assert.match(md, /^\|Region\|Q1\|Q2\|Notes\|$/m);
  assert.match(md, /^\|North\|1,200\|1,350\.5\|Strong growth<br>New office opened<br>\(Oslo\)\|$/m);
  assert.match(md, /^\|South\|980\|\|Uses A\\\|B testing\|$/m);
  assert.match(md, /^\|East\|n\/a \(office closed\)\|\|Reopened in May\|$/m);
  assert.match(md, /^\|\|450\|470\|\|$/m); // merged "East" written once, in the row above
  assert.match(md, /\[Image: Bar chart of revenue by region\]/);
  assert.match(md, /\[Image not converted\]/);
  assert.match(md, /\*\*Chart: Headcount by year\*\*\n\n\|Category\|Engineering\|Sales\|/);
  assert.match(md, /file_name_v2\.txt with C# code; 5 \* 3 = 15/);
  assert.match(md, /^1\\\. This sentence/m);
  assert.match(md, /^\\# not a heading/m);
  assert.ok(!/base64/.test(md));
  for (const t of tables(md)) assert.equal(dividerCount(t), 1);
});

test("unstyled DOCX: headings inferred from size/bold/numbering, ordinary bold kept as bold", { skip: skip("unstyled.docx") }, async () => {
  const md = cleanMarkdown((await docxToMarkdown(buf("unstyled.docx"))).markdown);
  const headings = md.split("\n").filter((l) => l.startsWith("#"));
  assert.deepEqual(headings, ["# Quarterly Safety Report", "## 1. Introduction", "### 1.1 Background", "## 2. Results"]);
  assert.match(md, /^\*\*Important: all incidents must be reported within 24 hours\.\*\*$/m);
  assert.match(md, /^\*\*Note:\*\*$/m);
  assert.match(md, /^\*\*Revenue\*\* grew by 12%/m);
  assert.match(md, /^\|Site\|Incidents\|$/m);
});

test("XLSX: number formats, merged and multi-line cells, pipes, chart placeholder", { skip: skip("workbook.xlsx") }, async () => {
  const md = cleanMarkdown((await sheetToMarkdown(buf("workbook.xlsx"), "xlsx")).markdown);
  assert.match(md, /^\|North\|1234\.5\|12\.5%\|Line one<br>Line two\|$/m);
  assert.match(md, /^\|South\|980\|\|A\\\|B test\|$/m);
  assert.match(md, /^\|West\|\|-4\.0%\|\|$/m);
  assert.match(md, /^\|Total \(all regions\)\|\|\|2214\.5\|$/m);
  assert.match(md, /\[Chart: Revenue by region\]/);
  assert.match(md, /# Targets\n\n\|Year\|Target\|\n\|---\|---\|\n\|2026\|5000\|/);
  assert.ok(!/NaN|Unnamed/.test(md));
});

test("HTML file: complex tables, graphics, code block preserved", { skip: skip("page.html") }, () => {
  const md = cleanMarkdown(htmlStringToMarkdown(fs.readFileSync(new URL("page.html", dir), "utf8"), null, { readability: false }).markdown);
  assert.match(md, /^# Field Test Results$/m);
  assert.match(md, /^\|Sensor\|Temperature \(°C\) \/ Min\|Max\|Comment\|$/m);
  assert.match(md, /^\|\|-0\.5\|33\.1\|Evening run\|$/m);
  assert.match(md, /\[Image: Line chart of daily temperature\]/);
  assert.match(md, /\[Image: Humidity chart\]/);
  assert.match(md, /```\n\| not \| a \| table \|\n\n\n\*keep\* this_exactly {3}as is\n```/);
  for (const t of tables(md)) assert.equal(dividerCount(t), 1);
});

test("PDF: headings from font size, table from aligned columns", { skip: skip("report.pdf") }, async () => {
  const md = cleanMarkdown((await pdfToMarkdownWith(pdfjs, new Uint8Array(buf("report.pdf")))).markdown);
  const headings = md.split("\n").filter((l) => l.startsWith("#"));
  assert.deepEqual(headings, ["# Warehouse Audit 2026", "## 1. Inventory", "### 1.1 Method", "## 2. Recommendations"]);
  assert.match(md, /\|Site\|Units\|Shrinkage\|\n\|---\|---\|---\|\n\|Leeds\|12,400\|0\.6%\|\n\|Bristol\|9,850\|1\.1%\|\n\|Glasgow\|7,020\|\|/);
  assert.match(md, /^Counts were verified by two auditors\.$/m);
});

test("headings DOCX: same-looking headings convert the same way; labels stay bold", { skip: skip("headings.docx") }, async () => {
  const md = cleanMarkdown((await docxToMarkdown(buf("headings.docx"))).markdown);
  const headings = md.split("\n").filter((l) => l.startsWith("#"));
  assert.deepEqual(headings, [
    "# Overview", "# 1 Scope", "# 2 Methods", "# 3 Results",
    "## 3.1 Regional results of the customer satisfaction survey for the northern sales region",
    "## 3.2 Costs", "## 3.3 Staffing", "## 3.4 Risks", "# 4 Discussion", "# Appendix",
  ]);
  assert.match(md, /^\*\*Total\*\*$/m);
  assert.match(md, /^\*\*Note:\*\* labels inside a sentence stay inline\.$/m);
  assert.match(md, /^\|Owner\|Team\|$/m);
});

test("XLSX merges: text once, covered cells empty, column count unchanged", async () => {
  const XLSX = await import("xlsx");
  const ws = XLSX.utils.aoa_to_sheet([["Region", "Q1", "Q2"], ["North", 1, 2], ["", 3, 4], ["Total", "", 10]]);
  ws["!merges"] = [{ s: { r: 1, c: 0 }, e: { r: 2, c: 0 } }, { s: { r: 3, c: 0 }, e: { r: 3, c: 1 } }];
  const wb = XLSX.utils.book_new();
  XLSX.utils.book_append_sheet(wb, ws, "S");
  const data = XLSX.write(wb, { type: "array", bookType: "xlsx" });
  const { markdown } = await sheetToMarkdown(data, "xlsx");
  assert.equal(markdown.trim(), "|Region|Q1|Q2|\n|---|---|---|\n|North|1|2|\n||3|4|\n|Total||10|");
});

// ---- manual.docx: title series, Word list numbering, numbering restarts, bold in cells

const MANUAL_HEADINGS = [
  "# Lab Manual",
  ...[1, 2, 3, 4].flatMap((k) => [
    `## Experiment No. ${k}: ${["Measuring Resistance", "Ohm's Law", "Series Circuits", "Parallel Circuits"][k - 1]}`,
    "### 1. Aim", "### 2. Theory", ...(k === 2 ? ["#### 2.1 Background"] : []), "### 3. Procedure", "### References",
  ]),
];

test("manual DOCX: one level per role, Word numbers kept, lists continue, cell bold dropped", { skip: skip("manual.docx") }, async () => {
  const md = cleanMarkdown((await docxToMarkdown(buf("manual.docx"))).markdown);
  assert.deepEqual(md.split("\n").filter((l) => l.startsWith("#")), MANUAL_HEADINGS);
  // the steps list is interrupted by a paragraph and continues at 4; the nested item keeps "a)"
  const steps = "1. Connect the meter\n2. Switch on the supply\n3. Record the reading\n\nWait until the reading is stable.\n\n4. Repeat three times\n   - a) Use the lowest range first\n5. Switch off the supply";
  assert.equal(md.split(steps).length - 1, 4);
  assert.ok(!md.includes("**Aim**") && !md.includes("**References**"));
  assert.match(md, /^\|Item\|Value\|Notes\|$/m);
  assert.match(md, /^\|Voltage\|5 V\|Uses the \*\*fast\*\* range\|$/m); // emphasis in a sentence kept
  assert.match(md, /^\|Current\|2 mA\|Line one<br>Line two\|$/m); // whole-cell bold dropped
});
