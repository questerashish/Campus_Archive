"""
Photo Archive CRUD, Named Roll Normalization, Cross-Photo Search,
Asset Serving & Offline OCR/LLM Analysis Views (`archive/views/photos.py`).
"""

from __future__ import annotations

import base64
import json
import re
import tempfile
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

import django
from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import Http404, HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import render
from django.views.decorators.csrf import ensure_csrf_cookie

from ..models import (
    PHOTO_SYSTEM_META_KEYS,
    AiCapabilityConfig,
    ControlledTag,
    MediaResource,
    MetadataFieldConfig,
    PhotoCategory,
    TagGroup,
)
from ..curation import (
    clean_accession_id,
    get_archive_settings,
    unique_accession_id,
    normalize_initial_status,
    normalize_status,
    set_item_status,
    upload_too_large,
)
from ..ocr_llm import analyze_photo_offline
from ..photo_enhance import enhance_photo_file, resolve_local_photo_path
from ..search_index import delete_photo_fts, search_photos_fts, sync_photo_fts
from ..services import compute_sha256, ensure_archive_seeded, record_audit_event
from .common import (
    auth_or_error,
    build_bootstrap_payload,
    optional_bootstrap,
    parse_int,
    parse_request_payload,
    require_admin,
    require_staff,
    resolve_authenticated_user,
)
from .storage import (
    IMAGE_EXTENSIONS,
    VIDEO_EXTENSIONS,
    cleanup_orphaned_asset,
    derive_month_name,
    is_safe_image_url,
    persist_asset,
    rename_tagged_asset,
    serve_asset_response,
    uploads_base_dir,
)
from .taxonomy import ensure_tags_and_category_exist, normalize_tag_list


def normalize_roll_entries(raw_entries: Any, default_role: str = "Student") -> List[Dict[str, Any]]:
    def _infer_role(name: str, fallback: str) -> str:
        low = name.lower()
        if any(
            kw in low
            for kw in (
                "prof.",
                "prof ",
                "dr.",
                "dr ",
                "brig",
                "maj. gen",
                "maj gen",
                "col.",
                "col ",
                "lt. col",
                "lt col",
                "maj.",
                "maj ",
                "staff",
                "faculty",
                "instructor",
                "commandant",
            )
        ):
            return "Staff"
        if any(kw in low for kw in ("lt.", "lt ", "capt", "student", "officer trainee")):
            return "Student"
        return fallback

    results: List[Dict[str, Any]] = []
    seen = set()

    if isinstance(raw_entries, str):
        items: List[Any] = [x.strip() for x in re.split(r"[,\n]+", raw_entries) if x.strip()]
    elif isinstance(raw_entries, list):
        items = raw_entries
    else:
        items = []

    for item in items:
        if isinstance(item, dict):
            name = str(item.get("name", "")).strip()
            raw_role = str(item.get("role", "")).strip()
            role = raw_role if raw_role else _infer_role(name, default_role)
            if role.lower() == "staff":
                role = "Staff"
            elif role.lower() == "student":
                role = "Student"
            appointment = str(item.get("appointment", "")).strip()
            faculty = str(item.get("faculty", "")).strip()
            person_tags = normalize_tag_list(item.get("personTags", []))
            custom_vals = item.get("custom") if isinstance(item.get("custom"), dict) else {}
        else:
            name = str(item).strip()
            role = _infer_role(name, default_role)
            appointment = ""
            faculty = ""
            person_tags = []
            custom_vals = {}
        if not name or name.lower() in seen:
            continue
        seen.add(name.lower())
        results.append(
            {
                "name": name,
                "role": role,
                "appointment": appointment,
                "faculty": faculty,
                "personTags": person_tags,
                "custom": custom_vals,
            }
        )
    return results


def normalize_named_roll(
    raw_roll: Any, body: Optional[Dict[str, Any]] = None
) -> Dict[str, List[Dict[str, Any]]]:
    if isinstance(raw_roll, dict):
        return {
            "sitting": normalize_roll_entries(raw_roll.get("sitting", []), default_role="Student"),
            "standing1": normalize_roll_entries(raw_roll.get("standing1", []), default_role="Student"),
            "standing2": normalize_roll_entries(raw_roll.get("standing2", []), default_role="Student"),
        }
    b = body or {}
    return {
        "sitting": normalize_roll_entries(b.get("sittingRow", []), default_role="Student"),
        "standing1": normalize_roll_entries(b.get("standingRow1", []), default_role="Student"),
        "standing2": normalize_roll_entries(b.get("standingRow2", []), default_role="Student"),
    }


def serve_src_asset_view(request: HttpRequest, asset_path: str) -> HttpResponse:
    base_assets = (Path(settings.BASE_DIR) / "src" / "assets").resolve()
    return serve_asset_response(
        base_dir=base_assets,
        rel_path=asset_path,
        not_found_msg="Archival asset not found",
    )


def serve_upload_view(request: HttpRequest, upload_path: str) -> HttpResponse:
    rel_url = f"/uploads/{upload_path}"
    owners = MediaResource.objects.filter(
        Q(image_url=rel_url) | Q(custom_metadata__originalImageUrl=rel_url) | Q(media_url=rel_url)
    )
    if (
        owners.exists()
        and not owners.filter(status="published").exists()
        and not resolve_authenticated_user(request)
    ):
        raise Http404("Uploaded photo not found")
    return serve_asset_response(
        base_dir=uploads_base_dir(),
        rel_path=upload_path,
        allowed_exts=IMAGE_EXTENSIONS | VIDEO_EXTENSIONS,
        not_found_msg="Uploaded photo not found",
        request=request,
    )


@ensure_csrf_cookie
def django_portal_view(request: HttpRequest) -> HttpResponse:
    user = resolve_authenticated_user(request)
    payload = build_bootstrap_payload(user)
    safe_bootstrap_json = (
        json.dumps(payload)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
    )

    context = {
        "django_version": django.get_version(),
        "authenticated": user is not None,
        "current_user": user.to_dict() if user else None,
        "photos": payload["photos"],
        "documents": payload["documents"],
        "categories": payload["categories"],
        "tags": payload["tags"],
        "users": payload["users"],
        "audit_events": payload["auditLog"],
        "bootstrap_json": safe_bootstrap_json,
    }
    return render(request, "archive/portal.html", context)


@require_staff
def analyze_photo_view(request: HttpRequest, *, actor: Any) -> JsonResponse:
    if request.method != "POST":
        return JsonResponse({"error": "METHOD_NOT_ALLOWED"}, status=405)

    body = parse_request_payload(request)
    image_url = str(body.get("imageUrl", "")).strip()
    filename = str(body.get("filename", "")).strip()
    uploaded = request.FILES.get("file")

    temp_path = ""
    try:
        if uploaded is not None:
            filename = filename or (uploaded.name or "uploaded_photo.jpg")
            ext = Path(filename).suffix.lower() or ".jpg"
            with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as tf:
                for chunk in uploaded.chunks():
                    tf.write(chunk)
                temp_path = tf.name
        elif not image_url:
            return JsonResponse(
                {"error": "IMAGE_REQUIRED", "message": "Select or upload a photo first."},
                status=400,
            )

        categories = [c.name for c in PhotoCategory.objects.all()]
        tags = [t.canonical_label for t in ControlledTag.objects.all()]
        tag_groups_options: Dict[str, List[str]] = {}
        for g in TagGroup.objects.all():
            tag_groups_options[g.key] = [
                t.canonical_label
                for t in ControlledTag.objects.filter(group_key=g.key, status="active")
            ]
        field_configs = [f.to_dict() for f in MetadataFieldConfig.objects.all()]
        cfg_cap = AiCapabilityConfig.objects.filter(capability_key="text_metadata").first()
        configured_text_model = (cfg_cap.model_adapter or "").strip() if cfg_cap else ""
        result = analyze_photo_offline(
            image_url="" if temp_path else image_url,
            filename=filename,
            categories=categories,
            tags=tags,
            tag_groups_options=tag_groups_options,
            field_configs=field_configs,
            configured_text_model=configured_text_model,
            local_file_path=temp_path,
        )
        fields = result.get("fields") if isinstance(result, dict) else None
        if isinstance(fields, dict) and fields.get("accessionId"):
            reserved = body.get("reservedAccessionIds") if isinstance(body.get("reservedAccessionIds"), list) else []
            fields["accessionId"] = unique_accession_id(fields["accessionId"], reserved=[str(r) for r in reserved[:500]])
        return JsonResponse(result)
    finally:
        if temp_path:
            try:
                Path(temp_path).unlink(missing_ok=True)
            except OSError:
                pass


def photos_collection_view(request: HttpRequest) -> JsonResponse:
    ensure_archive_seeded()

    if request.method == "GET":
        q = request.GET.get("q", "").strip().lower()
        category = request.GET.get("category", "").strip().lower()
        wing = request.GET.get("wing", "").strip().lower()
        course = request.GET.get("course", "").strip().lower()
        batch = request.GET.get("batch", "").strip().lower()
        month_f = request.GET.get("month", "").strip().lower()
        year_f = request.GET.get("year", "").strip()
        tag = request.GET.get("tag", "").strip().lower()
        person = request.GET.get("person", "").strip().lower()
        role_f = request.GET.get("role", "").strip().lower()
        appt_f = request.GET.get("appointment", "").strip().lower()
        faculty = request.GET.get("faculty", "").strip().lower()

        qs = MediaResource.objects.all()
        viewer = resolve_authenticated_user(request)
        status_f = request.GET.get("status", "").strip().lower()
        if viewer is None:
            qs = qs.filter(status="published")
        elif status_f in ("draft", "pending", "published", "trash"):
            qs = qs.filter(status=status_f)
        elif status_f != "any":
            qs = qs.exclude(status="trash")
        if q and not (person or role_f or appt_f):
            fts_ids = search_photos_fts(q)
            if fts_ids:
                qs_fts = qs.filter(resource_id__in=fts_ids)
                if qs_fts.exists():
                    qs = qs_fts

        def _iter_roll(m_item: Dict[str, Any]):
            roll = m_item.get("namedRoll") or {}
            for row_key in ("sitting", "standing1", "standing2"):
                for entry in roll.get(row_key) or []:
                    if isinstance(entry, dict):
                        yield entry
                    else:
                        yield {
                            "name": str(entry),
                            "role": "",
                            "appointment": "",
                            "faculty": "",
                            "personTags": [],
                        }

        def _entry_text(entry: Dict[str, Any]) -> str:
            return " ".join(
                [
                    str(entry.get("name", "")),
                    str(entry.get("role", "")),
                    str(entry.get("appointment", "")),
                    str(entry.get("faculty", "")),
                    " ".join(entry.get("personTags", []) or []),
                    " ".join(str(v) for v in (entry.get("custom") or {}).values()),
                ]
            ).lower()

        def _matches_item(m_item: Dict[str, Any]) -> bool:
            if category and m_item["category"].lower() != category:
                return False
            if wing and m_item["wing"].lower() != wing:
                return False
            if course and course not in (m_item["courseDesignation"] + " " + m_item.get("courseName", "")).lower():
                return False
            if batch and batch not in m_item.get("batchNumber", "").lower():
                return False
            if month_f and m_item.get("captureMonth", "").lower() != month_f:
                return False
            if year_f and str(m_item.get("year", "")) != year_f:
                return False
            if faculty:
                fac_in_roll = any(
                    faculty in str(e.get("faculty", "")).lower() for e in _iter_roll(m_item)
                )
                if faculty not in m_item["wing"].lower() and not fac_in_roll:
                    return False
            if tag:
                tag_in_roll = any(
                    any(t.lower() == tag for t in (e.get("personTags") or []))
                    for e in _iter_roll(m_item)
                )
                if not any(t.lower() == tag for t in m_item["tags"]) and not tag_in_roll:
                    return False

            if person or role_f or appt_f:
                entries = list(_iter_roll(m_item))
                matched_cell = False
                for e in entries:
                    if person and person not in str(e.get("name", "")).lower():
                        continue
                    if role_f and str(e.get("role", "")).lower() != role_f:
                        continue
                    if appt_f and appt_f not in str(e.get("appointment", "")).lower():
                        continue
                    if q and not person:
                        photo_q = (
                            q in m_item["title"].lower()
                            or q in m_item["caption"].lower()
                            or q in m_item["accessionId"].lower()
                            or q in m_item["courseDesignation"].lower()
                            or q in m_item.get("courseName", "").lower()
                            or q in m_item.get("batchNumber", "").lower()
                            or q in m_item.get("captureMonth", "").lower()
                            or q in m_item["wing"].lower()
                            or q in m_item["category"].lower()
                            or any(q in t.lower() for t in m_item["tags"])
                            or any(q in str(v).lower() for v in (m_item.get("customMetadata") or {}).values())
                        )
                        if not photo_q and q not in _entry_text(e):
                            continue
                    matched_cell = True
                    break
                if not matched_cell:
                    return False

            if q:
                cm = m_item.get("customMetadata") or {}
                photo_hit = (
                    q in m_item["title"].lower()
                    or q in m_item["caption"].lower()
                    or q in m_item["accessionId"].lower()
                    or q in m_item["courseDesignation"].lower()
                    or q in m_item.get("courseName", "").lower()
                    or q in m_item.get("batchNumber", "").lower()
                    or q in m_item.get("captureMonth", "").lower()
                    or q in str(m_item.get("year", ""))
                    or q in m_item["wing"].lower()
                    or q in m_item["category"].lower()
                    or any(q in t.lower() for t in m_item["tags"])
                    or any(q in str(v).lower() for v in cm.values())
                    or any(q in _entry_text(e) for e in _iter_roll(m_item))
                )
                if not photo_hit:
                    return False
            return True

        items = [m.to_dict() for m in qs if _matches_item(m.to_dict())]
        return JsonResponse({"photos": items, "total": len(items)})

    if request.method == "POST":
        actor, err = auth_or_error(request)
        if err is not None:
            return err

        body = parse_request_payload(request)
        uploaded_file = request.FILES.get("file")
        site_cfg = get_archive_settings()
        too_big = upload_too_large(uploaded_file, str(body.get("imageUrl", "")))
        if too_big:
            return JsonResponse({"error": "FILE_TOO_LARGE", "message": too_big}, status=413)
        title = str(body.get("title", "")).strip()
        if not title:
            return JsonResponse(
                {"error": "TITLE_REQUIRED", "message": "Photo title is required."},
                status=400,
            )

        # Accession IDs are never duplicated: a clash auto-increments to the next free id
        # (MCTE-1999-0001 → MCTE-1999-0002, MCTE-2010-SIGS48 → MCTE-2010-SIGS48-2).
        requested_acc = clean_accession_id(body.get("accessionId", ""))
        accession_id = unique_accession_id(
            requested_acc or f"MCTE-{parse_int(body.get('year'), site_cfg.default_year or 2026)}-0001"
        )

        year_val = parse_int(body.get("year"), site_cfg.default_year or 2026)
        decade_val = f"{(year_val // 10) * 10}s"
        wing_val = (
            str(body.get("wing", "")).strip()
            if "wing" in body
            else (site_cfg.default_wing or "Faculty of Combat Communication & Electronic Warfare (FCC&EW)")
        )
        extra_categories = [
            str(c).strip() for c in (body.get("categories") or []) if str(c).strip()
        ] if isinstance(body.get("categories"), list) else []
        category_val = (
            str(body.get("category", "")).strip()
            or (extra_categories[0] if extra_categories else "")
            or "Course Portrait"
        )
        tags_list = normalize_tag_list(body.get("tags", []))
        named_roll = normalize_named_roll(body.get("namedRoll"), body)
        ensure_tags_and_category_exist(category_val, tags_list, wing_val, named_roll)

        capture_date_val = str(body.get("captureDate", "")).strip()
        capture_month_val = derive_month_name(
            str(body.get("captureMonth", "")).strip(), capture_date_val
        )

        image_url = (
            str(body.get("imageUrl", "")).strip()
            or "/src/assets/images/archive_satcom_wing_2004_1796666731523.jpg"
        )
        if uploaded_file is not None:
            try:
                image_url, _, _, _, file_hash = persist_asset(
                    base_dir=uploads_base_dir(),
                    url_prefix="/uploads/",
                    allowed_exts=IMAGE_EXTENSIONS,
                    accession_id=accession_id,
                    tags=tags_list,
                    capture_month=capture_month_val,
                    capture_date=capture_date_val,
                    uploaded_file=uploaded_file,
                )
            except ValueError as exc:
                return JsonResponse({"error": "INVALID_IMAGE_URL", "message": str(exc)}, status=400)
        else:
            if not is_safe_image_url(image_url):
                return JsonResponse(
                    {
                        "error": "INVALID_IMAGE_URL",
                        "message": "Only local archival assets or raster base64 images are allowed.",
                    },
                    status=400,
                )
            if image_url.lower().startswith("data:"):
                try:
                    image_url, _, _, _, file_hash = persist_asset(
                        base_dir=uploads_base_dir(),
                        url_prefix="/uploads/",
                        allowed_exts=IMAGE_EXTENSIONS,
                        accession_id=accession_id,
                        tags=tags_list,
                        capture_month=capture_month_val,
                        capture_date=capture_date_val,
                        data_url=image_url,
                    )
                except ValueError as exc:
                    return JsonResponse(
                        {"error": "INVALID_IMAGE_URL", "message": str(exc)},
                        status=400,
                    )
            else:
                file_hash = compute_sha256(f"{accession_id}::{title}::{image_url[:128]}")

        custom_meta = (
            {k: v for k, v in body["customMetadata"].items() if k not in PHOTO_SYSTEM_META_KEYS}
            if isinstance(body.get("customMetadata"), dict)
            else {}
        )
        course_name_val = str(body.get("courseName", "")).strip()
        batch_num_val = str(body.get("batchNumber", "")).strip()
        course_desig_val = (
            str(body.get("courseDesignation", "")).strip()
            or " ".join(x for x in (course_name_val, batch_num_val) if x).strip()
        )

        create_kwargs = dict(
            title=title,
            caption=str(body.get("caption", "")).strip(),
            image_url=image_url,
            fallback_image_url="",
            category=category_val,
            capture_date=capture_date_val,
            capture_month=capture_month_val,
            year=year_val,
            decade=decade_val,
            wing=wing_val,
            course_name=course_name_val,
            batch_number=batch_num_val,
            course_designation=course_desig_val,
            location=(
                str(body.get("location", "")).strip()
                if "location" in body
                else (site_cfg.default_location or "")
            ),
            photographer="",
            cabinet_drawer="",
            format_caption="",
            original_checksum=file_hash,
            uploaded_by=actor.username,
            status=normalize_initial_status(body.get("status"), site_cfg.default_post_status or "published"),
            categories=[c for c in extra_categories if c != category_val],
            tags=tags_list,
            named_roll=named_roll,
            custom_metadata=custom_meta,
        )
        photo = None
        for _attempt in range(6):
            try:
                with transaction.atomic():
                    photo = MediaResource.objects.create(
                        resource_id=accession_id, accession_id=accession_id, **create_kwargs
                    )
                break
            except IntegrityError:
                # Another upload claimed this id a moment ago: take the next free one.
                accession_id = unique_accession_id(accession_id, reserved=[accession_id])
        if photo is None:
            return JsonResponse(
                {"error": "ACCESSION_EXISTS", "message": "Could not allocate a free accession ID."},
                status=409,
            )
        for extra_cat in photo.categories:
            ensure_tags_and_category_exist(extra_cat, [], "")
        if body.get("ocrQueue") in (True, "true", "1", 1):
            # Bulk "upload now, OCR later": the background queue fills the details one by one.
            from ..ocr_queue import ensure_worker, mark_queued

            mark_queued(
                photo,
                batch=str(body.get("ocrBatch") or ""),
                auto_accession=not requested_acc,
                filename=str(body.get("originalFileName") or body.get("filename") or ""),
            )
            photo.save(update_fields=["custom_metadata"])
            transaction.on_commit(ensure_worker)
        sync_photo_fts(photo)

        record_audit_event(
            actor,
            "UPLOAD_PHOTO",
            photo.accession_id,
            f"{actor.display_name} ({actor.role}) uploaded '{photo.title}' in category '{photo.category}'.",
        )
        resp_body = {"photo": photo.to_dict(), **optional_bootstrap(request, actor)}
        if requested_acc and requested_acc != photo.accession_id:
            resp_body["accessionAdjusted"] = {"requested": requested_acc, "assigned": photo.accession_id}
        return JsonResponse(resp_body, status=201)

    return JsonResponse({"error": "METHOD_NOT_ALLOWED"}, status=405)


def photo_detail_view(request: HttpRequest, photo_id: str) -> JsonResponse:
    photo = MediaResource.objects.filter(resource_id=photo_id).first()
    if not photo:
        return JsonResponse({"error": "PHOTO_NOT_FOUND"}, status=404)

    if request.method == "GET":
        if photo.status != "published" and not resolve_authenticated_user(request):
            return JsonResponse({"error": "PHOTO_NOT_FOUND"}, status=404)
        return JsonResponse({"photo": photo.to_dict()})

    actor, err = auth_or_error(request)
    if err is not None:
        return err

    if request.method == "PATCH":
        body = parse_request_payload(request)
        if "title" in body and str(body["title"]).strip():
            photo.title = str(body["title"]).strip()
        if "caption" in body:
            photo.caption = str(body["caption"]).strip()
        if "category" in body and str(body["category"]).strip():
            photo.category = str(body["category"]).strip()
        if "wing" in body:
            photo.wing = str(body["wing"]).strip()
        if "location" in body:
            photo.location = str(body["location"]).strip()
        if "courseName" in body:
            photo.course_name = str(body["courseName"]).strip()
        if "batchNumber" in body:
            photo.batch_number = str(body["batchNumber"]).strip()
        if "courseDesignation" in body:
            photo.course_designation = str(body["courseDesignation"]).strip()
        elif "courseName" in body or "batchNumber" in body:
            photo.course_designation = " ".join(
                x for x in (photo.course_name, photo.batch_number) if x
            ).strip()
        if "captureDate" in body:
            photo.capture_date = str(body["captureDate"]).strip()
        if "captureMonth" in body:
            photo.capture_month = derive_month_name(
                str(body["captureMonth"]).strip(), photo.capture_date
            )
        elif "captureDate" in body and not photo.capture_month:
            photo.capture_month = derive_month_name("", photo.capture_date)
        if "year" in body and body["year"]:
            photo.year = parse_int(body["year"], photo.year)
            photo.decade = f"{(photo.year // 10) * 10}s"
        if "tags" in body:
            photo.tags = normalize_tag_list(body["tags"])
        if "namedRoll" in body and isinstance(body["namedRoll"], dict):
            photo.named_roll = normalize_named_roll(body["namedRoll"])
        if "customMetadata" in body and isinstance(body["customMetadata"], dict):
            kept = {k: v for k, v in (photo.custom_metadata or {}).items() if k in PHOTO_SYSTEM_META_KEYS}
            user_meta = {k: v for k, v in body["customMetadata"].items() if k not in PHOTO_SYSTEM_META_KEYS}
            photo.custom_metadata = {**user_meta, **kept}
        if "status" in body:
            set_item_status(photo, normalize_status(body["status"], photo.status or "published"))
        if "categories" in body and isinstance(body["categories"], list):
            cats = [str(c).strip() for c in body["categories"] if str(c).strip()]
            cats = list(dict.fromkeys(cats))
            if cats and "category" not in body:
                photo.category = cats[0]
            photo.categories = [c for c in cats if c != photo.category]
            for extra_cat in photo.categories:
                ensure_tags_and_category_exist(extra_cat, [], "")

        if "imageUrl" in body and str(body["imageUrl"]).strip():
            cand_url = str(body["imageUrl"]).strip()
            if not is_safe_image_url(cand_url):
                return JsonResponse(
                    {
                        "error": "INVALID_IMAGE_URL",
                        "message": "Only local archival assets or raster base64 images are allowed.",
                    },
                    status=400,
                )
            old_url = photo.image_url
            if cand_url.lower().startswith("data:"):
                try:
                    cand_url, _, _, _, _ = persist_asset(
                        base_dir=uploads_base_dir(),
                        url_prefix="/uploads/",
                        allowed_exts=IMAGE_EXTENSIONS,
                        accession_id=photo.accession_id,
                        tags=photo.tags,
                        capture_month=photo.capture_month,
                        capture_date=photo.capture_date,
                        data_url=cand_url,
                    )
                except ValueError as exc:
                    return JsonResponse(
                        {"error": "INVALID_IMAGE_URL", "message": str(exc)},
                        status=400,
                    )
            photo.image_url = cand_url
            if old_url != cand_url:
                cleanup_orphaned_asset(
                    asset_url=old_url,
                    url_prefix="/uploads/",
                    base_dir=uploads_base_dir(),
                    still_referenced_fn=lambda u: MediaResource.objects.filter(image_url=u)
                    .exclude(resource_id=photo.resource_id)
                    .exists(),
                )
        elif "tags" in body or "captureMonth" in body or "captureDate" in body:
            photo.image_url, _ = rename_tagged_asset(
                current_url=photo.image_url,
                url_prefix="/uploads/",
                base_dir=uploads_base_dir(),
                allowed_exts=IMAGE_EXTENSIONS,
                accession_id=photo.accession_id,
                tags=photo.tags,
                capture_month=photo.capture_month,
                capture_date=photo.capture_date,
            )

        ensure_tags_and_category_exist(
            photo.category, photo.tags, photo.wing, photo.named_roll
        )
        photo.save()
        sync_photo_fts(photo)

        record_audit_event(
            actor,
            "UPDATE_PHOTO_METADATA",
            photo.accession_id,
            f"{actor.display_name} ({actor.role}) updated metadata/tags/category on '{photo.accession_id}'.",
        )
        return JsonResponse({"photo": photo.to_dict(), **optional_bootstrap(request, actor)})

    if request.method == "DELETE":
        acc = photo.accession_id
        rid = photo.resource_id
        old_url = photo.image_url
        photo.delete()  # Cascades DetectedFaceRecord + AiInferenceJob via ForeignKey
        delete_photo_fts(rid)
        cleanup_orphaned_asset(
            asset_url=old_url,
            url_prefix="/uploads/",
            base_dir=uploads_base_dir(),
            still_referenced_fn=lambda u: MediaResource.objects.filter(image_url=u).exists(),
        )
        record_audit_event(
            actor,
            "DELETE_PHOTO",
            acc,
            f"{actor.display_name} ({actor.role}) deleted photo '{acc}'.",
        )
        return JsonResponse({"deleted": acc, **optional_bootstrap(request, actor)})

    return JsonResponse({"error": "METHOD_NOT_ALLOWED"}, status=405)


def apply_photo_ocr_fields(photo: MediaResource, fields: Dict[str, Any]) -> None:
    """Applies non-empty OCR/LLM-extracted fields to a photo (used by rescan & bulk rescan)."""
    if fields.get("title"):
        photo.title = str(fields["title"]).strip()
    if fields.get("category"):
        photo.category = str(fields["category"]).strip()
    if fields.get("wing"):
        photo.wing = str(fields["wing"]).strip()
    if fields.get("courseName"):
        photo.course_name = str(fields["courseName"]).strip()
    if fields.get("batchNumber"):
        photo.batch_number = str(fields["batchNumber"]).strip()
    if fields.get("courseDesignation") or fields.get("courseName") or fields.get("batchNumber"):
        photo.course_designation = (
            str(fields.get("courseDesignation") or "").strip()
            or " ".join(x for x in (photo.course_name, photo.batch_number) if x).strip()
        )
    if fields.get("captureDate"):
        photo.capture_date = str(fields["captureDate"]).strip()
    if fields.get("captureMonth") or fields.get("captureDate"):
        photo.capture_month = derive_month_name(
            str(fields.get("captureMonth") or "").strip(), photo.capture_date
        )
    if fields.get("year"):
        photo.year = parse_int(fields["year"], photo.year)
        photo.decade = f"{(photo.year // 10) * 10}s"
    if fields.get("caption"):
        photo.caption = str(fields["caption"]).strip()
    if fields.get("tags"):
        photo.tags = normalize_tag_list(fields["tags"])
    if isinstance(fields.get("namedRoll"), dict):
        photo.named_roll = normalize_named_roll(fields["namedRoll"])
    ensure_tags_and_category_exist(photo.category, photo.tags, photo.wing, photo.named_roll)
    photo.image_url, _ = rename_tagged_asset(
        current_url=photo.image_url,
        url_prefix="/uploads/",
        base_dir=uploads_base_dir(),
        allowed_exts=IMAGE_EXTENSIONS,
        accession_id=photo.accession_id,
        tags=photo.tags,
        capture_month=photo.capture_month,
        capture_date=photo.capture_date,
    )


@require_staff
def photo_rescan_ocr_view(
    request: HttpRequest, photo_id: str, *, actor: Any
) -> JsonResponse:
    """
    `POST /api/v1/photos/<photo_id>/rescan-ocr`
    Re-runs offline RapidOCR + configured Ollama LLM extraction on an existing
    saved photograph. If `apply=true`, applies non-empty extracted metadata/namedRoll directly.
    """
    if request.method != "POST":
        return JsonResponse({"error": "METHOD_NOT_ALLOWED"}, status=405)

    photo = MediaResource.objects.filter(resource_id=photo_id).first()
    if not photo:
        return JsonResponse({"error": "PHOTO_NOT_FOUND"}, status=404)
    if photo.is_video:
        from .videos import not_for_video_response

        return not_for_video_response()

    body = parse_request_payload(request)
    apply_changes = bool(body.get("apply", False))

    categories = [c.name for c in PhotoCategory.objects.all()]
    tags = [t.canonical_label for t in ControlledTag.objects.all()]
    tag_groups_options: Dict[str, List[str]] = {}
    for g in TagGroup.objects.all():
        tag_groups_options[g.key] = [
            t.canonical_label
            for t in ControlledTag.objects.filter(group_key=g.key, status="active")
        ]
    field_configs = [f.to_dict() for f in MetadataFieldConfig.objects.all()]
    cfg_cap = AiCapabilityConfig.objects.filter(capability_key="text_metadata").first()
    configured_text_model = (cfg_cap.model_adapter or "").strip() if cfg_cap else ""

    result = analyze_photo_offline(
        image_url=photo.image_url,
        filename=Path(photo.image_url or photo.accession_id).name,
        categories=categories,
        tags=tags,
        tag_groups_options=tag_groups_options,
        field_configs=field_configs,
        configured_text_model=configured_text_model,
    )
    fields = result.get("fields") or {}

    if apply_changes and isinstance(fields, dict):
        apply_photo_ocr_fields(photo, fields)
        photo.save()
        sync_photo_fts(photo)
        record_audit_event(
            actor,
            "RESCAN_PHOTO_OCR",
            photo.accession_id,
            f"{actor.display_name} rescanned OCR on '{photo.accession_id}' ({result.get('ocrEngine', '')}).",
        )

    return JsonResponse(
        {
            **result,
            "applied": apply_changes,
            "photo": photo.to_dict(),
            **(optional_bootstrap(request, actor) if apply_changes else {}),
        }
    )


@require_admin
def photo_enhance_view(request: HttpRequest, photo_id: str, *, actor: Any) -> JsonResponse:
    """
    `POST /api/v1/photos/<photo_id>/enhance` (Admin Only)
    Runs offline Pillow + OpenCV photo enhancement/upscaling and returns a preview
    data URL (`apply=False`) or persists replacing/copying the photograph (`apply=True`).
    """
    if request.method != "POST":
        return JsonResponse({"error": "METHOD_NOT_ALLOWED"}, status=405)

    photo = MediaResource.objects.filter(resource_id=photo_id).first()
    if not photo:
        return JsonResponse({"error": "PHOTO_NOT_FOUND"}, status=404)
    if photo.is_video:
        from .videos import not_for_video_response

        return not_for_video_response()

    src_path = resolve_local_photo_path(photo.image_url)
    if src_path is None:
        return JsonResponse(
            {"error": "FILE_NOT_FOUND", "message": "Source photograph file not found on disk."},
            status=404,
        )

    body = parse_request_payload(request)
    apply_changes = bool(body.get("apply", False))
    mode = str(body.get("mode", "replace")).strip().lower()
    if mode not in ("replace", "copy"):
        mode = "replace"

    raw_bytes, out_ext, meta = enhance_photo_file(src_path, body)
    mime = "image/png" if out_ext == "png" else "image/jpeg"
    data_url = f"data:{mime};base64,{base64.b64encode(raw_bytes).decode('ascii')}"

    if not apply_changes:
        return JsonResponse({"applied": False, "dataUrl": data_url, **meta})

    if mode == "copy":
        new_acc = f"{photo.accession_id}-ENH-{uuid.uuid4().hex[:3].upper()}"
        new_url, _, _, _, file_hash = persist_asset(
            base_dir=uploads_base_dir(),
            url_prefix="/uploads/",
            allowed_exts=IMAGE_EXTENSIONS,
            accession_id=new_acc,
            tags=list(photo.tags or []),
            capture_month=photo.capture_month,
            capture_date=photo.capture_date,
            data_url=data_url,
        )
        new_photo = MediaResource.objects.create(
            resource_id=new_acc,
            accession_id=new_acc,
            title=f"{photo.title} (Enhanced)"[:255],
            caption=photo.caption,
            image_url=new_url,
            fallback_image_url=photo.fallback_image_url,
            category=photo.category,
            capture_date=photo.capture_date,
            capture_month=photo.capture_month,
            year=photo.year,
            decade=photo.decade,
            wing=photo.wing,
            course_name=photo.course_name,
            batch_number=photo.batch_number,
            course_designation=photo.course_designation,
            location=photo.location,
            photographer=photo.photographer,
            cabinet_drawer=photo.cabinet_drawer,
            format_caption=photo.format_caption,
            original_checksum=file_hash,
            uploaded_by=actor.username,
            tags=list(photo.tags or []),
            named_roll=dict(photo.named_roll or {}),
            custom_metadata=dict(photo.custom_metadata or {}),
        )
        sync_photo_fts(new_photo)
        record_audit_event(
            actor,
            "ENHANCE_PHOTO_COPY",
            new_photo.accession_id,
            f"Admin '{actor.username}' created enhanced copy of '{photo.accession_id}' ({meta['width']}x{meta['height']}).",
        )
        return JsonResponse(
            {"applied": True, "mode": "copy", "photo": new_photo.to_dict(), **meta, **optional_bootstrap(request, actor)},
            status=201,
        )

    old_url = photo.image_url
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
    photo.image_url = new_url
    photo.original_checksum = file_hash
    photo.save()
    if old_url != new_url:
        cleanup_orphaned_asset(
            asset_url=old_url,
            url_prefix="/uploads/",
            base_dir=uploads_base_dir(),
            still_referenced_fn=lambda u: MediaResource.objects.filter(image_url=u).exists(),
        )
    record_audit_event(
        actor,
        "ENHANCE_PHOTO_REPLACE",
        photo.accession_id,
        f"Admin '{actor.username}' enhanced '{photo.accession_id}' ({meta['width']}x{meta['height']}).",
    )
    return JsonResponse(
        {"applied": True, "mode": "replace", "photo": photo.to_dict(), **meta, **optional_bootstrap(request, actor)}
    )
