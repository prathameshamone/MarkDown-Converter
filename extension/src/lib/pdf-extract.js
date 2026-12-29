// Reads positioned text, font size/weight, drawn rules (table borders) and image positions from a
// PDF with pdf.js. pdf.js is passed in so the same code runs in the browser and (legacy build)
// under Node tests. Mirrors extract_pages in backend/app/conv/pdf.py.
import { layoutToMarkdown } from "./pdf-layout.js";

const BOLD_FONT = /bold|black|heavy|semibold|demibold|demi\b|extrabold|ultrabold|\bmedi\b/i; // "-Medi": URW/Nimbus bold

export async function pdfToMarkdownWith(pdfjsLib, data) {
  // fontExtraProperties exposes font names ("Arial-BoldMT"), needed to detect bold text.
  const task = pdfjsLib.getDocument({ data, isEvalSupported: false, fontExtraProperties: true });
  const pdf = await task.promise;
  try {
    const pages = [];
    for (let i = 1; i <= pdf.numPages; i++) {
      const page = await pdf.getPage(i);
      // The operator list loads the fonts (for bold detection) and has the drawing: images, rules.
      const ops = await page.getOperatorList();
      const content = await page.getTextContent();
      const bold = {};
      for (const [fontName, style] of Object.entries(content.styles)) {
        let name = style.fontFamily || "";
        try {
          name = `${page.commonObjs.get(fontName)?.name || ""} ${name}`;
        } catch {
          /* font not loaded: fall back to the family name */
        }
        bold[fontName] = BOLD_FONT.test(name);
      }
      const items = content.items
        .filter((it) => "str" in it)
        .map((it) => ({
          str: it.str,
          x: it.transform[4],
          y: -it.transform[5], // pdf.js y grows upward; layout expects downward
          w: it.width,
          size: Math.hypot(it.transform[2], it.transform[3]) || it.height || 10,
          bold: !!bold[it.fontName],
          // rotated/vertical text (margin stamps, axis labels): a = cos, b = sin of the angle
          rotated: Math.abs(it.transform[1]) > Math.abs(it.transform[0]) * 0.1 || it.transform[0] < 0,
        }));
      const [vx0, vy0, vx1, vy1] = page.view;
      const { rules, imageBoxes } = drawing(pdfjsLib.OPS, ops, (vx1 - vx0) * (vy1 - vy0));
      pages.push({ items, images: imageBoxes.length, imageBoxes, rules, top: -vy1, bottom: -vy0 });
      page.cleanup();
    }
    const markdown = layoutToMarkdown(pages);
    const meta = await pdf.getMetadata().catch(() => null);
    return { markdown, title: meta?.info?.Title || null };
  } finally {
    await task.destroy();
  }
}

// pdf.js path data (constructPath): moveTo, lineTo, curveTo, quadraticCurveTo, closePath
const MOVE = 0;
const LINE = 1;
const CURVE = 2;
const QUAD = 3;
const CLOSE = 4;

const mul = (m, n) => [
  m[0] * n[0] + m[2] * n[1],
  m[1] * n[0] + m[3] * n[1],
  m[0] * n[2] + m[2] * n[3],
  m[1] * n[2] + m[3] * n[3],
  m[0] * n[4] + m[2] * n[5] + m[4],
  m[1] * n[4] + m[3] * n[5] + m[5],
];
// page space with y downward, as the text items
const apply = (m, x, y) => [m[0] * x + m[2] * y + m[4], -(m[1] * x + m[3] * y + m[5])];

function isWhite(args) {
  const a = args?.[0];
  if (typeof a === "string") return /^#?f{6}$/i.test(a);
  const v = Array.isArray(args) ? args.map(Number) : [];
  if (v.length === 4) return v.every((x) => x <= 0.02); // CMYK
  if (!v.length || v.some(Number.isNaN)) return false;
  return v.every((x) => x >= 0.98 * (v.some((y) => y > 1) ? 255 : 1));
}

/**
 * Straight lines the page draws (table borders): stroked line segments, thin filled rectangles
 * and the edges of coloured boxes; invisible white boxes (page backgrounds) are skipped. Also the
 * box of every image. Follows the transform stack of the operator list. Mirrors _page_rules.
 */
export function drawing(OPS, ops, pageArea) {
  const rules = [];
  const imageBoxes = [];
  let ctm = [1, 0, 0, 1, 0, 0];
  let white = false;
  const stack = [];
  const strokeOps = new Set([OPS.stroke, OPS.closeStroke, OPS.fillStroke, OPS.eoFillStroke, OPS.closeFillStroke, OPS.closeEOFillStroke]);
  const fillOps = new Set([OPS.fill, OPS.eoFill, OPS.fillStroke, OPS.eoFillStroke, OPS.closeFillStroke, OPS.closeEOFillStroke]);
  const imageOps = new Set([OPS.paintImageXObject, OPS.paintInlineImageXObject, OPS.paintImageXObjectRepeat]);
  const fillColorOps = new Set([OPS.setFillRGBColor, OPS.setFillGray, OPS.setFillCMYKColor, OPS.setFillColor, OPS.setFillColorN].filter((x) => x !== undefined));
  for (let i = 0; i < ops.fnArray.length; i++) {
    const fn = ops.fnArray[i];
    const args = ops.argsArray[i];
    if (fn === OPS.save) stack.push([ctm, white]);
    else if (fn === OPS.restore) [ctm, white] = stack.pop() || [ctm, white];
    else if (fn === OPS.transform) ctm = mul(ctm, args);
    else if (fn === OPS.paintFormXObjectBegin) {
      stack.push([ctm, white]);
      if (Array.isArray(args?.[0]) || ArrayBuffer.isView(args?.[0])) ctm = mul(ctm, Array.from(args[0]));
    } else if (fn === OPS.paintFormXObjectEnd) [ctm, white] = stack.pop() || [ctm, white];
    else if (fillColorOps.has(fn)) white = fn === OPS.setFillRGBColor || fn === OPS.setFillGray || fn === OPS.setFillCMYKColor ? isWhite(args) : false;
    else if (imageOps.has(fn)) {
      const ys = [apply(ctm, 0, 0), apply(ctm, 1, 0), apply(ctm, 0, 1), apply(ctm, 1, 1)].map((p) => p[1]);
      imageBoxes.push([Math.min(...ys), Math.max(...ys)]);
    } else if (fn === OPS.constructPath) {
      const paint = args[0];
      const data = args[1]?.[0];
      if (!data || (!strokeOps.has(paint) && !fillOps.has(paint))) continue;
      for (const sub of subpaths(data)) {
        const pts = sub.points.map(([x, y]) => apply(ctm, x, y));
        if (strokeOps.has(paint)) {
          for (const [a, b] of sub.segments) {
            const [p, q] = [pts[a], pts[b]];
            if (Math.abs(p[0] - q[0]) < 0.5 || Math.abs(p[1] - q[1]) < 0.5) rules.push({ x0: p[0], y0: p[1], x1: q[0], y1: q[1] });
          }
        }
        if (fillOps.has(paint) && !strokeOps.has(paint)) {
          const box = rectOf(pts, sub);
          if (!box) continue;
          const [x0, y0, x1, y1] = box;
          if (x1 - x0 <= 2 || y1 - y0 <= 2) rules.push({ x0, y0, x1, y1 });
          else if (!white && (x1 - x0) * (y1 - y0) < pageArea * 0.5) {
            rules.push({ x0, y0, x1, y1: y0 }, { x0, y0: y1, x1, y1 }, { x0, y0, x1: x0, y1 }, { x0: x1, y0, x1, y1 });
          }
        }
      }
    }
  }
  return { rules, imageBoxes };
}

/** Subpaths of pdf.js path data: points and the straight segments between them. */
function subpaths(data) {
  const out = [];
  let cur = null;
  for (let i = 0; i < data.length; ) {
    const op = data[i++];
    if (op === MOVE) {
      cur = { points: [[data[i++], data[i++]]], segments: [], curved: false, closed: false };
      out.push(cur);
    } else if (op === LINE) {
      if (!cur) {
        cur = { points: [[0, 0]], segments: [], curved: false, closed: false };
        out.push(cur);
      }
      cur.points.push([data[i++], data[i++]]);
      cur.segments.push([cur.points.length - 2, cur.points.length - 1]);
    } else if (op === CURVE || op === QUAD) {
      const n = op === CURVE ? 6 : 4;
      if (cur) {
        cur.points.push([data[i + n - 2], data[i + n - 1]]);
        cur.curved = true;
      }
      i += n;
    } else if (op === CLOSE) {
      if (cur && cur.points.length > 1) {
        cur.segments.push([cur.points.length - 1, 0]);
        cur.closed = true;
      }
    } else break; // unknown operator: stop reading this path
  }
  return out;
}

/** The box of an axis-aligned rectangle subpath (4 corners, optionally repeating the first). */
function rectOf(pts, sub) {
  if (sub.curved) return null;
  let p = pts;
  if (p.length === 5 && Math.abs(p[4][0] - p[0][0]) < 0.5 && Math.abs(p[4][1] - p[0][1]) < 0.5) p = p.slice(0, 4);
  if (p.length !== 4) return null;
  for (let k = 0; k < 4; k++) {
    const [a, b] = [p[k], p[(k + 1) % 4]];
    if (Math.abs(a[0] - b[0]) >= 0.5 && Math.abs(a[1] - b[1]) >= 0.5) return null;
  }
  const xs = p.map((q) => q[0]);
  const ys = p.map((q) => q[1]);
  return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
}
