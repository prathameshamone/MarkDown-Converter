// Reads positioned text, font size/weight and image counts from a PDF with pdf.js.
// pdf.js is passed in so the same code runs in the browser and (legacy build) under Node tests.
import { layoutToMarkdown } from "./pdf-layout.js";

const BOLD_FONT = /bold|black|heavy|semibold|demibold|demi\b|extrabold|ultrabold|\bmedi\b/i; // "-Medi": URW/Nimbus bold

export async function pdfToMarkdownWith(pdfjsLib, data) {
  // fontExtraProperties exposes font names ("Arial-BoldMT"), needed to detect bold text.
  const task = pdfjsLib.getDocument({ data, isEvalSupported: false, fontExtraProperties: true });
  const pdf = await task.promise;
  try {
    const OPS = pdfjsLib.OPS;
    const imageOps = new Set([OPS.paintImageXObject, OPS.paintInlineImageXObject, OPS.paintImageXObjectRepeat]);
    const pages = [];
    for (let i = 1; i <= pdf.numPages; i++) {
      const page = await pdf.getPage(i);
      // The operator list loads the fonts (for bold detection) and tells us about images.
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
      const images = ops.fnArray.filter((fn) => imageOps.has(fn)).length;
      pages.push({ items, images });
      page.cleanup();
    }
    const markdown = layoutToMarkdown(pages);
    const meta = await pdf.getMetadata().catch(() => null);
    return { markdown, title: meta?.info?.Title || null };
  } finally {
    await task.destroy();
  }
}
