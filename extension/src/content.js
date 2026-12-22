// Injected on demand into the active tab (never runs automatically).
// Exposes converters on a global that the popup calls via chrome.scripting.executeScript.
import { documentToMarkdown, selectionToMarkdown } from "./lib/html.js";

globalThis.__mdx = {
  page: () => documentToMarkdown(document),
  selection: () => selectionToMarkdown(window.getSelection()),
};
