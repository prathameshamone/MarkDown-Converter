// HTML -> Markdown, used for web pages (content script) and HTML/DOCX conversions (popup).
// Mirrored in backend/app/conv/html_md.py.
import { Readability } from "@mozilla/readability";
import TurndownService from "turndown";
import { strikethrough, taskListItems } from "turndown-plugin-gfm";
import {
  HSPAN, LS, cellText, escapeInline, lineStartEscapeIndex, meaningfulAlt, placeholder, renderTable, stripStrong, decodeNumToken, isListMarker,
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
          // merged text is written once (top-left); the other covered cells stay empty
          grid[r + dr][col + dc] = dr === 0 && dc === 0 ? text : HSPAN;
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
  // E = mc<sup>2</sup>, H<sub>2</sub>O: without the tags "mc2" would change the meaning
  td.addRule("supSub", {
    filter: ["sup", "sub"],
    replacement: (c, node) => {
      const tag = node.nodeName.toLowerCase();
      const m = c.match(/^(\s*)([\s\S]*?)(\s*)$/);
      return m[2] ? `${m[1]}<${tag}>${m[2]}</${tag}>${m[3]}` : c;
    },
  });
  td.addRule("preformatted", {
    // <pre> without <code> (syntax highlighters, wikis): a fenced block keeps its lines and
    // needs no escapes. Inside table cells cells stay single-line text instead.
    filter: (node) => node.nodeName === "PRE" && node.firstChild?.nodeName !== "CODE" && !inCell(node),
    replacement: (_c, node) => {
      const text = node.textContent.replace(/\n$/, "");
      const longest = Math.max(2, ...(text.match(/`+/g) || []).map((r) => r.length));
      const fence = "`".repeat(longest + 1);
      return `\n\n${fence}\n${text}\n${fence}\n\n`;
    },
  });
  td.addRule("link", { filter: (node) => node.nodeName === "A" && !!node.getAttribute("href"), replacement: linkReplacement });
  td.addRule("graphic", {
    filter: (node) => ["SVG", "CANVAS"].includes(node.nodeName.toUpperCase()),
    replacement: (_c, node) => graphicBlock(node),
  });
  td.addRule("heading", {
    filter: ["h1", "h2", "h3", "h4", "h5", "h6"],
    replacement: (content, node) => {
      // one line; headings render bold already, so ** inside them is dropped
      const text = stripStrong(content.replace(/\\?\n+/g, " ").replace(/\s+/g, " ").trim());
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
      content = content.replace(/^\n+/, "");
      // Word list numbers (see ooxml.js): the real label replaces the position-based one
      const tok = /^MDXNUM((?:[0-9a-f]{2})*)X[ \t]*/.exec(content);
      if (tok) {
        const label = decodeNumToken(tok[1]);
        content = content.slice(tok[0].length);
        if (isListMarker(label)) prefix = label + " ";
        else {
          prefix = options.bulletListMarker + " ";
          content = label + " " + content;
        }
      }
      const pad = " ".repeat(prefix.length);
      content = content.replace(/\n+$/, "\n").replace(/\n/gm, "\n" + pad);
      return prefix + content + (node.nextSibling && !/\n$/.test(content) ? "\n" : "");
    },
  });
  return td;
}

function inCell(node) {
  for (let p = node.parentNode; p; p = p.parentNode) if (p.nodeName === "TD" || p.nodeName === "TH") return true;
  return false;
}

/**
 * Links. Parentheses in the URL stay unescaped when balanced (CommonMark allows that); a URL
 * with spaces or unbalanced parentheses uses <...>. A title that only repeats the link text
 * (Wikipedia adds one to nearly every link) is dropped; any other title is kept.
 */
function linkReplacement(content, node) {
  const href = node.getAttribute("href");
  if (!content.trim()) return content;
  let depth = 0;
  let balanced = true;
  for (const ch of href) {
    if (ch === "(") depth++;
    else if (ch === ")" && --depth < 0) balanced = false;
  }
  const dest = /[\s<>]/.test(href) || !balanced || depth !== 0 ? `<${href.replace(/[<>]/g, (c) => encodeURIComponent(c))}>` : href;
  const norm = (t) => t.replace(/\\(.)/g, "$1").replace(/[*_`]/g, "").replace(/\s+/g, " ").trim().toLowerCase();
  const title = (node.getAttribute("title") || "").replace(/\s+/g, " ").trim();
  const titlePart = title && norm(title) !== norm(content) ? ` "${title.replace(/"/g, '\\"')}"` : "";
  return `[${content}](${dest}${titlePart})`;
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

// ------------------------------------------------------------------ page clutter and hidden text

const HIDDEN_STYLE = /(?:^|;)\s*(?:display\s*:\s*none|visibility\s*:\s*hidden)\s*(?:!\s*important\s*)?(?=;|$)/i;
const DISPLAY = /(?:^|;)\s*display\s*:\s*([a-z-]+)/gi;
const SIMPLE_SEL = /^([a-z][a-z0-9-]*)?([.#])([A-Za-z_][\w-]*)$/;
const TOKEN = /[.#][A-Za-z_][\w-]*/g;
const SKIP_LINK = /^\s*skip\b/i;
const CLUTTER = /(?:^|[-_])(?:cookies?|consent|gdpr|advert|advertisement|ads?|promo|sponsor(?:ed)?)(?:[-_]|$)/i;

/** [selector, declarations, top level] of every rule; at-rule blocks (@media) are nested. */
function* cssRules(css, top = true) {
  css = css.replace(/\/\*[\s\S]*?\*\//g, "");
  let i = 0;
  while (i < css.length) {
    const j = css.indexOf("{", i);
    if (j < 0) return;
    const sel = css.slice(i, j).split(";").pop().trim(); // after "@import ...;" statements
    let depth = 1, k = j + 1;
    while (k < css.length && depth) {
      if (css[k] === "{") depth++;
      else if (css[k] === "}") depth--;
      k++;
    }
    const body = css.slice(j + 1, k - 1);
    if (sel.startsWith("@")) yield* cssRules(body, false);
    else yield [sel, body, top];
    i = k;
  }
}

/**
 * "tag|kind|name" keys ("" tag for any) that the page's own CSS hides with a simple top-level
 * rule (.menu { display: none }) and no rule anywhere shows again (@media … { .menu { display: block } }).
 */
export function hiddenSelectors(cssTexts) {
  const hidden = new Set();
  const shown = new Set();
  for (const css of cssTexts) {
    for (const [sel, body, top] of cssRules(css)) {
      const m = [...body.matchAll(DISPLAY)];
      if (!m.length) continue;
      if (m[m.length - 1][1].toLowerCase() === "none") {
        if (!top) continue;
        for (const part of sel.split(",")) {
          const sm = part.trim().match(SIMPLE_SEL);
          if (sm) hidden.add(`${(sm[1] || "").toLowerCase()}|${sm[2]}|${sm[3]}`);
        }
      } else for (const t of sel.match(TOKEN) || []) shown.add(t);
    }
  }
  return new Set([...hidden].filter((h) => { const [, kind, name] = h.split("|"); return !shown.has(kind + name); }));
}

function isHidden(el, rules) {
  if (el.hasAttribute("hidden") && String(el.getAttribute("hidden")).toLowerCase() !== "until-found") return true;
  if (HIDDEN_STYLE.test(el.getAttribute("style") || "")) return true;
  if (rules.size) {
    const tag = el.nodeName.toLowerCase();
    const names = (el.getAttribute("class") || "").split(/\s+/).filter(Boolean).map((c) => [".", c]);
    if (el.getAttribute("id")) names.push(["#", el.getAttribute("id")]);
    for (const [kind, name] of names) if (rules.has(`${tag}|${kind}|${name}`) || rules.has(`|${kind}|${name}`)) return true;
  }
  return false;
}

const textLen = (el) => (el.textContent || "").replace(/\s+/g, "").length;
const under = (el, set) => { for (let n = el; n; n = n.parentNode) if (set.has(n)) return true; return false; };

export const HIDDEN_MARK = "(hidden on the page)";
const FIRST_INSIDE = {
  TABLE: ["TD", "TH"], THEAD: ["TD", "TH"], TBODY: ["TD", "TH"], TFOOT: ["TD", "TH"], TR: ["TD", "TH"],
  UL: ["LI"], OL: ["LI"], MENU: ["LI"], DL: ["DT", "DD"],
};

// elements the mark goes in front of (no text of their own, or text that must stay as is)
const BEFORE = new Set(["IMG", "BR", "HR", "INPUT", "PRE", "CODE", "SVG", "CANVAS", "VIDEO", "AUDIO", "PICTURE", "IFRAME",
  "OBJECT", "EMBED", "SELECT", "TEXTAREA", "MATH"]);
// blocks the mark goes into (so it starts their first line) rather than in front of
const INTO = new Set(["P", "DIV", "SECTION", "ARTICLE", "ASIDE", "MAIN", "HEADER", "FOOTER", "BLOCKQUOTE", "FIGURE",
  "FIGCAPTION", "DETAILS", "SUMMARY", "H1", "H2", "H3", "H4", "H5", "H6", "LI", "DT", "DD", "TD", "TH",
  "SPAN", "A", "STRONG", "B", "EM", "I", "LABEL", "CENTER", "FONT", "SMALL"]);

const hasContent = (el) => !!(el.textContent || "").trim() || el.nodeName === "IMG" || el.getElementsByTagName("img").length > 0;

function firstDescendant(el, names) {
  for (const d of Array.from(el.getElementsByTagName("*"))) if (names.includes(d.nodeName)) return d;
  return null;
}

/** Puts HIDDEN_MARK at the start of the first line of a hidden block that holds text or an image. */
function markHidden(el) {
  if (!hasContent(el)) return; // nothing a reader could lose
  const doc = el.ownerDocument;
  const before = (n) => n.parentNode?.insertBefore(doc.createTextNode(" " + HIDDEN_MARK + " "), n);
  if (BEFORE.has(el.nodeName.toUpperCase())) return before(el);
  let target = el;
  for (;;) {
    if (FIRST_INSIDE[target.nodeName]) {
      const cell = firstDescendant(target, FIRST_INSIDE[target.nodeName]);
      if (!cell) return before(target);
      target = cell;
      continue;
    }
    const first = Array.from(target.childNodes).find((c) => c.nodeType === 1 || (c.nodeType === 3 && c.nodeValue.trim()));
    if (first?.nodeType === 1 && (INTO.has(first.nodeName.toUpperCase()) || FIRST_INSIDE[first.nodeName]) && hasContent(first)) {
      target = first;
      continue;
    }
    target.insertBefore(doc.createTextNode(HIDDEN_MARK + " "), target.firstChild);
    return;
  }
}

/**
 * Removes skip links and, when the page marks its content with <main> or <article>, the page's
 * navigation, header and cookie or ad banners around it (unless that would leave little text).
 * Hidden elements (hidden attribute, display:none, visibility:hidden, also by a simple rule in
 * the page's own CSS) are kept, marked HIDDEN_MARK once per hidden block, so nothing in the file
 * is lost. Changes root (pass a copy). Mirrors prune_page in html_md.py.
 */
export function prunePage(root, cssTexts) {
  const rules = hiddenSelectors(cssTexts);
  const drop = new Set();
  const mark = (el) => { if (!under(el, drop)) drop.add(el); };
  let all = Array.from(root.getElementsByTagName("*"));
  for (const el of all) {
    if (el.nodeName === "A" && (el.getAttribute("href") || "").startsWith("#") && SKIP_LINK.test(el.textContent || "")) mark(el);
  }
  const mains = all.filter((el) => el.nodeName === "MAIN" || el.nodeName === "ARTICLE" || (el.getAttribute("role") || "").toLowerCase() === "main");
  if (mains.some((el) => (el.textContent || "").trim().split(/\s+/).filter(Boolean).length >= 20)) {
    const content = new Set(mains);
    const around = new Set();
    for (const m of mains) for (let n = m.parentNode; n; n = n.parentNode) around.add(n);
    for (const el of all) {
      if (around.has(el) || under(el, content)) continue; // the content, inside it, or around it
      const role = (el.getAttribute("role") || "").toLowerCase();
      const tokens = (el.getAttribute("class") || "").split(/\s+/).filter(Boolean);
      if (el.getAttribute("id")) tokens.push(el.getAttribute("id"));
      if (el.nodeName === "NAV" || el.nodeName === "HEADER" || role === "navigation" || role === "banner" || tokens.some((t) => CLUTTER.test(t))) mark(el);
    }
  }
  const total = textLen(root);
  let removed = 0;
  for (const el of drop) removed += textLen(el);
  if (!(total && total - removed < 0.25 * total)) { // else most of the page would go: keep it
    for (const el of drop) el.parentNode?.removeChild(el);
    all = Array.from(root.getElementsByTagName("*"));
  }
  const hidden = new Set();
  for (const el of all) if (isHidden(el, rules) && !under(el, hidden)) hidden.add(el);
  for (const el of hidden) markHidden(el);
  return root;
}

const pageStyles = (doc) => Array.from(doc.getElementsByTagName("style")).map((s) => s.textContent || "");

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
    : htmlToMarkdown(doc.body ? prunePage(doc.body.cloneNode(true), pageStyles(doc)) : "");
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
  if (!readability) {
    // a whole file: skip links and the page's navigation/banners go; hidden text stays, marked
    const body = doc.body ? prunePage(doc.body, pageStyles(doc)) : doc.body;
    return { title: doc.title || "", markdown: htmlToMarkdown(body), rawChars: html.length };
  }
  const r = documentToMarkdown(doc);
  return { ...r, source: baseUrl || r.source, rawChars: html.length };
}
