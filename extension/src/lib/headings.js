// Cautious heading inference for documents without (or with only some) heading styles:
// DOCX direct formatting, PDF. Mirrored in backend/app/conv/headings.py: keep the two in sync.
//
// A paragraph is a heading candidate only if ALL of these hold:
//  - it is an ordinary paragraph (not a list item, table cell or text box)
//  - it is visibly different from body text: font >= 1.15x body size (>= 1.05x if bold),
//    or entirely bold at body size
//  - it is short: <= 12 words when larger, <= 8 when only bold, <= 20 when numbered
//    ("3.1 Title"); always <= 120 chars
//  - it does not end like a sentence or a label (. , ; : !) and contains a letter
//  - it is followed by another non-empty block
//  - with opts.repeatGuard (PDF): it is not a running header/footer, i.e. text that occurs
//    3+ times at the top or bottom of a page (blocks marked margin: true), nor text that occurs
//    3+ times in different sizes (labels inside scaled figures). Repeated section titles in
//    the body ("Aim", "References") keep one style and stay candidates. Off for DOCX.
// Bold-only candidates are ignored when most body-size paragraphs are bold (> 50%).
// Bold-only lines WITHOUT numbering are labels, not headings, when the document marks its
// headings with a larger font (inferred or styled), unless they belong to a title series.
// Title series: emphasised short paragraphs with the same words before a running number
// ("Chapter 3", "Unit No. 7"), at least two different numbers. Every member gets one level
// (the most common among members that are headings), so the same role keeps the same level
// even when its formatting drifts.
// If more than half of all blocks (tables included) would become headings, nothing is inferred.
//
// Levels:
//  - each candidate gets a style key: font size (0 for body size), numbering depth (unnumbered
//    counts as depth 1, a sibling of "1 Intro"), bold
//  - keys are ranked by size desc, then depth asc, then bold first; ranks become levels 1, 2...
//  - styled headings (kind 'heading' with a level) keep their level and anchor the ranking:
//    an inferred key equal to a styled one takes its level; others go one level below the
//    key ranked just above them
//  - decimal numbering sets nesting: depth d is one level below depth d-1, whatever the font
//  - when numbering restarts at 1 after each of several headings (a series of chapters with
//    sections 1, 2, 3 each), those headings are parents: numbered sections go one level below
//    them, and unnumbered headings formatted like the sections ("References") join the sections
//  - levels are capped at 6

const NUMBERED = /^(\d+(?:\.\d+)*)[.)]?\s+\S/;
// "Chapter 3", "Unit No. 7: Title": up to four words (no digits) before a whole number
const SERIES = /^(\p{L}[^\d\n]{0,40}?)\s*(\d{1,4})(?![\d.,]\d)/u;

/**
 * @param {{text:string, size:number|null, bold:boolean, kind:'p'|'li'|'cell'|'other'|'heading', level?:number}[]} blocks
 * @param {{bodySize?:number}} [opts]
 * @returns {number[]} heading level per block (styled headings keep theirs; 0 = not a heading)
 */
export function inferHeadings(blocks, opts = {}) {
  const levels = blocks.map((b) => (b.kind === "heading" && b.level ? b.level : 0));
  const paras = blocks.filter((b) => b.kind === "p" && b.text.trim());
  if (paras.length < 2) return levels;

  const bodySize = opts.bodySize ?? dominantSize(paras);
  const bodyParas = paras.filter((b) => !bodySize || !b.size || b.size < bodySize * 1.15);
  const boldShare = bodyParas.length ? bodyParas.filter((b) => b.bold).length / bodyParas.length : 1;
  const norm = (t) => t.replace(/\s+/g, " ").trim();
  const seen = new Map();
  // Text repeated 3+ times in different sizes is a label inside scaled figures, not a title.
  const count = new Map();
  const sizes = new Map();
  for (const b of paras) {
    const k = norm(b.text).toLowerCase();
    count.set(k, (count.get(k) || 0) + 1);
    if (!sizes.has(k)) sizes.set(k, new Set());
    sizes.get(k).add(b.size ? round(b.size) : null);
    if (b.margin) seen.set(k, (seen.get(k) || 0) + 1);
  }
  const repeated = (text, b) => {
    const k = text.toLowerCase();
    return (!!b.margin && (seen.get(k) || 0) >= 3) || ((count.get(k) || 0) >= 3 && sizes.get(k).size > 1);
  };

  const styleOf = (b, text) => {
    const ratio = bodySize && b.size ? b.size / bodySize : 1;
    const larger = ratio >= 1.15 || (b.bold && ratio >= 1.05);
    const m = NUMBERED.exec(text);
    return { ratio, larger, depth: m ? m[1].split(".").length : 0, size: larger ? round(b.size) : 0, bold: !!b.bold };
  };

  const series = titleSeries(blocks, (b) => styleOf(b, norm(b.text)).larger);
  let cands = [];
  blocks.forEach((b, i) => {
    if (b.kind !== "p") return;
    const text = norm(b.text);
    if (!text || (opts.repeatGuard && repeated(text, b)) || text.length > 120 || !/\p{L}/u.test(text) || /[.,;:!]$/.test(text)) return;
    if (!blocks.slice(i + 1).some((x) => x.text.trim())) return;
    const s = styleOf(b, text);
    const boldOnly = !s.larger && s.bold && boldShare <= 0.5 && s.ratio >= 0.95;
    if (!s.larger && !boldOnly) return;
    const maxWords = s.depth || series.has(i) ? 20 : s.larger ? 12 : 8;
    if (text.split(" ").length > maxWords) return;
    cands.push({ i, ...s });
  });

  const styled = blocks
    .map((b) => (b.kind === "heading" && b.level ? { level: b.level, ...styleOf(b, norm(b.text)) } : null))
    .filter(Boolean);
  // Body-size bold text without numbering is a label when headings use a larger font.
  if (cands.some((c) => c.size) || styled.some((s) => s.size)) cands = cands.filter((c) => c.size || c.depth || series.has(c.i));

  const content = blocks.filter((b) => b.text.trim() || b.kind !== "p").length; // tables count too
  if (!cands.length || cands.length > content * 0.5) return levels;

  // Rank style keys; styled headings anchor their keys to their own level.
  const key = (c) => `${c.size}|${Math.max(1, c.depth)}|${c.bold}`;
  const order = (a, b) => b.size - a.size || Math.max(1, a.depth) - Math.max(1, b.depth) || Number(b.bold) - Number(a.bold);
  const fixed = new Map();
  for (const [k, group] of groupBy(styled, key)) fixed.set(k, mode(group.map((s) => s.level)));
  const tiers = [...new Map([...styled, ...cands].map((c) => [key(c), c])).values()].sort(order);
  const rank = new Map();
  let last = 0;
  for (const t of tiers) {
    const k = key(t);
    last = fixed.has(k) ? fixed.get(k) : last + 1;
    rank.set(k, last);
  }
  for (const c of cands) levels[c.i] = rank.get(key(c));

  // Decimal numbering sets nesting: depth d sits one level below depth d-1.
  const numbered = cands.filter((c) => c.depth);
  if (numbered.length) {
    const minDepth = Math.min(...numbered.map((c) => c.depth));
    const base = mode(numbered.filter((c) => c.depth === minDepth).map((c) => levels[c.i]));
    for (const c of numbered) levels[c.i] = base + c.depth - minDepth;
  }

  // A title series keeps one level, whatever each member's formatting.
  const seriesLevel = new Map();
  for (const members of groupBy([...series.keys()], (i) => series.get(i)).values()) {
    const leveled = members.filter((i) => levels[i]);
    if (!leveled.length) continue;
    const level = mode(leveled.map((i) => levels[i]));
    for (const i of members) {
      if (blocks[i].kind === "heading") continue; // styled levels come from the document
      if (!levels[i]) cands.push({ i, ...styleOf(blocks[i], norm(blocks[i].text)) });
      levels[i] = level;
      seriesLevel.set(i, level);
    }
  }

  // Numbering that restarts at 1 after several headings nests under those headings.
  const top = cands.filter((c) => c.depth && c.depth === Math.min(...numbered.map((n) => n.depth)) && !seriesLevel.has(c.i));
  const restarts = top.filter((c) => leadNumber(blocks[c.i].text) === 1);
  if (restarts.length >= 2) {
    const sectionKeys = new Set(top.map(key));
    // the parent: nearest earlier heading that is not numbered and not formatted like a section
    // (so a previous chapter's "References" is skipped), unless styled or a series title
    const parentOf = (c) => {
      for (let j = c.i - 1; j >= 0; j--) {
        if (!levels[j] || NUMBERED.test(norm(blocks[j].text))) continue;
        const pinned = blocks[j].kind === "heading" || seriesLevel.has(j);
        if (pinned || !sectionKeys.has(key(styleOf(blocks[j], norm(blocks[j].text))))) return j;
      }
      return -1;
    };
    const parents = restarts.map(parentOf).filter((j) => j >= 0);
    if (parents.length >= 2) {
      const parentLevel = mode(parents.map((j) => levels[j]));
      const base = mode(top.map((c) => levels[c.i]));
      const shift = parentLevel + 1 - base;
      if (shift > 0) for (const c of numbered) levels[c.i] += shift;
      // unnumbered headings formatted like the sections are their siblings
      const parentSet = new Set(parents);
      for (const c of cands) {
        if (!c.depth && !parentSet.has(c.i) && !seriesLevel.has(c.i) && sectionKeys.has(key(c))) levels[c.i] = Math.max(levels[c.i], base + Math.max(0, shift));
      }
    }
  }
  for (const c of cands) levels[c.i] = Math.min(6, levels[c.i]);
  return levels;
}

const leadNumber = (text) => {
  const m = NUMBERED.exec(text.trim());
  return m ? +m[1].split(".")[0] : null;
};

/**
 * Title series: block index -> series key, for emphasised (bold, larger or styled) short
 * paragraphs that share the words before a running number, with >= 2 different numbers.
 */
function titleSeries(blocks, isLarger) {
  const groups = new Map();
  blocks.forEach((b, i) => {
    if (b.kind !== "p" && b.kind !== "heading") return;
    const text = b.text.replace(/\s+/g, " ").trim();
    if (!text || text.length > 120 || /[.,;:!]$/.test(text)) return;
    if (!(b.bold || b.kind === "heading" || isLarger(b))) return;
    const m = SERIES.exec(text);
    if (!m || m[1].trim().split(" ").length > 4) return;
    const k = m[1].trim().toLowerCase();
    if (!groups.has(k)) groups.set(k, []);
    groups.get(k).push({ i, n: +m[2] });
  });
  const out = new Map();
  for (const [k, members] of groups) {
    if (new Set(members.map((m) => m.n)).size < 2) continue;
    for (const m of members) out.set(m.i, k);
  }
  return out;
}

const round = (n) => Math.round(n * 2) / 2;

function groupBy(items, fn) {
  const m = new Map();
  for (const it of items) m.set(fn(it), [...(m.get(fn(it)) || []), it]);
  return m;
}

/** Most common value; ties go to the smallest (the higher heading level). */
function mode(values) {
  const n = new Map();
  for (const v of values) n.set(v, (n.get(v) || 0) + 1);
  return [...n.entries()].sort((a, b) => b[1] - a[1] || a[0] - b[0])[0][0];
}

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
