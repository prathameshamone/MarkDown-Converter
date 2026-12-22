// Debug helper: prints the positioned text items pdf.js extracts from a PDF.
// Usage: node test/dump-pdf.mjs <file.pdf>
import fs from "node:fs";
import * as pdfjs from "pdfjs-dist/legacy/build/pdf.mjs";

const data = new Uint8Array(fs.readFileSync(process.argv[2]));
const pdf = await pdfjs.getDocument({ data, isEvalSupported: false, fontExtraProperties: true }).promise;
for (let p = 1; p <= pdf.numPages; p++) {
  const page = await pdf.getPage(p);
  await page.getOperatorList();
  const tc = await page.getTextContent();
  for (const it of tc.items) {
    if (!("str" in it)) continue;
    let font = "";
    try { const f = page.commonObjs.get(it.fontName); font = f?.name + " bold=" + f?.bold; } catch (e) { font = "ERR " + e.message; }
    console.log(JSON.stringify({ s: it.str, x: +it.transform[4].toFixed(1), y: +(-it.transform[5]).toFixed(1), w: +it.width.toFixed(1), size: +Math.hypot(it.transform[2], it.transform[3]).toFixed(1), eol: it.hasEOL, font }));
  }
}
