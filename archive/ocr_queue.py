"""
Background OCR queue (`archive/ocr_queue.py`).

Bulk upload can save every photograph immediately (as Draft) and leave the slow OCR + LLM extraction
to this queue. One worker thread processes the photos one at a time, oldest first, and fills each
photo's details as it finishes. The queue state lives on the photo itself
(`custom_metadata["ocrQueue"]`), so it survives server restarts: a photo left "running" by a restart
goes back to "queued" and the worker resumes on the next request.

Rules when applying results:
- never overwrite something a person changed in the meantime: only empty fields, the placeholder
  title, the default year and the default wing are replaced; tags are merged; the named roll is
  filled only if it is still empty;
- the accession ID is replaced by the OCR-based one only if it was auto-generated at upload
  (and is kept unique);
- a failure marks that photo "failed" with the reason; the queue carries on with the next one.
"""

from __future__ import annotations

import threading
import traceback
from typing import Any, Dict, List, Optional

from django.db import close_old_connections, connection

from .models import MediaResource
from .services import utc_now_iso

STATUS_QUEUED = "queued"
STATUS_RUNNING = "running"
STATUS_DONE = "done"
STATUS_FAILED = "failed"
STATUS_CANCELLED = "cancelled"

_LOCK = threading.Lock()
_WAKE = threading.Event()
_WORKER: Optional[threading.Thread] = None
_RESUMED = False


def _inline_mode() -> bool:
    """Tests run on an in-memory SQLite database that other threads cannot see: no worker thread."""
    name = str(connection.settings_dict.get("NAME") or "")
    test_name = str((connection.settings_dict.get("TEST") or {}).get("NAME") or "")
    return connection.vendor == "sqlite" and (
        ":memory:" in name or "mode=memory" in name or name.startswith("file:memorydb") or ":memory:" in test_name
    )


def _set_state(photo: MediaResource, **changes: Any) -> None:
    meta = dict(photo.custom_metadata or {})
    state = dict(meta.get("ocrQueue") or {})
    state.update(changes)
    meta["ocrQueue"] = state
    photo.custom_metadata = meta


def mark_queued(photo: MediaResource, *, batch: str = "", auto_accession: bool = True, filename: str = "") -> None:
    """Puts a freshly uploaded photo in the queue (call before/with save)."""
    meta = dict(photo.custom_metadata or {})
    meta["ocrQueue"] = {
        "status": STATUS_QUEUED,
        "queuedAt": utc_now_iso(),
        "batch": str(batch or "")[:64],
        "autoAccession": bool(auto_accession),
        "placeholderTitle": photo.title,
        "defaultYear": photo.year,
        "defaultWing": photo.wing,
        "filename": str(filename or "")[:200],
    }
    photo.custom_metadata = meta


# ------------------------------------------------------------------ processing
def _ocr_context() -> Dict[str, Any]:
    from .models import AiCapabilityConfig, ControlledTag, MetadataFieldConfig, PhotoCategory, TagGroup

    tag_groups: Dict[str, List[str]] = {}
    for g in TagGroup.objects.all():
        tag_groups[g.key] = [t.canonical_label for t in ControlledTag.objects.filter(group_key=g.key, status="active")]
    cap = AiCapabilityConfig.objects.filter(capability_key="text_metadata").first()
    return {
        "categories": [c.name for c in PhotoCategory.objects.all()],
        "tags": [t.canonical_label for t in ControlledTag.objects.all()],
        "tag_groups_options": tag_groups,
        "field_configs": [f.to_dict() for f in MetadataFieldConfig.objects.all()],
        "configured_text_model": (cap.model_adapter or "").strip() if cap else "",
    }


def _fields_to_apply(photo: MediaResource, state: Dict[str, Any], fields: Dict[str, Any]) -> Dict[str, Any]:
    """Keeps only what may be filled without overwriting a person's edits."""
    out: Dict[str, Any] = {}
    if fields.get("title") and photo.title == state.get("placeholderTitle"):
        out["title"] = fields["title"]
    simple = {
        "courseName": photo.course_name,
        "batchNumber": photo.batch_number,
        "courseDesignation": photo.course_designation,
        "captureDate": photo.capture_date,
        "captureMonth": photo.capture_month,
        "caption": photo.caption,
    }
    for key, current in simple.items():
        if fields.get(key) and not str(current or "").strip():
            out[key] = fields[key]
    if fields.get("year") and photo.year == state.get("defaultYear"):
        out["year"] = fields["year"]
    if fields.get("wing") and (not photo.wing or photo.wing == state.get("defaultWing")):
        out["wing"] = fields["wing"]
    if fields.get("category"):
        from .models import photo_content_type  # same course/event split the UI uses

        try:
            if photo_content_type(str(fields["category"])) == photo_content_type(photo.category):
                out["category"] = fields["category"]
        except Exception:
            pass
    if fields.get("tags"):
        from .views.taxonomy import normalize_tag_list

        merged = list(dict.fromkeys(list(photo.tags or []) + normalize_tag_list(fields["tags"])))
        out["tags"] = merged
    roll = photo.named_roll if isinstance(photo.named_roll, dict) else {}
    roll_empty = not any(roll.get(k) for k in ("sitting", "standing1", "standing2"))
    if roll_empty and isinstance(fields.get("namedRoll"), dict):
        out["namedRoll"] = fields["namedRoll"]
    return out


def process_photo(photo: MediaResource) -> bool:
    """Runs OCR + extraction for one queued photo and applies the result. Returns True on success."""
    from .curation import unique_accession_id
    from .ocr_llm import analyze_photo_offline
    from .search_index import sync_photo_fts
    from .views.photos import apply_photo_ocr_fields

    state = dict((photo.custom_metadata or {}).get("ocrQueue") or {})
    _set_state(photo, status=STATUS_RUNNING, startedAt=utc_now_iso(), error="")
    photo.save(update_fields=["custom_metadata"])
    try:
        ctx = _ocr_context()
        result = analyze_photo_offline(
            image_url=photo.image_url,
            filename=state.get("filename") or (photo.image_url or photo.accession_id).rsplit("/", 1)[-1],
            **ctx,
        )
        fields = (result or {}).get("fields") if isinstance(result, dict) else None
        if not isinstance(fields, dict) or not fields:
            raise RuntimeError(str((result or {}).get("message") or (result or {}).get("error") or "OCR returned nothing"))
        photo.refresh_from_db()  # pick up any edit made while OCR was running
        state = dict((photo.custom_metadata or {}).get("ocrQueue") or state)
        if state.get("status") == STATUS_CANCELLED:
            return False
        apply_photo_ocr_fields(photo, _fields_to_apply(photo, state, fields))
        if state.get("autoAccession") and fields.get("accessionId"):
            new_acc = unique_accession_id(fields["accessionId"])
            if new_acc and new_acc != photo.accession_id:
                photo.accession_id = new_acc
        cc = (result or {}).get("contextCorrection") or {}
        _set_state(
            photo,
            status=STATUS_DONE,
            finishedAt=utc_now_iso(),
            engine=str((result or {}).get("ocrEngine") or ""),
            llm=str((result or {}).get("llmSource") or ""),
            corrected=bool(cc.get("applied")),
        )
        photo.save()
        sync_photo_fts(photo)
        return True
    except Exception as exc:  # one bad photo never stops the queue
        try:
            photo.refresh_from_db()
        except Exception:
            pass
        _set_state(photo, status=STATUS_FAILED, finishedAt=utc_now_iso(), error=f"{type(exc).__name__}: {exc}"[:300])
        photo.save(update_fields=["custom_metadata"])
        traceback.print_exc()
        return False


def _next_queued() -> Optional[MediaResource]:
    return (
        MediaResource.objects.filter(custom_metadata__ocrQueue__status=STATUS_QUEUED)
        .order_by("id")
        .first()
    )


def process_queue_until_empty(limit: int = 10000) -> int:
    """Processes queued photos in the current thread (used by tests and the worker)."""
    done = 0
    for _ in range(limit):
        photo = _next_queued()
        if photo is None:
            break
        process_photo(photo)
        done += 1
    return done


def _worker_loop() -> None:
    while True:
        try:
            close_old_connections()
            photo = _next_queued()
            if photo is None:
                _WAKE.wait(timeout=30)
                _WAKE.clear()
                continue
            process_photo(photo)
        except Exception:
            traceback.print_exc()
            _WAKE.wait(timeout=10)
            _WAKE.clear()
        finally:
            close_old_connections()


def _resume_stale_running() -> None:
    """A photo left 'running' by a restart goes back to the queue."""
    for p in MediaResource.objects.filter(custom_metadata__ocrQueue__status=STATUS_RUNNING):
        _set_state(p, status=STATUS_QUEUED, resumedAt=utc_now_iso())
        p.save(update_fields=["custom_metadata"])


def ensure_worker() -> None:
    """Starts the worker thread if needed and wakes it. Cheap; safe to call on every request."""
    global _WORKER, _RESUMED
    if _inline_mode():
        return
    with _LOCK:
        if not _RESUMED:
            _RESUMED = True
            try:
                _resume_stale_running()
            except Exception:
                traceback.print_exc()
        if _WORKER is None or not _WORKER.is_alive():
            _WORKER = threading.Thread(target=_worker_loop, name="mcte-photo-ocr-queue", daemon=True)
            _WORKER.start()
    _WAKE.set()


def worker_alive() -> bool:
    return bool(_WORKER and _WORKER.is_alive())


# ------------------------------------------------------------------ status / control
def queue_summary(batch: str = "", ids: Optional[List[str]] = None, limit: int = 500) -> Dict[str, Any]:
    qs = MediaResource.objects.filter(custom_metadata__has_key="ocrQueue")
    if batch:
        qs = qs.filter(custom_metadata__ocrQueue__batch=batch)
    if ids:
        qs = qs.filter(resource_id__in=ids[:1000])
    counts = {STATUS_QUEUED: 0, STATUS_RUNNING: 0, STATUS_DONE: 0, STATUS_FAILED: 0, STATUS_CANCELLED: 0}
    items: List[Dict[str, Any]] = []
    current = None
    for p in qs.order_by("id").only("resource_id", "accession_id", "title", "custom_metadata", "course_designation")[: max(limit, 1) * 4]:
        st = (p.custom_metadata or {}).get("ocrQueue") or {}
        status = st.get("status") or STATUS_QUEUED
        counts[status] = counts.get(status, 0) + 1
        row = {
            "id": p.resource_id,
            "accessionId": p.accession_id,
            "title": p.title,
            "course": p.course_designation,
            "status": status,
            "error": st.get("error", ""),
            "filename": st.get("filename", ""),
            "finishedAt": st.get("finishedAt", ""),
        }
        if status == STATUS_RUNNING:
            current = row
        if len(items) < limit:
            items.append(row)
    pending = counts[STATUS_QUEUED] + counts[STATUS_RUNNING]
    return {
        "counts": counts,
        "total": sum(counts.values()),
        "pending": pending,
        "current": current,
        "items": items,
        "workerAlive": worker_alive() or _inline_mode(),
    }


def retry_failed(batch: str = "") -> int:
    qs = MediaResource.objects.filter(custom_metadata__ocrQueue__status=STATUS_FAILED)
    if batch:
        qs = qs.filter(custom_metadata__ocrQueue__batch=batch)
    n = 0
    for p in qs:
        _set_state(p, status=STATUS_QUEUED, error="", retriedAt=utc_now_iso())
        p.save(update_fields=["custom_metadata"])
        n += 1
    if n:
        ensure_worker()
    return n


def cancel_queued(batch: str = "") -> int:
    qs = MediaResource.objects.filter(custom_metadata__ocrQueue__status=STATUS_QUEUED)
    if batch:
        qs = qs.filter(custom_metadata__ocrQueue__batch=batch)
    n = 0
    for p in qs:
        _set_state(p, status=STATUS_CANCELLED, finishedAt=utc_now_iso())
        p.save(update_fields=["custom_metadata"])
        n += 1
    return n
