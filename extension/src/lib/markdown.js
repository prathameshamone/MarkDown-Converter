// Shared Markdown helpers used by every converter (mirrored in backend/app/conv/markdown.py):
//  - minimal escaping: only characters that would otherwise change how the text renders
//  - one table renderer (one line per row, one divider, consistent column count)
//  - placeholders for images/charts that cannot be converted
//  - tidy-up of whitespace that never touches code blocks

/** Marks "escape the next character" for line-start constructs found while walking a DOM. */
export const LS = "\uE000";

const ASCII_PUNCT = /[!-/:-@[-`{-~]/;
const isSpace = (c) => c !== undefined && /\s/.test(c);
const isWordChar = (c) => c !== undefined && /[\p{L}\p{N}]/u.test(c);

/**
 * Escapes inline Markdown syntax in plain text, but only where it would take effect.
 * `5 * 3`, `file_name_v2`, `[ref]`, `-4.5` and `100%` stay as they are; `*word*`,
 * `__init__`, `[a](b)`, `<tag>` and `&copy;` are escaped.
 * A character preceded by LS is escaped unconditionally (line-start syntax).
 */
export function escapeInline(text) {
  let out = "";
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (c === LS) {
      if (i + 1 < text.length) out += "\\" + text[++i];
      continue;
    }
    const prev = text[i - 1];
    const next = text[i + 1];
    switch (c) {
      case "\\":
        out += next !== undefined && (ASCII_PUNCT.test(next) || next === LS) ? "\\\\" : "\\";
        break;
      case "`":
        out += "\\`";
        break;
      case "*":
      case "~":
        // Surrounded by whitespace a delimiter can neither open nor close emphasis.
        out += isSpace(prev) && isSpace(next) ? c : "\\" + c;
        break;
      case "_":
        // Intraword underscores never form emphasis in CommonMark.
        out += (isWordChar(prev) && isWordChar(next)) || (isSpace(prev) && isSpace(next)) ? c : "\\_";
        break;
      case "]":
        out += next === "(" ? "\\]" : "]"; // only `](` can form a link or image
        break;
      case "<":
        // raw HTML / autolink; at the end of a text node the next character is unknown (HTML
        // split across nodes, e.g. syntax-highlighted "<" + "h1>"), so escape to be safe
        out += next === undefined || /[A-Za-z/!?]/.test(next) ? "\\<" : "<";
        break;
      case "&":
        // entity; "&" ending a text node may continue in the next one
        out += next === undefined || /^&(#\d+|#x[0-9a-f]+|[a-z][a-z0-9]*);/i.test(text.slice(i, i + 40)) ? "\\&" : "&";
        break;
      default:
        out += c;
    }
  }
  return out;
}

/** Index of the character that must be escaped so a line is not read as block syntax, or -1. */
export function lineStartEscapeIndex(line) {
  const lead = /^[ \t]*/.exec(line)[0].length;
  const rest = line.slice(lead);
  if (
    /^#{1,6}(\s|$)/.test(rest) || // heading
    /^[-+*](\s|$)/.test(rest) || // bullet
    /^>/.test(rest) || // blockquote
    /^(=+|-{2,}|_{3,}|\*{3,})\s*$/.test(rest) || // setext underline / thematic break
    /^(~~~|```)/.test(rest) || // code fence
    /^\[[^\]]*\]:/.test(rest) // link reference definition
  ) {
    return lead;
  }
  const num = /^(\d{1,9})[.)](\s|$)/.exec(rest); // ordered list
  return num ? lead + num[1].length : -1;
}

export function markLineStart(line) {
  const i = lineStartEscapeIndex(line);
  return i < 0 ? line : line.slice(0, i) + LS + line.slice(i);
}

/** Escapes plain text whose lines each start a Markdown line (PDF paragraphs, sheet text...). */
export function escapeText(text) {
  return escapeInline(text.split("\n").map(markLineStart).join("\n"));
}

/** Text placed in a heading: inline escapes, plus a trailing " #" that would be eaten as a closing sequence. */
export function escapeHeading(text) {
  return escapeInline(text).replace(/(\s)(#+)$/, (_, s, h) => s + "\\" + h);
}

// ------------------------------------------------------------------ placeholders

const GENERIC_ALT =
  /^(?:image|img|picture|pic|photo|photograph|graphic|figure|fig|chart|logo|icon|untitled|screenshot|screen ?shot|bild|grafik|imagen|object|shape|drawing|diagram|content placeholder|placeholder)?[\s_\-.#]*\d*$/i;
const FILE_ALT = /^\S+\.(png|jpe?g|gif|bmp|svg|webp|tiff?|emf|wmf|heic|ico)$/i;

/** Alt text worth keeping, or "" when it is empty, generic ("Picture 3") or a file name. */
export function meaningfulAlt(alt) {
  const a = String(alt ?? "").replace(/\s+/g, " ").trim();
  return !a || GENERIC_ALT.test(a) || FILE_ALT.test(a) ? "" : a;
}

const bracketSafe = (s) => escapeInline(s).replace(/(?<!\\)[[\]]/g, "\\$&");

/** `[Image: alt]` or `[Image not converted]` (kind can be "Chart", "Diagram"...). */
export function placeholder(kind, label) {
  const a = meaningfulAlt(label);
  return a ? `[${kind}: ${bracketSafe(a)}]` : `[${kind} not converted]`;
}

// ------------------------------------------------------------------ tables

/** Turns a cell's Markdown into one line: line breaks become <br>, pipes are escaped. */
export function cellText(md) {
  return String(md ?? "")
    .replace(/\u00a0/g, " ")
    .trim()
    .replace(/(?:(?<!\\)\\|[ \t]{2,})?[ \t]*\n\s*/g, "<br>")
    // a pipe is already escaped only after an odd number of backslashes ("\\|" = escaped backslash + bare pipe)
    .replace(/(?<!\\)((?:\\\\)*)\|/g, "$1\\|")
    // a lone backslash at the end would escape the pipe that closes the cell
    .replace(/(?<!\\)((?:\\\\)*)\\$/, "$1\\\\")
    .replace(/[ \t]{2,}/g, " ");
}

// ------------------------------------------------------------------ list numbers

/**
 * A list item's real number (from Word's numbering) travels through mammoth/turndown as a
 * token at the start of the item: "MDXNUM" + hex(label) + "X" (hex survives any escaping).
 */
export const numToken = (label) =>
  "MDXNUM" + Array.from(new TextEncoder().encode(label), (b) => b.toString(16).padStart(2, "0")).join("") + "X";
export const NUM_TOKEN = /MDXNUM((?:[0-9a-f]{2})*)X/g;
export const decodeNumToken = (hex) => new TextDecoder().decode(Uint8Array.from(hex.match(/../g) || [], (h) => parseInt(h, 16)));
/** A label Markdown accepts as an ordered-list marker ("12." / "3)"). */
export const isListMarker = (label) => /^\d{1,9}[.)]$/.test(label);

const SPAN = Symbol("span");
/** Marks a grid position covered by a merged cell (its text is written once, top-left). */
export const HSPAN = SPAN;

/**
 * Renders a grid of single-line cell strings as a GFM table.
 * - headerRows > 1 are merged into one header ("Group / Sub")
 * - no header (0): the first non-empty row becomes the header (GFM requires one)
 * - HSPAN positions (covered by a merged cell) are empty: merged text is written once
 * - fully empty rows and fully empty columns are dropped, but a column covered by a merge is
 *   kept so the column count does not change; rows are padded to one width
 */
export function renderTable(grid, { headerRows = 1 } = {}) {
  const width = grid.reduce((w, r) => Math.max(w, r.length), 0);
  if (!width) return "";
  const resolve = (row) => Array.from({ length: width }, (_, i) => (row[i] === SPAN ? "" : unboldCell((row[i] ?? "").trim())));
  const spanned = new Set();
  for (const row of grid) row.forEach((v, i) => v === SPAN && spanned.add(i));
  const empty = (r) => r.every((c) => !c);
  let head = grid.slice(0, headerRows).map(resolve).filter((r) => !empty(r));
  let body = grid.slice(headerRows).map(resolve).filter((r) => !empty(r));
  if (!head.length) {
    if (!body.length) return "";
    head = [body.shift()];
  }
  const keep = [...Array(width).keys()].filter((i) => spanned.has(i) || head.some((r) => r[i]) || body.some((r) => r[i]));
  head = head.map((r) => keep.map((i) => r[i]));
  body = body.map((r) => keep.map((i) => r[i]));
  const header = keep.map((_, j) => {
    const parts = [];
    for (const r of head) {
      const v = r[j]; // (bold already dropped by unboldCell)
      if (v && parts[parts.length - 1] !== v) parts.push(v);
    }
    return parts.join(" / ");
  });
  // Compact rows (`|a|b|`): renders the same as `| a | b |` and costs fewer tokens.
  const line = (cells) => "|" + cells.join("|") + "|";
  return [line(header), "|" + header.map(() => "---").join("|") + "|", ...body.map(line)].join("\n");
}

/**
 * Heading text: bold markers are dropped anywhere in it (headings render bold already), so
 * "3.3 **Staffing**" and "**3.3 Staffing**" both become "3.3 Staffing". Text with code spans
 * only loses a bold span that covers all of it.
 */
export function stripStrong(s) {
  if (s.includes("`")) return unwrapStrong(s);
  return s.replace(/(?<!\\)\*\*/g, "").replace(/\s+/g, " ").trim();
}

/**
 * Table cells: bold covering the whole cell (or each whole line of it, split at <br>) is
 * dropped: header rows and label columns read the same without it. Bold inside a sentence
 * ("costs **rose** 5%") stays. Cells with code spans are left alone.
 */
export function unboldCell(s) {
  if (!s.includes("**") || s.includes("`")) return s;
  return s
    .split("<br>")
    .map((part) => {
      const outside = part.replace(/(?<!\\)\*\*[\s\S]*?(?<!\\)\*\*/g, "");
      return /^[\s\p{P}]*$/u.test(outside) ? part.replace(/(?<!\\)\*\*/g, "") : part;
    })
    .join("<br>");
}

/** `**text**` -> `text` when the whole string is one bold span (headings, header cells). */
export function unwrapStrong(s) {
  const m = /^\*\*([^*](?:[\s\S]*?[^*\\])?)\*\*$/.exec(s);
  return m && !m[1].includes("**") ? m[1] : s;
}

// ------------------------------------------------------------------ tidy-up

const FENCE = /^ {0,3}(`{3,}|~{3,})/;

/**
 * Removes whitespace that does not change rendering: repeated blank lines, runs of spaces,
 * trailing spaces, non-breaking/zero-width spaces. Fenced and indented code blocks are left untouched,
 * and hard line breaks (two trailing spaces) are kept as a backslash break.
 */
export function tidyMarkdown(md) {
  const lines = String(md ?? "").replace(/\r\n?/g, "\n").split("\n");
  const out = [];
  let fence = null;
  let indented = false;
  for (let i = 0; i < lines.length; i++) {
    let line = lines[i];
    if (fence) {
      out.push(line);
      if (new RegExp(`^ {0,3}${fence[0]}{${fence.length},}\\s*$`).test(line)) fence = null;
      continue;
    }
    const f = FENCE.exec(line);
    if (f) {
      fence = f[1];
      indented = false;
      out.push(line.replace(/\s+$/, ""));
      continue;
    }
    // Indented code block (4+ spaces after a blank line or more indented code): keep verbatim.
    const prevOut = out[out.length - 1];
    if (/^( {4}|\t)/.test(line) && line.trim() && (prevOut === undefined || prevOut === "" || indented)) {
      indented = true;
      out.push(line);
      continue;
    }
    indented = false;
    line = line.replace(/[\u200b\ufeff]/g, "").replace(/\u00a0/g, " ");
    const hardBreak = / {2,}$/.test(line) && (lines[i + 1] ?? "").trim() !== "" && !/^\s*(\||#)/.test(line);
    const lead = /^[ \t]*/.exec(line)[0];
    let body = collapseSpaces(line.slice(lead.length)).replace(/\s+$/, "");
    if (hardBreak && body) body += "\\";
    line = body ? lead + body : "";
    if (!line && (!out.length || out[out.length - 1] === "")) continue; // collapse blank runs
    out.push(line);
  }
  while (out.length && out[out.length - 1] === "") out.pop();
  return out.join("\n") + "\n";
}

/** Collapses runs of spaces, except inside inline code spans. */
function collapseSpaces(s) {
  if (!s.includes("`")) return s.replace(/[ \t]{2,}/g, " ");
  return s
    .split(/(`+[^`]*?`+)/)
    .map((part, i) => (i % 2 ? part : part.replace(/[ \t]{2,}/g, " ")))
    .join("");
}
