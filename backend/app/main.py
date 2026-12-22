"""MarkItDown backend: converts uploaded files or URLs to Markdown.

Endpoints
---------
GET  /health        -> liveness check (also used to wake the Render free instance)
POST /convert       -> multipart upload (field "file"), returns Markdown
POST /convert/url   -> JSON {"url": "..."}, returns Markdown for a web page / YouTube / file URL
"""

from __future__ import annotations

import ipaddress
import os
import socket
import tempfile
import time
from pathlib import Path
from urllib.parse import urlparse

from fastapi import Depends, FastAPI, File, Header, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
from markitdown import MarkItDown
from pydantic import BaseModel

from .cleanup import clean_markdown

MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "25"))
MAX_UPLOAD_BYTES = MAX_UPLOAD_MB * 1024 * 1024
API_KEY = os.getenv("API_KEY", "").strip()  # empty = no auth required
CHUNK = 1024 * 1024

app = FastAPI(title="MarkItDown API", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    # Browser extensions and local development. Extensions with host permissions
    # bypass CORS anyway, this is for the website / other browser clients.
    allow_origin_regex=r"^(chrome-extension|moz-extension)://.*$|^https?://(localhost|127\.0\.0\.1)(:\d+)?$",
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)

# One shared converter; plugins disabled (they could run arbitrary code).
_md = MarkItDown(enable_plugins=False)


def require_api_key(x_api_key: str | None = Header(default=None)) -> None:
    if API_KEY and x_api_key != API_KEY:
        raise HTTPException(status_code=401, detail="Invalid or missing API key")


class ConvertOptions(BaseModel):
    strip_images: bool = False
    strip_links: bool = False


class UrlRequest(ConvertOptions):
    url: str


class ConvertResponse(BaseModel):
    markdown: str
    title: str | None = None
    source: str
    chars: int
    seconds: float


def _result_text(result) -> str:
    # markitdown >= 0.1 uses .markdown; older versions used .text_content
    return getattr(result, "markdown", None) or getattr(result, "text_content", "") or ""


def _is_public_host(hostname: str) -> bool:
    """Block requests to private / loopback / link-local addresses (SSRF guard)."""
    try:
        infos = socket.getaddrinfo(hostname, None)
    except socket.gaierror:
        return False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global:
            return False
    return True


@app.get("/", include_in_schema=False)
def root() -> RedirectResponse:
    return RedirectResponse("/docs")


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "max_upload_mb": MAX_UPLOAD_MB, "auth": bool(API_KEY)}


@app.post("/convert", response_model=ConvertResponse, dependencies=[Depends(require_api_key)])
def convert_file(
    file: UploadFile = File(...),
    strip_images: bool = False,
    strip_links: bool = False,
) -> ConvertResponse:
    started = time.perf_counter()
    filename = Path(file.filename or "upload").name
    suffix = Path(filename).suffix.lower()

    tmp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
            tmp_path = tmp.name
            size = 0
            while chunk := file.file.read(CHUNK):
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    raise HTTPException(413, f"File too large (max {MAX_UPLOAD_MB} MB)")
                tmp.write(chunk)

        try:
            result = _md.convert(tmp_path)
        except Exception as exc:  # markitdown raises various converter errors
            raise HTTPException(422, f"Could not convert '{filename}': {exc}") from exc
    finally:
        if tmp_path and os.path.exists(tmp_path):
            os.remove(tmp_path)

    text = clean_markdown(_result_text(result), strip_images=strip_images, strip_links=strip_links)
    return ConvertResponse(
        markdown=text,
        title=getattr(result, "title", None),
        source=filename,
        chars=len(text),
        seconds=round(time.perf_counter() - started, 3),
    )


@app.post("/convert/url", response_model=ConvertResponse, dependencies=[Depends(require_api_key)])
def convert_url(req: UrlRequest) -> ConvertResponse:
    started = time.perf_counter()
    parsed = urlparse(req.url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise HTTPException(400, "Only http(s) URLs are supported")
    if not _is_public_host(parsed.hostname):
        raise HTTPException(400, "URL must point to a public host")

    try:
        result = _md.convert(req.url)
    except Exception as exc:
        raise HTTPException(422, f"Could not convert URL: {exc}") from exc

    text = clean_markdown(_result_text(result), strip_images=req.strip_images, strip_links=req.strip_links)
    return ConvertResponse(
        markdown=text,
        title=getattr(result, "title", None),
        source=req.url,
        chars=len(text),
        seconds=round(time.perf_counter() - started, 3),
    )
