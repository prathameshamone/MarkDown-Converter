// Which digits a cell's number format hides, and the stored value to show next to it.
// SheetJS (SSF) formats the cell; this only decides whether "3.1415926536" needs
// "(3.14159265358979)" after it. Mirrors hides_digits/stored in backend/app/conv/numfmt.py:
// keep the two in sync (same sections, tokens and rules).

function sections(fmt) {
  const out = [];
  let cur = "";
  for (let i = 0; i < fmt.length; ) {
    const ch = fmt[i];
    if (ch === '"') {
      let j = fmt.indexOf('"', i + 1);
      if (j < 0) j = fmt.length - 1;
      cur += fmt.slice(i, j + 1);
      i = j + 1;
    } else if ("\\_*".includes(ch) && i + 1 < fmt.length) {
      cur += fmt.slice(i, i + 2);
      i += 2;
    } else if (ch === "[") {
      let j = fmt.indexOf("]", i);
      if (j < 0) j = fmt.length - 1;
      cur += fmt.slice(i, j + 1);
      i = j + 1;
    } else {
      if (ch === ";") {
        out.push(cur);
        cur = "";
      } else cur += ch;
      i++;
    }
  }
  out.push(cur);
  return out;
}

/** [kind, text]: lit (literal text), br ([...] contents) or ch (a format character). */
function tokens(section) {
  const toks = [];
  for (let i = 0; i < section.length; ) {
    const ch = section[i];
    if (ch === '"') {
      let j = section.indexOf('"', i + 1);
      if (j < 0) j = section.length;
      toks.push(["lit", section.slice(i + 1, j)]);
      i = j + 1;
    } else if (ch === "\\" && i + 1 < section.length) {
      toks.push(["lit", section[i + 1]]);
      i += 2;
    } else if (ch === "_" && i + 1 < section.length) {
      toks.push(["lit", " "]);
      i += 2;
    } else if (ch === "*" && i + 1 < section.length) {
      i += 2;
    } else if (ch === "[") {
      let j = section.indexOf("]", i);
      if (j < 0) j = section.length;
      toks.push(["br", section.slice(i + 1, j)]);
      i = j + 1;
    } else {
      toks.push(["ch", ch]);
      i++;
    }
  }
  return toks;
}

const COND = /^(<=|>=|<>|<|>|=)\s*(-?\d+(?:\.\d*)?)$/;
const ELAPSED = /^(h+|m+|s+)$/i;

/** Tokens with brackets resolved, plus the section's condition (or null). */
function clean(section) {
  let cond = null;
  const out = [];
  for (const [kind, text] of tokens(section)) {
    if (kind !== "br") out.push([kind, text]);
    else if (COND.test(text)) cond = text;
    else if (ELAPSED.test(text)) out.push(["elapsed", text.toLowerCase()]);
    else if (text.startsWith("$")) {
      const t = text.slice(1).split("-")[0];
      if (t) out.push(["lit", t]);
    }
  }
  return [out, cond];
}

function passes(cond, v) {
  const [, op, num] = cond.match(COND);
  const n = parseFloat(num);
  return { "<": v < n, ">": v > n, "=": v === n, "<=": v <= n, ">=": v >= n, "<>": v !== n }[op];
}

const isDate = (toks) => toks.some(([kind, t]) => kind === "elapsed" || (kind === "ch" && t && "ymdhs".includes(t.toLowerCase())));
const isPh = (t) => t.length === 1 && "0#?".includes(t);
const isCh = (tok, t) => tok && tok[0] === "ch" && tok[1] === t;

function generalAt(toks) {
  const word = toks.map(([kind, t]) => (kind === "ch" ? t : "\0")).join("").toLowerCase();
  const k = word.indexOf("general");
  if (k < 0) return null;
  for (let j = k; j < k + 7; j++) if (toks[j][0] !== "ch") return null;
  return k;
}

/** [prefix, integer part, has dot, decimals, suffix], as _split_number in numfmt.py. */
function splitNumber(toks) {
  const phs = [];
  toks.forEach(([kind, t], k) => kind === "ch" && isPh(t) && phs.push(k));
  if (!phs.length) return [toks, [], false, [], []];
  let first = phs[0];
  let last = phs[phs.length - 1];
  const dot = toks.findIndex(([kind, t]) => kind === "ch" && t === ".");
  if (dot >= 0 && (dot < first || dot > last)) {
    if (dot > last) last = dot;
    else first = dot;
  }
  const prefix = toks.slice(0, first);
  const core = toks.slice(first, last + 1);
  const suffix = toks.slice(last + 1);
  if (dot >= 0 && first <= dot && dot <= last) {
    const k = dot - first;
    return [prefix, core.slice(0, k), true, core.slice(k + 1), suffix];
  }
  return [prefix, core, false, [], suffix];
}

const countPh = (toks) => toks.filter(([kind, t]) => kind === "ch" && isPh(t)).length;

/** Python's f"{x:.14e}": 15 significant digits, exponent with at least two digits. */
function exp14(x) {
  const [m, e] = x.toExponential(14).split("e");
  const n = Number(e);
  return `${m}e${n < 0 ? "-" : "+"}${String(Math.abs(n)).padStart(2, "0")}`;
}

/** |v| at 15 significant digits as [digits, e10]: |v| = digits * 10^e10, no trailing zeros. */
function digits15(v) {
  const [m, e] = Math.abs(v).toExponential(14).split("e");
  const digits = m.replace(".", "").replace(/0+$/, "") || "0";
  return [digits, digits === "0" ? 0 : Number(e) - (digits.length - 1)];
}

/** The stored value at 15 significant digits: 3.14159265358979, 1234567.891, 1.5e-05, 1e+20. */
export function stored(v) {
  const [digits, e10] = digits15(v);
  if (digits === "0") return "0";
  const sign = v < 0 ? "-" : "";
  const adj = digits.length - 1 + e10;
  if (adj < -4 || adj >= 15) {
    const mant = digits[0] + (digits.length > 1 ? "." + digits.slice(1) : "");
    return `${sign}${mant}e${adj < 0 ? "-" : "+"}${String(Math.abs(adj)).padStart(2, "0")}`;
  }
  if (e10 >= 0) return sign + digits + "0".repeat(e10);
  const point = digits.length + e10;
  return sign + (point > 0 ? digits.slice(0, point) : "0") + "." + (point < 0 ? "0".repeat(-point) : "") + digits.slice(Math.max(point, 0));
}

function sectionFor(v, fmt) {
  const parsed = sections(fmt).slice(0, 3).map(clean);
  if (parsed.some(([, c]) => c)) {
    if (v < 0) return null;
    const hit = parsed.find(([, c]) => c === null || passes(c, v));
    return hit ? [hit[0], true] : null;
  }
  if (parsed.length === 1 || v > 0 || (v === 0 && parsed.length < 3)) return [parsed[0][0], true];
  return v < 0 ? [parsed[1][0], false] : [parsed[2][0], false];
}

const litsLoose = (toks) => toks.filter(([kind, t]) => kind === "lit" || (kind === "ch" && !"0#?.,%Ee@".includes(t))).map(([, t]) => t).join("");

function fractionHides(v, toks) {
  const slash = toks.findIndex((tok) => isCh(tok, "/"));
  const left = toks.slice(0, slash);
  const right = toks.slice(slash + 1);
  let denText = "";
  for (const [kind, t] of right) {
    if (kind === "ch" && (isPh(t) || /^\d$/.test(t))) denText += t;
    else break;
  }
  if (!denText) return false;
  let j = left.length;
  while (j > 0 && left[j - 1][0] === "ch" && isPh(left[j - 1][1])) j--;
  const x = Math.abs(v);
  const whole = left.slice(0, j).some(([kind, t]) => kind === "ch" && isPh(t)) ? Math.floor(x) : 0;
  const f = x - whole;
  const target = exp14(x);
  const fixed = /^\d+$/.test(denText);
  const dens = fixed ? [Number(denText)] : Array.from({ length: 10 ** denText.length - 1 }, (_, k) => k + 1);
  for (const d of dens) if (d && exp14(whole + Math.floor(f * d + 0.5) / d) === target) return false;
  return true;
}

/**
 * True when fmt shows v with fewer digits than it holds (3.14159265358979 as 3.1415926536,
 * 12.5% as 13%, 1234567 as 1,235K), or hides it (a section with no digits, a negative section
 * without a sign). Dates, times, General, text and unknown formats are never lossy; neither is
 * noise past 15 significant digits (0.30000000000000004 as 0.3).
 */
export function hidesDigits(v, fmt) {
  if (typeof v !== "number" || !Number.isFinite(v) || !fmt || fmt.toLowerCase() === "general") return false;
  try {
    const sec = sectionFor(v, fmt);
    if (!sec) return false;
    const [toks, signed] = sec;
    if (generalAt(toks) !== null || isDate(toks)) return false;
    const chars = toks.filter(([kind]) => kind === "ch").map(([, t]) => t);
    if (chars.includes("@")) return false;
    if (!signed && v < 0 && ![..."-(−"].some((c) => litsLoose(toks).includes(c))) return true; // "0;0": the sign is gone
    const [digits, e10Raw] = digits15(v);
    if (digits === "0") return false;
    if (chars.includes("/") && chars.some(isPh)) return fractionHides(v, toks);
    let e10 = e10Raw + 2 * chars.filter((t) => t === "%").length;
    const eAt = toks.findIndex(([kind, t], k) => kind === "ch" && "Ee".includes(t) && k + 1 < toks.length && "+-".includes(toks[k + 1][1]));
    if (eAt >= 0) {
      const [, ipat, , dpat] = splitNumber(toks.slice(0, eAt));
      const intPh = countPh(ipat);
      const decimals = countPh(dpat);
      const step = intPh > 1 && ipat.some(([, t]) => t === "#") ? intPh : 1;
      const adj = digits.length - 1 + e10;
      const exp = step > 1 ? Math.floor(adj / step) * step : adj - (intPh > 1 ? intPh - 1 : 0);
      return Math.max(0, -(e10 - exp)) > decimals;
    }
    let [, ipat, , dpat, suffix] = splitNumber(toks);
    if (!ipat.length && !dpat.length) return true; // no digits shown at all
    let k = ipat.length;
    while (k > 0 && isCh(ipat[k - 1], ",")) k--;
    let scale = ipat.length - k;
    let n = 0;
    while (n < suffix.length && isCh(suffix[n], ",")) n++;
    scale += n;
    e10 -= 3 * scale;
    return Math.max(0, -e10) > countPh(dpat);
  } catch {
    return false;
  }
}

/**
 * SSF drops the minus sign of a negative number that rounds to zero in a one-section format
 * (-0.004 in 0.00 shows "0.00"); Excel, and numfmt.py, show "-0.00".
 */
export function lostMinus(v, fmt, shown) {
  if (typeof v !== "number" || !(v < 0) || !fmt || shown.includes("-")) return false;
  const secs = sections(fmt);
  if (secs.length !== 1) return false;
  const [toks, cond] = clean(secs[0]);
  return !cond && generalAt(toks) === null && !isDate(toks) && toks.some(([kind, t]) => kind === "ch" && isPh(t)) && !toks.some(([kind, t]) => kind === "ch" && t === "@");
}
