// Office Open XML helpers (DOCX / XLSX): headings, charts, diagrams, embedded objects.
// Mirrored in backend/app/conv/ooxml.py.
import JSZip from "jszip";
import { DOMParser as XmlDOMParser, XMLSerializer } from "@xmldom/xmldom";
import { inferHeadings } from "./headings.js";
import { escapeHeading, escapeInline, numToken, placeholder, renderTable, cellText } from "./markdown.js";

const NS = {
  w: "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
  a: "http://schemas.openxmlformats.org/drawingml/2006/main",
  c: "http://schemas.openxmlformats.org/drawingml/2006/chart",
  r: "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
  rel: "http://schemas.openxmlformats.org/package/2006/relationships",
  xdr: "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing",
  dgm: "http://schemas.openxmlformats.org/drawingml/2006/diagram",
  s: "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
};

const parseXml = (s) => new XmlDOMParser({ onError: () => {} }).parseFromString(s, "text/xml");
// xmldom NodeLists are not iterable
const list = (nl) => Array.from({ length: nl ? nl.length : 0 }, (_, i) => nl.item(i));
const all = (el, ns, name) => (el ? list(el.getElementsByTagNameNS(NS[ns], name)) : []);
const first = (el, ns, name) => all(el, ns, name)[0] || null;
const attr = (el, ns, name) => (el ? el.getAttributeNS(NS[ns], name) || el.getAttribute(`${ns}:${name}`) || "" : "");
const childrenNS = (el, ns, name) =>
  el ? list(el.childNodes).filter((c) => c.localName === name && c.namespaceURI === NS[ns]) : [];

async function readText(zip, path) {
  const f = zip.file(path);
  return f ? f.async("string") : null;
}

/** Resolves relationship ids of a part: { rId: absoluteTargetPath }. */
async function readRels(zip, partPath) {
  const dir = partPath.replace(/[^/]+$/, "");
  const relsPath = `${dir}_rels/${partPath.slice(dir.length)}.rels`;
  const xml = await readText(zip, relsPath);
  const map = {};
  if (!xml) return map;
  for (const r of all(parseXml(xml), "rel", "Relationship")) {
    if (r.getAttribute("TargetMode") === "External") continue;
    map[r.getAttribute("Id")] = resolvePath(dir, r.getAttribute("Target"));
  }
  return map;
}

function resolvePath(dir, target) {
  if (target.startsWith("/")) return target.slice(1);
  const parts = (dir + target).split("/");
  const out = [];
  for (const p of parts) {
    if (p === "..") out.pop();
    else if (p && p !== ".") out.push(p);
  }
  return out.join("/");
}

// ------------------------------------------------------------------ charts

const textOf = (el) => all(el, "a", "t").map((t) => t.textContent).join("").trim();

function cachedPoints(el) {
  // <c:strCache>/<c:numCache> or <c:strLit>/<c:numLit> with <c:pt idx><c:v>
  const pts = [];
  for (const pt of all(el, "c", "pt")) {
    const v = first(pt, "c", "v");
    pts[+pt.getAttribute("idx")] = v ? v.textContent : "";
  }
  return pts;
}

/** Reads a chart part: title + cached data as a Markdown table. */
export function chartToMarkdown(chartXml) {
  const doc = parseXml(chartXml);
  const titleEl = first(doc, "c", "title");
  const title = titleEl ? textOf(titleEl) : "";
  const series = all(doc, "c", "ser").map((ser) => {
    const tx = first(ser, "c", "tx");
    const name = tx ? cachedPoints(tx).join(" ") || textOf(tx) : "";
    const cat = first(ser, "c", "cat") || first(ser, "c", "xVal");
    const val = first(ser, "c", "val") || first(ser, "c", "yVal");
    return { name, cats: cat ? cachedPoints(cat) : [], vals: val ? cachedPoints(val) : [] };
  });
  const n = Math.max(0, ...series.map((s) => Math.max(s.cats.length, s.vals.length)));
  if (!series.length || !n) return placeholder("Chart", title);
  const cats = series.find((s) => s.cats.length)?.cats || [];
  const grid = [["Category", ...series.map((s, i) => escapeInline(s.name || `Series ${i + 1}`))]];
  for (let i = 0; i < n; i++) {
    grid.push([cellText(escapeInline(cats[i] ?? String(i + 1))), ...series.map((s) => cellText(escapeInline(s.vals[i] ?? "")))]);
  }
  return `**Chart${title ? ": " + escapeHeading(title) : ""}**\n\n${renderTable(grid)}`;
}

// ------------------------------------------------------------------ DOCX

function onOff(el) {
  if (!el) return undefined;
  const v = attr(el, "w", "val");
  return !/^(0|false|off|none)$/i.test(v);
}

function readStyles(stylesXml) {
  const styles = new Map();
  const defaults = { size: 10, bold: false }; // OOXML: no w:sz anywhere means 10pt
  let defaultPara = null;
  if (!stylesXml) return { styles, defaults, defaultPara };
  const doc = parseXml(stylesXml);
  const rPrDefault = first(first(doc, "w", "rPrDefault"), "w", "rPr");
  if (rPrDefault) {
    const sz = first(rPrDefault, "w", "sz");
    if (sz) defaults.size = +attr(sz, "w", "val") / 2;
    defaults.bold = !!onOff(first(rPrDefault, "w", "b"));
  }
  for (const st of all(doc, "w", "style")) {
    const id = attr(st, "w", "styleId");
    const pPr = childrenNS(st, "w", "pPr")[0];
    const rPr = childrenNS(st, "w", "rPr")[0];
    const outline = first(pPr, "w", "outlineLvl");
    const numPr = pPr && childrenNS(pPr, "w", "numPr")[0];
    const sz = rPr && childrenNS(rPr, "w", "sz")[0];
    const b = rPr && childrenNS(rPr, "w", "b")[0];
    styles.set(id, {
      id,
      type: attr(st, "w", "type"),
      name: attr(first(st, "w", "name"), "w", "val"),
      basedOn: attr(first(st, "w", "basedOn"), "w", "val") || null,
      outline: outline ? +attr(outline, "w", "val") : null,
      numId: numPr ? attr(childrenNS(numPr, "w", "numId")[0], "w", "val") || null : null,
      ilvl: numPr && childrenNS(numPr, "w", "ilvl")[0] ? +attr(childrenNS(numPr, "w", "ilvl")[0], "w", "val") : null,
      size: sz ? +attr(sz, "w", "val") / 2 : null,
      bold: b ? onOff(b) : undefined,
    });
    if (attr(st, "w", "type") === "paragraph" && /^(1|true)$/.test(st.getAttribute("w:default") || "")) defaultPara = id;
  }
  return { styles, defaults, defaultPara };
}

function styleChain(styles, id) {
  const chain = [];
  const seen = new Set();
  while (id && styles.has(id) && !seen.has(id)) {
    seen.add(id);
    chain.push(styles.get(id));
    id = styles.get(id).basedOn;
  }
  return chain;
}
const fromChain = (chain, key) => chain.find((s) => s[key] !== null && s[key] !== undefined)?.[key];

function headingLevelOfStyle(chain) {
  if (!chain.length) return 0;
  const name = chain[0].name || "";
  const m = /^heading\s*([1-9])$/i.exec(name);
  if (m) return +m[1];
  if (/^title$/i.test(name)) return 1;
  const outline = fromChain(chain, "outline");
  return outline !== undefined && outline < 9 ? outline + 1 : 0;
}

// ------------------------------------------------------------------ DOCX list numbering

function parseLvl(l) {
  const child = (name) => childrenNS(l, "w", name)[0];
  return {
    start: child("start") ? +attr(child("start"), "w", "val") : 0,
    fmt: attr(child("numFmt"), "w", "val") || "decimal",
    text: child("lvlText") ? attr(child("lvlText"), "w", "val") : "",
    restart: child("lvlRestart") ? +attr(child("lvlRestart"), "w", "val") : null,
    legal: !!child("isLgl"),
  };
}

/** numbering.xml: abstract list definitions and the list instances (w:num) using them. */
function readNumbering(xml) {
  const abstracts = new Map();
  const nums = new Map();
  if (!xml) return { abstracts, nums };
  const doc = parseXml(xml);
  for (const a of all(doc, "w", "abstractNum")) {
    const levels = [];
    for (const l of childrenNS(a, "w", "lvl")) levels[+attr(l, "w", "ilvl")] = parseLvl(l);
    abstracts.set(attr(a, "w", "abstractNumId"), levels);
  }
  for (const n of all(doc, "w", "num")) {
    const overrides = new Map();
    const lvlDefs = new Map();
    for (const o of childrenNS(n, "w", "lvlOverride")) {
      const k = +attr(o, "w", "ilvl");
      const so = childrenNS(o, "w", "startOverride")[0];
      if (so) overrides.set(k, +attr(so, "w", "val"));
      const lvl = childrenNS(o, "w", "lvl")[0];
      if (lvl) lvlDefs.set(k, parseLvl(lvl));
    }
    nums.set(attr(n, "w", "numId"), { abs: attr(childrenNS(n, "w", "abstractNumId")[0], "w", "val"), overrides, lvlDefs });
  }
  return { abstracts, nums };
}

const ROMAN = [[1000, "M"], [900, "CM"], [500, "D"], [400, "CD"], [100, "C"], [90, "XC"], [50, "L"], [40, "XL"], [10, "X"], [9, "IX"], [5, "V"], [4, "IV"], [1, "I"]];
function roman(n) {
  let out = "";
  for (const [v, r] of ROMAN) for (; n >= v; n -= v) out += r;
  return out || String(n);
}
const letters = (n) => (n > 0 ? String.fromCharCode(97 + ((n - 1) % 26)).repeat(Math.floor((n - 1) / 26) + 1) : String(n));

function formatNumber(n, fmt) {
  switch (fmt) {
    case "decimalZero": return n < 10 && n >= 0 ? `0${n}` : String(n);
    case "lowerLetter": return letters(n);
    case "upperLetter": return letters(n).toUpperCase();
    case "lowerRoman": return roman(n).toLowerCase();
    case "upperRoman": return roman(n);
    default: return String(n); // decimal and anything exotic
  }
}

/**
 * Word list numbering: counters run per abstract list (lists interrupted by other content
 * continue), a w:num's startOverride restarts it, deeper levels restart when a higher level
 * advances (w:lvlRestart honoured). Returns per paragraph { label, bullet, abs, ilvl } or null.
 */
function makeNumberer({ abstracts, nums }) {
  const state = new Map();
  const seen = new Set();
  return (numId, ilvl) => {
    const num = nums.get(numId);
    const levels = num && abstracts.get(num.abs);
    if (!levels) return null;
    const lvlOf = (k) => num.lvlDefs.get(k) || levels[k];
    const def = lvlOf(ilvl);
    if (!def) return null;
    let st = state.get(num.abs);
    if (!st) state.set(num.abs, (st = { counts: [], starts: [] }));
    if (!seen.has(numId)) {
      seen.add(numId);
      for (const [k, v] of num.overrides) {
        st.counts[k] = undefined;
        st.starts[k] = v;
      }
    }
    const startOf = (k) => st.starts[k] ?? lvlOf(k)?.start ?? 0;
    st.counts[ilvl] = st.counts[ilvl] === undefined ? startOf(ilvl) : st.counts[ilvl] + 1;
    for (let k = ilvl + 1; k < 9; k++) {
      const r = lvlOf(k)?.restart;
      if (r === 0) continue; // never restarts
      if (r == null || ilvl <= r - 1) st.counts[k] = undefined;
    }
    const info = { abs: num.abs, ilvl, bullet: def.fmt === "bullet", label: "" };
    if (info.bullet || def.fmt === "none") return info;
    info.label = def.text
      .replace(/%([1-9])/g, (_, d) => {
        const k = +d - 1;
        return formatNumber(st.counts[k] ?? startOf(k), def.legal ? "decimal" : lvlOf(k)?.fmt || "decimal");
      })
      .trim();
    return info;
  };
}

/** List numbering of a paragraph: its own w:numPr, else its style's. numId 0 = none. */
function numberingOf(pPr, chain) {
  const np = pPr && childrenNS(pPr, "w", "numPr")[0];
  let numId = np ? attr(childrenNS(np, "w", "numId")[0], "w", "val") : "";
  let ilvl = np && childrenNS(np, "w", "ilvl")[0] ? +attr(childrenNS(np, "w", "ilvl")[0], "w", "val") : null;
  if (!numId) {
    const st = chain.find((s) => s.numId);
    if (st) {
      numId = st.numId;
      ilvl ??= st.ilvl;
    }
  }
  return numId && numId !== "0" ? { numId, ilvl: ilvl ?? 0 } : null;
}

/**
 * Prepares a DOCX for mammoth. Returns the modified file, extra style-map lines and
 * a map of placeholder tokens -> Markdown (charts) to substitute after conversion.
 */
export async function prepareDocx(arrayBuffer) {
  const zip = await JSZip.loadAsync(arrayBuffer);
  const docPath = "word/document.xml";
  const docXml = await readText(zip, docPath);
  if (!docXml) return { buffer: arrayBuffer, styleMap: [], tokens: new Map() };
  const { styles, defaults, defaultPara } = readStyles(await readText(zip, "word/styles.xml"));
  const doc = parseXml(docXml);
  const rels = await readRels(zip, docPath);
  const styleMap = new Set();
  const tokens = new Map();

  // Custom styles that Word treats as headings (outline level), and Title.
  for (const st of styles.values()) {
    if (st.type !== "paragraph" || !st.name || st.name.includes("'")) continue;
    const level = headingLevelOfStyle(styleChain(styles, st.id));
    if (level && !/^heading\s*[1-9]$/i.test(st.name)) styleMap.add(`p[style-name='${st.name}'] => h${level}:fresh`);
  }

  // Paragraph blocks for heading inference.
  const body = first(doc, "w", "body");
  const paras = all(body, "w", "p");
  const numberer = makeNumberer(readNumbering(await readText(zip, "word/numbering.xml")));
  const blocks = paras.map((p) => {
    const pPr = childrenNS(p, "w", "pPr")[0];
    const styleId = attr(childrenNS(pPr, "w", "pStyle")[0], "w", "val") || defaultPara;
    const chain = styleChain(styles, styleId);
    const level = headingLevelOfStyle(chain);
    let kind = "p";
    for (let a = p.parentNode; a && a !== body; a = a.parentNode) {
      if (a.localName === "tc") kind = "cell";
      else if (a.localName === "txbxContent") kind = "other";
    }
    const numPr = numberingOf(pPr, chain);
    const num = numPr ? numberer(numPr.numId, numPr.ilvl) : null; // every paragraph advances its list
    if (kind === "p" && num) kind = "li";
    if (level) kind = "heading";

    let text = "";
    const sizes = new Map();
    let allBold = true;
    for (const r of all(p, "w", "r")) {
      let owner = r.parentNode;
      while (owner && owner.localName !== "p") owner = owner.parentNode;
      if (owner !== p) continue; // run of a nested text box
      const t = runText(r);
      if (!t) continue;
      text += t;
      if (!t.trim()) continue;
      const rPr = childrenNS(r, "w", "rPr")[0];
      const rChain = styleChain(styles, attr(first(rPr, "w", "rStyle"), "w", "val"));
      const szEl = rPr && childrenNS(rPr, "w", "sz")[0];
      const size = (szEl ? +attr(szEl, "w", "val") / 2 : null) ?? fromChain(rChain, "size") ?? fromChain(chain, "size") ?? defaults.size;
      const bEl = rPr && childrenNS(rPr, "w", "b")[0];
      const bold = (bEl ? onOff(bEl) : undefined) ?? fromChain(rChain, "bold") ?? fromChain(chain, "bold") ?? defaults.bold;
      // only runs with letters decide boldness: a plain "3.1" before a bold title is fine
      if (!bold && /\p{L}/u.test(t)) allBold = false;
      if (size) sizes.set(size, (sizes.get(size) || 0) + t.length);
    }
    const size = [...sizes.entries()].sort((a, b) => b[1] - a[1])[0]?.[0] ?? null;
    const label = num?.label || "";
    return { p, text: label && text.trim() ? `${label} ${text}` : text, size, bold: allBold && /\p{L}/u.test(text), kind, level, num };
  });

  // A numbered paragraph with no item of its own list (same level) right before or after it is
  // judged like an ordinary paragraph: Word-numbered headings ("1. Aim") look like this.
  const listKey = (b) => (b && b.num && !b.num.bullet ? `${b.num.abs}|${b.num.ilvl}` : null);
  const filled = blocks.filter((b) => b.text.trim());
  filled.forEach((b, k) => {
    if (b.kind !== "li" || !listKey(b)) return;
    if (listKey(filled[k - 1]) !== listKey(b) && listKey(filled[k + 1]) !== listKey(b)) b.kind = "p";
  });

  // Styled headings keep their level and anchor the levels of inferred ones.
  const levels = inferHeadings(blocks);
  levels.forEach((level, i) => {
    const b = blocks[i];
    if (!level || b.kind === "heading") return;
    setParagraphStyle(doc, b.p, `MdxHeading${level}`);
    const pPr = childrenNS(b.p, "w", "pPr")[0];
    const np = pPr && childrenNS(pPr, "w", "numPr")[0];
    if (np) pPr.removeChild(np); // now a heading, not a list item
    styleMap.add(`p.MdxHeading${level} => h${level}:fresh`);
  });

  // Word's list numbers (mammoth drops them): headings keep theirs as text; list items carry a
  // token that the list-item rule turns into the real marker, so interrupted lists continue.
  blocks.forEach((b, i) => {
    if (!b.num?.label || !b.text.trim()) return;
    prependRun(doc, b.p, levels[i] || b.kind === "heading" ? `${b.num.label} ` : numToken(b.num.label));
  });

  // Charts, diagrams and embedded objects mammoth would drop silently.
  let n = 0;
  for (const drawing of all(body, "w", "drawing")) {
    const gd = first(drawing, "a", "graphicData");
    const uri = gd?.getAttribute("uri") || "";
    let md = null;
    if (uri.endsWith("/chart")) {
      const target = rels[attr(first(gd, "c", "chart"), "r", "id")];
      const xml = target ? await readText(zip, target) : null;
      md = xml ? chartToMarkdown(xml) : placeholder("Chart", "");
    } else if (uri.endsWith("/diagram")) {
      const relIds = first(gd, "dgm", "relIds");
      const target = rels[attr(relIds, "r", "dm")];
      const xml = target ? await readText(zip, target) : null;
      const texts = xml ? all(parseXml(xml), "a", "t").map((t) => t.textContent.trim()).filter(Boolean) : [];
      md = placeholder("Diagram", texts.join("; "));
    }
    if (md !== null) replaceWithToken(doc, drawing, `MDXTOKEN${++n}X`, md, tokens);
  }
  for (const obj of all(body, "w", "object")) {
    if (all(obj, "urn:schemas-microsoft-com:vml", "imagedata").length) continue; // mammoth shows its preview image
    replaceWithToken(doc, obj, `MDXTOKEN${++n}X`, placeholder("Embedded object", ""), tokens);
  }

  zip.file(docPath, new XMLSerializer().serializeToString(doc));
  const buffer = await zip.generateAsync({ type: "arraybuffer" });
  return { buffer, styleMap: [...styleMap], tokens };
}

/** Visible text of a run: tabs and line breaks count as spaces ("2<tab>Methods" -> "2 Methods"). */
function runText(r) {
  let t = "";
  for (const c of list(r.childNodes)) {
    if (c.namespaceURI !== NS.w) continue;
    if (c.localName === "t") t += c.textContent;
    else if (c.localName === "tab" || c.localName === "br" || c.localName === "cr") t += " ";
    else if (c.localName === "noBreakHyphen") t += "-";
  }
  return t;
}

function prependRun(doc, p, text) {
  const r = doc.createElementNS(NS.w, "w:r");
  const t = doc.createElementNS(NS.w, "w:t");
  t.setAttribute("xml:space", "preserve");
  t.appendChild(doc.createTextNode(text));
  r.appendChild(t);
  const pPr = childrenNS(p, "w", "pPr")[0];
  p.insertBefore(r, pPr ? pPr.nextSibling : p.firstChild);
}

function setParagraphStyle(doc, p, styleId) {
  let pPr = childrenNS(p, "w", "pPr")[0];
  if (!pPr) {
    pPr = doc.createElementNS(NS.w, "w:pPr");
    p.insertBefore(pPr, p.firstChild);
  }
  let pStyle = childrenNS(pPr, "w", "pStyle")[0];
  if (!pStyle) {
    pStyle = doc.createElementNS(NS.w, "w:pStyle");
    pPr.insertBefore(pStyle, pPr.firstChild);
  }
  pStyle.setAttributeNS(NS.w, "w:val", styleId);
}

function replaceWithToken(doc, el, token, markdown, tokens) {
  const t = doc.createElementNS(NS.w, "w:t");
  t.appendChild(doc.createTextNode(token));
  el.parentNode.replaceChild(t, el);
  tokens.set(token, markdown);
}

/** Puts token Markdown (charts...) back, as its own block. */
export function applyTokens(markdown, tokens) {
  for (const [token, md] of tokens) markdown = markdown.split(token).join(`\n\n${md}\n\n`);
  return markdown;
}

// ------------------------------------------------------------------ XLSX drawings

/** For each sheet name: placeholders for its charts and pictures, in drawing order. */
export async function xlsxDrawings(arrayBuffer) {
  const out = new Map();
  let zip;
  try {
    zip = await JSZip.loadAsync(arrayBuffer);
  } catch {
    return out; // not a zip (e.g. legacy .xls)
  }
  const wbPath = "xl/workbook.xml";
  const wbXml = await readText(zip, wbPath);
  if (!wbXml) return out;
  const wbRels = await readRels(zip, wbPath);
  for (const sheet of all(parseXml(wbXml), "s", "sheet")) {
    const sheetPath = wbRels[attr(sheet, "r", "id")];
    const sheetXml = sheetPath && (await readText(zip, sheetPath));
    if (!sheetXml) continue;
    const sheetRels = await readRels(zip, sheetPath);
    const items = [];
    for (const d of all(parseXml(sheetXml), "s", "drawing")) {
      const drawingPath = sheetRels[attr(d, "r", "id")];
      const drawingXml = drawingPath && (await readText(zip, drawingPath));
      if (!drawingXml) continue;
      const drawingRels = await readRels(zip, drawingPath);
      const ddoc = parseXml(drawingXml);
      for (const anchor of [...all(ddoc, "xdr", "twoCellAnchor"), ...all(ddoc, "xdr", "oneCellAnchor"), ...all(ddoc, "xdr", "absoluteAnchor")]) {
        const chart = first(anchor, "c", "chart");
        if (chart) {
          const xml = await readText(zip, drawingRels[attr(chart, "r", "id")] || "");
          const t = xml ? first(parseXml(xml), "c", "title") : null;
          items.push(placeholder("Chart", t ? textOf(t) : ""));
          continue;
        }
        const pic = first(anchor, "xdr", "pic");
        if (pic) {
          const nv = first(pic, "xdr", "cNvPr");
          items.push(placeholder("Image", nv?.getAttribute("descr") || nv?.getAttribute("title") || ""));
        }
      }
    }
    if (items.length) out.set(sheet.getAttribute("name"), items);
  }
  return out;
}
