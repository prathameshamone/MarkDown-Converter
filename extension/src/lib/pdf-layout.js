// Rebuilds structure (paragraphs, headings, tables) from positioned PDF text.
// Pure function: input is plain data, so it is unit-testable without pdf.js.
// Mirrored in backend/app/conv/pdf.py.
//
// Coordinates: x grows to the right, y grows DOWNWARD (top of page = 0). Text stays in the
// order the PDF draws it (usually reading order); nothing is sorted, so nothing is reordered.
import { inferHeadings, dominantSize } from "./headings.js";
import { escapeHeading, escapeInline, escapeText, renderTable } from "./markdown.js";

/**
 * @param {{items:{str:string,x:number,y:number,w:number,size:number,bold:boolean}[], images:number}[]} pages
 * @returns {string} Markdown
 */
export function layoutToMarkdown(pages) {
  const lines = [];
  pages.forEach((page, pi) => {
    for (const l of buildLines(page.items)) lines.push({ ...l, page: pi });
    if (page.images) lines.push({ page: pi, images: page.images });
  });
  const textLines = lines.filter((l) => !l.images && !l.rotated);
  const bodySize = dominantSize(textLines.map((l) => ({ size: l.size, text: l.text })));

  const blocks = [];
  for (let i = 0; i < lines.length; ) {
    const l = lines[i];
    if (l.images) {
      blocks.push({ kind: "image", count: l.images, text: "" });
      i++;
      continue;
    }
    const table = detectTable(lines, i, bodySize);
    if (table) {
      blocks.push(table.block);
      i = table.end;
      continue;
    }
    // paragraph: following lines with the same style and normal line spacing
    const para = { kind: "p", lines: [l], size: l.size, bold: l.bold };
    let j = i + 1;
    while (j < lines.length) {
      const prev = para.lines[para.lines.length - 1];
      const next = lines[j];
      if (next.images || next.rotated || prev.rotated || next.page !== prev.page) break;
      const dy = next.y - prev.y;
      const sameStyle = Math.abs(next.size - prev.size) < 0.6 && next.bold === prev.bold;
      if (!sameStyle || dy <= 0 || dy > prev.size * 1.45) break;
      if (detectTable(lines, j, bodySize)) break;
      para.lines.push(next);
      j++;
    }
    para.text = joinLines(para.lines.map((x) => x.text));
    if (l.rotated) para.rotated = true;
    blocks.push(para);
    i = j;
  }

  const levels = inferHeadings(
    blocks.map((b) => ({ text: b.text || "", size: b.size ?? null, bold: !!b.bold, kind: b.kind === "p" && !b.rotated ? "p" : "other" })),
    { bodySize },
  );

  return blocks
    .map((b, k) => {
      if (b.kind === "image") return b.count === 1 ? "[Image not converted]" : `[${b.count} images not converted]`;
      if (b.kind === "table") return renderTable(b.rows);
      if (levels[k]) return "#".repeat(levels[k]) + " " + escapeHeading(b.text);
      return escapeText(b.text);
    })
    .filter(Boolean)
    .join("\n\n");
}

/** Joins wrapped lines with spaces; a line ending in "-" before a lowercase letter is joined without one. */
function joinLines(texts) {
  let out = "";
  for (const t of texts) {
    if (!out) out = t;
    else if (/\p{L}-$/u.test(out) && /^\p{Ll}/u.test(t)) out += t;
    else out += " " + t;
  }
  return out;
}

/**
 * Groups items into lines (by baseline) and lines into segments (by large horizontal gaps).
 * Super/subscripts (smaller text slightly off the baseline, right next to the line) stay in
 * the line; the line's baseline is that of its largest text. Consecutive rotated items form
 * their own line (their y/x do not follow reading lines).
 */
export function buildLines(items) {
  const lines = [];
  let cur = null;
  for (const it of items) {
    if (!it.str) continue;
    const size = it.size || 10;
    const rotated = !!it.rotated;
    let newLine;
    if (!cur || rotated !== cur.rotated) newLine = true;
    else if (rotated) newLine = false;
    else {
      const dy = Math.abs(it.y - cur.y);
      const adjacent = it.x >= cur.lastX1 - size && it.x <= cur.lastX1 + size * 1.5;
      const sameBaseline = dy <= size * 0.5 || (adjacent && dy <= Math.max(size, cur.size) * 0.5);
      newLine = !sameBaseline || it.x < cur.lastX1 - size * 2;
    }
    if (newLine) {
      if (!it.str.trim()) continue;
      cur = { y: it.y, size, rotated, items: [], lastX1: -Infinity };
      lines.push(cur);
    }
    if (it.str.trim() && size > cur.size + 0.01 && !rotated) {
      cur.size = size;
      cur.y = it.y;
    }
    cur.items.push(it);
    cur.lastX1 = Math.max(cur.lastX1, it.x + it.w);
  }
  return lines.map(finishLine).filter((l) => l.text);
}

function finishLine(line) {
  if (line.rotated) {
    const text = line.items.map((it) => it.str.trim()).filter(Boolean).join(" ");
    const size = line.items.reduce((m, it) => Math.max(m, it.size || 10), 0);
    const bold = line.items.filter((it) => it.str.trim()).every((it) => it.bold);
    return { y: line.y, size, bold, rotated: true, segments: [{ x0: 0, x1: 0, text }], text, x0: 0 };
  }
  const segs = [];
  let seg = null;
  let prevEnd = -Infinity;
  let pendingSpace = false;
  let prevSup = false;
  for (const it of line.items) {
    const size = it.size || 10;
    // Whitespace items only mean "a space here": their width can span a whole column gap.
    if (!it.str.trim()) {
      pendingSpace = true;
      continue;
    }
    const gap = it.x - prevEnd;
    // Superscript: smaller text raised above the line's baseline. Exponents and footnote
    // numbers right after a letter/digit are written "10^20", so "10" + "20" is not read as 1020.
    // Attached superscripts do not count toward the line's size/weight; other raised markers
    // (∗ † ‡) count with the line's size, so they do not make a line look smaller.
    const sup = size < line.size * 0.85 && line.y - it.y > size * 0.2;
    const str = it.str.trim();
    if (sup && seg && !pendingSpace && gap <= size * 0.8 && /^[\p{L}\p{N}+\-−()]+$/u.test(str) && (prevSup || /[\p{L}\p{N})]$/u.test(seg.text))) {
      seg.text += (prevSup ? "" : "^") + str;
      prevSup = true;
      seg.x1 = Math.max(seg.x1, it.x + it.w);
      prevEnd = Math.max(prevEnd, it.x + it.w);
      continue;
    }
    prevSup = false;
    if (!seg || gap > size * 0.8) {
      seg = { x0: it.x, x1: it.x + it.w, text: "", chars: [] };
      segs.push(seg);
    } else if ((pendingSpace || gap > size * 0.15) && !/\s$/.test(seg.text) && !/^\s/.test(it.str)) {
      seg.text += " ";
    }
    pendingSpace = false;
    seg.text += it.str;
    seg.chars.push({ n: str.length, size: sup ? line.size : size, bold: it.bold });
    seg.x1 = Math.max(seg.x1, it.x + it.w);
    prevEnd = Math.max(prevEnd, it.x + it.w);
  }
  for (const s of segs) s.text = s.text.replace(/\s+/g, " ").trim();
  const chars = segs.flatMap((s) => s.chars).filter((c) => c.n);
  const total = chars.reduce((n, c) => n + c.n, 0) || 1;
  const size = chars.reduce((m, c) => m + c.size * c.n, 0) / total;
  const bold = chars.length > 0 && chars.every((c) => c.bold);
  const segments = segs.filter((s) => s.text).map(({ x0, x1, text }) => ({ x0, x1, text }));
  return { y: line.y, size, bold, segments, text: segments.map((s) => s.text).join(" "), x0: segments[0]?.x0 ?? 0 };
}

/**
 * A table is a run of >= 2 lines on one page that split into >= 2 aligned segments.
 * Lines with a single segment inside the run are kept as rows with empty cells, or as
 * wrapped continuations of the row above (when the first column is empty and the line
 * spacing is tight).
 */
function detectTable(lines, start, bodySize) {
  const first = lines[start];
  if (!first || first.images || first.rotated || first.segments.length < 2) return null;
  const run = [];
  let j = start;
  while (j < lines.length) {
    const l = lines[j];
    if (l.images || l.rotated || l.page !== first.page) break;
    const prev = run[run.length - 1];
    if (prev && l.y - prev.y > Math.max(prev.size, l.size) * 3) break;
    // table rows share a font size; a size change (e.g. "5  Training" heading, then body) ends the run
    if (prev && Math.abs(l.size - prev.size) > Math.max(l.size, prev.size) * 0.12) break;
    if (l.segments.length >= 2) run.push(l);
    else if (prev && run.length && j + 1 < lines.length && (lines[j + 1].segments?.length ?? 0) >= 2) run.push(l);
    else break;
    j++;
  }
  const multi = run.filter((l) => l.segments.length >= 2);
  if (multi.length < 2) return null;
  const avgLen = multi.flatMap((l) => l.segments).reduce((n, s) => n + s.text.length, 0) / multi.flatMap((l) => l.segments).length;
  if (avgLen > 60) return null; // two text columns, not a table

  const cols = columnsOf(multi);
  if (cols.length < 2) return null;
  const colOf = (s) => {
    let best = 0;
    let bestScore = -Infinity;
    cols.forEach((c, k) => {
      const overlap = Math.min(s.x1, c.x1) - Math.max(s.x0, c.x0);
      const score = overlap > 0 ? overlap : -Math.min(Math.abs(s.x0 - c.x0), Math.abs(s.x1 - c.x1));
      if (score > bestScore) {
        bestScore = score;
        best = k;
      }
    });
    return best;
  };

  const rows = [];
  let prevLine = null;
  for (const l of run) {
    const cells = cols.map(() => []);
    for (const s of l.segments) cells[colOf(s)].push(s.text);
    const tight = prevLine && l.y - prevLine.y < Math.max(l.size, bodySize || 0) * 1.4;
    if (rows.length && !cells[0].length && tight) {
      const row = rows[rows.length - 1];
      cells.forEach((c, k) => {
        if (c.length) row[k] = row[k] ? `${row[k]} ${c.join(" ")}` : c.join(" ");
      });
    } else {
      rows.push(cells.map((c) => c.join(" ")));
    }
    prevLine = l;
  }
  // a real table has at least two rows that fill two or more columns
  if (rows.filter((r) => r.filter(Boolean).length >= 2).length < 2) return null;
  const grid = rows.map((r) => r.map((c) => escapeInline(c).replace(/(?<!\\)\|/g, "\\|")));
  return { block: { kind: "table", rows: grid, text: "" }, end: start + run.length };
}

/** Column intervals from the segments of multi-segment lines (overlapping segments merge). */
function columnsOf(lines) {
  const segs = lines.flatMap((l) => l.segments).sort((a, b) => a.x0 - b.x0);
  const cols = [];
  for (const s of segs) {
    const c = cols[cols.length - 1];
    if (c && s.x0 < c.x1 - 1) c.x1 = Math.max(c.x1, s.x1);
    else cols.push({ x0: s.x0, x1: s.x1 });
  }
  return cols;
}
