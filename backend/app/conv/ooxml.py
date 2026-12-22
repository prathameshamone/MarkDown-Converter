"""Office Open XML helpers (DOCX / XLSX): headings, charts, diagrams, embedded objects.

Mirrors extension/src/lib/ooxml.js.
"""

from __future__ import annotations

import io
import posixpath
import re
import zipfile

from lxml import etree

from .headings import infer_headings
from .markdown import cell_text, escape_heading, escape_inline, placeholder, render_table

NS = {
    "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "c": "http://schemas.openxmlformats.org/drawingml/2006/chart",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "rel": "http://schemas.openxmlformats.org/package/2006/relationships",
    "xdr": "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing",
    "dgm": "http://schemas.openxmlformats.org/drawingml/2006/diagram",
    "s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
    "v": "urn:schemas-microsoft-com:vml",
}
_PARSER = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False, recover=True)


def _q(tag: str) -> str:
    p, name = tag.split(":")
    return f"{{{NS[p]}}}{name}"


def _parse(data: bytes):
    return etree.fromstring(data, _PARSER)


def _read(z: zipfile.ZipFile, path: str) -> bytes | None:
    try:
        return z.read(path)
    except KeyError:
        return None


def _rels(z: zipfile.ZipFile, part: str) -> dict[str, str]:
    d, name = posixpath.split(part)
    data = _read(z, posixpath.join(d, "_rels", name + ".rels"))
    out: dict[str, str] = {}
    if not data:
        return out
    for r in _parse(data).iter(_q("rel:Relationship")):
        if r.get("TargetMode") == "External":
            continue
        target = r.get("Target", "")
        out[r.get("Id", "")] = target.lstrip("/") if target.startswith("/") else posixpath.normpath(posixpath.join(d, target))
    return out


def _attr(el, name: str) -> str:
    return el.get(_q(name), "") if el is not None else ""


def _text_of(el) -> str:
    return "".join(t.text or "" for t in el.iter(_q("a:t"))).strip() if el is not None else ""


# ------------------------------------------------------------------ charts

def _points(el) -> list[str]:
    pts: dict[int, str] = {}
    for pt in el.iter(_q("c:pt")):
        v = pt.find(_q("c:v"))
        pts[int(pt.get("idx", "0"))] = v.text or "" if v is not None else ""
    return [pts.get(i, "") for i in range(max(pts) + 1)] if pts else []


def chart_to_markdown(chart_xml: bytes) -> str:
    """Chart title + cached data as a Markdown table (values exactly as stored)."""
    root = _parse(chart_xml)
    title_el = next(root.iter(_q("c:title")), None)
    title = _text_of(title_el)
    series = []
    for ser in root.iter(_q("c:ser")):
        tx = ser.find(_q("c:tx"))
        name = (" ".join(_points(tx)) or _text_of(tx)) if tx is not None else ""
        cat = ser.find(_q("c:cat"))
        if cat is None:
            cat = ser.find(_q("c:xVal"))
        val = ser.find(_q("c:val"))
        if val is None:
            val = ser.find(_q("c:yVal"))
        series.append({"name": name, "cats": _points(cat) if cat is not None else [], "vals": _points(val) if val is not None else []})
    n = max((max(len(s["cats"]), len(s["vals"])) for s in series), default=0)
    if not series or not n:
        return placeholder("Chart", title)
    cats = next((s["cats"] for s in series if s["cats"]), [])
    grid = [["Category", *[escape_inline(s["name"] or f"Series {i + 1}") for i, s in enumerate(series)]]]
    for i in range(n):
        grid.append(
            [cell_text(escape_inline(cats[i] if i < len(cats) else str(i + 1)))]
            + [cell_text(escape_inline(s["vals"][i] if i < len(s["vals"]) else "")) for s in series]
        )
    return f"**Chart{': ' + escape_heading(title) if title else ''}**\n\n{render_table(grid)}"


# ------------------------------------------------------------------ DOCX

def _on_off(el) -> bool | None:
    if el is None:
        return None
    return not re.match(r"^(0|false|off|none)$", _attr(el, "w:val"), re.I)


def _read_styles(data: bytes | None):
    styles: dict[str, dict] = {}
    defaults = {"size": None, "bold": False}
    default_para = None
    if not data:
        return styles, defaults, default_para
    root = _parse(data)
    rpr_default = root.find(f".//{_q('w:rPrDefault')}/{_q('w:rPr')}")
    if rpr_default is not None:
        sz = rpr_default.find(_q("w:sz"))
        if sz is not None and _attr(sz, "w:val").isdigit():
            defaults["size"] = int(_attr(sz, "w:val")) / 2
        defaults["bold"] = bool(_on_off(rpr_default.find(_q("w:b"))))
    for st in root.iter(_q("w:style")):
        sid = _attr(st, "w:styleId")
        ppr = st.find(_q("w:pPr"))
        rpr = st.find(_q("w:rPr"))
        outline = ppr.find(_q("w:outlineLvl")) if ppr is not None else None
        sz = rpr.find(_q("w:sz")) if rpr is not None else None
        name_el = st.find(_q("w:name"))
        based = st.find(_q("w:basedOn"))
        styles[sid] = {
            "id": sid,
            "type": _attr(st, "w:type"),
            "name": _attr(name_el, "w:val"),
            "basedOn": _attr(based, "w:val") or None,
            "outline": int(_attr(outline, "w:val")) if outline is not None and _attr(outline, "w:val").isdigit() else None,
            "numbered": ppr is not None and ppr.find(_q("w:numPr")) is not None,
            "size": int(_attr(sz, "w:val")) / 2 if sz is not None and _attr(sz, "w:val").isdigit() else None,
            "bold": _on_off(rpr.find(_q("w:b"))) if rpr is not None else None,
        }
        if _attr(st, "w:type") == "paragraph" and _attr(st, "w:default") in ("1", "true"):
            default_para = sid
    return styles, defaults, default_para


def _chain(styles: dict, sid: str | None) -> list[dict]:
    out, seen = [], set()
    while sid and sid in styles and sid not in seen:
        seen.add(sid)
        out.append(styles[sid])
        sid = styles[sid]["basedOn"]
    return out


def _from_chain(chain: list[dict], key: str):
    for s in chain:
        if s.get(key) is not None:
            return s[key]
    return None


def _heading_level(chain: list[dict]) -> int:
    if not chain:
        return 0
    name = chain[0]["name"] or ""
    m = re.match(r"^heading\s*([1-9])$", name, re.I)
    if m:
        return int(m.group(1))
    if re.match(r"^title$", name, re.I):
        return 1
    outline = _from_chain(chain, "outline")
    return outline + 1 if outline is not None and outline < 9 else 0


def prepare_docx(data: bytes) -> tuple[bytes, list[str], dict[str, str]]:
    """Returns (modified docx, extra mammoth style-map lines, {token: markdown})."""
    zin = zipfile.ZipFile(io.BytesIO(data))
    doc_xml = _read(zin, "word/document.xml")
    if not doc_xml:
        return data, [], {}
    styles, defaults, default_para = _read_styles(_read(zin, "word/styles.xml"))
    root = _parse(doc_xml)
    rels = _rels(zin, "word/document.xml")
    style_map: list[str] = []
    tokens: dict[str, str] = {}

    for st in styles.values():
        if st["type"] != "paragraph" or not st["name"] or "'" in st["name"]:
            continue
        level = _heading_level(_chain(styles, st["id"]))
        if level and not re.match(r"^heading\s*[1-9]$", st["name"], re.I):
            style_map.append(f"p[style-name='{st['name']}'] => h{level}:fresh")

    body = root.find(_q("w:body"))
    paras = list(body.iter(_q("w:p"))) if body is not None else []
    styled = has_title = False
    blocks = []
    for p in paras:
        ppr = p.find(_q("w:pPr"))
        pstyle = ppr.find(_q("w:pStyle")) if ppr is not None else None
        chain = _chain(styles, _attr(pstyle, "w:val") or default_para)
        level = _heading_level(chain)
        if level:
            if re.match(r"^title$", chain[0]["name"] or "", re.I):
                has_title = True
            else:
                styled = True
        kind = "p"
        for anc in p.iterancestors():
            if anc is body:
                break
            if anc.tag == _q("w:tc"):
                kind = "cell"
            elif anc.tag == _q("w:txbxContent"):
                kind = "other"
        if kind == "p" and ((ppr is not None and ppr.find(_q("w:numPr")) is not None) or _from_chain(chain, "numbered")):
            kind = "li"
        if level:
            kind = "heading"
        text, sizes, all_bold = "", {}, True
        for r in p.iter(_q("w:r")):
            owner = next((a for a in r.iterancestors() if a.tag == _q("w:p")), None)
            if owner is not p:
                continue
            t = "".join(x.text or "" for x in r.iter(_q("w:t")))
            if not t:
                continue
            text += t
            if not t.strip():
                continue
            rpr = r.find(_q("w:rPr"))
            rstyle = rpr.find(_q("w:rStyle")) if rpr is not None else None
            rchain = _chain(styles, _attr(rstyle, "w:val"))
            sz = rpr.find(_q("w:sz")) if rpr is not None else None
            size = int(_attr(sz, "w:val")) / 2 if sz is not None and _attr(sz, "w:val").isdigit() else None
            for v in (_from_chain(rchain, "size"), _from_chain(chain, "size"), defaults["size"]):
                if size is None:
                    size = v
            b = _on_off(rpr.find(_q("w:b"))) if rpr is not None else None
            for v in (_from_chain(rchain, "bold"), _from_chain(chain, "bold"), defaults["bold"]):
                if b is None:
                    b = v
            if not b:
                all_bold = False
            if size:
                sizes[size] = sizes.get(size, 0) + len(t)
        size = max(sizes, key=lambda s: sizes[s]) if sizes else None
        blocks.append({"p": p, "text": text, "size": size, "bold": all_bold and bool(text.strip()), "kind": kind})

    if not styled:
        levels = infer_headings(blocks)
        shift = 1 if has_title else 0
        for b, lvl in zip(blocks, levels):
            if not lvl:
                continue
            level = min(6, lvl + shift)
            _set_pstyle(b["p"], f"MdxHeading{level}")
            line = f"p.MdxHeading{level} => h{level}:fresh"
            if line not in style_map:
                style_map.append(line)

    n = 0
    if body is not None:
        for drawing in list(body.iter(_q("w:drawing"))):
            gd = next(drawing.iter(_q("a:graphicData")), None)
            uri = gd.get("uri", "") if gd is not None else ""
            md = None
            if uri.endswith("/chart"):
                ch = next(gd.iter(_q("c:chart")), None)
                target = rels.get(_attr(ch, "r:id"))
                xml = _read(zin, target) if target else None
                md = chart_to_markdown(xml) if xml else placeholder("Chart", "")
            elif uri.endswith("/diagram"):
                rel_ids = next(gd.iter(_q("dgm:relIds")), None)
                target = rels.get(_attr(rel_ids, "r:dm"))
                xml = _read(zin, target) if target else None
                texts = [(t.text or "").strip() for t in _parse(xml).iter(_q("a:t"))] if xml else []
                md = placeholder("Diagram", "; ".join(t for t in texts if t))
            if md is not None:
                n += 1
                _replace_with_token(drawing, f"MDXTOKEN{n}X", md, tokens)
        for obj in list(body.iter(_q("w:object"))):
            if next(obj.iter(_q("v:imagedata")), None) is not None:
                continue  # mammoth shows its preview image
            n += 1
            _replace_with_token(obj, f"MDXTOKEN{n}X", placeholder("Embedded object", ""), tokens)

    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            payload = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True) if item.filename == "word/document.xml" else zin.read(item.filename)
            zout.writestr(item, payload)
    return out.getvalue(), style_map, tokens


def _set_pstyle(p, style_id: str) -> None:
    ppr = p.find(_q("w:pPr"))
    if ppr is None:
        ppr = etree.Element(_q("w:pPr"))
        p.insert(0, ppr)
    pstyle = ppr.find(_q("w:pStyle"))
    if pstyle is None:
        pstyle = etree.Element(_q("w:pStyle"))
        ppr.insert(0, pstyle)
    pstyle.set(_q("w:val"), style_id)


def _replace_with_token(el, token: str, markdown: str, tokens: dict[str, str]) -> None:
    t = etree.Element(_q("w:t"))
    t.text = token
    t.tail = el.tail
    el.getparent().replace(el, t)
    tokens[token] = markdown


def apply_tokens(markdown: str, tokens: dict[str, str]) -> str:
    for token, md in tokens.items():
        markdown = markdown.replace(token, f"\n\n{md}\n\n")
    return markdown


# ------------------------------------------------------------------ XLSX drawings

def xlsx_drawings(data: bytes) -> dict[str, list[str]]:
    """Sheet name -> placeholders for its charts and pictures."""
    out: dict[str, list[str]] = {}
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        return out
    wb = _read(z, "xl/workbook.xml")
    if not wb:
        return out
    wb_rels = _rels(z, "xl/workbook.xml")
    for sheet in _parse(wb).iter(_q("s:sheet")):
        sheet_path = wb_rels.get(_attr(sheet, "r:id"))
        sheet_xml = _read(z, sheet_path) if sheet_path else None
        if not sheet_xml:
            continue
        sheet_rels = _rels(z, sheet_path)
        items: list[str] = []
        for d in _parse(sheet_xml).iter(_q("s:drawing")):
            dpath = sheet_rels.get(_attr(d, "r:id"))
            dxml = _read(z, dpath) if dpath else None
            if not dxml:
                continue
            drels = _rels(z, dpath)
            droot = _parse(dxml)
            for anchor in droot:
                if not isinstance(anchor.tag, str) or not anchor.tag.endswith("Anchor"):
                    continue
                chart = next(anchor.iter(_q("c:chart")), None)
                if chart is not None:
                    cpath = drels.get(_attr(chart, "r:id"))
                    cxml = _read(z, cpath) if cpath else None
                    title = _text_of(next(_parse(cxml).iter(_q("c:title")), None)) if cxml else ""
                    items.append(placeholder("Chart", title))
                    continue
                pic = next(anchor.iter(_q("xdr:pic")), None)
                if pic is not None:
                    nv = next(pic.iter(_q("xdr:cNvPr")), None)
                    items.append(placeholder("Image", (nv.get("descr") or nv.get("title") or "") if nv is not None else ""))
        if items:
            out[sheet.get("name", "")] = items
    return out
