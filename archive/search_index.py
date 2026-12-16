"""
Offline SQLite FTS5 Full-Text Index for Knowledge & Photo Archive (`archive/search_index.py`).

Strictly guarded by `connection.vendor == "sqlite"`: if the deployment is later
migrated to PostgreSQL or MySQL via `.env`, every helper returns `None` cleanly
and search falls back to portable Django ORM / semantic vector queries.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from django.db import connection

from .models import PHOTO_SYSTEM_META_KEYS, KnowledgeChunk, KnowledgeDocument, MediaResource

_FTS_TOKEN_RE = re.compile(r"[A-Za-z0-9_]+")


def _build_fts_match_expr(raw_query: str) -> str:
    tokens = _FTS_TOKEN_RE.findall(raw_query or "")
    if not tokens:
        return ""
    # Prefix-match each token with AND semantics so partial typed words match safely without FTS syntax injection
    return " ".join(f'"{t}"*' for t in tokens[:12])


def ensure_fts_tables() -> bool:
    """Creates FTS5 virtual tables on SQLite if missing; returns True when FTS5 is active."""
    if connection.vendor != "sqlite":
        return False
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                CREATE VIRTUAL TABLE IF NOT EXISTS archive_docs_fts USING fts5(
                    doc_id UNINDEXED,
                    location_label UNINDEXED,
                    meta_text,
                    chunk_text,
                    tokenize = 'unicode61'
                );
                """
            )
            cursor.execute(
                """
                CREATE VIRTUAL TABLE IF NOT EXISTS archive_photos_fts USING fts5(
                    resource_id UNINDEXED,
                    meta_text,
                    roll_text,
                    tokenize = 'unicode61'
                );
                """
            )
        return True
    except Exception:
        return False


def delete_document_fts(doc_id: str) -> None:
    if connection.vendor != "sqlite" or not doc_id:
        return
    if not ensure_fts_tables():
        return
    with connection.cursor() as cursor:
        cursor.execute("DELETE FROM archive_docs_fts WHERE doc_id = %s", [doc_id])


def sync_document_fts(
    doc: KnowledgeDocument, chunks: Optional[List[KnowledgeChunk]] = None
) -> None:
    if connection.vendor != "sqlite":
        return
    if not ensure_fts_tables():
        return
    if chunks is None:
        chunks = list(KnowledgeChunk.objects.filter(doc_id=doc.doc_id))

    meta_text = " ".join(
        [
            doc.accession_id or "",
            doc.title or "",
            doc.doc_type or "",
            doc.author or "",
            doc.wing or "",
            doc.course_name or "",
            doc.batch_number or "",
            doc.capture_month or "",
            str(doc.year or ""),
            doc.summary or "",
            doc.file_name or "",
            " ".join(doc.tags or []),
        ]
    ).strip()

    with connection.cursor() as cursor:
        cursor.execute("DELETE FROM archive_docs_fts WHERE doc_id = %s", [doc.doc_id])
        if chunks:
            for ch in chunks:
                cursor.execute(
                    """
                    INSERT INTO archive_docs_fts (doc_id, location_label, meta_text, chunk_text)
                    VALUES (%s, %s, %s, %s)
                    """,
                    [doc.doc_id, ch.location_label, meta_text, ch.content or ""],
                )
        else:
            cursor.execute(
                """
                INSERT INTO archive_docs_fts (doc_id, location_label, meta_text, chunk_text)
                VALUES (%s, %s, %s, %s)
                """,
                [doc.doc_id, "Metadata", meta_text, ""],
            )


def search_documents_fts(raw_query: str) -> Optional[Dict[str, Dict[str, Any]]]:
    """
    Returns `{doc_id: {"rank": float, "locationLabel": str, "snippet": str, "hitCount": int}}`
    on SQLite FTS5, or `None` if unavailable / non-SQLite so caller uses ORM fallback.
    """
    if connection.vendor != "sqlite":
        return None
    expr = _build_fts_match_expr(raw_query)
    if not expr or not ensure_fts_tables():
        return None
    # Backfill if table was empty while documents exist
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT COUNT(*) FROM archive_docs_fts")
            cnt_row = cursor.fetchone()
            if (not cnt_row or cnt_row[0] == 0) and KnowledgeDocument.objects.exists():
                for d in KnowledgeDocument.objects.all():
                    sync_document_fts(d)

            cursor.execute(
                """
                SELECT
                    doc_id,
                    location_label,
                    snippet(archive_docs_fts, 3, '', '', '...', 24) AS chunk_snip,
                    snippet(archive_docs_fts, 2, '', '', '...', 24) AS meta_snip,
                    bm25(archive_docs_fts) AS score
                FROM archive_docs_fts
                WHERE archive_docs_fts MATCH %s
                ORDER BY score ASC
                LIMIT 200
                """,
                [expr],
            )
            rows = cursor.fetchall()
    except Exception:
        return None

    hits: Dict[str, Dict[str, Any]] = {}
    for doc_id, loc_label, chunk_snip, meta_snip, bm25_score in rows:
        entry = hits.get(doc_id)
        snip = (chunk_snip or "").strip() or (meta_snip or "").strip()
        if entry is None:
            hits[doc_id] = {
                "rank": float(bm25_score or 0.0),
                "locationLabel": str(loc_label or "Metadata"),
                "snippet": snip,
                "hitCount": 1,
            }
        else:
            entry["hitCount"] += 1
    return hits


def delete_photo_fts(resource_id: str) -> None:
    if connection.vendor != "sqlite" or not resource_id:
        return
    if not ensure_fts_tables():
        return
    with connection.cursor() as cursor:
        cursor.execute("DELETE FROM archive_photos_fts WHERE resource_id = %s", [resource_id])


def sync_photo_fts(photo: MediaResource) -> None:
    if connection.vendor != "sqlite":
        return
    if not ensure_fts_tables():
        return
    meta_parts = [
        photo.accession_id or "",
        photo.title or "",
        photo.caption or "",
        photo.category or "",
        photo.wing or "",
        photo.course_name or "",
        photo.batch_number or "",
        photo.course_designation or "",
        photo.capture_month or "",
        str(photo.year or ""),
        " ".join(photo.tags or []),
        " ".join(str(v) for k, v in (photo.custom_metadata or {}).items() if k not in PHOTO_SYSTEM_META_KEYS),
    ]
    roll_parts: List[str] = []
    roll = photo.named_roll if isinstance(photo.named_roll, dict) else {}
    for row_key in ("sitting", "standing1", "standing2"):
        for entry in roll.get(row_key) or []:
            if isinstance(entry, dict):
                roll_parts.extend(
                    [
                        str(entry.get("name", "")),
                        str(entry.get("role", "")),
                        str(entry.get("appointment", "")),
                        str(entry.get("faculty", "")),
                        " ".join(entry.get("personTags", []) or []),
                    ]
                )
            else:
                roll_parts.append(str(entry))

    with connection.cursor() as cursor:
        cursor.execute("DELETE FROM archive_photos_fts WHERE resource_id = %s", [photo.resource_id])
        cursor.execute(
            """
            INSERT INTO archive_photos_fts (resource_id, meta_text, roll_text)
            VALUES (%s, %s, %s)
            """,
            [photo.resource_id, " ".join(meta_parts), " ".join(roll_parts)],
        )


def search_photos_fts(raw_query: str) -> Optional[List[str]]:
    if connection.vendor != "sqlite":
        return None
    expr = _build_fts_match_expr(raw_query)
    if not expr or not ensure_fts_tables():
        return None
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT COUNT(*) FROM archive_photos_fts")
            cnt_row = cursor.fetchone()
            if (not cnt_row or cnt_row[0] == 0) and MediaResource.objects.exists():
                for m in MediaResource.objects.all():
                    sync_photo_fts(m)

            cursor.execute(
                """
                SELECT resource_id
                FROM archive_photos_fts
                WHERE archive_photos_fts MATCH %s
                ORDER BY bm25(archive_photos_fts) ASC
                LIMIT 200
                """,
                [expr],
            )
            return [str(r[0]) for r in cursor.fetchall()]
    except Exception:
        return None
