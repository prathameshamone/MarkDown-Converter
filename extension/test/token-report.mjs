// Compares size and token counts of two folders of converted Markdown files.
// Usage: node test/token-report.mjs <before-dir> <after-dir>
import fs from "node:fs";
import path from "node:path";
import { countTokens } from "../src/lib/tokens.js";

const [before, after] = process.argv.slice(2);
const files = fs.readdirSync(after).filter((f) => f.endsWith(".md")).sort();
const rows = [];
let tb = 0, ta = 0, bb = 0, ba = 0;
for (const f of files) {
  const read = (d) => (fs.existsSync(path.join(d, f)) ? fs.readFileSync(path.join(d, f), "utf8") : null);
  const b = read(before), a = read(after);
  if (b === null || a === null || b.startsWith("Error:") || a.startsWith("Error:")) continue;
  const [bt, at] = [countTokens(b), countTokens(a)];
  const [bs, as] = [Buffer.byteLength(b), Buffer.byteLength(a)];
  tb += bt; ta += at; bb += bs; ba += as;
  rows.push([f, bs, as, bt, at]);
}
const pct = (x, y) => (x ? `${(((y - x) / x) * 100).toFixed(0)}%` : "");
console.log("| File | Bytes before | Bytes after | Tokens before | Tokens after | Change |");
console.log("|---|---:|---:|---:|---:|---:|");
for (const [f, bs, as, bt, at] of rows) console.log(`| ${f} | ${bs} | ${as} | ${bt} | ${at} | ${pct(bt, at)} |`);
console.log(`| **Total** | ${bb} | ${ba} | ${tb} | ${ta} | ${pct(tb, ta)} |`);
