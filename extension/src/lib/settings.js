export const DEFAULTS = {
  backendUrl: "", // e.g. https://markitdown-api.onrender.com
  apiKey: "",
  mode: "auto", // auto: local first, server for the rest | local: never use server | server: always use server
  stripImages: false,
  stripLinks: false,
  addHeader: true, // prepend "# Title / Source:" for web pages
};

export async function getSettings() {
  const stored = await chrome.storage.local.get(DEFAULTS);
  return { ...DEFAULTS, ...stored };
}

export async function saveSettings(patch) {
  await chrome.storage.local.set(patch);
}
