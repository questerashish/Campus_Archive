"""
Companion AI Gateway, Local Ollama Configurator, Consents, Inference Job Queue,
and Opt-In Per-Photo Facial Recognition & Tagging Views (`archive/views/ai.py`).
"""

from __future__ import annotations

import uuid

from django.http import HttpRequest, JsonResponse

from ..ai_gateway import (
    check_provider_health,
    get_model_catalogue,
    has_valid_biometric_consent,
    is_collection_allowed,
    run_job_adapter,
    validate_internal_endpoint,
)
from ..face_recognition import cosine_similarity
from ..models import (
    AiCapabilityConfig,
    AiConsentRecord,
    AiInferenceJob,
    AiProviderRegistry,
    CampusUser,
    ControlledTag,
    DetectedFaceRecord,
    MediaResource,
    PhotoCategory,
)
from ..services import record_audit_event, utc_now_iso
from .common import (
    auth_or_error,
    optional_bootstrap,
    parse_int,
    parse_json_body,
    require_admin,
    require_staff,
)
from .photos import normalize_named_roll
from .taxonomy import ensure_tags_and_category_exist, normalize_tag_list


@require_staff
def ai_catalogue_view(request: HttpRequest, *, actor: CampusUser) -> JsonResponse:
    return JsonResponse(
        {
            "catalogue": get_model_catalogue(),
            "capabilities": [c.to_dict() for c in AiCapabilityConfig.objects.all()],
        }
    )


def ai_providers_collection_view(request: HttpRequest) -> JsonResponse:
    actor, err = auth_or_error(request)
    if err is not None:
        return err
    if request.method == "GET":
        return JsonResponse({"providers": [p.to_dict() for p in AiProviderRegistry.objects.all()]})

    if actor.role != CampusUser.ROLE_ADMIN:
        return JsonResponse({"error": "FORBIDDEN_ADMIN_ONLY"}, status=403)
    if request.method == "POST":
        body = parse_json_body(request)
        name = str(body.get("name", "")).strip()
        endpoint = str(body.get("endpointUrl", "")).strip()
        if not name or not endpoint:
            return JsonResponse(
                {"error": "INVALID_PROVIDER", "message": "Provider name and endpointUrl are required."},
                status=400,
            )
        if not validate_internal_endpoint(endpoint):
            return JsonResponse(
                {
                    "error": "EXTERNAL_ENDPOINT_BLOCKED",
                    "message": "Only localhost or internal LAN endpoints are permitted.",
                },
                status=400,
            )
        pid = str(body.get("providerId", "")).strip() or f"lan-{uuid.uuid4().hex[:6]}"
        prov, _created = AiProviderRegistry.objects.update_or_create(
            provider_id=pid,
            defaults={
                "name": name,
                "adapter_type": str(body.get("adapterType", AiProviderRegistry.ADAPTER_LAN_HTTP)).strip(),
                "endpoint_url": endpoint,
                "model_version": str(body.get("modelVersion", "")).strip(),
                "enabled": bool(body.get("enabled", True)),
                "telemetry_disabled": True,
                "download_disabled": True,
                "created_by": actor.username,
            },
        )
        record_audit_event(
            actor,
            "UPSERT_AI_PROVIDER",
            prov.provider_id,
            f"Admin configured AI provider '{prov.name}' ({prov.endpoint_url}).",
        )
        return JsonResponse(
            {"provider": prov.to_dict(), **optional_bootstrap(request, actor)},
            status=201,
        )
    return JsonResponse({"error": "METHOD_NOT_ALLOWED"}, status=405)


@require_staff
def ai_provider_health_view(
    request: HttpRequest, provider_id: str, *, actor: CampusUser
) -> JsonResponse:
    if request.method != "POST":
        return JsonResponse({"error": "METHOD_NOT_ALLOWED"}, status=405)
    prov = AiProviderRegistry.objects.filter(provider_id=provider_id).first()
    if not prov:
        return JsonResponse({"error": "PROVIDER_NOT_FOUND"}, status=404)
    res = check_provider_health(prov, utc_now_iso())
    res.update(optional_bootstrap(request, actor))
    return JsonResponse(res)


@require_admin
def ai_provider_detail_view(
    request: HttpRequest, provider_id: str, *, actor: CampusUser
) -> JsonResponse:
    prov = AiProviderRegistry.objects.filter(provider_id=provider_id).first()
    if not prov:
        return JsonResponse({"error": "PROVIDER_NOT_FOUND"}, status=404)
    if request.method == "PATCH":
        body = parse_json_body(request)
        if "enabled" in body:
            prov.enabled = bool(body["enabled"])
        if "name" in body and str(body["name"]).strip():
            prov.name = str(body["name"]).strip()
        if "endpointUrl" in body:
            ep = str(body["endpointUrl"]).strip()
            if not validate_internal_endpoint(ep):
                return JsonResponse({"error": "EXTERNAL_ENDPOINT_BLOCKED"}, status=400)
            prov.endpoint_url = ep
        if "modelVersion" in body:
            prov.model_version = str(body["modelVersion"]).strip()
        prov.save()
        record_audit_event(actor, "UPDATE_AI_PROVIDER", prov.provider_id, f"Admin updated provider '{prov.name}'.")
        return JsonResponse({"provider": prov.to_dict(), **optional_bootstrap(request, actor)})
    return JsonResponse({"error": "METHOD_NOT_ALLOWED"}, status=405)


@require_staff
def ai_capabilities_collection_view(request: HttpRequest, *, actor: CampusUser) -> JsonResponse:
    return JsonResponse({"capabilities": [c.to_dict() for c in AiCapabilityConfig.objects.all()]})


@require_admin
def ai_capability_detail_view(
    request: HttpRequest, cap_key: str, *, actor: CampusUser
) -> JsonResponse:
    if request.method != "PATCH":
        return JsonResponse({"error": "METHOD_NOT_ALLOWED"}, status=405)

    cap = AiCapabilityConfig.objects.filter(capability_key=cap_key).first()
    if not cap:
        return JsonResponse({"error": "CAPABILITY_NOT_FOUND"}, status=404)

    body = parse_json_body(request)
    if "providerId" in body:
        cap.provider_id = str(body["providerId"]).strip()
    if "modelAdapter" in body:
        cap.model_adapter = str(body["modelAdapter"]).strip()
    if "allowedCollections" in body and isinstance(body["allowedCollections"], list):
        cap.allowed_collections = [str(c).strip() for c in body["allowedCollections"] if str(c).strip()]
    if "triggerPolicy" in body and body["triggerPolicy"] in (
        AiCapabilityConfig.TRIGGER_MANUAL,
        AiCapabilityConfig.TRIGGER_ON_UPLOAD,
    ):
        cap.trigger_policy = str(body["triggerPolicy"])
    if "timeoutSeconds" in body:
        cap.timeout_seconds = max(5, min(600, parse_int(body["timeoutSeconds"], cap.timeout_seconds)))
    if "retryLimit" in body:
        cap.retry_limit = max(0, min(5, parse_int(body["retryLimit"], cap.retry_limit)))
    if "institutionalApprovalRef" in body:
        cap.institutional_approval_ref = str(body["institutionalApprovalRef"]).strip()
    if "similarityThreshold" in body:
        try:
            thr = float(body["similarityThreshold"])
            cap.similarity_threshold = max(0.15, min(0.90, round(thr, 3)))
        except (TypeError, ValueError):
            pass

    if "enabled" in body:
        want_enable = bool(body["enabled"])
        if want_enable and (cap.is_biometric or cap.consent_required):
            has_consent = AiConsentRecord.objects.filter(active=True, biometric_allowed=True).exists()
            if not cap.institutional_approval_ref or not has_consent:
                return JsonResponse(
                    {
                        "error": "BIOMETRIC_CONSENT_REQUIRED",
                        "message": "Enabling biometric capability requires institutionalApprovalRef and an active opt-in AiConsentRecord.",
                    },
                    status=403,
                )
        cap.enabled = want_enable

    cap.save()
    if not cap.enabled:
        AiInferenceJob.objects.filter(
            capability_key=cap.capability_key,
            status__in=[AiInferenceJob.STATUS_QUEUED, AiInferenceJob.STATUS_RUNNING],
        ).update(
            status=AiInferenceJob.STATUS_CANCELLED,
            error_message="Cancelled because capability was disabled.",
        )

    record_audit_event(
        actor,
        "UPDATE_AI_CAPABILITY",
        cap.capability_key,
        f"Admin updated capability '{cap.capability_key}' (enabled={cap.enabled}).",
    )
    return JsonResponse({"capability": cap.to_dict(), **optional_bootstrap(request, actor)})


@require_admin
def ai_consents_collection_view(request: HttpRequest, *, actor: CampusUser) -> JsonResponse:
    if request.method == "GET":
        return JsonResponse({"consents": [r.to_dict() for r in AiConsentRecord.objects.all()]})

    if request.method == "POST":
        body = parse_json_body(request)
        collection_name = str(body.get("collectionName", "")).strip()
        purpose = str(body.get("purpose", "")).strip()
        if not collection_name or not purpose:
            return JsonResponse(
                {"error": "VALIDATION_ERROR", "message": "collectionName and purpose are required."},
                status=400,
            )
        rec = AiConsentRecord.objects.create(
            consent_id=f"CNS-{uuid.uuid4().hex[:8].upper()}",
            collection_name=collection_name,
            purpose=purpose,
            approved_by=actor.username,
            license_terms=str(body.get("licenseTerms", "Non-commercial institutional evaluation")).strip(),
            retention_days=max(1, min(3650, parse_int(body.get("retentionDays"), 30))),
            biometric_allowed=bool(body.get("biometricAllowed", False)),
            active=True,
            expires_at=str(body.get("expiresAt", "")).strip(),
        )
        record_audit_event(
            actor,
            "CREATE_AI_CONSENT",
            rec.consent_id,
            f"Admin created consent '{rec.consent_id}' for '{rec.collection_name}' (biometric={rec.biometric_allowed}).",
        )
        return JsonResponse(
            {"consent": rec.to_dict(), **optional_bootstrap(request, actor)},
            status=201,
        )

    return JsonResponse({"error": "METHOD_NOT_ALLOWED"}, status=405)


@require_admin
def ai_consent_revoke_view(
    request: HttpRequest, consent_id: str, *, actor: CampusUser
) -> JsonResponse:
    if request.method != "POST":
        return JsonResponse({"error": "METHOD_NOT_ALLOWED"}, status=405)

    rec = AiConsentRecord.objects.filter(consent_id=consent_id).first()
    if not rec:
        return JsonResponse({"error": "CONSENT_NOT_FOUND"}, status=404)
    rec.active = False
    rec.save(update_fields=["active"])

    if not AiConsentRecord.objects.filter(active=True, biometric_allowed=True).exists():
        AiCapabilityConfig.objects.filter(is_biometric=True).update(enabled=False)
        AiInferenceJob.objects.filter(
            is_biometric=True,
            status__in=[AiInferenceJob.STATUS_QUEUED, AiInferenceJob.STATUS_RUNNING],
        ).update(
            status=AiInferenceJob.STATUS_CANCELLED,
            error_message="Cancelled on consent revocation.",
        )

    record_audit_event(actor, "REVOKE_AI_CONSENT", rec.consent_id, f"Admin revoked consent '{rec.consent_id}'.")
    return JsonResponse({"consent": rec.to_dict(), **optional_bootstrap(request, actor)})


@require_staff
def ai_jobs_collection_view(request: HttpRequest, *, actor: CampusUser) -> JsonResponse:
    if request.method == "GET":
        return JsonResponse({"jobs": [j.to_dict() for j in AiInferenceJob.objects.all()[:50]]})

    if request.method == "POST":
        body = parse_json_body(request)
        resource_id = str(body.get("resourceId", "")).strip()
        cap_key = str(body.get("capabilityKey", "")).strip()
        photo = MediaResource.objects.filter(resource_id=resource_id).first()
        if not photo:
            return JsonResponse({"error": "PHOTO_NOT_FOUND"}, status=404)
        cap = AiCapabilityConfig.objects.filter(capability_key=cap_key).first()
        if not cap:
            return JsonResponse({"error": "CAPABILITY_NOT_FOUND"}, status=404)
        if not cap.enabled:
            return JsonResponse(
                {"error": "CAPABILITY_DISABLED", "message": f"Capability '{cap.capability_key}' is disabled."},
                status=403,
            )
        if not is_collection_allowed(cap, photo.category):
            return JsonResponse(
                {
                    "error": "COLLECTION_NOT_ALLOWED",
                    "message": f"Collection '{photo.category}' is not authorized for '{cap.capability_key}'.",
                },
                status=403,
            )
        if cap.is_biometric or cap.consent_required:
            consent = has_valid_biometric_consent(photo.category)
            if not consent or not cap.institutional_approval_ref:
                return JsonResponse(
                    {
                        "error": "BIOMETRIC_CONSENT_REQUIRED",
                        "message": "Biometric inference requires an active opt-in consent record and institutional approval.",
                    },
                    status=403,
                )

        provider = AiProviderRegistry.objects.filter(provider_id=cap.provider_id).first()
        job = AiInferenceJob.objects.create(
            job_id=f"JOB-{uuid.uuid4().hex[:8].upper()}",
            resource_id=photo.resource_id,
            capability_key=cap.capability_key,
            provider_id=provider.provider_id if provider else cap.provider_id,
            model_adapter=cap.model_adapter,
            status=AiInferenceJob.STATUS_QUEUED,
            is_biometric=cap.is_biometric,
            submitted_by=actor.username,
        )
        run_job_adapter(
            job,
            photo,
            cap,
            provider,
            categories=list(PhotoCategory.objects.values_list("name", flat=True)),
            tags=list(ControlledTag.objects.values_list("canonical_label", flat=True)),
        )
        record_audit_event(
            actor,
            "SUBMIT_AI_JOB",
            job.job_id,
            f"{actor.display_name} ran '{cap.capability_key}' on '{photo.accession_id}' (status={job.status}).",
        )
        return JsonResponse(
            {"job": job.to_dict(), **optional_bootstrap(request, actor)},
            status=201,
        )

    return JsonResponse({"error": "METHOD_NOT_ALLOWED"}, status=405)


@require_staff
def ai_job_review_view(
    request: HttpRequest, job_id: str, *, actor: CampusUser
) -> JsonResponse:
    if request.method != "POST":
        return JsonResponse({"error": "METHOD_NOT_ALLOWED"}, status=405)
    job = AiInferenceJob.objects.filter(job_id=job_id).first()
    if not job:
        return JsonResponse({"error": "JOB_NOT_FOUND"}, status=404)

    body = parse_json_body(request)
    action = str(body.get("action", "")).strip().lower()
    note = str(body.get("reviewNote", "")).strip()
    if action not in ("approve", "reject"):
        return JsonResponse({"error": "INVALID_ACTION", "message": "action must be 'approve' or 'reject'."}, status=400)

    job.status = AiInferenceJob.STATUS_APPROVED if action == "approve" else AiInferenceJob.STATUS_REJECTED
    job.reviewed_by = actor.username
    job.review_note = note
    job.reviewed_at = utc_now_iso()
    job.save(update_fields=["status", "reviewed_by", "review_note", "reviewed_at", "updated_at"])

    if action == "approve" and not job.is_biometric and bool(body.get("applyToPhoto", False)):
        photo = MediaResource.objects.filter(resource_id=job.resource_id).first()
        fields = (job.suggested_payload or {}).get("fields") or {}
        if photo and isinstance(fields, dict):
            if fields.get("caption"):
                photo.caption = str(fields["caption"]).strip()
            if fields.get("tags"):
                merged = normalize_tag_list(list(photo.tags or []) + normalize_tag_list(fields["tags"]))
                photo.tags = merged
                ensure_tags_and_category_exist(photo.category, photo.tags, photo.wing, photo.named_roll)
            photo.save()

    record_audit_event(
        actor,
        "REVIEW_AI_JOB",
        job.job_id,
        f"{actor.display_name} marked AI job '{job.job_id}' ({job.capability_key}) as {job.status}.",
    )
    return JsonResponse({"job": job.to_dict(), **optional_bootstrap(request, actor)})


@require_staff
def ai_job_cancel_view(
    request: HttpRequest, job_id: str, *, actor: CampusUser
) -> JsonResponse:
    if request.method != "POST":
        return JsonResponse({"error": "METHOD_NOT_ALLOWED"}, status=405)
    job = AiInferenceJob.objects.filter(job_id=job_id).first()
    if not job:
        return JsonResponse({"error": "JOB_NOT_FOUND"}, status=404)
    job.status = AiInferenceJob.STATUS_CANCELLED
    job.error_message = "Cancelled by staff."
    job.save(update_fields=["status", "error_message", "updated_at"])
    record_audit_event(actor, "CANCEL_AI_JOB", job.job_id, f"Cancelled AI job '{job.job_id}'.")
    return JsonResponse({"job": job.to_dict(), **optional_bootstrap(request, actor)})


@require_staff
def ai_job_detail_view(
    request: HttpRequest, job_id: str, *, actor: CampusUser
) -> JsonResponse:
    job = AiInferenceJob.objects.filter(job_id=job_id).first()
    if not job:
        return JsonResponse({"error": "JOB_NOT_FOUND"}, status=404)
    if request.method == "GET":
        return JsonResponse({"job": job.to_dict()})
    if request.method == "DELETE":
        job.suggested_payload = {}
        job.status = AiInferenceJob.STATUS_REMOVED
        job.save(update_fields=["suggested_payload", "status", "updated_at"])
        record_audit_event(actor, "REMOVE_AI_OUTPUT", job.job_id, f"Removed retained AI output for '{job.job_id}'.")
        return JsonResponse(
            {"removed": job.job_id, "job": job.to_dict(), **optional_bootstrap(request, actor)}
        )
    return JsonResponse({"error": "METHOD_NOT_ALLOWED"}, status=405)


@require_staff
def ai_photo_faces_view(
    request: HttpRequest, photo_id: str, *, actor: CampusUser
) -> JsonResponse:
    photo = MediaResource.objects.filter(resource_id=photo_id).first()
    if not photo:
        return JsonResponse({"error": "PHOTO_NOT_FOUND"}, status=404)
    if photo.is_video:
        from .videos import not_for_video_response

        return not_for_video_response()
    faces = [f.to_dict() for f in DetectedFaceRecord.objects.filter(photo_id=photo.resource_id)]
    return JsonResponse({"photoId": photo.resource_id, "faces": faces})


@require_staff
def ai_photo_recognize_faces_view(
    request: HttpRequest, photo_id: str, *, actor: CampusUser
) -> JsonResponse:
    if request.method != "POST":
        return JsonResponse({"error": "METHOD_NOT_ALLOWED"}, status=405)

    photo = MediaResource.objects.filter(resource_id=photo_id).first()
    if not photo:
        return JsonResponse({"error": "PHOTO_NOT_FOUND"}, status=404)
    if photo.is_video:
        from .videos import not_for_video_response

        return not_for_video_response()
    cap = AiCapabilityConfig.objects.filter(capability_key="face_grouping").first()
    if not cap or not cap.enabled:
        return JsonResponse(
            {"error": "CAPABILITY_DISABLED", "message": "Facial recognition is disabled in Admin settings."},
            status=403,
        )
    if not is_collection_allowed(cap, photo.category):
        return JsonResponse(
            {
                "error": "COLLECTION_NOT_ALLOWED",
                "message": f"Collection '{photo.category}' is not authorized for facial recognition.",
            },
            status=403,
        )
    consent = has_valid_biometric_consent(photo.category)
    if not consent or not cap.institutional_approval_ref:
        return JsonResponse(
            {
                "error": "BIOMETRIC_CONSENT_REQUIRED",
                "message": "Biometric recognition requires active opt-in consent and institutional approval.",
            },
            status=403,
        )

    provider = AiProviderRegistry.objects.filter(provider_id=cap.provider_id).first()
    job = AiInferenceJob.objects.create(
        job_id=f"JOB-{uuid.uuid4().hex[:8].upper()}",
        resource_id=photo.resource_id,
        capability_key="face_grouping",
        provider_id=provider.provider_id if provider else cap.provider_id,
        model_adapter=cap.model_adapter,
        status=AiInferenceJob.STATUS_QUEUED,
        is_biometric=True,
        submitted_by=actor.username,
    )
    run_job_adapter(
        job,
        photo,
        cap,
        provider,
        categories=list(PhotoCategory.objects.values_list("name", flat=True)),
        tags=list(ControlledTag.objects.values_list("canonical_label", flat=True)),
    )
    faces = [f.to_dict() for f in DetectedFaceRecord.objects.filter(photo_id=photo.resource_id)]
    record_audit_event(
        actor,
        "RUN_FACE_RECOGNITION",
        photo.accession_id,
        f"{actor.display_name} ran offline face recognition on '{photo.accession_id}' ({len(faces)} faces detected).",
    )
    return JsonResponse({"job": job.to_dict(), "faces": faces, **optional_bootstrap(request, actor)})


@require_staff
def ai_face_confirm_view(
    request: HttpRequest, face_id: str, *, actor: CampusUser
) -> JsonResponse:
    if request.method != "POST":
        return JsonResponse({"error": "METHOD_NOT_ALLOWED"}, status=405)

    rec = DetectedFaceRecord.objects.filter(face_id=face_id).first()
    if not rec:
        return JsonResponse({"error": "FACE_NOT_FOUND"}, status=404)
    photo = MediaResource.objects.filter(resource_id=rec.photo_id).first()
    if not photo:
        return JsonResponse({"error": "PHOTO_NOT_FOUND"}, status=404)

    body = parse_json_body(request)
    if bool(body.get("reject", False)):
        rec.status = DetectedFaceRecord.STATUS_REJECTED
        rec.confirmed_name = ""
        rec.reviewed_by = actor.username
        rec.reviewed_at = utc_now_iso()
        rec.save(update_fields=["status", "confirmed_name", "reviewed_by", "reviewed_at", "updated_at"])
        record_audit_event(actor, "REJECT_FACE_MATCH", rec.face_id, f"Rejected face {rec.face_index} on '{photo.accession_id}'.")
        faces = [f.to_dict() for f in DetectedFaceRecord.objects.filter(photo_id=photo.resource_id)]
        return JsonResponse({"face": rec.to_dict(), "faces": faces, "photo": photo.to_dict(), **optional_bootstrap(request, actor)})

    confirmed_name = str(body.get("confirmedName", "")).strip()
    if not confirmed_name:
        return JsonResponse(
            {"error": "NAME_REQUIRED", "message": "Enter or select a person name to confirm this face."},
            status=400,
        )
    role = str(body.get("role", "Student")).strip() or "Student"
    if role.lower() == "staff":
        role = "Staff"
    elif role.lower() == "student":
        role = "Student"
    target_row = str(body.get("targetRow", "auto")).strip().lower()

    rec.confirmed_name = confirmed_name
    rec.confirmed_role = role
    rec.status = DetectedFaceRecord.STATUS_CONFIRMED
    rec.reviewed_by = actor.username
    rec.reviewed_at = utc_now_iso()
    rec.save(
        update_fields=[
            "confirmed_name",
            "confirmed_role",
            "status",
            "reviewed_by",
            "reviewed_at",
            "updated_at",
        ]
    )

    roll = normalize_named_roll(photo.named_roll)
    already_present = False
    low_name = confirmed_name.lower()
    for row_key in ("sitting", "standing1", "standing2"):
        for cell in roll.get(row_key, []):
            if str(cell.get("name", "")).strip().lower() == low_name:
                already_present = True
                break
        if already_present:
            break
    if not already_present:
        chosen_row = (
            target_row
            if target_row in ("sitting", "standing1", "standing2")
            else ("sitting" if role == "Staff" else "standing1")
        )
        roll[chosen_row].append(
            {
                "name": confirmed_name,
                "role": role,
                "appointment": "",
                "faculty": photo.wing,
                "personTags": [],
                "custom": {},
            }
        )
        photo.named_roll = roll
        photo.save(update_fields=["named_roll", "updated_at"])

    if rec.embedding:
        cap = AiCapabilityConfig.objects.filter(capability_key="face_grouping").first()
        thr = float(getattr(cap, "similarity_threshold", 0.38) or 0.38)
        for pending in DetectedFaceRecord.objects.filter(
            status=DetectedFaceRecord.STATUS_PENDING
        ).exclude(face_id=rec.face_id):
            sim = cosine_similarity(rec.embedding, pending.embedding or [])
            if sim >= thr and sim > float(pending.similarity or 0.0):
                pending.suggested_name = confirmed_name
                pending.similarity = round(sim, 4)
                pending.save(update_fields=["suggested_name", "similarity", "updated_at"])

    record_audit_event(
        actor,
        "CONFIRM_FACE_TAG",
        photo.accession_id,
        f"{actor.display_name} confirmed Face #{rec.face_index} on '{photo.accession_id}' as '{confirmed_name}'.",
    )
    faces = [f.to_dict() for f in DetectedFaceRecord.objects.filter(photo_id=photo.resource_id)]
    return JsonResponse(
        {"face": rec.to_dict(), "faces": faces, "photo": photo.to_dict(), **optional_bootstrap(request, actor)}
    )


@require_staff
def ai_face_detail_view(
    request: HttpRequest, face_id: str, *, actor: CampusUser
) -> JsonResponse:
    rec = DetectedFaceRecord.objects.filter(face_id=face_id).first()
    if not rec:
        return JsonResponse({"error": "FACE_NOT_FOUND"}, status=404)
    if request.method == "DELETE":
        pid = rec.photo_id
        rec.delete()
        faces = [f.to_dict() for f in DetectedFaceRecord.objects.filter(photo_id=pid)]
        return JsonResponse({"deleted": face_id, "faces": faces, **optional_bootstrap(request, actor)})
    return JsonResponse({"error": "METHOD_NOT_ALLOWED"}, status=405)


@require_admin
def ai_faces_purge_view(request: HttpRequest, *, actor: CampusUser) -> JsonResponse:
    if request.method != "POST":
        return JsonResponse({"error": "METHOD_NOT_ALLOWED"}, status=405)
    body = parse_json_body(request)
    unconfirmed_only = bool(body.get("unconfirmedOnly", False))
    qs = DetectedFaceRecord.objects.all()
    if unconfirmed_only:
        qs = qs.exclude(status=DetectedFaceRecord.STATUS_CONFIRMED)
    count = qs.count()
    qs.delete()
    AiInferenceJob.objects.filter(is_biometric=True).update(
        suggested_payload={},
        status=AiInferenceJob.STATUS_REMOVED,
        reviewed_by=actor.username,
        reviewed_at=utc_now_iso(),
    )
    record_audit_event(
        actor,
        "PURGE_FACE_EMBEDDINGS",
        "ALL",
        f"Admin purged {count} biometric face record(s) (unconfirmedOnly={unconfirmed_only}).",
    )
    return JsonResponse({"purged": count, **optional_bootstrap(request, actor)})
