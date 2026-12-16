"""
Knowledge & Document Archive Views (`archive/views/docs.py`):
- Supports BOTH streaming `multipart/form-data` (`request.FILES`) & JSON base64 uploads
- Uses unified storage helpers (`persist_asset`, `rename_tagged_asset`, `cleanup_orphaned_asset`)
- Uses offline SQLite FTS5 BM25+snippet search with portable ORM fallback
- Uses `schedule_document_indexing` async/sync worker + cascading FK cleanup
"""

from __future__ import annotations

import re
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from django.http import HttpRequest, HttpResponse, JsonResponse

from ..doc_extractor import (
    DOC_TYPES,
    SUPPORTED_DOC_EXTENSIONS,
    analyze_document_offline,
    compute_text_embedding,
    list_installed_ollama_models,
    merge_author_course_into_tags,
    pick_configured_embed_model,
)
from ..curation import (
    get_archive_settings,
    clean_accession_id,
    normalize_initial_status,
    unique_accession_id,
    normalize_status,
    set_item_status,
    upload_too_large,
)
from ..face_recognition import cosine_similarity
from ..models import (
    AiCapabilityConfig,
    CampusUser,
    ControlledTag,
    KnowledgeChunk,
    KnowledgeDocument,
    TagGroup,
)
from ..search_index import delete_document_fts, search_documents_fts, sync_document_fts
from ..services import ensure_archive_seeded, record_audit_event
from ..tasks import index_document_now, schedule_document_indexing
from .common import (
    auth_or_error,
    optional_bootstrap,
    parse_int,
    parse_request_payload,
    require_staff,
    resolve_authenticated_user,
)
from .storage import (
    DOC_MIME_TO_EXT,
    EXT_TO_DOC_MIME,
    cleanup_orphaned_asset,
    derive_month_name,
    docs_base_dir,
    persist_asset,
    rename_tagged_asset,
    serve_asset_response,
)
from .taxonomy import ensure_tags_and_category_exist, normalize_tag_list


def _get_capability_model_hint(cap_key: str) -> str:
    cap = AiCapabilityConfig.objects.filter(capability_key=cap_key).first()
    return (cap.model_adapter or "").strip() if cap else ""


def _make_doc_snippet(text: str, q_low: str, max_len: int = 165) -> str:
    clean = re.sub(r"\s+", " ", text or "").strip()
    if not clean:
        return ""
    if not q_low:
        return clean[:max_len] + ("..." if len(clean) > max_len else "")
    idx = clean.lower().find(q_low)
    if idx < 0:
        return clean[:max_len] + ("..." if len(clean) > max_len else "")
    start = max(0, idx - 55)
    end = min(len(clean), idx + len(q_low) + 95)
    prefix = "..." if start > 0 else ""
    suffix = "..." if end < len(clean) else ""
    return f"{prefix}{clean[start:end]}{suffix}"


def serve_doc_file_view(request: HttpRequest, doc_path: str) -> HttpResponse:
    base = docs_base_dir()
    target = (base / doc_path).resolve()
    if target.is_relative_to(base) and target.is_file():
        rel_url = f"/docs/{target.relative_to(base).as_posix()}"
        doc = KnowledgeDocument.objects.filter(file_url=rel_url).first()
        if doc and (
            doc.visibility == KnowledgeDocument.VISIBILITY_STAFF_ONLY
            or doc.status != "published"
        ):
            if not resolve_authenticated_user(request):
                return JsonResponse(
                    {
                        "error": "UNAUTHENTICATED",
                        "message": "Staff sign-in required for Staff-Only documents.",
                    },
                    status=401,
                )

    return serve_asset_response(
        base_dir=base,
        rel_path=doc_path,
        allowed_exts=SUPPORTED_DOC_EXTENSIONS,
        inline_exts={"pdf", "txt", "md", "csv", "jpg", "jpeg", "png", "gif", "bmp", "webp"},
        mime_overrides=EXT_TO_DOC_MIME,
        not_found_msg="Document file not found",
    )


@require_staff
def ai_ollama_models_view(request: HttpRequest, *, actor: CampusUser) -> JsonResponse:
    return JsonResponse({"models": list_installed_ollama_models()})


@require_staff
def analyze_doc_view(request: HttpRequest, *, actor: CampusUser) -> JsonResponse:
    if request.method != "POST":
        return JsonResponse({"error": "METHOD_NOT_ALLOWED"}, status=405)

    body = parse_request_payload(request)
    file_url = str(body.get("fileDataUrl") or body.get("fileUrl") or "").strip()
    filename = str(body.get("filename", "")).strip()
    uploaded = request.FILES.get("file")

    temp_path = ""
    try:
        if uploaded is not None:
            filename = filename or (uploaded.name or "document.pdf")
            ext = Path(filename).suffix.lower() or ".pdf"
            with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as tf:
                for chunk in uploaded.chunks():
                    tf.write(chunk)
                temp_path = tf.name
        elif not file_url:
            return JsonResponse(
                {"error": "DOCUMENT_REQUIRED", "message": "Select or drop a document first."},
                status=400,
            )

        tags = [t.canonical_label for t in ControlledTag.objects.all()]
        tag_groups_options: Dict[str, List[str]] = {}
        for g in TagGroup.objects.all():
            tag_groups_options[g.key] = [
                t.canonical_label
                for t in ControlledTag.objects.filter(group_key=g.key, status="active")
            ]

        configured_model = _get_capability_model_hint("text_metadata")
        result = analyze_document_offline(
            file_url="" if temp_path else file_url,
            filename=filename,
            tags=tags,
            tag_groups_options=tag_groups_options,
            configured_text_model=configured_model,
            local_file_path=temp_path,
        )
        return JsonResponse(result)
    finally:
        if temp_path:
            try:
                Path(temp_path).unlink(missing_ok=True)
            except OSError:
                pass


def docs_collection_view(request: HttpRequest) -> JsonResponse:
    ensure_archive_seeded()
    actor = resolve_authenticated_user(request)

    if request.method == "GET":
        q_raw = request.GET.get("q", "").strip()
        q = q_raw.lower()
        doc_type = request.GET.get("docType", "").strip().lower()
        wing = request.GET.get("wing", "").strip().lower()
        course = request.GET.get("course", "").strip().lower()
        batch = request.GET.get("batch", "").strip().lower()
        month_f = request.GET.get("month", "").strip().lower()
        year_f = request.GET.get("year", "").strip()
        tag_f = request.GET.get("tag", "").strip().lower()
        vis_f = request.GET.get("visibility", "").strip().lower()
        want_semantic = request.GET.get("semantic", "true").strip().lower() != "false"

        status_f = request.GET.get("status", "").strip().lower()
        qs = KnowledgeDocument.objects.all()
        if actor is None:
            qs = qs.filter(visibility=KnowledgeDocument.VISIBILITY_PUBLIC, status="published")
        else:
            if vis_f in (KnowledgeDocument.VISIBILITY_PUBLIC, KnowledgeDocument.VISIBILITY_STAFF_ONLY):
                qs = qs.filter(visibility=vis_f)
            if status_f in ("draft", "pending", "published", "trash"):
                qs = qs.filter(status=status_f)
            elif status_f != "any":
                qs = qs.exclude(status="trash")

        docs = list(qs)
        fts_hits = search_documents_fts(q_raw) if q_raw else None

        doc_ids = [d.doc_id for d in docs]
        chunks_by_doc: Dict[str, List[KnowledgeChunk]] = {}
        if doc_ids:
            for ch in KnowledgeChunk.objects.filter(doc_id__in=doc_ids):
                chunks_by_doc.setdefault(ch.doc_id, []).append(ch)

        query_embedding: Optional[List[float]] = None
        if q and want_semantic:
            sem_cap = AiCapabilityConfig.objects.filter(
                capability_key="semantic_search", enabled=True
            ).first()
            if sem_cap:
                emb_model = pick_configured_embed_model(sem_cap.model_adapter)
                if emb_model:
                    query_embedding = compute_text_embedding(q, model_name=emb_model)

        matched_docs: List[Dict[str, Any]] = []
        for doc in docs:
            d = doc.to_dict()
            if doc_type and d["docType"].lower() != doc_type:
                continue
            if wing and d["wing"].lower() != wing:
                continue
            if course and course not in d["courseName"].lower():
                continue
            if batch and batch not in d["batchNumber"].lower():
                continue
            if month_f and d["captureMonth"].lower() != month_f:
                continue
            if year_f and str(d["year"]) != year_f:
                continue
            if tag_f and not any(t.lower() == tag_f for t in d["tags"]):
                continue

            doc_chunks = chunks_by_doc.get(doc.doc_id, [])
            if not q:
                d["matchedChunkCount"] = 0
                d["bestLocationLabel"] = ""
                d["snippet"] = _make_doc_snippet(
                    d["summary"] or (doc_chunks[0].content if doc_chunks else ""), ""
                )
                d["semanticScore"] = None
                matched_docs.append(d)
                continue

            # Exact chunk / metadata scan (augmented by SQLite FTS5 ranking when present)
            meta_blob = " ".join(
                [
                    d["title"],
                    d["accessionId"],
                    d["docType"],
                    d["author"],
                    d["wing"],
                    d["courseName"],
                    d["batchNumber"],
                    d["captureMonth"],
                    d["summary"],
                    d["fileName"],
                    " ".join(d["tags"]),
                ]
            ).lower()
            meta_hit = q in meta_blob

            chunk_hits = [ch for ch in doc_chunks if q in ch.content.lower()]
            fts_hit = fts_hits.get(doc.doc_id) if fts_hits is not None else None

            best_sim = 0.0
            best_sim_chunk: Optional[KnowledgeChunk] = None
            if query_embedding:
                for ch in doc_chunks:
                    if ch.embedding:
                        sim = cosine_similarity(query_embedding, ch.embedding)
                        if sim > best_sim:
                            best_sim = sim
                            best_sim_chunk = ch

            sem_hit = bool(query_embedding and best_sim >= 0.42)
            if not meta_hit and not chunk_hits and not fts_hit and not sem_hit:
                continue

            if chunk_hits:
                d["matchedChunkCount"] = len(chunk_hits)
                d["bestLocationLabel"] = chunk_hits[0].location_label
                d["snippet"] = _make_doc_snippet(chunk_hits[0].content, q)
            elif fts_hit:
                d["matchedChunkCount"] = fts_hit["hitCount"]
                d["bestLocationLabel"] = fts_hit["locationLabel"]
                d["snippet"] = fts_hit["snippet"] or _make_doc_snippet(d["summary"] or d["title"], q)
            elif meta_hit:
                d["matchedChunkCount"] = 0
                d["bestLocationLabel"] = "Metadata"
                d["snippet"] = _make_doc_snippet(d["summary"] or d["title"], q)
            else:
                d["matchedChunkCount"] = 1
                d["bestLocationLabel"] = (
                    best_sim_chunk.location_label if best_sim_chunk else "Semantic Match"
                )
                d["snippet"] = _make_doc_snippet(
                    best_sim_chunk.content if best_sim_chunk else d["summary"], ""
                )

            d["semanticScore"] = round(best_sim, 3) if query_embedding else None
            d["_ftsRank"] = fts_hit["rank"] if fts_hit else 0.0
            matched_docs.append(d)

        if q and (query_embedding or fts_hits):
            matched_docs.sort(
                key=lambda item: (
                    float(item.get("semanticScore") or 0.0) if query_embedding else 0.0,
                    1 if item.get("matchedChunkCount", 0) > 0 or item.get("bestLocationLabel") == "Metadata" else 0,
                    -float(item.get("_ftsRank") or 0.0),
                ),
                reverse=True,
            )
        for item in matched_docs:
            item.pop("_ftsRank", None)

        return JsonResponse(
            {
                "count": len(matched_docs),
                "documents": matched_docs,
                "semanticActive": bool(query_embedding),
                "ftsActive": fts_hits is not None,
            }
        )

    if request.method == "POST":
        actor, err = auth_or_error(request)
        if err is not None:
            return err

        body = parse_request_payload(request)
        uploaded_file = request.FILES.get("file")
        file_data_url = str(body.get("fileDataUrl") or body.get("fileUrl") or "").strip()
        site_cfg = get_archive_settings()
        too_big = upload_too_large(uploaded_file, file_data_url)
        if too_big:
            return JsonResponse({"error": "FILE_TOO_LARGE", "message": too_big}, status=413)
        original_filename = (
            (uploaded_file.name if uploaded_file else "")
            or str(body.get("originalFileName") or body.get("fileName") or "").strip()
        )
        title = str(body.get("title", "")).strip() or (
            Path(original_filename).stem if original_filename else "Untitled Document"
        )
        doc_type = str(body.get("docType", DOC_TYPES[0])).strip() or DOC_TYPES[0]
        if doc_type not in DOC_TYPES:
            doc_type = DOC_TYPES[0]
        author = str(body.get("author", "")).strip()
        wing = str(body.get("wing", "")).strip()
        course_name = str(body.get("courseName", "")).strip()
        batch_number = str(body.get("batchNumber", "")).strip()
        capture_date = str(body.get("captureDate", "")).strip()
        capture_month = derive_month_name(str(body.get("captureMonth", "")).strip(), capture_date)
        year = parse_int(body.get("year"), 0)
        if not year and capture_date:
            ym = re.match(r"^(\d{4})", capture_date)
            if ym:
                year = int(ym.group(1))
        if not year:
            year = datetime.now(timezone.utc).year
        summary = str(body.get("summary", "")).strip()
        tags = normalize_tag_list(body.get("tags", []))
        if site_cfg.auto_tag_author_course:
            tags = merge_author_course_into_tags(
                tags,
                author=author,
                course_name=course_name,
                batch_number=batch_number,
            )
        visibility = str(
            body.get("visibility", site_cfg.default_doc_visibility or KnowledgeDocument.VISIBILITY_PUBLIC)
        ).strip()
        if visibility not in (KnowledgeDocument.VISIBILITY_PUBLIC, KnowledgeDocument.VISIBILITY_STAFF_ONLY):
            visibility = KnowledgeDocument.VISIBILITY_PUBLIC

        accession_id = clean_accession_id(body.get("accessionId", ""))
        if not accession_id:
            accession_id = f"DOC-{year}-{uuid.uuid4().hex[:5].upper()}"
        accession_id = unique_accession_id(accession_id, model=KnowledgeDocument)

        if uploaded_file is None and not file_data_url:
            return JsonResponse(
                {"error": "DOCUMENT_FILE_REQUIRED", "message": "A valid document file is required."},
                status=400,
            )

        try:
            file_url, file_name, file_ext, file_size, checksum = persist_asset(
                base_dir=docs_base_dir(),
                url_prefix="/docs/",
                allowed_exts=SUPPORTED_DOC_EXTENSIONS,
                accession_id=accession_id,
                tags=tags,
                capture_month=capture_month,
                capture_date=capture_date,
                uploaded_file=uploaded_file,
                data_url=file_data_url,
                original_filename=original_filename,
                mime_map=DOC_MIME_TO_EXT,
            )
        except ValueError as exc:
            return JsonResponse({"error": "INVALID_DOCUMENT", "message": str(exc)}, status=400)

        ensure_tags_and_category_exist("", tags, wing)
        custom_meta = body.get("customMetadata") if isinstance(body.get("customMetadata"), dict) else {}

        doc = KnowledgeDocument.objects.create(
            doc_id=f"doc-{uuid.uuid4().hex[:10]}",
            accession_id=accession_id,
            title=title[:220],
            doc_type=doc_type,
            author=author[:180],
            wing=wing[:120],
            course_name=course_name[:120],
            batch_number=batch_number[:48],
            capture_date=capture_date[:48],
            capture_month=capture_month[:32],
            year=year,
            summary=summary,
            file_url=file_url,
            file_name=file_name,
            file_ext=file_ext,
            file_size_bytes=file_size,
            page_count=0,
            original_checksum=checksum,
            visibility=visibility,
            indexing_status=KnowledgeDocument.INDEX_PENDING,
            uploaded_by=actor.username,
            status=normalize_initial_status(body.get("status"), site_cfg.default_post_status or "published"),
            categories=[
                str(c).strip() for c in (body.get("categories") or []) if str(c).strip()
            ] if isinstance(body.get("categories"), list) else [],
            tags=tags,
            custom_metadata=custom_meta,
        )

        async_param = body.get("asyncIndex")
        run_async: Optional[bool] = (
            bool(async_param) if async_param is not None else None
        )
        indexed_count, queued_async = schedule_document_indexing(doc, run_async=run_async)
        doc.refresh_from_db()

        record_audit_event(
            actor,
            "UPLOAD_DOCUMENT",
            doc.accession_id,
            f"{actor.role} '{actor.username}' archived document '{doc.title}' ({doc.file_name}, indexing={doc.indexing_status}, visibility={doc.visibility}).",
        )
        return JsonResponse(
            {
                "document": doc.to_dict(),
                "indexedChunks": indexed_count,
                "queuedAsync": queued_async,
                **optional_bootstrap(request, actor),
            },
            status=201,
        )

    return JsonResponse({"error": "METHOD_NOT_ALLOWED"}, status=405)


def _doc_view_denied(request: HttpRequest, doc: KnowledgeDocument) -> Optional[JsonResponse]:
    """Same rule as the file itself: Staff-Only or unpublished documents need a signed-in user."""
    if resolve_authenticated_user(request):
        return None
    if doc.visibility == KnowledgeDocument.VISIBILITY_STAFF_ONLY or doc.status != "published":
        return JsonResponse(
            {"error": "UNAUTHENTICATED", "message": "Staff sign-in required for Staff-Only documents."},
            status=401,
        )
    return None


def _doc_local_file(doc: KnowledgeDocument) -> Optional[Path]:
    url = doc.file_url or ""
    if not url.startswith("/docs/"):
        return None
    base = docs_base_dir()
    target = (base / url[len("/docs/"):]).resolve()
    return target if target.is_relative_to(base) and target.is_file() else None


def _doc_preview(doc: KnowledgeDocument) -> Optional[Dict[str, Any]]:
    from ..doc_preview import build_preview

    path = _doc_local_file(doc)
    if path is None:
        return None
    chunks = [c.to_dict() for c in KnowledgeChunk.objects.filter(doc_id=doc.doc_id)]
    # Converted PDFs live OUTSIDE the public /docs/ folder so they are only reachable through the checks below.
    convert_dir = docs_base_dir().parent / "doc_previews"
    return build_preview(str(path), doc.file_ext or path.suffix.lstrip("."), chunks, convert_dir=convert_dir)


def doc_preview_view(request: HttpRequest, doc_id: str) -> JsonResponse:
    """`GET /api/v1/docs/<id>/preview` → how to show this document on the site (any format)."""
    if request.method != "GET":
        return JsonResponse({"error": "METHOD_NOT_ALLOWED"}, status=405)
    doc = KnowledgeDocument.objects.filter(doc_id=doc_id).first()
    if not doc or doc.status == "trash" and not resolve_authenticated_user(request):
        return JsonResponse({"error": "DOC_NOT_FOUND"}, status=404)
    denied = _doc_view_denied(request, doc)
    if denied:
        return denied
    result = _doc_preview(doc)
    if result is None:
        return JsonResponse({"error": "FILE_NOT_FOUND", "message": "The original file is not on this computer."}, status=404)
    if result["kind"] == "pdf":
        url = f"/api/v1/docs/{doc.doc_id}/preview.pdf" if result.get("converted") else doc.file_url
        return JsonResponse({"kind": "pdf", "url": url, "converted": bool(result.get("converted"))})
    return JsonResponse({"kind": "html", "html": result["html"], "note": result.get("note", "")})


def doc_preview_pdf_view(request: HttpRequest, doc_id: str) -> HttpResponse:
    """Serves the LibreOffice-converted PDF of an office file (only exists when LibreOffice is installed)."""
    from django.http import FileResponse

    doc = KnowledgeDocument.objects.filter(doc_id=doc_id).first()
    if not doc:
        return JsonResponse({"error": "DOC_NOT_FOUND"}, status=404)
    denied = _doc_view_denied(request, doc)
    if denied:
        return denied
    result = _doc_preview(doc)
    pdf_path = result.get("pdfPath") if result else None
    if not pdf_path or not Path(pdf_path).is_file():
        return JsonResponse({"error": "PREVIEW_NOT_AVAILABLE"}, status=404)
    resp = FileResponse(open(pdf_path, "rb"), content_type="application/pdf")
    resp["Content-Disposition"] = f'inline; filename="{Path(doc.file_name or "document").stem}.pdf"'
    resp["X-Content-Type-Options"] = "nosniff"
    return resp


def doc_detail_view(request: HttpRequest, doc_id: str) -> JsonResponse:
    doc = KnowledgeDocument.objects.filter(doc_id=doc_id).first()
    if not doc:
        return JsonResponse({"error": "DOC_NOT_FOUND"}, status=404)

    if request.method == "GET":
        actor = resolve_authenticated_user(request)
        if not actor and (
            doc.visibility == KnowledgeDocument.VISIBILITY_STAFF_ONLY or doc.status != "published"
        ):
            return JsonResponse(
                {
                    "error": "UNAUTHENTICATED",
                    "message": "Staff sign-in required for Staff-Only documents.",
                },
                status=401,
            )
        chunks = [c.to_dict() for c in KnowledgeChunk.objects.filter(doc_id=doc.doc_id)]
        return JsonResponse({"document": doc.to_dict(), "chunks": chunks})

    actor, err = auth_or_error(request)
    if err is not None:
        return err

    if request.method == "PATCH":
        body = parse_request_payload(request)
        if "title" in body and str(body["title"]).strip():
            doc.title = str(body["title"]).strip()[:220]
        if "docType" in body and str(body["docType"]).strip() in DOC_TYPES:
            doc.doc_type = str(body["docType"]).strip()
        if "author" in body:
            doc.author = str(body["author"]).strip()[:180]
        if "wing" in body:
            doc.wing = str(body["wing"]).strip()[:120]
        if "courseName" in body:
            doc.course_name = str(body["courseName"]).strip()[:120]
        if "batchNumber" in body:
            doc.batch_number = str(body["batchNumber"]).strip()[:48]
        if "captureDate" in body:
            doc.capture_date = str(body["captureDate"]).strip()[:48]
        if "captureMonth" in body or "captureDate" in body:
            doc.capture_month = derive_month_name(
                str(body.get("captureMonth", doc.capture_month)).strip(),
                doc.capture_date,
            )
        if "year" in body:
            doc.year = max(1940, parse_int(body["year"], doc.year))
        if "summary" in body:
            doc.summary = str(body["summary"]).strip()
        if "tags" in body:
            doc.tags = normalize_tag_list(body["tags"])
        if get_archive_settings().auto_tag_author_course and (
            "author" in body or "courseName" in body or "batchNumber" in body
        ):
            doc.tags = merge_author_course_into_tags(
                doc.tags,
                author=doc.author if "author" in body else "",
                course_name=doc.course_name if ("courseName" in body or "batchNumber" in body) else "",
                batch_number=doc.batch_number if ("courseName" in body or "batchNumber" in body) else "",
            )
        if "visibility" in body and body["visibility"] in (
            KnowledgeDocument.VISIBILITY_PUBLIC,
            KnowledgeDocument.VISIBILITY_STAFF_ONLY,
        ):
            doc.visibility = str(body["visibility"])
        if "customMetadata" in body and isinstance(body["customMetadata"], dict):
            doc.custom_metadata = body["customMetadata"]
        if "status" in body:
            set_item_status(doc, normalize_status(body["status"], doc.status or "published"))
        if "categories" in body and isinstance(body["categories"], list):
            doc.categories = list(
                dict.fromkeys(str(c).strip() for c in body["categories"] if str(c).strip())
            )

        ensure_tags_and_category_exist("", doc.tags, doc.wing)
        new_url, new_name = rename_tagged_asset(
            current_url=doc.file_url,
            url_prefix="/docs/",
            base_dir=docs_base_dir(),
            allowed_exts=SUPPORTED_DOC_EXTENSIONS,
            accession_id=doc.accession_id,
            tags=doc.tags,
            capture_month=doc.capture_month,
            capture_date=doc.capture_date,
        )
        doc.file_url = new_url
        if new_name:
            doc.file_name = new_name
        doc.save()
        sync_document_fts(doc)

        record_audit_event(
            actor,
            "UPDATE_DOCUMENT",
            doc.accession_id,
            f"{actor.role} '{actor.username}' updated document '{doc.title}' ({doc.file_name}, visibility={doc.visibility}).",
        )
        return JsonResponse({"document": doc.to_dict(), **optional_bootstrap(request, actor)})

    if request.method == "DELETE":
        old_url = doc.file_url
        acc_id = doc.accession_id
        title = doc.title
        doc.delete()  # Cascades KnowledgeChunk automatically via ForeignKey
        delete_document_fts(doc_id)
        cleanup_orphaned_asset(
            asset_url=old_url,
            url_prefix="/docs/",
            base_dir=docs_base_dir(),
            still_referenced_fn=lambda u: KnowledgeDocument.objects.filter(file_url=u).exists(),
        )
        record_audit_event(
            actor,
            "DELETE_DOCUMENT",
            acc_id,
            f"{actor.role} '{actor.username}' deleted document '{title}' ({acc_id}).",
        )
        return JsonResponse({"deleted": doc_id, **optional_bootstrap(request, actor)})

    return JsonResponse({"error": "METHOD_NOT_ALLOWED"}, status=405)


@require_staff
def doc_rescan_view(
    request: HttpRequest, doc_id: str, *, actor: CampusUser
) -> JsonResponse:
    """
    `POST /api/v1/docs/<doc_id>/rescan`
    Re-extracts text/OCR chunks, updates FTS5 & embeddings, and re-runs offline
    LLM field extraction on an already-saved KnowledgeDocument.
    """
    if request.method != "POST":
        return JsonResponse({"error": "METHOD_NOT_ALLOWED"}, status=405)

    doc = KnowledgeDocument.objects.filter(doc_id=doc_id).first()
    if not doc:
        return JsonResponse({"error": "DOC_NOT_FOUND"}, status=404)

    body = parse_request_payload(request)
    apply_changes = bool(body.get("apply", False))

    indexed_chunks = index_document_now(doc.doc_id)
    doc.refresh_from_db()

    tags = [t.canonical_label for t in ControlledTag.objects.all()]
    tag_groups_options: Dict[str, List[str]] = {}
    for g in TagGroup.objects.all():
        tag_groups_options[g.key] = [
            t.canonical_label
            for t in ControlledTag.objects.filter(group_key=g.key, status="active")
        ]
    configured_model = _get_capability_model_hint("text_metadata")
    analysis = analyze_document_offline(
        file_url=doc.file_url,
        filename=doc.file_name or f"{doc.accession_id}.{doc.file_ext or 'pdf'}",
        tags=tags,
        tag_groups_options=tag_groups_options,
        configured_text_model=configured_model,
    )
    fields = analysis.get("fields") or {}

    if apply_changes and isinstance(fields, dict):
        if fields.get("title"):
            doc.title = str(fields["title"]).strip()[:220]
        if fields.get("docType") and str(fields["docType"]).strip() in DOC_TYPES:
            doc.doc_type = str(fields["docType"]).strip()
        if fields.get("author"):
            doc.author = str(fields["author"]).strip()[:180]
        if fields.get("wing"):
            doc.wing = str(fields["wing"]).strip()[:120]
        if fields.get("courseName"):
            doc.course_name = str(fields["courseName"]).strip()[:120]
        if fields.get("batchNumber"):
            doc.batch_number = str(fields["batchNumber"]).strip()[:48]
        if fields.get("captureDate"):
            doc.capture_date = str(fields["captureDate"]).strip()[:48]
        if fields.get("captureMonth") or fields.get("captureDate"):
            doc.capture_month = derive_month_name(
                str(fields.get("captureMonth") or "").strip(), doc.capture_date
            )
        if fields.get("year"):
            doc.year = max(1940, parse_int(fields["year"], doc.year))
        if fields.get("summary"):
            doc.summary = str(fields["summary"]).strip()
        if fields.get("tags") and not get_archive_settings().auto_tag_author_course:
            doc.tags = normalize_tag_list(fields.get("tags", doc.tags))
        elif fields.get("tags") or doc.author or doc.course_name:
            doc.tags = merge_author_course_into_tags(
                normalize_tag_list(fields.get("tags", doc.tags)),
                author=doc.author,
                course_name=doc.course_name,
                batch_number=doc.batch_number,
            )
        ensure_tags_and_category_exist("", doc.tags, doc.wing)
        new_url, new_name = rename_tagged_asset(
            current_url=doc.file_url,
            url_prefix="/docs/",
            base_dir=docs_base_dir(),
            allowed_exts=SUPPORTED_DOC_EXTENSIONS,
            accession_id=doc.accession_id,
            tags=doc.tags,
            capture_month=doc.capture_month,
            capture_date=doc.capture_date,
        )
        doc.file_url = new_url
        if new_name:
            doc.file_name = new_name
        doc.save()
        sync_document_fts(doc)

    record_audit_event(
        actor,
        "RESCAN_DOCUMENT_OCR",
        doc.accession_id,
        f"{actor.role} '{actor.username}' rescanned & re-indexed '{doc.title}' ({indexed_chunks} chunk(s), apply={apply_changes}).",
    )
    chunks = [c.to_dict() for c in KnowledgeChunk.objects.filter(doc_id=doc.doc_id)]
    return JsonResponse(
        {
            **analysis,
            "applied": apply_changes,
            "indexedChunks": indexed_chunks,
            "document": doc.to_dict(),
            "chunks": chunks,
            **optional_bootstrap(request, actor),
        }
    )
