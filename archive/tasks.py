"""
Lightweight SQLite-safe background task worker (`archive/tasks.py`).

Uses a bounded `ThreadPoolExecutor` for heavy PDF/OCR/embedding indexing so
multi-page uploads return immediately without blocking worker threads. When
running under in-memory SQLite tests, runs deterministically inline.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import List, Optional

from django.conf import settings
from django.db import connection, connections

from .doc_extractor import (
    compute_text_embedding,
    extract_document_chunks,
    pick_configured_embed_model,
)
from .models import AiCapabilityConfig, KnowledgeChunk, KnowledgeDocument
from .search_index import sync_document_fts

_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="mcte-doc-idx")


def _docs_base_dir() -> Path:
    base = Path(
        getattr(
            settings,
            "ARCHIVE_DOCS_DIR",
            Path(settings.BASE_DIR) / "data" / "docs",
        )
    )
    base.mkdir(parents=True, exist_ok=True)
    return base.resolve()


def index_document_now(doc_id: str) -> int:
    """
    Extracts per-page / slide / sheet chunks for `doc_id`, optionally computes
    local Ollama embeddings when `semantic_search` is enabled, syncs SQLite FTS5,
    and transitions `KnowledgeDocument.indexing_status` -> `ready`.
    """
    try:
        doc = KnowledgeDocument.objects.filter(doc_id=doc_id).first()
        if not doc:
            return 0

        doc.indexing_status = KnowledgeDocument.INDEX_INDEXING
        doc.save(update_fields=["indexing_status", "updated_at"])

        rel = doc.file_url[len("/docs/") :] if doc.file_url.startswith("/docs/") else doc.file_name
        base = _docs_base_dir()
        target = (base / rel).resolve()
        KnowledgeChunk.objects.filter(doc_id=doc.doc_id).delete()
        if not target.is_relative_to(base) or not target.is_file():
            doc.indexing_status = KnowledgeDocument.INDEX_READY
            doc.save(update_fields=["indexing_status", "updated_at"])
            return 0

        raw_chunks, _, _ = extract_document_chunks(str(target), doc.file_ext)
        sem_cap = AiCapabilityConfig.objects.filter(
            capability_key="semantic_search", enabled=True
        ).first()
        embed_model = (
            pick_configured_embed_model(sem_cap.model_adapter) if sem_cap else ""
        )

        created_objs: List[KnowledgeChunk] = []
        for item in raw_chunks:
            text = str(item.get("content") or "").strip()
            if not text:
                continue
            emb: List[float] = []
            if sem_cap and embed_model:
                emb = compute_text_embedding(text, model_name=embed_model) or []
            created_objs.append(
                KnowledgeChunk(
                    doc_id=doc.doc_id,
                    chunk_index=int(item.get("chunkIndex") or (len(created_objs) + 1)),
                    location_label=str(
                        item.get("locationLabel") or f"Section {len(created_objs) + 1}"
                    ),
                    content=text,
                    embedding=emb,
                )
            )

        if created_objs:
            KnowledgeChunk.objects.bulk_create(created_objs)

        if doc.file_ext == "pdf":
            doc.page_count = max(doc.page_count or 0, len(raw_chunks), len(created_objs))
        else:
            doc.page_count = max(1, len(raw_chunks) or len(created_objs))
        doc.indexing_status = KnowledgeDocument.INDEX_READY
        doc.save(update_fields=["page_count", "indexing_status", "updated_at"])
        sync_document_fts(doc, created_objs)
        return len(created_objs)
    except Exception:
        KnowledgeDocument.objects.filter(doc_id=doc_id).update(
            indexing_status=KnowledgeDocument.INDEX_FAILED
        )
        return 0
    finally:
        connections.close_all()


def schedule_document_indexing(
    doc: KnowledgeDocument, run_async: Optional[bool] = None
) -> tuple[int, bool]:
    """
    Runs chunk extraction/embedding synchronously for fast uploads or `:memory:`
    test databases, or offloads large documents to `_EXECUTOR`.
    Returns `(indexed_count, queued_async)`.
    """
    db_name = str(connection.settings_dict.get("NAME", ""))
    is_memory_db = ":memory:" in db_name or "mode=memory" in db_name
    if is_memory_db or run_async is False:
        return index_document_now(doc.doc_id), False

    should_async = bool(run_async) or (doc.file_size_bytes >= 350_000)
    if not should_async:
        return index_document_now(doc.doc_id), False

    doc.indexing_status = KnowledgeDocument.INDEX_PENDING
    doc.save(update_fields=["indexing_status", "updated_at"])
    _EXECUTOR.submit(index_document_now, doc.doc_id)
    return 0, True
