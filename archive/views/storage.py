"""
Unified Disk Persistence, Tag+Month Renaming, Cleanup & File Serving
for both Photographs (`data/uploads/`) and Knowledge Documents (`data/docs/`).
Supports both streaming `multipart/form-data` (`UploadedFile`) and base64 JSON payloads.
"""

from __future__ import annotations

import base64
import binascii
import calendar
import hashlib
import mimetypes
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Callable, Dict, List, Optional, Set, Tuple

from django.conf import settings
from django.core.files.uploadedfile import UploadedFile
from django.http import FileResponse, Http404, HttpRequest, HttpResponse

from ..doc_extractor import SUPPORTED_DOC_EXTENSIONS

IMAGE_EXTENSIONS: Set[str] = {"png", "jpg", "jpeg", "webp", "gif", "bmp"}
# Event videos: stored and played as-is (mp4/webm/mov play in the browser; others can be downloaded).
VIDEO_EXTENSIONS: Set[str] = {"mp4", "m4v", "webm", "mov", "mkv", "avi", "wmv", "3gp", "mpg", "mpeg"}
VIDEO_MIME: Dict[str, str] = {
    "mp4": "video/mp4",
    "m4v": "video/mp4",
    "webm": "video/webm",
    "mov": "video/quicktime",
    "mkv": "video/x-matroska",
    "avi": "video/x-msvideo",
    "wmv": "video/x-ms-wmv",
    "3gp": "video/3gpp",
    "mpg": "video/mpeg",
    "mpeg": "video/mpeg",
}
_DATA_IMG_RE = re.compile(
    r"^data:image/(png|jpeg|jpg|webp|gif|bmp);base64,([A-Za-z0-9+/=\r\n]+)$",
    re.IGNORECASE,
)
_DATA_ANY_RE = re.compile(
    r"^data:([^;]+);base64,([A-Za-z0-9+/=\r\n]+)$",
    re.IGNORECASE,
)

DOC_MIME_TO_EXT: Dict[str, str] = {
    "application/pdf": "pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
    "application/msword": "doc",
    "application/vnd.oasis.opendocument.text": "odt",
    "application/rtf": "rtf",
    "text/rtf": "rtf",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": "pptx",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "xlsx",
    "text/plain": "txt",
    "text/markdown": "md",
    "text/x-markdown": "md",
    "text/csv": "csv",
    "application/csv": "csv",
}

EXT_TO_DOC_MIME: Dict[str, str] = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "doc": "application/msword",
    "odt": "application/vnd.oasis.opendocument.text",
    "rtf": "application/rtf",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "txt": "text/plain; charset=utf-8",
    "md": "text/markdown; charset=utf-8",
    "csv": "text/csv; charset=utf-8",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "png": "image/png",
    "gif": "image/gif",
    "bmp": "image/bmp",
    "webp": "image/webp",
    "tif": "image/tiff",
    "tiff": "image/tiff",
}


def uploads_base_dir() -> Path:
    base = Path(
        getattr(
            settings,
            "ARCHIVE_UPLOADS_DIR",
            Path(settings.BASE_DIR) / "data" / "uploads",
        )
    )
    base.mkdir(parents=True, exist_ok=True)
    return base.resolve()


def docs_base_dir() -> Path:
    base = Path(
        getattr(
            settings,
            "ARCHIVE_DOCS_DIR",
            Path(settings.BASE_DIR) / "data" / "docs",
        )
    )
    base.mkdir(parents=True, exist_ok=True)
    return base.resolve()


def derive_month_name(capture_month: str = "", capture_date: str = "") -> str:
    m = str(capture_month or "").strip()
    if m:
        low = m.lower()
        for idx in range(1, 13):
            full = calendar.month_name[idx]
            abbr = calendar.month_abbr[idx]
            if low in (full.lower(), abbr.lower()):
                return full
        return m
    d = str(capture_date or "").strip()
    match = re.match(r"^(\d{4})-(\d{1,2})(?:-\d{1,2})?$", d)
    if match:
        num = int(match.group(2))
        if 1 <= num <= 12:
            return calendar.month_name[num]
    return ""


_WINDOWS_RESERVED_STEMS = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *{f"COM{i}" for i in range(1, 10)},
    *{f"LPT{i}" for i in range(1, 10)},
}


def _safe_windows_stem(stem: str) -> str:
    clean = (stem or "").strip(" .")
    if not clean:
        return "asset"
    if clean.upper() in _WINDOWS_RESERVED_STEMS:
        return f"{clean}_item"
    return clean


def _slug_part(raw: str, max_len: int = 36) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9]+", "_", str(raw or "").strip()).strip("_")
    return cleaned[:max_len].strip("_")


DEFAULT_RENAME_PATTERN = "{tag1}_{tag2}_{month}"


def _active_rename_pattern() -> str:
    """Reads Settings → Media & Naming → rename template (falls back to the default)."""
    try:
        from ..models import ArchiveSettings

        obj = ArchiveSettings.objects.filter(settings_id="default").only("rename_pattern").first()
        return (obj.rename_pattern or DEFAULT_RENAME_PATTERN).strip() if obj else DEFAULT_RENAME_PATTERN
    except Exception:
        return DEFAULT_RENAME_PATTERN


def build_tagged_stem(
    tags: Optional[List[str]] = None,
    capture_month: str = "",
    capture_date: str = "",
    accession_id: str = "",
    fallback_unique: bool = True,
) -> Tuple[str, bool]:
    tag_slugs: List[str] = []
    for raw_tag in tags or []:
        s = _slug_part(raw_tag, max_len=28)
        if s and s.lower() not in {t.lower() for t in tag_slugs}:
            tag_slugs.append(s)
        if len(tag_slugs) >= 2:
            break
    tags_part = "_".join(tag_slugs)[:44].strip("_")
    month_part = _slug_part(derive_month_name(capture_month, capture_date), max_len=16)

    pattern = _active_rename_pattern()
    if pattern and pattern != DEFAULT_RENAME_PATTERN:
        year_match = re.match(r"^(\d{4})", str(capture_date or "").strip())
        tokens = {
            "tag1": tag_slugs[0] if tag_slugs else "",
            "tag2": tag_slugs[1] if len(tag_slugs) > 1 else "",
            "month": month_part,
            "year": year_match.group(1) if year_match else "",
            "accession": re.sub(r"[^A-Za-z0-9_-]+", "-", accession_id or "").strip("-")[:48],
        }
        rendered = re.sub(
            r"\{(tag1|tag2|month|year|accession)\}",
            lambda m: tokens[m.group(1)],
            pattern,
        )
        rendered = re.sub(r"[^A-Za-z0-9_-]+", "_", rendered)
        rendered = re.sub(r"_{2,}", "_", rendered).strip("_-")[:80]
        meaningful = any(tokens[k] for k in ("tag1", "tag2", "month", "year"))
        if rendered and meaningful:
            return _safe_windows_stem(rendered), True

    if tags_part and month_part:
        return _safe_windows_stem(f"{tags_part}_{month_part}"), True
    if tags_part:
        return _safe_windows_stem(tags_part), True
    safe_acc = re.sub(r"[^A-Za-z0-9_-]+", "-", accession_id or "asset").strip("-")[:48] or "asset"
    if month_part:
        return _safe_windows_stem(f"{safe_acc}_{month_part}"), True
    if fallback_unique:
        return _safe_windows_stem(f"{safe_acc}_{uuid.uuid4().hex[:10]}"), False
    return _safe_windows_stem(safe_acc), False


def unique_target_path(
    base: Path, stem: str, ext: str, current_path: Optional[Path] = None
) -> Path:
    candidate = (base / f"{stem}.{ext}").resolve()
    if not candidate.is_relative_to(base):
        raise ValueError("Invalid upload filename.")
    if current_path is not None and candidate == current_path:
        return candidate
    if not candidate.exists():
        return candidate
    idx = 2
    while True:
        numbered = (base / f"{stem}_{idx}.{ext}").resolve()
        if not numbered.is_relative_to(base):
            raise ValueError("Invalid upload filename.")
        if (current_path is not None and numbered == current_path) or not numbered.exists():
            return numbered
        idx += 1


def is_safe_image_url(url: str) -> bool:
    u = (url or "").strip()
    if not u:
        return False
    lower = u.lower()
    if lower.startswith(("/src/assets/", "/uploads/")):
        return ".." not in u
    return bool(_DATA_IMG_RE.match(u))


def _decode_base64_payload(
    data_url: str,
    allowed_exts: Set[str],
    original_filename: str = "",
    mime_map: Optional[Dict[str, str]] = None,
) -> Tuple[bytes, str]:
    match = _DATA_ANY_RE.match((data_url or "").strip())
    if not match:
        raise ValueError("Invalid base64 asset payload.")
    mime = match.group(1).strip().lower()
    raw_b64 = re.sub(r"\s+", "", match.group(2))
    try:
        blob = base64.b64decode(raw_b64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("Corrupt base64 payload.") from exc
    if not blob:
        raise ValueError("Uploaded file is empty.")

    fn_ext = Path(original_filename or "").suffix.lstrip(".").lower()
    if fn_ext == "jpeg":
        fn_ext = "jpg"
    mapped = (mime_map or {}).get(mime, "")
    if mime.startswith("image/"):
        sub = mime.split("/", 1)[1].lower()
        mapped = "jpg" if sub == "jpeg" else sub
    ext = fn_ext if fn_ext in allowed_exts else mapped
    if ext == "jpeg":
        ext = "jpg"
    if ext not in allowed_exts:
        raise ValueError(
            f"Unsupported extension '.{fn_ext or mime}'. Allowed: {', '.join(sorted(allowed_exts))}."
        )
    return blob, ext


def persist_asset(
    *,
    base_dir: Path,
    url_prefix: str,
    allowed_exts: Set[str],
    accession_id: str,
    tags: Optional[List[str]] = None,
    capture_month: str = "",
    capture_date: str = "",
    uploaded_file: Optional[UploadedFile] = None,
    data_url: str = "",
    original_filename: str = "",
    mime_map: Optional[Dict[str, str]] = None,
) -> Tuple[str, str, str, int, str]:
    """
    Unified file saver handling BOTH streaming `UploadedFile` (`multipart/form-data`)
    and `data:` base64 strings, saving as `<Tag>_<Month>.<ext>` with collision suffixes.
    Returns `(public_url, filename, ext, byte_size, sha256_hex)`.
    """
    if uploaded_file is not None:
        raw_name = uploaded_file.name or original_filename or "upload"
        ext = Path(raw_name).suffix.lstrip(".").lower()
        if ext == "jpeg":
            ext = "jpg"
        if ext not in allowed_exts:
            ext = (mime_map or {}).get(
                (getattr(uploaded_file, "content_type", "") or "").lower(), ""
            )
        if ext not in allowed_exts:
            raise ValueError(
                f"Unsupported file extension '.{Path(raw_name).suffix.lstrip('.')}'. Allowed: {', '.join(sorted(allowed_exts))}."
            )
        stem, _ = build_tagged_stem(
            tags=tags,
            capture_month=capture_month,
            capture_date=capture_date,
            accession_id=accession_id or Path(raw_name).stem,
            fallback_unique=True,
        )
        target = unique_target_path(base_dir, stem, ext)
        hasher = hashlib.sha256()
        total_size = 0
        with open(target, "wb") as fh:
            for chunk in uploaded_file.chunks():
                fh.write(chunk)
                hasher.update(chunk)
                total_size += len(chunk)
        if total_size == 0:
            target.unlink(missing_ok=True)
            raise ValueError("Uploaded file is empty.")
        return (
            f"{url_prefix}{target.name}",
            target.name,
            ext,
            total_size,
            hasher.hexdigest(),
        )

    blob, ext = _decode_base64_payload(
        data_url=data_url,
        allowed_exts=allowed_exts,
        original_filename=original_filename,
        mime_map=mime_map,
    )
    stem, _ = build_tagged_stem(
        tags=tags,
        capture_month=capture_month,
        capture_date=capture_date,
        accession_id=accession_id or Path(original_filename or "asset").stem,
        fallback_unique=True,
    )
    target = unique_target_path(base_dir, stem, ext)
    target.write_bytes(blob)
    return (
        f"{url_prefix}{target.name}",
        target.name,
        ext,
        len(blob),
        hashlib.sha256(blob).hexdigest(),
    )


def rename_tagged_asset(
    *,
    current_url: str,
    url_prefix: str,
    base_dir: Path,
    allowed_exts: Set[str],
    accession_id: str,
    tags: Optional[List[str]] = None,
    capture_month: str = "",
    capture_date: str = "",
) -> Tuple[str, str]:
    u = (current_url or "").strip()
    if not u.startswith(url_prefix) or ".." in u:
        return u, Path(u).name if u else ""
    rel = u[len(url_prefix) :]
    current_path = (base_dir / rel).resolve()
    if not current_path.is_relative_to(base_dir) or not current_path.is_file():
        return u, current_path.name
    ext = current_path.suffix.lstrip(".").lower()
    if ext == "jpeg":
        ext = "jpg"
    if ext not in allowed_exts:
        return u, current_path.name
    stem, has_tag_or_month = build_tagged_stem(
        tags=tags,
        capture_month=capture_month,
        capture_date=capture_date,
        accession_id=accession_id,
        fallback_unique=False,
    )
    if not has_tag_or_month:
        return u, current_path.name
    if re.match(rf"^{re.escape(stem)}(?:_\d+)?\.{re.escape(ext)}$", current_path.name):
        return u, current_path.name
    target = unique_target_path(base_dir, stem, ext, current_path=current_path)
    if target == current_path:
        return u, current_path.name
    try:
        current_path.rename(target)
    except PermissionError:
        # File is busy (e.g. being downloaded right now on Windows): keep the old name for now;
        # it is renamed on the next metadata save.
        return u, current_path.name
    return f"{url_prefix}{target.name}", target.name


def cleanup_orphaned_asset(
    *,
    asset_url: str,
    url_prefix: str,
    base_dir: Path,
    still_referenced_fn: Callable[[str], bool],
) -> None:
    u = (asset_url or "").strip()
    if not u.startswith(url_prefix) or ".." in u:
        return
    if still_referenced_fn(u):
        return
    rel = u[len(url_prefix) :]
    target = (base_dir / rel).resolve()
    if target.is_relative_to(base_dir) and target.is_file():
        unlink_when_free(target)


def unlink_when_free(target: Path, attempts: int = 30, delay: float = 2.0) -> bool:
    """Deletes a file. On Windows a file that is being served/downloaded at that moment cannot be
    deleted (WinError 32); instead of failing the request, retry quietly in the background."""
    try:
        target.unlink(missing_ok=True)
        return True
    except PermissionError:
        pass

    def _retry() -> None:
        for _ in range(attempts):
            time.sleep(delay)
            try:
                target.unlink(missing_ok=True)
                return
            except PermissionError:
                continue
            except OSError:
                return

    threading.Thread(target=_retry, name=f"unlink-{target.name}", daemon=True).start()
    return False


_RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")


def _range_response(request: HttpRequest, target: Path, content_type: str) -> Optional[HttpResponse]:
    """HTTP Range support (206 Partial Content) so videos can be streamed and seeked."""
    header = (request.META.get("HTTP_RANGE") or "").strip()
    m = _RANGE_RE.match(header)
    if not m or (not m.group(1) and not m.group(2)):
        return None
    size = target.stat().st_size
    if m.group(1):
        start = int(m.group(1))
        end = int(m.group(2)) if m.group(2) else size - 1
    else:  # suffix range: last N bytes
        start = max(0, size - int(m.group(2)))
        end = size - 1
    end = min(end, size - 1)
    if start >= size or start > end:
        resp = HttpResponse(status=416)
        resp["Content-Range"] = f"bytes */{size}"
        return resp
    length = end - start + 1

    def chunks(path: Path = target, offset: int = start, remaining: int = length):
        with open(path, "rb") as fh:
            fh.seek(offset)
            while remaining > 0:
                block = fh.read(min(1024 * 1024, remaining))
                if not block:
                    break
                remaining -= len(block)
                yield block

    from django.http import StreamingHttpResponse

    resp = StreamingHttpResponse(chunks(), status=206, content_type=content_type)
    resp["Content-Range"] = f"bytes {start}-{end}/{size}"
    resp["Content-Length"] = str(length)
    resp["Accept-Ranges"] = "bytes"
    return resp


def serve_asset_response(
    *,
    base_dir: Path,
    rel_path: str,
    allowed_exts: Optional[Set[str]] = None,
    inline_exts: Optional[Set[str]] = None,
    mime_overrides: Optional[Dict[str, str]] = None,
    not_found_msg: str = "Asset not found",
    request: Optional[HttpRequest] = None,
) -> HttpResponse:
    target = (base_dir / rel_path).resolve()
    if not target.is_relative_to(base_dir) or not target.is_file():
        raise Http404(not_found_msg)
    ext = target.suffix.lstrip(".").lower()
    if allowed_exts is not None and ext not in allowed_exts:
        raise Http404(not_found_msg)
    content_type = (mime_overrides or {}).get(ext) or VIDEO_MIME.get(ext) or (
        mimetypes.guess_type(str(target))[0] or "application/octet-stream"
    )
    range_resp = _range_response(request, target, content_type) if request is not None else None
    if range_resp is not None:
        resp = range_resp
    else:
        resp = FileResponse(open(target, "rb"), content_type=content_type)
        resp["Accept-Ranges"] = "bytes"
    if inline_exts is not None:
        disp = "inline" if ext in inline_exts else "attachment"
        resp["Content-Disposition"] = f'{disp}; filename="{target.name}"'
    resp["X-Content-Type-Options"] = "nosniff"
    return resp
