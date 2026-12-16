from __future__ import annotations

import base64
import json
from pathlib import Path
from unittest.mock import patch

from django.contrib.sessions.backends.db import SessionStore
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import Client

from ..models import (
    AiCapabilityConfig,
    AiInferenceJob,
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
from ..services import ensure_archive_seeded
from .base import BaseArchiveTestCase


class AuthAndRbacTests(BaseArchiveTestCase):
    def test_homepage_renders_public_landing_and_only_two_roles_exist(self) -> None:
        """Verifies `/` renders the public no-login landing page with zero dummy photos and only two roles exist."""
        roles = set(CampusUser.objects.values_list("role", flat=True))
        self.assertEqual(roles, {CampusUser.ROLE_ADMIN, CampusUser.ROLE_ARCHIVE_MANAGER})
        self.assertEqual(MediaResource.objects.count(), 0)
        self.assertEqual(PhotoCategory.objects.count(), 8)  # 6 leaf + Courses/Events parents
        self.assertGreaterEqual(ControlledTag.objects.count(), 25)
        self.assertEqual(TagGroup.objects.count(), 6)  # person_role, appointment, faculty, wing, course, subject
        self.assertGreaterEqual(MetadataFieldConfig.objects.count(), 14)

        home = self.client.get("/")
        self.assertEqual(home.status_code, 200)
        self.assertIn(b'id="login-gate" class="login-gate hidden"', home.content)
        self.assertIn(b'id="view-carousel" class="view-panel active"', home.content)
        self.assertIn(b'id="view-landing" class="landing-hero-screen"', home.content)
        self.assertIn(b"MCTE DIGITAL ARCHIVE", home.content)
        self.assertIn(b"Browse through memories", home.content)
        self.assertIn(b"Archival Portal Sign In", home.content)
        self.assertIn(b"view-carousel", home.content)
        self.assertIn(b"landing-search-input", home.content)
        self.assertIn(b"courses-carousel", home.content)
        self.assertIn(b"events-carousel", home.content)
        self.assertIn(b"photo-lightbox-modal", home.content)
        self.assertIn(b'id="landing-filters-toggle-btn"', home.content)
        self.assertIn(b'id="landing-filters-collapse"', home.content)
        core_js = (
            Path(__file__).resolve().parent.parent
            / "static"
            / "archive"
            / "js"
            / "core.js"
        ).read_text(encoding="utf-8")
        self.assertIn("return all.filter(isCoursePhoto);", core_js)
        self.assertIn("return all.filter((p) => !isCoursePhoto(p));", core_js)
        self.assertNotIn("return list.length ? list : all;", core_js)
        self.assertIn(b'id="up-btn-course"', home.content)
        self.assertIn(b'id="up-btn-event"', home.content)
        self.assertIn(b'id="up-btn-bulk"', home.content)
        self.assertIn(b'id="up-bulk-panel"', home.content)
        self.assertIn(b'id="up-bulk-files"', home.content)
        self.assertIn(b'id="landing-upload-course-btn"', home.content)
        self.assertIn(b'id="landing-upload-event-btn"', home.content)
        self.assertIn(b'id="landing-upload-bulk-btn"', home.content)
        self.assertIn(b'id="gallery-upload-course-btn"', home.content)
        self.assertIn(b'id="gallery-upload-event-btn"', home.content)
        self.assertIn(b'id="gallery-upload-bulk-btn"', home.content)
        self.assertIn(b"Upload Course Photograph", home.content)
        self.assertIn(b"Upload Event Photograph", home.content)
        self.assertIn(b"Bulk Upload", home.content)


    def test_login_authentication_and_invalid_password_rejection(self) -> None:
        """Verifies proper login for Admin and Archive Manager and rejects invalid passwords."""
        bad = self._login("admin", "wrongpass")
        self.assertEqual(bad.status_code, 401)

        admin_login = self._login("admin", "admin123")
        self.assertEqual(admin_login.status_code, 200)
        self.assertEqual(admin_login.json()["user"]["role"], "admin")

        mgr_login = self._login("manager", "manager123")
        self.assertEqual(mgr_login.status_code, 200)
        self.assertEqual(mgr_login.json()["user"]["role"], "archive_manager")

    def test_admin_can_create_and_manage_archive_managers_and_manager_cannot(self) -> None:
        """Verifies only Admin can create, deactivate, or delete Archive Manager accounts."""
        # Archive Manager cannot create or list users
        mgr_tok = self._login("manager", "manager123").json()["sessionToken"]
        forbidden = self.client.post(
            "/api/v1/users",
            data=json.dumps(
                {
                    "username": "unauthorized_mgr",
                    "displayName": "Capt. Unauthorized",
                    "password": "pass123",
                    "department": "Signal Wing",
                }
            ),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {mgr_tok}",
        )
        self.assertEqual(forbidden.status_code, 403)

        # Admin can create a new Archive Manager
        admin_tok = self._login("admin", "admin123").json()["sessionToken"]
        create_resp = self.client.post(
            "/api/v1/users",
            data=json.dumps(
                {
                    "username": "rathore",
                    "displayName": "Maj. V. S. Willow",
                    "password": "rathore123",
                    "department": "Signal Wing",
                }
            ),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {admin_tok}",
        )
        self.assertEqual(create_resp.status_code, 201)
        self.assertEqual(create_resp.json()["user"]["role"], "archive_manager")

        # Newly created Archive Manager can log in
        new_mgr_login = self._login("rathore", "rathore123")
        self.assertEqual(new_mgr_login.status_code, 200)

        # Admin can deactivate the Archive Manager
        deact = self.client.patch(
            "/api/v1/users/rathore",
            data=json.dumps({"active": False}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {admin_tok}",
        )
        self.assertEqual(deact.status_code, 200)
        self.assertFalse(deact.json()["user"]["active"])

        # Deactivated Archive Manager cannot log in
        blocked_login = self._login("rathore", "rathore123")
        self.assertEqual(blocked_login.status_code, 403)

        # Admin can delete the Archive Manager
        del_resp = self.client.delete(
            "/api/v1/users/rathore",
            HTTP_AUTHORIZATION=f"Bearer {admin_tok}",
        )
        self.assertEqual(del_resp.status_code, 200)
        self.assertFalse(CampusUser.objects.filter(username="rathore").exists())


    def test_cookie_mutations_require_csrf_while_bearer_works(self) -> None:
        """Cookie-only mutations without X-CSRFToken must return 403; adding X-CSRFToken or Bearer succeeds."""
        c = Client(enforce_csrf_checks=True)
        login = c.post(
            "/api/v1/auth/login",
            data=json.dumps({"username": "manager", "password": "manager123"}),
            content_type="application/json",
        )
        self.assertEqual(login.status_code, 200)
        csrf_tok = login.json()["csrfToken"]
        tok = login.json()["sessionToken"]

        # Cookie-only POST without X-CSRFToken -> blocked (403)
        blocked = c.post(
            "/api/v1/tags",
            data=json.dumps({"canonicalLabel": "CsrfBlocked"}),
            content_type="application/json",
        )
        self.assertEqual(blocked.status_code, 403)

        # Cookie-only POST WITH X-CSRFToken -> allowed (201)
        ok_csrf = c.post(
            "/api/v1/tags",
            data=json.dumps({"canonicalLabel": "CsrfAllowed"}),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=csrf_tok,
        )
        self.assertEqual(ok_csrf.status_code, 201)

        # Pure Bearer POST without cookies -> allowed (201)
        api_c = Client(enforce_csrf_checks=True)
        ok_bearer = api_c.post(
            "/api/v1/tags",
            data=json.dumps({"canonicalLabel": "BearerAllowed"}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {tok}",
        )
        self.assertEqual(ok_bearer.status_code, 201)
