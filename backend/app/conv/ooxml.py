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
from .markdown import cell_text, escape_heading, escape_inline, num_token, placeholder, render_table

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
    defaults = {"size": 10.0, "bold": False}  # OOXML: no w:sz anywhere means 10pt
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
            "numId": _num_pr(ppr)[0],
            "ilvl": _num_pr(ppr)[1],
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


def _run_text(r) -> str:
    """Visible text of a run: tabs and line breaks count as spaces ("2<tab>Methods" -> "2 Methods")."""
    out = []
    for c in r:
        tag = c.tag
        if tag == _q("w:t"):
            out.append(c.text or "")
        elif tag in (_q("w:tab"), _q("w:br"), _q("w:cr")):
            out.append(" ")
        elif tag == _q("w:noBreakHyphen"):
            out.append("-")
    return "".join(out)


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
    numberer = _Numberer(_read_numbering(_read(zin, "word/numbering.xml")))
    blocks = []
    for p in paras:
        ppr = p.find(_q("w:pPr"))
        pstyle = ppr.find(_q("w:pStyle")) if ppr is not None else None
        chain = _chain(styles, _attr(pstyle, "w:val") or default_para)
        level = _heading_level(chain)
        kind = "p"
        for anc in p.iterancestors():
            if anc is body:
                break
            if anc.tag == _q("w:tc"):
                kind = "cell"
            elif anc.tag == _q("w:txbxContent"):
                kind = "other"
        np_ = _numbering_of(ppr, chain)
        num = numberer(*np_) if np_ else None  # every paragraph advances its list
        if kind == "p" and num:
            kind = "li"
        if level:
            kind = "heading"
        text, sizes, all_bold = "", {}, True
        for r in p.iter(_q("w:r")):
            owner = next((a for a in r.iterancestors() if a.tag == _q("w:p")), None)
            if owner is not p:
                continue
            t = _run_text(r)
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
            if not b and re.search(r"[^\W\d_]", t):  # only runs with letters decide boldness
                all_bold = False
            if size:
                sizes[size] = sizes.get(size, 0) + len(t)
        size = max(sizes, key=lambda s: sizes[s]) if sizes else None
        has_letter = bool(re.search(r"[^\W\d_]", text))
        label = num["label"] if num else ""
        blocks.append({
            "p": p, "text": f"{label} {text}" if label and text.strip() else text, "size": size,
            "bold": all_bold and has_letter, "kind": kind, "level": level, "num": num,
        })

    # A numbered paragraph with no item of its own list (same level) right before or after it is
    # judged like an ordinary paragraph: Word-numbered headings ("1. Aim") look like this.
    def list_key(b):
        n_ = b.get("num") if b else None
        return f"{n_['abs']}|{n_['ilvl']}" if n_ and not n_["bullet"] else None

    filled = [b for b in blocks if b["text"].strip()]
    for k, b in enumerate(filled):
        if b["kind"] != "li" or not list_key(b):
            continue
        prev = filled[k - 1] if k > 0 else None
        nxt = filled[k + 1] if k + 1 < len(filled) else None
        if list_key(prev) != list_key(b) and list_key(nxt) != list_key(b):
            b["kind"] = "p"

    # Styled headings keep their level and anchor the levels of inferred ones.
    levels = infer_headings(blocks)
    for b, level in zip(blocks, levels):
        if not level or b["kind"] == "heading":
            continue
        _set_pstyle(b["p"], f"MdxHeading{level}")
        ppr = b["p"].find(_q("w:pPr"))
        np_el = ppr.find(_q("w:numPr")) if ppr is not None else None
        if np_el is not None:
            ppr.remove(np_el)  # now a heading, not a list item
        line = f"p.MdxHeading{level} => h{level}:fresh"
        if line not in style_map:
            style_map.append(line)

    # Word's list numbers (mammoth drops them): headings keep theirs as text; list items carry a
    # token the list-item rule turns into the real marker, so interrupted lists continue.
    for b, level in zip(blocks, levels):
        if b["num"] and b["num"]["label"] and b["text"].strip():
            heading = level or b["kind"] == "heading"
            _prepend_run(b["p"], f"{b['num']['label']} " if heading else num_token(b["num"]["label"]))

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


# ------------------------------------------------------------------ DOCX list numbering
# Port of the numbering engine in ooxml.js (readNumbering / makeNumberer / numberingOf).


def _num_pr(ppr) -> tuple[str | None, int | None]:
    np_ = ppr.find(_q("w:numPr")) if ppr is not None else None
    if np_ is None:
        return None, None
    num_id = _attr(np_.find(_q("w:numId")), "w:val") or None
    il = np_.find(_q("w:ilvl"))
    return num_id, int(_attr(il, "w:val")) if il is not None and _attr(il, "w:val").isdigit() else None


def _parse_lvl(lvl) -> dict:
    def child(name):
        return lvl.find(_q(f"w:{name}"))

    def num(name, default):
        v = _attr(child(name), "w:val")
        return int(v) if v.lstrip("-").isdigit() else default

    return {
        "start": num("start", 0),
        "fmt": _attr(child("numFmt"), "w:val") or "decimal",
        "text": _attr(child("lvlText"), "w:val") if child("lvlText") is not None else "",
        "restart": num("lvlRestart", None) if child("lvlRestart") is not None else None,
        "legal": child("isLgl") is not None,
    }


def _read_numbering(data: bytes | None) -> tuple[dict, dict]:
    abstracts: dict[str, dict[int, dict]] = {}
    nums: dict[str, dict] = {}
    if not data:
        return abstracts, nums
    root = _parse(data)
    for a in root.iter(_q("w:abstractNum")):
        abstracts[_attr(a, "w:abstractNumId")] = {
            int(_attr(lv, "w:ilvl") or 0): _parse_lvl(lv) for lv in a.findall(_q("w:lvl"))
        }
    for n in root.iter(_q("w:num")):
        overrides, lvl_defs = {}, {}
        for o in n.findall(_q("w:lvlOverride")):
            k = int(_attr(o, "w:ilvl") or 0)
            so = o.find(_q("w:startOverride"))
            if so is not None and _attr(so, "w:val").lstrip("-").isdigit():
                overrides[k] = int(_attr(so, "w:val"))
            lv = o.find(_q("w:lvl"))
            if lv is not None:
                lvl_defs[k] = _parse_lvl(lv)
        nums[_attr(n, "w:numId")] = {"abs": _attr(n.find(_q("w:abstractNumId")), "w:val"), "overrides": overrides, "lvl_defs": lvl_defs}
    return abstracts, nums


_ROMAN = [(1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"), (90, "XC"), (50, "L"), (40, "XL"), (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")]


def _roman(n: int) -> str:
    out = ""
    for v, r in _ROMAN:
        while n >= v:
            out += r
            n -= v
    return out or str(n)


def _letters(n: int) -> str:
    return chr(97 + (n - 1) % 26) * ((n - 1) // 26 + 1) if n > 0 else str(n)


def _format_number(n: int, fmt: str) -> str:
    if fmt == "decimalZero":
        return f"0{n}" if 0 <= n < 10 else str(n)
    if fmt == "lowerLetter":
        return _letters(n)
    if fmt == "upperLetter":
        return _letters(n).upper()
    if fmt == "lowerRoman":
        return _roman(n).lower()
    if fmt == "upperRoman":
        return _roman(n)
    return str(n)


class _Numberer:
    """Word list numbering: counters per abstract list (interrupted lists continue), startOverride
    restarts, deeper levels restart when a higher level advances (w:lvlRestart honoured)."""

    def __init__(self, numbering: tuple[dict, dict]):
        self.abstracts, self.nums = numbering
        self.state: dict[str, dict] = {}
        self.seen: set[str] = set()

    def __call__(self, num_id: str, ilvl: int) -> dict | None:
        num = self.nums.get(num_id)
        levels = self.abstracts.get(num["abs"]) if num else None
        if not levels:
            return None

        def lvl_of(k):
            return num["lvl_defs"].get(k) or levels.get(k)

        d = lvl_of(ilvl)
        if not d:
            return None
        st = self.state.setdefault(num["abs"], {"counts": {}, "starts": {}})
        if num_id not in self.seen:
            self.seen.add(num_id)
            for k, v in num["overrides"].items():
                st["counts"].pop(k, None)
                st["starts"][k] = v

        def start_of(k):
            if k in st["starts"]:
                return st["starts"][k]
            lv = lvl_of(k)
            return lv["start"] if lv else 0

        counts = st["counts"]
        counts[ilvl] = start_of(ilvl) if ilvl not in counts else counts[ilvl] + 1
        for k in range(ilvl + 1, 9):
            lv = lvl_of(k)
            r = lv["restart"] if lv else None
            if r == 0:
                continue
            if r is None or ilvl <= r - 1:
                counts.pop(k, None)
        info = {"abs": num["abs"], "ilvl": ilvl, "bullet": d["fmt"] == "bullet", "label": ""}
        if info["bullet"] or d["fmt"] == "none":
            return info

        def sub(m):
            k = int(m.group(1)) - 1
            lv = lvl_of(k)
            fmt = "decimal" if d["legal"] else (lv["fmt"] if lv else "decimal")
            return _format_number(counts.get(k, start_of(k)), fmt)

        info["label"] = re.sub(r"%([1-9])", sub, d["text"]).strip()
        return info


def _numbering_of(ppr, chain: list[dict]) -> tuple[str, int] | None:
    num_id, ilvl = _num_pr(ppr)
    if not num_id:
        st = next((s for s in chain if s.get("numId")), None)
        if st:
            num_id = st["numId"]
            if ilvl is None:
                ilvl = st.get("ilvl")
    return (num_id, ilvl or 0) if num_id and num_id != "0" else None


def _prepend_run(p, text: str) -> None:
    r = etree.Element(_q("w:r"))
    t = etree.SubElement(r, _q("w:t"))
    t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    t.text = text
    ppr = p.find(_q("w:pPr"))
    p.insert(list(p).index(ppr) + 1 if ppr is not None else 0, r)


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
