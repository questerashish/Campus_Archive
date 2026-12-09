"""Django Admin configuration for MCTE Mhow Archive (`archive/admin.py`)."""

from django.contrib import admin
from .models import (
    AiCapabilityConfig,
    AiConsentRecord,
    AiInferenceJob,
    AiProviderRegistry,
    AuditEventRecord,
    CampusUser,
    ControlledTag,
    DetectedFaceRecord,
    KnowledgeChunk,
    KnowledgeDocument,
    MediaResource,
    MetadataFieldConfig,
    PhotoCategory,
    TagGroup,
)


@admin.register(TagGroup)
class TagGroupAdmin(admin.ModelAdmin):
    list_display = ("key", "label", "scope", "input_mode", "allow_inline_add", "sort_order")
    list_filter = ("scope", "input_mode", "allow_inline_add")
    search_fields = ("key", "label")


@admin.register(MetadataFieldConfig)
class MetadataFieldConfigAdmin(admin.ModelAdmin):
    list_display = (
        "field_key",
        "label",
        "scope",
        "field_type",
        "tag_group_key",
        "visible",
        "required",
        "sort_order",
    )
    list_filter = ("scope", "field_type", "visible", "required")
    search_fields = ("field_key", "label")


@admin.register(CampusUser)
class CampusUserAdmin(admin.ModelAdmin):
    list_display = ("username", "display_name", "role", "department", "active")
    list_filter = ("role", "department", "active")
    search_fields = ("username", "display_name")


@admin.register(PhotoCategory)
class PhotoCategoryAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "wing")
    list_filter = ("wing",)
    search_fields = ("code", "name", "description")


@admin.register(ControlledTag)
class ControlledTagAdmin(admin.ModelAdmin):
    list_display = ("code", "canonical_label", "group_key", "applies_to_role", "namespace", "status")
    list_filter = ("group_key", "applies_to_role", "namespace", "status")
    search_fields = ("code", "canonical_label")


@admin.register(MediaResource)
class MediaResourceAdmin(admin.ModelAdmin):
    list_display = (
        "accession_id",
        "title",
        "category",
        "wing",
        "year",
        "uploaded_by",
    )
    list_filter = ("category", "wing", "decade")
    search_fields = ("accession_id", "title", "caption", "course_designation")


@admin.register(AuditEventRecord)
class AuditEventRecordAdmin(admin.ModelAdmin):
    list_display = (
        "timestamp",
        "actor_username",
        "actor_role",
        "action",
        "target_id",
    )
    list_filter = ("actor_role", "action")
    search_fields = ("action", "details", "target_id")


@admin.register(KnowledgeDocument)
class KnowledgeDocumentAdmin(admin.ModelAdmin):
    list_display = (
        "accession_id",
        "title",
        "doc_type",
        "wing",
        "year",
        "visibility",
        "indexing_status",
        "file_name",
    )
    list_filter = ("doc_type", "wing", "visibility", "indexing_status")
    search_fields = ("accession_id", "title", "author", "course_name", "summary", "file_name")


@admin.register(KnowledgeChunk)
class KnowledgeChunkAdmin(admin.ModelAdmin):
    list_display = ("doc", "chunk_index", "location_label")
    list_filter = ("location_label",)
    search_fields = ("doc__doc_id", "location_label", "content")


@admin.register(AiProviderRegistry)
class AiProviderRegistryAdmin(admin.ModelAdmin):
    list_display = ("provider_id", "name", "adapter_type", "endpoint_url", "enabled", "health_status")
    list_filter = ("adapter_type", "enabled")


@admin.register(AiCapabilityConfig)
class AiCapabilityConfigAdmin(admin.ModelAdmin):
    list_display = ("capability_key", "label", "enabled", "is_biometric", "model_adapter", "similarity_threshold")
    list_filter = ("enabled", "is_biometric")


@admin.register(AiConsentRecord)
class AiConsentRecordAdmin(admin.ModelAdmin):
    list_display = ("consent_id", "collection_name", "biometric_allowed", "active", "retention_days", "approved_by")
    list_filter = ("biometric_allowed", "active")


@admin.register(AiInferenceJob)
class AiInferenceJobAdmin(admin.ModelAdmin):
    list_display = ("job_id", "resource", "capability_key", "status", "is_biometric", "submitted_by")
    list_filter = ("capability_key", "status", "is_biometric")


@admin.register(DetectedFaceRecord)
class DetectedFaceRecordAdmin(admin.ModelAdmin):
    list_display = ("face_id", "photo", "face_index", "status", "suggested_name", "confirmed_name", "similarity")
    list_filter = ("status", "confirmed_role")
    exclude = ("embedding",)
