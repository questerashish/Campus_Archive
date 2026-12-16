"""
In-site viewing for every document type in the Knowledge Archive (fully offline).

`build_preview(path, ext)` returns one of:
  {"kind": "pdf"}                       – the browser's PDF viewer shows the original file
  {"kind": "pdf", "converted": True}    – an office file converted to PDF by LibreOffice (if installed)
  {"kind": "html", "html": "...", "note": "..."}  – rendered here in Python

Renderers (no internet, no Office needed):
  * Word .docx  – headings, paragraphs, bold/italic, lists, tables and embedded pictures
  * PowerPoint .pptx – every slide drawn to scale: text boxes, pictures and tables in place
  * Excel .xlsx – each sheet as a table
  * Images (scans, handwritten pages) jpg/png/gif/bmp/webp/tif – shown as pages
  * Text / Markdown / CSV / RTF / ODT – readable text (CSV as a table)
  * Anything else – the text extracted at upload time
All text is HTML-escaped; only raster images are embedded (as data: URIs).
"""

from __future__ import annotations

import base64
import csv
import hashlib
import html
import io
import os
import posixpath
import re
import shutil
import subprocess
import zipfile
from collections import OrderedDict
from pathlib import Path
from threading import Lock
from typing import Any, Dict, Iterable, List, Optional, Tuple
from xml.etree import ElementTree as ET

IMAGE_DOC_EXTENSIONS = {"jpg", "jpeg", "png", "gif", "bmp", "webp", "tif", "tiff"}
OFFICE_EXTENSIONS = {"docx", "doc", "pptx", "ppt", "xlsx", "xls", "odt", "rtf"}

_SAFE_IMAGE_MIME = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "gif": "image/gif",
    "bmp": "image/bmp",
    "webp": "image/webp",
}
MAX_EMBED_BYTES = 12 * 1024 * 1024
MAX_SHEET_ROWS = 1500
MAX_SHEET_COLS = 60
MAX_TEXT_CHARS = 400_000

NS = {
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "rel": "http://schemas.openxmlformats.org/package/2006/relationships",
    "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
    "pic": "http://schemas.openxmlformats.org/drawingml/2006/picture",
}
R_EMBED = f"{{{NS['r']}}}embed"
R_ID = f"{{{NS['r']}}}id"

_esc = html.escape

# ------------------------------------------------------------------ cache

_CACHE: "OrderedDict[Tuple[str, float, int], Dict[str, Any]]" = OrderedDict()
_CACHE_LOCK = Lock()
_CACHE_MAX = 12


def _cache_key(path: str) -> Tuple[str, float, int]:
    st = os.stat(path)
    return (os.path.abspath(path), st.st_mtime, st.st_size)


def build_preview(path: str, ext: str, fallback_chunks: Optional[List[Dict[str, Any]]] = None,
                  convert_dir: Optional[Path] = None) -> Dict[str, Any]:
    ext = (ext or Path(path).suffix.lstrip(".")).lower()
    if ext == "pdf":
        return {"kind": "pdf"}
    key = _cache_key(path)
    with _CACHE_LOCK:
        if key in _CACHE:
            _CACHE.move_to_end(key)
            return _CACHE[key]
    result = _build_uncached(path, ext, fallback_chunks or [], convert_dir)
    with _CACHE_LOCK:
        _CACHE[key] = result
        while len(_CACHE) > _CACHE_MAX:
            _CACHE.popitem(last=False)
    return result


def _build_uncached(path: str, ext: str, chunks: List[Dict[str, Any]], convert_dir: Optional[Path]) -> Dict[str, Any]:
    # Exact layout when LibreOffice is installed: convert office files to PDF once and show that.
    if ext in OFFICE_EXTENSIONS and convert_dir is not None:
        pdf = convert_with_libreoffice(path, convert_dir)
        if pdf:
            return {"kind": "pdf", "converted": True, "pdfPath": str(pdf)}
    try:
        if ext == "docx":
            return {"kind": "html", "html": render_docx(path)}
        if ext == "pptx":
            return {"kind": "html", "html": render_pptx(path)}
        if ext == "xlsx":
            return {"kind": "html", "html": render_xlsx(path)}
        if ext in IMAGE_DOC_EXTENSIONS:
            return {"kind": "html", "html": render_image(path, ext)}
        if ext == "csv":
            return {"kind": "html", "html": render_csv(path)}
        if ext in ("txt", "md"):
            return {"kind": "html", "html": render_text(_read_text(path))}
        if ext == "odt":
            return {"kind": "html", "html": render_odt(path)}
        if ext == "rtf":
            return {"kind": "html", "html": render_text(_rtf_to_text(_read_text(path)))}
    except Exception as exc:  # fall back to the extracted text rather than failing
        return _chunks_preview(chunks, f"This file could not be drawn exactly ({exc.__class__.__name__}); showing its text instead.")
    return _chunks_preview(
        chunks,
        f".{ext} files can't be drawn in the browser without LibreOffice; showing the text extracted from it. "
        "Use Open / Download for the original.",
    )


def _chunks_preview(chunks: List[Dict[str, Any]], note: str) -> Dict[str, Any]:
    parts = []
    for c in chunks:
        label = _esc(str(c.get("locationLabel") or ""))
        body = _esc(str(c.get("content") or "")).replace("\n", "<br>")
        parts.append(f'<section class="dp-chunk"><div class="dp-chunk-label">{label}</div><p>{body}</p></section>')
    return {"kind": "html", "html": f'<div class="dp-doc">{"".join(parts) or "<p>No text could be extracted from this file.</p>"}</div>', "note": note}


# ------------------------------------------------------------------ LibreOffice (optional)

def find_libreoffice() -> Optional[str]:
    for cand in ("soffice", "soffice.exe", "libreoffice"):
        found = shutil.which(cand)
        if found:
            return found
    for base in (os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")):
        p = Path(base) / "LibreOffice" / "program" / "soffice.exe"
        if p.is_file():
            return str(p)
    return None


def convert_with_libreoffice(path: str, out_dir: Path) -> Optional[Path]:
    exe = find_libreoffice()
    if not exe:
        return None
    out_dir.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(f"{os.path.abspath(path)}|{os.path.getmtime(path)}|{os.path.getsize(path)}".encode()).hexdigest()[:16]
    target = out_dir / f"{digest}.pdf"
    if target.is_file():
        return target
    work = out_dir / f"tmp-{digest}"
    work.mkdir(parents=True, exist_ok=True)
    try:
        subprocess.run(
            [exe, "--headless", "--norestore", "--convert-to", "pdf", "--outdir", str(work), path],
            capture_output=True,
            timeout=180,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),  # never flash a console window
        )
        produced = next(work.glob("*.pdf"), None)
        if produced:
            produced.replace(target)
            return target
    except Exception:
        return None
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return None


# ------------------------------------------------------------------ helpers

def _data_uri(blob: bytes, ext_or_mime: str) -> Optional[str]:
    if not blob or len(blob) > MAX_EMBED_BYTES:
        return None
    key = ext_or_mime.lower().split("/")[-1].replace("jpeg", "jpg")
    mime = _SAFE_IMAGE_MIME.get(key) or (_SAFE_IMAGE_MIME.get("jpg") if key in ("jpg", "pjpeg") else None)
    if not mime:
        blob, mime = _convert_to_png(blob)
        if not blob:
            return None
    return f"data:{mime};base64,{base64.b64encode(blob).decode('ascii')}"


def _convert_to_png(blob: bytes) -> Tuple[Optional[bytes], str]:
    """TIFF / EMF / WMF and other formats the browser can't show → PNG via Pillow (when it can read them)."""
    try:
        from PIL import Image

        with Image.open(io.BytesIO(blob)) as im:
            im.load()
            out = io.BytesIO()
            (im.convert("RGBA") if im.mode in ("P", "LA") else im.convert("RGB") if im.mode not in ("RGB", "RGBA") else im).save(out, "PNG")
            return out.getvalue(), "image/png"
    except Exception:
        return None, ""


def _read_text(path: str) -> str:
    raw = Path(path).read_bytes()[: MAX_TEXT_CHARS * 2]
    for enc in ("utf-8-sig", "utf-16", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def render_text(text: str) -> str:
    return f'<div class="dp-doc"><pre class="dp-pre">{_esc(text[:MAX_TEXT_CHARS])}</pre></div>'


def _rtf_to_text(rtf: str) -> str:
    text = re.sub(r"\\par[d]?\b ?", "\n", rtf)
    text = re.sub(r"\{\\\*[^{}]*\}", "", text)
    text = re.sub(r"\\'([0-9a-fA-F]{2})", lambda m: bytes.fromhex(m.group(1)).decode("cp1252", "replace"), text)
    text = re.sub(r"\\[a-zA-Z]+-?\d* ?", "", text)
    text = text.replace("{", "").replace("}", "")
    return re.sub(r"\n{3,}", "\n\n", text).strip()


# ------------------------------------------------------------------ images (scans, handwritten pages)

def render_image(path: str, ext: str) -> str:
    from PIL import Image, ImageSequence

    pages: List[str] = []
    if ext in _SAFE_IMAGE_MIME:
        uri = _data_uri(Path(path).read_bytes(), ext)
        if uri:
            pages.append(uri)
    if not pages:
        with Image.open(path) as im:
            for i, frame in enumerate(ImageSequence.Iterator(im)):
                if i >= 60:
                    break
                fr = frame.convert("RGB")
                if max(fr.size) > 2400:
                    fr.thumbnail((2400, 2400))
                out = io.BytesIO()
                fr.save(out, "JPEG", quality=85)
                pages.append(f"data:image/jpeg;base64,{base64.b64encode(out.getvalue()).decode('ascii')}")
    imgs = "".join(
        f'<figure class="dp-page"><img src="{u}" alt="Page {i + 1}" loading="lazy" />'
        + (f"<figcaption>Page {i + 1} of {len(pages)}</figcaption>" if len(pages) > 1 else "")
        + "</figure>"
        for i, u in enumerate(pages)
    )
    return f'<div class="dp-pages">{imgs}</div>'


# ------------------------------------------------------------------ CSV / XLSX

def _table_html(rows: Iterable[Iterable[Any]], header: bool = True) -> str:
    out = ['<div class="dp-table-wrap"><table class="dp-table">']
    for i, row in enumerate(rows):
        tag = "th" if header and i == 0 else "td"
        cells = "".join(f"<{tag}>{_esc('' if v is None else str(v))}</{tag}>" for v in row)
        out.append(f"<tr>{cells}</tr>")
    out.append("</table></div>")
    return "".join(out)


def render_csv(path: str) -> str:
    text = _read_text(path)
    try:
        dialect = csv.Sniffer().sniff(text[:4000])
    except csv.Error:
        dialect = csv.excel
    rows = []
    for i, row in enumerate(csv.reader(io.StringIO(text), dialect)):
        if i >= MAX_SHEET_ROWS:
            break
        rows.append(row[:MAX_SHEET_COLS])
    return f'<div class="dp-doc">{_table_html(rows)}</div>'


def render_xlsx(path: str) -> str:
    from openpyxl import load_workbook

    wb = load_workbook(path, read_only=True, data_only=True)
    parts = []
    try:
        for ws in wb.worksheets:
            rows: List[List[Any]] = []
            for i, row in enumerate(ws.iter_rows(values_only=True)):
                if i >= MAX_SHEET_ROWS:
                    break
                rows.append(list(row[:MAX_SHEET_COLS]))
            while rows and all(v in (None, "") for v in rows[-1]):
                rows.pop()
            width = max((max((j + 1 for j, v in enumerate(r) if v not in (None, "")), default=0) for r in rows), default=0)
            rows = [r[:width] for r in rows]
            body = _table_html(rows) if rows else "<p><em>Empty sheet</em></p>"
            parts.append(f'<section class="dp-sheet"><h3 class="dp-sheet-title">{_esc(ws.title)}</h3>{body}</section>')
    finally:
        wb.close()
    return f'<div class="dp-doc">{"".join(parts)}</div>'


# ------------------------------------------------------------------ DOCX

def render_docx(path: str) -> str:
    import docx
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    d = docx.Document(path)
    out: List[str] = []
    list_open = False

    def run_html(run) -> str:
        pieces = []
        for blip in run._element.iter(f"{{{NS['a']}}}blip"):
            rid = blip.get(R_EMBED)
            part = d.part.related_parts.get(rid) if rid else None
            if part is not None:
                uri = _data_uri(part.blob, part.content_type)
                if uri:
                    pieces.append(f'<img class="dp-inline-img" src="{uri}" alt="" />')
        text = _esc(run.text or "").replace("\n", "<br>")
        if text:
            if run.bold:
                text = f"<strong>{text}</strong>"
            if run.italic:
                text = f"<em>{text}</em>"
            if run.underline:
                text = f"<u>{text}</u>"
            pieces.append(text)
        return "".join(pieces)

    def para_html(p) -> Tuple[str, bool]:
        inner = "".join(run_html(r) for r in p.runs)
        style = (p.style.name if p.style is not None else "") or ""
        align = {1: "center", 2: "right", 3: "justify"}.get(int(p.alignment) if p.alignment is not None else 0, "")
        css = f' style="text-align:{align}"' if align else ""
        m = re.match(r"Heading (\d)", style)
        if style == "Title":
            return f"<h1{css}>{inner}</h1>", False
        if m:
            lvl = min(6, int(m.group(1)) + 1)
            return f"<h{lvl}{css}>{inner}</h{lvl}>", False
        is_list = "List" in style or p._p.find(f".//{{{NS['w']}}}numPr") is not None
        if is_list:
            return f"<li{css}>{inner}</li>", True
        return (f"<p{css}>{inner}</p>" if inner.strip() else '<p class="dp-gap"></p>'), False

    def table_html(t) -> str:
        rows = []
        for row in t.rows:
            seen = set()
            cells = []
            for cell in row.cells:
                if id(cell._tc) in seen:
                    continue
                seen.add(id(cell._tc))
                cells.append("<td>" + "".join(para_html(p)[0] for p in cell.paragraphs) + "</td>")
            rows.append("<tr>" + "".join(cells) + "</tr>")
        return '<div class="dp-table-wrap"><table class="dp-table">' + "".join(rows) + "</table></div>"

    for child in d.element.body.iterchildren():
        tag = child.tag.split("}")[-1]
        if tag == "p":
            h, is_li = para_html(Paragraph(child, d))
            if is_li and not list_open:
                out.append("<ul>")
                list_open = True
            if not is_li and list_open:
                out.append("</ul>")
                list_open = False
            out.append(h)
        elif tag == "tbl":
            if list_open:
                out.append("</ul>")
                list_open = False
            out.append(table_html(Table(child, d)))
    if list_open:
        out.append("</ul>")
    return f'<div class="dp-doc dp-word">{"".join(out)}</div>'


# ------------------------------------------------------------------ ODT

def render_odt(path: str) -> str:
    with zipfile.ZipFile(path) as z:
        root = ET.fromstring(z.read("content.xml"))
    text_ns = "urn:oasis:names:tc:opendocument:xmlns:text:1.0"
    out = []
    for el in root.iter():
        tag = el.tag.split("}")[-1]
        if el.tag.startswith(f"{{{text_ns}}}") and tag in ("h", "p"):
            t = _esc("".join(el.itertext()))
            out.append(f"<h3>{t}</h3>" if tag == "h" else (f"<p>{t}</p>" if t.strip() else '<p class="dp-gap"></p>'))
    return f'<div class="dp-doc dp-word">{"".join(out)}</div>'


# ------------------------------------------------------------------ PPTX (slides drawn to scale)

def _rels(z: zipfile.ZipFile, part: str) -> Dict[str, str]:
    """rId → absolute part name for `part` (e.g. ppt/slides/slide1.xml)."""
    folder, name = posixpath.split(part)
    rel_path = posixpath.join(folder, "_rels", name + ".rels")
    if rel_path not in z.namelist():
        return {}
    out = {}
    for rel in ET.fromstring(z.read(rel_path)).findall("rel:Relationship", NS):
        if rel.get("TargetMode") == "External":
            continue
        out[rel.get("Id")] = posixpath.normpath(posixpath.join(folder, rel.get("Target", "")))
    return out


def _xfrm(el) -> Optional[Tuple[int, int, int, int]]:
    x = el.find("a:xfrm", NS) if el is not None else None
    if x is None:
        return None
    off, ext = x.find("a:off", NS), x.find("a:ext", NS)
    if off is None or ext is None:
        return None
    return int(off.get("x", 0)), int(off.get("y", 0)), int(ext.get("cx", 0)), int(ext.get("cy", 0))


def _ph_key(sp) -> Tuple[str, str]:
    ph = sp.find(".//p:nvPr/p:ph", NS)
    if ph is None:
        return ("", "")
    return (ph.get("type", "body"), ph.get("idx", ""))


def _placeholder_boxes(root) -> Dict[str, Tuple[int, int, int, int]]:
    boxes: Dict[str, Tuple[int, int, int, int]] = {}
    for sp in root.iter(f"{{{NS['p']}}}sp"):
        typ, idx = _ph_key(sp)
        if not typ:
            continue
        box = _xfrm(sp.find("p:spPr", NS))
        if box:
            if idx:
                boxes.setdefault(f"idx:{idx}", box)
            boxes.setdefault(f"type:{typ}", box)
    return boxes


def _bg_color(root) -> Optional[str]:
    clr = root.find("p:cSld/p:bg/p:bgPr/a:solidFill/a:srgbClr", NS)
    return f"#{clr.get('val')}" if clr is not None and re.fullmatch(r"[0-9A-Fa-f]{6}", clr.get("val", "")) else None


def render_pptx(path: str) -> str:
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        pres = ET.fromstring(z.read("ppt/presentation.xml"))
        sz = pres.find("p:sldSz", NS)
        cx = int(sz.get("cx", 12192000)) if sz is not None else 12192000
        cy = int(sz.get("cy", 6858000)) if sz is not None else 6858000
        pres_rels = _rels(z, "ppt/presentation.xml")
        slide_parts = [pres_rels.get(s.get(R_ID)) for s in pres.findall("p:sldIdLst/p:sldId", NS)]
        slide_parts = [s for s in slide_parts if s and s in names]
        if not slide_parts:
            slide_parts = sorted((n for n in names if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)), key=lambda n: int(re.findall(r"\d+", n)[-1]))

        width_pt = cx / 12700.0
        slides_html = []
        for num, part in enumerate(slide_parts, start=1):
            root = ET.fromstring(z.read(part))
            rels = _rels(z, part)
            layout_part = next((t for t in rels.values() if "slideLayouts/" in t), None)
            layout_root = ET.fromstring(z.read(layout_part)) if layout_part and layout_part in names else None
            master_root = None
            if layout_part:
                master_part = next((t for t in _rels(z, layout_part).values() if "slideMasters/" in t), None)
                if master_part and master_part in names:
                    master_root = ET.fromstring(z.read(master_part))
            inherited = {}
            for src in (master_root, layout_root):
                if src is not None:
                    inherited.update(_placeholder_boxes(src))
            bg = _bg_color(root) or (_bg_color(layout_root) if layout_root is not None else None) or (_bg_color(master_root) if master_root is not None else None) or "#ffffff"

            items: List[str] = []

            def pos_style(box: Tuple[float, float, float, float]) -> str:
                x, y, w, h = box
                return (f"left:{x / cx * 100:.3f}%;top:{y / cy * 100:.3f}%;"
                        f"width:{max(w, 1) / cx * 100:.3f}%;height:{max(h, 1) / cy * 100:.3f}%;")

            def map_box(box, tf):
                x, y, w, h = box
                ox, oy, sx, sy = tf
                return (ox + x * sx, oy + y * sy, w * sx, h * sy)

            def text_html(tx_body) -> str:
                paras = []
                for p in tx_body.findall("a:p", NS):
                    ppr = p.find("a:pPr", NS)
                    lvl = int(ppr.get("lvl", 0)) if ppr is not None else 0
                    algn = {"ctr": "center", "r": "right", "just": "justify"}.get(ppr.get("algn", "") if ppr is not None else "", "")
                    runs = []
                    for r in p:
                        rtag = r.tag.split("}")[-1]
                        if rtag == "br":
                            runs.append("<br>")
                            continue
                        if rtag not in ("r", "fld"):
                            continue
                        t = r.find("a:t", NS)
                        if t is None or not t.text:
                            continue
                        rpr = r.find("a:rPr", NS)
                        css = []
                        if rpr is not None:
                            if rpr.get("sz"):
                                css.append(f"font-size:{int(rpr.get('sz')) / 100.0 / width_pt * 100:.3f}cqw")
                            if rpr.get("b") == "1":
                                css.append("font-weight:700")
                            if rpr.get("i") == "1":
                                css.append("font-style:italic")
                            clr = rpr.find("a:solidFill/a:srgbClr", NS)
                            if clr is not None and re.fullmatch(r"[0-9A-Fa-f]{6}", clr.get("val", "")):
                                css.append(f"color:#{clr.get('val')}")
                        style = f' style="{";".join(css)}"' if css else ""
                        runs.append(f"<span{style}>{_esc(t.text)}</span>")
                    pcss = [f"padding-left:{lvl * 1.6:.1f}em"] if lvl else []
                    if algn:
                        pcss.append(f"text-align:{algn}")
                    st = f' style="{";".join(pcss)}"' if pcss else ""
                    paras.append(f"<p{st}>{''.join(runs) or '&nbsp;'}</p>")
                return "".join(paras)

            def walk(tree, tf):
                for el in tree:
                    tag = el.tag.split("}")[-1]
                    if tag == "sp":
                        box = _xfrm(el.find("p:spPr", NS))
                        if box is None:
                            typ, idx = _ph_key(el)
                            box = inherited.get(f"idx:{idx}") if idx else None
                            box = box or inherited.get(f"type:{typ}")
                        tx = el.find("p:txBody", NS)
                        if box is None or tx is None:
                            continue
                        body = text_html(tx)
                        if not re.search(r">[^<\s&][^<]*<", body):
                            continue
                        typ, _ = _ph_key(el)
                        cls = "dp-title" if typ in ("title", "ctrTitle") else "dp-text"
                        fill = el.find("p:spPr/a:solidFill/a:srgbClr", NS)
                        fill_css = f"background:#{fill.get('val')};" if fill is not None and re.fullmatch(r"[0-9A-Fa-f]{6}", fill.get("val", "")) else ""
                        items.append(f'<div class="dp-shape {cls}" style="{pos_style(map_box(box, tf))}{fill_css}">{body}</div>')
                    elif tag == "pic":
                        box = _xfrm(el.find("p:spPr", NS))
                        blip = el.find(".//a:blip", NS)
                        target = rels.get(blip.get(R_EMBED)) if blip is not None else None
                        if box is None or not target or target not in names:
                            continue
                        uri = _data_uri(z.read(target), Path(target).suffix.lstrip("."))
                        if uri:
                            items.append(f'<img class="dp-shape dp-pic" src="{uri}" alt="" style="{pos_style(map_box(box, tf))}" />')
                    elif tag == "graphicFrame":
                        tbl = el.find(".//a:tbl", NS)
                        xf = el.find("p:xfrm", NS)
                        if tbl is None or xf is None:
                            continue
                        off, ext = xf.find("a:off", NS), xf.find("a:ext", NS)
                        box = (int(off.get("x", 0)), int(off.get("y", 0)), int(ext.get("cx", 0)), int(ext.get("cy", 0)))
                        rows = []
                        for tr in tbl.findall("a:tr", NS):
                            cells = []
                            for tc in tr.findall("a:tc", NS):
                                if tc.get("hMerge") == "1" or tc.get("vMerge") == "1":
                                    continue
                                txb = tc.find("a:txBody", NS)
                                cells.append(f"<td>{text_html(txb) if txb is not None else ''}</td>")
                            rows.append(f"<tr>{''.join(cells)}</tr>")
                        items.append(f'<div class="dp-shape dp-text" style="{pos_style(map_box(box, tf))}"><table class="dp-table dp-slide-table">{"".join(rows)}</table></div>')
                    elif tag == "grpSp":
                        gx = el.find("p:grpSpPr/a:xfrm", NS)
                        child_tf = tf
                        if gx is not None:
                            off, ext = gx.find("a:off", NS), gx.find("a:ext", NS)
                            coff, cext = gx.find("a:chOff", NS), gx.find("a:chExt", NS)
                            if None not in (off, ext, coff, cext) and int(cext.get("cx", 0)) and int(cext.get("cy", 0)):
                                sx = int(ext.get("cx")) / int(cext.get("cx"))
                                sy = int(ext.get("cy")) / int(cext.get("cy"))
                                gox = int(off.get("x")) - int(coff.get("x")) * sx
                                goy = int(off.get("y")) - int(coff.get("y")) * sy
                                ox, oy, psx, psy = tf
                                child_tf = (ox + gox * psx, oy + goy * psy, sx * psx, sy * psy)
                        walk(el, child_tf)

            tree = root.find("p:cSld/p:spTree", NS)
            if tree is not None:
                walk(tree, (0.0, 0.0, 1.0, 1.0))
            notes = ""
            notes_part = next((t for t in rels.values() if "notesSlides/" in t), None)
            if notes_part and notes_part in names:
                ntext = [
                    "".join(t.text or "" for t in p.iter(f"{{{NS['a']}}}t"))
                    for p in ET.fromstring(z.read(notes_part)).iter(f"{{{NS['a']}}}p")
                ]
                ntext = [t for t in ntext if t.strip() and not t.strip().isdigit()]
                if ntext:
                    notes = '<details class="dp-notes"><summary>Speaker notes</summary>' + "".join(f"<p>{_esc(t)}</p>" for t in ntext) + "</details>"
            slides_html.append(
                f'<figure class="dp-slide-wrap"><div class="dp-slide" style="aspect-ratio:{cx}/{cy};background:{bg};">{"".join(items)}</div>'
                f'<figcaption>Slide {num} of {len(slide_parts)}</figcaption>{notes}</figure>'
            )
    return f'<div class="dp-slides">{"".join(slides_html)}</div>'
