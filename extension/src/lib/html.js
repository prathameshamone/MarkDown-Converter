// HTML -> Markdown, used for web pages (content script) and HTML/DOCX conversions (popup).
import { Readability } from "@mozilla/readability";
import TurndownService from "turndown";
import { gfm } from "turndown-plugin-gfm";

function makeTurndown() {
  const td = new TurndownService({
    headingStyle: "atx",
    codeBlockStyle: "fenced",
    bulletListMarker: "-",
    emDelimiter: "*",
    hr: "---",
  });
  td.use(gfm);
  td.remove(["script", "style", "noscript", "iframe", "svg", "canvas", "form", "button", "input", "select", "textarea", "template"]);
  return td;
}

let _td;
export function htmlToMarkdown(html) {
  _td ??= makeTurndown();
  return _td.turndown(html || "");
}

/** Converts a whole document, keeping only the main article content when Readability finds one. */
export function documentToMarkdown(doc) {
  const rawChars = doc.documentElement?.outerHTML.length ?? 0;
  let article = null;
  try {
    article = new Readability(doc.cloneNode(true), { charThreshold: 300 }).parse();
  } catch {
    /* fall back to full body */
  }
  const html = article?.content || doc.body?.innerHTML || "";
  return {
    title: (article?.title || doc.title || "").trim(),
    markdown: htmlToMarkdown(html),
    source: doc.URL,
    rawChars,
    isPage: true,
  };
}

export function selectionToMarkdown(sel) {
  if (!sel || sel.isCollapsed) return null;
  const div = document.createElement("div");
  for (let i = 0; i < sel.rangeCount; i++) div.appendChild(sel.getRangeAt(i).cloneContents());
  return {
    title: `Selection from ${document.title}`.trim(),
    markdown: htmlToMarkdown(div.innerHTML),
    source: document.URL,
    rawChars: div.innerHTML.length,
    isPage: true,
  };
}

/** Parses an HTML string (e.g. fetched from a link) as if it lived at baseUrl. */
export function htmlStringToMarkdown(html, baseUrl) {
  const doc = new DOMParser().parseFromString(html, "text/html");
  if (baseUrl) {
    const base = doc.createElement("base");
    base.href = baseUrl;
    doc.head.prepend(base);
  }
  const r = documentToMarkdown(doc);
  return { ...r, source: baseUrl || r.source, rawChars: html.length };
}
