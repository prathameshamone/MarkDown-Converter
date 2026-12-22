// Cautious heading inference for documents without heading styles (DOCX direct formatting, PDF).
// Mirrored in backend/app/conv/headings.py: keep the two in sync.
//
// A block is a heading candidate only if ALL of these hold:
//  - it is an ordinary paragraph (not a list item, table cell or text box)
//  - it is visibly different from body text: font >= 1.15x body size (>= 1.05x if bold),
//    or entirely bold at body size
//  - it is short (<= 12 words when larger, <= 8 words when only bold; <= 120 chars)
//  - it does not end like a sentence or a label (. , ; : !) and contains a letter
//  - it is followed by another non-empty block
//  - its text does not occur 3+ times (running headers/footers, repeated figure labels)
// Bold-only candidates are ignored when most body-size paragraphs are bold (> 50%).
// If more than half of all blocks (tables included) would become headings, nothing is inferred.
// Levels: larger font => higher level; within the same size, numbering depth (1. / 1.1 / 1.1.1)
// orders the levels; bold-only lines come last. Levels are capped at 6.

const NUMBERED = /^(\d+(?:\.\d+)*)[.)]?\s+\S/;

/**
 * @param {{text:string, size:number|null, bold:boolean, kind:'p'|'li'|'cell'|'other'}[]} blocks
 * @param {{bodySize?:number}} [opts]
 * @returns {number[]} heading level per block (0 = not a heading)
 */
export function inferHeadings(blocks, opts = {}) {
  const levels = blocks.map(() => 0);
  const paras = blocks.filter((b) => b.kind === "p" && b.text.trim());
  if (paras.length < 2) return levels;

  const bodySize = opts.bodySize ?? dominantSize(paras);
  const bodyParas = paras.filter((b) => !bodySize || !b.size || b.size < bodySize * 1.15);
  const boldShare = bodyParas.length ? bodyParas.filter((b) => b.bold).length / bodyParas.length : 1;

  const norm = (t) => t.replace(/\s+/g, " ").trim().toLowerCase();
  const seen = new Map();
  for (const b of paras) seen.set(norm(b.text), (seen.get(norm(b.text)) || 0) + 1);

  const cands = [];
  blocks.forEach((b, i) => {
    if (b.kind !== "p") return;
    const text = b.text.replace(/\s+/g, " ").trim();
    if (!text || seen.get(text.toLowerCase()) >= 3 || text.length > 120 || !/\p{L}/u.test(text) || /[.,;:!]$/.test(text)) return;
    const next = blocks.slice(i + 1).find((x) => x.text.trim());
    if (!next) return;
    const words = text.split(" ").length;
    const ratio = bodySize && b.size ? b.size / bodySize : 1;
    const larger = ratio >= 1.15 || (b.bold && ratio >= 1.05);
    const boldOnly = !larger && b.bold && boldShare <= 0.5 && ratio >= 0.95;
    if (larger ? words > 12 : !boldOnly || words > 8) return;
    const depth = NUMBERED.test(text) ? NUMBERED.exec(text)[1].split(".").length : 0;
    cands.push({ i, size: larger ? round(b.size) : 0, bold: !!b.bold, depth });
  });
  const content = blocks.filter((b) => b.text.trim() || b.kind !== "p").length; // tables count too
  if (!cands.length || cands.length > content * 0.5) return levels;

  // Rank distinct styles: size desc, then numbering depth asc (unnumbered first), then bold first.
  const key = (c) => `${c.size}|${c.depth}|${c.bold}`;
  const tiers = [...new Map(cands.map((c) => [key(c), c])).values()].sort(
    (a, b) => b.size - a.size || a.depth - b.depth || Number(b.bold) - Number(a.bold),
  );
  const rank = new Map(tiers.map((t, k) => [key(t), Math.min(6, k + 1)]));
  for (const c of cands) levels[c.i] = rank.get(key(c));
  return levels;
}

const round = (n) => Math.round(n * 2) / 2;

/** Font size carrying the most characters (the body text size). */
export function dominantSize(blocks) {
  const weight = new Map();
  for (const b of blocks) {
    if (!b.size) continue;
    const s = round(b.size);
    weight.set(s, (weight.get(s) || 0) + b.text.length);
  }
  let best = null;
  for (const [s, w] of weight) if (best === null || w > weight.get(best)) best = s;
  return best;
}
