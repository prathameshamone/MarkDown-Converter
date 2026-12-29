// Rebuilds structure (paragraphs, headings, lists, tables) from positioned PDF text.
// Pure function: input is plain data, so it is unit-testable without pdf.js.
// Mirrored in backend/app/conv/pdf.py: keep the two in sync.
//
// Coordinates: x grows to the right, y grows DOWNWARD. Text stays in the order the PDF draws it
// (usually reading order); nothing is sorted, so nothing is reordered. Per page:
//  - tables drawn with borders are rebuilt from their ruled lines (words go to cells by position)
//  - running headers/footers (same text, digits ignored, at the same height in the top or bottom
//    margin of many pages) are taken off the pages and given once per version, without the page
//    number, at the start ("(page header) …") or end ("(page footer) …") of the document
//  - lines become paragraphs, "- " list items, tables with aligned columns (no borders), headings
// A table that ends a page and one that starts the next with the same columns are joined.
import { inferHeadings, dominantSize } from "./headings.js";
import { HSPAN, cellText, escapeHeading, escapeInline, escapeText, renderTable } from "./markdown.js";

// Bullet glyphs (incl. Symbol/Wingdings private-use code points). Dashes and "*" count only when
// set apart from the text by a gap, so a sentence starting with a dash stays a sentence.
const BULLETS = "•●○◦▪▫■□◆◇►▶▸‣⁃∙➢➣➤✓✔❖\uf0b7\uf0a7\uf0d8\uf076\uf0fc\uf0a8\uf06e\uf071\uf0e8";
const DASHES = "-–—*";
const NUM_MARK = /^\(?\d{1,3}[.)]$/;
const NUM_INLINE = /^(\(?\d{1,3}[.)])\s+(?=\S)/;

/**
 * @param {{items:{str:string,x:number,y:number,w:number,size:number,bold:boolean}[], images:number,
 *   imageBoxes?:[number,number][], rules?:{x0:number,y0:number,x1:number,y1:number}[], top?:number, bottom?:number}[]} pages
 * @returns {string} Markdown
 */
export function layoutToMarkdown(pages) {
  let lines = [];
  pages.forEach((page, pi) => {
    const plines = buildLines(pageFlow(page));
    for (const l of plines) l.page = pi;
    markEdges(plines, page);
    lines.push(...placeImages(plines, page, pi));
  });
  const sized = lines.filter((l) => !l.images && !l.rotated && !l.table);
  const groups = runningLines(lines, pages.length, dominantSize(sized.map((l) => ({ size: l.size, text: l.text }))));
  const running = new Set(groups.flat());
  const margins = { top: [], bottom: [] };
  if (pages.length >= 4) {
    // each running header/footer is said once (per version), not on every page
    lines = lines.filter((l) => !running.has(l));
    groups.sort((a, b) => a[0].page - b[0].page || a[0].y - b[0].y);
    for (const g of groups) {
      const seen = margins[g[0].edge];
      for (const t of runningVersions(g.map((l) => l.text))) if (!seen.includes(t)) seen.push(t);
    }
  } else for (const l of lines) l.running = running.has(l); // short document: kept, but never a heading
  lines.forEach((l, k) => {
    // first/last line of its page (for list items that cross a page)
    l.first = k === 0 || lines[k - 1].page !== l.page;
    l.last = k === lines.length - 1 || lines[k + 1].page !== l.page;
  });
  const textLines = lines.filter((l) => !l.images && !l.rotated && !l.table);
  const bodySize = dominantSize(textLines.map((l) => ({ size: l.size, text: l.text })));

  let blocks = [];
  for (let i = 0; i < lines.length; ) {
    const l = lines[i];
    if (l.images) {
      blocks.push({ kind: "image", count: l.images, text: "", page: l.page });
      i++;
      continue;
    }
    if (l.table) {
      blocks.push({ kind: "table", rows: l.table.rows, text: "", bounds: l.table.bounds, ruled: true, page: l.page });
      i++;
      continue;
    }
    if (listStart(lines, i, bodySize)) {
      const r = listItem(lines, i, bodySize);
      blocks.push(r.item);
      i = r.end;
      continue;
    }
    const table = detectTable(lines, i, bodySize);
    if (table) {
      blocks.push(table.block);
      i = table.end;
      continue;
    }
    // paragraph: following lines with the same style and normal line spacing
    const para = { kind: "p", lines: [l], size: l.size, bold: l.bold, page: l.page, margin: !!l.running };
    let j = i + 1;
    while (j < lines.length) {
      const prev = para.lines[para.lines.length - 1];
      const next = lines[j];
      if (!plain(next) || prev.rotated || next.page !== prev.page || listStart(lines, j, bodySize)) break;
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
  blocks = mergePageTables(blocks);

  const levels = inferHeadings(
    blocks.map((b) => ({
      text: b.text || "",
      size: b.size ?? null,
      bold: !!b.bold,
      kind: b.kind === "p" && !b.rotated ? "p" : b.kind === "li" ? "li" : "other",
      margin: !!b.margin,
    })),
    { bodySize, repeatGuard: true }, // text repeated in the page margins is a running header/footer
  );

  const out = [];
  for (let k = 0; k < blocks.length; k++) {
    const b = blocks[k];
    if (b.kind === "li") {
      const run = [b];
      while (k + 1 < blocks.length && blocks[k + 1].kind === "li") run.push(blocks[++k]);
      out.push(renderLists(run));
    } else if (b.kind === "image") out.push(b.count === 1 ? "[Image not converted]" : `[${b.count} images not converted]`);
    else if (b.kind === "table") out.push(renderTable(b.rows));
    else if (levels[k]) out.push("#".repeat(levels[k]) + " " + escapeHeading(b.text));
    else out.push(escapeText(b.text));
  }
  out.unshift(...margins.top.map((t) => `${HEADER_MARK} ${escapeInline(t)}`));
  out.push(...margins.bottom.map((t) => `${FOOTER_MARK} ${escapeInline(t)}`));
  return out.filter(Boolean).join("\n\n");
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

const plain = (l) => !(l.images || l.rotated || l.table || l.bullet);

/**
 * Groups items into lines (by baseline) and lines into segments (by large horizontal gaps).
 * Super/subscripts (smaller text slightly off the baseline, right next to the line) stay in
 * the line; the line's baseline is that of its largest text. Consecutive rotated items form
 * their own line (their y/x do not follow reading lines). Whitespace items never move the
 * line's right edge (pdf.js space items can be as wide as a column gap). A {table} item is a
 * line of its own.
 */
export function buildLines(items) {
  const lines = [];
  let cur = null;
  for (const it of items) {
    if (it.table) {
      lines.push({ table: it.table, y: it.table.top });
      cur = null;
      continue;
    }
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
    if (it.str.trim()) cur.lastX1 = Math.max(cur.lastX1, it.x + it.w);
  }
  return lines.map((l) => (l.table ? l : finishLine(l))).filter((l) => l.table || l.text || l.bullet);
}

function finishLine(line) {
  if (line.rotated) {
    const text = line.items.map((it) => it.str.trim()).filter(Boolean).join(" ");
    const size = line.items.reduce((m, it) => Math.max(m, it.size || 10), 0);
    const bold = line.items.filter((it) => it.str.trim()).every((it) => it.bold);
    return { y: line.y, size, bold, rotated: true, segments: [{ x0: 0, x1: 0, text }], text, x0: 0 };
  }
  let segs = [];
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
    seg.chars.push({ n: str.length, size: sup ? line.size : size, bold: it.bold, letters: /\p{L}/u.test(str) });
    seg.x1 = Math.max(seg.x1, it.x + it.w);
    prevEnd = Math.max(prevEnd, it.x + it.w);
  }
  for (const s of segs) s.text = s.text.replace(/\s+/g, " ").trim();
  segs = segs.filter((s) => s.text);
  // a bullet glyph starts a list item; it is not a column of its own
  let bullet = null;
  const bx = segs.length ? segs[0].x0 : 0;
  if (segs.length) {
    const first = segs[0].text;
    const g = [...first][0];
    if (BULLETS.includes(g) && (first.length === g.length || first[g.length] === " ")) bullet = g;
    else if (DASHES.includes(g) && first.length === 1 && segs.length > 1) bullet = g;
    if (bullet) {
      const rest = first.slice(g.length).trim();
      if (rest) segs[0] = { ...segs[0], text: rest, chars: segs[0].chars.slice(1).length ? segs[0].chars.slice(1) : segs[0].chars };
      else segs = segs.slice(1);
    }
  }
  const chars = segs.flatMap((s) => s.chars).filter((c) => c.n);
  const total = chars.reduce((n, c) => n + c.n, 0) || 1;
  const size = chars.length ? chars.reduce((m, c) => m + c.size * c.n, 0) / total : line.size;
  // only text with letters decides boldness: a regular-weight "3.1" before a bold title is fine
  const worded = chars.filter((c) => c.letters);
  const bold = worded.length > 0 && worded.every((c) => c.bold);
  const segments = segs.map(({ x0, x1, text }) => ({ x0, x1, text }));
  const out = { y: line.y, size, bold, segments, text: segments.map((s) => s.text).join(" "), x0: segments[0]?.x0 ?? bx };
  if (bullet) {
    out.bullet = bullet;
    out.bx = bx;
  } else if (segments.length >= 2 && NUM_MARK.test(segments[0].text)) {
    out.num = segments[0].text; // "1." set apart by a gap: maybe a numbered item
    out.bx = segments[0].x0;
  } else if (segments.length) {
    const m = NUM_INLINE.exec(segments[0].text);
    if (m) {
      // "1. text" in one run: a numbered item only if its wrapped lines hang (see listStart)
      out.num = m[1];
      out.numInline = true;
      out.bx = segments[0].x0;
    }
  }
  return out;
}

// ------------------------------------------------------------------ tables drawn with borders

function cluster(vals, tol = 2) {
  const out = [];
  for (const v of [...vals].sort((a, b) => a - b)) {
    const g = out[out.length - 1];
    if (g && v - g[0] <= tol) g.push(v);
    else out.push([v]);
  }
  return out.map((g) => g.reduce((a, b) => a + b, 0) / g.length);
}

/** [pos, a, b] rules on the same line (pos within 1pt) whose spans touch become one. */
function mergeRules(rules) {
  const groups = [];
  for (const r of [...rules].sort((a, b) => a[0] - b[0])) {
    const g = groups[groups.length - 1];
    if (g && r[0] - g[0][0] <= 1) g.push(r);
    else groups.push([r]);
  }
  const out = [];
  for (const g of groups) {
    const pos = g.reduce((n, r) => n + r[0], 0) / g.length;
    let cur = null;
    for (const [, a, b] of [...g].sort((p, q) => p[1] - q[1])) {
      if (cur && a <= cur[2] + 2) cur[2] = Math.max(cur[2], b);
      else {
        cur = [pos, a, b];
        out.push(cur);
      }
    }
  }
  return out;
}

function splitRules(rules) {
  const hs = [];
  const vs = [];
  for (const r of rules) {
    const [x0, x1] = [Math.min(r.x0, r.x1), Math.max(r.x0, r.x1)];
    const [y0, y1] = [Math.min(r.y0, r.y1), Math.max(r.y0, r.y1)];
    if (y1 - y0 <= 2 && x1 - x0 >= 3) hs.push([(y0 + y1) / 2, x0, x1]);
    else if (x1 - x0 <= 2 && y1 - y0 >= 3) vs.push([(x0 + x1) / 2, y0, y1]);
  }
  return [mergeRules(hs), mergeRules(vs)];
}

function cellMarkdown(lines) {
  const parts = [];
  for (const l of lines) {
    if (l.bullet) parts.push([`${l.bullet} ${l.text}`]);
    else if (parts.length) parts[parts.length - 1].push(l.text);
    else parts.push([l.text]);
  }
  return cellText(escapeInline(parts.map(joinLines).join("\n")));
}

/**
 * The drawn rules are only part of the table's structure (rules between groups of rows or
 * columns, as in many papers): cells hold their own columns (wide gaps inside a line), or cells
 * side by side hold the same number of short lines on shared baselines (rows with no rule
 * between them). Wrapped text fills its cell, so it does not count. The aligned-column method
 * then reads the table instead.
 */
function hiddenGrid(cellLines, origin, xs) {
  let multiSeg = 0;
  for (const ls of cellLines.values()) if (ls.some((l) => l.segments.length >= 2)) multiSeg++;
  if (multiSeg >= 2) return true;
  const width = (key) => {
    const [r, c] = key.split(",").map(Number);
    let end = c;
    while (end + 1 < origin[r].length && origin[r][end + 1] === key) end++;
    return xs[end + 1] - xs[c];
  };
  const stacked = (key, ls) => {
    const w = width(key);
    return ls.length >= 2 && ls.slice(0, -1).every((l) => !l.segments.length || l.segments[l.segments.length - 1].x1 - l.segments[0].x0 < w * 0.6);
  };
  const byRow = new Map();
  for (const [key, ls] of cellLines) {
    if (!stacked(key, ls)) continue;
    const r = Number(key.split(",")[0]);
    if (!byRow.has(r)) byRow.set(r, []);
    byRow.get(r).push(ls.map((l) => l.y).sort((a, b) => a - b));
  }
  for (const group of byRow.values()) {
    for (let a = 0; a < group.length; a++) {
      for (let b = a + 1; b < group.length; b++) {
        const [ya, yb] = [group[a], group[b]];
        if (ya.length === yb.length && ya.every((p, k) => Math.abs(p - yb[k]) <= 2)) return true;
      }
    }
  }
  return false;
}

/**
 * Tables from drawn borders. Horizontal and vertical rules that touch form a grid; a missing
 * border inside it is a merged cell. Words go to the cell under their centre. A grid is a table
 * only with >= 2 rows and >= 2 columns holding text (a box around a figure or a paragraph is
 * not), and not when it frames the whole page. Mirrors ruled_tables in pdf.py.
 */
export function ruledTables(rules, items, pageHeight = null) {
  const [hs, vs] = splitRules(rules);
  if (hs.length < 2 || vs.length < 2) return [];
  const all = [...hs.map((r) => ["h", r]), ...vs.map((r) => ["v", r])];
  const parent = all.map((_, k) => k);
  const find = (a) => {
    while (parent[a] !== a) {
      parent[a] = parent[parent[a]];
      a = parent[a];
    }
    return a;
  };
  for (let i = 0; i < hs.length; i++) {
    const h = hs[i];
    for (let j = hs.length; j < all.length; j++) {
      const v = all[j][1];
      if (v[0] >= h[1] - 2 && v[0] <= h[2] + 2 && h[0] >= v[1] - 2 && h[0] <= v[2] + 2) parent[find(i)] = find(j);
    }
  }
  const comps = new Map();
  all.forEach((r, k) => {
    const root = find(k);
    if (!comps.has(root)) comps.set(root, []);
    comps.get(root).push(r);
  });
  const minPos = (c) => Math.min(...c.map(([t, r]) => (t === "h" ? r[0] : r[1])));
  const used = new Set();
  const tables = [];
  for (const comp of [...comps.values()].sort((a, b) => minPos(a) - minPos(b))) {
    const ch = comp.filter(([t]) => t === "h").map(([, r]) => r);
    const cv = comp.filter(([t]) => t === "v").map(([, r]) => r);
    if (ch.length < 2 || cv.length < 2) continue;
    const xs = cluster([...cv.map((v) => v[0]), Math.min(...ch.map((h) => h[1])), Math.max(...ch.map((h) => h[2]))]);
    const ys = cluster([...ch.map((h) => h[0]), Math.min(...cv.map((v) => v[1])), Math.max(...cv.map((v) => v[2]))]);
    const nr = ys.length - 1;
    const nc = xs.length - 1;
    if (nr < 1 || nc < 2) continue;
    if (pageHeight && ys[ys.length - 1] - ys[0] > pageHeight * 0.9) continue; // a frame around the page
    const hasV = (x, y) => cv.some((v) => Math.abs(v[0] - x) <= 2 && y >= v[1] - 2 && y <= v[2] + 2);
    const hasH = (y, x) => ch.some((h) => Math.abs(h[0] - y) <= 2 && x >= h[1] - 2 && x <= h[2] + 2);
    const origin = [];
    for (let r = 0; r < nr; r++) {
      origin.push([]);
      const ym = (ys[r] + ys[r + 1]) / 2;
      for (let c = 0; c < nc; c++) {
        const xm = (xs[c] + xs[c + 1]) / 2;
        if (c > 0 && !hasV(xs[c], ym)) origin[r][c] = origin[r][c - 1];
        else if (r > 0 && !hasH(ys[r], xm)) origin[r][c] = origin[r - 1][c];
        else origin[r][c] = `${r},${c}`;
      }
    }
    const cells = new Map();
    const members = [];
    const bisect = (arr, v) => {
      let k = 0;
      while (k < arr.length && arr[k] <= v) k++;
      return k;
    };
    items.forEach((it, k) => {
      if (used.has(k) || it.table || !it.str.trim() || it.rotated) return;
      const cx = it.x + it.w / 2;
      const cy = it.y - (it.size || 10) * 0.35;
      if (cx < xs[0] - 1 || cx > xs[xs.length - 1] + 1 || cy < ys[0] - 1 || cy > ys[ys.length - 1] + 1) return;
      const r = Math.min(Math.max(bisect(ys, cy) - 1, 0), nr - 1);
      const c = Math.min(Math.max(bisect(xs, cx) - 1, 0), nc - 1);
      const key = origin[r][c];
      if (!cells.has(key)) cells.set(key, []);
      cells.get(key).push(k);
      members.push(k);
    });
    const cellLines = new Map([...cells].map(([key, ks]) => [key, buildLines(ks.map((k) => items[k])).filter((l) => !l.table)]));
    if (hiddenGrid(cellLines, origin, xs)) continue;
    const text = new Map();
    for (const [key, ls] of cellLines) {
      const t = cellMarkdown(ls);
      if (t) text.set(key, t);
    }
    const rowsUsed = new Set([...text.keys()].map((k) => Number(k.split(",")[0])));
    const colsUsed = new Set([...text.keys()].map((k) => Number(k.split(",")[1])));
    const origins = new Set(origin.flat());
    if (rowsUsed.size < 2 || colsUsed.size < 2 || text.size < 0.3 * origins.size) continue;
    const keepRows = [...Array(nr).keys()].filter((r) => rowsUsed.has(r));
    const keepCols = [...Array(nc).keys()].filter((c) => keepRows.some((r) => origin[r][c] !== `${r},${c}` || text.has(`${r},${c}`)));
    const grid = keepRows.map((r) => keepCols.map((c) => (origin[r][c] === `${r},${c}` ? text.get(`${r},${c}`) || "" : HSPAN)));
    members.forEach((k) => used.add(k));
    tables.push({
      rows: grid,
      bounds: [...keepCols.map((c) => xs[c]), xs[keepCols[keepCols.length - 1] + 1]],
      ruled: true,
      items: members,
      top: ys[0],
      bottom: ys[ys.length - 1],
    });
  }
  return tables;
}

/** The page's items with each bordered table's words replaced by one table item, placed where
 * the table's first word was drawn. */
function pageFlow(page) {
  const items = page.items;
  const height = (page.bottom ?? 0) - (page.top ?? 0) || null;
  const tables = ruledTables(page.rules || [], items, height);
  if (!tables.length) return items;
  const owner = new Map();
  tables.forEach((t, k) => t.items.forEach((i) => owner.set(i, k)));
  const flow = [];
  const placed = new Set();
  items.forEach((it, k) => {
    const t = owner.get(k);
    if (t === undefined) flow.push(it);
    else if (!placed.has(t)) {
      placed.add(t);
      flow.push({ table: tables[t] });
    }
  });
  return flow;
}

// ------------------------------------------------------------------ images

const lineTop = (l) => (l.table ? l.y : l.y - (l.size || 10));

/** Image placeholders go before the first line drawn below the image's middle; images at the
 * same place share one placeholder. Without image positions: after the page's text. */
function placeImages(plines, page, pi) {
  const boxes = page.imageBoxes;
  if (!boxes) return page.images ? [...plines, { page: pi, images: page.images, segments: [], text: "" }] : plines;
  const at = new Map();
  for (const [top, bottom] of boxes) {
    const mid = (top + bottom) / 2;
    let k = plines.findIndex((l) => lineTop(l) > mid);
    if (k < 0) k = plines.length;
    at.set(k, (at.get(k) || 0) + 1);
  }
  const out = [];
  for (let k = 0; k <= plines.length; k++) {
    if (at.has(k)) out.push({ page: pi, images: at.get(k), segments: [], text: "" });
    if (k < plines.length) out.push(plines[k]);
  }
  return out;
}

// ------------------------------------------------------------------ running headers and footers

export const HEADER_MARK = "(page header)";
export const FOOTER_MARK = "(page footer)";

const keyOf = (text) => text.toLowerCase().replace(/\d+/g, "#").replace(/\s+/g, " ").trim();

/** Marks the first/last two text lines of a page when they sit in its top/bottom margin. */
function markEdges(lines, page) {
  if (page.top == null || page.bottom == null) return;
  const margin = (page.bottom - page.top) * 0.12;
  const text = lines.filter((l) => !l.table && !l.rotated && l.text).sort((a, b) => a.y - b.y);
  for (const l of text.slice(0, 2)) if (l.y - page.top <= margin) l.edge = "top";
  for (const l of text.slice(-2)) if (page.bottom - l.y <= margin) l.edge = "bottom";
}

/** Groups of running header/footer lines (one group per text, in page order): the same text (digits ignored, so "Page 3" matches "Page 4") at
 * about the same height in the top or bottom margin of many pages, no larger than body text and
 * not bold at body size (a section title that starts every page is kept). (Documents under four
 * pages are left alone: the caller only marks these lines there.) */
function runningLines(lines, npages, bodySize) {
  const out = [];
  const groups = new Map();
  for (const l of lines) {
    if (!l.edge) continue;
    if (bodySize && (l.size > bodySize * 1.05 || (l.bold && l.size >= bodySize * 0.95))) continue;
    const k = `${l.edge}\u0000${keyOf(l.text)}`;
    if (!groups.has(k)) groups.set(k, []);
    groups.get(k).push(l);
  }
  const need = Math.max(3, Math.ceil(npages * 0.25));
  for (const g of groups.values()) {
    if (new Set(g.map((l) => l.page)).size < need) continue;
    const ys = g.map((l) => l.y).sort((a, b) => a - b);
    const med = ys[Math.floor(ys.length / 2)];
    const near = g.filter((l) => Math.abs(l.y - med) <= Math.max(4, l.size * 0.5));
    if (new Set(near.map((l) => l.page)).size >= need) out.push(near);
  }
  return out;
}

const SEP = "|·•–—/:,-";
const SEP_RE = SEP.replace(/[-\/\\^$*+?.()|[\]{}]/g, "\\$&");
const PAGE_LABEL = /(?:\bpages?|\bpg\.?|\bp\.)\s*\x00/gi;
const OF = /^\s*(?:of|\/)\s*$/i;

/**
 * The different texts of one running header/footer (its lines in page order, all alike but for
 * their digits), without the page number: a number that changes on most pages goes, with a
 * "Page" label before it and an "of 12" after it; a number that stays the same for a while (a
 * unit or year) is kept, one version per value. Mirrors running_versions in pdf.py.
 */
export function runningVersions(texts) {
  const parts = texts.map((t) => t.split(/(\d+)/));
  const nslots = Math.floor(Math.min(...parts.map((p) => p.length)) / 2);
  const n = texts.length;
  const page = [];
  for (let k = 0; k < nslots; k++) page.push(new Set(parts.map((p) => p[2 * k + 1])).size > n / 2);
  for (let k = 1; k < nslots; k++) if (page[k - 1] && OF.test(parts[0][2 * k])) page[k] = true; // "Page 3 of 12"
  const out = [];
  const seen = new Set();
  for (const p of parts) {
    const bits = [];
    p.forEach((bit, j) => {
      const k = Math.floor(j / 2);
      if (j % 2 && k < nslots && page[k]) bits.push("\x00");
      else if (j % 2 === 0 && k > 0 && k < nslots && page[k] && page[k - 1] && OF.test(bit)) return; // the "of"
      else bits.push(bit);
    });
    let text = bits.join("").replace(PAGE_LABEL, "\x00");
    text = text.replace(/[(\[]\s*\x00\s*[)\]]/g, "\x00");
    text = text.replace(/\x00/g, " ").replace(/\s+/g, " ");
    text = text.replace(new RegExp(`\\s*([${SEP_RE}])\\s*(?:[${SEP_RE}]\\s*)+`, "g"), " $1 ");
    text = text.replace(new RegExp(`^[\\s${SEP_RE}]+|[\\s${SEP_RE}]+$`, "g"), "");
    if (text && !seen.has(text.toLowerCase())) {
      seen.add(text.toLowerCase());
      out.push(text);
    }
  }
  return out;
}

// ------------------------------------------------------------------ tables without borders

/**
 * A table is a run of >= 2 lines on one page that split into >= 2 aligned segments.
 * Lines with a single segment inside the run are kept as rows with empty cells, or as
 * wrapped continuations of the row above (when the first column is empty and the line
 * spacing is tight).
 */
function detectTable(lines, start, bodySize) {
  const first = lines[start];
  if (!first || !plain(first) || first.segments.length < 2) return null;
  const run = [];
  let j = start;
  while (j < lines.length) {
    const l = lines[j];
    if (!plain(l) || l.page !== first.page) break;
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
  return { block: { kind: "table", rows: grid, text: "", bounds: cols.map((c) => c.x0), ruled: false, page: first.page }, end: start + run.length };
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

// ------------------------------------------------------------------ lists

/** The line after lines[i] continues it with a hanging indent (to the right of its start). */
function hangs(lines, i) {
  const l = lines[i];
  const next = lines[i + 1];
  if (!next || !plain(next) || !next.text || next.num || next.page !== l.page) return false;
  const dy = next.y - l.y;
  return dy > 0 && dy <= l.size * 1.45 && Math.abs(next.size - l.size) < 0.6 && next.x0 >= l.x0 + l.size * 0.8;
}

function numberedNeighbour(lines, i) {
  const l = lines[i];
  return [lines[i - 1], lines[i + 1]].some(
    (o) => o && o.numInline && o.page === l.page && !o.bold && Math.abs(o.x0 - l.x0) <= 1 && Math.abs(o.size - l.size) < 0.6 && Math.abs(o.y - l.y) > 0 && Math.abs(o.y - l.y) <= l.size * 3,
  );
}

function listStart(lines, i, bodySize) {
  const l = lines[i];
  if (l.images || l.table || l.rotated) return false;
  if (l.bullet) return true;
  if (!l.num || l.bold || (bodySize && l.size >= bodySize * 1.1)) return false; // a larger or bold "1. Aim" is a heading
  if (l.numInline) return hangs(lines, i) || numberedNeighbour(lines, i); // wrapped lines hang, or more "N. text" lines at the same indent
  return l.segments.length === 2; // "1."  text, set apart by a gap
}

function listItem(lines, i, bodySize) {
  const l = lines[i];
  const num = l.bullet ? null : l.num;
  let firstText;
  let tx;
  if (num === null) [firstText, tx] = [l.text, l.x0];
  else if (l.numInline) [firstText, tx] = [l.text.slice(num.length).trim(), hangs(lines, i) ? lines[i + 1].x0 : l.x0 + l.size];
  else [firstText, tx] = [l.segments.slice(1).map((s) => s.text).join(" "), l.segments[1].x0];
  const item = { kind: "li", num, bx: l.bx, lines: [l], texts: [firstText], size: l.size, bold: false, page: l.page, margin: false };
  let j = i + 1;
  while (j < lines.length) {
    const prev = item.lines[item.lines.length - 1];
    const next = lines[j];
    if (!plain(next) || listStart(lines, j, bodySize) || !next.text) break;
    if (Math.abs(next.size - prev.size) >= 0.6) break;
    // wrapped lines hang to the right of the marker (not back at the left margin); the first
    // line's text may start further right, after a tab
    if (next.x0 <= item.bx + prev.size * 0.3 || next.x0 > tx + prev.size * 2) break;
    if (next.page !== prev.page) {
      if (next.page !== prev.page + 1 || !prev.last || !next.first) break;
    } else {
      const dy = next.y - prev.y;
      if (dy <= 0 || dy > prev.size * 1.45) break;
    }
    item.lines.push(next);
    item.texts.push(next.text);
    j++;
  }
  item.text = joinLines(item.texts);
  return { item, end: j };
}

function renderLists(run) {
  const out = [];
  const stack = [];
  for (const b of run) {
    const tol = b.size * 0.5;
    while (stack.length && b.bx < stack[stack.length - 1] - tol) stack.pop();
    if (!stack.length || b.bx > stack[stack.length - 1] + tol) stack.push(b.bx);
    const indent = "  ".repeat(stack.length - 1);
    const marker = b.num && /^\d{1,9}[.)]$/.test(b.num) ? b.num : "-";
    let text = escapeText(b.text);
    if (b.num && marker === "-") text = escapeInline(b.num) + " " + text;
    out.push(`${indent}${marker} ${text}`);
  }
  return out.join("\n");
}

// ------------------------------------------------------------------ tables across pages

const normRow = (row) => row.filter((c) => c !== HSPAN).map((c) => c.replace(/\s+/g, " ").trim().toLowerCase()).join(" | ");

function sameColumns(a, b) {
  if (a.bounds.length !== b.bounds.length || !a.rows.length || !b.rows.length || a.rows[0].length !== b.rows[0].length) return false;
  const tol = a.ruled && b.ruled ? 4 : 15;
  return a.bounds.every((x, k) => Math.abs(x - b.bounds[k]) <= tol);
}

/**
 * A table that ends a page and one that starts the next page with matching columns are one
 * table. The second part's first row is dropped when it repeats the header; a first row with an
 * empty first cell continues the row split by the page break.
 */
function mergePageTables(blocks) {
  const out = [];
  blocks.forEach((b, k) => {
    const prev = out[out.length - 1];
    if (
      b.kind === "table" && prev && prev.kind === "table" &&
      b.page === (prev.pageEnd ?? prev.page) + 1 &&
      (k === 0 || blocks[k - 1] === prev || prev.mergedFrom === blocks[k - 1]) &&
      sameColumns(prev, b)
    ) {
      let rows = b.rows;
      if (rows.length && normRow(rows[0]) === normRow(prev.rows[0])) rows = rows.slice(1);
      if (rows.length && prev.rows.length) {
        const head = rows[0];
        const last = prev.rows[prev.rows.length - 1];
        if (head[0] === "" && head.slice(1).some((c) => c && c !== HSPAN)) {
          head.forEach((v, c) => {
            if (v && v !== HSPAN && last[c] !== HSPAN) last[c] = last[c] ? `${last[c]} ${v}` : v;
          });
          rows = rows.slice(1);
        }
      }
      prev.rows = [...prev.rows, ...rows];
      prev.pageEnd = b.page;
      prev.mergedFrom = b;
      return;
    }
    out.push(b);
  });
  return out;
}
