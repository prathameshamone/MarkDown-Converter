# MarkItDown: any file to Markdown

This project turns web pages and files into clean Markdown, so AI agents spend fewer tokens reading them.

It has two parts:

- **`extension/`** is a Chrome/Edge extension (Manifest V3). It converts web pages, selected text, links and dropped files. PDF, DOCX, XLSX/XLS/ODS, CSV/TSV, HTML, text and code files are converted **in the browser**. Everything else is sent to the server.
- **`backend/`** is a FastAPI service built on Microsoft's [MarkItDown](https://github.com/microsoft/markitdown). It converts PPTX, EPUB, Outlook `.msg`, ZIP, images (EXIF metadata), YouTube transcripts and the rest. It is deployed on Render.

## Extension

```bash
cd extension
npm install
npm run build        # or: npm run watch
```

Then open `chrome://extensions` (or `edge://extensions`), turn on **Developer mode**, click **Load unpacked**, and choose `extension/dist`.

**Ways to use it:**
- Click the toolbar icon, then **Convert this page** or **Selection**, or drop files onto the popup.
- Right-click a page, a selection, a link or an image, then choose **Convert … to Markdown**.
- The popup shows the token count. For web pages it also shows how much was saved compared with the raw HTML.

**Settings (⚙):**
- Backend URL
- API key
- Mode: Auto (local first, server for the rest), Local only, or Server only

To convert local `file://` pages, turn on **Allow access to file URLs** in the extension's details.

## Backend: run locally

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

In the extension settings, set the Backend URL to `http://localhost:8000`.

| Endpoint | Body | Returns |
|---|---|---|
| `GET /health` | none | status |
| `POST /convert?strip_images=&strip_links=` | multipart `file` | `{markdown, title, source, chars, seconds}` |
| `POST /convert/url` | `{"url": "...", "strip_images": false, "strip_links": false}` | same as above |

If `API_KEY` is set, send it in an `X-API-Key` header. Requests to private or loopback addresses are refused.

## Deploy on Render (free)

1. Push this repo to GitHub.
2. In Render, choose **New → Blueprint** and pick the repo. `render.yaml` sets up the `markitdown-api` web service on the free plan.
3. Render generates a random `API_KEY`. Copy it from the service's **Environment** tab.
4. In the extension settings, enter the Backend URL `https://<your-service>.onrender.com` and the API key, then click **Test connection**.

Free instances go to sleep after 15 minutes without requests. The first request after that can take up to about a minute; the extension shows a "waiting for server" message while it waits.
