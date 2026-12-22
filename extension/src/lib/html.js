// HTML -> Markdown, used for web pages (content script) and HTML/DOCX conversions (popup).
// Mirrored in backend/app/conv/html_md.py.
import { Readability } from "@mozilla/readability";
import TurndownService from "turndown";
import { strikethrough, taskListItems } from "turndown-plugin-gfm";
import {
  HSPAN, LS, cellText, escapeInline, lineStartEscapeIndex, meaningfulAlt, placeholder, renderTable, unwrapStrong,
} from "./markdown.js";

// Private-use characters delimit cells/rows while Turndown converts a table bottom-up.
const CELL_OPEN = "\uE001", CELL_CLOSE = "\uE002", ROW_OPEN = "\uE003", ROW_CLOSE = "\uE004";
const CAP_OPEN = "\uE005", CAP_CLOSE = "\uE006";
const MARKERS = /[\uE001-\uE006]/g;

const BLOCKS = new Set([
  "ADDRESS", "ARTICLE", "ASIDE", "BLOCKQUOTE", "BODY", "CAPTION", "CENTER", "DD", "DETAILS", "DIALOG", "DIR",
  "DIV", "DL", "DT", "FIELDSET", "FIGCAPTION", "FIGURE", "FOOTER", "FORM", "H1", "H2", "H3", "H4", "H5", "H6",
  "HEADER", "HGROUP", "HR", "LI", "MAIN", "MENU", "NAV", "OL", "P", "PRE", "SECTION", "SUMMARY", "TABLE",
  "TBODY", "TD", "TFOOT", "TH", "THEAD", "TR", "UL",
]);
// Containers whose text starts a Markdown line (so `1. x` there would become a list).
const LINE_CONTAINERS = new Set([
  "ADDRESS", "ARTICLE", "ASIDE", "BLOCKQUOTE", "BODY", "CAPTION", "CENTER", "DD", "DETAILS", "DIALOG", "DIV",
  "DT", "FIELDSET", "FIGCAPTION", "FIGURE", "FOOTER", "FORM", "HEADER", "LI", "MAIN", "NAV", "P", "SECTION",
  "SUMMARY",
]);
// Inline elements Turndown outputs without any prefix.
const TRANSPARENT = new Set([
  "SPAN", "FONT", "U", "INS", "MARK", "SMALL", "BIG", "ABBR", "CITE", "DFN", "TIME", "DATA", "LABEL",
  "BDI", "BDO", "Q", "VAR", "SUB", "SUP", "WBR", "NOBR", "O:P",
]);

function isWhitespaceText(n) {
  return n.nodeType === 3 && !/\S/.test(n.nodeValue);
}

function isLineStart(textNode) {
  let n = textNode;
  for (;;) {
    let prev = n.previousSibling;
    while (prev && (isWhitespaceText(prev) || prev.nodeType === 8)) prev = prev.previousSibling;
    if (prev) return prev.nodeName === "BR" || BLOCKS.has(prev.nodeName);
    const parent = n.parentNode;
    if (!parent || LINE_CONTAINERS.has(parent.nodeName)) return true;
    if (!TRANSPARENT.has(parent.nodeName)) return false;
    n = parent;
  }
}

function insideAny(node, names) {
  for (let p = node.parentNode; p; p = p.parentNode) if (names.has(p.nodeName)) return true;
  return false;
}
const SKIP_LINE_START = new Set(["PRE", "CODE", "TD", "TH", "H1", "H2", "H3", "H4", "H5", "H6"]);

/** Marks characters that would turn a line into block syntax (`1. `, `# `, `- `, `> `...). */
function markLineStarts(root) {
  const stack = [root];
  while (stack.length) {
    const node = stack.pop();
    for (let c = node.lastChild; c; c = c.previousSibling) stack.push(c);
    if (node.nodeType !== 3 || !/\S/.test(node.nodeValue)) continue;
    if (insideAny(node, SKIP_LINE_START) || !isLineStart(node)) continue;
    const text = node.nodeValue;
    const lead = /^\s*/.exec(text)[0];
    const i = lineStartEscapeIndex(text.slice(lead.length));
    if (i >= 0) node.nodeValue = text.slice(0, lead.length + i) + LS + text.slice(lead.length + i);
  }
}

// ------------------------------------------------------------------ tables

function ownRows(table) {
  const rows = [];
  const walk = (el) => {
    for (const c of Array.from(el.children)) {
      if (c.nodeName === "TR") rows.push(c);
      else if (["THEAD", "TBODY", "TFOOT"].includes(c.nodeName)) walk(c);
    }
  };
  walk(table);
  return rows;
}

const spanOf = (el, attr) => {
  const n = parseInt(el.getAttribute(attr) || "1", 10);
  return Number.isFinite(n) && n > 0 ? Math.min(n, 1000) : 1;
};

function parseMarked(content) {
  const caption = [...content.matchAll(/\uE005([\s\S]*?)\uE006/g)].map((m) => m[1].trim()).join(" ");
  const rows = [...content.matchAll(/\uE003([\s\S]*?)\uE004/g)].map((m) =>
    [...m[1].matchAll(/\uE001([\s\S]*?)\uE002/g)].map((c) => c[1]),
  );
  return { caption, rows };
}

function tableReplacement(content, node) {
  const { caption, rows: mdRows } = parseMarked(content);
  const trs = ownRows(node);
  const grid = [];
  trs.forEach((tr, r) => {
    const cells = Array.from(tr.children).filter((c) => c.nodeName === "TD" || c.nodeName === "TH");
    const md = mdRows[r] || [];
    grid[r] ??= [];
    let col = 0;
    cells.forEach((cell, k) => {
      while (grid[r][col] !== undefined) col++;
      const text = cellText(md[k]);
      const cs = spanOf(cell, "colspan");
      const rs = Math.min(spanOf(cell, "rowspan"), trs.length - r);
      for (let dr = 0; dr < rs; dr++) {
        grid[r + dr] ??= [];
        for (let dc = 0; dc < cs; dc++) {
          // vertical merges repeat the text so every row stays self-contained
          grid[r + dr][col + dc] = dc === 0 ? text : HSPAN;
        }
      }
      col += cs;
    });
  });

  const width = grid.reduce((w, r) => Math.max(w, r.length), 0);
  const capText = caption ? cellText(caption).replace(/<br>/g, " ") : "";
  if (width <= 1) {
    // single-column / layout table: keep its content as ordinary blocks
    const blocks = mdRows.flat().map((s) => s.replace(MARKERS, "").trim()).filter(Boolean);
    return "\n\n" + [capText, ...blocks].filter(Boolean).join("\n\n") + "\n\n";
  }

  let headerRows = 0;
  const inThead = trs.map((tr) => tr.parentNode.nodeName === "THEAD");
  if (inThead[0]) while (headerRows < trs.length && inThead[headerRows]) headerRows++;
  else {
    while (
      headerRows < trs.length &&
      Array.from(trs[headerRows].children).every((c) => c.nodeName === "TH")
    ) headerRows++;
  }
  // Header rows also extend over rows covered by a header cell's rowspan.
  if (headerRows >= trs.length) headerRows = 1;

  const table = renderTable(grid, { headerRows });
  return "\n\n" + (capText ? capText + "\n\n" : "") + table + "\n\n";
}

// ------------------------------------------------------------------ images & graphics

function imageReplacement(_content, node) {
  const alt = node.getAttribute("alt") || "";
  let src = node.getAttribute("src") || "";
  const dataSrc = node.getAttribute("data-src") || "";
  if ((!src || src.startsWith("data:")) && /^https?:/i.test(dataSrc)) src = dataSrc;
  if (/^https?:\/\//i.test(src)) {
    const title = node.getAttribute("title");
    const t = title ? ` "${title.replace(/"/g, '\\"')}"` : "";
    const a = alt.replace(/\s+/g, " ").trim().replace(/([[\]\\])/g, "\\$1");
    return `![${a}](${src.replace(/[()\s]/g, encodeURIComponent)}${t})`;
  }
  return placeholder("Image", alt); // embedded/data/relative images: never inline base64
}

function graphicLabel(node) {
  const aria = node.getAttribute("aria-label");
  if (aria) return aria;
  const title = Array.from(node.childNodes).find((c) => (c.nodeName || "").toLowerCase() === "title");
  return title ? title.textContent : "";
}

function graphicReplacement(node) {
  const hidden = node.getAttribute("aria-hidden") === "true" || /^(presentation|none)$/.test(node.getAttribute("role") || "");
  if (hidden) return "";
  const label = graphicLabel(node);
  if (meaningfulAlt(label)) return placeholder("Image", label);
  // Unlabelled small SVGs are icons; unlabelled canvases and large SVGs are figures.
  const big = Math.max(+node.getAttribute("width") || 0, +node.getAttribute("height") || 0) >= 100;
  return node.nodeName === "CANVAS" || big ? placeholder("Image", "") : "";
}

function graphicBlock(node) {
  const r = graphicReplacement(node);
  return r ? `\n\n${r}\n\n` : "";
}

// ------------------------------------------------------------------ Turndown setup

function makeTurndown() {
  const td = new TurndownService({
    headingStyle: "atx",
    codeBlockStyle: "fenced",
    bulletListMarker: "-",
    emDelimiter: "*",
    strongDelimiter: "**",
    hr: "---",
    br: "\\",
    blankReplacement: (content, node) => {
      const name = node.nodeName.toUpperCase();
      if (name === "SVG" || name === "CANVAS") return graphicBlock(node);
      return node.isBlock ? "\n\n" : "";
    },
  });
  td.escape = escapeInline;
  td.use([strikethrough, taskListItems]);
  td.remove(["script", "style", "noscript", "template", "button", "input", "select", "textarea", "iframe", "object", "embed"]);

  td.addRule("tableCell", { filter: ["th", "td"], replacement: (c) => CELL_OPEN + c + CELL_CLOSE });
  td.addRule("tableRow", { filter: "tr", replacement: (c) => ROW_OPEN + c + ROW_CLOSE });
  td.addRule("tableSection", { filter: ["thead", "tbody", "tfoot"], replacement: (c) => c });
  td.addRule("tableCaption", { filter: "caption", replacement: (c) => CAP_OPEN + c + CAP_CLOSE });
  td.addRule("table", { filter: "table", replacement: tableReplacement });
  td.addRule("image", { filter: "img", replacement: imageReplacement });
  td.addRule("graphic", {
    filter: (node) => ["SVG", "CANVAS"].includes(node.nodeName.toUpperCase()),
    replacement: (_c, node) => graphicBlock(node),
  });
  td.addRule("heading", {
    filter: ["h1", "h2", "h3", "h4", "h5", "h6"],
    replacement: (content, node) => {
      // one line; a heading that is bold all over renders the same without the **
      const text = unwrapStrong(content.replace(/\\?\n+/g, " ").replace(/\s+/g, " ").trim());
      return text ? `\n\n${"#".repeat(+node.nodeName.charAt(1))} ${text}\n\n` : "";
    },
  });
  td.addRule("listItem", {
    filter: "li",
    replacement: (content, node, options) => {
      const parent = node.parentNode;
      let prefix = options.bulletListMarker + " ";
      if (parent.nodeName === "OL") {
        const start = parseInt(parent.getAttribute("start") || "1", 10);
        const index = Array.from(parent.children).indexOf(node);
        prefix = `${(Number.isFinite(start) ? start : 1) + index}. `;
      }
      const pad = " ".repeat(prefix.length);
      content = content.replace(/^\n+/, "").replace(/\n+$/, "\n").replace(/\n/gm, "\n" + pad);
      return prefix + content + (node.nextSibling && !/\n$/.test(content) ? "\n" : "");
    },
  });
  return td;
}

let _td;
function parseHtml(html) {
  return new DOMParser().parseFromString(html || "", "text/html");
}

/** Converts an HTML string or DOM node. The node is modified (line-start marks): pass a copy. */
export function htmlToMarkdown(input) {
  const root = typeof input === "string" ? parseHtml(input).body : input;
  if (!root) return "";
  markLineStarts(root);
  _td ??= makeTurndown();
  return _td.turndown(root).replace(MARKERS, "").replace(new RegExp(LS, "g"), "");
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
  const markdown = article?.content
    ? htmlToMarkdown(article.content)
    : htmlToMarkdown(doc.body ? doc.body.cloneNode(true) : "");
  return {
    title: (article?.title || doc.title || "").trim(),
    markdown,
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
    markdown: htmlToMarkdown(div),
    source: document.URL,
    rawChars: div.innerHTML.length,
    isPage: true,
  };
}

/** Parses an HTML string (e.g. fetched from a link) as if it lived at baseUrl. */
export function htmlStringToMarkdown(html, baseUrl, { readability = true } = {}) {
  const doc = parseHtml(html);
  if (baseUrl) {
    const base = doc.createElement("base");
    base.href = baseUrl;
    doc.head.prepend(base);
  }
  if (!readability) return { title: doc.title || "", markdown: htmlToMarkdown(doc.body), rawChars: html.length };
  const r = documentToMarkdown(doc);
  return { ...r, source: baseUrl || r.source, rawChars: html.length };
}
