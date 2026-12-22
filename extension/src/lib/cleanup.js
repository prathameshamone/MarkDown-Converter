// Final pass over any converter's output (mirrors backend/app/conv/markdown.py: clean_markdown).
import { placeholder, tidyMarkdown } from "./markdown.js";

const DATA_URI_IMG = /!\[([^\]]*)\]\(data:[^)]*\)/g;
const IMG = /!\[((?:\\.|[^\]\\])*)\]\([^)]*\)/g;
const LINK = /(?<!!)\[((?:\\.|[^\]\\])+)\]\([^)]*\)/g;
const FENCE = /^ {0,3}(`{3,}|~{3,})/;

/** Applies `fn` to the text outside fenced code blocks. */
function outsideCode(md, fn) {
  const out = [];
  let buf = [];
  let fence = null;
  const flush = () => {
    if (buf.length) out.push(fn(buf.join("\n")));
    buf = [];
  };
  for (const line of md.split("\n")) {
    if (fence) {
      out.push(line);
      if (new RegExp(`^ {0,3}${fence[0]}{${fence.length},}\\s*$`).test(line)) fence = null;
      continue;
    }
    const f = FENCE.exec(line);
    if (f) {
      flush();
      fence = f[1];
      out.push(line);
      continue;
    }
    buf.push(line);
  }
  flush();
  return out.join("\n");
}

export function cleanMarkdown(text, { stripImages = false, stripLinks = false } = {}) {
  let t = String(text || "").replace(/\r\n?/g, "\n");
  t = outsideCode(t, (s) => {
    // Embedded base64 images are pure token waste: always replaced.
    s = s.replace(DATA_URI_IMG, (_, alt) => placeholder("Image", alt));
    if (stripImages) s = s.replace(IMG, (_, alt) => placeholder("Image", alt.replace(/\\(.)/g, "$1")));
    if (stripLinks) s = s.replace(LINK, "$1");
    return s;
  });
  return tidyMarkdown(t);
}
