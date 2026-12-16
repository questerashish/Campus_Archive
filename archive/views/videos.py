"""
Event videos (`POST /api/v1/videos`, multipart).

Videos are only *kept and played*: no OCR, LLM, face or enhancement step ever runs on them.
Each video becomes a MediaResource with media_type="video":
  * media_url  → the video file under /uploads/
  * image_url  → a poster frame (taken ~1 s in with OpenCV, or a plain placeholder)
so every gallery, carousel and search view can show it like an event photograph.
"""

from __future__ import annotations

import hashlib
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from django.db import IntegrityError, transaction
from django.http import HttpRequest, JsonResponse

from ..curation import get_archive_settings, normalize_initial_status, unique_accession_id
from ..models import MediaResource
from ..search_index import sync_photo_fts
from ..services import record_audit_event
from .common import auth_or_error, optional_bootstrap, parse_int, parse_request_payload
from .storage import VIDEO_EXTENSIONS, derive_month_name, uploads_base_dir
from .taxonomy import ensure_tags_and_category_exist, normalize_tag_list

MAX_VIDEO_MB = 2048
NOT_FOR_VIDEO = {
    "error": "NOT_FOR_VIDEO",
    "message": "This is a video. Videos are stored and played as-is; OCR / AI tools only work on photographs.",
}


def not_for_video_response() -> JsonResponse:
    return JsonResponse(NOT_FOR_VIDEO, status=400)


def _safe_stem(name: str) -> str:
    stem = re.sub(r"[^A-Za-z0-9_-]+", "_", Path(name).stem).strip("_")[:60]
    return stem or "video"


def _save_upload(uploaded, target: Path) -> Tuple[int, str]:
    digest = hashlib.sha256()
    size = 0
    with open(target, "wb") as fh:
        for chunk in uploaded.chunks(1024 * 1024):
            fh.write(chunk)
            digest.update(chunk)
            size += len(chunk)
    return size, digest.hexdigest()


def make_video_poster(video_path: Path, poster_path: Path, label: str = "") -> Optional[float]:
    """Writes a JPEG poster frame; returns the duration in seconds when it can be read."""
    duration: Optional[float] = None
    try:
        import cv2

        cap = cv2.VideoCapture(str(video_path))
        try:
            if cap.isOpened():
                fps = cap.get(cv2.CAP_PROP_FPS) or 0
                frames = cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0
                if fps > 0 and frames > 0:
                    duration = round(frames / fps, 2)
                cap.set(cv2.CAP_PROP_POS_MSEC, 1000 if (duration or 0) > 2 else 0)
                ok, frame = cap.read()
                if not ok:
                    cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                    ok, frame = cap.read()
                if ok and frame is not None:
                    h, w = frame.shape[:2]
                    if max(h, w) > 1280:
                        scale = 1280 / max(h, w)
                        frame = cv2.resize(frame, (int(w * scale), int(h * scale)))
                    ok, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
                    if ok:
                        poster_path.write_bytes(buf.tobytes())
                        return duration
        finally:
            cap.release()
    except Exception:
        pass
    # Could not decode a frame (unusual codec): plain placeholder poster.
    from PIL import Image, ImageDraw

    img = Image.new("RGB", (960, 540), (29, 36, 28))
    draw = ImageDraw.Draw(img)
    draw.polygon([(430, 210), (430, 330), (540, 270)], fill=(235, 240, 232))
    draw.text((40, 480), (label or video_path.name)[:80], fill=(214, 220, 211))
    img.save(poster_path, "JPEG", quality=85)
    return duration


def videos_collection_view(request: HttpRequest) -> JsonResponse:
    """`POST /api/v1/videos` multipart: `file` + optional title, caption, year, captureMonth,
    courseName, batchNumber, wing, category, tags, status."""
    if request.method != "POST":
        return JsonResponse({"error": "METHOD_NOT_ALLOWED"}, status=405)
    actor, err = auth_or_error(request)
    if err is not None:
        return err

    uploaded = request.FILES.get("file")
    if uploaded is None:
        return JsonResponse({"error": "VIDEO_FILE_REQUIRED", "message": "Choose a video file to upload."}, status=400)
    ext = Path(uploaded.name or "").suffix.lstrip(".").lower()
    if ext not in VIDEO_EXTENSIONS:
        return JsonResponse(
            {"error": "INVALID_VIDEO", "message": f"'.{ext or '?'}' is not a supported video type ({', '.join(sorted(VIDEO_EXTENSIONS))})."},
            status=400,
        )
    if (uploaded.size or 0) > MAX_VIDEO_MB * 1024 * 1024:
        return JsonResponse({"error": "FILE_TOO_LARGE", "message": f"Videos can be at most {MAX_VIDEO_MB} MB."}, status=413)

    body: Dict[str, Any] = parse_request_payload(request)
    site_cfg = get_archive_settings()
    now = datetime.now(timezone.utc)
    year = parse_int(body.get("year"), 0) or now.year
    title = str(body.get("title") or "").strip() or Path(uploaded.name).stem.replace("_", " ")
    course_name = str(body.get("courseName") or "").strip()
    batch_number = str(body.get("batchNumber") or "").strip()
    wing = str(body.get("wing") or "").strip()
    category = str(body.get("category") or "").strip() or "Events"
    tags = normalize_tag_list(body.get("tags", []))
    capture_month = derive_month_name(str(body.get("captureMonth") or "").strip(), "")

    base = uploads_base_dir()
    base.mkdir(parents=True, exist_ok=True)
    stem = f"{_safe_stem(uploaded.name)}_{uuid.uuid4().hex[:8]}"
    video_path = base / f"{stem}.{ext}"
    poster_path = base / f"{stem}_poster.jpg"
    size, checksum = _save_upload(uploaded, video_path)
    duration = make_video_poster(video_path, poster_path, title)

    ensure_tags_and_category_exist(category, tags, wing)
    photo: Optional[MediaResource] = None
    for _ in range(6):
        try:
            with transaction.atomic():
                photo = MediaResource.objects.create(
                    resource_id=f"res-{uuid.uuid4().hex[:10]}",
                    accession_id=unique_accession_id(f"VID-{year}-0001"),
                    title=title[:255],
                    caption=str(body.get("caption") or "").strip(),
                    image_url=f"/uploads/{poster_path.name}",
                    category=category[:120],
                    capture_month=capture_month,
                    year=year,
                    decade=f"{(year // 10) * 10}s",
                    wing=wing[:120],
                    course_name=course_name[:80],
                    batch_number=batch_number[:64],
                    course_designation=" ".join(x for x in (course_name, batch_number) if x)[:120],
                    location=str(body.get("location") or "").strip()[:120],
                    original_checksum=checksum,
                    uploaded_by=actor.username,
                    status=normalize_initial_status(body.get("status"), site_cfg.bulk_upload_status or "draft"),
                    tags=tags,
                    named_roll={"sitting": [], "standing1": [], "standing2": []},
                    custom_metadata={},
                    media_type="video",
                    media_url=f"/uploads/{video_path.name}",
                    duration_sec=duration,
                )
            break
        except IntegrityError:
            photo = None
            continue
    if photo is None:
        video_path.unlink(missing_ok=True)
        poster_path.unlink(missing_ok=True)
        return JsonResponse({"error": "SAVE_FAILED", "message": "Could not allocate an accession number; try again."}, status=500)

    sync_photo_fts(photo)
    record_audit_event(
        actor,
        "UPLOAD_VIDEO",
        photo.accession_id,
        f"{actor.display_name} uploaded video '{photo.title}' ({uploaded.name}, {size // (1024 * 1024)} MB) — stored without AI analysis.",
    )
    return JsonResponse({"photo": photo.to_dict(), "sizeBytes": size, **optional_bootstrap(request, actor)}, status=201)
