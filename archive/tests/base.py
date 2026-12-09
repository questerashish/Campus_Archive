"""Shared Base TestCase with isolated temp `/uploads/` and `/docs/` directories."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from django.test import Client, TestCase, override_settings

from ..services import ensure_archive_seeded


class BaseArchiveTestCase(TestCase):
    def setUp(self) -> None:
        self._tmp_uploads = tempfile.TemporaryDirectory()
        self._tmp_docs = tempfile.TemporaryDirectory()
        self._uploads_override = override_settings(
            ARCHIVE_UPLOADS_DIR=Path(self._tmp_uploads.name),
            ARCHIVE_DOCS_DIR=Path(self._tmp_docs.name),
        )
        self._uploads_override.enable()
        ensure_archive_seeded(force_reset=True)
        self.client = Client()

    def tearDown(self) -> None:
        self._uploads_override.disable()
        self._tmp_uploads.cleanup()
        self._tmp_docs.cleanup()

    def _login(self, username: str, password: str):
        return self.client.post(
            "/api/v1/auth/login",
            data=json.dumps({"username": username, "password": password}),
            content_type="application/json",
        )
