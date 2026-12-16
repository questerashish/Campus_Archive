"""
WordPress-style curation endpoints (`archive/views/curation.py`):

- `GET/PATCH /api/v1/settings`               Tabbed global settings (PATCH: Admin only)
- `PATCH     /api/v1/auth/me/screen-options` Per-user Screen Options (columns, per-page, view mode)
- `POST      /api/v1/bulk`                   Bulk actions for photos & documents
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

from django.http import HttpRequest, JsonResponse

from ..curation import (
    BULK_ACTIONS,
    parse_tag_values,
    normalize_status,
    set_item_status,
    settings_payload,
    update_archive_settings,
)
from ..doc_extractor import DOC_TYPES
from ..models import (
    STATUS_DRAFT,
    STATUS_TRASH,
    AiCapabilityConfig,
    CampusUser,
    ControlledTag,
    KnowledgeDocument,
    MediaResource,
    MetadataFieldConfig,
    PhotoCategory,
    TagGroup,
)
from ..ocr_llm import analyze_photo_offline
from ..search_index import (
    delete_document_fts,
    delete_photo_fts,
    sync_document_fts,
    sync_photo_fts,
)
from ..services import record_audit_event
from ..tasks import schedule_document_indexing
from .common import auth_or_error, optional_bootstrap, parse_json_body, require_staff
from .photos import apply_photo_ocr_fields
from .storage import cleanup_orphaned_asset, docs_base_dir, uploads_base_dir
from .taxonomy import ensure_tags_and_category_exist

MAX_BULK_ITEMS = 500
MAX_BULK_OCR_PHOTOS = 25

_SCREEN_KEYS = ("columns", "perPage", "viewMode")
_SCREEN_COLUMNS = ("accession", "author", "course", "checksum", "uploader", "status", "file", "tags")


def settings_view(request: HttpRequest) -> JsonResponse:
    if request.method == "GET":
        return JsonResponse({"settings": settings_payload()})
    if request.method != "PATCH":
        return JsonResponse({"error": "METHOD_NOT_ALLOWED"}, status=405)
    actor, err = auth_or_error(request, require_admin=True)
    if err is not None:
        return err
    body = parse_json_body(request)
    payload, errors = update_archive_settings(body)
    if errors:
        return JsonResponse(
            {
                "error": "INVALID_SETTINGS",
                "message": "; ".join(f"{k}: {v}" for k, v in errors.items()),
                "fields": errors,
            },
            status=400,
        )
    record_audit_event(
        actor,
        "UPDATE_SETTINGS",
        "settings",
        f"Admin updated archive settings ({', '.join(sorted(body.keys()))}).",
    )
    return JsonResponse({"settings": payload, **optional_bootstrap(request, actor)})


@require_staff
def screen_options_view(request: HttpRequest, *, actor: CampusUser) -> JsonResponse:
    if request.method != "PATCH":
        return JsonResponse({"error": "METHOD_NOT_ALLOWED"}, status=405)
    body = parse_json_body(request)
    opts: Dict[str, Any] = dict(actor.screen_options or {})
    for screen, raw in body.items():
        if screen not in ("manage", "docs", "gallery") or not isinstance(raw, dict):
            continue
        cur = dict(opts.get(screen) or {})
        if isinstance(raw.get("columns"), list):
            cur["columns"] = [c for c in raw["columns"] if c in _SCREEN_COLUMNS]
        if "perPage" in raw:
            try:
                cur["perPage"] = max(6, min(200, int(raw["perPage"])))
            except (TypeError, ValueError):
                pass
        if raw.get("viewMode") in ("list", "grid"):
            cur["viewMode"] = raw["viewMode"]
        opts[screen] = {k: v for k, v in cur.items() if k in _SCREEN_KEYS}
    actor.screen_options = opts
    actor.save(update_fields=["screen_options"])
    return JsonResponse({"screenOptions": opts, "user": actor.to_dict()})


def _delete_photo(photo: MediaResource) -> None:
    rid, old_url, video_url = photo.resource_id, photo.image_url, photo.media_url
    photo.delete()
    delete_photo_fts(rid)
    if video_url:
        cleanup_orphaned_asset(
            asset_url=video_url,
            url_prefix="/uploads/",
            base_dir=uploads_base_dir(),
            still_referenced_fn=lambda u: MediaResource.objects.filter(media_url=u).exists(),
        )
    cleanup_orphaned_asset(
        asset_url=old_url,
        url_prefix="/uploads/",
        base_dir=uploads_base_dir(),
        still_referenced_fn=lambda u: MediaResource.objects.filter(image_url=u).exists(),
    )


def _delete_doc(doc: KnowledgeDocument) -> None:
    did, old_url = doc.doc_id, doc.file_url
    doc.delete()
    delete_document_fts(did)
    cleanup_orphaned_asset(
        asset_url=old_url,
        url_prefix="/docs/",
        base_dir=docs_base_dir(),
        still_referenced_fn=lambda u: KnowledgeDocument.objects.filter(file_url=u).exists(),
    )


def _ocr_photo(photo: MediaResource) -> None:
    tag_groups_options: Dict[str, List[str]] = {
        g.key: [
            t.canonical_label
            for t in ControlledTag.objects.filter(group_key=g.key, status="active")
        ]
        for g in TagGroup.objects.all()
    }
    cap = AiCapabilityConfig.objects.filter(capability_key="text_metadata").first()
    result = analyze_photo_offline(
        image_url=photo.image_url,
        filename=Path(photo.image_url or photo.accession_id).name,
        categories=[c.name for c in PhotoCategory.objects.all()],
        tags=[t.canonical_label for t in ControlledTag.objects.all()],
        tag_groups_options=tag_groups_options,
        field_configs=[f.to_dict() for f in MetadataFieldConfig.objects.all()],
        configured_text_model=(cap.model_adapter or "").strip() if cap else "",
    )
    fields = result.get("fields") or {}
    if isinstance(fields, dict):
        apply_photo_ocr_fields(photo, fields)


def bulk_action_view(request: HttpRequest) -> JsonResponse:
    """
    `POST /api/v1/bulk` `{kind: "photo"|"doc", ids: [...], action, value}`
    Actions: add_tags, remove_tags, set_category, set_visibility, set_status,
    trash, restore, delete_permanently (trashed items only), rescan_ocr.
    """
    if request.method != "POST":
        return JsonResponse({"error": "METHOD_NOT_ALLOWED"}, status=405)
    actor, err = auth_or_error(request)
    if err is not None:
        return err

    body = parse_json_body(request)
    kind = str(body.get("kind", "")).strip()
    action = str(body.get("action", "")).strip()
    value = body.get("value")
    ids = [str(x) for x in (body.get("ids") or []) if str(x).strip()]

    if kind not in ("photo", "doc"):
        return JsonResponse({"error": "INVALID_KIND", "message": "kind must be 'photo' or 'doc'."}, status=400)
    if action not in BULK_ACTIONS:
        return JsonResponse(
            {"error": "INVALID_ACTION", "message": f"action must be one of: {', '.join(BULK_ACTIONS)}."},
            status=400,
        )
    if not ids:
        return JsonResponse({"error": "NO_ITEMS", "message": "Select at least one item."}, status=400)
    if len(ids) > MAX_BULK_ITEMS:
        return JsonResponse(
            {"error": "TOO_MANY_ITEMS", "message": f"Bulk actions are limited to {MAX_BULK_ITEMS} items."},
            status=400,
        )
    if action == "set_visibility" and kind != "doc":
        return JsonResponse({"error": "INVALID_ACTION", "message": "Visibility applies to documents only."}, status=400)
    if action == "rescan_ocr" and kind == "photo" and len(ids) > MAX_BULK_OCR_PHOTOS:
        return JsonResponse(
            {
                "error": "TOO_MANY_ITEMS",
                "message": f"Re-run OCR is limited to {MAX_BULK_OCR_PHOTOS} photos at a time.",
            },
            status=400,
        )

    tag_vals = parse_tag_values(value) if action in ("add_tags", "remove_tags") else []
    if action in ("add_tags", "remove_tags") and not tag_vals:
        return JsonResponse({"error": "TAGS_REQUIRED", "message": "Enter at least one tag."}, status=400)
    if action == "set_status":
        status_val = normalize_status(value, "")
        if status_val not in ("draft", "pending", "published"):
            return JsonResponse(
                {"error": "INVALID_STATUS", "message": "Status must be draft, pending or published."},
                status=400,
            )
    if action == "set_category":
        cat_val = str(value or "").strip()
        if not cat_val:
            return JsonResponse({"error": "CATEGORY_REQUIRED", "message": "Choose a category."}, status=400)
        if kind == "doc" and cat_val not in DOC_TYPES:
            return JsonResponse(
                {"error": "INVALID_DOC_TYPE", "message": f"Document type must be one of: {', '.join(DOC_TYPES)}."},
                status=400,
            )
    if action == "set_visibility" and value not in (
        KnowledgeDocument.VISIBILITY_PUBLIC,
        KnowledgeDocument.VISIBILITY_STAFF_ONLY,
    ):
        return JsonResponse({"error": "INVALID_VISIBILITY", "message": "Visibility must be public or staff_only."}, status=400)

    model = MediaResource if kind == "photo" else KnowledgeDocument
    id_field = "resource_id" if kind == "photo" else "doc_id"
    items = list(model.objects.filter(**{f"{id_field}__in": ids}))

    updated: List[str] = []
    skipped: List[Dict[str, str]] = []
    found = {getattr(i, id_field) for i in items}
    skipped.extend({"id": i, "reason": "not found"} for i in ids if i not in found)

    for item in items:
        item_id = getattr(item, id_field)
        try:
            if action == "delete_permanently":
                if item.status != STATUS_TRASH:
                    skipped.append({"id": item_id, "reason": "move to Trash first"})
                    continue
                (_delete_photo if kind == "photo" else _delete_doc)(item)
                updated.append(item_id)
                continue

            if action == "add_tags":
                existing = list(item.tags or [])
                lower = {t.lower() for t in existing}
                existing.extend(t for t in tag_vals if t.lower() not in lower)
                item.tags = existing
                ensure_tags_and_category_exist("", tag_vals, "")
            elif action == "remove_tags":
                drop = {t.lower() for t in tag_vals}
                item.tags = [t for t in (item.tags or []) if t.lower() not in drop]
            elif action == "set_category":
                if kind == "photo":
                    item.category = cat_val
                    item.categories = [c for c in (item.categories or []) if c != cat_val]
                    ensure_tags_and_category_exist(cat_val, [], "")
                else:
                    item.doc_type = cat_val
            elif action == "set_visibility":
                item.visibility = value
            elif action == "set_status":
                set_item_status(item, status_val)
            elif action == "trash":
                set_item_status(item, STATUS_TRASH)
            elif action == "restore":
                if item.status != STATUS_TRASH:
                    skipped.append({"id": item_id, "reason": "not in Trash"})
                    continue
                set_item_status(item, STATUS_DRAFT)
            elif action == "rescan_ocr":
                if kind == "photo" and item.is_video:
                    skipped.append({"id": item_id, "reason": "video (no OCR)"})
                    continue
                if kind == "photo":
                    _ocr_photo(item)
                else:
                    schedule_document_indexing(item)
                    item.refresh_from_db()
            item.save()
            (sync_photo_fts if kind == "photo" else sync_document_fts)(item)
            updated.append(item_id)
        except Exception as exc:  # keep processing the rest of the batch
            skipped.append({"id": item_id, "reason": str(exc)[:160] or exc.__class__.__name__})

    label = "photo(s)" if kind == "photo" else "document(s)"
    record_audit_event(
        actor,
        f"BULK_{action.upper()}",
        ",".join(updated[:6]) + ("…" if len(updated) > 6 else ""),
        f"{actor.display_name} ran bulk '{action}' on {len(updated)} {label}"
        + (f" (value: {value})" if value not in (None, "", []) else "")
        + (f"; skipped {len(skipped)}" if skipped else "")
        + ".",
    )
    return JsonResponse(
        {
            "action": action,
            "kind": kind,
            "updated": updated,
            "skipped": skipped,
            **optional_bootstrap(request, actor),
        }
    )
