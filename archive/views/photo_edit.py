"""
Photo image editing (crop / auto-detect photo area / restore original) and the People database
(`archive/views/photo_edit.py`). Both Admins and Archive Managers may use these.

- `POST /api/v1/photos/<id>/crop`
    {"detect": true}                      → suggested crop box of the photograph itself (no edits)
    {"x":0.0,"y":0.1,"w":1.0,"h":0.6}     → crop (fractions of the current image) and save
    {"restore": true}                     → put the original (uncropped) image back
  The very first original is always kept (customMetadata.originalImageUrl) so a crop can be undone.

- `GET  /api/v1/people`                    → every person in any photo's named roll, with photo counts
- `POST /api/v1/people/rename`             → {"names": ["Old A", "Old B"], "to": "New", "appointment"?: str}
  renames (or merges) people across every photograph in one step.
"""

from __future__ import annotations

import base64
import io
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from django.db import transaction
from django.http import HttpRequest, JsonResponse

from ..models import MediaResource
from ..photo_enhance import resolve_local_photo_path
from ..search_index import sync_photo_fts
from ..services import record_audit_event
from .common import optional_bootstrap, parse_request_payload, require_staff
from .storage import IMAGE_EXTENSIONS, cleanup_orphaned_asset, persist_asset, uploads_base_dir

ROLL_ROWS = ("sitting", "standing1", "standing2")
ROW_LABELS = {"sitting": "Sitting", "standing1": "Standing Row 1", "standing2": "Standing Row 2"}


# ------------------------------------------------------------------ auto-detect the photo area
def _text_intervals(file_path: Path, height: int) -> List[Tuple[float, float]]:
    """Vertical intervals (px) covered by printed text, from the offline OCR detector."""
    try:
        from ..ocr_llm import _get_rapidocr_engine, _rapidocr_detect_items
    except Exception:
        return []
    engine = _get_rapidocr_engine()
    if engine is None:
        return []
    try:
        items = _rapidocr_detect_items(engine, str(file_path))
    except Exception:
        return []
    spans = []
    for y_mid, _x0, _x1, h, _txt in items:
        pad = h * 0.6
        spans.append((max(0.0, y_mid - h / 2 - pad), min(float(height), y_mid + h / 2 + pad)))
    spans.sort()
    merged: List[List[float]] = []
    for a, b in spans:
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return [(a, b) for a, b in merged]


def _trim_uniform_margins(img: Any, box: Tuple[int, int, int, int]) -> Tuple[int, int, int, int]:
    """Shrinks a box past plain mount/border margins (rows/columns with almost no detail)."""
    import numpy as np

    x0, y0, x1, y1 = box
    gray = np.asarray(img.convert("L").crop(box), dtype=np.float32)
    if gray.size == 0 or gray.shape[0] < 20 or gray.shape[1] < 20:
        return box
    row_std = gray.std(axis=1)
    col_std = gray.std(axis=0)
    thr_r = max(6.0, float(np.percentile(row_std, 60)) * 0.25)
    thr_c = max(6.0, float(np.percentile(col_std, 60)) * 0.25)

    def first_busy(arr, thr):
        for i, v in enumerate(arr):
            if v > thr:
                return i
        return 0

    top = first_busy(row_std, thr_r)
    bottom = len(row_std) - first_busy(row_std[::-1], thr_r)
    left = first_busy(col_std, thr_c)
    right = len(col_std) - first_busy(col_std[::-1], thr_c)
    if bottom - top < gray.shape[0] * 0.3 or right - left < gray.shape[1] * 0.3:
        return box
    return (x0 + left, y0 + top, x0 + right, y0 + bottom)


def detect_photo_region(file_path: Path) -> Dict[str, Any]:
    """Finds the photograph inside a plaque scan: the tallest band with no printed text,
    then trims plain margins. Returns fractions of the image size."""
    from PIL import Image

    with Image.open(file_path) as im:
        img = im.convert("RGB")
    w, h = img.size
    text = _text_intervals(file_path, h)
    # Gaps between text blocks (including above the first and below the last).
    gaps: List[Tuple[float, float]] = []
    cur = 0.0
    for a, b in text:
        if a > cur:
            gaps.append((cur, a))
        cur = max(cur, b)
    if cur < h:
        gaps.append((cur, float(h)))
    method = "text-free band"
    if not text or not gaps:
        gap = (0.0, float(h))
        method = "whole image"
    else:
        gap = max(gaps, key=lambda g: g[1] - g[0])
        if gap[1] - gap[0] < h * 0.2:  # text everywhere — nothing sensible to suggest
            gap = (0.0, float(h))
            method = "whole image"
    box = (0, int(gap[0]), w, int(gap[1]))
    box = _trim_uniform_margins(img, box)
    x0, y0, x1, y1 = box
    return {
        "x": round(x0 / w, 4),
        "y": round(y0 / h, 4),
        "w": round((x1 - x0) / w, 4),
        "h": round((y1 - y0) / h, 4),
        "method": method,
        "textBlocks": len(text),
        "imageWidth": w,
        "imageHeight": h,
    }


def _frac(body: Dict[str, Any], key: str, default: float) -> float:
    try:
        v = float(body.get(key, default))
    except (TypeError, ValueError):
        v = default
    return min(1.0, max(0.0, v))


@require_staff
def photo_crop_view(request: HttpRequest, photo_id: str, *, actor: Any) -> JsonResponse:
    if request.method != "POST":
        return JsonResponse({"error": "METHOD_NOT_ALLOWED"}, status=405)
    photo = MediaResource.objects.filter(resource_id=photo_id).first()
    if not photo:
        return JsonResponse({"error": "PHOTO_NOT_FOUND"}, status=404)
    if photo.is_video:
        from .videos import not_for_video_response

        return not_for_video_response()
    body = parse_request_payload(request)
    meta = dict(photo.custom_metadata or {})
    original_url = str(meta.get("originalImageUrl") or "")

    if body.get("restore"):
        if not original_url:
            return JsonResponse({"error": "NO_ORIGINAL", "message": "This photograph has not been cropped."}, status=400)
        cropped_url = photo.image_url
        photo.image_url = original_url
        meta.pop("originalImageUrl", None)
        meta.pop("cropBox", None)
        photo.custom_metadata = meta
        photo.save()
        if cropped_url != original_url:
            cleanup_orphaned_asset(
                asset_url=cropped_url,
                url_prefix="/uploads/",
                base_dir=uploads_base_dir(),
                still_referenced_fn=lambda u: MediaResource.objects.filter(image_url=u).exists()
                or MediaResource.objects.filter(custom_metadata__originalImageUrl=u).exists(),
            )
        record_audit_event(actor, "PHOTO_CROP_RESTORE", photo.accession_id, f"{actor.display_name} restored the original image of '{photo.accession_id}'.")
        return JsonResponse({"photo": photo.to_dict(), "restored": True, **optional_bootstrap(request, actor)})

    src_path = resolve_local_photo_path(photo.image_url)
    if src_path is None:
        return JsonResponse({"error": "FILE_NOT_FOUND", "message": "Photograph file not found on disk."}, status=404)

    if body.get("detect"):
        try:
            return JsonResponse({"suggestion": detect_photo_region(src_path)})
        except Exception as exc:  # pragma: no cover - defensive
            return JsonResponse({"error": "DETECT_FAILED", "message": str(exc)[:200]}, status=500)

    from PIL import Image, ImageOps

    x, y = _frac(body, "x", 0.0), _frac(body, "y", 0.0)
    cw, ch = _frac(body, "w", 1.0), _frac(body, "h", 1.0)
    with Image.open(src_path) as im:
        im = ImageOps.exif_transpose(im)
        W, H = im.size
        left, top = int(round(x * W)), int(round(y * H))
        right, bottom = min(W, int(round((x + cw) * W))), min(H, int(round((y + ch) * H)))
        if right - left < 16 or bottom - top < 16:
            return JsonResponse({"error": "CROP_TOO_SMALL", "message": "Crop area is too small."}, status=400)
        if left == 0 and top == 0 and right == W and bottom == H:
            return JsonResponse({"error": "CROP_UNCHANGED", "message": "The crop box covers the whole image."}, status=400)
        out = im.crop((left, top, right, bottom))
        fmt_ext = "png" if (im.format or "").upper() == "PNG" or out.mode in ("RGBA", "LA", "P") else "jpg"
        buf = io.BytesIO()
        if fmt_ext == "png":
            out.save(buf, format="PNG", optimize=True)
        else:
            out.convert("RGB").save(buf, format="JPEG", quality=95, subsampling=0)
    mime = "image/png" if fmt_ext == "png" else "image/jpeg"
    data_url = f"data:{mime};base64,{base64.b64encode(buf.getvalue()).decode('ascii')}"
    new_url, _, _, _, file_hash = persist_asset(
        base_dir=uploads_base_dir(),
        url_prefix="/uploads/",
        allowed_exts=IMAGE_EXTENSIONS,
        accession_id=photo.accession_id,
        tags=list(photo.tags or []),
        capture_month=photo.capture_month,
        capture_date=photo.capture_date,
        data_url=data_url,
    )
    previous_url = photo.image_url
    if not original_url:
        meta["originalImageUrl"] = previous_url  # keep the first original forever (until restored)
    meta["cropBox"] = {"x": x, "y": y, "w": cw, "h": ch}
    photo.custom_metadata = meta
    photo.image_url = new_url
    photo.original_checksum = file_hash
    photo.save()
    if original_url and previous_url not in (original_url, new_url):
        # Re-cropping a cropped image: the intermediate crop is no longer needed.
        cleanup_orphaned_asset(
            asset_url=previous_url,
            url_prefix="/uploads/",
            base_dir=uploads_base_dir(),
            still_referenced_fn=lambda u: MediaResource.objects.filter(image_url=u).exists(),
        )
    record_audit_event(
        actor, "PHOTO_CROP", photo.accession_id,
        f"{actor.display_name} cropped '{photo.accession_id}' to {right - left}x{bottom - top}px.",
    )
    return JsonResponse({"photo": photo.to_dict(), "cropped": True, "width": right - left, "height": bottom - top, **optional_bootstrap(request, actor)})


# ------------------------------------------------------------------ People database
def person_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (name or "").lower()).strip()


@require_staff
def people_collection_view(request: HttpRequest, *, actor: Any) -> JsonResponse:
    if request.method != "GET":
        return JsonResponse({"error": "METHOD_NOT_ALLOWED"}, status=405)
    people: Dict[str, Dict[str, Any]] = {}
    for p in MediaResource.objects.exclude(status="trash").only("resource_id", "accession_id", "title", "named_roll", "course_designation", "year"):
        roll = p.named_roll if isinstance(p.named_roll, dict) else {}
        for row in ROLL_ROWS:
            for idx, e in enumerate(roll.get(row) or []):
                if not isinstance(e, dict):
                    continue
                name = str(e.get("name") or "").strip()
                k = person_key(name)
                if not k:
                    continue
                rec = people.setdefault(k, {"key": k, "name": name, "variants": {}, "appointments": set(), "roles": set(), "photos": []})
                rec["variants"][name] = rec["variants"].get(name, 0) + 1
                if e.get("appointment"):
                    rec["appointments"].add(str(e["appointment"]))
                if e.get("role"):
                    rec["roles"].add(str(e["role"]))
                if len(rec["photos"]) < 200:
                    rec["photos"].append({
                        "id": p.resource_id, "accessionId": p.accession_id, "title": p.title,
                        "course": p.course_designation, "year": p.year, "row": ROW_LABELS[row], "position": idx + 1,
                    })
    out = []
    for rec in people.values():
        variants = sorted(rec["variants"].items(), key=lambda kv: -kv[1])
        out.append({
            "key": rec["key"],
            "name": variants[0][0],
            "variants": [v for v, _ in variants],
            "appointments": sorted(rec["appointments"]),
            "roles": sorted(rec["roles"]),
            "photoCount": len({ph["id"] for ph in rec["photos"]}),
            "photos": rec["photos"],
        })
    out.sort(key=lambda r: (-r["photoCount"], r["name"].lower()))
    return JsonResponse({"people": out, "count": len(out)})


@require_staff
def people_rename_view(request: HttpRequest, *, actor: Any) -> JsonResponse:
    if request.method != "POST":
        return JsonResponse({"error": "METHOD_NOT_ALLOWED"}, status=405)
    body = parse_request_payload(request)
    names = body.get("names") if isinstance(body.get("names"), list) else [body.get("name") or body.get("from") or ""]
    keys = {person_key(str(n)) for n in names[:200] if person_key(str(n))}
    new_name = re.sub(r"\s+", " ", str(body.get("to") or "")).strip()[:160]
    if not keys:
        return JsonResponse({"error": "NAMES_REQUIRED", "message": "Choose at least one person."}, status=400)
    if not new_name:
        return JsonResponse({"error": "NAME_REQUIRED", "message": "The new name cannot be empty."}, status=400)
    set_appt = "appointment" in body
    new_appt = re.sub(r"\s+", " ", str(body.get("appointment") or "")).strip()[:120]
    set_role = str(body.get("role") or "").strip().title() if body.get("role") in ("Staff", "Student", "staff", "student") else ""

    changed_photos = 0
    changed_entries = 0
    with transaction.atomic():
        for p in MediaResource.objects.select_for_update().all():
            roll = p.named_roll if isinstance(p.named_roll, dict) else {}
            touched = False
            new_roll = {}
            for row in ROLL_ROWS:
                seen = set()
                entries = []
                for e in roll.get(row) or []:
                    if isinstance(e, dict) and person_key(str(e.get("name") or "")) in keys:
                        e = {**e, "name": new_name}
                        if set_appt:
                            e["appointment"] = new_appt
                        if set_role:
                            e["role"] = set_role
                        touched = True
                        changed_entries += 1
                    k = person_key(str(e.get("name") or "")) if isinstance(e, dict) else ""
                    if k and k in seen:
                        continue  # merging two people who were both in the same row
                    seen.add(k)
                    entries.append(e)
                new_roll[row] = entries
            for extra_key, val in roll.items():
                if extra_key not in new_roll:
                    new_roll[extra_key] = val
            if touched:
                p.named_roll = new_roll
                p.save(update_fields=["named_roll"])
                sync_photo_fts(p)
                changed_photos += 1
    if changed_photos:
        record_audit_event(
            actor, "PEOPLE_RENAME", new_name,
            f"{actor.display_name} renamed {', '.join(sorted(str(n) for n in names[:5]))}{'…' if len(names) > 5 else ''} → '{new_name}' in {changed_photos} photograph(s).",
        )
    return JsonResponse({"changedPhotos": changed_photos, "changedEntries": changed_entries, "name": new_name, **optional_bootstrap(request, actor)})


# ------------------------------------------------------------------ background OCR queue
@require_staff
def ocr_queue_view(request: HttpRequest, *, actor: Any) -> JsonResponse:
    """`GET /api/v1/photos/ocr-queue?batch=<id>` progress; `POST {"action": "retry_failed"|"cancel", "batch"?}`."""
    from .. import ocr_queue

    if request.method == "GET":
        ocr_queue.ensure_worker()
        ids = [x for x in request.GET.get("ids", "").split(",") if x]
        return JsonResponse(ocr_queue.queue_summary(batch=request.GET.get("batch", "").strip(), ids=ids or None))
    if request.method == "POST":
        body = parse_request_payload(request)
        batch = str(body.get("batch") or "").strip()
        action = str(body.get("action") or "")
        if action == "retry_failed":
            n = ocr_queue.retry_failed(batch)
        elif action == "cancel":
            n = ocr_queue.cancel_queued(batch)
        else:
            return JsonResponse({"error": "INVALID_ACTION"}, status=400)
        if n:
            record_audit_event(actor, "OCR_QUEUE_" + action.upper(), batch or "all", f"{actor.display_name}: {action} on {n} photo(s).")
        return JsonResponse({"changed": n, **ocr_queue.queue_summary(batch=batch)})
    return JsonResponse({"error": "METHOD_NOT_ALLOWED"}, status=405)
