// Node test environment: a DOMParser for HTML (Turndown already uses domino under Node).
import domino from "@mixmark-io/domino";

globalThis.DOMParser ??= class {
  parseFromString(html) {
    return domino.createDocument(html);
  }
};
