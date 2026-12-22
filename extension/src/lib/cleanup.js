// Token-saving post-processing (mirrors backend/app/cleanup.py).

const DATA_URI_IMG = /!\[([^\]]*)\]\(data:[^)]*\)/g;
const IMG = /!\[([^\]]*)\]\([^)]*\)/g;
const LINK = /(?<!!)\[([^\]]+)\]\([^)]*\)/g;

export function cleanMarkdown(text, { stripImages = false, stripLinks = false } = {}) {
  let t = text || "";
  t = t.replace(DATA_URI_IMG, (_, alt) => (alt ? `[image: ${alt}]` : "[image]"));
  if (stripImages) t = t.replace(IMG, (_, alt) => (alt ? `[image: ${alt}]` : ""));
  if (stripLinks) t = t.replace(LINK, "$1");
  t = t.replace(/[ \t]+$/gm, "");
  t = t.replace(/\n{3,}/g, "\n\n");
  return t.trim() + "\n";
}
