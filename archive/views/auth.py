"""
Authentication, Persistent Session Management, Users & Audit Views (`archive/views/auth.py`).
Uses SQLite-backed `SessionStore` exclusively (no in-memory session dict).
"""

from __future__ import annotations

import re
import threading
import time
import uuid

import django
from django.contrib.sessions.backends.db import SessionStore
from django.http import HttpRequest, JsonResponse
from django.middleware.csrf import get_token
from django.views.decorators.csrf import ensure_csrf_cookie

from ..apps import verify_sqlite_integrity
from ..models import (
    AuditEventRecord,
    CampusUser,
    ControlledTag,
    KnowledgeDocument,
    MediaResource,
    PhotoCategory,
    hash_password,
)
from ..services import ensure_archive_seeded, record_audit_event, utc_now_iso
from .common import (
    SESSION_COOKIE_NAME,
    build_bootstrap_payload,
    parse_json_body,
    require_admin,
    require_staff,
    resolve_authenticated_user,
    revoke_session_token,
)


def _resume_ocr_queue() -> None:
    try:
        from ..ocr_queue import ensure_worker

        ensure_worker()
    except Exception:
        pass


@ensure_csrf_cookie
def health_view(request: HttpRequest) -> JsonResponse:
    ensure_archive_seeded()
    _resume_ocr_queue()
    db_health = verify_sqlite_integrity()
    return JsonResponse(
        {
            "status": "ok",
            "framework": f"Django {django.get_version()}",
            "roles": [CampusUser.ROLE_ADMIN, CampusUser.ROLE_ARCHIVE_MANAGER],
            "database": db_health,
            "ormModels": {
                "users": CampusUser.objects.count(),
                "categories": PhotoCategory.objects.count(),
                "tags": ControlledTag.objects.count(),
                "photos": MediaResource.objects.count(),
                "documents": KnowledgeDocument.objects.count(),
            },
            "timestamp": utc_now_iso(),
        }
    )


@ensure_csrf_cookie
def bootstrap_view(request: HttpRequest) -> JsonResponse:
    _resume_ocr_queue()
    user = resolve_authenticated_user(request)
    return JsonResponse(build_bootstrap_payload(user))


# Brute-force protection: failed sign-ins are counted per username (all traffic arrives via the
# local gateway, so client IPs are not trustworthy). After LOGIN_MAX_FAILURES failures inside
# LOGIN_WINDOW_SECONDS the account answers 429 until the window expires; success resets it.
LOGIN_MAX_FAILURES = 8
LOGIN_WINDOW_SECONDS = 15 * 60
_LOGIN_FAILURES: dict[str, list[float]] = {}
_LOGIN_LOCK = threading.Lock()


def _recent_failures(key: str, now: float) -> list[float]:
    stamps = [t for t in _LOGIN_FAILURES.get(key, []) if now - t < LOGIN_WINDOW_SECONDS]
    if stamps:
        _LOGIN_FAILURES[key] = stamps
    else:
        _LOGIN_FAILURES.pop(key, None)
    return stamps


def login_retry_after(username: str) -> int:
    """Seconds until `username` may try again (0 = not locked)."""
    key = username.strip().lower()
    now = time.monotonic()
    with _LOGIN_LOCK:
        stamps = _recent_failures(key, now)
        if len(stamps) < LOGIN_MAX_FAILURES:
            return 0
        return max(1, int(LOGIN_WINDOW_SECONDS - (now - stamps[-LOGIN_MAX_FAILURES])) + 1)


def note_login_failure(username: str) -> None:
    key = username.strip().lower()
    now = time.monotonic()
    with _LOGIN_LOCK:
        _recent_failures(key, now)
        _LOGIN_FAILURES.setdefault(key, []).append(now)
        if len(_LOGIN_FAILURES) > 5000:  # bound memory against username spraying
            for k in list(_LOGIN_FAILURES)[:1000]:
                _LOGIN_FAILURES.pop(k, None)


def clear_login_failures(username: str) -> None:
    with _LOGIN_LOCK:
        _LOGIN_FAILURES.pop(username.strip().lower(), None)


@ensure_csrf_cookie
def auth_login_view(request: HttpRequest) -> JsonResponse:
    if request.method != "POST":
        return JsonResponse({"error": "METHOD_NOT_ALLOWED"}, status=405)

    ensure_archive_seeded()
    body = parse_json_body(request)
    username = str(body.get("username", "")).strip()
    password = str(body.get("password", ""))

    wait = login_retry_after(username)
    if wait:
        resp = JsonResponse(
            {
                "error": "TOO_MANY_ATTEMPTS",
                "message": f"Too many failed sign-in attempts. Try again in {max(1, round(wait / 60))} minute(s).",
                "retryAfterSeconds": wait,
            },
            status=429,
        )
        resp["Retry-After"] = str(wait)
        return resp

    user = CampusUser.objects.filter(username=username).first()
    if not user or not user.verify_password(password):
        note_login_failure(username)
        return JsonResponse(
            {"error": "INVALID_CREDENTIALS", "message": "Invalid username or password."},
            status=401,
        )

    if not user.active:
        return JsonResponse(
            {
                "error": "ACCOUNT_DEACTIVATED",
                "message": "This Archive Manager account has been deactivated by an Admin.",
            },
            status=403,
        )

    clear_login_failures(username)
    sess = SessionStore()
    sess["cv_username"] = user.username
    sess.set_expiry(86400 * 7)
    sess.save()
    token = sess.session_key or f"cv_sess_{uuid.uuid4().hex}"
    csrf_tok = get_token(request)
    record_audit_event(
        user,
        "USER_LOGIN",
        user.username,
        f"Signed in as {user.display_name} ({user.role}).",
    )

    resp = JsonResponse(
        {
            "sessionToken": token,
            "csrfToken": csrf_tok,
            "user": user.to_dict(),
            "bootstrap": build_bootstrap_payload(user),
        }
    )
    resp.set_cookie(
        SESSION_COOKIE_NAME,
        token,
        max_age=86400 * 7,
        path="/",
        httponly=True,
        samesite="Lax",
    )
    return resp


def auth_logout_view(request: HttpRequest) -> JsonResponse:
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        revoke_session_token(auth_header[len("Bearer ") :])

    cookie_tok = request.COOKIES.get(SESSION_COOKIE_NAME, "").strip()
    if cookie_tok:
        revoke_session_token(cookie_tok)

    resp = JsonResponse({"status": "logged_out"})
    resp.delete_cookie(SESSION_COOKIE_NAME, path="/")
    return resp


def auth_me_view(request: HttpRequest) -> JsonResponse:
    user = resolve_authenticated_user(request)
    if not user:
        return JsonResponse({"authenticated": False, "user": None}, status=401)
    return JsonResponse({"authenticated": True, "user": user.to_dict()})


@require_admin
def users_collection_view(request: HttpRequest, *, actor: CampusUser) -> JsonResponse:
    if request.method == "GET":
        return JsonResponse({"users": [u.to_dict() for u in CampusUser.objects.all()]})

    if request.method == "POST":
        body = parse_json_body(request)
        username = str(body.get("username", "")).strip().lower()
        display_name = str(body.get("displayName", "")).strip()
        password = str(body.get("password", "")).strip()
        department = str(body.get("department", "Signal Wing")).strip() or "Signal Wing"

        if not re.fullmatch(r"[a-z0-9_.-]{2,48}", username):
            return JsonResponse(
                {
                    "error": "INVALID_USERNAME",
                    "message": "Username must be 2-48 lowercase letters, digits, '_', '.', or '-'.",
                },
                status=400,
            )

        if not username or not display_name or len(password) < 4:
            return JsonResponse(
                {
                    "error": "VALIDATION_ERROR",
                    "message": "Username, display name, and a password (min 4 chars) are required.",
                },
                status=400,
            )

        if CampusUser.objects.filter(username=username).exists():
            return JsonResponse(
                {"error": "USERNAME_EXISTS", "message": f"User '{username}' already exists."},
                status=400,
            )

        created = CampusUser.objects.create(
            user_id=f"usr-mgr-{uuid.uuid4().hex[:8]}",
            username=username,
            display_name=display_name,
            role=CampusUser.ROLE_ARCHIVE_MANAGER,
            department=department,
            active=True,
            password_hash=hash_password(password),
        )
        record_audit_event(
            actor,
            "CREATE_ARCHIVE_MANAGER",
            created.username,
            f"Admin created Archive Manager '{created.display_name}' ({created.username}) in {created.department}.",
        )
        return JsonResponse(
            {
                "user": created.to_dict(),
                "users": [u.to_dict() for u in CampusUser.objects.all()],
            },
            status=201,
        )

    return JsonResponse({"error": "METHOD_NOT_ALLOWED"}, status=405)


@require_admin
def user_detail_view(
    request: HttpRequest, username: str, *, actor: CampusUser
) -> JsonResponse:
    target = CampusUser.objects.filter(username=username).first()
    if not target:
        return JsonResponse({"error": "USER_NOT_FOUND"}, status=404)

    if request.method == "PATCH":
        body = parse_json_body(request)
        if "displayName" in body and str(body["displayName"]).strip():
            target.display_name = str(body["displayName"]).strip()
        if "department" in body and str(body["department"]).strip():
            target.department = str(body["department"]).strip()
        if "active" in body:
            if target.role == CampusUser.ROLE_ADMIN and not bool(body["active"]):
                return JsonResponse({"error": "CANNOT_DEACTIVATE_ADMIN"}, status=400)
            target.active = bool(body["active"])
        if "password" in body and str(body["password"]).strip():
            target.set_raw_password(str(body["password"]).strip())
        target.save()

        record_audit_event(
            actor,
            "UPDATE_ARCHIVE_MANAGER",
            target.username,
            f"Admin updated Archive Manager '{target.username}' (active={target.active}, dept={target.department}).",
        )
        return JsonResponse(
            {
                "user": target.to_dict(),
                "users": [u.to_dict() for u in CampusUser.objects.all()],
            }
        )

    if request.method == "DELETE":
        if target.role == CampusUser.ROLE_ADMIN:
            return JsonResponse(
                {"error": "CANNOT_DELETE_ADMIN", "message": "Cannot delete Admin account."},
                status=400,
            )
        deleted_username = target.username
        target.delete()
        record_audit_event(
            actor,
            "DELETE_ARCHIVE_MANAGER",
            deleted_username,
            f"Admin deleted Archive Manager '{deleted_username}'.",
        )
        return JsonResponse(
            {
                "deleted": deleted_username,
                "users": [u.to_dict() for u in CampusUser.objects.all()],
            }
        )

    return JsonResponse({"error": "METHOD_NOT_ALLOWED"}, status=405)


@require_staff
def audit_log_view(request: HttpRequest, *, actor: CampusUser) -> JsonResponse:
    return JsonResponse({"auditLog": [a.to_dict() for a in AuditEventRecord.objects.all()[:50]]})
