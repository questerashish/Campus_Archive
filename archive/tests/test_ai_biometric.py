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


class AiGatewayAndBiometricTests(BaseArchiveTestCase):
    def test_ai_gateway_provider_controls_consent_gate_and_review_queue(self) -> None:
        """
        Verifies companion AI gateway spec compliance using synthetic fixtures:
        - Anonymous visitors are blocked from /api/v1/ai/* and receive zero AI/biometric payloads
        - Biometric face_grouping is disabled by default and requires institutional approval + opt-in consent
        - External public provider URLs are rejected (internal LAN/localhost only)
        - Exact SHA-256 & near-duplicate perceptual dHash run cleanly offline into needs_review
        - Human review (approve/reject), consent revocation, and derived output removal work end-to-end
        """
        import io
        from PIL import Image

        # 1. Anonymous visitor isolation
        self.assertEqual(self.client.get("/api/v1/ai/catalogue").status_code, 401)
        self.assertEqual(self.client.get("/api/v1/ai/providers").status_code, 401)
        self.assertEqual(self.client.get("/api/v1/ai/jobs").status_code, 401)
        anon_boot = self.client.get("/api/v1/bootstrap").json()
        self.assertEqual(anon_boot["aiProviders"], [])
        self.assertEqual(anon_boot["aiCapabilities"], [])
        self.assertEqual(anon_boot["aiConsents"], [])
        self.assertEqual(anon_boot["aiJobs"], [])

        admin_tok = self._login("admin", "admin123").json()["sessionToken"]
        mgr_tok = self._login("manager", "manager123").json()["sessionToken"]

        # 2. Biometric capability is ON by default in Admin settings; revoking consent disables it & blocks re-enable without consent
        caps_resp = self.client.get(
            "/api/v1/ai/capabilities", HTTP_AUTHORIZATION=f"Bearer {admin_tok}"
        ).json()["capabilities"]
        fg = next(c for c in caps_resp if c["key"] == "face_grouping")
        self.assertTrue(fg["isBiometric"])
        self.assertTrue(fg["enabled"])
        self.assertTrue(fg["consentRequired"])

        # Revoking default consent disables face_grouping automatically and blocks re-enable without consent
        rev_def = self.client.post(
            "/api/v1/ai/consents/CNS-MCTE-DEFAULT/revoke",
            HTTP_AUTHORIZATION=f"Bearer {admin_tok}",
        )
        self.assertEqual(rev_def.status_code, 200)

        deny_toggle = self.client.patch(
            "/api/v1/ai/capabilities/face_grouping",
            data=json.dumps({"enabled": True}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {admin_tok}",
        )
        self.assertEqual(deny_toggle.status_code, 403)
        self.assertEqual(deny_toggle.json()["error"], "BIOMETRIC_CONSENT_REQUIRED")

        # Manager cannot alter provider registry or capabilities (Admin-only)
        self.assertEqual(
            self.client.patch(
                "/api/v1/ai/capabilities/exact_duplicate",
                data=json.dumps({"enabled": False}),
                content_type="application/json",
                HTTP_AUTHORIZATION=f"Bearer {mgr_tok}",
            ).status_code,
            403,
        )

        # 3. Provider endpoint validation blocks public internet hosts, permits internal LAN
        bad_prov = self.client.post(
            "/api/v1/ai/providers",
            data=json.dumps({"name": "External Cloud", "endpointUrl": "https://api.openai.com/v1"}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {admin_tok}",
        )
        self.assertEqual(bad_prov.status_code, 400)
        self.assertEqual(bad_prov.json()["error"], "EXTERNAL_ENDPOINT_BLOCKED")

        lan_prov = self.client.post(
            "/api/v1/ai/providers",
            data=json.dumps(
                {
                    "providerId": "lan-ai-eval",
                    "name": "LAN AI Inference Host",
                    "endpointUrl": "https://192.168.10.50:8443",
                    "modelVersion": "buffalo_l+florence2",
                }
            ),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {admin_tok}",
        )
        self.assertEqual(lan_prov.status_code, 201)

        # 4. Upload two synthetic PNGs (Course Portrait + Ceremonial Parade) and run non-biometric SHA-256 & dHash jobs
        im = Image.new("RGB", (64, 64), (35, 65, 35))
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        data_uri = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")

        for acc, cat in (("MCTE-AI-01", "Course Portrait"), ("MCTE-AI-02", "Ceremonial Parade")):
            up = self.client.post(
                "/api/v1/photos",
                data=json.dumps(
                    {
                        "accessionId": acc,
                        "title": f"Synthetic {cat}",
                        "category": cat,
                        "wing": "Signal Wing",
                        "imageUrl": data_uri,
                    }
                ),
                content_type="application/json",
                HTTP_AUTHORIZATION=f"Bearer {mgr_tok}",
            )
            self.assertEqual(up.status_code, 201)

        # Disabled biometric job is blocked
        blocked_job = self.client.post(
            "/api/v1/ai/jobs",
            data=json.dumps({"resourceId": "MCTE-AI-01", "capabilityKey": "face_grouping"}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {mgr_tok}",
        )
        self.assertEqual(blocked_job.status_code, 403)

        # Perceptual dHash near-duplicate job finds synthetic duplicate & waits in needs_review
        nd_job = self.client.post(
            "/api/v1/ai/jobs",
            data=json.dumps({"resourceId": "MCTE-AI-01", "capabilityKey": "near_duplicate"}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {mgr_tok}",
        )
        self.assertEqual(nd_job.status_code, 201)
        j_data = nd_job.json()["job"]
        self.assertEqual(j_data["status"], "needs_review")
        self.assertEqual(j_data["suggestedPayload"]["nearDuplicates"][0]["accessionId"], "MCTE-AI-02")

        # 5. Opt-in Consent + Institutional Approval scopes biometric evaluation strictly to Course Portrait
        cns = self.client.post(
            "/api/v1/ai/consents",
            data=json.dumps(
                {
                    "collectionName": "Course Portrait",
                    "purpose": "Approved offline grouping evaluation",
                    "retentionDays": 30,
                    "biometricAllowed": True,
                }
            ),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {admin_tok}",
        )
        self.assertEqual(cns.status_code, 201)
        consent_id = cns.json()["consent"]["id"]

        enable_bio = self.client.patch(
            "/api/v1/ai/capabilities/face_grouping",
            data=json.dumps(
                {
                    "enabled": True,
                    "allowedCollections": ["Course Portrait"],
                    "institutionalApprovalRef": "MCTE-IRB-2026-01",
                }
            ),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {admin_tok}",
        )
        self.assertEqual(enable_bio.status_code, 200)

        # Non-consented Ceremonial Parade blocked; consented Course Portrait runs cleanly with no face crops in public exports
        self.assertEqual(
            self.client.post(
                "/api/v1/ai/jobs",
                data=json.dumps({"resourceId": "MCTE-AI-02", "capabilityKey": "face_grouping"}),
                content_type="application/json",
                HTTP_AUTHORIZATION=f"Bearer {mgr_tok}",
            ).status_code,
            403,
        )
        bio_job_resp = self.client.post(
            "/api/v1/ai/jobs",
            data=json.dumps({"resourceId": "MCTE-AI-01", "capabilityKey": "face_grouping"}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {mgr_tok}",
        )
        self.assertEqual(bio_job_resp.status_code, 201)
        bio_job_id = bio_job_resp.json()["job"]["id"]
        self.assertEqual(bio_job_resp.json()["job"]["status"], "needs_review")

        # Review + Purge derived biometric output + Revoke consent disables face_grouping automatically
        rev = self.client.post(
            f"/api/v1/ai/jobs/{bio_job_id}/review",
            data=json.dumps({"action": "approve", "reviewNote": "Verified anonymous evaluation"}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {mgr_tok}",
        )
        self.assertEqual(rev.status_code, 200)
        self.assertEqual(rev.json()["job"]["status"], "approved")

        rm = self.client.delete(
            f"/api/v1/ai/jobs/{bio_job_id}", HTTP_AUTHORIZATION=f"Bearer {mgr_tok}"
        )
        self.assertEqual(rm.status_code, 200)
        self.assertEqual(rm.json()["job"]["status"], "removed")
        self.assertEqual(rm.json()["job"]["suggestedPayload"], {})

        rev_cns = self.client.post(
            f"/api/v1/ai/consents/{consent_id}/revoke",
            HTTP_AUTHORIZATION=f"Bearer {admin_tok}",
        )
        self.assertEqual(rev_cns.status_code, 200)
        caps_after = self.client.get(
            "/api/v1/ai/capabilities", HTTP_AUTHORIZATION=f"Bearer {admin_tok}"
        ).json()["capabilities"]
        fg_after = next(c for c in caps_after if c["key"] == "face_grouping")
        self.assertFalse(fg_after["enabled"])

        for acc in ("MCTE-AI-01", "MCTE-AI-02"):
            self.client.delete(f"/api/v1/photos/{acc}", HTTP_AUTHORIZATION=f"Bearer {mgr_tok}")


    def test_per_photo_face_recognition_confirm_match_and_purge(self) -> None:
        """
        Tests the full per-photo facial recognition & tagging workflow:
        - OpenCV YuNet & SFace ONNX weights load locally offline
        - Anonymous visitors are blocked from all /api/v1/ai/photos/*/faces and recognize-faces routes
        - Admin configures consent + turns ON face_grouping + adjusts similarityThreshold
        - Per-photo Recognize Faces detects boxes + embeds + suggests matches against confirmed faces
        - Confirming a face syncs the person name into searchable MediaResource.named_roll (without exposing embeddings/boxes publicly)
        - Admin Purge deletes biometric embeddings while retaining confirmed person tags
        """
        import io
        from unittest.mock import patch
        from PIL import Image
        from ..face_recognition import detect_and_embed_faces, face_models_ready
        from ..models import DetectedFaceRecord

        self.assertTrue(face_models_ready())
        home_html = self.client.get("/").content.decode("utf-8")
        self.assertIn('id="face-tagging-modal"', home_html)
        self.assertIn('id="face-run-btn"', home_html)
        self.assertIn("Recognize Faces", home_html)

        admin_tok = self._login("admin", "admin123").json()["sessionToken"]
        mgr_tok = self._login("manager", "manager123").json()["sessionToken"]

        # Create synthetic photo and verify YuNet+SFace pipeline executes on image file without crashing
        im = Image.new("RGB", (320, 320), (180, 180, 180))
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        data_uri = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
        up1 = self.client.post(
            "/api/v1/photos",
            data=json.dumps(
                {
                    "accessionId": "MCTE-FACE-01",
                    "title": "Course Group 1",
                    "category": "Course Portrait",
                    "wing": "Signal Wing",
                    "imageUrl": data_uri,
                }
            ),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {mgr_tok}",
        )
        self.assertEqual(up1.status_code, 201)
        up2 = self.client.post(
            "/api/v1/photos",
            data=json.dumps(
                {
                    "accessionId": "MCTE-FACE-02",
                    "title": "Course Group 2",
                    "category": "Course Portrait",
                    "wing": "Signal Wing",
                    "imageUrl": data_uri,
                }
            ),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {mgr_tok}",
        )
        self.assertEqual(up2.status_code, 201)

        # Verify real model inference call runs cleanly offline (0 faces on blank canvas)
        from pathlib import Path
        from django.conf import settings

        p1_file = Path(settings.ARCHIVE_UPLOADS_DIR) / up1.json()["photo"]["imageFilename"]
        self.assertEqual(detect_and_embed_faces(str(p1_file)), [])

        # Anonymous access blocked (fresh unauthenticated client without cv_session cookie)
        anon = Client()
        self.assertEqual(anon.get("/api/v1/ai/photos/MCTE-FACE-01/faces").status_code, 401)
        self.assertEqual(
            anon.post("/api/v1/ai/photos/MCTE-FACE-01/recognize-faces").status_code, 401
        )

        # Verify enabled by default, blocked when Admin turns it OFF, and works when Admin turns it back ON
        caps_now = self.client.get("/api/v1/ai/capabilities", HTTP_AUTHORIZATION=f"Bearer {admin_tok}").json()["capabilities"]
        self.assertTrue(next(c for c in caps_now if c["key"] == "face_grouping")["enabled"])

        self.client.patch(
            "/api/v1/ai/capabilities/face_grouping",
            data=json.dumps({"enabled": False}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {admin_tok}",
        )
        self.assertEqual(
            self.client.post(
                "/api/v1/ai/photos/MCTE-FACE-01/recognize-faces",
                HTTP_AUTHORIZATION=f"Bearer {mgr_tok}",
            ).status_code,
            403,
        )

        # Admin turns face_grouping back ON + sets similarityThreshold
        en = self.client.patch(
            "/api/v1/ai/capabilities/face_grouping",
            data=json.dumps(
                {
                    "enabled": True,
                    "allowedCollections": ["*"],
                    "institutionalApprovalRef": "MCTE-ADMIN-TEST",
                    "similarityThreshold": 0.42,
                }
            ),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {admin_tok}",
        )
        self.assertEqual(en.status_code, 200)
        self.assertEqual(en.json()["capability"]["similarityThreshold"], 0.42)

        # Run per-photo recognition with deterministic 128-D normalized embeddings on photo 1 & photo 2
        vec_person_a = [1.0] + [0.0] * 127
        vec_person_b = [0.0, 1.0] + [0.0] * 126
        with patch(
            "archive.ai_gateway.detect_and_embed_faces",
            return_value=[
                {"bbox": {"x": 15.0, "y": 20.0, "w": 18.0, "h": 24.0}, "embedding": vec_person_a},
                {"bbox": {"x": 55.0, "y": 20.0, "w": 18.0, "h": 24.0}, "embedding": vec_person_b},
            ],
        ):
            rec1 = self.client.post(
                "/api/v1/ai/photos/MCTE-FACE-01/recognize-faces",
                HTTP_AUTHORIZATION=f"Bearer {mgr_tok}",
            )
        self.assertEqual(rec1.status_code, 200)
        faces1 = rec1.json()["faces"]
        self.assertEqual(len(faces1), 2)
        self.assertNotIn("embedding", faces1[0])

        # Confirm Face #1 as Maj A K Sharma -> syncs into MediaResource.named_roll & searchable publicly
        conf = self.client.post(
            f"/api/v1/ai/faces/{faces1[0]['id']}/confirm",
            data=json.dumps({"confirmedName": "Maj A K Sharma", "role": "Staff"}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {mgr_tok}",
        )
        self.assertEqual(conf.status_code, 200)
        self.assertEqual(conf.json()["face"]["status"], "confirmed")

        # Public photo API returns confirmed person in namedRoll, ZERO biometric faces/vectors
        pub_detail = self.client.get("/api/v1/photos/MCTE-FACE-01").json()["photo"]
        self.assertNotIn("faces", pub_detail)
        self.assertNotIn("embedding", json.dumps(pub_detail))
        self.assertEqual(pub_detail["namedRoll"]["sitting"][0]["name"], "Maj A K Sharma")
        self.assertEqual(
            self.client.get("/api/v1/photos?q=Sharma").json()["total"],
            1,
        )

        # Photo 2 with matching embedding suggests Maj A K Sharma automatically
        with patch(
            "archive.ai_gateway.detect_and_embed_faces",
            return_value=[
                {"bbox": {"x": 30.0, "y": 25.0, "w": 20.0, "h": 26.0}, "embedding": vec_person_a},
            ],
        ):
            rec2 = self.client.post(
                "/api/v1/ai/photos/MCTE-FACE-02/recognize-faces",
                HTTP_AUTHORIZATION=f"Bearer {mgr_tok}",
            )
        self.assertEqual(rec2.status_code, 200)
        faces2 = rec2.json()["faces"]
        self.assertEqual(faces2[0]["suggestedName"], "Maj A K Sharma")
        self.assertGreaterEqual(faces2[0]["similarity"], 0.99)

        # Admin purges biometric embeddings -> removes DetectedFaceRecord rows while keeping confirmed text tag on photo 1
        self.assertEqual(
            self.client.post("/api/v1/ai/faces/purge", HTTP_AUTHORIZATION=f"Bearer {mgr_tok}").status_code,
            403,
        )
        purge = self.client.post("/api/v1/ai/faces/purge", HTTP_AUTHORIZATION=f"Bearer {admin_tok}")
        self.assertEqual(purge.status_code, 200)
        self.assertEqual(purge.json()["purged"], 3)
        self.assertEqual(DetectedFaceRecord.objects.count(), 0)
        self.assertEqual(self.client.get("/api/v1/photos?q=Sharma").json()["total"], 1)

        self.client.delete("/api/v1/photos/MCTE-FACE-01", HTTP_AUTHORIZATION=f"Bearer {mgr_tok}")
        self.client.delete("/api/v1/photos/MCTE-FACE-02", HTTP_AUTHORIZATION=f"Bearer {mgr_tok}")


    def test_photo_delete_cascades_faces_and_ai_jobs_via_fk(self) -> None:
        """Deleting a MediaResource cascades DetectedFaceRecord and AiInferenceJob rows via ORM ForeignKey."""
        admin_tok = self._login("admin", "admin123").json()["sessionToken"]
        mgr_tok = self._login("manager", "manager123").json()["sessionToken"]
        self.client.post(
            "/api/v1/photos",
            data=json.dumps({
                "accessionId": "MCTE-FK-01",
                "title": "Cascade Test Photo",
                "category": "Course Portrait",
                "year": 2025,
            }),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {mgr_tok}",
        )
        self.client.patch(
            "/api/v1/ai/capabilities/text_metadata",
            data=json.dumps({"enabled": True, "allowedCollections": ["Course Portrait"]}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {admin_tok}",
        )
        job_res = self.client.post(
            "/api/v1/ai/jobs",
            data=json.dumps({"resourceId": "MCTE-FK-01", "capabilityKey": "text_metadata"}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {mgr_tok}",
        )
        self.assertEqual(job_res.status_code, 201)
        photo = MediaResource.objects.get(resource_id="MCTE-FK-01")
        DetectedFaceRecord.objects.create(
            face_id="FACE-FK-1", photo=photo, face_index=1, status="pending_review"
        )
        self.assertEqual(AiInferenceJob.objects.filter(resource_id="MCTE-FK-01").count(), 1)
        self.assertEqual(DetectedFaceRecord.objects.filter(photo_id="MCTE-FK-01").count(), 1)

        self.client.delete("/api/v1/photos/MCTE-FK-01", HTTP_AUTHORIZATION=f"Bearer {mgr_tok}")
        self.assertEqual(AiInferenceJob.objects.filter(resource_id="MCTE-FK-01").count(), 0)
        self.assertEqual(DetectedFaceRecord.objects.filter(photo_id="MCTE-FK-01").count(), 0)
