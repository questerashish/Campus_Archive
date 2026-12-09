"""
Security Middleware (`archive/middleware.py`):
Allows stateless `Authorization: Bearer <token>` API requests to bypass cookie CSRF checks,
while keeping full Django `CsrfViewMiddleware` enforcement active on cookie-only mutations.
"""

from __future__ import annotations

from django.http import HttpRequest


class BearerTokenCsrfBypassMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request: HttpRequest):
        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer ") and len(auth_header) > 8:
            request._dont_enforce_csrf_checks = True  # type: ignore[attr-defined]
        elif request.path in ("/api/v1/auth/login", "/api/v1/auth/logout"):
            request._dont_enforce_csrf_checks = True  # type: ignore[attr-defined]
        return self.get_response(request)
