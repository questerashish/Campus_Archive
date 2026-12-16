"""
Offline Multi-Format Document Extractor, Summarizer & Semantic Indexer (`archive/doc_extractor.py`).

Supports `.pdf`, `.docx`, `.doc`, `.pptx`, `.xlsx`, `.csv`, `.txt`, `.md`, `.rtf`, `.odt`:
- PDF text + automatic RapidOCR ONNX on scanned image pages
- Word (.docx via python-docx paragraphs & tables; .doc/.rtf/.odt via XML/textutil)
- PowerPoint (.pptx via pure-Python zipfile + XML slides & speaker notes)
- Excel (.xlsx via openpyxl sheets)
- Configurable Local Ollama LLM (text metadata/tags) and Embedding models (`nomic-embed-text` etc.)
"""

from __future__ import annotations

import base64
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from django.conf import settings

from .ocr_llm import (
    _clean_mcte_ocr_text,
    _detect_course_designation,
    _detect_faculty_or_wing,
    _extract_json_block,
    _local_http_json,
    _ollama_generate_json,
    _parse_date_parts,
    _split_course_and_batch,
    extract_ocr_text,
)


SUPPORTED_DOC_EXTENSIONS = {
    "pdf",
    "docx",
    "doc",
    "pptx",
    "ppt",
    "xlsx",
    "xls",
    "csv",
    "txt",
    "md",
    "rtf",
    "odt",
    # Scanned / handwritten pages uploaded as pictures (read with OCR, shown as pages)
    "jpg",
    "jpeg",
    "png",
    "gif",
    "bmp",
    "webp",
    "tif",
    "tiff",
}
IMAGE_DOC_EXTS = {"jpg", "jpeg", "png", "gif", "bmp", "webp", "tif", "tiff"}

DOC_TYPES = [
    "Handbook / Manual",
    "SOP / Standing Order",
    "Lecture Presentation (PPT)",
    "Course Syllabus / Precis",
    "Research Paper / Article",
    "Spreadsheet / Roster",
    "Circular / Notice",
]


def _ollama_base_url() -> str:
    host = os.environ.get("OLLAMA_HOST", "127.0.0.1:11434").strip()
    if host.startswith(("http://", "https://")):
        return host.rstrip("/")
    return f"http://{host.rstrip('/')}"


def list_installed_ollama_models() -> List[Dict[str, Any]]:
    resp = _local_http_json(f"{_ollama_base_url()}/api/tags", timeout=2)
    if not resp or not isinstance(resp.get("models"), list):
        return []
    out: List[Dict[str, Any]] = []
    for m in resp["models"]:
        name = str(m.get("name", "")).strip()
        if not name:
            continue
        details = m.get("details") if isinstance(m.get("details"), dict) else {}
        size_mb = round(int(m.get("size") or 0) / (1024 * 1024), 1)
        is_embed = "embed" in name.lower() or "bert" in str(details.get("family", "")).lower()
        out.append(
            {
                "name": name,
                "sizeMb": size_mb,
                "family": str(details.get("family", "")),
                "parameterSize": str(details.get("parameter_size", "")),
                "isEmbedding": is_embed,
            }
        )
    return out


def pick_configured_text_model(configured_hint: str = "") -> Optional[str]:
    installed = [m for m in list_installed_ollama_models() if not m["isEmbedding"]]
    if not installed:
        return None
    names = [m["name"] for m in installed]
    hint = (configured_hint or "").strip()
    # Direct exact or substring match against configured model name (not explanatory text)
    if hint and "candidate:" not in hint.lower():
        for n in names:
            if n.lower() == hint.lower() or hint.lower() in n.lower():
                return n
    for pref in ("gemma2:2b", "qwen2:1.5b", "qwen2.5", "qwen3", "llama3", "gemma", "mistral", "phi"):
        for n in names:
            if pref in n.lower():
                return n
    return names[0]


def pick_configured_embed_model(configured_hint: str = "") -> Optional[str]:
    installed = list_installed_ollama_models()
    if not installed:
        return None
    names = [m["name"] for m in installed]
    hint = (configured_hint or "").strip()
    if hint and "candidate:" not in hint.lower():
        for n in names:
            if n.lower() == hint.lower() or hint.lower() in n.lower():
                return n
    for m in installed:
        if m["isEmbedding"] or "nomic-embed" in m["name"].lower():
            return m["name"]
    return None


def compute_text_embedding(text: str, model_name: str = "") -> List[float]:
    clean = re.sub(r"\s+", " ", (text or "")).strip()[:2000]
    if not clean:
        return []
    model = pick_configured_embed_model(model_name)
    if not model:
        return []
    resp = _local_http_json(
        f"{_ollama_base_url()}/api/embed",
        payload={"model": model, "input": clean},
        timeout=15,
    )
    vecs = (resp or {}).get("embeddings") or []
    if vecs and isinstance(vecs[0], list) and vecs[0]:
        raw = [float(x) for x in vecs[0]]
        norm = math.sqrt(sum(v * v for v in raw))
        if norm > 1e-8:
            return [round(v / norm, 6) for v in raw]
    # Older Ollama /api/embeddings fallback
    resp2 = _local_http_json(
        f"{_ollama_base_url()}/api/embeddings",
        payload={"model": model, "prompt": clean},
        timeout=15,
    )
    emb = (resp2 or {}).get("embedding")
    if isinstance(emb, list) and emb:
        raw = [float(x) for x in emb]
        norm = math.sqrt(sum(v * v for v in raw))
        if norm > 1e-8:
            return [round(v / norm, 6) for v in raw]
    return []


def resolve_local_doc_path(file_url: str, filename: str = "") -> Tuple[Optional[str], bool, str]:
    raw = (file_url or "").strip()
    ext = Path(filename or "").suffix.lstrip(".").lower()
    if raw.startswith("data:"):
        header, _, b64 = raw.partition(",")
        if not b64:
            return None, False, ext
        if not ext:
            hlow = header.lower()
            if "pdf" in hlow:
                ext = "pdf"
            elif "wordprocessingml" in hlow or "msword" in hlow:
                ext = "docx"
            elif "presentationml" in hlow or "powerpoint" in hlow:
                ext = "pptx"
            elif "spreadsheetml" in hlow or "excel" in hlow:
                ext = "xlsx"
            else:
                ext = "txt"
        try:
            blob = base64.b64decode(b64)
        except Exception:
            return None, False, ext
        tmp = tempfile.NamedTemporaryFile(suffix=f".{ext or 'bin'}", delete=False)
        tmp.write(blob)
        tmp.close()
        return tmp.name, True, ext

    if raw.startswith("/docs/"):
        rel = raw[len("/docs/") :]
        base = Path(
            getattr(settings, "ARCHIVE_DOCS_DIR", Path(settings.BASE_DIR) / "data" / "docs")
        ).resolve()
        target = (base / rel).resolve()
        if target.is_relative_to(base) and target.is_file():
            return str(target), False, target.suffix.lstrip(".").lower() or ext

    return None, False, ext


def _extract_pdf_chunks(file_path: str) -> Tuple[List[Dict[str, Any]], Dict[str, str], str]:
    from pypdf import PdfReader

    reader = PdfReader(file_path)
    meta_out: Dict[str, str] = {}
    if reader.metadata:
        if getattr(reader.metadata, "title", None):
            meta_out["pdfTitle"] = str(reader.metadata.title).strip()
        if getattr(reader.metadata, "author", None):
            meta_out["author"] = str(reader.metadata.author).strip()

    chunks: List[Dict[str, Any]] = []
    ocr_used = False
    for idx, page in enumerate(reader.pages, start=1):
        txt = (page.extract_text() or "").strip()
        if len(re.sub(r"\s+", "", txt)) < 25:
            # Attempt offline RapidOCR on embedded images inside scanned PDF pages
            try:
                imgs = getattr(page, "images", []) or []
                ocr_parts: List[str] = []
                for im_obj in imgs[:3]:
                    im_data = getattr(im_obj, "data", None)
                    im_name = str(getattr(im_obj, "name", "page.png"))
                    if not im_data:
                        continue
                    ext = Path(im_name).suffix or ".png"
                    tmp = tempfile.NamedTemporaryFile(suffix=ext, delete=False)
                    try:
                        tmp.write(im_data)
                        tmp.close()
                        ocr_t, _ = extract_ocr_text(tmp.name)
                        if ocr_t:
                            ocr_parts.append(ocr_t)
                            ocr_used = True
                    finally:
                        if os.path.exists(tmp.name):
                            try:
                                os.remove(tmp.name)
                            except OSError:
                                pass
                if ocr_parts:
                    txt = "\n".join([txt] + ocr_parts).strip()
            except Exception:
                pass
        if txt:
            chunks.append(
                {
                    "chunkIndex": idx,
                    "locationLabel": f"Page {idx}",
                    "content": txt,
                }
            )
    engine = "pypdf + RapidOCR" if ocr_used else "pypdf"
    return chunks, meta_out, engine


def _extract_docx_chunks(file_path: str) -> Tuple[List[Dict[str, Any]], Dict[str, str], str]:
    import docx

    document = docx.Document(file_path)
    meta_out: Dict[str, str] = {}
    cp = document.core_properties
    if cp.title:
        meta_out["title"] = str(cp.title).strip()
    if cp.author:
        meta_out["author"] = str(cp.author).strip()

    lines: List[str] = []
    for para in document.paragraphs:
        t = para.text.strip()
        if t:
            lines.append(t)
    for table in document.tables:
        for row in table.rows:
            vals = [c.text.strip() for c in row.cells if c.text.strip()]
            if vals:
                lines.append(" | ".join(vals))

    chunks: List[Dict[str, Any]] = []
    buf: List[str] = []
    cur_len = 0
    sec_idx = 1
    for ln in lines:
        buf.append(ln)
        cur_len += len(ln)
        if cur_len >= 1400:
            chunks.append(
                {
                    "chunkIndex": sec_idx,
                    "locationLabel": f"Section {sec_idx}",
                    "content": "\n".join(buf),
                }
            )
            sec_idx += 1
            buf = []
            cur_len = 0
    if buf:
        chunks.append(
            {
                "chunkIndex": sec_idx,
                "locationLabel": f"Section {sec_idx}",
                "content": "\n".join(buf),
            }
        )
    return chunks, meta_out, "python-docx"


def _extract_pptx_chunks(file_path: str) -> Tuple[List[Dict[str, Any]], Dict[str, str], str]:
    """Extracts ordered slide text & speaker notes purely offline using built-in zipfile + XML."""
    chunks: List[Dict[str, Any]] = []
    meta_out: Dict[str, str] = {}

    def _xml_texts(xml_bytes: bytes) -> List[str]:
        root = ET.fromstring(xml_bytes)
        texts: List[str] = []
        for elem in root.iter():
            if elem.tag.endswith("}t") and elem.text and elem.text.strip():
                texts.append(elem.text.strip())
        return texts

    with zipfile.ZipFile(file_path, "r") as zf:
        slide_names = [
            n
            for n in zf.namelist()
            if re.match(r"^ppt/slides/slide(\d+)\.xml$", n)
        ]
        slide_names.sort(key=lambda s: int(re.search(r"slide(\d+)\.xml$", s).group(1)))

        if "docProps/core.xml" in zf.namelist():
            try:
                core_root = ET.fromstring(zf.read("docProps/core.xml"))
                for elem in core_root.iter():
                    if elem.tag.endswith("}creator") and elem.text:
                        meta_out["author"] = elem.text.strip()
                    elif elem.tag.endswith("}title") and elem.text:
                        meta_out["title"] = elem.text.strip()
            except Exception:
                pass

        for sname in slide_names:
            num = int(re.search(r"slide(\d+)\.xml$", sname).group(1))
            parts = _xml_texts(zf.read(sname))
            notes_name = f"ppt/notesSlides/notesSlide{num}.xml"
            if notes_name in zf.namelist():
                try:
                    nparts = [t for t in _xml_texts(zf.read(notes_name)) if not t.isdigit()]
                    if nparts:
                        parts.append("[Notes] " + " ".join(nparts))
                except Exception:
                    pass
            content = "\n".join(parts).strip()
            if content:
                chunks.append(
                    {
                        "chunkIndex": num,
                        "locationLabel": f"Slide {num}",
                        "content": content,
                    }
                )
    return chunks, meta_out, "pptx-xml"


def _extract_xlsx_chunks(file_path: str) -> Tuple[List[Dict[str, Any]], Dict[str, str], str]:
    import openpyxl

    wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
    chunks: List[Dict[str, Any]] = []
    for idx, sheet_name in enumerate(wb.sheetnames, start=1):
        ws = wb[sheet_name]
        rows: List[str] = []
        for row in ws.iter_rows(values_only=True):
            vals = [str(v).strip() for v in row if v is not None and str(v).strip()]
            if vals:
                rows.append(" | ".join(vals))
            if len(rows) >= 250:
                break
        if rows:
            chunks.append(
                {
                    "chunkIndex": idx,
                    "locationLabel": f"Sheet: {sheet_name}",
                    "content": "\n".join(rows),
                }
            )
    wb.close()
    return chunks, {}, "openpyxl"


def _extract_legacy_or_text_chunks(file_path: str, ext: str) -> Tuple[List[Dict[str, Any]], Dict[str, str], str]:
    text = ""
    engine = "utf8-text"
    if ext in ("doc", "rtf", "odt") and shutil.which("textutil"):
        try:
            proc = subprocess.run(
                ["textutil", "-convert", "txt", "-stdout", file_path],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                timeout=15,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                text = proc.stdout.strip()
                engine = "textutil"
        except Exception:
            pass
    if not text and zipfile.is_zipfile(file_path):
        try:
            with zipfile.ZipFile(file_path, "r") as zf:
                if "content.xml" in zf.namelist():
                    root = ET.fromstring(zf.read("content.xml"))
                    text = "\n".join(
                        elem.text.strip()
                        for elem in root.iter()
                        if elem.text and elem.text.strip()
                    )
                    engine = "odf-xml"
        except Exception:
            pass
    if not text:
        raw = Path(file_path).read_bytes()
        text = raw.decode("utf-8", errors="ignore").strip()

    chunks: List[Dict[str, Any]] = []
    if text:
        step = 1600
        for idx, start in enumerate(range(0, len(text), step), start=1):
            piece = text[start : start + step].strip()
            if piece:
                chunks.append(
                    {
                        "chunkIndex": idx,
                        "locationLabel": f"Section {idx}",
                        "content": piece,
                    }
                )
    return chunks, {}, engine


def _extract_image_chunks(file_path: str) -> Tuple[List[Dict[str, Any]], Dict[str, str], str]:
    """Scanned or handwritten pages saved as pictures: OCR every page (multi-page TIFF too)."""
    from PIL import Image, ImageSequence

    chunks: List[Dict[str, Any]] = []
    with Image.open(file_path) as im:
        frames = list(ImageSequence.Iterator(im))[:60]
        for i, frame in enumerate(frames, start=1):
            with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
                tmp_path = tmp.name
            try:
                frame.convert("RGB").save(tmp_path, "PNG")
                text, _ = extract_ocr_text(tmp_path)
            finally:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass
            text = (text or "").strip()
            if text:
                chunks.append({"chunkIndex": len(chunks) + 1, "locationLabel": f"Page {i}", "content": text})
    return chunks, {}, "RapidOCR (image)"


def extract_document_chunks(file_path: str, ext: str = "") -> Tuple[List[Dict[str, Any]], Dict[str, str], str]:
    low = (ext or Path(file_path).suffix.lstrip(".")).lower()
    if low in IMAGE_DOC_EXTS:
        return _extract_image_chunks(file_path)
    if low == "pdf":
        return _extract_pdf_chunks(file_path)
    if low == "docx":
        return _extract_docx_chunks(file_path)
    if low == "pptx":
        return _extract_pptx_chunks(file_path)
    if low in ("xlsx",):
        return _extract_xlsx_chunks(file_path)
    return _extract_legacy_or_text_chunks(file_path, low)


def _guess_doc_type(ext: str, combined_lower: str) -> str:
    if ext in ("ppt", "pptx"):
        return "Lecture Presentation (PPT)"
    if ext in ("xlsx", "xls", "csv"):
        return "Spreadsheet / Roster"
    if "sop" in combined_lower or "standing order" in combined_lower:
        return "SOP / Standing Order"
    if "syllabus" in combined_lower or "precis" in combined_lower or "course" in combined_lower:
        return "Course Syllabus / Precis"
    if "circular" in combined_lower or "notice" in combined_lower or "memorandum" in combined_lower:
        return "Circular / Notice"
    if "research" in combined_lower or "paper" in combined_lower or "abstract" in combined_lower:
        return "Research Paper / Article"
    return "Handbook / Manual"


_IGNORED_DOC_AUTHORS = {"un-named", "unnamed", "unknown", "none", "n/a", "na", "admin", "user", "microsoft office user", "writer"}


def _detect_doc_author(text: str, doc_meta: Dict[str, str]) -> str:
    """Extract author name(s) from document header lines or embedded metadata."""
    lines = [ln.strip() for ln in (text or "").splitlines()[:45] if ln.strip()]
    for ln in lines:
        m = re.match(
            r"^(?:author(?:s)?|written\s+by|prepared\s+by|compiled\s+by|submitted\s+by|by)\s*[:\-]\s*(.+)$",
            ln,
            re.IGNORECASE,
        )
        if m:
            cand = re.sub(r"\s+", " ", m.group(1)).strip(" .;-")
            if cand and cand.lower() not in _IGNORED_DOC_AUTHORS and len(cand) <= 180:
                return cand
    meta_author = re.sub(r"\s+", " ", str((doc_meta or {}).get("author", "")).strip())
    if meta_author and meta_author.lower() not in _IGNORED_DOC_AUTHORS and len(meta_author) <= 180:
        return meta_author
    return ""


def merge_author_course_into_tags(
    tags: List[str],
    author: str = "",
    course_name: str = "",
    batch_number: str = "",
) -> List[str]:
    """Append non-empty author name(s) and course designation to tags without duplicates."""
    out: List[str] = []
    seen = set()

    def _add(val: str) -> None:
        clean = re.sub(r"\s+", " ", str(val or "")).strip()
        if not clean:
            return
        low = clean.lower()
        if low in seen:
            return
        seen.add(low)
        out.append(clean)

    for t in tags or []:
        _add(t)

    if author:
        for part in re.split(r"[,;\n]+", author):
            cand = part.strip()
            if cand and cand.lower() not in _IGNORED_DOC_AUTHORS and len(cand) <= 120:
                _add(cand)

    c_clean = re.sub(r"\s+", " ", str(course_name or "")).strip()
    b_clean = re.sub(r"\s+", " ", str(batch_number or "")).strip()
    if c_clean:
        _add(c_clean)
        if b_clean and b_clean.lower() not in c_clean.lower():
            _add(f"{c_clean} {b_clean}")

    return out


def analyze_document_offline(
    file_url: str,
    filename: str = "",
    tags: Optional[List[str]] = None,
    tag_groups_options: Optional[Dict[str, List[str]]] = None,
    configured_text_model: str = "",
    local_file_path: str = "",
) -> Dict[str, Any]:
    if local_file_path and os.path.isfile(local_file_path):
        file_path = local_file_path
        should_cleanup = False
        ext = Path(filename or local_file_path).suffix.lstrip(".").lower()
    else:
        file_path, should_cleanup, ext = resolve_local_doc_path(file_url, filename)
    chunks: List[Dict[str, Any]] = []
    doc_meta: Dict[str, str] = {}
    engine = "none"
    try:
        if file_path and os.path.isfile(file_path):
            chunks, doc_meta, engine = extract_document_chunks(file_path, ext)
    finally:
        if should_cleanup and file_path and os.path.exists(file_path):
            try:
                os.remove(file_path)
            except OSError:
                pass

    full_text = _clean_mcte_ocr_text("\n\n".join(c["content"] for c in chunks))
    combined = f"{full_text[:6000]}\n{filename}".strip()
    lower = combined.lower()

    capture_date, year_val, capture_month = _parse_date_parts(combined, {})
    course_desig = _detect_course_designation(combined)
    course_name, batch_number = _split_course_and_batch(course_desig)
    wing = _detect_faculty_or_wing(combined)
    doc_type = _guess_doc_type(ext, lower)

    stem_title = Path(filename or "Document").stem.replace("_", " ").replace("-", " ").strip()
    first_line = next((ln.strip() for ln in full_text.splitlines() if len(ln.strip()) >= 6), "")
    fb_title = doc_meta.get("title") or doc_meta.get("pdfTitle") or first_line[:110] or stem_title.title() or "Archival Document"
    fb_summary = re.sub(r"\s+", " ", full_text)[:360].strip()

    fb_author = _detect_doc_author(full_text, doc_meta)
    fb_tags = [doc_type, wing]
    if course_name:
        fb_tags.append(course_name)
    if course_desig:
        fb_tags.append(course_desig)

    tg = tag_groups_options or {}
    wings = tg.get("wing") or ["Signal Wing", "Faculty of Telecom", "Combat Wing"]

    llm_source = "Offline Deterministic Extractor"
    llm_raw: Dict[str, Any] = {}
    model_name = pick_configured_text_model(configured_text_model)
    if model_name and full_text:
        prompt = (
            "You are cataloguing a military/academic document for the MCTE Mhow Knowledge Archive.\n"
            "Extract JSON strictly from the excerpt below. Never copy schema placeholder text and NEVER invent courses or dates missing from the text.\n"
            "Extract `author` (person/wing names, comma-separated if multiple) and `courseName` (short course code/name like RC, JCP, TSOC, YO if written).\n"
            f"Available Wings: {json.dumps(wings)}\n"
            f"Available Document Types: {json.dumps(DOC_TYPES)}\n"
            f"Filename: {filename}\n"
            f"Document Excerpt:\n\"\"\"\n{full_text[:3200]}\n\"\"\"\n\n"
            "Return ONLY valid JSON:\n"
            '{"title": "", "docType": "", "author": "", "wing": "", "courseName": "", "batchNumber": "", '
            '"captureDate": "", "year": 0, "captureMonth": "", "summary": "", "tags": []}\n'
        )
        parsed = _ollama_generate_json(
            _ollama_base_url(), model_name, prompt, num_predict=600, timeout=60
        )
        if parsed:
            llm_raw = parsed
            llm_source = f"Ollama Local LLM ({model_name})"

    src_compact = re.sub(r"[^a-z0-9]", "", combined.lower())

    def _safe_str(val: Any) -> str:
        s = str(val or "").strip()
        if any(p in s.lower() for p in ("string like", "empty string", "derived from")):
            return ""
        return s

    raw_course = _safe_str(llm_raw.get("courseName"))
    raw_batch = _safe_str(llm_raw.get("batchNumber"))
    if raw_course and re.sub(r"[^a-z0-9]", "", raw_course.lower()) not in src_compact:
        raw_course = ""
    if raw_batch and re.sub(r"[^a-z0-9]", "", raw_batch.lower()) not in src_compact:
        raw_batch = ""

    final_author = _safe_str(llm_raw.get("author")) or fb_author
    final_course = course_name or raw_course
    final_batch = batch_number or raw_batch

    raw_tags = llm_raw.get("tags") if isinstance(llm_raw.get("tags"), list) else []
    merged_tags = merge_author_course_into_tags(
        fb_tags + [str(x).strip() for x in raw_tags],
        author=final_author,
        course_name=final_course,
        batch_number=final_batch,
    )

    acc_id = f"DOC-{year_val}-{re.sub(r'[^A-Z0-9]+', '', (course_desig or stem_title or 'ARCHIVE').upper())[:10]}"
    llm_doc_type = _safe_str(llm_raw.get("docType"))
    if llm_doc_type not in DOC_TYPES or ext in ("ppt", "pptx", "xlsx", "xls", "csv"):
        llm_doc_type = doc_type
    fields = {
        "accessionId": acc_id,
        "title": _safe_str(llm_raw.get("title")) or fb_title,
        "docType": llm_doc_type,
        "author": final_author,
        "wing": _safe_str(llm_raw.get("wing")) or wing,
        "courseName": final_course,
        "batchNumber": final_batch,
        "captureDate": capture_date or _safe_str(llm_raw.get("captureDate")),
        "captureMonth": capture_month or _safe_str(llm_raw.get("captureMonth")),
        "year": int(llm_raw.get("year") or year_val) if str(llm_raw.get("year") or "").isdigit() else year_val,
        "summary": _safe_str(llm_raw.get("summary")) or fb_summary,
        "tags": merged_tags,
    }
    return {
        "docEngine": engine,
        "llmSource": llm_source,
        "pageCount": max(1, len(chunks)),
        "chunkCount": len(chunks),
        "extractedPreview": full_text[:3000],
        "chunks": chunks,
        "fields": fields,
    }
