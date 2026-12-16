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


class PhotoArchiveAndSearchTests(BaseArchiveTestCase):
    def test_public_unauthenticated_photo_access_and_search(self) -> None:
        """Verifies unauthenticated visitors can list, search (including named roll cells), and inspect uploaded photos without logging in."""
        mgr_tok = self._login("manager", "manager123").json()["sessionToken"]
        self.client.post(
            "/api/v1/photos",
            data=json.dumps(
                {
                    "accessionId": "MCTE-2026-010",
                    "title": "Passing Out Parade Review",
                    "category": "Ceremonial Parade",
                    "wing": "Parade Ground",
                    "year": 2026,
                    "tags": "Parade, Signal Wing",
                    "namedRoll": {
                        "sitting": [{"name": "Brig. R. K. Maple", "role": "Staff"}],
                        "standing1": [{"name": "Lt. A. K. Sage", "role": "Student"}],
                        "standing2": [],
                    },
                }
            ),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {mgr_tok}",
        )

        list_resp = self.client.get("/api/v1/photos")
        self.assertEqual(list_resp.status_code, 200)
        self.assertEqual(list_resp.json()["total"], 1)

        search_resp = self.client.get("/api/v1/photos?q=Parade")
        self.assertEqual(search_resp.status_code, 200)
        self.assertEqual(search_resp.json()["total"], 1)

        role_search = self.client.get("/api/v1/photos?q=Maple")
        self.assertEqual(role_search.status_code, 200)
        self.assertEqual(role_search.json()["total"], 1)

        detail_resp = self.client.get("/api/v1/photos/MCTE-2026-010")
        self.assertEqual(detail_resp.status_code, 200)
        photo_data = detail_resp.json()["photo"]
        self.assertEqual(photo_data["accessionId"], "MCTE-2026-010")
        self.assertEqual(
            photo_data["namedRoll"]["sitting"][0],
            {
                "name": "Brig. R. K. Maple",
                "role": "Staff",
                "appointment": "",
                "faculty": "",
                "personTags": [],
                "custom": {},
            },
        )
        self.assertEqual(
            photo_data["namedRoll"]["standing1"][0],
            {
                "name": "Lt. A. K. Sage",
                "role": "Student",
                "appointment": "",
                "faculty": "",
                "personTags": [],
                "custom": {},
            },
        )


    def test_archive_manager_handles_photo_uploads_metadata_tags_and_categories(self) -> None:
        """Verifies Archive Manager can upload photos, edit photo metadata, and manage tags & categories."""
        mgr_tok = self._login("manager", "manager123").json()["sessionToken"]
        auth_header = f"Bearer {mgr_tok}"

        # 1. Create a new Photo Category
        cat_resp = self.client.post(
            "/api/v1/categories",
            data=json.dumps(
                {
                    "name": "Convocation & Honours",
                    "code": "CONVOCATION",
                    "wing": "Signal Wing",
                    "description": "Graduation scrolls and Commandant medals.",
                }
            ),
            content_type="application/json",
            HTTP_AUTHORIZATION=auth_header,
        )
        self.assertEqual(cat_resp.status_code, 201)
        self.assertTrue(PhotoCategory.objects.filter(code="CONVOCATION").exists())

        # 2. Create a new Controlled Tag
        tag_resp = self.client.post(
            "/api/v1/tags",
            data=json.dumps(
                {
                    "canonicalLabel": "Microwave Relay",
                    "namespace": "subject",
                    "synonyms": "LOS Relay, Field Dish",
                }
            ),
            content_type="application/json",
            HTTP_AUTHORIZATION=auth_header,
        )
        self.assertEqual(tag_resp.status_code, 201)
        self.assertTrue(
            ControlledTag.objects.filter(canonical_label="Microwave Relay").exists()
        )

        # 3. Upload a new photo with metadata, tags, category, and named roll
        up_resp = self.client.post(
            "/api/v1/photos",
            data=json.dumps(
                {
                    "accessionId": "MCTE-1988-301",
                    "title": "DE-50 Convocation Honours Presentation",
                    "category": "Convocation & Honours",
                    "wing": "Signal Wing",
                    "courseName": "DE",
                    "batchNumber": "50",
                    "captureDate": "1988-11-20",
                    "captureMonth": "November",
                    "year": 1988,
                    "caption": "Presentation of Silver Medal to top graduating officer.",
                    "tags": "Microwave Relay, Signal Wing, Convocation Medal",
                    "sittingRow": "Brig. R. K. Maple, Col. S. P. Quartz",
                    "standingRow1": "Lt. A. K. Sage",
                }
            ),
            content_type="application/json",
            HTTP_AUTHORIZATION=auth_header,
        )
        self.assertEqual(up_resp.status_code, 201)
        self.assertEqual(MediaResource.objects.count(), 1)
        uploaded = MediaResource.objects.get(resource_id="MCTE-1988-301")
        self.assertEqual(uploaded.named_roll["sitting"][0]["role"], "Staff")
        self.assertEqual(uploaded.named_roll["standing1"][0]["role"], "Student")
        self.assertEqual(uploaded.course_name, "DE")
        self.assertEqual(uploaded.batch_number, "50")
        self.assertEqual(uploaded.capture_month, "November")

        # 4. Edit photo metadata, tags, and category
        edit_resp = self.client.patch(
            "/api/v1/photos/MCTE-1988-301",
            data=json.dumps(
                {
                    "title": "DE-50 Convocation Honours — Gold & Silver Medals",
                    "courseName": "RC",
                    "batchNumber": "75",
                    "captureDate": "2026-02-13",
                    "captureMonth": "February",
                    "year": 2026,
                    "tags": ["Microwave Relay", "Gold Medal"],
                }
            ),
            content_type="application/json",
            HTTP_AUTHORIZATION=auth_header,
        )
        self.assertEqual(edit_resp.status_code, 200)
        updated_photo = MediaResource.objects.get(resource_id="MCTE-1988-301")
        self.assertEqual(
            updated_photo.title,
            "DE-50 Convocation Honours — Gold & Silver Medals",
        )
        self.assertEqual(updated_photo.course_name, "RC")
        self.assertEqual(updated_photo.batch_number, "75")
        self.assertEqual(updated_photo.capture_month, "February")
        self.assertEqual(updated_photo.capture_date, "2026-02-13")
        self.assertIn("Gold Medal", updated_photo.tags)


    def test_modular_tag_groups_inline_other_and_admin_field_configs(self) -> None:
        """Verifies Admin-configurable TagGroups/Fields, Archive Manager + Other persistence, and rich person-cell search."""
        admin_tok = self._login("admin", "admin123").json()["sessionToken"]
        mgr_tok = self._login("manager", "manager123").json()["sessionToken"]

        # Archive Manager cannot configure schema TagGroups or MetadataFieldConfigs
        forbidden_grp = self.client.post(
            "/api/v1/tag-groups",
            data=json.dumps({"label": "Decoration", "key": "decoration", "scope": "person"}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {mgr_tok}",
        )
        self.assertEqual(forbidden_grp.status_code, 403)

        forbidden_fld = self.client.post(
            "/api/v1/field-configs",
            data=json.dumps({"label": "Regiment / Unit", "fieldKey": "regiment_unit", "scope": "photo"}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {mgr_tok}",
        )
        self.assertEqual(forbidden_fld.status_code, 403)

        # Admin creates custom TagGroup & custom MetadataFieldConfigs (photo + person_cell)
        grp_resp = self.client.post(
            "/api/v1/tag-groups",
            data=json.dumps(
                {
                    "label": "Decoration / Award",
                    "key": "decoration",
                    "scope": "person",
                    "inputMode": "dropdown_with_other",
                }
            ),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {admin_tok}",
        )
        self.assertEqual(grp_resp.status_code, 201)

        photo_fld_resp = self.client.post(
            "/api/v1/field-configs",
            data=json.dumps(
                {
                    "label": "Regiment / Unit",
                    "fieldKey": "regiment_unit",
                    "scope": "photo",
                    "fieldType": "text",
                    "visible": True,
                    "showInPublicFilter": True,
                }
            ),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {admin_tok}",
        )
        self.assertEqual(photo_fld_resp.status_code, 201)

        cell_fld_resp = self.client.post(
            "/api/v1/field-configs",
            data=json.dumps(
                {
                    "label": "Service No",
                    "fieldKey": "service_no",
                    "scope": "person_cell",
                    "fieldType": "text",
                    "visible": True,
                }
            ),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {admin_tok}",
        )
        self.assertEqual(cell_fld_resp.status_code, 201)

        # Removed legacy fields (cabinetDrawer, photographer, formatCaption) should not be seeded
        for removed_key in ("cabinetDrawer", "photographer", "formatCaption"):
            self.assertFalse(MetadataFieldConfig.objects.filter(field_key=removed_key).exists())

        # Admin can toggle visibility on a core field (captureMonth -> visible=False)
        fmt_cfg = MetadataFieldConfig.objects.get(field_key="captureMonth")
        patch_cfg = self.client.patch(
            f"/api/v1/field-configs/{fmt_cfg.field_id}",
            data=json.dumps({"visible": False}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {admin_tok}",
        )
        self.assertEqual(patch_cfg.status_code, 200)
        self.assertFalse(patch_cfg.json()["fieldConfig"]["visible"])

        # Archive Manager adds "+ Other" tags into Appointment (Staff) & Faculty, persisting for future dropdowns
        appt_tag_resp = self.client.post(
            "/api/v1/tags",
            data=json.dumps(
                {
                    "canonicalLabel": "Senior Directing Staff",
                    "groupKey": "appointment",
                    "appliesToRole": "Staff",
                }
            ),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {mgr_tok}",
        )
        self.assertEqual(appt_tag_resp.status_code, 201)
        self.assertEqual(appt_tag_resp.json()["tag"]["groupKey"], "appointment")
        self.assertEqual(appt_tag_resp.json()["tag"]["appliesToRole"], "Staff")

        fac_tag_resp = self.client.post(
            "/api/v1/tags",
            data=json.dumps({"canonicalLabel": "EW Faculty", "groupKey": "faculty"}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {mgr_tok}",
        )
        self.assertEqual(fac_tag_resp.status_code, 201)

        # Upload a photo with structured person cells (appointment, faculty, personTags, custom) + customMetadata
        upload_resp = self.client.post(
            "/api/v1/photos",
            data=json.dumps(
                {
                    "accessionId": "MCTE-2026-MOD-01",
                    "title": "Electronic Warfare Exercise Batch",
                    "category": "Course Portrait",
                    "wing": "Signal Wing",
                    "year": 2026,
                    "customMetadata": {"regiment_unit": "44 Signal Regiment"},
                    "namedRoll": {
                        "sitting": [
                            {
                                "name": "Brig. A. Opal",
                                "role": "Staff",
                                "appointment": "Senior Directing Staff",
                                "faculty": "EW Faculty",
                                "personTags": ["Commendation", "Signals"],
                                "custom": {"service_no": "IC-44112"},
                            }
                        ],
                        "standing1": [
                            {
                                "name": "Capt. R. Nimbus",
                                "role": "Student",
                                "appointment": "Course Senior",
                                "faculty": "Signal Wing",
                                "personTags": "Gold Medalist, DE-99",
                            }
                        ],
                        "standing2": [],
                    },
                }
            ),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {mgr_tok}",
        )
        self.assertEqual(upload_resp.status_code, 201)
        saved_photo = upload_resp.json()["photo"]
        self.assertEqual(saved_photo["customMetadata"]["regiment_unit"], "44 Signal Regiment")
        self.assertEqual(
            saved_photo["namedRoll"]["sitting"][0]["appointment"],
            "Senior Directing Staff",
        )
        self.assertEqual(
            saved_photo["namedRoll"]["standing1"][0]["personTags"],
            ["Gold Medalist", "DE-99"],
        )

        # Comma-separated personTags and custom dropdown options auto-register in ControlledTag for future dropdowns
        boot_labels = {t["canonicalLabel"] for t in self.client.get("/api/v1/bootstrap").json()["tags"]}
        self.assertIn("Senior Directing Staff", boot_labels)
        self.assertIn("EW Faculty", boot_labels)
        self.assertIn("Gold Medalist", boot_labels)

        # Verify public unauthenticated search matches appointment, faculty, personTags, and customMetadata
        for query in ("Senior Directing Staff", "EW Faculty", "Gold Medalist", "44 Signal"):
            res = self.client.get(f"/api/v1/photos?q={query}")
            self.assertEqual(res.status_code, 200)
            self.assertEqual(len(res.json()["photos"]), 1, f"Expected match for query: {query}")


    def test_persistence_across_reseed_session_clear_and_disk_uploads(self) -> None:
        """
        Verifies uploaded photos are stored cleanly on disk under /uploads/,
        auth sessions survive server restarts, and running `seed_campusvault`
        or `ensure_archive_seeded()` preserves existing photos and staff edits.
        """
        admin_resp = self._login("admin", "admin123")
        self.assertEqual(admin_resp.status_code, 200)
        admin_tok = admin_resp.json()["sessionToken"]

        # Create a small valid PNG payload
        tiny_png_b64 = base64.b64encode(
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
            b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc`\x00\x00"
            b"\x00\x02\x00\x01H\xaf\xa4q\x00\x00\x00\x00IEND\xaeB`\x82"
        ).decode("ascii")
        up_resp = self.client.post(
            "/api/v1/photos",
            data=json.dumps(
                {
                    "accessionId": "MCTE-PERSIST-01",
                    "title": "Persisted Upload",
                    "category": "Course Portrait",
                    "wing": "Signal Wing",
                    "imageUrl": f"data:image/png;base64,{tiny_png_b64}",
                }
            ),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {admin_tok}",
        )
        self.assertEqual(up_resp.status_code, 201)
        saved_url = up_resp.json()["photo"]["imageUrl"]
        self.assertTrue(saved_url.startswith("/uploads/MCTE-PERSIST-01_"))
        self.assertTrue(saved_url.endswith(".png"))

        # Disk upload serves HTTP 200 and blocks traversal
        img_resp = self.client.get(saved_url)
        self.assertEqual(img_resp.status_code, 200)
        self.assertTrue(b"".join(img_resp.streaming_content).startswith(b"\x89PNG"))
        self.assertEqual(self.client.get("/uploads/../../manage.py").status_code, 404)

        # Delete default seeded user 'manager2' and clear in-memory session cache (simulates restart)
        self.client.delete("/api/v1/users/manager2", HTTP_AUTHORIZATION=f"Bearer {admin_tok}")
        self.assertFalse(CampusUser.objects.filter(username="manager2").exists())
        pass  # Sessions live purely in SQLite SessionStore

        # Re-running install seed must preserve photos, modified users, and persisted login session
        call_command("seed_campusvault")
        self.assertEqual(MediaResource.objects.count(), 1)
        self.assertFalse(CampusUser.objects.filter(username="manager2").exists())

        me_after_restart = self.client.get(
            "/api/v1/auth/me", HTTP_AUTHORIZATION=f"Bearer {admin_tok}"
        )
        self.assertEqual(me_after_restart.status_code, 200)
        self.assertEqual(me_after_restart.json()["user"]["username"], "admin")

        # Cleanup uploaded photo also cleans its disk file
        self.client.delete(
            "/api/v1/photos/MCTE-PERSIST-01", HTTP_AUTHORIZATION=f"Bearer {admin_tok}"
        )
        self.assertEqual(self.client.get(saved_url).status_code, 404)

    def test_tag_and_month_image_rename_and_deduplication(self) -> None:
        """
        Verifies uploaded photos are renamed based on tags + month after saving,
        derive month automatically from captureDate if captureMonth is omitted,
        deduplicate collisions cleanly (_2), and rename on PATCH when tags/month change.
        """
        mgr_tok = self._login("manager", "manager123").json()["sessionToken"]
        tiny_png_b64 = base64.b64encode(
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
            b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc`\x00\x00"
            b"\x00\x02\x00\x01H\xaf\xa4q\x00\x00\x00\x00IEND\xaeB`\x82"
        ).decode("ascii")
        data_uri = f"data:image/png;base64,{tiny_png_b64}"

        r1 = self.client.post(
            "/api/v1/photos",
            data=json.dumps(
                {
                    "accessionId": "MCTE-REN-01",
                    "title": "RC 75 Course Photo",
                    "tags": "RC 75, Signal Wing",
                    "captureMonth": "February",
                    "imageUrl": data_uri,
                }
            ),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {mgr_tok}",
        )
        self.assertEqual(r1.status_code, 201)
        p1 = r1.json()["photo"]
        self.assertEqual(p1["imageFilename"], "RC_75_Signal_Wing_February.png")
        self.assertEqual(p1["imageUrl"], "/uploads/RC_75_Signal_Wing_February.png")
        self.assertEqual(self.client.get(p1["imageUrl"]).status_code, 200)

        # Duplicate tag + month gets cleanly suffixed (_2) and captureMonth auto-derived from captureDate
        r2 = self.client.post(
            "/api/v1/photos",
            data=json.dumps(
                {
                    "accessionId": "MCTE-REN-02",
                    "title": "RC 75 Second Plate",
                    "tags": "RC 75, Signal Wing",
                    "captureDate": "2026-02-14",
                    "imageUrl": data_uri,
                }
            ),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {mgr_tok}",
        )
        self.assertEqual(r2.status_code, 201)
        p2 = r2.json()["photo"]
        self.assertEqual(p2["captureMonth"], "February")
        self.assertEqual(p2["imageFilename"], "RC_75_Signal_Wing_February_2.png")

        # Updating tags + month via PATCH renames disk file and cleans old name
        patch_resp = self.client.patch(
            "/api/v1/photos/MCTE-REN-02",
            data=json.dumps({"tags": "Ceremonial Parade", "captureMonth": "March"}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {mgr_tok}",
        )
        self.assertEqual(patch_resp.status_code, 200)
        p2_updated = patch_resp.json()["photo"]
        self.assertEqual(p2_updated["imageFilename"], "Ceremonial_Parade_March.png")
        self.assertEqual(self.client.get("/uploads/RC_75_Signal_Wing_February_2.png").status_code, 404)
        served = self.client.get("/uploads/Ceremonial_Parade_March.png")
        self.assertEqual(served.status_code, 200)
        # Deleting while the file is still open (being served) must not crash on Windows.
        self.client.delete("/api/v1/photos/MCTE-REN-02", HTTP_AUTHORIZATION=f"Bearer {mgr_tok}")
        served.close()

        self.client.delete("/api/v1/photos/MCTE-REN-01", HTTP_AUTHORIZATION=f"Bearer {mgr_tok}")


    def test_multipart_photo_upload_compact_response_and_fts5_search(self) -> None:
        """Verifies streaming multipart/form-data photo upload, ?compact=1 payload, and SQLite FTS5 search."""
        mgr_tok = self._login("manager", "manager123").json()["sessionToken"]
        tiny_png = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+X2ZkAAAAASUVORK5CYII="
        )
        upload = SimpleUploadedFile("parade.png", tiny_png, content_type="image/png")
        resp = self.client.post(
            "/api/v1/photos?compact=1",
            data={
                "accessionId": "MCTE-MP-01",
                "title": "Signals Multipart Parade",
                "category": "Ceremonial Parade",
                "wing": "Parade Ground",
                "year": "2025",
                "captureMonth": "October",
                "tags": "ParadeTag",
                "file": upload,
            },
            HTTP_AUTHORIZATION=f"Bearer {mgr_tok}",
        )
        self.assertEqual(resp.status_code, 201)
        body = resp.json()
        self.assertIn("bootstrapCounts", body)
        self.assertNotIn("bootstrap", body)
        self.assertEqual(body["photo"]["imageFilename"], "ParadeTag_October.png")
        self.assertTrue((Path(self._tmp_uploads.name) / "ParadeTag_October.png").is_file())

        search = self.client.get("/api/v1/photos?q=Signals").json()
        self.assertEqual(search["total"], 1)

    def test_saved_photo_rescan_ocr_and_manage_ui_elements(self) -> None:
        """Verifies POST /api/v1/photos/<id>/rescan-ocr on saved /uploads/ file and Manage UI controls."""
        import io
        from PIL import Image, ImageDraw, ImageFont

        home_html = self.client.get("/").content.decode("utf-8")
        for marker in ('id="view-manage"', 'id="nav-manage"', 'id="manage-search-input"', 'id="edit-rescan-ocr-btn"', 'id="edit-face-btn"'):
            self.assertIn(marker, home_html)

        img = Image.new("RGB", (1100, 320), "white")
        draw = ImageDraw.Draw(img)
        draw.text((28, 36), "MCTE MHOW\nRC 75 COURSE\nSIGNAL WING\n12 FEB 2025", fill="black", font=ImageFont.load_default(size=24))
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")

        mgr_tok = self._login("manager", "manager123").json()["sessionToken"]
        up = self.client.post(
            "/api/v1/photos",
            data=json.dumps({
                "accessionId": "MCTE-RSC-01",
                "title": "Placeholder Photo",
                "category": "Course Portrait",
                "tags": ["RescanTest"],
                "imageUrl": f"data:image/png;base64,{b64}",
            }),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {mgr_tok}",
        )
        self.assertEqual(up.status_code, 201)

        # Unauthenticated rescan rejected
        self.assertEqual(Client().post("/api/v1/photos/MCTE-RSC-01/rescan-ocr").status_code, 401)

        rescan = self.client.post(
            "/api/v1/photos/MCTE-RSC-01/rescan-ocr",
            data=json.dumps({"apply": True}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {mgr_tok}",
        )
        self.assertEqual(rescan.status_code, 200)
        body = rescan.json()
        self.assertTrue(body["applied"])
        self.assertIn("RapidOCR", body["ocrEngine"])
        self.assertIn("MCTE", body["ocrText"].upper())
        self.assertEqual(body["photo"]["year"], 2025)

    def test_homepage_zoom_full_photo_and_admin_enhance(self) -> None:
        """
        Verifies:
        - Homepage carousels use object-fit: contain (no cropping) and include zoom in/out controls
        - Admin-only Photo Enhance page & API support preview, 2x upscale, copy, and replace
        - Archive Manager and anonymous visitors cannot access /api/v1/photos/<id>/enhance
        """
        html = self.client.get("/").content.decode("utf-8")
        css = (Path(__file__).resolve().parent.parent / "static" / "archive" / "portal.css").read_text(encoding="utf-8")
        self.assertIn("object-fit: contain;", css)
        for el_id in (
            'id="courses-zoom-in-btn"',
            'id="courses-zoom-out-btn"',
            'id="events-zoom-in-btn"',
            'id="events-zoom-out-btn"',
            'id="nav-enhance"',
            'id="view-enhance"',
        ):
            self.assertIn(el_id, html)

        import io
        from PIL import Image

        buf = io.BytesIO()
        Image.new("RGB", (60, 40), (120, 140, 160)).save(buf, format="PNG")
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")

        mgr_tok = self._login("manager", "manager123").json()["sessionToken"]
        admin_tok = self._login("admin", "admin123").json()["sessionToken"]
        up = self.client.post(
            "/api/v1/photos",
            data=json.dumps({
                "accessionId": "MCTE-ENH-01",
                "title": "Enhance Target",
                "category": "Course Portrait",
                "tags": ["Enhance"],
                "imageUrl": f"data:image/png;base64,{b64}",
            }),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {mgr_tok}",
        )
        self.assertEqual(up.status_code, 201)

        # Unauthenticated -> 401; Archive Manager -> 403
        self.assertEqual(Client().post("/api/v1/photos/MCTE-ENH-01/enhance").status_code, 401)
        self.assertEqual(
            self.client.post(
                "/api/v1/photos/MCTE-ENH-01/enhance",
                data=json.dumps({"apply": False}),
                content_type="application/json",
                HTTP_AUTHORIZATION=f"Bearer {mgr_tok}",
            ).status_code,
            403,
        )

        # Admin preview with 2x upscale
        prev = self.client.post(
            "/api/v1/photos/MCTE-ENH-01/enhance",
            data=json.dumps({"apply": False, "preset": "upscale_2x"}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {admin_tok}",
        )
        self.assertEqual(prev.status_code, 200)
        pdata = prev.json()
        self.assertFalse(pdata["applied"])
        self.assertTrue(pdata["dataUrl"].startswith("data:image/png;base64,"))
        self.assertEqual((pdata["origWidth"], pdata["origHeight"]), (60, 40))
        self.assertEqual((pdata["width"], pdata["height"]), (120, 80))

        # Admin save as copy
        cpy = self.client.post(
            "/api/v1/photos/MCTE-ENH-01/enhance",
            data=json.dumps({"apply": True, "mode": "copy", "preset": "archival_restore"}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {admin_tok}",
        )
        self.assertEqual(cpy.status_code, 201)
        self.assertIn("(Enhanced)", cpy.json()["photo"]["title"])

        # Admin replace original
        rep = self.client.post(
            "/api/v1/photos/MCTE-ENH-01/enhance",
            data=json.dumps({"apply": True, "mode": "replace", "preset": "clarity"}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {admin_tok}",
        )
        self.assertEqual(rep.status_code, 200)
        self.assertTrue(rep.json()["applied"])
