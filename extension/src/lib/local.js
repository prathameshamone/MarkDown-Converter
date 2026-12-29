// Offline converters that run entirely inside the browser.
import * as pdfjsLib from "pdfjs-dist";
import { htmlStringToMarkdown } from "./html.js";
import { docxToMarkdown, sheetToMarkdown } from "./office.js";
import { pdfToMarkdownWith } from "./pdf-extract.js";

if (globalThis.chrome?.runtime?.getURL) {
  pdfjsLib.GlobalWorkerOptions.workerSrc = chrome.runtime.getURL("pdf.worker.min.mjs");
}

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
  if (SHEETS.has(ext)) return sheetToMarkdown(await blob.arrayBuffer(), ext);
  if (HTML.has(ext)) {
    // A local file is converted whole (no article extraction): skip links and, around a
    // <main>/<article>, the page's navigation, header and cookie/ad banners are dropped; hidden
    // elements are kept, marked "(hidden on the page)" (prunePage in html.js).
    const r = htmlStringToMarkdown(await blob.text(), null, { readability: false });
    return { markdown: r.markdown, title: r.title || null };
  }
  const text = await blob.text();
  if (ext in CODE_LANG) return { markdown: "```" + CODE_LANG[ext] + "\n" + text.replace(/\s+$/, "") + "\n```" };
  return { markdown: text };
}

// ------------------------------------------------------------------ PDF

export async function pdfToMarkdown(buf) {
  const r = await pdfToMarkdownWith(pdfjsLib, new Uint8Array(buf));
  if (!r.markdown.replace(/\[[^\]]*not converted\]/g, "").trim()) throw new Error("PDF has no text layer (scanned image?)");
  return r;
}
