"""
WordPress-style curation services (`archive/curation.py`).

- Global `ArchiveSettings` singleton access + validated camelCase updates.
- Publish workflow helpers (Draft / Pending Review / Published / Trash).
- Tag usage counts across photos (incl. named-roll person tags) and documents.
- Tag rename / delete / merge propagation across every MediaResource & KnowledgeDocument.
- Bulk actions shared by the Manage console.
"""

from __future__ import annotations

import re
from typing import Any, Callable, Dict, Iterable, List, Optional, Set, Tuple

from django.db import transaction

from .models import (
    CONTENT_TYPES,
    POST_STATUSES,
    STATUS_DRAFT,
    STATUS_PUBLISHED,
    STATUS_TRASH,
    AiCapabilityConfig,
    ArchiveSettings,
    ControlledTag,
    KnowledgeDocument,
    MediaResource,
)
from .search_index import sync_document_fts, sync_photo_fts
from .services import utc_now_iso

# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------

_ZOOM_MODES = ("contain", "cover", "actual")
_VISIBILITIES = (KnowledgeDocument.VISIBILITY_PUBLIC, KnowledgeDocument.VISIBILITY_STAFF_ONLY)
_ASSIGNABLE_STATUSES = (STATUS_DRAFT, "pending", STATUS_PUBLISHED)
RENAME_TOKENS = ("{tag1}", "{tag2}", "{month}", "{year}", "{accession}")


def _as_bool(val: Any) -> bool:
    if isinstance(val, str):
        return val.strip().lower() in ("1", "true", "yes", "on")
    return bool(val)


def _clamp_int(lo: int, hi: int) -> Callable[[Any], int]:
    def _conv(val: Any) -> int:
        num = int(val)
        if num < lo or num > hi:
            raise ValueError(f"must be between {lo} and {hi}")
        return num

    return _conv


def _choice(options: Iterable[str]) -> Callable[[Any], str]:
    opts = tuple(options)

    def _conv(val: Any) -> str:
        s = str(val).strip()
        if s not in opts:
            raise ValueError(f"must be one of: {', '.join(opts)}")
        return s

    return _conv


def _text(max_len: int, allow_blank: bool = False) -> Callable[[Any], str]:
    def _conv(val: Any) -> str:
        s = str(val or "").strip()
        if not s and not allow_blank:
            raise ValueError("cannot be blank")
        return s[:max_len]

    return _conv


def _rename_pattern(val: Any) -> str:
    s = str(val or "").strip()
    if not s:
        raise ValueError("cannot be blank")
    if not any(tok in s for tok in RENAME_TOKENS):
        raise ValueError(f"must contain at least one of {', '.join(RENAME_TOKENS)}")
    leftover = re.sub(r"\{(tag1|tag2|month|year|accession)\}", "", s)
    if re.search(r"[{}]", leftover):
        raise ValueError(f"unknown token; supported: {', '.join(RENAME_TOKENS)}")
    if re.search(r"[^A-Za-z0-9_\- ]", leftover):
        raise ValueError("only letters, digits, '_', '-' allowed between tokens")
    return s[:120]


# camelCase key -> (model attribute, converter)
SETTINGS_SCHEMA: Dict[str, Tuple[str, Callable[[Any], Any]]] = {
    "siteTitle": ("site_title", _text(160)),
    "defaultWing": ("default_wing", _text(120, allow_blank=True)),
    "defaultLocation": ("default_location", _text(120, allow_blank=True)),
    "defaultYear": ("default_year", _clamp_int(1900, 2100)),
    "renamePattern": ("rename_pattern", _rename_pattern),
    "maxUploadMb": ("max_upload_mb", _clamp_int(1, 1024)),
    "defaultEnhancePreset": ("default_enhance_preset", _text(64)),
    "carouselAutoplay": ("carousel_autoplay", _as_bool),
    "carouselIntervalMs": ("carousel_interval_ms", _clamp_int(1500, 60000)),
    "defaultZoomMode": ("default_zoom_mode", _choice(_ZOOM_MODES)),
    "itemsPerPage": ("items_per_page", _clamp_int(6, 200)),
    "defaultDocVisibility": ("default_doc_visibility", _choice(_VISIBILITIES)),
    "autoOcrOnUpload": ("auto_ocr_on_upload", _as_bool),
    "autoTagAuthorCourse": ("auto_tag_author_course", _as_bool),
    "defaultPostStatus": ("default_post_status", _choice(_ASSIGNABLE_STATUSES)),
    "bulkUploadStatus": ("bulk_upload_status", _choice(_ASSIGNABLE_STATUSES)),
}


def get_archive_settings() -> ArchiveSettings:
    obj, _ = ArchiveSettings.objects.get_or_create(settings_id="default")
    return obj


def settings_payload() -> Dict[str, Any]:
    data = get_archive_settings().to_dict()
    cap = AiCapabilityConfig.objects.filter(capability_key="text_metadata").first()
    data["activeTextModel"] = (cap.model_adapter or "") if cap else ""
    data["renameTokens"] = list(RENAME_TOKENS)
    return data


def update_archive_settings(body: Dict[str, Any]) -> Tuple[Dict[str, Any], Dict[str, str]]:
    """Applies validated camelCase settings. Returns `(payload, errors)`; nothing saved on error."""
    obj = get_archive_settings()
    errors: Dict[str, str] = {}
    changes: Dict[str, Any] = {}
    for key, (attr, conv) in SETTINGS_SCHEMA.items():
        if key not in body:
            continue
        try:
            changes[attr] = conv(body[key])
        except (TypeError, ValueError) as exc:
            errors[key] = str(exc) or "invalid value"
    if errors:
        return settings_payload(), errors
    for attr, val in changes.items():
        setattr(obj, attr, val)
    obj.save()
    if "activeTextModel" in body:
        cap = AiCapabilityConfig.objects.filter(capability_key="text_metadata").first()
        if cap:
            cap.model_adapter = str(body["activeTextModel"] or "").strip()[:160]
            cap.save(update_fields=["model_adapter", "updated_at"])
    return settings_payload(), {}


def max_upload_bytes() -> int:
    return max(1, int(get_archive_settings().max_upload_mb or 50)) * 1024 * 1024


def upload_too_large(uploaded_file: Any = None, data_url: str = "") -> Optional[str]:
    """Returns an error message if the upload exceeds Settings → Max Upload Size."""
    limit = max_upload_bytes()
    size = 0
    if uploaded_file is not None:
        size = int(getattr(uploaded_file, "size", 0) or 0)
    elif data_url:
        size = (len(data_url) * 3) // 4
    if size > limit:
        return f"File is {size / 1048576:.1f} MB; the maximum upload size is {limit // 1048576} MB (Settings → Media)."
    return None


# ---------------------------------------------------------------------------
# Status workflow
# ---------------------------------------------------------------------------


def normalize_status(raw: Any, default: str) -> str:
    s = str(raw or "").strip().lower()
    if s == "pending_review":
        s = "pending"
    return s if s in POST_STATUSES else default


def set_item_status(item: Any, status: str) -> None:
    """Sets status on a MediaResource / KnowledgeDocument, maintaining `trashed_at`."""
    item.status = status
    item.trashed_at = utc_now_iso() if status == STATUS_TRASH else ""


def normalize_content_types(raw: Any) -> List[str]:
    if isinstance(raw, str):
        raw = [p.strip() for p in raw.split(",")]
    if not isinstance(raw, list):
        return []
    vals = [str(v).strip() for v in raw if str(v).strip()]
    if not vals or "*" in vals:
        return []
    return [v for v in dict.fromkeys(vals) if v in CONTENT_TYPES]


# ---------------------------------------------------------------------------
# Tag usage, rename, delete & merge
# ---------------------------------------------------------------------------

_ROLL_ROWS = ("sitting", "standing1", "standing2")


def _iter_roll_cells(named_roll: Any):
    if not isinstance(named_roll, dict):
        return
    for row in _ROLL_ROWS:
        for cell in named_roll.get(row) or []:
            if isinstance(cell, dict):
                yield cell


def tag_usage_counts() -> Dict[str, Dict[str, int]]:
    """`{lowercase_label: {"photos": n, "docs": m}}` across all non-trashed items."""
    usage: Dict[str, Dict[str, int]] = {}

    def _bump(label: str, key: str) -> None:
        k = label.strip().lower()
        if k:
            usage.setdefault(k, {"photos": 0, "docs": 0})[key] += 1

    for tags, roll in MediaResource.objects.exclude(status=STATUS_TRASH).values_list("tags", "named_roll"):
        seen: Set[str] = set()
        for t in tags or []:
            seen.add(str(t).strip().lower())
        for cell in _iter_roll_cells(roll):
            for t in cell.get("personTags") or []:
                seen.add(str(t).strip().lower())
        for k in seen:
            _bump(k, "photos")
    for (tags,) in KnowledgeDocument.objects.exclude(status=STATUS_TRASH).values_list("tags"):
        for k in {str(t).strip().lower() for t in tags or []}:
            _bump(k, "docs")
    return usage


def _replace_in_list(values: List[Any], old_lower: Set[str], new_label: Optional[str]) -> Tuple[List[str], bool]:
    out: List[str] = []
    seen: Set[str] = set()
    changed = False
    for v in values or []:
        s = str(v).strip()
        if s.lower() in old_lower:
            changed = True
            if not new_label:
                continue
            s = new_label
        if s.lower() in seen:
            changed = True
            continue
        seen.add(s.lower())
        out.append(s)
    return out, changed


def replace_tag_everywhere(old_labels: Iterable[str], new_label: Optional[str]) -> Dict[str, int]:
    """
    Renames (or removes when `new_label` is None) tag labels case-insensitively in
    photo tags, named-roll person tags, and document tags. Returns change counts.
    """
    old_lower = {str(o).strip().lower() for o in old_labels if str(o).strip()}
    counts = {"photos": 0, "docs": 0}
    if not old_lower:
        return counts
    with transaction.atomic():
        for photo in MediaResource.objects.all():
            new_tags, changed = _replace_in_list(photo.tags, old_lower, new_label)
            roll = photo.named_roll if isinstance(photo.named_roll, dict) else {}
            for cell in _iter_roll_cells(roll):
                ptags, pchanged = _replace_in_list(cell.get("personTags") or [], old_lower, new_label)
                if pchanged:
                    cell["personTags"] = ptags
                    changed = True
            if changed:
                photo.tags = new_tags
                photo.named_roll = roll
                photo.save(update_fields=["tags", "named_roll", "updated_at"])
                sync_photo_fts(photo)
                counts["photos"] += 1
        for doc in KnowledgeDocument.objects.all():
            new_tags, changed = _replace_in_list(doc.tags, old_lower, new_label)
            if changed:
                doc.tags = new_tags
                doc.save(update_fields=["tags", "updated_at"])
                sync_document_fts(doc)
                counts["docs"] += 1
    return counts


def merge_tags(target: ControlledTag, sources: List[ControlledTag]) -> Dict[str, int]:
    """Merges `sources` into `target`: relabels content, records synonyms, deletes sources."""
    labels = [s.canonical_label for s in sources if s.pk != target.pk]
    synonyms = list(target.synonyms or [])
    syn_lower = {x.lower() for x in synonyms} | {target.canonical_label.lower()}
    for s in sources:
        for cand in [s.canonical_label, *(s.synonyms or [])]:
            if cand and cand.lower() not in syn_lower:
                synonyms.append(cand)
                syn_lower.add(cand.lower())
    with transaction.atomic():
        counts = replace_tag_everywhere(labels, target.canonical_label)
        target.synonyms = synonyms
        target.save(update_fields=["synonyms"])
        ControlledTag.objects.filter(pk__in=[s.pk for s in sources if s.pk != target.pk]).delete()
    counts["merged"] = len(labels)
    return counts


# ---------------------------------------------------------------------------
# Bulk actions
# ---------------------------------------------------------------------------

BULK_ACTIONS = (
    "add_tags",
    "remove_tags",
    "set_category",
    "set_visibility",
    "set_status",
    "trash",
    "restore",
    "delete_permanently",
    "rescan_ocr",
)


def parse_tag_values(raw: Any) -> List[str]:
    if isinstance(raw, str):
        raw = re.split(r"[,\n]+", raw)
    if not isinstance(raw, list):
        return []
    return [v for v in dict.fromkeys(str(x).strip() for x in raw) if v]


def normalize_initial_status(raw: Any, default: str) -> str:
    """Status for a newly created item: new items can never start out in the Trash."""
    s = normalize_status(raw, default)
    return default if s == STATUS_TRASH else s


# ---------------------------------------------------------------- unique accession IDs
_ACC_SERIAL_RE = re.compile(r"^(?P<head>[A-Z]+-\d{4}-)(?P<num>\d{2,5})$")


def clean_accession_id(raw: Any) -> str:
    """Upper-case, hyphenated, filename-safe accession id (max 64 chars)."""
    s = re.sub(r"[^A-Za-z0-9_-]+", "-", str(raw or "").strip()).strip("-_").upper()
    return re.sub(r"-{2,}", "-", s)[:64]


def _accession_candidates(base: str):
    """base, then auto-incremented variants: MCTE-1999-0001 → 0002…; MCTE-2010-SIGS48 → -2, -3…"""
    yield base
    m = _ACC_SERIAL_RE.match(base)
    if m:
        width, n = len(m.group("num")), int(m.group("num"))
        for i in range(1, 100000):
            yield f"{m.group('head')}{str(n + i).zfill(width)}"[:64]
        return
    for i in range(2, 100000):
        suffix = f"-{i}"
        yield f"{base[:64 - len(suffix)]}{suffix}"


def unique_accession_id(raw: Any, model: Any = None, reserved: Iterable[str] = ()) -> str:
    """First free accession id at or after `raw` (auto-increments on a clash). `reserved` are ids
    already claimed elsewhere (e.g. other rows of a bulk queue) and are treated as taken."""
    model = model or MediaResource
    base = clean_accession_id(raw)
    if not base:
        return ""
    taken_extra = {clean_accession_id(r) for r in reserved if r}
    fields = ["accession_id"] + (["resource_id"] if hasattr(model, "resource_id") else [])
    for cand in _accession_candidates(base):
        if cand in taken_extra:
            continue
        clash = False
        for f in fields:
            if model.objects.filter(**{f"{f}__iexact": cand}).exists():
                clash = True
                break
        if not clash:
            return cand
    raise ValueError("No free accession id")
