// Offline converters that run entirely inside the browser.
import * as pdfjsLib from "pdfjs-dist";
import mammoth from "mammoth";
import * as XLSX from "xlsx";
import { htmlToMarkdown, htmlStringToMarkdown } from "./html.js";

pdfjsLib.GlobalWorkerOptions.workerSrc = chrome.runtime.getURL("pdf.worker.min.mjs");

const CODE_LANG = {
  js: "javascript", mjs: "javascript", cjs: "javascript", ts: "typescript", tsx: "tsx", jsx: "jsx",
  py: "python", java: "java", kt: "kotlin", c: "c", h: "c", cpp: "cpp", cc: "cpp", hpp: "cpp",
  cs: "csharp", go: "go", rs: "rust", rb: "ruby", php: "php", swift: "swift", scala: "scala",
  sh: "bash", bash: "bash", ps1: "powershell", bat: "bat", sql: "sql", r: "r", lua: "lua", dart: "dart",
  css: "css", scss: "scss", vue: "vue", svelte: "svelte",
  json: "json", jsonl: "json", xml: "xml", yaml: "yaml", yml: "yaml", toml: "toml", ini: "ini",
};
const PLAIN_TEXT = new Set(["txt", "md", "markdown", "rst", "log", "text", "cfg", "conf", "env"]);
const SHEETS = new Set(["xlsx", "xlsm", "xls", "ods", "csv", "tsv"]);
const HTML = new Set(["html", "htm", "xhtml"]);

export const extOf = (name) => (name.match(/\.([^.\\/]+)$/)?.[1] || "").toLowerCase();

export function canConvertLocally(name, mime = "") {
  const ext = extOf(name);
  return (
    ext === "pdf" || ext === "docx" || SHEETS.has(ext) || HTML.has(ext) ||
    PLAIN_TEXT.has(ext) || ext in CODE_LANG || (!ext && mime.startsWith("text/"))
  );
}

export async function convertLocally(blob, name) {
  const ext = extOf(name);
  if (ext === "pdf") return pdfToMarkdown(await blob.arrayBuffer());
  if (ext === "docx") return docxToMarkdown(await blob.arrayBuffer());
  if (SHEETS.has(ext)) return sheetToMarkdown(blob, ext);
  if (HTML.has(ext)) return { markdown: htmlStringToMarkdown(await blob.text()).markdown };
  const text = await blob.text();
  if (ext in CODE_LANG) return { markdown: "```" + CODE_LANG[ext] + "\n" + text.replace(/\s+$/, "") + "\n```" };
  return { markdown: text };
}

async function pdfToMarkdown(buf) {
  const task = pdfjsLib.getDocument({ data: new Uint8Array(buf), isEvalSupported: false });
  const pdf = await task.promise;
  try {
    const pages = [];
    for (let i = 1; i <= pdf.numPages; i++) {
      const page = await pdf.getPage(i);
      const content = await page.getTextContent();
      let s = "";
      for (const item of content.items) {
        if (!("str" in item)) continue;
        s += item.str;
        if (item.hasEOL) s += "\n";
      }
      pages.push(s.replace(/[ \t]+/g, " ").trim());
      page.cleanup();
    }
    const text = pages.filter(Boolean).join("\n\n");
    if (!text.trim()) throw new Error("PDF has no text layer (scanned image?)");
    const meta = await pdf.getMetadata().catch(() => null);
    return { markdown: text, title: meta?.info?.Title || null };
  } finally {
    await task.destroy();
  }
}

async function docxToMarkdown(buf) {
  const { value: html } = await mammoth.convertToHtml(
    { arrayBuffer: buf },
    // Drop embedded images: base64 blobs are pure token waste.
    { convertImage: mammoth.images.imgElement(async () => ({ src: "" })) },
  );
  return { markdown: htmlToMarkdown(html) };
}

const cell = (v) => String(v ?? "").replace(/\|/g, "\\|").replace(/\r?\n/g, " ").trim();

function rowsToTable(rows) {
  rows = rows.filter((r) => r.some((c) => cell(c) !== ""));
  if (!rows.length) return "";
  let width = 0;
  for (const r of rows) r.forEach((c, i) => { if (cell(c) !== "") width = Math.max(width, i + 1); });
  const norm = rows.map((r) => Array.from({ length: width }, (_, i) => cell(r[i])));
  const [head, ...body] = norm;
  return [
    `| ${head.join(" | ")} |`,
    `| ${head.map(() => "---").join(" | ")} |`,
    ...body.map((r) => `| ${r.join(" | ")} |`),
  ].join("\n");
}

async function sheetToMarkdown(blob, ext) {
  const wb =
    ext === "csv" || ext === "tsv"
      ? XLSX.read(await blob.text(), { type: "string", raw: true, FS: ext === "tsv" ? "\t" : undefined })
      : XLSX.read(await blob.arrayBuffer(), { type: "array", dense: true });
  const single = wb.SheetNames.length === 1;
  const parts = wb.SheetNames.map((nm) => {
    const rows = XLSX.utils.sheet_to_json(wb.Sheets[nm], { header: 1, raw: false, defval: "" });
    const table = rowsToTable(rows);
    return single ? table : `## ${nm}\n\n${table || "*(empty sheet)*"}`;
  });
  return { markdown: parts.join("\n\n") };
}
