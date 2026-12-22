// Client for the FastAPI + MarkItDown backend (see /backend).

const TIMEOUT_MS = 150_000; // Render free instances can take ~1 min to wake up
const SLOW_MS = 4_000;

function baseUrl(settings) {
  return settings.backendUrl.trim().replace(/\/+$/, "");
}

async function call(settings, path, init, onSlow) {
  const ctrl = new AbortController();
  const timeout = setTimeout(() => ctrl.abort(), TIMEOUT_MS);
  const slow = onSlow ? setTimeout(onSlow, SLOW_MS) : null;
  const headers = { ...(init.headers || {}) };
  if (settings.apiKey) headers["X-API-Key"] = settings.apiKey;
  try {
    const res = await fetch(baseUrl(settings) + path, { ...init, headers, signal: ctrl.signal });
    const body = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(body.detail ? `Server: ${body.detail}` : `Server error ${res.status}`);
    return body;
  } catch (e) {
    if (e.name === "AbortError") throw new Error("Server timed out");
    if (e instanceof TypeError) throw new Error(`Cannot reach server at ${baseUrl(settings)}`);
    throw e;
  } finally {
    clearTimeout(timeout);
    if (slow) clearTimeout(slow);
  }
}

const query = (opts) => `?strip_images=${!!opts.stripImages}&strip_links=${!!opts.stripLinks}`;

export async function serverConvertFile(settings, blob, name, onSlow) {
  const fd = new FormData();
  fd.append("file", blob, name);
  const r = await call(settings, `/convert${query(settings)}`, { method: "POST", body: fd }, onSlow);
  return { name, title: r.title, markdown: r.markdown, source: name };
}

export async function serverConvertUrl(settings, url, onSlow) {
  const r = await call(
    settings,
    "/convert/url",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url, strip_images: settings.stripImages, strip_links: settings.stripLinks }),
    },
    onSlow,
  );
  return { name: r.title || url, title: r.title, markdown: r.markdown, source: url, isPage: true };
}

export async function serverHealth(settings, onSlow) {
  return call(settings, "/health", { method: "GET" }, onSlow);
}
