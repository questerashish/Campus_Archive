"""
Pure Django ORM Models for MCTE Mhow Campus Photo Archive (`archive/models.py`).
Supports strictly two user roles (`admin` and `archive_manager`), where `admin`
creates and manages `archive_manager` accounts and `archive_manager` handles all
photo uploads, photo metadata, tags, and categories.
"""

from __future__ import annotations

import hashlib
import hmac
from typing import Any, Dict
from django.contrib.auth.hashers import check_password, make_password
from django.db import models


# WordPress-style publish workflow shared by photos & documents.
STATUS_DRAFT = "draft"
STATUS_PENDING = "pending"
STATUS_PUBLISHED = "published"
STATUS_TRASH = "trash"
POST_STATUSES = (STATUS_DRAFT, STATUS_PENDING, STATUS_PUBLISHED, STATUS_TRASH)

# Content types used by TagGroup.content_types / ControlledTag.content_types /
# MetadataFieldConfig.applies_to_types ("Show When" rules). Empty list or "*" = all.
CONTENT_COURSE_PHOTO = "course_photo"
CONTENT_EVENT_PHOTO = "event_photo"
CONTENT_DOCUMENT = "document"
CONTENT_TYPES = (CONTENT_COURSE_PHOTO, CONTENT_EVENT_PHOTO, CONTENT_DOCUMENT)

_COURSE_CATEGORY_NAMES = {"course portrait", "laboratory & instruction", "satcom & engineering"}


def photo_content_type(category: str) -> str:
    """Mirrors `isCoursePhoto()` in core.js: course/lab categories are Course Photos."""
    low = (category or "").strip().lower()
    if low in _COURSE_CATEGORY_NAMES or "course" in low or "lab" in low:
        return CONTENT_COURSE_PHOTO
    return CONTENT_EVENT_PHOTO


def hash_password(raw_password: str) -> str:
    return make_password(raw_password)


def _legacy_sha256(raw_password: str) -> str:
    return hashlib.sha256(f"mcte_salt::{raw_password}".encode("utf-8")).hexdigest()


class CampusUser(models.Model):
    ROLE_ADMIN = "admin"
    ROLE_ARCHIVE_MANAGER = "archive_manager"

    ROLE_CHOICES = [
        (ROLE_ADMIN, "Admin"),
        (ROLE_ARCHIVE_MANAGER, "Archive Manager"),
    ]

    user_id = models.CharField(max_length=64, unique=True)
    username = models.CharField(max_length=64, unique=True)
    display_name = models.CharField(max_length=160)
    role = models.CharField(
        max_length=32, choices=ROLE_CHOICES, default=ROLE_ARCHIVE_MANAGER
    )
    department = models.CharField(max_length=120, default="Signal Wing")
    active = models.BooleanField(default=True)
    password_hash = models.CharField(max_length=128)
    # Per-user "Screen Options" (visible columns, items per page, grid/list view).
    screen_options = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["role", "username"]

    def set_raw_password(self, raw_password: str) -> None:
        self.password_hash = hash_password(raw_password)

    def verify_password(self, raw_password: str) -> bool:
        if "$" in (self.password_hash or ""):
            return check_password(raw_password, self.password_hash)
        return hmac.compare_digest(self.password_hash or "", _legacy_sha256(raw_password))

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.user_id,
            "username": self.username,
            "displayName": self.display_name,
            "role": self.role,
            "roleLabel": "Admin" if self.role == self.ROLE_ADMIN else "Archive Manager",
            "department": self.department,
            "active": self.active,
            "screenOptions": self.screen_options or {},
        }

    def __str__(self) -> str:
        return f"{self.display_name} ({self.username} - {self.role})"


class PhotoCategory(models.Model):
    category_id = models.CharField(max_length=64, unique=True)
    code = models.CharField(max_length=64, unique=True)
    name = models.CharField(max_length=160)
    slug = models.CharField(max_length=140, blank=True, default="")
    parent_id = models.CharField(max_length=64, blank=True, default="")
    wing = models.CharField(max_length=120, default="Signal Wing")
    description = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.category_id,
            "code": self.code,
            "name": self.name,
            "slug": self.slug or self.name.lower().replace(" ", "-"),
            "parentId": self.parent_id or "",
            "wing": self.wing,
            "description": self.description,
        }

    def __str__(self) -> str:
        return f"{self.code} — {self.name}"


class TagGroup(models.Model):
    SCOPE_PHOTO = "photo"
    SCOPE_PERSON = "person"
    SCOPE_CHOICES = [
        (SCOPE_PHOTO, "Photo"),
        (SCOPE_PERSON, "Person Cell"),
    ]

    INPUT_DROPDOWN_OTHER = "dropdown_with_other"
    INPUT_COMMA_TAGS = "comma_tags"
    INPUT_CHOICES = [
        (INPUT_DROPDOWN_OTHER, "Dropdown with + Other"),
        (INPUT_COMMA_TAGS, "Comma-separated Tags"),
    ]

    group_id = models.CharField(max_length=64, unique=True)
    key = models.CharField(max_length=64, unique=True)
    label = models.CharField(max_length=120)
    scope = models.CharField(max_length=24, choices=SCOPE_CHOICES, default=SCOPE_PERSON)
    input_mode = models.CharField(
        max_length=32, choices=INPUT_CHOICES, default=INPUT_DROPDOWN_OTHER
    )
    allow_inline_add = models.BooleanField(default=True)
    content_types = models.JSONField(default=list, blank=True)
    sort_order = models.IntegerField(default=10)

    class Meta:
        ordering = ["sort_order", "label"]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.group_id,
            "key": self.key,
            "label": self.label,
            "scope": self.scope,
            "inputMode": self.input_mode,
            "allowInlineAdd": self.allow_inline_add,
            "contentTypes": self.content_types or ["*"],
            "sortOrder": self.sort_order,
        }

    def __str__(self) -> str:
        return f"{self.label} ({self.key})"


class ControlledTag(models.Model):
    tag_id = models.CharField(max_length=64, unique=True)
    namespace = models.CharField(max_length=64, default="subject")
    group_key = models.CharField(max_length=64, blank=True, default="subject")
    applies_to_role = models.CharField(max_length=32, blank=True, default="")
    code = models.CharField(max_length=120, unique=True)
    canonical_label = models.CharField(max_length=160)
    slug = models.CharField(max_length=140, blank=True, default="")
    content_types = models.JSONField(default=list, blank=True)
    synonyms = models.JSONField(default=list, blank=True)
    status = models.CharField(max_length=32, default="active")

    class Meta:
        ordering = ["namespace", "canonical_label"]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.tag_id,
            "namespace": self.namespace,
            "groupKey": self.group_key or self.namespace,
            "appliesToRole": self.applies_to_role or "",
            "code": self.code,
            "canonicalLabel": self.canonical_label,
            "slug": self.slug or self.canonical_label.lower().replace(" ", "-"),
            "contentTypes": self.content_types or ["*"],
            "synonyms": self.synonyms or [],
            "status": self.status,
        }

    def __str__(self) -> str:
        return f"{self.code} ({self.canonical_label})"


class MetadataFieldConfig(models.Model):
    SCOPE_PHOTO = "photo"
    SCOPE_PERSON_CELL = "person_cell"
    SCOPE_CHOICES = [
        (SCOPE_PHOTO, "Photo Form"),
        (SCOPE_PERSON_CELL, "Person Cell"),
    ]

    TYPE_TEXT = "text"
    TYPE_NUMBER = "number"
    TYPE_TEXTAREA = "textarea"
    TYPE_DROPDOWN_OTHER = "dropdown_with_other"
    TYPE_COMMA_TAGS = "comma_tags"
    TYPE_CHOICES = [
        (TYPE_TEXT, "Text"),
        (TYPE_NUMBER, "Number"),
        (TYPE_TEXTAREA, "Textarea"),
        (TYPE_DROPDOWN_OTHER, "Dropdown with + Other"),
        (TYPE_COMMA_TAGS, "Comma-separated Tags"),
    ]

    field_id = models.CharField(max_length=64, unique=True)
    field_key = models.CharField(max_length=64, unique=True)
    label = models.CharField(max_length=120)
    scope = models.CharField(max_length=24, choices=SCOPE_CHOICES, default=SCOPE_PHOTO)
    field_type = models.CharField(max_length=32, choices=TYPE_CHOICES, default=TYPE_TEXT)
    tag_group_key = models.CharField(max_length=64, blank=True, default="")
    placeholder = models.CharField(max_length=200, blank=True, default="")
    required = models.BooleanField(default=False)
    visible = models.BooleanField(default=True)
    show_in_public_filter = models.BooleanField(default=False)
    is_core = models.BooleanField(default=False)
    applies_to_types = models.JSONField(default=list, blank=True)
    sort_order = models.IntegerField(default=100)

    class Meta:
        ordering = ["scope", "sort_order", "label"]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.field_id,
            "fieldKey": self.field_key,
            "label": self.label,
            "scope": self.scope,
            "fieldType": self.field_type,
            "tagGroupKey": self.tag_group_key,
            "placeholder": self.placeholder,
            "required": self.required,
            "visible": self.visible,
            "showInPublicFilter": self.show_in_public_filter,
            "isCore": self.is_core,
            "appliesToTypes": self.applies_to_types or ["*"],
            "sortOrder": self.sort_order,
        }

    def __str__(self) -> str:
        return f"{self.label} [{self.scope}:{self.field_key}]"


# Keys kept inside MediaResource.custom_metadata for internal bookkeeping (crop original, background
# OCR queue). They are never shown as custom fields, never indexed, and survive metadata edits.
PHOTO_SYSTEM_META_KEYS = ("originalImageUrl", "cropBox", "ocrQueue")


class MediaResource(models.Model):
    resource_id = models.CharField(max_length=64, unique=True)
    accession_id = models.CharField(max_length=64, unique=True)
    title = models.CharField(max_length=255)
    caption = models.TextField(blank=True)
    image_url = models.TextField()
    fallback_image_url = models.TextField(blank=True, null=True)
    category = models.CharField(max_length=120, default="Course Portrait")
    capture_date = models.CharField(max_length=64, blank=True)
    capture_month = models.CharField(max_length=32, blank=True, default="")
    year = models.IntegerField(default=2026)
    decade = models.CharField(max_length=16, default="2020s")
    wing = models.CharField(max_length=120, default="Signal Wing")
    course_name = models.CharField(max_length=80, blank=True, default="")
    batch_number = models.CharField(max_length=64, blank=True, default="")
    course_designation = models.CharField(max_length=120, blank=True)
    location = models.CharField(max_length=120, default="Mhow, MP")
    photographer = models.CharField(max_length=120, blank=True, default="")
    cabinet_drawer = models.CharField(max_length=64, blank=True, default="")
    format_caption = models.CharField(max_length=160, blank=True, default="")
    original_checksum = models.CharField(max_length=128)
    uploaded_by = models.CharField(max_length=64, default="manager")
    status = models.CharField(max_length=24, default="published", db_index=True)
    trashed_at = models.CharField(max_length=64, blank=True, default="")
    categories = models.JSONField(default=list, blank=True)
    tags = models.JSONField(default=list, blank=True)
    named_roll = models.JSONField(default=dict, blank=True)
    custom_metadata = models.JSONField(default=dict, blank=True)
    # "image" (default) or "video". Videos are only stored and played: no OCR / AI analysis.
    # For a video, image_url holds its poster frame and media_url the video file itself.
    media_type = models.CharField(max_length=16, default="image", db_index=True)
    media_url = models.TextField(blank=True, default="")
    duration_sec = models.FloatField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-year", "accession_id"]

    @property
    def is_video(self) -> bool:
        return self.media_type == "video"

    def to_dict(self) -> Dict[str, Any]:
        combined_course = self.course_designation or " ".join(
            x for x in (self.course_name, self.batch_number) if x
        ).strip()
        image_filename = ""
        if (self.image_url or "").startswith("/uploads/"):
            image_filename = self.image_url.rsplit("/", 1)[-1]
        cats = list(self.categories or [])
        if self.category and self.category not in cats:
            cats.insert(0, self.category)
        return {
            "id": self.resource_id,
            "accessionId": self.accession_id,
            "title": self.title,
            "caption": self.caption,
            "imageUrl": self.image_url,
            "imageFilename": image_filename,
            "fallbackImageUrl": self.fallback_image_url
            or "/src/assets/images/archive_campus_arch_1975_1796666730555.jpg",
            "category": self.category,
            "categories": cats,
            "contentType": photo_content_type(self.category),
            "captureDate": self.capture_date,
            "captureMonth": self.capture_month,
            "year": self.year,
            "decade": self.decade,
            "wing": self.wing,
            "courseName": self.course_name,
            "batchNumber": self.batch_number,
            "courseDesignation": combined_course,
            "location": self.location,
            "originalChecksum": self.original_checksum,
            "uploadedBy": self.uploaded_by,
            "status": self.status or "published",
            "trashedAt": self.trashed_at or "",
            "tags": self.tags or [],
            "namedRoll": self.named_roll
            or {"sitting": [], "standing1": [], "standing2": []},
            # User-facing custom fields only; internal bookkeeping keys are exposed separately.
            "customMetadata": {k: v for k, v in (self.custom_metadata or {}).items() if k not in PHOTO_SYSTEM_META_KEYS},
            "originalImageUrl": str((self.custom_metadata or {}).get("originalImageUrl") or ""),
            "ocrQueue": (self.custom_metadata or {}).get("ocrQueue") or None,
            "mediaType": self.media_type or "image",
            "videoUrl": self.media_url if self.media_type == "video" else "",
            "durationSec": self.duration_sec,
        }

    def __str__(self) -> str:
        return f"{self.accession_id} — {self.title}"


class AuditEventRecord(models.Model):
    audit_id = models.CharField(max_length=64, unique=True)
    timestamp = models.CharField(max_length=64)
    actor_username = models.CharField(max_length=64)
    actor_role = models.CharField(max_length=64)
    action = models.CharField(max_length=120)
    target_id = models.CharField(max_length=120)
    details = models.TextField()

    class Meta:
        ordering = ["-id"]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.audit_id,
            "timestamp": self.timestamp,
            "actorUsername": self.actor_username,
            "actorRole": self.actor_role,
            "action": self.action,
            "targetId": self.target_id,
            "details": self.details,
        }

    def __str__(self) -> str:
        return f"[{self.timestamp}] {self.action} ({self.actor_username})"


class AiProviderRegistry(models.Model):
    """Registered offline or approved LAN AI inference adapters."""

    ADAPTER_RAPIDOCR = "rapidocr_local"
    ADAPTER_OLLAMA = "ollama_local"
    ADAPTER_OPENCV_FACE = "opencv_face_local"
    ADAPTER_LAN_HTTP = "lan_ai_http"
    ADAPTER_HASH = "local_hash"

    provider_id = models.CharField(max_length=64, unique=True)
    name = models.CharField(max_length=160)
    adapter_type = models.CharField(max_length=64, default=ADAPTER_LAN_HTTP)
    endpoint_url = models.CharField(max_length=255, blank=True, default="")
    model_version = models.CharField(max_length=160, blank=True, default="")
    enabled = models.BooleanField(default=True)
    telemetry_disabled = models.BooleanField(default=True)
    download_disabled = models.BooleanField(default=True)
    health_status = models.CharField(max_length=64, default="unknown")
    last_health_check = models.CharField(max_length=64, blank=True, default="")
    created_by = models.CharField(max_length=64, default="admin")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["provider_id"]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.provider_id,
            "name": self.name,
            "adapterType": self.adapter_type,
            "endpointUrl": self.endpoint_url,
            "modelVersion": self.model_version,
            "enabled": self.enabled,
            "telemetryDisabled": self.telemetry_disabled,
            "downloadDisabled": self.download_disabled,
            "healthStatus": self.health_status,
            "lastHealthCheck": self.last_health_check,
        }


class AiCapabilityConfig(models.Model):
    """Per-capability control toggle, provider binding, allowed collections, and safety gates."""

    TRIGGER_MANUAL = "manual"
    TRIGGER_ON_UPLOAD = "on_upload"

    capability_key = models.CharField(max_length=64, unique=True)
    label = models.CharField(max_length=160)
    is_biometric = models.BooleanField(default=False)
    enabled = models.BooleanField(default=False)
    provider_id = models.CharField(max_length=64, blank=True, default="")
    model_adapter = models.CharField(max_length=160, blank=True, default="")
    allowed_collections = models.JSONField(default=list, blank=True)
    trigger_policy = models.CharField(max_length=32, default=TRIGGER_MANUAL)
    timeout_seconds = models.IntegerField(default=60)
    retry_limit = models.IntegerField(default=1)
    consent_required = models.BooleanField(default=False)
    institutional_approval_ref = models.CharField(max_length=160, blank=True, default="")
    similarity_threshold = models.FloatField(default=0.38)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["is_biometric", "capability_key"]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "key": self.capability_key,
            "label": self.label,
            "isBiometric": self.is_biometric,
            "enabled": self.enabled,
            "providerId": self.provider_id,
            "modelAdapter": self.model_adapter,
            "allowedCollections": self.allowed_collections or [],
            "triggerPolicy": self.trigger_policy,
            "timeoutSeconds": self.timeout_seconds,
            "retryLimit": self.retry_limit,
            "consentRequired": self.consent_required,
            "institutionalApprovalRef": self.institutional_approval_ref,
            "similarityThreshold": self.similarity_threshold,
        }


class AiConsentRecord(models.Model):
    """Opt-in institutional consent & retention rules scoped to specific collections."""

    consent_id = models.CharField(max_length=64, unique=True)
    collection_name = models.CharField(max_length=160)
    purpose = models.CharField(max_length=255)
    approved_by = models.CharField(max_length=64)
    license_terms = models.CharField(max_length=160, default="Non-commercial institutional evaluation")
    retention_days = models.IntegerField(default=30)
    biometric_allowed = models.BooleanField(default=False)
    active = models.BooleanField(default=True)
    expires_at = models.CharField(max_length=64, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-id"]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.consent_id,
            "collectionName": self.collection_name,
            "purpose": self.purpose,
            "approvedBy": self.approved_by,
            "licenseTerms": self.license_terms,
            "retentionDays": self.retention_days,
            "biometricAllowed": self.biometric_allowed,
            "active": self.active,
            "expiresAt": self.expires_at,
        }


class AiInferenceJob(models.Model):
    """Provider-independent AI inference job & mandatory human review queue."""

    STATUS_QUEUED = "queued"
    STATUS_RUNNING = "running"
    STATUS_NEEDS_REVIEW = "needs_review"
    STATUS_APPROVED = "approved"
    STATUS_REJECTED = "rejected"
    STATUS_CANCELLED = "cancelled"
    STATUS_REMOVED = "removed"

    job_id = models.CharField(max_length=64, unique=True)
    resource = models.ForeignKey(
        MediaResource,
        to_field="resource_id",
        db_column="resource_id",
        related_name="ai_jobs",
        on_delete=models.CASCADE,
    )
    capability_key = models.CharField(max_length=64, db_index=True)
    provider_id = models.CharField(max_length=64, blank=True, default="")
    model_adapter = models.CharField(max_length=160, blank=True, default="")
    status = models.CharField(max_length=32, default=STATUS_QUEUED)
    is_biometric = models.BooleanField(default=False)
    suggested_payload = models.JSONField(default=dict, blank=True)
    reviewed_by = models.CharField(max_length=64, blank=True, default="")
    review_note = models.TextField(blank=True, default="")
    reviewed_at = models.CharField(max_length=64, blank=True, default="")
    submitted_by = models.CharField(max_length=64, default="manager")
    error_message = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-id"]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.job_id,
            "resourceId": self.resource_id,
            "capabilityKey": self.capability_key,
            "providerId": self.provider_id,
            "modelAdapter": self.model_adapter,
            "status": self.status,
            "isBiometric": self.is_biometric,
            "suggestedPayload": {} if self.status == self.STATUS_REMOVED else (self.suggested_payload or {}),
            "reviewedBy": self.reviewed_by,
            "reviewNote": self.review_note,
            "reviewedAt": self.reviewed_at,
            "submittedBy": self.submitted_by,
            "errorMessage": self.error_message,
        }


class DetectedFaceRecord(models.Model):
    """
    Restricted biometric face detection & SFace 128-D embedding record per photo.
    Never serialized into public `MediaResource.to_dict()` or returned to anonymous visitors.
    """

    STATUS_PENDING = "pending_review"
    STATUS_CONFIRMED = "confirmed"
    STATUS_REJECTED = "rejected"

    face_id = models.CharField(max_length=64, unique=True)
    photo = models.ForeignKey(
        MediaResource,
        to_field="resource_id",
        db_column="photo_id",
        related_name="face_records",
        on_delete=models.CASCADE,
    )
    job_id = models.CharField(max_length=64, blank=True, default="")
    face_index = models.IntegerField(default=1)
    # Normalized percentage coordinates {x, y, w, h} in 0..100 for responsive box overlays
    bbox = models.JSONField(default=dict, blank=True)
    # Internal 128-D L2-normalized SFace embedding (excluded from to_dict())
    embedding = models.JSONField(default=list, blank=True)
    cluster_label = models.CharField(max_length=64, blank=True, default="")
    suggested_name = models.CharField(max_length=160, blank=True, default="")
    similarity = models.FloatField(default=0.0)
    confirmed_name = models.CharField(max_length=160, blank=True, default="")
    confirmed_role = models.CharField(max_length=64, blank=True, default="Student")
    status = models.CharField(max_length=32, default=STATUS_PENDING)
    reviewed_by = models.CharField(max_length=64, blank=True, default="")
    reviewed_at = models.CharField(max_length=64, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["photo_id", "face_index", "id"]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.face_id,
            "photoId": self.photo_id,
            "jobId": self.job_id,
            "faceIndex": self.face_index,
            "bbox": self.bbox or {"x": 0, "y": 0, "w": 0, "h": 0},
            "clusterLabel": self.cluster_label,
            "suggestedName": self.suggested_name,
            "similarity": round(float(self.similarity or 0.0), 4),
            "confirmedName": self.confirmed_name,
            "confirmedRole": self.confirmed_role,
            "status": self.status,
            "reviewedBy": self.reviewed_by,
            "reviewedAt": self.reviewed_at,
        }


class KnowledgeDocument(models.Model):
    """
    Archived institutional documents (PDF, DOCX/DOC, PPTX, XLSX, TXT/MD)
    with full-text extraction, tag + month file naming, and Public vs Staff-Only access.
    """

    VISIBILITY_PUBLIC = "public"
    VISIBILITY_STAFF_ONLY = "staff_only"
    VISIBILITY_CHOICES = [
        (VISIBILITY_PUBLIC, "Public Archive"),
        (VISIBILITY_STAFF_ONLY, "Staff Only"),
    ]

    INDEX_PENDING = "pending"
    INDEX_INDEXING = "indexing"
    INDEX_READY = "ready"
    INDEX_FAILED = "failed"

    doc_id = models.CharField(max_length=64, unique=True)
    accession_id = models.CharField(max_length=64, unique=True)
    title = models.CharField(max_length=255)
    doc_type = models.CharField(max_length=120, default="Handbook / Manual")
    author = models.CharField(max_length=160, blank=True, default="")
    wing = models.CharField(max_length=120, default="Signal Wing")
    course_name = models.CharField(max_length=80, blank=True, default="")
    batch_number = models.CharField(max_length=64, blank=True, default="")
    capture_date = models.CharField(max_length=64, blank=True, default="")
    capture_month = models.CharField(max_length=32, blank=True, default="")
    year = models.IntegerField(default=2026)
    summary = models.TextField(blank=True, default="")
    file_url = models.TextField()
    file_name = models.CharField(max_length=255, blank=True, default="")
    file_ext = models.CharField(max_length=16, blank=True, default="")
    file_size_bytes = models.IntegerField(default=0)
    page_count = models.IntegerField(default=1)
    original_checksum = models.CharField(max_length=128)
    visibility = models.CharField(
        max_length=24, choices=VISIBILITY_CHOICES, default=VISIBILITY_PUBLIC
    )
    indexing_status = models.CharField(max_length=24, default=INDEX_READY)
    uploaded_by = models.CharField(max_length=64, default="manager")
    status = models.CharField(max_length=24, default="published", db_index=True)
    trashed_at = models.CharField(max_length=64, blank=True, default="")
    categories = models.JSONField(default=list, blank=True)
    tags = models.JSONField(default=list, blank=True)
    custom_metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-year", "-id"]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.doc_id,
            "accessionId": self.accession_id,
            "title": self.title,
            "docType": self.doc_type,
            "author": self.author,
            "wing": self.wing,
            "courseName": self.course_name,
            "batchNumber": self.batch_number,
            "captureDate": self.capture_date,
            "captureMonth": self.capture_month,
            "year": self.year,
            "summary": self.summary,
            "fileUrl": self.file_url,
            "fileName": self.file_name,
            "fileExt": self.file_ext,
            "fileSizeBytes": self.file_size_bytes,
            "pageCount": self.page_count,
            "originalChecksum": self.original_checksum,
            "visibility": self.visibility,
            "indexingStatus": self.indexing_status,
            "uploadedBy": self.uploaded_by,
            "status": self.status or "published",
            "trashedAt": self.trashed_at or "",
            "categories": self.categories or [],
            "tags": self.tags or [],
            "customMetadata": self.custom_metadata or {},
        }


class KnowledgeChunk(models.Model):
    """Extracted page / slide / section text + optional semantic embedding vector per document."""

    doc = models.ForeignKey(
        KnowledgeDocument,
        to_field="doc_id",
        db_column="doc_id",
        related_name="chunks",
        on_delete=models.CASCADE,
    )
    chunk_index = models.IntegerField(default=1)
    location_label = models.CharField(max_length=64, default="Page 1")
    content = models.TextField()
    embedding = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["doc_id", "chunk_index", "id"]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "chunkIndex": self.chunk_index,
            "locationLabel": self.location_label,
            "content": self.content,
        }


class ArchiveSettings(models.Model):
    """WordPress-style global archive settings singleton."""

    settings_id = models.CharField(max_length=32, unique=True, default="default")
    # General
    site_title = models.CharField(max_length=160, default="MCTE DIGITAL ARCHIVE")
    default_wing = models.CharField(max_length=120, default="Faculty of Combat Communication & Electronic Warfare (FCC&EW)")
    default_location = models.CharField(max_length=120, default="Mhow, MP")
    default_year = models.IntegerField(default=2026)
    # Media & Naming
    rename_pattern = models.CharField(max_length=120, default="{tag1}_{tag2}_{month}")
    max_upload_mb = models.IntegerField(default=50)
    default_enhance_preset = models.CharField(max_length=64, default="archival_restore")
    # Reading & Kiosk
    carousel_autoplay = models.BooleanField(default=True)
    carousel_interval_ms = models.IntegerField(default=5000)
    default_zoom_mode = models.CharField(max_length=32, default="contain")
    items_per_page = models.IntegerField(default=24)
    default_doc_visibility = models.CharField(max_length=24, default="public")
    # AI & OCR
    auto_ocr_on_upload = models.BooleanField(default=True)
    auto_tag_author_course = models.BooleanField(default=True)
    default_post_status = models.CharField(max_length=24, default="published")
    bulk_upload_status = models.CharField(max_length=24, default="draft")
    updated_at = models.DateTimeField(auto_now=True)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.settings_id,
            "siteTitle": self.site_title,
            "defaultWing": self.default_wing,
            "defaultLocation": self.default_location,
            "defaultYear": self.default_year,
            "renamePattern": self.rename_pattern,
            "maxUploadMb": self.max_upload_mb,
            "defaultEnhancePreset": self.default_enhance_preset,
            "carouselAutoplay": self.carousel_autoplay,
            "carouselIntervalMs": self.carousel_interval_ms,
            "defaultZoomMode": self.default_zoom_mode,
            "itemsPerPage": self.items_per_page,
            "defaultDocVisibility": self.default_doc_visibility,
            "autoOcrOnUpload": self.auto_ocr_on_upload,
            "autoTagAuthorCourse": self.auto_tag_author_course,
            "defaultPostStatus": self.default_post_status,
            "bulkUploadStatus": self.bulk_upload_status,
        }
