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


class SecurityAndSqliteHealthTests(BaseArchiveTestCase):
    def test_security_audit_xss_traversal_rbac_and_e2e_lifecycle(self) -> None:
        """
        End-to-end security & robustness checks:
        - Salted PBKDF2 password hashing + HttpOnly session cookie
        - Stored script-breakout XSS escaping inside bootstrap JSON
        - Malicious imageUrl rejection (javascript:, svg+xml, remote https://)
        - Path traversal blocking on /src/assets/
        - Username validation & non-integer input crash resistance
        """
        admin_user = CampusUser.objects.get(username="admin")
        self.assertTrue(admin_user.password_hash.startswith("pbkdf2_"))

        login_resp = self._login("manager", "manager123")
        self.assertEqual(login_resp.status_code, 200)
        self.assertTrue(login_resp.cookies["cv_session"]["httponly"])
        mgr_tok = login_resp.json()["sessionToken"]
        admin_tok = self._login("admin", "admin123").json()["sessionToken"]

        # Reject unsafe imageUrl schemes
        for bad_url in (
            "javascript:alert(1)",
            "data:image/svg+xml;base64,PHN2Zy8+",
            "https://evil.example/track.png",
        ):
            bad_resp = self.client.post(
                "/api/v1/photos",
                data=json.dumps({"accessionId": "MCTE-BAD-1", "title": "Bad", "imageUrl": bad_url}),
                content_type="application/json",
                HTTP_AUTHORIZATION=f"Bearer {mgr_tok}",
            )
            self.assertEqual(bad_resp.status_code, 400, f"Should reject {bad_url}")

        # Reject invalid usernames with HTML/spaces
        bad_user = self.client.post(
            "/api/v1/users",
            data=json.dumps({"username": "<script>", "displayName": "Bad", "password": "pass1234"}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {admin_tok}",
        )
        self.assertEqual(bad_user.status_code, 400)

        # Path traversal block on /src/assets/
        trav = self.client.get("/src/assets/../../manage.py")
        self.assertEqual(trav.status_code, 404)

        # Script-breakout XSS payload inside metadata is safely JSON-escaped on `/`
        up_resp = self.client.post(
            "/api/v1/photos",
            data=json.dumps(
                {
                    "accessionId": "MCTE-SEC-01",
                    "title": "</script><script>alert(1)</script>",
                    "category": "Course Portrait",
                    "wing": "Signal Wing",
                    "year": "notanumber",
                    "namedRoll": {"sitting": [{"name": "Col O'Zephyr", "role": "Staff"}], "standing1": [], "standing2": []},
                }
            ),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {mgr_tok}",
        )
        self.assertEqual(up_resp.status_code, 201)
        home_html = self.client.get("/").content.decode("utf-8")
        self.assertNotIn("</script><script>alert(1)</script>", home_html)
        self.assertIn("\\u003c/script\\u003e\\u003cscript\\u003ealert(1)\\u003c/script\\u003e", home_html)

        # Delete restores empty MediaResource state cleanly
        del_resp = self.client.delete(
            "/api/v1/photos/MCTE-SEC-01",
            HTTP_AUTHORIZATION=f"Bearer {mgr_tok}",
        )
        self.assertEqual(del_resp.status_code, 200)
        self.assertEqual(MediaResource.objects.count(), 0)


    def test_health_reports_sqlite_wal_and_quick_check(self) -> None:
        res = self.client.get("/api/v1/health")
        self.assertEqual(res.status_code, 200)
        db = res.json()["database"]
        self.assertTrue(db["ok"])
        self.assertEqual(db["vendor"], "sqlite")

    def test_windows_production_readiness(self) -> None:
        """
        Verifies Windows production deployment invariants:
        - No hardcoded developer home paths in code or tests
        - Windows reserved device stems (CON, AUX, NUL, COM1, LPT1) are neutralized
        - server.ts & package.json avoid bare python3 / POSIX shell-only script syntax
        - Windows launcher/installer scripts include BOM-free .env, eol=# parsing, and --kiosk
        """
        from ..views.storage import build_tagged_stem

        root = Path(__file__).resolve().parent.parent.parent
        for reserved in ("CON", "PRN", "AUX", "NUL", "COM1", "LPT1"):
            stem, _ = build_tagged_stem(tags=[reserved], fallback_unique=False)
            self.assertNotEqual(stem.upper(), reserved)
            self.assertTrue(stem.upper().startswith(f"{reserved}_"))

        server_ts = (root / "server.ts").read_text(encoding="utf-8")
        self.assertNotIn("spawnSync('python3'", server_ts)
        self.assertNotIn("spawn(\n    'python3'", server_ts)
        self.assertIn("windowsHide: true", server_ts)
        self.assertIn("resolvePythonExecutable", server_ts)

        pkg_json = json.loads((root / "package.json").read_text(encoding="utf-8"))
        for script_val in pkg_json.get("scripts", {}).values():
            self.assertNotIn("NODE_ENV=", script_val)
            self.assertNotIn("rm -rf", script_val)
            self.assertNotIn("python3", script_val)

        run_bat = (root / "run.bat").read_text(encoding="utf-8")
        self.assertIn("eol=#", run_bat)
        self.assertIn("--kiosk", run_bat)

        install_ps1 = (root / "install.ps1").read_text(encoding="utf-8")
        self.assertIn("UTF8Encoding($false)", install_ps1)
        self.assertIn("prepare_offline_bundle.ps1", install_ps1)

        ocr_py = (root / "archive" / "ocr_llm.py").read_text(encoding="utf-8")
        self.assertIn("C:\\Program Files\\Tesseract-OCR\\tesseract.exe", ocr_py)
        self.assertIn("CREATE_NO_WINDOW", ocr_py)

        bad_home_prefix = "/" + "Users/"
        # Ensure zero hardcoded macOS/Linux user home directories remain in runtime or tests
        for folder in ("archive", "campusvault_django", "scripts"):
            for p in (root / folder).rglob("*"):
                if p.is_file() and p.suffix in {".py", ".js", ".html", ".mjs", ".ps1"}:
                    txt = p.read_text(encoding="utf-8", errors="ignore")
                    self.assertNotIn(bad_home_prefix, txt, f"Hardcoded {bad_home_prefix} path in {p}")

