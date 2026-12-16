"""
Offline Cross-Platform OCR (RapidOCR ONNX + Tesseract OCR fallback) + Local LLM (`archive/ocr_llm.py`).
Runs 100% locally with zero internet dependencies on Linux, Windows, and macOS:
- OCR: Cross-platform RapidOCR (`rapidocr-onnxruntime` PP-OCRv4 ONNX models, primary),
  with Local Tesseract OCR (`tesseract`) and optional macOS Vision fallback.
- Local LLM: Local Ollama (127.0.0.1:11434) or LM Studio (127.0.0.1:1234),
  with a deterministic offline parser fallback if no daemon is reachable.
"""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import tempfile
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from django.conf import settings


_VISION_LOADED = False


def _ensure_vision_loaded() -> bool:
    global _VISION_LOADED
    if _VISION_LOADED:
        return True
    try:
        import objc

        objc.loadBundle(
            "Vision",
            globals(),
            bundle_path="/System/Library/Frameworks/Vision.framework",
        )
        _VISION_LOADED = "VNRecognizeTextRequest" in globals()
        return _VISION_LOADED
    except Exception:
        return False


def _resolve_local_image_path(image_url: str) -> Tuple[Optional[str], bool]:
    """
    Resolves `image_url` (data URL or `/src/assets/...` path) to a local file path.
    Returns `(file_path, should_delete_after)`.
    """
    raw = (image_url or "").strip()
    if not raw:
        return None, False

    if raw.startswith("data:image/"):
        header, _, b64_data = raw.partition(",")
        if not b64_data:
            return None, False
        ext = ".png"
        if "jpeg" in header or "jpg" in header:
            ext = ".jpg"
        elif "webp" in header:
            ext = ".webp"
        try:
            img_bytes = base64.b64decode(b64_data)
        except Exception:
            return None, False
        tmp = tempfile.NamedTemporaryFile(suffix=ext, delete=False)
        tmp.write(img_bytes)
        tmp.close()
        return tmp.name, True

    if raw.startswith("/src/assets/"):
        rel = raw[len("/src/assets/") :]
        base_assets = (Path(settings.BASE_DIR) / "src" / "assets").resolve()
        target = (base_assets / rel).resolve()
        if target.is_relative_to(base_assets) and target.is_file():
            return str(target), False

    if raw.startswith("/uploads/"):
        rel = raw[len("/uploads/") :]
        base_uploads = Path(
            getattr(settings, "ARCHIVE_UPLOADS_DIR", Path(settings.BASE_DIR) / "data" / "uploads")
        ).resolve()
        target = (base_uploads / rel).resolve()
        if target.is_relative_to(base_uploads) and target.is_file():
            return str(target), False

    return None, False


def _extract_exif_hints(file_path: str) -> Dict[str, str]:
    hints: Dict[str, str] = {}
    try:
        from PIL import ExifTags, Image

        with Image.open(file_path) as im:
            hints["dimensions"] = f"{im.width}x{im.height}"
            hints["format"] = im.format or "Image"
            exif = im.getexif()
            if exif:
                for tag_id, val in exif.items():
                    name = ExifTags.TAGS.get(tag_id, str(tag_id))
                    if name in ("DateTimeOriginal", "DateTime", "ImageDescription", "Artist"):
                        hints[name] = str(val)
    except Exception:
        pass
    return hints


def _find_tesseract_bin() -> Optional[str]:
    for candidate in (
        shutil.which("tesseract"),
        "/opt/homebrew/bin/tesseract",
        "/usr/local/bin/tesseract",
        r"C:\Program Files\Tesseract-OCR\tesseract.exe",
        r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
    ):
        if candidate and os.path.isfile(candidate):
            return candidate
    return None


def _run_tesseract_ocr(file_path: str) -> List[str]:
    tess_bin = _find_tesseract_bin()
    if not tess_bin:
        return []

    target_path = file_path
    tmp_path: Optional[str] = None
    try:
        from PIL import Image, ImageOps

        with Image.open(file_path) as im:
            gray = ImageOps.grayscale(im)
            gray = ImageOps.autocontrast(gray)
            if gray.width < 1000:
                scale = 2
                gray = gray.resize((gray.width * scale, gray.height * scale))
            tmp = tempfile.NamedTemporaryFile(suffix=".png", delete=False)
            tmp_path = tmp.name
            tmp.close()
            gray.save(tmp_path, format="PNG")
            target_path = tmp_path
    except Exception:
        pass

    try:
        proc = subprocess.run(
            [tess_bin, target_path, "stdout", "--oem", "3", "--psm", "3", "-l", "eng", "tsv"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            timeout=25,
            check=False,
        )
        if proc.returncode != 0:
            return []
        lines_by_key: Dict[Tuple[str, str, str, str], List[str]] = {}
        for row in (proc.stdout or "").splitlines()[1:]:
            cols = row.split("\t")
            if len(cols) < 12:
                continue
            try:
                conf = float(cols[10])
            except ValueError:
                continue
            word = cols[11].strip()
            if conf < 45 or not word or not re.search(r"[A-Za-z0-9]", word):
                continue
            key = (cols[1], cols[2], cols[3], cols[4])  # (page, block, par, line)
            lines_by_key.setdefault(key, []).append(word)
        return [" ".join(words) for words in lines_by_key.values() if words]
    except Exception:
        return []
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


def _run_vision_ocr(file_path: str) -> List[str]:
    if not _ensure_vision_loaded():
        return []
    try:
        from Foundation import NSURL

        req = VNRecognizeTextRequest.alloc().init()  # type: ignore[name-defined]
        req.setRecognitionLevel_(1)  # 1 = VNRequestTextRecognitionLevelAccurate
        req.setUsesLanguageCorrection_(True)
        handler = VNImageRequestHandler.alloc().initWithURL_options_(  # type: ignore[name-defined]
            NSURL.fileURLWithPath_(file_path), None
        )
        ok = handler.performRequests_error_([req], None)
        if not ok:
            return []
        lines: List[str] = []
        for obs in req.results() or []:
            cands = obs.topCandidates_(1)
            if cands:
                txt = str(cands[0].string()).strip()
                if txt:
                    lines.append(txt)
        return lines
    except Exception:
        return []


_RAPIDOCR_ENGINE: Any = None


def _get_rapidocr_engine() -> Any:
    global _RAPIDOCR_ENGINE
    if _RAPIDOCR_ENGINE is not None:
        return _RAPIDOCR_ENGINE
    try:
        from rapidocr_onnxruntime import RapidOCR

        _RAPIDOCR_ENGINE = RapidOCR()
        return _RAPIDOCR_ENGINE
    except Exception:
        return None


def _rapidocr_pass(engine: Any, bgr: Any, y_off: float = 0.0) -> List[Tuple[float, float, float, float, str, float]]:
    """One RapidOCR run; returns (y_mid, x_min, x_max, height, text, conf) in page coordinates."""
    try:
        result, _ = engine(bgr)
    except Exception:
        return []
    out = []
    for entry in result or []:
        if not entry or len(entry) < 3:
            continue
        box, text, conf = entry[0], str(entry[1] or "").strip(), float(entry[2] or 0.0)
        if conf < 0.35 or not text or not re.search(r"[A-Za-z0-9]", text):
            continue
        ys = [float(pt[1]) + y_off for pt in box]
        xs = [float(pt[0]) for pt in box]
        out.append(((min(ys) + max(ys)) / 2.0, min(xs), max(xs), max(12.0, max(ys) - min(ys)), text, conf))
    return out


def _rapidocr_detect_items(engine: Any, file_path: str) -> List[Tuple[float, float, float, float, str]]:
    """Full-image pass plus full-width bands padded to squares. The detector resizes the whole
    image, so long caption lines in wide photos are easily missed; bands keep them readable.
    Overlapping detections from different passes are merged (higher confidence wins)."""
    import numpy as np
    from PIL import Image

    with Image.open(file_path) as im:
        rgb = im.convert("RGB")
    w, h = rgb.size
    found = _rapidocr_pass(engine, np.array(rgb)[:, :, ::-1])

    # Bands are slower (~3 s on CPU): only when the image is very wide, or the full pass read no people
    full_text = " ".join(t[4] for t in found)
    people_found = bool(re.search(r"(?i)sitting|standing", full_text)) or len(
        re.findall(rf"(?<![A-Za-z]){_RANK_PATTERN}\b", full_text, re.IGNORECASE)
    ) >= 2
    band_h = max(300, int(w * 0.35))
    if w >= 600 and (w / max(1, h) >= 2.2 or not people_found):
        step = max(150, int(band_h * 0.7))
        top = 0
        while True:
            bottom = min(h, top + band_h)
            band = rgb.crop((0, top, w, bottom))
            side = max(w, bottom - top)
            canvas = Image.new("RGB", (side, side), "white")
            canvas.paste(band, (0, 0))
            found.extend(_rapidocr_pass(engine, np.array(canvas)[:, :, ::-1], y_off=float(top)))
            if bottom >= h:
                break
            top += step

    # Merge duplicates: same line (close centre) and overlapping horizontally
    found.sort(key=lambda t: -t[5])
    kept: List[Tuple[float, float, float, float, str, float]] = []
    for it in found:
        y, x0, x1, hh, _txt, _c = it
        dup = False
        for k in kept:
            ky, kx0, kx1, kh, _kt, _kc = k
            if abs(y - ky) <= max(hh, kh) * 0.5:
                overlap = min(x1, kx1) - max(x0, kx0)
                if overlap > 0.5 * min(x1 - x0, kx1 - kx0):
                    dup = True
                    break
        if not dup:
            kept.append(it)
    return [(y, x0, x1, hh, txt) for (y, x0, x1, hh, txt, _c) in kept]


def _run_rapidocr_ocr(file_path: str) -> List[str]:
    engine = _get_rapidocr_engine()
    if engine is None:
        return []
    try:
        items = _rapidocr_detect_items(engine, file_path)
        if not items:
            return []

        # Group horizontal spans into reading lines top-to-bottom, left-to-right
        items.sort(key=lambda t: (t[0], t[1]))
        # Each row: [row_y, row_h, [(x_min, x_max, txt), ...]]
        rows: List[Tuple[float, float, List[Tuple[float, float, str]]]] = []
        for y_mid, x_min, x_max, h, txt in items:
            placed = False
            for idx, (row_y, row_h, spans) in enumerate(rows):
                tol = max(12.0, max(row_h, h) * 0.55)
                if abs(y_mid - row_y) <= tol:
                    spans.append((x_min, x_max, txt))
                    rows[idx] = ((row_y + y_mid) / 2.0, max(row_h, h), spans)
                    placed = True
                    break
            if not placed:
                rows.append((y_mid, h, [(x_min, x_max, txt)]))

        lines: List[str] = []
        rank_start_re = re.compile(rf"^{_RANK_PATTERN}\b", re.IGNORECASE)
        rank_any_re = re.compile(rf"\b{_RANK_PATTERN}\b", re.IGNORECASE)
        for _, row_h, spans in rows:
            spans.sort(key=lambda s: s[0])
            row_has_rank = any(rank_any_re.search(s[2]) for s in spans)
            buf: List[str] = []
            prev_x_max = spans[0][0]
            for s_idx, (x_min, x_max, txt) in enumerate(spans):
                if s_idx == 0:
                    buf.append(txt)
                else:
                    gap = x_min - prev_x_max
                    prev_txt = buf[-1]
                    if (
                        row_has_rank
                        and not prev_txt.rstrip().endswith((":", ",", ";", "•", "|"))
                        and (rank_start_re.match(txt) or gap >= max(22.0, row_h * 1.1))
                    ):
                        buf.append(f", {txt}")
                    else:
                        buf.append(f" {txt}")
                prev_x_max = max(prev_x_max, x_max)
            joined = "".join(buf).strip()
            if joined:
                lines.append(joined)
        return lines
    except Exception:
        return []


def extract_ocr_text(file_path: str) -> Tuple[str, str]:
    """
    Extracts text from `file_path` using cross-platform RapidOCR (ONNX, primary),
    falling back to Tesseract OCR / Vision only if RapidOCR produces sparse output.
    Returns `(ocr_text, ocr_engine_name)`.
    """
    rapid_lines = _run_rapidocr_ocr(file_path)
    rapid_chars = sum(len(re.sub(r"\s+", "", ln)) for ln in rapid_lines)

    if rapid_chars >= 20:
        return "\n".join(rapid_lines), "RapidOCR (ONNX Offline)"

    tess_lines = _run_tesseract_ocr(file_path)
    vision_lines = _run_vision_ocr(file_path) if not tess_lines else []
    merged: List[str] = []
    seen_lower = set()
    for ln in rapid_lines + tess_lines + vision_lines:
        key = re.sub(r"\s+", " ", ln).strip().lower()
        if key and key not in seen_lower:
            seen_lower.add(key)
            merged.append(ln)

    engines: List[str] = []
    if rapid_lines:
        engines.append("RapidOCR (ONNX Offline)")
    if tess_lines or _find_tesseract_bin():
        engines.append("Tesseract OCR (Offline)")
    if vision_lines:
        engines.append("Apple Vision OCR (Offline)")
    engine_label = " + ".join(engines) if engines else "unavailable"

    return "\n".join(merged), engine_label


def _local_http_json(
    url: str, payload: Optional[Dict[str, Any]] = None, timeout: int = 30
) -> Optional[Dict[str, Any]]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if payload is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method="POST" if data else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None


def _pick_ollama_candidates(
    models: List[Dict[str, Any]], configured_hint: str = ""
) -> List[str]:
    names = [str(m.get("name", "")) for m in models if m.get("name")]
    usable = [n for n in names if "embed" not in n.lower()]
    ordered: List[str] = []
    hint = (configured_hint or "").strip()
    if hint:
        for n in usable:
            if n == hint or n.lower() == hint.lower():
                ordered.append(n)
                break
    for preferred in ("gemma2:2b", "gemma2", "gemma3", "qwen2.5", "qwen2:1.5b", "qwen2", "qwen3", "llama", "mistral", "phi", "gemma"):
        for n in usable:
            if preferred in n.lower() and n not in ordered:
                ordered.append(n)
    for n in usable:
        if n not in ordered:
            ordered.append(n)
    return ordered


def _extract_json_block(text: str) -> Optional[Dict[str, Any]]:
    raw = (text or "").strip()
    if not raw:
        return None
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            return parsed
    except Exception:
        pass
    match = re.search(r"\{[\s\S]*\}", raw)
    if match:
        try:
            parsed = json.loads(match.group(0))
            if isinstance(parsed, dict):
                return parsed
        except Exception:
            pass
    return None



COLLEGE_HEADER = "MILITARY COLLEGE OF TELECOMMUNICATION ENGINEERING, MHOW (MP)"
FCC_EW_WING = "Faculty of Combat Communication & Electronic Warfare (FCC&EW)"
_COLLEGE_START_RE = re.compile(
    r"(?i)\b\w{0,5}?t[il1a]*ry\s*c[o0]llege\s*[o0]f\s*telec[o0]m"
)
_COLLEGE_END_RE = re.compile(
    r"(?i)mh[o0]w\b\s*(?:[(\[]\s*m\.?\s*p\.?\s*[)\].]?|m\.?\s*p\b\.?)?"
)
_COLLEGE_ENG_RE = re.compile(r"(?i)eng[il1]neer[il1]ng\b[.,]?")


def _split_college_header(line: str) -> str:
    """Normalise the college name and move anything printed after it on the same
    line (usually the course, e.g. 'SIGS (RC) 73 COURSE') onto its own line."""
    start = _COLLEGE_START_RE.search(line)
    if not start:
        return line
    before = line[: start.start()].strip()
    rest = line[start.end():]
    end = _COLLEGE_END_RE.search(rest) or _COLLEGE_ENG_RE.search(rest)
    tail = rest[end.end():] if end else ""
    tail = tail.strip(" \t,.;:-–)]")
    parts = [p for p in (before, COLLEGE_HEADER, tail) if p]
    return "\n".join(parts)


def _site_default_wing() -> str:
    """Default wing from Settings (falls back to FCC&EW)."""
    try:
        from .models import ArchiveSettings

        cfg = ArchiveSettings.objects.filter(pk=1).only("default_wing").first()
        if cfg and (cfg.default_wing or "").strip():
            return cfg.default_wing.strip()
    except Exception:  # noqa: BLE001 - DB not ready (e.g. during migrations)
        pass
    return FCC_EW_WING


def _course_line_after_header(text: str) -> str:
    """The course is normally printed on the line right after the college name."""
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    for i, ln in enumerate(lines):
        if ln.upper().startswith("MILITARY COLLEGE OF TELECOMMUNICATION"):
            for nxt in lines[i + 1 : i + 3]:
                low = nxt.lower()
                if low.startswith(("faculty", "sitting", "standing", "mcte")) or re.match(
                    r"^\(?\d{1,2}\s*(?:to|-|–)", low
                ):
                    continue
                if re.match(r"^(?:lt|col|maj|capt|brig|gen|sub|nb|hav)\b", low):
                    break
                return nxt
            break
    return ""


def _clean_course_line(line: str) -> str:
    """'SIGS (RC) 73 COURSE (13 TO 26 FEB 2026)' -> 'SIGS (RC) 73 COURSE'."""
    cleaned = re.sub(
        r"\(?\s*\d{1,2}\s*(?:TO|-|–)\s*\d{1,2}\s*(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s*(?:19|20)?\d{2,4}\s*\)?",
        "",
        line,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,.;:-–(")
    return cleaned if 2 <= len(cleaned) <= 70 else ""


def _clean_mcte_ocr_text(raw_text: str) -> str:
    """
    Baseline cleaner for MCTE plaque OCR artifacts (college header,
    faculty titles, ranks, row headers, missing spaces from ONNX OCR, and punctuation).
    """
    txt = (raw_text or "").strip().replace("\uff08", "(").replace("\uff09", ")")
    if not txt:
        return ""
    txt = "\n".join(_split_college_header(ln) for ln in txt.splitlines())
    replacements = [
        (r"(?i)faculty\s*of\s*c[o0c]mbat\s*[\n ]*c[o0g]mmunicat[il1]on[^\n]*[\n ]*(?:&?\s*[\n ]*elect[^\n]*warfare[^\n]*|warfare\??[^\n]*)", "FACULTY OF COMBAT COMMUNICATION & ELECTRONIC WARFARE (FCC&EW)"),
        (r"(?i)joint\s*communication\s*procedure", "JOINT COMMUNICATION PROCEDURE"),
        (r"(?i)(SIGS)\s*\((RC|CC)\)", r"\1 (\2)"),
        (r"(?i)([A-Z)a-z-])\s*(\d{1,4})\s*(COURSE|BATCH)", r"\1 \2 \3"),
        (r"(?i)\bSqn\.?\s*dr\b|\bSqndr\b", "Sqn Ldr"),
        (r"(?i)\b1ST\s*Ro\s*W\b", "Standing Row 1:"),
        (r"(?i),\s*(?:PVSM|AVSM|VSM|SM|SC|VrC|YSM)\s*(?=[,(]|$)", ""),
        (r"(?i)\bMCTEMHOW\b", "MCTE MHOW"),
        (r"(?i)\bSIGNALWING\b", "SIGNAL WING"),
        (r"(?i)\bCOMBATWING\b", "COMBAT WING"),
        (r"(?i)\bBATCHPORTRAIT\b", "BATCH PORTRAIT"),
        (r"(?i)(\d{1,2})\s*(TO)\s*(\d{1,2})\s*(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s*(\d{4})", r"\1 \2 \3 \4 \5"),
        (r"(?i)(\d{1,2})(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*(\d{4})", r"\1 \2 \3"),
        (r"(?i)\b(Sitting|Standing)(Row)([12])?\s*:", lambda m: f"{m.group(1)} {m.group(2)}{(' ' + m.group(3)) if m.group(3) else ''}: "),
        (r"(?i)\b(Sitting|Standing):", r"\1: "),
        (r"(?im)^(?:of|sltt[il1]n\w*|sttt[il1]ng?)\s*$", "Sitting:"),
        (r"(?im)^\s*s[il1|]tt[il1|]ng\s*[:;.]?\s*", "Sitting: "),
        (r"(?<![A-Za-z])Co[1Il|](?=\s+[A-Z])", "Col"),
        (r"(?im)^stand[il1]n\b(?=\s)", "Standing "),
        (r"\b(Lt\.?\s*Col|Maj\.?\s*Gen|Brig|Col|Maj|Capt|Lt|Prof|Dr)(\.?)(?=[A-Z][a-z])", r"\1\2 "),
        (r"(?i)\bLtCol\b", "Lt Col"),
        (r"(?i)\bLl\.?\s*Col\b", "Lt Col"),
        (r"(?i)\bMajGen\b", "Maj Gen"),
        (r"(?i)\bLtGen\b", "Lt Gen"),
        (r"(?i)\bNbSub\b", "Nb Sub"),
        (r"(?i)\bSubMaj\b", "Sub Maj"),
        (r"(?<=[a-z])(?=[A-Z])", " "),
        (r"(?<=[,:])(?=[A-Za-z0-9])", " "),
        (r"(?<=[A-Za-z]\.)(?=[A-Z])", " "),
    ]
    for pattern, repl in replacements:
        txt = re.sub(pattern, repl, txt)
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in txt.splitlines()]
    return "\n".join(ln for ln in lines if ln)


def _build_llm_prompt(
    ocr_text: str,
    filename: str,
    exif_hints: Dict[str, str],
    categories: List[str],
    tags: List[str],
    tag_groups_options: Optional[Dict[str, List[str]]] = None,
    field_configs: Optional[List[Dict[str, Any]]] = None,
) -> str:
    tg = tag_groups_options or {}
    default_wing = _site_default_wing()
    wings = tg.get("wing") or [FCC_EW_WING, "Signal Wing", "Faculty of Telecom", "Parade Ground", "Combat Wing"]
    faculties = tg.get("faculty") or ["Faculty of Telecom", "Signal Wing", "Combat Wing"]
    appointments = tg.get("appointment") or ["Commandant", "Chief Instructor", "Directing Staff", "Professor", "Instructor", "Course Senior", "Officer Trainee"]
    roles = tg.get("person_role") or ["Staff", "Student"]

    custom_photo_fields = [
        f["fieldKey"]
        for f in (field_configs or [])
        if f.get("scope") == "photo" and not f.get("isCore") and f.get("visible", True)
    ]
    custom_hint = (
        f"Custom Photo Fields (include in customMetadata dict if found): {json.dumps(custom_photo_fields)}\n"
        if custom_photo_fields
        else ""
    )

    return (
        "You are an archival cataloger for MCTE Mhow (Military College of Telecommunication Engineering, Mhow (MP)).\n"
        "TASK:\n"
        "1. Fix OCR typos in headers, college name ('Military College of Telecommunication Engineering, Mhow (MP)'), "
        "faculty, course/batch, dates, ranks, row labels ('Sitting:', 'Standing Row 1:', 'Standing Row 2:'), and names into `correctedOcrText`.\n"
        "2. Extract metadata strictly as ONE valid JSON object matching the schema below. Never copy schema placeholder descriptions into values; use empty string \"\" if absent.\n\n"
        "CRITICAL RULES FOR EXTRACTING INDIVIDUAL NAMES & RANKS:\n"
        "- Understand each Rank, Name, and optional Appointment cleanly before filling rows (`sittingRow`, `standingRow1`, `standingRow2`).\n"
        "- Group captions often omit commas between people on the same line.\n"
        "- Each person entry ALWAYS begins with a military Rank or Title (e.g. Maj Gen, Lt Gen, Brig, Lt Col, Col, Maj, Capt, Lt, 2Lt, "
        "Sub Maj, Sub, Nb Sub, Hav, L/Nk, Nk, Sigmn, Sep, Wg Cdr, Sqn Ldr, Flt Lt, Gp Capt, Prof, Dr, Shri, Mr, Mrs, Ms) "
        "and ENDS immediately BEFORE the next Rank word starts.\n"
        "- Never merge two ranked people into one `name`, and never break compound ranks (`Lt Col`, `Maj Gen`, `Nb Sub`, `Sub Maj`, `Wg Cdr`, `Sqn Ldr`).\n"
        "- Preserve Left-to-Right order within `sittingRow`, `standingRow1`, and `standingRow2`.\n"
        "- Extract `rank` (e.g. `\"Lt Col\"`), full `name` (`\"<Rank> <Full Name>\"`), and `appointment` (ONLY if explicitly written for that person, e.g. bracketed `(OC, Sr Wg)` or `(Dy Comdt)` or `(CI)`).\n"
        "- DEFAULT ROLE RULE (CRITICAL): ALL names WITHOUT any explicitly written appointment MUST have `\"appointment\": \"\"` and `\"role\": \"Student\"` — EVEN IF they are in `sittingRow`. "
        "Assign `\"role\": \"Staff\"` ONLY when an explicit Staff appointment (Commandant, Comdt, Dy Comdt, OC, Cdr, Chief Instructor, CI, DS, Directing Staff, Instructor, Prof, Faculty) is explicitly given for that person.\n"
        "- Never copy or invent `courseName`, `batchNumber`, or batch tags from `Known Tags` if they do not appear in Raw OCR Text or Filename.\n"
        "\nCOURSE & WING (READ THE TOP OF THE PLAQUE):\n"
        "- The college name is printed first, at the very top. The COURSE is normally written immediately AFTER the college name "
        "(on the same line or the next line), shaped like `<COURSE NAME> <NUMBER> COURSE (<DD> TO <DD> <MON> <YYYY>)`.\n"
        "- Put the full course text WITHOUT the date range in `courseDesignation` (`<COURSE NAME> <NUMBER> COURSE`), the course name WITHOUT its number in "
        "`courseName` (`<COURSE NAME>`), and the number in `batchNumber` (`<NUMBER>`). Use the dates in brackets for `captureDate`, `captureMonth` and `year`.\n"
        "- BATCH NUMBER RULE (CRITICAL): if the course text contains a NUMBER, with or without a SUFFIX, that number WITH its suffix is the "
        "`batchNumber` — never part of `courseName`. Suffixes are ordinals (`st`, `nd`, `rd`, `th`) and/or a letter (`A`, `B`, `-B`). "
        "The number may come after the course name (`<COURSE NAME> <NUMBER><SUFFIX> COURSE`) or before it (`<NUMBER><SUFFIX> <COURSE NAME> COURSE`). "
        "Write the batch exactly as printed with the suffix kept: `<NUMBER>th`, `<NUMBER>nd`, `<NUMBER>A`, `<NUMBER>-B`; `courseName` keeps only the words "
        "(drop the word COURSE). A 4-digit year inside the date brackets is NEVER a batch number.\n"
        "- If the course, number or dates are NOT in the Raw OCR Text, leave those fields empty. Never take them from these instructions.\n"
        "- The faculty/wing is usually printed below the course line (`FACULTY OF <NAME>`). Put it in `wing` using the matching "
        f"value from Available Wings. If no faculty or wing is printed, use the default wing `{default_wing}`.\n"
        "- Do NOT list college, faculty, or course headers as people.\n"
        "Example name-row split:\n"
        "Input:\n"
        "Sitting: Col A B Maple (OC, Sr Wg) Lt Col C D Lark Maj E F Tango\n"
        "Standing Row 1: Lt G H Nimbus Lt J K Pine\n"
        "Output:\n"
        'sittingRow: [{"rank": "Col", "name": "Col A B Maple", "role": "Staff", "appointment": "OC, Sr Wg"}, '
        '{"rank": "Lt Col", "name": "Lt Col C D Lark", "role": "Student", "appointment": ""}, '
        '{"rank": "Maj", "name": "Maj E F Tango", "role": "Student", "appointment": ""}]\n'
        'standingRow1: [{"rank": "Lt", "name": "Lt G H Nimbus", "role": "Student", "appointment": ""}, '
        '{"rank": "Lt", "name": "Lt J K Pine", "role": "Student", "appointment": ""}]\n\n'
        f"Available Categories: {json.dumps(categories)}\n"
        f"Available Wings: {json.dumps(wings)}\n"
        f"Available Faculties: {json.dumps(faculties)}\n"
        f"Available Appointments: {json.dumps(appointments)}\n"
        f"Person Roles: {json.dumps(roles)}\n"
        f"Known Tags: {json.dumps(tags)}\n"
        f"{custom_hint}"
        f"Filename: {filename or 'uploaded_photo'}\n"
        f"EXIF Hints: {json.dumps(exif_hints)}\n"
        f"Raw OCR Text:\n\"\"\"\n{ocr_text or '(No printed text detected in image)'}\n\"\"\"\n\n"
        "Return ONLY valid JSON with these exact keys (use \"\" or [] when unknown; never invent dates):\n"
        "{\n"
        '  "correctedOcrText": "",\n'
        '  "collegeName": "Military College of Telecommunication Engineering, Mhow (MP)",\n'
        '  "accessionId": "",\n'
        '  "title": "",\n'
        '  "category": "",\n'
        '  "wing": "",\n'
        '  "courseName": "",\n'
        '  "courseDesignation": "",\n'
        '  "batchNumber": "",\n'
        '  "captureDate": "",\n'
        '  "year": 0,\n'
        '  "captureMonth": "",\n'
        '  "caption": "",\n'
        '  "tags": [],\n'
        '  "customMetadata": {},\n'
        '  "sittingRow": [],\n'
        '  "standingRow1": [],\n'
        '  "standingRow2": []\n'
        "}\n"
    )


def _ollama_generate_json(
    base_url: str,
    model_name: str,
    prompt: str,
    *,
    num_predict: int = 1200,
    timeout: int = 90,
) -> Optional[Dict[str, Any]]:
    """Call local Ollama `/api/generate` with JSON output and thinking disabled."""
    url = f"{base_url.rstrip('/')}/api/generate"
    base_payload: Dict[str, Any] = {
        "model": model_name,
        "prompt": prompt,
        "stream": False,
        "format": "json",
        "options": {"temperature": 0.1, "num_predict": num_predict},
    }
    gen_resp = _local_http_json(url, payload={**base_payload, "think": False}, timeout=timeout)
    if gen_resp is None:
        # Fallback for older Ollama servers or models that reject the `think` parameter.
        gen_resp = _local_http_json(url, payload=base_payload, timeout=timeout)
    if not gen_resp:
        return None
    return _extract_json_block(str(gen_resp.get("response", "")))


def _query_local_ollama(
    prompt: str, configured_text_model: str = "", num_predict: int = 1200
) -> Tuple[Optional[Dict[str, Any]], str]:
    base_url = f"http://{os.environ.get('OLLAMA_HOST', '127.0.0.1:11434').strip().removeprefix('http://').removeprefix('https://').rstrip('/')}"
    tags_resp = _local_http_json(f"{base_url}/api/tags", timeout=2)
    if not tags_resp or not isinstance(tags_resp.get("models"), list):
        return None, ""
    for model_name in _pick_ollama_candidates(tags_resp["models"], configured_hint=configured_text_model):
        parsed = _ollama_generate_json(base_url, model_name, prompt, num_predict=num_predict, timeout=90)
        if parsed is not None:
            return parsed, f"Ollama Local LLM ({model_name})"
    return None, ""


def _query_local_lmstudio(prompt: str, max_tokens: int = 512) -> Tuple[Optional[Dict[str, Any]], str]:
    models_resp = _local_http_json("http://127.0.0.1:1234/v1/models", timeout=2)
    if not models_resp or not isinstance(models_resp.get("data"), list) or not models_resp["data"]:
        return None, ""
    model_id = str(models_resp["data"][0].get("id", "local-model"))
    chat_resp = _local_http_json(
        "http://127.0.0.1:1234/v1/chat/completions",
        payload={
            "model": model_id,
            "messages": [
                {"role": "system", "content": "Respond with valid JSON only."},
                {"role": "user", "content": prompt},
            ],
            "temperature": 0.1,
            "max_tokens": max_tokens,
        },
        timeout=90,
    )
    if not chat_resp:
        return None, ""
    choices = chat_resp.get("choices") or []
    content = str(choices[0].get("message", {}).get("content", "")) if choices else ""
    return _extract_json_block(content), f"LM Studio Local LLM ({model_id})"


_RANK_PATTERN = (
    r"(?:"
    r"Maj\.?\s*Gen|Lt\.?\s*Gen|Lt\.?\s*Col|Sub\.?\s*Maj|Nb\.?\s*Sub|"
    r"Wg\.?\s*Cdr|Sqn\.?\s*Ldr|Flt\.?\s*Lt|Gp\.?\s*Capt|Air\.?\s*Cmde|Lt\.?\s*Cdr|"
    r"2/?Lt|LtCol|Brig|Col|Maj|Capt|Lt|Prof|Dr|Shri|Mrs|Mr|Ms|"
    r"Sub|Hav|L/?Nk|Nk|Sigmn|Sepoy|Sep|Rfn|Gnr|Spr|Swr|Ptr"
    r")"
)
_RANK_TOKEN_RE = re.compile(rf"(?<!\w)({_RANK_PATTERN})\.?(?=\s+[A-Za-z])", re.IGNORECASE)
_STAFF_APPT_KEYWORDS = (
    "oc",
    "cdr",
    "comdt",
    "commandant",
    "dy comdt",
    "chief instructor",
    "ci",
    "ds",
    "directing staff",
    "instructor",
    "prof",
    "faculty",
    "sr wg",
    "offg",
    "staff",
)


def _split_chunk_on_rank_boundaries(chunk: str) -> List[str]:
    """
    Splits a single delimiter-separated string whenever a new rank begins after
    an existing person's name (a person's name ends right before the next rank word).
    Assumes parentheses (...) have already been replaced with placeholders.
    """
    s = chunk.strip(" .")
    if not s:
        return []
    matches = list(_RANK_TOKEN_RE.finditer(s))
    if len(matches) <= 1:
        return [s]

    parts: List[str] = []
    cur_start = 0
    seen_name_word_after_cur_rank = False

    # Track whether the current segment already contains name words beyond its leading rank
    first_match = matches[0]
    for idx, m in enumerate(matches):
        m_start, m_end = m.start(), m.end()
        if idx == 0 and m_start == 0:
            # Chunk starts with a rank; check later tokens
            continue
        before = s[cur_start:m_start].strip(" .,:-–")
        if not before:
            continue
        # Ensure we don't split inside a leading rank itself (handled by compound alternation in _RANK_PATTERN)
        # Only split if `before` contains actual name words after any opening rank
        if idx == 0:
            # Text before first rank (e.g. unranked prefix or name before rank)
            seen_name_word_after_cur_rank = bool(re.search(r"[A-Za-z]{2,}", before))
        else:
            prev_rank_end = matches[idx - 1].end()
            between = s[prev_rank_end:m_start].strip(" .,:-–")
            seen_name_word_after_cur_rank = bool(re.search(r"[A-Za-z]", between))

        if seen_name_word_after_cur_rank:
            seg = s[cur_start:m_start].strip(" .,-–")
            if seg:
                parts.append(seg)
            cur_start = m_start

    tail = s[cur_start:].strip(" .,-–")
    if tail:
        parts.append(tail)
    return parts


def _split_ocr_names(text: str) -> List[str]:
    # Preserve everything INSIDE parentheses e.g. "Col Alpha Bravo (OC, Sr Wg)"
    paren_slots: List[str] = []

    def _stash_paren(m: re.Match[str]) -> str:
        paren_slots.append(m.group(0))
        return f" __PAREN_{len(paren_slots) - 1}__ "

    protected = re.sub(r"\([^)]*\)", _stash_paren, str(text or ""))
    # Normalize compound glued ranks before splitting
    protected = re.sub(r"\bLt\.?\s*Col\b", "Lt Col", protected, flags=re.IGNORECASE)
    protected = re.sub(r"\bLtCol\b", "Lt Col", protected, flags=re.IGNORECASE)
    protected = re.sub(r"\bMaj\.?\s*Gen\b", "Maj Gen", protected, flags=re.IGNORECASE)
    protected = re.sub(r"\bLt\.?\s*Gen\b", "Lt Gen", protected, flags=re.IGNORECASE)
    protected = re.sub(r"\bNb\.?\s*Sub\b", "Nb Sub", protected, flags=re.IGNORECASE)
    protected = re.sub(r"\bSub\.?\s*Maj\b", "Sub Maj", protected, flags=re.IGNORECASE)

    # Split on explicit delimiters OR ". <Rank>" before rank boundaries
    protected = re.sub(
        rf"\.\s+(?={_RANK_PATTERN}\b)",
        ", ",
        protected,
        flags=re.IGNORECASE,
    )

    out: List[str] = []
    for raw_chunk in re.split(r"[,;•|\t]+", protected):
        for seg in _split_chunk_on_rank_boundaries(raw_chunk):
            restored = re.sub(
                r"\s*__PAREN_(\d+)__\s*",
                lambda pm: " " + paren_slots[int(pm.group(1))],
                seg,
            )
            restored = re.sub(r"\s+", " ", restored).strip(" .,-–")
            if restored:
                out.append(restored)
    return out


def _extract_named_roll_from_ocr(ocr_text: str) -> Dict[str, Any]:
    """
    Separates group-portrait name rows from OCR text into `sittingRow`,
    `standingRow1`, and `standingRow2` (as lists preserving commas inside
    parenthetical appointments like `(OC, Sr Wg)`).
    """
    sitting: List[str] = []
    standing1: List[str] = []
    standing2: List[str] = []

    def _add_unique(bucket: List[str], names: List[str]) -> None:
        existing = {re.sub(r"[^a-z0-9]", "", n.lower()) for n in bucket}
        for name in names:
            k = re.sub(r"[^a-z0-9]", "", name.lower())
            if k and k not in existing:
                existing.add(k)
                bucket.append(name)

    standing_blocks_seen = 0
    current_bucket: Optional[List[str]] = None
    for raw_line in (ocr_text or "").splitlines():
        line = raw_line.strip()
        if not line:
            current_bucket = None
            continue
        low = line.lower()

        header_match = re.match(
            r"^(?:[rp]ow\s*1\s*[-–:.]?\s*)?(?:s[il]tt[il]ng|front\s*[rp]ow|seated)\b(?:\s*(?:row\s*\d*)?\s*[:\-–,]\s*|\s+)(.*)$",
            low,
        )
        if header_match:
            current_bucket = sitting
            rest = line[len(line) - len(header_match.group(1)) :].strip(" :-–,")
            if rest:
                _add_unique(sitting, _split_ocr_names(rest))
            continue

        # Explicit Standing Row 2 / Back Row
        s2_match = re.match(
            r"^(?:[rp]ow\s*3\s*[-–:.]?\s*)?(?:stand[il]ng\s*(?:[rp]ow\s*)?2|back\s*[rp]ow|rear\s*[rp]ow)\b(?:\s*[:\-–,]\s*|\s+)(.*)$",
            low,
        )
        if s2_match:
            standing_blocks_seen = max(standing_blocks_seen, 2)
            current_bucket = standing2
            rest = line[len(line) - len(s2_match.group(1)) :].strip(" :-–,")
            if rest:
                _add_unique(standing2, _split_ocr_names(rest))
            continue

        # Explicit Standing Row 1 or generic "Standing ..." (first occurrence -> standing1, second -> standing2)
        s1_match = re.match(
            r"^(?:[rp]ow\s*2\s*[-–:.]?\s*)?(?:stand[il]ng\s*(?:[rp]ow\s*)?1|middle\s*[rp]ow|stand[il]ng(?:\s*\([^)]*\))?)\b(?:\s*[:\-–,]\s*|\s+)(.*)$",
            low,
        )
        if s1_match:
            standing_blocks_seen += 1
            current_bucket = standing1 if standing_blocks_seen == 1 else standing2
            rest = line[len(line) - len(s1_match.group(1)) :].strip(" :-–,")
            if rest:
                _add_unique(current_bucket, _split_ocr_names(rest))
            continue

        if re.search(rf"\b{_RANK_PATTERN}\.?\s+[A-Z]", line, re.IGNORECASE):
            # If ranks appear before any Standing line (e.g. "Sitting:" was misread as "of"), assign to sitting
            if current_bucket is None and standing_blocks_seen == 0:
                current_bucket = sitting
            if current_bucket is not None:
                _add_unique(current_bucket, _split_ocr_names(line))
        elif ":" not in line and low not in ("of",):
            current_bucket = None

    return {
        "sittingRow": ", ".join(sitting),
        "standingRow1": ", ".join(standing1),
        "standingRow2": ", ".join(standing2),
        "sittingList": sitting,
        "standing1List": standing1,
        "standing2List": standing2,
    }


_MONTH_MAP = {
    "jan": (1, "January"),
    "feb": (2, "February"),
    "mar": (3, "March"),
    "apr": (4, "April"),
    "may": (5, "May"),
    "jun": (6, "June"),
    "jul": (7, "July"),
    "aug": (8, "August"),
    "sep": (9, "September"),
    "oct": (10, "October"),
    "nov": (11, "November"),
    "dec": (12, "December"),
}
_MONTH_NAMES = [
    "",
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
]


def _parse_date_parts(combined: str, exif_hints: Dict[str, str]) -> Tuple[str, int, str]:
    # 1. ISO YYYY-MM-DD
    iso_m = re.search(r"\b((?:19|20)\d{2})-(\d{2})-(\d{2})\b", combined)
    if iso_m:
        yr, mo, dy = int(iso_m.group(1)), int(iso_m.group(2)), int(iso_m.group(3))
        if 1 <= mo <= 12 and 1 <= dy <= 31:
            return f"{yr:04d}-{mo:02d}-{dy:02d}", yr, _MONTH_NAMES[mo]

    # 2. Range like "13 TO 26 FEB 2026" (take start date in YYYY-MM-DD + Month + Year)
    range_m = re.search(
        r"\b(\d{1,2})\s+(?:TO|-|–)\s+\d{1,2}\s+(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+((?:19|20)\d{2})\b",
        combined,
        re.IGNORECASE,
    )
    if range_m:
        dy = int(range_m.group(1))
        mo_num, mo_name = _MONTH_MAP[range_m.group(2)[:3].lower()]
        yr = int(range_m.group(3))
        return f"{yr:04d}-{mo_num:02d}-{min(max(dy, 1), 31):02d}", yr, mo_name

    # 3. Single date like "14 Nov 1984"
    single_m = re.search(
        r"\b(\d{1,2})\s+(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+((?:19|20)\d{2})\b",
        combined,
        re.IGNORECASE,
    )
    if single_m:
        dy = int(single_m.group(1))
        mo_num, mo_name = _MONTH_MAP[single_m.group(2)[:3].lower()]
        yr = int(single_m.group(3))
        return f"{yr:04d}-{mo_num:02d}-{min(max(dy, 1), 31):02d}", yr, mo_name

    # 4. EXIF DateTimeOriginal ("YYYY:MM:DD HH:MM:SS" or "YYYY-MM-DD")
    exif_dt = str(exif_hints.get("DateTimeOriginal") or exif_hints.get("DateTime") or "").strip()
    exif_m = re.search(r"\b((?:19|20)\d{2})[:\-](\d{2})[:\-](\d{2})\b", exif_dt)
    if exif_m:
        yr, mo, dy = int(exif_m.group(1)), int(exif_m.group(2)), int(exif_m.group(3))
        if 1 <= mo <= 12 and 1 <= dy <= 31:
            return f"{yr:04d}-{mo:02d}-{dy:02d}", yr, _MONTH_NAMES[mo]

    # 5. Fallback Year + Month if present
    yr_m = re.search(r"\b(19[4-9]\d|20[0-3]\d)\b", combined)
    yr_val = int(yr_m.group(1)) if yr_m else 2026
    mo_m = re.search(
        r"\b(January|February|March|April|May|June|July|August|September|October|November|December|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\b",
        combined,
        re.IGNORECASE,
    )
    mo_name = _MONTH_MAP[mo_m.group(1)[:3].lower()][1] if mo_m else ""
    return "", yr_val, mo_name


# Batch = the course number together with any suffix: ordinal (48th, 2nd, 21st, 3rd) and/or a letter
# (48A, 48-B). It may be printed after the course name ("SIGS 48TH COURSE") or before it ("48TH SIGS COURSE").
_BATCH_TOKEN = r"\d{1,4}(?:\s?(?:ST|ND|RD|TH))?(?:\s?-?\s?[A-Z](?![A-Z]))?"
_BATCH_TOKEN_RE = re.compile(rf"^(?:NO\.?\s*)?({_BATCH_TOKEN})$", re.IGNORECASE)


def _normalize_batch(token: str) -> str:
    """'48 TH' → '48th', '48 - b' → '48-B', '2ND' → '2nd'."""
    t = re.sub(r"\s+", "", token or "").strip(" -")
    m = re.match(r"^(\d{1,4})(st|nd|rd|th)?-?([A-Za-z])?$", t, re.IGNORECASE)
    if not m:
        return t
    out = m.group(1) + (m.group(2) or "").lower()
    if m.group(3):
        out += ("-" if "-" in t else "") + m.group(3).upper()
    return out


def _detect_course_designation(text: str) -> str:
    # <COURSE NAME> <NUMBER><SUFFIX> COURSE   e.g. "SIGS 48TH COURSE", "DE-48 COURSE", "SO 12A COURSE"
    m = re.search(
        rf"\b([A-Z][A-Z0-9./&()' -]{{1,60}}?\s*[- ]?{_BATCH_TOKEN}\s*COURSE)\b",
        text,
        re.IGNORECASE,
    )
    # <NUMBER><SUFFIX> <COURSE NAME> COURSE   e.g. "48TH SIGS COURSE", "2ND TES COURSE"
    m_pre = re.search(
        r"\b(\d{1,4}\s?(?:ST|ND|RD|TH)(?:\s?-?\s?[A-Z](?![A-Z]))?\s+[A-Z][A-Z./&()' -]{1,60}?\s*COURSE)\b",
        text,
        re.IGNORECASE,
    )
    hit = None
    if m and m_pre:
        hit = m if m.start() <= m_pre.start() else m_pre
    else:
        hit = m or m_pre
    if hit:
        cleaned = re.sub(r"\s+", " ", hit.group(1)).strip().upper()
        return re.sub(r"\s*-\s*", "-", cleaned)
    m2 = re.search(
        r"\b((?:DE|YO|TES|M\.?Tech|OATS|SO|SC|TG|AE|RC)\s*-?\s*\d{1,4}(?:\s?(?:st|nd|rd|th))?(?:\s*(?:Batch|Course))?)\b",
        text,
        re.IGNORECASE,
    )
    if not m2:
        return ""
    return re.sub(r"\s*-\s*", "-", re.sub(r"\s+", " ", m2.group(1))).strip()


def _split_course_and_batch(course_designation: str) -> Tuple[str, str]:
    """'SIGS 48TH COURSE' → ('SIGS', '48th'); '48TH SIGS COURSE' → ('SIGS', '48th'); 'DE-48' → ('DE', '48')."""
    raw = re.sub(r"\s+", " ", (course_designation or "")).strip()
    if not raw:
        return "", ""
    body = re.sub(r"\s*\b(?:COURSE|BATCH)\b\.?\s*$", "", raw, flags=re.IGNORECASE).strip(" -")
    # number + suffix AFTER the name
    m = re.match(rf"^([A-Za-z][A-Za-z0-9./&()' ]*?)[-\s]+(?:NO\.?\s*)?({_BATCH_TOKEN})$", body, re.IGNORECASE)
    if m:
        return m.group(1).strip(" -"), _normalize_batch(m.group(2))
    # number + suffix BEFORE the name
    m = re.match(rf"^({_BATCH_TOKEN})[-\s]+([A-Za-z][A-Za-z0-9./&()' -]*)$", body, re.IGNORECASE)
    if m and not re.fullmatch(r"\d{4}", m.group(1).strip()):
        return m.group(2).strip(" -"), _normalize_batch(m.group(1))
    return raw, ""


def _detect_faculty_or_wing(text: str) -> str:
    low = text.lower()
    if (
        "fcc&ew" in low
        or "combat communication" in low
        or "electronic warfare" in low
        or ("faculty of combat" in low and ("communication" in low or "warfare" in low))
    ):
        return "Faculty of Combat Communication & Electronic Warfare (FCC&EW)"
    if "faculty of telecom" in low or re.search(r"\bfot\b", low):
        return "Faculty of Telecom"
    if "combat engineering" in low or re.search(r"\bfoce\b", low):
        return "Faculty of Combat Engineering"
    if "information technology" in low or re.search(r"\bfoit\b", low):
        return "Faculty of Information Technology"
    if "parade" in low or "guard of honour" in low or "inspection" in low:
        return "Parade Ground"
    if "combat wing" in low or ("combat" in low and "wing" in low):
        return "Combat Wing"
    if "signal wing" in low:
        return "Signal Wing"
    fac_match = re.search(r"(Faculty of [A-Za-z &/\n]{3,70})", text, re.IGNORECASE)
    if fac_match:
        cleaned = re.sub(r"[^A-Za-z &/]", " ", fac_match.group(1))
        return re.sub(r"\s+", " ", cleaned).strip().title()
    return _site_default_wing()


def _deterministic_fallback(
    ocr_text: str,
    filename: str,
    exif_hints: Dict[str, str],
    categories: List[str],
) -> Dict[str, Any]:
    combined = f"{ocr_text}\n{filename}".strip()
    lower = combined.lower()

    capture_date, year_val, capture_month = _parse_date_parts(combined, exif_hints)

    header_course = _course_line_after_header(ocr_text)
    course_designation = (
        (_detect_course_designation(header_course) if header_course else "")
        or _detect_course_designation(combined)
        or (_clean_course_line(header_course) if header_course else "")
    )
    course_name, batch_number = _split_course_and_batch(course_designation)

    acc_match = re.search(r"\b(MCTE[- ]\d{4}[- ]\d{2,4})\b", combined, re.IGNORECASE)
    if acc_match:
        accession_id = acc_match.group(1).upper().replace(" ", "-")
    elif course_designation:
        code_slug = re.sub(r"[^A-Z0-9]+", "", course_designation)[:10]
        accession_id = f"MCTE-{year_val}-{code_slug}"
    else:
        accession_id = f"MCTE-{year_val}-0001"

    wing = _detect_faculty_or_wing(combined)

    default_cat = categories[0] if categories else "Course Portrait"
    category = default_cat
    if "course" in lower or "portrait" in lower or "batch" in lower or course_designation:
        category = "Course Portrait"
    elif "parade" in lower or "ceremon" in lower or "inspection" in lower:
        category = "Ceremonial Parade"
    elif "satcom" in lower or "satellite" in lower:
        category = "SATCOM & Engineering"
    elif "lab" in lower or "switching" in lower or "microwave" in lower:
        category = "Laboratory & Instruction"
    elif "field" in lower or "radio" in lower or "drill" in lower:
        category = "Field Communications"
    elif "clocktower" in lower or "campus" in lower or "arch" in lower:
        category = "Campus Architecture"

    lines = [ln.strip() for ln in (ocr_text or "").splitlines() if ln.strip()]
    clean_base = Path(filename).stem.replace("_", " ").replace("-", " ").strip() if filename else ""
    if course_designation:
        title = f"{course_designation} — {wing}"
    elif lines:
        title = lines[0][:90]
    else:
        title = clean_base.title() or f"MCTE Archival Plate ({year_val})"

    caption = (
        f"{course_designation + ' • ' if course_designation else ''}{wing}"
        f"{' (' + capture_date + ')' if capture_date else ''}. "
        + (" ".join(lines[:4]) if lines else "")
    ).strip()

    tags: List[str] = [wing, category]
    if "fcc&ew" in lower or "combat communication" in lower:
        tags.append("FCC&EW")
    if course_name:
        tags.append(course_name)
    if course_designation:
        tags.append(course_designation)

    named_rows = _extract_named_roll_from_ocr(ocr_text)

    return {
        "accessionId": accession_id,
        "title": title,
        "category": category,
        "wing": wing,
        "courseName": course_name,
        "batchNumber": batch_number,
        "courseDesignation": course_designation,
        "captureDate": capture_date,
        "captureMonth": capture_month,
        "year": year_val,
        "caption": caption,
        "tags": ", ".join(dict.fromkeys(t for t in tags if t)),
        "sittingRow": named_rows["sittingList"],
        "standingRow1": named_rows["standing1List"],
        "standingRow2": named_rows["standing2List"],
    }


def _split_name_and_appointment(raw_entry: str) -> Tuple[str, str]:
    clean = re.sub(r"\bLtCol\b", "Lt Col", str(raw_entry or "").strip(), flags=re.IGNORECASE)
    clean = re.sub(r"\s+", " ", clean).strip(" .")
    m = re.match(r"^(.*?)\s*\(([^)]+)\)\s*$", clean)
    if m:
        return m.group(1).strip(" ."), m.group(2).strip()
    return clean, ""


_STUDENT_PLACEHOLDER_APPTS = {
    "",
    "officer trainee",
    "student",
    "student officer",
    "trainee",
    "cadet",
    "course senior",
    "coursemate",
    "none",
    "n/a",
}


def _infer_person_role(name: str, default_role: str = "Student", appointment: str = "") -> str:
    appt_clean = (appointment or "").strip()
    appt_low = appt_clean.lower()
    if appt_clean and appt_low not in _STUDENT_PLACEHOLDER_APPTS:
        if any(kw in appt_low for kw in _STAFF_APPT_KEYWORDS):
            return "Staff"
        # Any non-student explicit appointment defaults to Staff unless clearly trainee/student
        if not any(kw in appt_low for kw in ("student", "trainee", "cadet", "course senior")):
            return "Staff"
    name_low = (name or "").lower()
    if any(
        kw in name_low
        for kw in (
            "prof.",
            "prof ",
            "dr.",
            "dr ",
            "commandant",
            "chief instructor",
            "directing staff",
        )
    ):
        return "Staff"
    return "Student"


def _infer_appointment(name: str, role: str, explicit_appt: str = "") -> str:
    if explicit_appt:
        return explicit_appt
    low = (name or "").lower()
    if "commandant" in low and "dy" not in low and "deputy" not in low:
        return "Commandant"
    if "dy comdt" in low or "deputy commandant" in low:
        return "Deputy Commandant"
    if "chief instructor" in low:
        return "Chief Instructor"
    if "prof" in low or "dr." in low or "dr " in low:
        return "Professor"
    return ""


def _to_role_cells(
    val: Any,
    default_role: str = "Student",
    default_faculty: str = "",
) -> List[Dict[str, Any]]:
    raw_items: List[Any]
    if isinstance(val, list):
        raw_items = []
        for entry in val:
            if isinstance(entry, dict):
                raw_rank = str(entry.get("rank", "")).strip()
                raw_name = str(entry.get("name", "")).strip()
                if raw_rank and raw_name and not raw_name.lower().startswith(raw_rank.lower()):
                    raw_name = f"{raw_rank} {raw_name}".strip()
                split_names = _split_ocr_names(raw_name) if raw_name else []
                if len(split_names) > 1:
                    raw_items.extend(split_names)
                else:
                    entry_copy = dict(entry)
                    entry_copy["name"] = raw_name
                    raw_items.append(entry_copy)
            else:
                raw_items.extend(_split_ocr_names(str(entry)))
    elif isinstance(val, str):
        raw_items = _split_ocr_names(val)
    else:
        raw_items = []
    cells: List[Dict[str, Any]] = []
    seen = set()
    for item in raw_items:
        if isinstance(item, dict):
            raw_name = str(item.get("name", "")).strip()
            name, parens_appt = _split_name_and_appointment(raw_name)
            explicit_appt = str(item.get("appointment", "")).strip() or parens_appt
            if explicit_appt.lower() in _STUDENT_PLACEHOLDER_APPTS and explicit_appt.lower() != "course senior":
                explicit_appt = ""
            is_junior_standing = (
                not parens_appt
                and bool(
                    re.match(
                        r"^(?:Lt\.?(?!\s*(?:Col|Gen|Cdr))|2/?Lt\.?|Capt\.?|Sub\.?(?!\s*Maj)|Nb\.?\s*Sub\.?|Hav\.?|Nk\.?|L/?Nk\.?|Sigmn)\b",
                        name,
                        re.IGNORECASE,
                    )
                )
            )
            if is_junior_standing:
                role = "Student"
                if explicit_appt and any(kw in explicit_appt.lower() for kw in _STAFF_APPT_KEYWORDS):
                    explicit_appt = ""
            elif explicit_appt:
                role = _infer_person_role(name, "Student", explicit_appt)
            else:
                # Strict rule: without a given appointment, default to Student
                role = _infer_person_role(name, "Student", "")
            appt = _infer_appointment(name, role, explicit_appt)
            fac = str(item.get("faculty", "")).strip() or default_faculty
            raw_ptags = item.get("personTags", [])
            if isinstance(raw_ptags, str):
                ptags = [t.strip() for t in raw_ptags.split(",") if t.strip()]
            elif isinstance(raw_ptags, list):
                ptags = [str(t).strip() for t in raw_ptags if str(t).strip()]
            else:
                ptags = []
        else:
            name, parens_appt = _split_name_and_appointment(str(item))
            role = _infer_person_role(name, "Student", parens_appt)
            appt = _infer_appointment(name, role, parens_appt)
            fac = default_faculty
            ptags = []
        if not name or name.lower() in seen:
            continue
        seen.add(name.lower())
        cells.append(
            {
                "name": name,
                "role": role,
                "appointment": appt,
                "faculty": fac,
                "personTags": ptags,
                "custom": {},
            }
        )
    return cells


def _normalize_fields(
    raw: Dict[str, Any],
    fallback: Dict[str, Any],
    categories: List[str],
    tag_groups_options: Optional[Dict[str, List[str]]] = None,
    source_text: str = "",
) -> Dict[str, Any]:
    tg = tag_groups_options or {}
    valid_wings = set(tg.get("wing") or []) | set(tg.get("faculty") or [])
    fb_wing = str(fallback.get("wing") or _site_default_wing()).strip()
    raw_wing = str(raw.get("wing") or "").strip()
    src_mentions_wing = bool(
        re.search(r"(?i)faculty|wing|fcc|\bfot\b|foce|foit|parade|telecom\b|warfare|guard of honour", source_text or "")
    ) if source_text else True
    # Prefer specific detected Faculty (e.g. FCC&EW) if LLM returned only generic wing
    if not src_mentions_wing:
        wing = fb_wing  # nothing printed about the wing: use the default, not an LLM guess
    elif fb_wing.startswith("Faculty of ") and raw_wing in ("", "Signal Wing", "Combat Wing"):
        wing = fb_wing
    elif raw_wing in valid_wings:
        wing = raw_wing
    elif raw_wing:
        matched_w = next((w for w in valid_wings if w.lower() == raw_wing.lower()), None)
        wing = matched_w or (fb_wing if fb_wing.startswith("Faculty of ") else raw_wing)
    else:
        wing = fb_wing

    cat = str(raw.get("category") or fallback["category"]).strip()
    if categories and cat not in categories:
        matched = next((c for c in categories if c.lower() == cat.lower()), None)
        cat = matched or fallback["category"]

    src_compact = re.sub(r"[^a-z0-9]", "", source_text.lower()) if source_text else ""

    def _is_hallucinated_course_tag(t: str) -> bool:
        if not src_compact:
            return False
        m = re.match(r"^(DE|YO|TES|RC|SIGS)[-\s]*(\d+)", t.strip(), re.IGNORECASE)
        if not m:
            return False
        code_compact = (m.group(1) + m.group(2)).lower()
        return code_compact not in src_compact

    raw_tags = raw.get("tags", fallback["tags"])
    if isinstance(raw_tags, list):
        tag_items = [str(t).strip() for t in raw_tags if str(t).strip() and not _is_hallucinated_course_tag(str(t))]
    else:
        tag_items = [t.strip() for t in str(raw_tags or "").split(",") if t.strip() and not _is_hallucinated_course_tag(t)]
    for fb_t in str(fallback.get("tags") or "").split(","):
        fb_t = fb_t.strip()
        if fb_t and fb_t not in tag_items:
            tag_items.append(fb_t)
    tags_str = ", ".join(dict.fromkeys(tag_items))

    src_low = (source_text or "").lower()

    def _in_source(val: Any) -> bool:
        """LLM values for course/date must be visible in the OCR text or filename."""
        if not src_compact:
            return True
        compact = re.sub(r"[^a-z0-9]", "", str(val or "").lower())
        return bool(compact) and compact in src_compact

    try:
        raw_year = int(raw.get("year") or 0)
    except Exception:
        raw_year = 0
    if raw_year and src_compact and str(raw_year) not in src_compact and raw_year != int(fallback["year"]):
        raw_year = 0
    try:
        year_val = int(raw_year or fallback["year"])
    except Exception:
        year_val = int(fallback["year"])

    def _row_str(val: Any) -> Any:
        if isinstance(val, list):
            return val
        txt = str(val or "").strip()
        return re.sub(
            r"^(?:sitting|standing(?:\s*[rp]ow\s*[12])?|row\s*[123])\s*[^:]*:\s*",
            "",
            txt,
            flags=re.IGNORECASE,
        ).strip()

    def _pick_richer_row(llm_val: Any, fb_list: Any) -> Any:
        llm_count = len(_to_role_cells(llm_val)) if llm_val else 0
        fb_count = len(fb_list) if isinstance(fb_list, list) else (len(_split_ocr_names(fb_list)) if isinstance(fb_list, str) and fb_list.strip() else 0)
        # Prefer LLM's spelling-corrected row when it preserved all/most detected people,
        # otherwise use deterministic OCR extraction (computed on the corrected OCR text) so no names are dropped.
        if llm_count >= fb_count and llm_count > 0:
            return llm_val
        if fb_count > 0:
            return fb_list
        return llm_val

    sitting_val = _pick_richer_row(
        _row_str(raw.get("sittingRow") or raw.get("sitting")),
        fallback.get("sittingRow"),
    )
    standing1_val = _pick_richer_row(
        _row_str(raw.get("standingRow1") or raw.get("standing1") or raw.get("standingRow")),
        fallback.get("standingRow1"),
    )
    standing2_val = _pick_richer_row(
        _row_str(raw.get("standingRow2") or raw.get("standing2")),
        fallback.get("standingRow2"),
    )

    sitting_cells = _to_role_cells(sitting_val, default_role="Student", default_faculty=wing)
    standing1_cells = _to_role_cells(standing1_val, default_role="Student", default_faculty=wing)
    standing2_cells = _to_role_cells(standing2_val, default_role="Student", default_faculty=wing)
    custom_meta = raw.get("customMetadata") if isinstance(raw.get("customMetadata"), dict) else {}

    raw_course = str(raw.get("courseName") or "").strip()
    raw_batch = str(raw.get("batchNumber") or "").strip()
    if src_compact:
        if raw_course and re.sub(r"[^a-z0-9]", "", raw_course.lower()) not in src_compact:
            raw_course = ""
        if raw_batch and re.sub(r"[^a-z0-9]", "", raw_batch.lower()) not in src_compact:
            raw_batch = ""

    if raw_course and not raw_batch:
        # The LLM left the number in the course name ("SIGS 48th") — the number+suffix is the batch.
        split_name, split_batch = _split_course_and_batch(raw_course)
        if split_batch:
            raw_course, raw_batch = split_name, split_batch
    if raw_batch:
        raw_batch = _normalize_batch(re.sub(r"(?i)^(?:batch|no\.?)\s*", "", raw_batch))
    course_name = str(fallback.get("courseName") or raw_course or "").strip()
    batch_num = str(fallback.get("batchNumber") or raw_batch or "").strip()
    raw_desig = str(raw.get("courseDesignation") or "").strip()
    if src_compact and raw_desig and (_is_hallucinated_course_tag(raw_desig) or not _in_source(raw_desig)):
        raw_desig = ""
    course_val = str(
        fallback.get("courseDesignation")
        or raw_desig
        or (" ".join(x for x in (course_name, batch_num) if x).strip())
    ).strip()
    if course_val and (not course_name or not batch_num):
        sp_c, sp_b = _split_course_and_batch(course_val)
        course_name = course_name or sp_c
        batch_num = batch_num or sp_b

    raw_date = str(raw.get("captureDate") or "").strip()
    if raw_date and src_compact:
        y_m = re.search(r"(19|20)\d{2}", raw_date)
        if not y_m or y_m.group(0) not in src_compact:
            raw_date = ""
    raw_month = str(raw.get("captureMonth") or "").strip()
    if raw_month and src_low and raw_month[:3].lower() not in src_low:
        raw_month = ""
    date_val = str(fallback.get("captureDate") or raw_date or "").strip()
    month_val = str(fallback.get("captureMonth") or raw_month or "").strip()
    if date_val:
        iso_d, parsed_y, parsed_m = _parse_date_parts(date_val, {})
        if iso_d:
            date_val = iso_d
            year_val = parsed_y
            month_val = month_val or parsed_m

    def _is_prompt_leak(val: Any) -> bool:
        low = str(val or "").strip().lower()
        return any(
            frag in low
            for frag in (
                "string like",
                "derived from",
                "best matching",
                "concise archival",
                "person name",
                "empty string",
            )
        )

    raw_acc = str(raw.get("accessionId") or "").strip()
    acc_out = fallback["accessionId"] if (not raw_acc or _is_prompt_leak(raw_acc)) else raw_acc
    raw_title = str(raw.get("title") or "").strip()
    title_out = str(
        fallback["title"]
        if (course_val or not raw_title or _is_prompt_leak(raw_title))
        else raw_title
    ).strip()
    raw_caption = str(raw.get("caption") or "").strip()
    caption_out = str(
        fallback["caption"] if (not raw_caption or _is_prompt_leak(raw_caption)) else raw_caption
    ).strip()

    return {
        "accessionId": acc_out,
        "title": title_out,
        "category": cat,
        "wing": wing,
        "courseName": course_name,
        "batchNumber": batch_num,
        "courseDesignation": course_val,
        "captureDate": date_val,
        "captureMonth": month_val,
        "year": year_val,
        "caption": caption_out,
        "tags": tags_str,
        "customMetadata": custom_meta,
        "sittingRow": ", ".join(c["name"] for c in sitting_cells),
        "standingRow1": ", ".join(c["name"] for c in standing1_cells),
        "standingRow2": ", ".join(c["name"] for c in standing2_cells),
        "namedRoll": {
            "sitting": sitting_cells,
            "standing1": standing1_cells,
            "standing2": standing2_cells,
        },
    }


# ---------------------------------------------------------------------------
# Pass 1: understand the plaque in context, then correct names & structure
# ---------------------------------------------------------------------------

_NAME_WORD_RE = re.compile(r"[A-Za-z]{2,}")
_RANK_WORDS = {
    "maj", "gen", "lt", "col", "brig", "capt", "sub", "nb", "hav", "nk", "sep", "sepoy", "sigmn", "wg", "cdr",
    "sqn", "ldr", "flt", "gp", "air", "cmde", "prof", "dr", "shri", "mr", "mrs", "ms", "rfn", "gnr", "spr", "swr", "ptr",
}


def _known_archive_people(limit: int = 250) -> List[str]:
    """Most frequent person names already catalogued in named rolls (helps correct OCR misreads)."""
    try:
        from collections import Counter

        from .models import MediaResource

        counts: Counter = Counter()
        for roll in MediaResource.objects.exclude(status="trash").values_list("named_roll", flat=True)[:3000]:
            if not isinstance(roll, dict):
                continue
            for key in ("sitting", "standing1", "standing2"):
                for cell in roll.get(key) or []:
                    name = str((cell or {}).get("name") or "").strip() if isinstance(cell, dict) else ""
                    if 3 <= len(name) <= 80:
                        counts[name] += 1
        return [n for n, _ in counts.most_common(limit)]
    except Exception:  # noqa: BLE001 - DB unavailable: correction still works without hints
        return []


def _build_context_correction_prompt(
    ocr_text: str,
    filename: str,
    known_people: List[str],
    tag_groups_options: Optional[Dict[str, List[str]]] = None,
) -> str:
    tg = tag_groups_options or {}
    faculties = sorted(set((tg.get("wing") or []) + (tg.get("faculty") or []))) or [FCC_EW_WING]
    appointments = tg.get("appointment") or ["Commandant", "Chief Instructor", "Directing Staff", "Instructor", "OC", "Course Senior"]
    known_block = (
        "People already catalogued in this archive (use ONLY to fix a clearly misread name; never add them if absent):\n"
        + "\n".join(f"- {n}" for n in known_people[:250])
        + "\n"
        if known_people
        else ""
    )
    return (
        "You are proof-reading OCR text taken from a group photograph plaque of the Military College of Telecommunication "
        "Engineering (MCTE), Mhow (MP).\n\n"
        "STEP 1 — UNDERSTAND THE CONTEXT. A plaque is laid out top to bottom as:\n"
        "  1. College name.\n"
        "  2. Course, usually right after the college name, shaped like `<COURSE NAME> <NUMBER> COURSE (<DD> TO <DD> <MON> <YYYY>)`.\n"
        "  3. Faculty / wing, shaped like `FACULTY OF <NAME>`.\n"
        "  4. Rows of people from the front: `Sitting`, then `Standing Row 1`, `Standing Row 2` (left to right). Each person = "
        "military rank + name, sometimes followed by an appointment in brackets, e.g. `Col <name> (OC, Sr Wg)`.\n"
        "OCR often garbles this: wrong letters (0/O, 1/l/I, rn/m, cl/d, vv/w), joined or split words, missing commas between "
        "people, row labels misread (`Sltting`, `of` on its own line = Sitting, `1ST RoW` = Standing Row 1), and lines out of order.\n\n"
        "STEP 2 — CORRECT. Rewrite the text as clean structured lines:\n"
        "  <college>\\n<course with dates>\\n<faculty>\\nSitting: <person>, <person>, ...\\nStanding Row 1: ...\\nStanding Row 2: ...\n"
        "RULES:\n"
        "- Fix ranks to standard forms (Lt Col, Maj Gen, Brig, Col, Maj, Capt, Lt, Sub Maj, Nb Sub, Hav, Nk, Sigmn, Wg Cdr, Sqn Ldr, Flt Lt).\n"
        "- Fix a name ONLY when the OCR letters clearly support it (character-level fixes, spacing, capitalisation, or an "
        "obvious match to a catalogued person). If unsure, keep the OCR spelling.\n"
        "- NEVER invent, add, drop, merge or reorder people. Keep every person from the OCR, in the same row and order. "
        "Split two people that OCR joined together (a new rank word starts a new person).\n"
        "- Keep appointments only when printed; standardise them (e.g. `OC, Sr Wg`, `Dy Comdt`, `CI`, `DS`).\n"
        "- Do not list the college, course or faculty as people.\n"
        "- Only output lines whose content is present in the OCR TEXT. If the OCR has no college, course or faculty line, leave it out. "
        "Never copy anything from these instructions into the output.\n"
        f"Known faculties / wings: {json.dumps(faculties)}\n"
        f"Known appointments: {json.dumps(appointments)}\n"
        f"{known_block}"
        f"Filename: {filename or 'uploaded_photo'}\n"
        f"OCR TEXT:\n\"\"\"\n{ocr_text}\n\"\"\"\n\n"
        "Return ONLY valid JSON:\n"
        "{\n"
        '  "context": "one sentence: what this plaque shows (course, faculty, dates, how many rows/people)",\n'
        '  "correctedText": "the clean structured lines described above",\n'
        '  "corrections": [{"from": "OCR text", "to": "corrected text", "reason": "max 6 words"}]\n'
        "}\n"
        "List at most 25 corrections. Keep `context` under 30 words.\n"
    )


def _name_words(text: str) -> List[str]:
    return [w.lower() for w in _NAME_WORD_RE.findall(text or "") if w.lower() not in _RANK_WORDS]


def _unsupported_names(
    raw_ocr: str, corrected_rows: Dict[str, Any], known_people: List[str]
) -> List[Tuple[str, int, str]]:
    """(row, index, name) for corrected names whose letters are not backed by the OCR text
    or by a catalogued person, i.e. names the LLM probably invented."""
    from difflib import get_close_matches

    raw_words = set(_name_words(raw_ocr))
    known_words = set(w for n in known_people for w in _name_words(n))
    pool = list(raw_words | known_words)
    out: List[Tuple[str, int, str]] = []
    for key in ("sittingRow", "standingRow1", "standingRow2"):
        for idx, name in enumerate(corrected_rows.get(key) or []):
            base = re.sub(r"\([^)]*\)", "", str(name))
            words = [w for w in _name_words(base) if len(w) >= 3]
            missing = [
                w for w in words
                if w not in raw_words and w not in known_words and not get_close_matches(w, pool, n=1, cutoff=0.72)
            ]
            if missing:
                out.append((key, idx, str(name)))
    return out


_ROW_LABELS = (("sittingRow", "Sitting"), ("standingRow1", "Standing Row 1"), ("standingRow2", "Standing Row 2"))


def _rebuild_structured_text(header_source: str, rows: Dict[str, List[str]]) -> str:
    header = [
        ln for ln in (header_source or "").splitlines()
        if ln.strip() and not re.match(r"(?i)^\s*(sitting|standing)\b", ln)
    ]
    body = [f"{label}: {', '.join(rows.get(key) or [])}" for key, label in _ROW_LABELS if rows.get(key)]
    return "\n".join(header + body)


def _context_correct_ocr(
    cleaned_ocr: str,
    filename: str,
    exif_hints: Dict[str, str],
    cat_list: List[str],
    tag_groups_options: Optional[Dict[str, List[str]]],
    configured_text_model: str,
) -> Dict[str, Any]:
    """Pass 1. Returns {'text', 'context', 'corrections', 'source', 'applied', 'note'}."""
    result: Dict[str, Any] = {"text": cleaned_ocr, "context": "", "corrections": [], "source": "", "applied": False, "note": ""}
    if len(re.sub(r"\s+", "", cleaned_ocr or "")) < 20:
        result["note"] = "Too little text for context correction."
        return result
    known_people = _known_archive_people()
    prompt = _build_context_correction_prompt(cleaned_ocr, filename, known_people, tag_groups_options)
    data, source = _query_local_ollama(prompt, configured_text_model=configured_text_model, num_predict=2000)
    if data is None:
        data, source = _query_local_lmstudio(prompt, max_tokens=2000)
    if not isinstance(data, dict):
        result["note"] = "Context correction skipped: no local LLM answered with valid JSON."
        return result
    result["source"] = source
    result["context"] = str(data.get("context") or "").strip()[:400]
    corrections = data.get("corrections") if isinstance(data.get("corrections"), list) else []
    result["corrections"] = [
        {"from": str(c.get("from", ""))[:120], "to": str(c.get("to", ""))[:120], "reason": str(c.get("reason", ""))[:120]}
        for c in corrections[:60]
        if isinstance(c, dict) and str(c.get("from", "")).strip() != str(c.get("to", "")).strip()
    ]
    corrected = str(data.get("correctedText") or "").strip()
    if len(corrected) < max(20, len(cleaned_ocr) // 3):
        result["note"] = "Correction rejected: the corrected text was too short."
        return result
    candidate = _clean_mcte_ocr_text(corrected)
    # Header lines (college / course / faculty / dates) must match something the OCR actually read
    from difflib import SequenceMatcher

    raw_lines = [re.sub(r"[^a-z0-9]", "", ln.lower()) for ln in cleaned_ocr.splitlines() if ln.strip()]
    raw_compact = "".join(raw_lines)
    kept, dropped = [], []
    for ln in candidate.splitlines():
        if re.match(r"(?i)^\s*(sitting|standing)\b", ln):
            kept.append(ln)
            continue
        comp = re.sub(r"[^a-z0-9]", "", ln.lower())
        best = max((SequenceMatcher(None, comp, r).ratio() for r in raw_lines), default=0.0)
        if comp and (comp in raw_compact or best >= 0.6):
            kept.append(ln)
        else:
            dropped.append(ln.strip())
    candidate = "\n".join(kept)
    if dropped:
        result["note"] = "Ignored lines the OCR did not contain: " + "; ".join(dropped[:3])
    before = _deterministic_fallback(cleaned_ocr, filename, exif_hints, cat_list)
    after = _deterministic_fallback(candidate, filename, exif_hints, cat_list)
    count = lambda fb: sum(len(fb.get(k) or []) for k in ("sittingRow", "standingRow1", "standingRow2"))  # noqa: E731
    if count(after) < count(before):
        result["note"] = f"Correction rejected: it dropped people ({count(before)} → {count(after)})."
        return result
    # Rows: the LLM may not invent rows that the plaque does not label
    labelled_rows = len(re.findall(r"(?im)^\s*(?:sitting|standing)\b", cleaned_ocr))
    after_rows = sum(1 for k, _ in _ROW_LABELS if after.get(k))
    before_sizes = [len(before.get(k) or []) for k, _ in _ROW_LABELS]
    if after_rows > max(labelled_rows, sum(1 for n in before_sizes if n)) and count(after) == count(before) and any(before_sizes):
        flat = [n for k, _ in _ROW_LABELS for n in (after.get(k) or [])]
        rows, pos = {}, 0
        for (k, _), size in zip(_ROW_LABELS, before_sizes):
            rows[k] = flat[pos : pos + size]
            pos += size
        candidate = _rebuild_structured_text(candidate, rows)
        after = {**after, **rows}
        result["corrections"] = [c for c in result["corrections"] if "Standing Row" not in c["to"] or "Standing Row" in c["from"]]
        result["note"] = (result["note"] + " " if result["note"] else "") + "Kept the row layout printed on the plaque (the LLM tried to add a row)."

    unsupported = _unsupported_names(cleaned_ocr, after, known_people)
    if unsupported:
        # 1) If the LLM reported the change, restore its "from" text when that text really is in the OCR
        ocr_flat = re.sub(r"\s+", " ", cleaned_ocr)
        rows = {k: list(after.get(k) or []) for k, _ in _ROW_LABELS}
        remaining = []
        for key, idx, name in unsupported:
            fix = next(
                (
                    c for c in result["corrections"]
                    if c["to"].strip() and c["to"].strip() in name and re.sub(r"\s+", " ", c["from"].strip()) in ocr_flat
                ),
                None,
            )
            if fix:
                rows[key][idx] = name.replace(fix["to"].strip(), fix["from"].strip())
                result["corrections"] = [c for c in result["corrections"] if c is not fix]
            else:
                remaining.append((key, idx, name))
        if len(remaining) < len(unsupported):
            restored = len(unsupported) - len(remaining)
            candidate = _rebuild_structured_text(candidate, rows)
            after = {**after, **rows}
            result["note"] = (result["note"] + " " if result["note"] else "") + f"Kept the OCR spelling for {restored} name(s) the LLM could not justify."
        unsupported = remaining
    if unsupported:
        rows_line_up = all(
            len(after.get(k) or []) == len(before.get(k) or []) for k, _ in _ROW_LABELS
        )
        if not rows_line_up:
            result["note"] = "Correction rejected: names not supported by the OCR text: " + ", ".join(n for _, _, n in unsupported[:5])
            return result
        # Same people per row: keep the OCR spelling for just the doubtful names
        rows = {k: list(after.get(k) or []) for k, _ in _ROW_LABELS}
        for key, idx, name in unsupported:
            original = (before.get(key) or [])[idx]
            rows[key][idx] = original
            result["corrections"] = [c for c in result["corrections"] if c["to"].strip() not in name]
        candidate = _rebuild_structured_text(candidate, rows)
        result["note"] = (result["note"] + " " if result["note"] else "") + (
            f"Kept the OCR spelling for {len(unsupported)} name(s) the LLM could not justify: "
            + ", ".join(n for _, _, n in unsupported[:5])
        )
    final_flat = re.sub(r"\s+", " ", candidate)
    result["corrections"] = [
        {**c, "from": re.sub(r"\s+", " ", c["from"]).strip(), "to": re.sub(r"\s+", " ", c["to"]).strip()}
        for c in result["corrections"]
        if re.sub(r"\s+", " ", c["to"]).strip() and re.sub(r"\s+", " ", c["to"]).strip() in final_flat
        and not re.match(r"(?i)^(sitting|standing)", re.sub(r"\s+", " ", c["to"]).strip())
    ]
    result["text"] = candidate
    result["applied"] = True
    return result


def analyze_photo_offline(
    image_url: str,
    filename: str = "",
    categories: Optional[List[str]] = None,
    tags: Optional[List[str]] = None,
    tag_groups_options: Optional[Dict[str, List[str]]] = None,
    field_configs: Optional[List[Dict[str, Any]]] = None,
    configured_text_model: str = "",
    local_file_path: str = "",
) -> Dict[str, Any]:
    """
    Runs offline OCR on the uploaded/selected photograph and uses the offline
    local LLM (Ollama / LM Studio) to populate structured editable form fields.
    """
    cat_list = categories or []
    tag_list = tags or []

    if local_file_path and os.path.isfile(local_file_path):
        file_path, should_cleanup = local_file_path, False
    else:
        file_path, should_cleanup = _resolve_local_image_path(image_url)
    ocr_text = ""
    ocr_engine = "none"
    exif_hints: Dict[str, str] = {}

    try:
        if file_path and os.path.isfile(file_path):
            exif_hints = _extract_exif_hints(file_path)
            ocr_text, ocr_engine = extract_ocr_text(file_path)
    finally:
        if should_cleanup and file_path and os.path.exists(file_path):
            try:
                os.remove(file_path)
            except OSError:
                pass

    cleaned_ocr = _clean_mcte_ocr_text(ocr_text)
    context_pass = _context_correct_ocr(
        cleaned_ocr, filename, exif_hints, cat_list, tag_groups_options, configured_text_model
    )
    pre_context_ocr = cleaned_ocr
    if context_pass["applied"]:
        cleaned_ocr = context_pass["text"]
    fallback_fields = _deterministic_fallback(cleaned_ocr, filename, exif_hints, cat_list)
    prompt = _build_llm_prompt(
        cleaned_ocr,
        filename,
        exif_hints,
        cat_list,
        tag_list,
        tag_groups_options=tag_groups_options,
        field_configs=field_configs,
    )

    llm_data, llm_source = _query_local_ollama(
        prompt, configured_text_model=configured_text_model
    )
    if llm_data is None:
        llm_data, llm_source = _query_local_lmstudio(prompt)
    if llm_data is None:
        llm_data = fallback_fields
        llm_source = "Offline Rule-Based Fallback (No local LLM daemon running)"

    raw_corrected = str(llm_data.get("correctedOcrText") or "").strip() if isinstance(llm_data, dict) else ""
    if raw_corrected and len(raw_corrected) >= max(25, len(cleaned_ocr) // 3):
        candidate_ocr = _clean_mcte_ocr_text(raw_corrected)
        corr_fb = _deterministic_fallback(candidate_ocr, filename, exif_hints, cat_list)
        # Only adopt LLM's corrected OCR text if it didn't drop people detected in raw OCR
        raw_total = sum(
            len(fallback_fields.get(k) or [])
            for k in ("sittingRow", "standingRow1", "standingRow2")
        )
        corr_total = sum(
            len(corr_fb.get(k) or [])
            for k in ("sittingRow", "standingRow1", "standingRow2")
        )
        if corr_total >= raw_total:
            final_ocr_text = candidate_ocr
            fallback_fields = corr_fb
        else:
            # Keep clean college/faculty line fixes from LLM header without dropping row names
            final_ocr_text = cleaned_ocr
    else:
        final_ocr_text = cleaned_ocr

    fields = _normalize_fields(
        llm_data,
        fallback_fields,
        cat_list,
        tag_groups_options=tag_groups_options,
        source_text=f"{pre_context_ocr}\n{cleaned_ocr}\n{final_ocr_text}\n{filename}",
    )
    college_name = str(llm_data.get("collegeName") or "").strip() if isinstance(llm_data, dict) else ""
    if not college_name and "military college of telecommunication engineering" in final_ocr_text.lower():
        college_name = "Military College of Telecommunication Engineering, Mhow (MP)"
    if college_name:
        fields["collegeName"] = college_name

    return {
        "ocrText": final_ocr_text,
        "rawOcrText": ocr_text,
        "ocrEngine": ocr_engine,
        "llmSource": llm_source,
        "contextCorrection": {
            "applied": context_pass["applied"],
            "context": context_pass["context"],
            "corrections": context_pass["corrections"] if context_pass["applied"] else [],
            "source": context_pass["source"],
            "note": context_pass["note"],
        },
        "exifHints": exif_hints,
        "fields": fields,
    }
