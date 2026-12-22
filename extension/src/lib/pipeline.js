// Decides whether a file/URL is converted locally or by the server (the "hybrid" logic).
import { canConvertLocally, convertLocally, extOf } from "./local.js";
import { serverConvertFile, serverConvertUrl } from "./backend.js";
import { htmlStringToMarkdown } from "./html.js";

const WAKE_MSG = "Waiting for server… (Render's free tier sleeps when idle, the first request can take up to a minute)";
const YOUTUBE = /^https?:\/\/(www\.|m\.)?(youtube\.com\/watch|youtu\.be\/)/i;

const hasServer = (s) => s.mode !== "local" && !!s.backendUrl.trim();

function needServerError(what, settings) {
  if (settings.mode === "local") return new Error(`${what} needs the server: switch Mode to "Auto" in settings.`);
  return new Error(`${what} needs the server: set a Backend URL in settings.`);
}

export async function convertFile(blob, name, settings, onStatus) {
  const ext = extOf(name);
  const label = ext ? `.${ext} file` : "This file";

  if (settings.mode !== "server" && canConvertLocally(name, blob.type)) {
    try {
      const r = await convertLocally(blob, name);
      return { name, source: name, ...r, engine: "local", originalBytes: blob.size };
    } catch (e) {
      if (!hasServer(settings)) throw e;
      onStatus(`Local conversion failed (${e.message}). Trying server…`);
    }
  }
  if (!hasServer(settings)) throw needServerError(label, settings);

  onStatus(`Uploading ${name} to server…`);
  const r = await serverConvertFile(settings, blob, name, () => onStatus(WAKE_MSG));
  return { ...r, engine: "server", originalBytes: blob.size };
}

function filenameFrom(res, url) {
  const cd = res.headers.get("content-disposition") || "";
  const m = cd.match(/filename\*=UTF-8''([^;]+)|filename="?([^";]+)"?/i);
  if (m) return decodeURIComponent(m[1] || m[2]);
  let name = "download";
  try {
    name = decodeURIComponent(new URL(url).pathname.split("/").filter(Boolean).pop() || "download");
  } catch { /* keep default */ }
  if (!extOf(name)) {
    const ct = (res.headers.get("content-type") || "").split(";")[0].trim();
    const map = {
      "application/pdf": "pdf",
      "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
      "application/vnd.openxmlformats-officedocument.presentationml.presentation": "pptx",
      "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "xlsx",
      "application/vnd.ms-excel": "xls",
      "application/epub+zip": "epub",
      "application/zip": "zip",
      "application/json": "json",
      "text/csv": "csv",
      "text/plain": "txt",
      "image/jpeg": "jpg",
      "image/png": "png",
      "audio/mpeg": "mp3",
      "audio/wav": "wav",
    };
    if (map[ct]) name += `.${map[ct]}`;
  }
  return name;
}

export async function convertUrl(url, settings, onStatus) {
  // YouTube transcripts and "always server" mode go straight to the backend.
  if (hasServer(settings) && (YOUTUBE.test(url) || settings.mode === "server")) {
    onStatus("Converting on server…");
    const r = await serverConvertUrl(settings, url, () => onStatus(WAKE_MSG));
    return { ...r, engine: "server" };
  }

  let res;
  try {
    onStatus("Downloading…");
    res = await fetch(url, { credentials: "include" });
    if (!res.ok) throw new Error(`Download failed: HTTP ${res.status}`);
  } catch (e) {
    if (!hasServer(settings)) throw e;
    onStatus(`${e.message}. Trying server…`);
    const r = await serverConvertUrl(settings, url, () => onStatus(WAKE_MSG));
    return { ...r, engine: "server" };
  }

  const ct = res.headers.get("content-type") || "";
  if (ct.includes("text/html") || ct.includes("application/xhtml")) {
    const r = htmlStringToMarkdown(await res.text(), res.url || url);
    return { ...r, name: r.title || url, engine: "local" };
  }
  const name = filenameFrom(res, res.url || url);
  return convertFile(await res.blob(), name, settings, onStatus);
}
