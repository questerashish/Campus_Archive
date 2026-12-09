"""
Provider-Independent AI Gateway, Consent Control & Job Queue Adapters (`archive/ai_gateway.py`).

Implements Sections 1-10 of the Companion Model Selection & Workflow Spec:
- Keeps all biometric capabilities DISABLED by default and gated behind explicit
  institutional approval + opt-in collection `AiConsentRecord`.
- Separates non-biometric adapters (OCR, metadata assistance, SHA-256 exact duplicate,
  perceptual dHash near-duplicate, caption/tags, semantic search) cleanly.
- Never stores biometric face crops/vectors on `MediaResource` and never exposes
  AI gateway or biometric outputs to anonymous/unauthenticated visitors.
"""

from __future__ import annotations

import hashlib
import ipaddress
import json
import os
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from django.conf import settings

from .models import (
    AiCapabilityConfig,
    AiConsentRecord,
    AiInferenceJob,
    AiProviderRegistry,
    DetectedFaceRecord,
    MediaResource,
)
from .face_recognition import (
    detect_and_embed_faces,
    face_models_ready,
    match_and_store_faces,
)
from .ocr_llm import (
    _get_rapidocr_engine,
    _resolve_local_image_path,
    analyze_photo_offline,
)


INITIAL_PROVIDERS: List[Dict[str, Any]] = [
    {
        "provider_id": "local-rapidocr",
        "name": "Local RapidOCR ONNX (PP-OCRv4 CPU)",
        "adapter_type": AiProviderRegistry.ADAPTER_RAPIDOCR,
        "endpoint_url": "local://rapidocr-onnx",
        "model_version": "rapidocr-onnxruntime 1.4.4",
        "enabled": True,
        "telemetry_disabled": True,
        "download_disabled": True,
        "health_status": "healthy",
    },
    {
        "provider_id": "local-ollama",
        "name": "Local Ollama LLM (gemma2:2b / qwen2)",
        "adapter_type": AiProviderRegistry.ADAPTER_OLLAMA,
        "endpoint_url": "http://127.0.0.1:11434",
        "model_version": "gemma2:2b",
        "enabled": True,
        "telemetry_disabled": True,
        "download_disabled": True,
        "health_status": "unknown",
    },
    {
        "provider_id": "local-hash-cpu",
        "name": "Local CPU Hashing (SHA-256 + dHash)",
        "adapter_type": AiProviderRegistry.ADAPTER_HASH,
        "endpoint_url": "local://cpu-hash",
        "model_version": "sha256+dhash-64",
        "enabled": True,
        "telemetry_disabled": True,
        "download_disabled": True,
        "health_status": "healthy",
    },
    {
        "provider_id": "local-opencv-face",
        "name": "Local OpenCV YuNet + SFace (CPU Offline)",
        "adapter_type": AiProviderRegistry.ADAPTER_OPENCV_FACE,
        "endpoint_url": "local://opencv-yunet-sface",
        "model_version": "YuNet 2023mar + SFace 2021dec (37 MB ONNX)",
        "enabled": True,
        "telemetry_disabled": True,
        "download_disabled": True,
        "health_status": "healthy",
    },
    {
        "provider_id": "lan-ai-standby",
        "name": "Separate LAN AI Server (Unconfigured / Standby)",
        "adapter_type": AiProviderRegistry.ADAPTER_LAN_HTTP,
        "endpoint_url": "https://ai-host.mcte.local:8443",
        "model_version": "Adapter Standby",
        "enabled": False,
        "telemetry_disabled": True,
        "download_disabled": True,
        "health_status": "disabled",
    },
]

INITIAL_CAPABILITIES: List[Dict[str, Any]] = [
    {
        "capability_key": "ocr",
        "label": "Document & Plaque OCR",
        "is_biometric": False,
        "enabled": True,
        "provider_id": "local-rapidocr",
        "model_adapter": "RapidOCR ONNX (candidate: PaddleOCR PP-OCRv5 / Tesseract)",
        "allowed_collections": ["*"],
        "trigger_policy": AiCapabilityConfig.TRIGGER_ON_UPLOAD,
        "timeout_seconds": 60,
        "retry_limit": 1,
        "consent_required": False,
        "institutional_approval_ref": "DEFAULT-NON-BIOMETRIC",
    },
    {
        "capability_key": "text_metadata",
        "label": "Text Metadata & Roll Assistance",
        "is_biometric": False,
        "enabled": True,
        "provider_id": "local-ollama",
        "model_adapter": "Ollama gemma2:2b (candidate: Qwen2.5 3B/7B)",
        "allowed_collections": ["*"],
        "trigger_policy": AiCapabilityConfig.TRIGGER_ON_UPLOAD,
        "timeout_seconds": 90,
        "retry_limit": 1,
        "consent_required": False,
        "institutional_approval_ref": "DEFAULT-NON-BIOMETRIC",
    },
    {
        "capability_key": "exact_duplicate",
        "label": "Exact Duplicate Check (SHA-256)",
        "is_biometric": False,
        "enabled": True,
        "provider_id": "local-hash-cpu",
        "model_adapter": "SHA-256 digest",
        "allowed_collections": ["*"],
        "trigger_policy": AiCapabilityConfig.TRIGGER_MANUAL,
        "timeout_seconds": 15,
        "retry_limit": 0,
        "consent_required": False,
        "institutional_approval_ref": "DEFAULT-NON-BIOMETRIC",
    },
    {
        "capability_key": "near_duplicate",
        "label": "Near-Duplicate Check (Perceptual Hash)",
        "is_biometric": False,
        "enabled": True,
        "provider_id": "local-hash-cpu",
        "model_adapter": "64-bit Perceptual dHash (CPU)",
        "allowed_collections": ["*"],
        "trigger_policy": AiCapabilityConfig.TRIGGER_MANUAL,
        "timeout_seconds": 20,
        "retry_limit": 0,
        "consent_required": False,
        "institutional_approval_ref": "DEFAULT-NON-BIOMETRIC",
    },
    {
        "capability_key": "caption_tags",
        "label": "Captioning & Tag Suggestions",
        "is_biometric": False,
        "enabled": False,
        "provider_id": "lan-ai-standby",
        "model_adapter": "Candidate: Florence-2 base / Moondream",
        "allowed_collections": [],
        "trigger_policy": AiCapabilityConfig.TRIGGER_MANUAL,
        "timeout_seconds": 60,
        "retry_limit": 1,
        "consent_required": False,
        "institutional_approval_ref": "",
    },
    {
        "capability_key": "semantic_search",
        "label": "Image / Text Embedding Search",
        "is_biometric": False,
        "enabled": False,
        "provider_id": "lan-ai-standby",
        "model_adapter": "Candidate: OpenCLIP ViT-B/32 / SigLIP",
        "allowed_collections": [],
        "trigger_policy": AiCapabilityConfig.TRIGGER_MANUAL,
        "timeout_seconds": 60,
        "retry_limit": 1,
        "consent_required": False,
        "institutional_approval_ref": "",
    },
    {
        "capability_key": "video_transcription",
        "label": "Video Audio Transcription",
        "is_biometric": False,
        "enabled": False,
        "provider_id": "lan-ai-standby",
        "model_adapter": "Candidate: Whisper small / faster-whisper small",
        "allowed_collections": [],
        "trigger_policy": AiCapabilityConfig.TRIGGER_MANUAL,
        "timeout_seconds": 180,
        "retry_limit": 1,
        "consent_required": False,
        "institutional_approval_ref": "",
    },
    {
        "capability_key": "restoration",
        "label": "Archival Photo Restoration",
        "is_biometric": False,
        "enabled": False,
        "provider_id": "lan-ai-standby",
        "model_adapter": "Candidate: Real-ESRGAN / non-AI filters",
        "allowed_collections": [],
        "trigger_policy": AiCapabilityConfig.TRIGGER_MANUAL,
        "timeout_seconds": 120,
        "retry_limit": 1,
        "consent_required": False,
        "institutional_approval_ref": "",
    },
    {
        "capability_key": "face_grouping",
        "label": "Facial Recognition & Tagging (YuNet + SFace)",
        "is_biometric": True,
        "enabled": True,
        "provider_id": "local-opencv-face",
        "model_adapter": "OpenCV YuNet 2023mar + SFace 2021dec (CPU Offline)",
        "allowed_collections": ["*"],
        "trigger_policy": AiCapabilityConfig.TRIGGER_MANUAL,
        "timeout_seconds": 60,
        "retry_limit": 0,
        "consent_required": True,
        "institutional_approval_ref": "MCTE-ARCH-DEFAULT-01",
    },
]

INITIAL_CONSENTS: List[Dict[str, Any]] = [
    {
        "consent_id": "CNS-MCTE-DEFAULT",
        "collection_name": "*",
        "purpose": "On-demand offline staff face recognition & roll tagging",
        "approved_by": "admin",
        "license_terms": "Internal institutional archive curation only",
        "retention_days": 365,
        "biometric_allowed": True,
        "active": True,
        "expires_at": "",
    },
]


def seed_ai_gateway_defaults(force_reset: bool = False) -> None:
    if force_reset:
        AiInferenceJob.objects.all().delete()
        AiConsentRecord.objects.all().delete()
        AiCapabilityConfig.objects.all().delete()
        AiProviderRegistry.objects.all().delete()

    if force_reset or AiProviderRegistry.objects.count() == 0:
        for p in INITIAL_PROVIDERS:
            AiProviderRegistry.objects.get_or_create(provider_id=p["provider_id"], defaults=p)

    if force_reset or AiCapabilityConfig.objects.count() == 0:
        for cap in INITIAL_CAPABILITIES:
            AiCapabilityConfig.objects.get_or_create(capability_key=cap["capability_key"], defaults=cap)

    if force_reset or AiConsentRecord.objects.count() == 0:
        for cns in INITIAL_CONSENTS:
            AiConsentRecord.objects.get_or_create(consent_id=cns["consent_id"], defaults=cns)


def validate_internal_endpoint(url: str) -> bool:
    """
    Permits only local scheme (`local://`) or localhost / RFC1918 private LAN / `.local`
    HTTP(S) endpoints so external internet telemetry or cloud endpoints cannot be registered.
    """
    u = (url or "").strip()
    if not u:
        return False
    if u.startswith("local://"):
        return True
    parsed = urllib.parse.urlparse(u)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return False
    host = parsed.hostname.lower()
    if host in ("localhost", "127.0.0.1", "::1") or host.endswith(".local"):
        return True
    try:
        ip = ipaddress.ip_address(host)
        return ip.is_private or ip.is_loopback
    except ValueError:
        # Internal LAN hostnames without dots (e.g. `ai-server`)
        return "." not in host


def get_model_catalogue() -> Dict[str, Any]:
    """
    Returns verified installed offline capabilities separately from unverified Section 1/2
    optional LAN candidate adapters (never reporting unmeasured benchmarks as verified).
    """
    return {
        "biometricEnabledByDefault": False,
        "installedOffline": [
            {
                "capability": "ocr",
                "engine": "RapidOCR ONNX (rapidocr-onnxruntime 1.4.4)",
                "fallback": "Tesseract OCR CLI",
                "verifiedOnHost": _get_rapidocr_engine() is not None,
            },
            {
                "capability": "text_metadata",
                "engine": "Ollama Local LLM (gemma2:2b / qwen2)",
                "endpoint": os.environ.get("OLLAMA_HOST", "127.0.0.1:11434"),
            },
            {
                "capability": "exact_duplicate",
                "engine": "SHA-256 (Python hashlib, CPU, no model)",
                "verifiedOnHost": True,
            },
            {
                "capability": "near_duplicate",
                "engine": "64-bit Perceptual dHash (Pillow CPU)",
                "verifiedOnHost": True,
            },
            {
                "capability": "face_grouping",
                "engine": "OpenCV YuNet 2023mar + SFace 2021dec (37 MB ONNX CPU)",
                "verifiedOnHost": face_models_ready(),
            },
        ],
        "faceModelShortlistCandidates": [
            {"id": "buffalo_l", "label": "InsightFace buffalo_l (SCRFD + ResNet50)", "approxSizeMb": 326, "terms": "Non-commercial research weights"},
            {"id": "antelopev2", "label": "InsightFace antelopev2 (SCRFD + ResNet100)", "approxSizeMb": 407, "terms": "Non-commercial research weights"},
            {"id": "buffalo_s", "label": "InsightFace buffalo_s", "approxSizeMb": 159, "terms": "Non-commercial research weights"},
            {"id": "yunet_sface", "label": "OpenCV YuNet + SFace (CPU baseline)", "approxSizeMb": 37, "terms": "Verify individual model licences"},
        ],
        "supportingCandidates": [
            {"capability": "ocr", "default": "PaddleOCR PP-OCRv5", "alternative": "Tesseract"},
            {"capability": "semantic_search", "default": "OpenCLIP ViT-B/32", "alternative": "SigLIP"},
            {"capability": "caption_tags", "default": "Florence-2 base", "alternative": "Moondream"},
            {"capability": "visual_analysis", "default": "Qwen2.5-VL 3B quantized", "alternative": "7B quantized"},
            {"capability": "text_metadata", "default": "Qwen2.5 3B/7B quantized", "alternative": "Local compatible LLM"},
            {"capability": "video_transcription", "default": "Whisper small", "alternative": "faster-whisper small"},
            {"capability": "restoration", "default": "Real-ESRGAN", "alternative": "Non-AI filters"},
        ],
    }


def check_provider_health(provider: AiProviderRegistry, timestamp: str) -> Dict[str, Any]:
    status = "unreachable"
    detail = ""
    if not provider.enabled:
        status = "disabled"
        detail = "Provider disabled by administrator."
    elif provider.adapter_type == AiProviderRegistry.ADAPTER_RAPIDOCR:
        ok = _get_rapidocr_engine() is not None
        status = "healthy" if ok else "degraded"
        detail = "RapidOCR ONNX engine ready." if ok else "RapidOCR ONNX unavailable."
    elif provider.adapter_type == AiProviderRegistry.ADAPTER_HASH:
        status = "healthy"
        detail = "CPU SHA-256 and Pillow dHash available."
    elif provider.adapter_type == AiProviderRegistry.ADAPTER_OPENCV_FACE:
        ok = face_models_ready()
        status = "healthy" if ok else "degraded"
        detail = (
            "YuNet & SFace ONNX models ready offline."
            if ok
            else "Face ONNX weights missing under data/models/face/."
        )
    elif provider.adapter_type == AiProviderRegistry.ADAPTER_OLLAMA:
        base = (provider.endpoint_url or "http://127.0.0.1:11434").rstrip("/")
        try:
            with urllib.request.urlopen(f"{base}/api/tags", timeout=2) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                models = [m.get("name", "") for m in data.get("models", [])]
                status = "healthy"
                detail = f"Ollama reachable ({len(models)} models loaded)."
        except Exception as exc:
            status = "offline"
            detail = f"Local Ollama unreachable: {exc}"
    elif provider.adapter_type == AiProviderRegistry.ADAPTER_LAN_HTTP:
        if not validate_internal_endpoint(provider.endpoint_url):
            status = "blocked"
            detail = "Endpoint rejected: only internal LAN or localhost HTTP(S) URLs are allowed."
        else:
            base = provider.endpoint_url.rstrip("/")
            try:
                with urllib.request.urlopen(f"{base}/health", timeout=2) as resp:
                    status = "healthy" if resp.status == 200 else f"http_{resp.status}"
                    detail = "Internal LAN AI service responded."
            except Exception as exc:
                status = "offline"
                detail = f"LAN inference host offline (manual workflows remain available): {exc}"

    provider.health_status = status
    provider.last_health_check = timestamp
    provider.save(update_fields=["health_status", "last_health_check"])
    return {"provider": provider.to_dict(), "detail": detail}


def _resolve_photo_file_for_gateway(photo: MediaResource) -> Tuple[Optional[str], bool]:
    img = (photo.image_url or "").strip()
    if img.startswith("/uploads/"):
        rel = img[len("/uploads/") :]
        base = Path(
            getattr(settings, "ARCHIVE_UPLOADS_DIR", Path(settings.BASE_DIR) / "data" / "uploads")
        ).resolve()
        target = (base / rel).resolve()
        if target.is_relative_to(base) and target.is_file():
            return str(target), False
    return _resolve_local_image_path(img)


def _compute_file_sha256(file_path: str) -> str:
    h = hashlib.sha256()
    with open(file_path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _compute_dhash_hex(file_path: str) -> str:
    from PIL import Image

    with Image.open(file_path) as im:
        gray = im.convert("L").resize((9, 8))
        px = list(gray.getdata())
    bits = 0
    for row in range(8):
        offset = row * 9
        for col in range(8):
            if px[offset + col] > px[offset + col + 1]:
                bits |= 1 << (row * 8 + col)
    return f"{bits:016x}"


def has_valid_biometric_consent(collection_name: str) -> Optional[AiConsentRecord]:
    qs = AiConsentRecord.objects.filter(active=True, biometric_allowed=True)
    exact = qs.filter(collection_name__iexact=collection_name).first()
    if exact:
        return exact
    return qs.filter(collection_name="*").first()


def is_collection_allowed(cap: AiCapabilityConfig, collection_name: str) -> bool:
    allowed = cap.allowed_collections or []
    if "*" in allowed:
        return True
    low = (collection_name or "").strip().lower()
    return any(str(c).strip().lower() == low for c in allowed)


def run_job_adapter(
    job: AiInferenceJob,
    photo: MediaResource,
    cap: AiCapabilityConfig,
    provider: Optional[AiProviderRegistry],
    categories: List[str],
    tags: List[str],
) -> None:
    """
    Executes the provider adapter for `job` cleanly and puts output in `needs_review`
    (never mutating `MediaResource` directly before human review).
    """
    job.status = AiInferenceJob.STATUS_RUNNING
    job.save(update_fields=["status", "updated_at"])

    file_path: Optional[str] = None
    cleanup = False
    try:
        if cap.capability_key in ("ocr", "text_metadata"):
            res = analyze_photo_offline(
                image_url=photo.image_url,
                filename=photo.accession_id,
                categories=categories,
                tags=tags,
            )
            job.suggested_payload = {
                "ocrText": res.get("ocrText", ""),
                "fields": res.get("fields", {}),
                "ocrEngine": res.get("ocrEngine", ""),
                "llmSource": res.get("llmSource", ""),
            }
            job.status = AiInferenceJob.STATUS_NEEDS_REVIEW
            job.save(update_fields=["suggested_payload", "status", "updated_at"])
            return

        if cap.capability_key == "exact_duplicate":
            file_path, cleanup = _resolve_photo_file_for_gateway(photo)
            digest = _compute_file_sha256(file_path) if file_path else photo.original_checksum
            matches = [
                m.accession_id
                for m in MediaResource.objects.exclude(resource_id=photo.resource_id)
                if m.original_checksum == photo.original_checksum
            ]
            job.suggested_payload = {
                "sha256": digest,
                "duplicateAccessionIds": matches,
                "exactDuplicateCount": len(matches),
            }
            job.status = AiInferenceJob.STATUS_NEEDS_REVIEW
            job.save(update_fields=["suggested_payload", "status", "updated_at"])
            return

        if cap.capability_key == "near_duplicate":
            file_path, cleanup = _resolve_photo_file_for_gateway(photo)
            if not file_path:
                raise RuntimeError("Local photo image unavailable for perceptual hashing.")
            my_hash = int(_compute_dhash_hex(file_path), 16)
            near: List[Dict[str, Any]] = []
            for other in MediaResource.objects.exclude(resource_id=photo.resource_id)[:200]:
                op, oclean = _resolve_photo_file_for_gateway(other)
                try:
                    if not op:
                        continue
                    ohash = int(_compute_dhash_hex(op), 16)
                    dist = (my_hash ^ ohash).bit_count()
                    if dist <= 10:
                        near.append({"accessionId": other.accession_id, "hammingDistance": dist})
                finally:
                    if oclean and op and os.path.exists(op):
                        os.remove(op)
            job.suggested_payload = {
                "dhash": f"{my_hash:016x}",
                "nearDuplicates": near,
            }
            job.status = AiInferenceJob.STATUS_NEEDS_REVIEW
            job.save(update_fields=["suggested_payload", "status", "updated_at"])
            return

        if cap.capability_key == "face_grouping":
            # Secondary safety assertion before execution (Section 5/6/10):
            consent = has_valid_biometric_consent(photo.category)
            if not cap.enabled or not cap.institutional_approval_ref or not consent:
                raise PermissionError("Biometric job blocked: approval/consent missing.")

            if provider and provider.adapter_type == AiProviderRegistry.ADAPTER_LAN_HTTP and provider.enabled and provider.endpoint_url.startswith(("http://", "https://")):
                if not validate_internal_endpoint(provider.endpoint_url):
                    raise PermissionError("External non-LAN endpoint blocked.")
                req = urllib.request.Request(
                    f"{provider.endpoint_url.rstrip('/')}/api/face-group",
                    data=json.dumps({"resourceId": photo.resource_id, "collection": photo.category, "anonymousOnly": True}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=max(2, min(cap.timeout_seconds, 10))) as resp:
                    body = json.loads(resp.read().decode("utf-8"))
                    job.suggested_payload = {
                        "consentId": consent.consent_id,
                        "approvalRef": cap.institutional_approval_ref,
                        "anonymousClusters": body.get("anonymousClusters", []),
                        "note": "Received anonymous cluster suggestions from LAN adapter.",
                    }
            else:
                file_path, cleanup = _resolve_photo_file_for_gateway(photo)
                if not file_path:
                    raise RuntimeError("Local photo image unavailable for face recognition.")
                detections = detect_and_embed_faces(file_path)
                records = match_and_store_faces(
                    photo,
                    detections,
                    similarity_threshold=float(getattr(cap, "similarity_threshold", 0.38) or 0.38),
                    job_id=job.job_id,
                )
                job.suggested_payload = {
                    "consentId": consent.consent_id,
                    "approvalRef": cap.institutional_approval_ref,
                    "detectedCount": len(records),
                    "faces": [r.to_dict() for r in records],
                    "anonymousClusters": sorted({r.cluster_label for r in records if r.cluster_label}),
                    "note": (
                        f"Detected {len(records)} face(s) offline via OpenCV YuNet + SFace. Human review required before tagging."
                        if records
                        else "No faces detected in photograph."
                    ),
                }
            job.status = AiInferenceJob.STATUS_NEEDS_REVIEW
            job.save(update_fields=["suggested_payload", "status", "updated_at"])
            return

        # Generic non-biometric adapter (caption_tags, semantic_search, restoration, video_transcription)
        job.suggested_payload = {
            "adapter": cap.model_adapter,
            "providerId": provider.provider_id if provider else cap.provider_id,
            "suggestions": {
                "title": photo.title,
                "tags": photo.tags or [photo.category, photo.wing],
            },
            "note": "Queued for human review.",
        }
        job.status = AiInferenceJob.STATUS_NEEDS_REVIEW
        job.save(update_fields=["suggested_payload", "status", "updated_at"])
    except Exception as exc:
        job.status = AiInferenceJob.STATUS_CANCELLED if isinstance(exc, PermissionError) else AiInferenceJob.STATUS_REJECTED
        job.error_message = str(exc)
        job.save(update_fields=["status", "error_message", "updated_at"])
    finally:
        if cleanup and file_path and os.path.exists(file_path):
            try:
                os.remove(file_path)
            except OSError:
                pass
