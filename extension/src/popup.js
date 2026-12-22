import { getSettings, saveSettings } from "./lib/settings.js";
import { convertFile, convertUrl } from "./lib/pipeline.js";
import { cleanMarkdown } from "./lib/cleanup.js";
import { countTokens, estimateTokens } from "./lib/tokens.js";
import { serverConvertUrl, serverHealth } from "./lib/backend.js";

const $ = (id) => document.getElementById(id);
const params = new URLSearchParams(location.search);
if (params.has("action") || params.get("view") === "tab") document.body.classList.add("tab");

let settings;
const results = []; // { name, markdown, tokens, originalTokens, originalBytes, engine, error }
let selected = -1;

// ---------- helpers ----------
function setStatus(msg, kind = "") {
  $("status").textContent = msg;
  $("status").className = `status ${kind}`;
}

function setBusy(busy) {
  for (const id of ["convertPage", "convertSelection", "fileInput"]) $(id).disabled = busy;
  $("dropzone").style.pointerEvents = busy ? "none" : "";
}

const fmtNum = (n) => n.toLocaleString();
const fmtBytes = (b) => (b < 1024 ? `${b} B` : b < 1048576 ? `${(b / 1024).toFixed(1)} KB` : `${(b / 1048576).toFixed(1)} MB`);
const mdName = (name) => (name || "converted").replace(/[\\/:*?"<>|]+/g, "_").replace(/\.[^.]+$/, "").slice(0, 120) + ".md";

function finalize(r) {
  let md = cleanMarkdown(r.markdown, settings);
  if (r.isPage && settings.addHeader && r.title && !md.startsWith("# ")) {
    md = `# ${r.title}\n\nSource: ${r.source}\n\n${md}`;
  }
  return {
    name: r.name || r.title || r.source || "converted",
    markdown: md,
    tokens: countTokens(md),
    originalTokens: r.rawChars ? estimateTokens(r.rawChars) : null,
    originalBytes: r.originalBytes ?? null,
    engine: r.engine || "local",
  };
}

async function run(label, fn) {
  setBusy(true);
  setStatus(label);
  const t0 = performance.now();
  try {
    const out = await fn();
    const list = Array.isArray(out) ? out : [out];
    const ok = list.filter((r) => !r.error).length;
    const secs = ((performance.now() - t0) / 1000).toFixed(1);
    setStatus(
      ok === list.length ? `Converted ${ok} item${ok > 1 ? "s" : ""} in ${secs}s` : `${ok}/${list.length} converted`,
      ok === list.length ? "ok" : "error",
    );
  } catch (e) {
    console.error(e);
    setStatus(e.message || String(e), "error");
  } finally {
    setBusy(false);
  }
}

function addResult(r) {
  results.push(r);
  selected = results.length - 1;
  render();
  return r;
}

// ---------- rendering ----------
function render() {
  $("results").hidden = results.length === 0;
  $("downloadAll").hidden = results.filter((r) => !r.error).length < 2;

  const ul = $("resultList");
  ul.replaceChildren(
    ...results.map((r, i) => {
      const li = document.createElement("li");
      li.className = (i === selected ? "active " : "") + (r.error ? "error" : "");
      const name = document.createElement("span");
      name.className = "name";
      name.textContent = r.name;
      name.title = r.name;
      const meta = document.createElement("span");
      meta.className = "meta";
      meta.textContent = r.error ? "failed" : `${fmtNum(r.tokens)} tokens · ${r.engine}`;
      li.append(name, meta);
      li.onclick = () => { selected = i; render(); };
      return li;
    }),
  );

  const r = results[selected];
  if (!r) return;
  $("output").value = r.error ? `Error: ${r.error}` : r.markdown;

  const stats = $("stats");
  stats.replaceChildren();
  if (r.error) return;
  const parts = [`<b>${fmtNum(r.tokens)}</b> Markdown tokens`];
  if (r.originalTokens) {
    const saved = Math.max(0, Math.round((1 - r.tokens / r.originalTokens) * 100));
    parts.push(`vs ≈${fmtNum(r.originalTokens)} as raw HTML`, `<span class="saved">${saved}% saved</span>`);
  } else if (r.originalBytes) {
    parts.push(`from a ${fmtBytes(r.originalBytes)} file`);
  }
  parts.push(`converted ${r.engine === "server" ? "on server" : "in browser"}`);
  stats.innerHTML = parts.join(" · "); // only numbers & fixed strings, no user content
}

// ---------- actions ----------
async function activeTabId() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab) throw new Error("No active tab");
  return tab.id;
}

async function convertTab(tabId, what) {
  const tab = await chrome.tabs.get(tabId);
  const url = tab.url || "";
  let contentType = null;
  try {
    const [{ result }] = await chrome.scripting.executeScript({ target: { tabId }, func: () => document.contentType });
    contentType = result;
  } catch {
    // Restricted page (chrome://, Web Store, or file:// without permission): fall back to server by URL.
    if (/^https?:/.test(url) && settings.backendUrl && settings.mode !== "local") {
      return addResult(finalize(await serverConvertUrl(settings, url, () => setStatus("Waiting for server…"))));
    }
    throw new Error("This page can't be read by extensions. (For local files, enable \"Allow access to file URLs\" for this extension.)");
  }

  // The browser's built-in PDF viewer, images, etc.: fetch the URL and convert it as a file.
  if (what === "page" && contentType && !/html|xml/.test(contentType)) {
    return addResult(finalize(await convertUrl(url, settings, setStatus)));
  }

  await chrome.scripting.executeScript({ target: { tabId }, files: ["content.js"] });
  const [{ result }] = await chrome.scripting.executeScript({
    target: { tabId },
    func: (w) => globalThis.__mdx?.[w]?.(),
    args: [what],
  });
  if (!result) throw new Error(what === "selection" ? "Select some text on the page first." : "Could not read the page.");
  return addResult(finalize({ ...result, name: result.title || url, engine: "local" }));
}

async function convertFiles(files) {
  const out = [];
  for (const [i, f] of [...files].entries()) {
    setStatus(`Converting ${f.name} (${i + 1}/${files.length})…`);
    try {
      out.push(addResult(finalize(await convertFile(f, f.name, settings, setStatus))));
    } catch (e) {
      out.push(addResult({ name: f.name, error: e.message || String(e) }));
    }
  }
  return out;
}

function download(name, text) {
  const url = URL.createObjectURL(new Blob([text], { type: "text/markdown;charset=utf-8" }));
  const a = Object.assign(document.createElement("a"), { href: url, download: name });
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}

// ---------- wiring ----------
function bindSettings() {
  const fields = { backendUrl: "value", apiKey: "value", mode: "value", stripImages: "checked", stripLinks: "checked", addHeader: "checked" };
  for (const [key, prop] of Object.entries(fields)) {
    const el = $(key);
    el[prop] = settings[key];
    el.addEventListener("change", async () => {
      settings[key] = el[prop];
      await saveSettings({ [key]: settings[key] });
    });
  }
  if (!settings.backendUrl) $("settings").hidden = false; // first run: show settings
}

async function init() {
  settings = await getSettings();
  bindSettings();

  $("toggleSettings").onclick = () => ($("settings").hidden = !$("settings").hidden);
  $("openTab").onclick = () => chrome.tabs.create({ url: chrome.runtime.getURL("popup.html?view=tab") });

  $("testServer").onclick = async () => {
    const s = $("serverStatus");
    if (!settings.backendUrl) return (s.textContent = "Enter a URL first");
    s.textContent = "Checking…";
    try {
      const h = await serverHealth(settings, () => (s.textContent = "Waking up server (up to ~1 min)…"));
      s.textContent = `✓ Connected (max ${h.max_upload_mb} MB${h.auth ? ", key required" : ""})`;
    } catch (e) {
      s.textContent = `✗ ${e.message}`;
    }
  };

  $("convertPage").onclick = () => run("Reading page…", async () => convertTab(await activeTabId(), "page"));
  $("convertSelection").onclick = () => run("Reading selection…", async () => convertTab(await activeTabId(), "selection"));

  $("fileInput").onchange = (e) => {
    const files = [...e.target.files];
    e.target.value = "";
    if (files.length) run("Converting…", () => convertFiles(files));
  };
  const dz = $("dropzone");
  dz.addEventListener("dragover", (e) => { e.preventDefault(); dz.classList.add("over"); });
  dz.addEventListener("dragleave", () => dz.classList.remove("over"));
  dz.addEventListener("drop", (e) => {
    e.preventDefault();
    dz.classList.remove("over");
    const files = [...e.dataTransfer.files];
    if (files.length) run("Converting…", () => convertFiles(files));
  });

  $("copy").onclick = async () => {
    const r = results[selected];
    if (!r || r.error) return;
    await navigator.clipboard.writeText(r.markdown);
    setStatus("Copied to clipboard", "ok");
  };
  $("download").onclick = () => {
    const r = results[selected];
    if (r && !r.error) download(mdName(r.name), r.markdown);
  };
  $("downloadAll").onclick = () => {
    const ok = results.filter((r) => !r.error);
    download("converted.md", ok.map((r) => `<!-- source: ${r.name} -->\n\n${r.markdown}`).join("\n\n---\n\n"));
  };
  $("clear").onclick = () => { results.length = 0; selected = -1; render(); setStatus(""); };

  // Actions requested from the right-click menu (opened in a tab).
  const action = params.get("action");
  if (action === "page" || action === "selection") {
    run(action === "page" ? "Reading page…" : "Reading selection…", () => convertTab(Number(params.get("tabId")), action));
  } else if (action === "link") {
    const url = params.get("url");
    run(`Converting ${url}…`, async () => addResult(finalize(await convertUrl(url, settings, setStatus))));
  }
}

init();
