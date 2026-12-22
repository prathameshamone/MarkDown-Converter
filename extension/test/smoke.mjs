// Manual check: node test/smoke.mjs styled.docx page.html ...   (files from ../samples/files)
import "./setup.mjs";
import fs from "node:fs";
import { docxToMarkdown, sheetToMarkdown } from "../src/lib/office.js";
import { htmlStringToMarkdown } from "../src/lib/html.js";
import { cleanMarkdown } from "../src/lib/cleanup.js";
import { pdfToMarkdownWith } from "../src/lib/pdf-extract.js";
import * as pdfjs from "pdfjs-dist/legacy/build/pdf.mjs";

const S = new URL("../../samples/files/", import.meta.url);
const buf = (f) => {
  const b = fs.readFileSync(new URL(f, S));
  return b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength);
};
for (const f of process.argv.slice(2)) {
  let md;
  if (f.endsWith(".pdf")) md = (await pdfToMarkdownWith(pdfjs, new Uint8Array(buf(f)))).markdown;
  else if (f.endsWith(".docx")) md = (await docxToMarkdown(buf(f))).markdown;
  else if (f.endsWith(".html")) md = htmlStringToMarkdown(fs.readFileSync(new URL(f, S), "utf8"), null, { readability: false }).markdown;
  else md = (await sheetToMarkdown(buf(f), f.split(".").pop())).markdown;
  console.log(`=========== ${f}\n` + cleanMarkdown(md));
}
