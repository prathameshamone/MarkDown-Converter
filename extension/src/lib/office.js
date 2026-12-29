// DOCX and spreadsheet converters (no pdf.js, so they also run under Node for tests).
import mammoth from "mammoth";
import JSZip from "jszip";
import * as XLSX from "xlsx";
import { htmlToMarkdown } from "./html.js";
import { hidesDigits, lostMinus, stored } from "./numfmt.js";
import { applyTokens, prepareDocx, xlsxDrawings } from "./ooxml.js";
import { HSPAN, NUM_TOKEN, cellText, decodeNumToken, escapeInline, escapeHeading, renderTable } from "./markdown.js";

// ------------------------------------------------------------------ DOCX

export async function docxToMarkdown(buf) {
  const prepared = await prepareDocx(buf);
  const { value: html } = await mammoth.convertToHtml(
    // browser build reads `arrayBuffer`; the Node build (tests) reads `buffer`
    { arrayBuffer: prepared.buffer, buffer: globalThis.Buffer ? globalThis.Buffer.from(prepared.buffer) : undefined },
    {
      styleMap: prepared.styleMap,
      includeDefaultStyleMap: true,
      // Never inline image bytes: an empty src becomes "[Image: alt]" / "[Image not converted]".
      convertImage: mammoth.images.imgElement(async () => ({ src: "" })),
    },
  );
  // a list number outside a list item (rare) still keeps its label as text
  const markdown = applyTokens(htmlToMarkdown(html), prepared.tokens).replace(NUM_TOKEN, (_, hex) => decodeNumToken(hex) + " ");
  return { markdown };
}

// ------------------------------------------------------------------ spreadsheets

export async function sheetToMarkdown(buf, ext) {
  const text = ext === "csv" || ext === "tsv";
  const wb = text
    ? XLSX.read(new TextDecoder().decode(buf), { type: "string", raw: true, FS: ext === "tsv" ? "\t" : undefined })
    : XLSX.read(await withAstralEntities(buf), { type: "array", dense: true, cellStyles: false, cellNF: true, sheetStubs: true });
  const date1904 = !!wb.Workbook?.WBProps?.date1904;
  const drawings = text ? new Map() : await xlsxDrawings(buf);
  const single = wb.SheetNames.length === 1;
  const parts = wb.SheetNames.map((nm) => {
    const ws = wb.Sheets[nm];
    if (!text) fixCells(ws, date1904);
    const rows = XLSX.utils.sheet_to_json(ws, { header: 1, raw: false, defval: "", blankrows: true });
    const grid = rows.map((r) => r.map((v) => cellText(escapeInline(String(v ?? "")).replace(/\r?\n/g, "\n"))));
    // Merged cells: the value sits in the top-left cell and is written once; the other
    // covered cells stay empty.
    for (const m of ws["!merges"] || []) {
      for (let r = m.s.r; r <= m.e.r; r++) {
        grid[r] ??= [];
        for (let c = m.s.c; c <= m.e.c; c++) if (r !== m.s.r || c !== m.s.c) grid[r][c] = HSPAN;
      }
    }
    // Leading empty rows (data starting lower down) must not hide the header.
    while (grid.length && grid[0].every((c) => !c || c === HSPAN)) grid.shift();
    const table = renderTable(grid);
    const extras = drawings.get(nm) || [];
    const body = [table || (extras.length ? "" : "*(empty sheet)*"), ...extras].filter(Boolean).join("\n\n");
    return single ? body : `## ${escapeHeading(nm)}\n\n${body}`;
  });
  return { markdown: parts.join("\n\n") };
}

/**
 * Cells whose text SheetJS gets wrong, fixed before sheet_to_json reads them:
 *  - a formula without a saved result (a stub) shows its formula (=C2+D2), not a blank;
 *  - a number in General format shows its full value (SheetJS rounds to ~11 digits);
 *  - a number whose format SheetJS cannot read (an unquoted symbol: ₹#,##0.00) is formatted
 *    again with the symbol quoted; if that fails too, the unrounded value stays.
 */
function fixCells(ws, date1904) {
  for (const line of ws["!data"] || []) {
    for (const cell of line || []) {
      if (!cell) continue;
      if (cell.t === "z" && typeof cell.f === "string" && cell.f) {
        cell.t = "s";
        cell.v = cell.w = "=" + cell.f;
      } else if (cell.t === "n" && typeof cell.v === "number" && (!cell.z || cell.z === "General" || cell.z === "@")) {
        cell.w = fullNumber(cell.v);
      } else if (cell.t === "n" && cell.z && typeof cell.v === "number") {
        if (cell.w === undefined) {
          try {
            cell.w = XLSX.SSF.format(cell.z, cell.v, { date1904 });
          } catch {
            try {
              cell.w = XLSX.SSF.format(quoteSymbols(String(cell.z)), cell.v, { date1904 });
            } catch {
              /* keep the unrounded value */
            }
          }
        }
        if (cell.w !== undefined && lostMinus(cell.v, String(cell.z), cell.w)) cell.w = "-" + cell.w;
        // the format hides digits (3.1415926536): the stored value goes next to it, nothing is lost
        if (cell.w !== undefined && cell.w !== fullNumber(cell.v) && hidesDigits(cell.v, String(cell.z))) {
          cell.w += ` (${stored(cell.v)})`;
        }
      }
    }
  }
}

/**
 * A number in General (or text) format, unrounded: SheetJS keeps only ~11 significant digits
 * (98765432101234 -> 9.87654E+13), which loses data. Same text as general() in numfmt.py.
 */
export function fullNumber(v) {
  if (Number.isInteger(v) && Math.abs(v) < 1e16) return BigInt(v).toString();
  const a = Math.abs(v);
  // Python's repr: shortest digits, exponent form from 1e16 up and below 1e-4
  const s = a >= 1e16 || (a > 0 && a < 1e-4) ? v.toExponential() : String(v);
  return s.replace(/e([+-])(\d)$/, (_, sign, d) => `e${sign}0${d}`);
}

/** A number format with every non-ASCII symbol outside quotes, brackets and escapes quoted. */
export function quoteSymbols(fmt) {
  let out = "";
  for (let i = 0; i < fmt.length; i++) {
    const ch = fmt[i];
    if (ch === '"') {
      const j = fmt.indexOf('"', i + 1);
      const k = j < 0 ? fmt.length : j + 1;
      out += fmt.slice(i, k);
      i = k - 1;
    } else if (ch === "[") {
      const j = fmt.indexOf("]", i);
      const k = j < 0 ? fmt.length : j + 1;
      out += fmt.slice(i, k);
      i = k - 1;
    } else if ((ch === "\\" || ch === "_" || ch === "*") && i + 1 < fmt.length) {
      out += fmt.slice(i, i + 2);
      i++;
    } else if (ch.charCodeAt(0) > 0x7e) {
      let j = i;
      while (j < fmt.length && fmt.charCodeAt(j) > 0x7e) j++;
      out += '"' + fmt.slice(i, j) + '"';
      i = j - 1;
    } else out += ch;
  }
  return out;
}

const ASTRAL = /&#(?:[xX]([0-9a-fA-F]{5,6})|(\d{5,7}));/g;

/**
 * The workbook with numeric character references above U+FFFF (&#128640;) in its XML replaced by
 * the characters. SheetJS decodes them with String.fromCharCode, which loses emojis and other
 * characters outside the BMP. Unchanged (same bytes) when no part needs it, or not a zip.
 */
export async function withAstralEntities(buf) {
  let zip;
  try {
    zip = await JSZip.loadAsync(buf);
  } catch {
    return buf; // legacy .xls and other binary formats
  }
  let changed = false;
  for (const name of Object.keys(zip.files)) {
    if (zip.files[name].dir || !/\.xml$/i.test(name)) continue;
    const xml = await zip.file(name).async("string");
    if (!xml.includes("&#")) continue;
    let hit = false;
    const fixed = xml.replace(ASTRAL, (m, hex, dec) => {
      const cp = hex ? parseInt(hex, 16) : Number(dec);
      if (cp <= 0xffff || cp > 0x10ffff) return m;
      hit = true;
      return String.fromCodePoint(cp);
    });
    if (hit) {
      zip.file(name, fixed);
      changed = true;
    }
  }
  return changed ? zip.generateAsync({ type: "uint8array" }) : buf;
}
