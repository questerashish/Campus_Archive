"""URL patterns for MCTE Mhow Campus Photo Archive Django App (`archive/urls.py`)."""

from django.urls import path
from . import views

urlpatterns = [
    path("", views.django_portal_view, name="kiosk_root"),
    path("django/", views.django_portal_view, name="django_portal"),
    path("src/assets/<path:asset_path>", views.serve_src_asset_view, name="serve_src_asset"),
    path("uploads/<path:upload_path>", views.serve_upload_view, name="serve_upload"),
    path("api/v1/health", views.health_view, name="api_health"),
    path("api/v1/bootstrap", views.bootstrap_view, name="api_bootstrap"),
    # Authentication
    path("api/v1/auth/login", views.auth_login_view, name="api_login"),
    path("api/v1/auth/logout", views.auth_logout_view, name="api_logout"),
    path("api/v1/auth/me", views.auth_me_view, name="api_me"),
    path("api/v1/auth/me/screen-options", views.screen_options_view, name="api_screen_options"),
    path("api/v1/audit", views.audit_log_view, name="api_audit"),
    # WordPress-style Settings & Bulk Actions
    path("api/v1/settings", views.settings_view, name="api_settings"),
    path("api/v1/bulk", views.bulk_action_view, name="api_bulk"),
    # Admin-Only Archive Manager User Management
    path("api/v1/users", views.users_collection_view, name="api_users"),
    path("api/v1/users/<str:username>", views.user_detail_view, name="api_user_detail"),
    # Archive Manager & Admin Photo Upload & Metadata Management
    path("api/v1/photos", views.photos_collection_view, name="api_photos"),
    path("api/v1/photos/analyze", views.analyze_photo_view, name="api_photo_analyze"),
    path("api/v1/photos/ocr-queue", views.ocr_queue_view, name="api_photo_ocr_queue"),
    path("api/v1/photos/<str:photo_id>/rescan-ocr", views.photo_rescan_ocr_view, name="api_photo_rescan_ocr"),
    path("api/v1/photos/<str:photo_id>/enhance", views.photo_enhance_view, name="api_photo_enhance"),
    path("api/v1/photos/<str:photo_id>/crop", views.photo_crop_view, name="api_photo_crop"),
    path("api/v1/people", views.people_collection_view, name="api_people"),
    path("api/v1/people/rename", views.people_rename_view, name="api_people_rename"),
    path("api/v1/photos/<str:photo_id>", views.photo_detail_view, name="api_photo_detail"),
    # Archive Manager & Admin Categories Management
    path("api/v1/categories", views.categories_collection_view, name="api_categories"),
    path("api/v1/categories/<str:category_id>", views.category_detail_view, name="api_category_detail"),
    # Archive Manager & Admin Tags Management
    path("api/v1/tags", views.tags_collection_view, name="api_tags"),
    path("api/v1/tags/merge", views.tags_merge_view, name="api_tags_merge"),
    path("api/v1/tags/bulk", views.tags_bulk_view, name="api_tags_bulk"),
    path("api/v1/tags/<str:tag_id>", views.tag_detail_view, name="api_tag_detail"),
    # Admin-Configurable Tag Groups & Metadata Field Schema
    path("api/v1/tag-groups", views.tag_groups_collection_view, name="api_tag_groups"),
    path("api/v1/tag-groups/<str:group_id>", views.tag_group_detail_view, name="api_tag_group_detail"),
    path("api/v1/field-configs", views.field_configs_collection_view, name="api_field_configs"),
    path("api/v1/field-configs/<str:field_id>", views.field_config_detail_view, name="api_field_config_detail"),
    # Offline / LAN AI Gateway, Provider Registry, Consent & Review Queue (Auth-gated; biometric disabled by default)
    path("api/v1/ai/catalogue", views.ai_catalogue_view, name="api_ai_catalogue"),
    path("api/v1/ai/providers", views.ai_providers_collection_view, name="api_ai_providers"),
    path("api/v1/ai/providers/<str:provider_id>/health", views.ai_provider_health_view, name="api_ai_provider_health"),
    path("api/v1/ai/providers/<str:provider_id>", views.ai_provider_detail_view, name="api_ai_provider_detail"),
    path("api/v1/ai/capabilities", views.ai_capabilities_collection_view, name="api_ai_capabilities"),
    path("api/v1/ai/capabilities/<str:cap_key>", views.ai_capability_detail_view, name="api_ai_capability_detail"),
    path("api/v1/ai/consents", views.ai_consents_collection_view, name="api_ai_consents"),
    path("api/v1/ai/consents/<str:consent_id>/revoke", views.ai_consent_revoke_view, name="api_ai_consent_revoke"),
    path("api/v1/ai/jobs", views.ai_jobs_collection_view, name="api_ai_jobs"),
    path("api/v1/ai/jobs/<str:job_id>/review", views.ai_job_review_view, name="api_ai_job_review"),
    path("api/v1/ai/jobs/<str:job_id>/cancel", views.ai_job_cancel_view, name="api_ai_job_cancel"),
    path("api/v1/ai/jobs/<str:job_id>", views.ai_job_detail_view, name="api_ai_job_detail"),
    # Per-Photo Facial Recognition & Human Tagging (Auth + Opt-In Consent + Admin Toggle Required)
    path("api/v1/ai/photos/<str:photo_id>/faces", views.ai_photo_faces_view, name="api_ai_photo_faces"),
    path("api/v1/ai/photos/<str:photo_id>/recognize-faces", views.ai_photo_recognize_faces_view, name="api_ai_recognize_faces"),
    path("api/v1/ai/faces/purge", views.ai_faces_purge_view, name="api_ai_faces_purge"),
    path("api/v1/ai/faces/<str:face_id>/confirm", views.ai_face_confirm_view, name="api_ai_face_confirm"),
    path("api/v1/ai/faces/<str:face_id>", views.ai_face_detail_view, name="api_ai_face_detail"),
    # Knowledge & Document Archive + Ollama Model Selection
    path("docs/<path:doc_path>", views.serve_doc_file_view, name="serve_doc_file"),
    path("api/v1/ai/ollama-models", views.ai_ollama_models_view, name="api_ai_ollama_models"),
    path("api/v1/docs/analyze", views.analyze_doc_view, name="api_docs_analyze"),
    path("api/v1/docs", views.docs_collection_view, name="api_docs_collection"),
    path("api/v1/videos", views.videos_collection_view, name="api_videos"),
    path("api/v1/docs/<str:doc_id>/rescan", views.doc_rescan_view, name="api_doc_rescan"),
    path("api/v1/docs/<str:doc_id>/preview", views.doc_preview_view, name="api_doc_preview"),
    path("api/v1/docs/<str:doc_id>/preview.pdf", views.doc_preview_pdf_view, name="api_doc_preview_pdf"),
    path("api/v1/docs/<str:doc_id>", views.doc_detail_view, name="api_doc_detail"),
]
