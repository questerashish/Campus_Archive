"""
Shared request parsing, SQLite-backed session auth, CSRF enforcement for cookie
mutations, RBAC helpers, and bootstrap builders (`archive/views/common.py`).
"""

from __future__ import annotations

import json
from functools import wraps
from typing import Any, Callable, Dict, List, Optional

import django
from django.contrib.sessions.backends.db import SessionStore
from django.http import HttpRequest, JsonResponse
from django.middleware.csrf import CsrfViewMiddleware

from ..ai_gateway import get_model_catalogue
from ..doc_extractor import list_installed_ollama_models
from ..models import (
    AiCapabilityConfig,
    AiConsentRecord,
    AiInferenceJob,
    AiProviderRegistry,
    AuditEventRecord,
    CampusUser,
    ControlledTag,
    KnowledgeDocument,
    MediaResource,
    MetadataFieldConfig,
    PhotoCategory,
    TagGroup,
)
from ..services import ensure_archive_seeded

STATUS_PUBLISHED = "published"

SESSION_COOKIE_NAME = "cv_session"


def _dummy_get_response(_request: HttpRequest) -> JsonResponse:
    return JsonResponse({"ok": True})


class _StrictCookieCsrfCheck(CsrfViewMiddleware):
    def _reject(self, request: HttpRequest, reason: str) -> JsonResponse:
        return JsonResponse(
            {
                "error": "CSRF_VALIDATION_FAILED",
                "message": f"CSRF check failed for cookie-authenticated request: {reason}",
            },
            status=403,
        )


_COOKIE_CSRF = _StrictCookieCsrfCheck(_dummy_get_response)


def parse_json_body(request: HttpRequest) -> Dict[str, Any]:
    if not request.body:
        return {}
    try:
        parsed = json.loads(request.body.decode("utf-8"))
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


def parse_request_payload(request: HttpRequest) -> Dict[str, Any]:
    """
    Uniformly parses both `multipart/form-data` (streaming file uploads)
    and `application/json` payloads.
    """
    ctype = (request.content_type or "").lower()
    if "multipart/form-data" in ctype:
        data: Dict[str, Any] = {}
        for key in request.POST:
            val = request.POST.get(key)
            if isinstance(val, str) and key in ("tags", "namedRoll", "customMetadata"):
                stripped = val.strip()
                if stripped.startswith(("[", "{")):
                    try:
                        data[key] = json.loads(stripped)
                        continue
                    except Exception:
                        pass
            data[key] = val
        return data
    return parse_json_body(request)


def parse_int(val: Any, default: int) -> int:
    try:
        return int(val)
    except (TypeError, ValueError):
        return default


def lookup_session_username(tok: str) -> Optional[str]:
    """Reads persistent session directly from Django `SessionStore` (multi-worker safe)."""
    t = (tok or "").strip()
    if not t:
        return None
    try:
        sess = SessionStore(session_key=t)
        if sess.exists(t):
            uname = sess.get("cv_username")
            return str(uname) if uname else None
    except Exception:
        return None
    return None


def revoke_session_token(tok: str) -> None:
    t = (tok or "").strip()
    if not t:
        return
    try:
        sess = SessionStore(session_key=t)
        if sess.exists(t):
            sess.delete(t)
    except Exception:
        pass


def resolve_authenticated_user(
    request: HttpRequest, *, check_csrf: bool = False
) -> Optional[CampusUser]:
    """
    Resolves user from either:
    1. Explicit `Authorization: Bearer <token>` (non-ambient; CSRF-immune), OR
    2. HttpOnly `cv_session` cookie — enforcing strict `X-CSRFToken` verification
       whenever `check_csrf=True` on state-changing HTTP methods (`POST`/`PATCH`/`PUT`/`DELETE`).
    """
    ensure_archive_seeded()

    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        uname = lookup_session_username(auth_header[len("Bearer ") :])
        if uname:
            user = CampusUser.objects.filter(username=uname, active=True).first()
            if user:
                return user

    cookie_tok = request.COOKIES.get(SESSION_COOKIE_NAME, "").strip()
    if cookie_tok:
        if check_csrf and request.method not in ("GET", "HEAD", "OPTIONS", "TRACE"):
            csrf_fail = _COOKIE_CSRF.process_view(request, None, (), {})
            if csrf_fail is not None:
                request._csrf_blocked_response = csrf_fail  # type: ignore[attr-defined]
                return None
        uname = lookup_session_username(cookie_tok)
        if uname:
            user = CampusUser.objects.filter(username=uname, active=True).first()
            if user:
                return user

    return None


def auth_or_error(request: HttpRequest, *, require_admin: bool = False):
    """Helper returning `(actor, error_response_or_none)` with CSRF & role enforcement."""
    actor = resolve_authenticated_user(request, check_csrf=True)
    blocked = getattr(request, "_csrf_blocked_response", None)
    if blocked is not None:
        return None, blocked
    if not actor:
        return None, JsonResponse({"error": "UNAUTHENTICATED"}, status=401)
    if require_admin and actor.role != CampusUser.ROLE_ADMIN:
        return None, JsonResponse(
            {
                "error": "FORBIDDEN_ADMIN_ONLY",
                "message": "Only Admin users can perform this action.",
            },
            status=403,
        )
    return actor, None


def require_staff(view_fn: Callable[..., Any]) -> Callable[..., Any]:
    @wraps(view_fn)
    def _wrapped(request: HttpRequest, *args: Any, **kwargs: Any) -> Any:
        actor, err = auth_or_error(request, require_admin=False)
        if err is not None:
            return err
        return view_fn(request, *args, actor=actor, **kwargs)

    return _wrapped


def require_admin(view_fn: Callable[..., Any]) -> Callable[..., Any]:
    @wraps(view_fn)
    def _wrapped(request: HttpRequest, *args: Any, **kwargs: Any) -> Any:
        actor, err = auth_or_error(request, require_admin=True)
        if err is not None:
            return err
        return view_fn(request, *args, actor=actor, **kwargs)

    return _wrapped


def build_bootstrap_counts() -> Dict[str, int]:
    return {
        "photos": MediaResource.objects.count(),
        "documentsPublic": KnowledgeDocument.objects.filter(
            visibility=KnowledgeDocument.VISIBILITY_PUBLIC
        ).count(),
        "documentsTotal": KnowledgeDocument.objects.count(),
        "categories": PhotoCategory.objects.count(),
        "tags": ControlledTag.objects.count(),
    }


def build_bootstrap_payload(
    user: Optional[CampusUser], *, include_full_lists: bool = True
) -> Dict[str, Any]:
    ensure_archive_seeded()
    if not include_full_lists:
        return {
            "djangoVersion": django.get_version(),
            "authenticated": user is not None,
            "currentUser": user.to_dict() if user else None,
            "bootstrapCounts": build_bootstrap_counts(),
        }

    from ..curation import settings_payload, tag_usage_counts

    photo_qs = MediaResource.objects.all()
    if user is None:
        photo_qs = photo_qs.filter(status=STATUS_PUBLISHED)
    photos = [m.to_dict() for m in photo_qs]
    categories = [c.to_dict() for c in PhotoCategory.objects.all()]
    tag_groups = [g.to_dict() for g in TagGroup.objects.all()]
    tags = [t.to_dict() for t in ControlledTag.objects.all()]
    field_configs = [f.to_dict() for f in MetadataFieldConfig.objects.all()]
    users = (
        [u.to_dict() for u in CampusUser.objects.all()]
        if user and user.role == CampusUser.ROLE_ADMIN
        else []
    )
    audits = (
        [a.to_dict() for a in AuditEventRecord.objects.all()[:25]]
        if user
        else []
    )
    ai_providers = (
        [p.to_dict() for p in AiProviderRegistry.objects.all()]
        if user
        else []
    )
    ai_capabilities = (
        [c.to_dict() for c in AiCapabilityConfig.objects.all()]
        if user
        else []
    )
    ai_consents = (
        [r.to_dict() for r in AiConsentRecord.objects.all()]
        if user and user.role == CampusUser.ROLE_ADMIN
        else []
    )
    ai_jobs = (
        [j.to_dict() for j in AiInferenceJob.objects.all()[:40]]
        if user
        else []
    )
    ai_catalogue = get_model_catalogue() if user else None
    docs_qs = KnowledgeDocument.objects.all()
    if user is None:
        docs_qs = docs_qs.filter(
            visibility=KnowledgeDocument.VISIBILITY_PUBLIC, status=STATUS_PUBLISHED
        )
    documents = [d.to_dict() for d in docs_qs]
    available_ollama_models = list_installed_ollama_models() if user else []

    return {
        "djangoVersion": django.get_version(),
        "authenticated": user is not None,
        "currentUser": user.to_dict() if user else None,
        "photos": photos,
        "documents": documents,
        "categories": categories,
        "tagGroups": tag_groups,
        "tags": tags,
        "fieldConfigs": field_configs,
        "users": users,
        "auditLog": audits,
        "aiProviders": ai_providers,
        "aiCapabilities": ai_capabilities,
        "aiConsents": ai_consents,
        "aiJobs": ai_jobs,
        "aiCatalogue": ai_catalogue,
        "availableOllamaModels": available_ollama_models,
        "settings": settings_payload(),
        "tagUsage": tag_usage_counts() if user else {},
        "bootstrapCounts": {
            "photos": len(photos),
            "documents": len(documents),
            "categories": len(categories),
            "tags": len(tags),
        },
    }


def optional_bootstrap(
    request: HttpRequest, user: Optional[CampusUser]
) -> Dict[str, Any]:
    """
    Allows clients to pass `?compact=1` to receive `bootstrapCounts` instead of the
    full catalog payload on every mutation, while defaulting to full payload for
    UI/client compatibility.
    """
    compact = (
        str(request.GET.get("compact", request.headers.get("X-Compact-Response", "")))
        .strip()
        .lower()
        in ("1", "true", "yes")
    )
    if compact:
        return {"bootstrapCounts": build_bootstrap_counts()}
    return {"bootstrap": build_bootstrap_payload(user)}
