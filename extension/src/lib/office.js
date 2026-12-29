// DOCX and spreadsheet converters (no pdf.js, so they also run under Node for tests).
import mammoth from "mammoth";
import * as XLSX from "xlsx";
import { htmlToMarkdown } from "./html.js";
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
    : XLSX.read(buf, { type: "array", dense: true, cellStyles: false });
  const drawings = text ? new Map() : await xlsxDrawings(buf);
  const single = wb.SheetNames.length === 1;
  const parts = wb.SheetNames.map((nm) => {
    const ws = wb.Sheets[nm];
    const rows = XLSX.utils.sheet_to_json(ws, { header: 1, raw: false, defval: "", blankrows: true });
    const grid = rows.map((r) => r.map((v) => cellText(escapeInline(String(v ?? "")).replace(/\r?\n/g, "\n"))));
    // Merged cells: the value sits in the top-left cell. Vertical merges repeat it in every
    // row they cover; horizontal merges leave the other cells empty (repeated in header rows).
    for (const m of ws["!merges"] || []) {
      const origin = grid[m.s.r]?.[m.s.c] ?? "";
      for (let r = m.s.r; r <= m.e.r; r++) {
        grid[r] ??= [];
        for (let c = m.s.c; c <= m.e.c; c++) {
          if (r === m.s.r && c === m.s.c) continue;
          grid[r][c] = c === m.s.c ? origin : HSPAN;
        }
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
