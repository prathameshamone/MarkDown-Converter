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
  assert.match(md, /^\|East\|450\|470\|\|$/m);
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
  assert.deepEqual(headings, ["# Quarterly Safety Report", "## 1. Introduction", "### 1.1 Background", "#### Key Findings", "## 2. Results"]);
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
  assert.match(md, /## Targets\n\n\|Year\|Target\|\n\|---\|---\|\n\|2026\|5000\|/);
  assert.ok(!/NaN|Unnamed/.test(md));
});

test("HTML file: complex tables, graphics, code block preserved", { skip: skip("page.html") }, () => {
  const md = cleanMarkdown(htmlStringToMarkdown(fs.readFileSync(new URL("page.html", dir), "utf8"), null, { readability: false }).markdown);
  assert.match(md, /^# Field Test Results$/m);
  assert.match(md, /^\|Sensor\|Temperature \(°C\) \/ Min\|Temperature \(°C\) \/ Max\|Comment\|$/m);
  assert.match(md, /^\|S-3\|-0\.5\|33\.1\|Evening run\|$/m);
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
