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


class KnowledgeDocumentArchiveTests(BaseArchiveTestCase):
    def test_knowledge_archive_docs_search_visibility_and_model_config(self) -> None:
        """
        End-to-end Knowledge & Document Archive test:
        - Rejects unsafe HTML/EXE uploads
        - Extracts Word (.docx), PowerPoint (.pptx slides), Excel (.xlsx), and Text (.md) offline
        - Persists files under data/docs/ with Tag+Month naming & _2 collision deduplication
        - Deep keyword search locates text inside PowerPoint Slide 2 & returns locationLabel/snippet
        - Staff-Only documents are strictly hidden from public bootstrap/search & return 401 anonymously
        - Admin configures Ollama model selections for text_metadata and semantic_search; PATCH renames disk file; DELETE cleans up
        """
        import io
        import zipfile
        from unittest.mock import patch
        from docx import Document as DocxDocument
        import openpyxl

        admin_tok = self._login("admin", "admin123").json()["sessionToken"]
        mgr_tok = self._login("manager", "manager123").json()["sessionToken"]

        # 1. Reject unsafe HTML upload
        bad_doc = self.client.post(
            "/api/v1/docs",
            data=json.dumps({
                "title": "Bad File",
                "originalFileName": "payload.html",
                "fileDataUrl": "data:text/html;base64,PGh0bWw+PHNjcmlwdD5hbGVydCgxKTwvc2NyaXB0PjwvaHRtbD4=",
            }),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {mgr_tok}",
        )
        self.assertEqual(bad_doc.status_code, 400)

        # Build a real in-memory .pptx with Slide 1 and Slide 2
        pptx_buf = io.BytesIO()
        with zipfile.ZipFile(pptx_buf, "w") as zf:
            zf.writestr(
                "ppt/slides/slide1.xml",
                '<?xml version="1.0" encoding="UTF-8"?><p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><p:cSld><p:spTree><p:sp><p:txBody><a:p><a:r><a:t>MCTE Signal Wing Briefing</a:t></a:r></a:p></p:txBody></p:sp></p:spTree></p:cSld></p:sld>',
            )
            zf.writestr(
                "ppt/slides/slide2.xml",
                '<?xml version="1.0" encoding="UTF-8"?><p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><p:cSld><p:spTree><p:sp><p:txBody><a:p><a:r><a:t>Tactical Troposcatter Relay Calibration Note</a:t></a:r></a:p></p:txBody></p:sp></p:spTree></p:cSld></p:sld>',
            )
        pptx_b64 = base64.b64encode(pptx_buf.getvalue()).decode("ascii")
        pptx_data_url = f"data:application/vnd.openxmlformats-officedocument.presentationml.presentation;base64,{pptx_b64}"

        # Analyze PPTX first
        ana = self.client.post(
            "/api/v1/docs/analyze",
            data=json.dumps({"fileDataUrl": pptx_data_url, "filename": "signal_brief.pptx"}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {mgr_tok}",
        )
        self.assertEqual(ana.status_code, 200)
        self.assertEqual(ana.json()["chunkCount"], 2)
        self.assertEqual(ana.json()["fields"]["docType"], "Lecture Presentation (PPT)")

        # Save PPTX #1 (Public) -> Tag + Month naming
        up1 = self.client.post(
            "/api/v1/docs",
            data=json.dumps({
                "fileDataUrl": pptx_data_url,
                "originalFileName": "signal_brief.pptx",
                "title": "Signal Wing Tactical Briefing",
                "docType": "Lecture Presentation (PPT)",
                "visibility": "public",
                "wing": "Signal Wing",
                "courseName": "RC-75",
                "captureMonth": "October",
                "year": 2025,
                "tags": ["Troposcatter", "Signal Wing"],
            }),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {mgr_tok}",
        )
        self.assertEqual(up1.status_code, 201)
        doc1 = up1.json()["document"]
        self.assertEqual(doc1["fileName"], "Troposcatter_Signal_Wing_October.pptx")
        self.assertTrue((Path(self._tmp_docs.name) / doc1["fileName"]).is_file())
        self.assertEqual(KnowledgeChunk.objects.filter(doc_id=doc1["id"]).count(), 2)

        # Save duplicate Tag+Month PPTX #2 (Staff Only) -> collision suffix _2.pptx
        up2 = self.client.post(
            "/api/v1/docs",
            data=json.dumps({
                "fileDataUrl": pptx_data_url,
                "originalFileName": "restricted_brief.pptx",
                "title": "Restricted EW Exercise Brief",
                "docType": "Lecture Presentation (PPT)",
                "visibility": "staff_only",
                "wing": "Signal Wing",
                "captureMonth": "October",
                "year": 2025,
                "tags": ["Troposcatter", "Signal Wing"],
            }),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {mgr_tok}",
        )
        self.assertEqual(up2.status_code, 201)
        doc2 = up2.json()["document"]
        self.assertEqual(doc2["fileName"], "Troposcatter_Signal_Wing_October_2.pptx")

        # Build a real Word (.docx) + Excel (.xlsx) and upload publicly
        docx_buf = io.BytesIO()
        d_obj = DocxDocument()
        d_obj.add_paragraph("Course Handbook for Officers on Satellite Terminal Alignment")
        d_obj.save(docx_buf)
        docx_data_url = "data:application/vnd.openxmlformats-officedocument.wordprocessingml.document;base64," + base64.b64encode(docx_buf.getvalue()).decode("ascii")

        up3 = self.client.post(
            "/api/v1/docs",
            data=json.dumps({
                "fileDataUrl": docx_data_url,
                "originalFileName": "handbook.docx",
                "title": "SATCOM Officer Handbook",
                "docType": "Handbook / Manual",
                "visibility": "public",
                "captureDate": "2025-11-12",
                "tags": ["Course Handbook"],
            }),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {mgr_tok}",
        )
        self.assertEqual(up3.status_code, 201)
        doc3 = up3.json()["document"]
        self.assertEqual(doc3["captureMonth"], "November")
        self.assertEqual(doc3["fileName"], "Course_Handbook_November.docx")

        xlsx_buf = io.BytesIO()
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Schedule"
        ws.append(["Serial", "Topic", "Instructor"])
        ws.append(["1", "Microwave Link Planning", "Col Alpha Bravo"])
        wb.save(xlsx_buf)
        xlsx_data_url = "data:application/vnd.openxmlformats-officedocument.spreadsheetml.sheet;base64," + base64.b64encode(xlsx_buf.getvalue()).decode("ascii")

        up4 = self.client.post(
            "/api/v1/docs",
            data=json.dumps({
                "fileDataUrl": xlsx_data_url,
                "originalFileName": "schedule.xlsx",
                "title": "Training Roster Sheet",
                "docType": "Spreadsheet / Roster",
                "visibility": "public",
                "captureMonth": "December",
                "year": 2025,
                "tags": ["Training Schedule"],
            }),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {mgr_tok}",
        )
        self.assertEqual(up4.status_code, 201)

        # 2. Public vs Staff-Only visibility enforcement (using fresh unauthenticated anon_client)
        anon_client = Client()
        pub_list = anon_client.get("/api/v1/docs")
        self.assertEqual(pub_list.status_code, 200)
        pub_ids = {d["id"] for d in pub_list.json()["documents"]}
        self.assertIn(doc1["id"], pub_ids)
        self.assertNotIn(doc2["id"], pub_ids)

        pub_boot = anon_client.get("/api/v1/bootstrap").json()
        self.assertNotIn(doc2["id"], {d["id"] for d in pub_boot["documents"]})

        # Unauthenticated direct fetch & file download of Staff-Only doc -> 401
        self.assertEqual(anon_client.get(f"/api/v1/docs/{doc2['id']}").status_code, 401)
        self.assertEqual(anon_client.get(doc2["fileUrl"]).status_code, 401)

        # Authenticated Staff CAN see Staff-Only doc & deep search hits
        staff_list = self.client.get("/api/v1/docs", HTTP_AUTHORIZATION=f"Bearer {mgr_tok}")
        self.assertEqual(staff_list.status_code, 200)
        self.assertIn(doc2["id"], {d["id"] for d in staff_list.json()["documents"]})
        self.assertEqual(
            self.client.get(doc2["fileUrl"], HTTP_AUTHORIZATION=f"Bearer {mgr_tok}").status_code,
            200,
        )

        # 3. Deep keyword search inside Slide 2 of PPTX
        deep_q = anon_client.get("/api/v1/docs?q=Calibration")
        self.assertEqual(deep_q.status_code, 200)
        hits = deep_q.json()["documents"]
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["id"], doc1["id"])
        self.assertEqual(hits[0]["bestLocationLabel"], "Slide 2")
        self.assertIn("Calibration", hits[0]["snippet"])

        # Deep search inside Excel sheet
        xl_q = anon_client.get("/api/v1/docs?q=Microwave")
        self.assertEqual(xl_q.status_code, 200)
        self.assertEqual(len(xl_q.json()["documents"]), 1)

        # 4. Admin Ollama Model Configuration & Semantic Search
        with patch("archive.views.docs.list_installed_ollama_models", return_value=[
            {"name": "gemma2:2b", "sizeLabel": "1.6 GB", "isEmbedding": False},
            {"name": "qwen2:1.5b", "sizeLabel": "0.9 GB", "isEmbedding": False},
            {"name": "nomic-embed-text:latest", "sizeLabel": "274 MB", "isEmbedding": True},
        ]):
            # Non-admin blocked from changing model
            self.assertEqual(
                self.client.patch(
                    "/api/v1/ai/capabilities/text_metadata",
                    data=json.dumps({"modelAdapter": "qwen2:1.5b"}),
                    content_type="application/json",
                    HTTP_AUTHORIZATION=f"Bearer {mgr_tok}",
                ).status_code,
                403,
            )
            upd_text_m = self.client.patch(
                "/api/v1/ai/capabilities/text_metadata",
                data=json.dumps({"modelAdapter": "qwen2:1.5b"}),
                content_type="application/json",
                HTTP_AUTHORIZATION=f"Bearer {admin_tok}",
            )
            self.assertEqual(upd_text_m.status_code, 200)
            self.assertEqual(upd_text_m.json()["capability"]["modelAdapter"], "qwen2:1.5b")

            upd_sem_m = self.client.patch(
                "/api/v1/ai/capabilities/semantic_search",
                data=json.dumps({"enabled": True, "modelAdapter": "nomic-embed-text:latest"}),
                content_type="application/json",
                HTTP_AUTHORIZATION=f"Bearer {admin_tok}",
            )
            self.assertEqual(upd_sem_m.status_code, 200)
            self.assertTrue(upd_sem_m.json()["capability"]["enabled"])
            self.assertEqual(upd_sem_m.json()["capability"]["modelAdapter"], "nomic-embed-text:latest")

            models_api = self.client.get("/api/v1/ai/ollama-models", HTTP_AUTHORIZATION=f"Bearer {admin_tok}")
            self.assertEqual(models_api.status_code, 200)
            self.assertEqual(len(models_api.json()["models"]), 3)

        # 5. PATCH renames file on disk when tag/month changes; DELETE cleans up disk & chunks
        patched = self.client.patch(
            f"/api/v1/docs/{doc1['id']}",
            data=json.dumps({"tags": ["RadarDoctrine"], "captureMonth": "January"}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {mgr_tok}",
        )
        self.assertEqual(patched.status_code, 200)
        new_fn = patched.json()["document"]["fileName"]
        self.assertEqual(new_fn, "RadarDoctrine_January.pptx")
        self.assertTrue((Path(self._tmp_docs.name) / new_fn).is_file())
        self.assertFalse((Path(self._tmp_docs.name) / "Troposcatter_Signal_Wing_October.pptx").exists())

        deleted = self.client.delete(
            f"/api/v1/docs/{doc1['id']}",
            HTTP_AUTHORIZATION=f"Bearer {mgr_tok}",
        )
        self.assertEqual(deleted.status_code, 200)
        self.assertEqual(KnowledgeChunk.objects.filter(doc_id=doc1["id"]).count(), 0)
        self.assertFalse((Path(self._tmp_docs.name) / new_fn).exists())

    def test_multipart_doc_upload_analyze_fts5_and_fk_cascade(self) -> None:
        """Verifies streaming multipart PDF/MD document analyze + upload + FTS5 + CASCADE FK deletion."""
        mgr_tok = self._login("manager", "manager123").json()["sessionToken"]
        md_bytes = b"# Tactical Radio Doctrine\n\nFHSS frequency hopping synchronization calibration guide."
        f_analyze = SimpleUploadedFile("doctrine.md", md_bytes, content_type="text/markdown")
        ana = self.client.post(
            "/api/v1/docs/analyze",
            data={"file": f_analyze, "filename": "doctrine.md"},
            HTTP_AUTHORIZATION=f"Bearer {mgr_tok}",
        )
        self.assertEqual(ana.status_code, 200)
        self.assertGreaterEqual(ana.json()["chunkCount"], 1)

        f_upload = SimpleUploadedFile("doctrine.md", md_bytes, content_type="text/markdown")
        up = self.client.post(
            "/api/v1/docs?compact=1",
            data={
                "file": f_upload,
                "title": "Tactical Radio Doctrine",
                "docType": "SOP / Standing Order",
                "visibility": "public",
                "captureMonth": "March",
                "year": "2026",
                "tags": "Doctrine",
            },
            HTTP_AUTHORIZATION=f"Bearer {mgr_tok}",
        )
        self.assertEqual(up.status_code, 201)
        doc_data = up.json()["document"]
        self.assertEqual(doc_data["fileName"], "Doctrine_March.md")
        self.assertEqual(doc_data["indexingStatus"], "ready")
        self.assertNotIn("bootstrap", up.json())

        # FTS5 active & finds chunk
        res = self.client.get("/api/v1/docs?q=synchronization").json()
        self.assertTrue(res["ftsActive"])
        self.assertEqual(res["count"], 1)

        # 2. Multipart doc analyze & upload extracts author and course into document tags
        md_author_bytes = b"# Signals Course Precis\nAuthor: Lt Col A K Harbor\n\nSIGS (RC) 73 Course Tactical Switching Notes."
        f_ac_ana = SimpleUploadedFile("rc73_precis.md", md_author_bytes, content_type="text/markdown")
        ana_ac = self.client.post(
            "/api/v1/docs/analyze",
            data={"file": f_ac_ana, "filename": "rc73_precis.md"},
            HTTP_AUTHORIZATION=f"Bearer {mgr_tok}",
        )
        self.assertEqual(ana_ac.status_code, 200)
        ac_fields = ana_ac.json()["fields"]
        self.assertEqual(ac_fields["author"], "Lt Col A K Harbor")
        self.assertIn("Lt Col A K Harbor", ac_fields["tags"])
        self.assertTrue(any("RC" in t for t in ac_fields["tags"]))

        f_ac_up = SimpleUploadedFile("rc73_precis.md", md_author_bytes, content_type="text/markdown")
        up_ac = self.client.post(
            "/api/v1/docs?compact=1",
            data={
                "file": f_ac_up,
                "title": "Signals Course Precis",
                "docType": "Course Syllabus / Precis",
                "visibility": "public",
                "author": "Lt Col A K Harbor",
                "courseName": "RC 73",
                "captureMonth": "April",
                "year": "2026",
                "tags": "Signals",
            },
            HTTP_AUTHORIZATION=f"Bearer {mgr_tok}",
        )
        self.assertEqual(up_ac.status_code, 201)
        ac_doc = up_ac.json()["document"]
        self.assertIn("Lt Col A K Harbor", ac_doc["tags"])
        self.assertIn("RC 73", ac_doc["tags"])

        # Direct ORM delete cascades KnowledgeChunk automatically via ForeignKey
        KnowledgeDocument.objects.filter(doc_id=doc_data["id"]).delete()
        self.assertEqual(KnowledgeChunk.objects.filter(doc_id=doc_data["id"]).count(), 0)

    def test_full_width_reader_and_collapsible_toolbars_present(self) -> None:
        html = self.client.get("/").content.decode("utf-8")
        css = (Path(__file__).resolve().parent.parent / "static" / "archive" / "portal.css").read_text(encoding="utf-8")
        self.assertIn('class="doc-reader-shell"', html)
        self.assertIn('id="doc-reader-toolbar"', html)
        self.assertIn('id="doc-reader-toolbar-btn"', html)
        self.assertIn('id="docs-toolbar-collapse"', html)
        self.assertIn('id="docs-toolbar-toggle-btn"', html)
        self.assertIn('id="rail-collapse-btn"', html)
        self.assertIn('id="doc-edit-rescan-btn"', html)
        self.assertIn('width: 100vw;', css)

        # Public Knowledge Archive renders topic-wise & tag-wise blog filters without inline upload UI
        docs_start = html.index('<section id="view-docs"')
        docs_end = html.index("</section>", docs_start)
        view_docs_html = html[docs_start:docs_end]
        self.assertIn('id="docs-topic-pills"', view_docs_html)
        self.assertIn('id="docs-tag-pills"', view_docs_html)
        self.assertIn('class="docs-layout"', view_docs_html)
        self.assertIn('docs-sidebar-panel', view_docs_html)
        self.assertIn('class="docs-blog-grid"', view_docs_html)
        self.assertNotIn('id="doc-upload-form"', view_docs_html)
        self.assertNotIn('toggleDocUploadCard', view_docs_html)

        # Document upload workflows live cleanly inside Staff Upload view
        up_start = html.index('<section id="view-upload"')
        up_end = html.index("</section>", up_start)
        view_up_html = html[up_start:up_end]
        self.assertIn('id="up-btn-doc"', view_up_html)
        self.assertIn('id="up-btn-doc-bulk"', view_up_html)
        self.assertIn('id="doc-upload-form"', view_up_html)
        self.assertIn('id="docs-bulk-card"', view_up_html)

    def test_saved_doc_rescan_reindexes_chunks_and_updates_metadata(self) -> None:
        mgr_tok = self._login("manager", "manager123").json()["sessionToken"]
        f_up = SimpleUploadedFile(
            "handbook_note.md",
            b"# Signal Wing Handbook\n\nMicrowave Antenna Alignment SOP February 2026.",
            content_type="text/markdown",
        )
        up = self.client.post(
            "/api/v1/docs",
            data={"file": f_up, "title": "Initial Title", "tags": "Handbook", "captureMonth": "January", "year": "2024"},
            HTTP_AUTHORIZATION=f"Bearer {mgr_tok}",
        )
        self.assertEqual(up.status_code, 201)
        doc_id = up.json()["document"]["id"]

        # Unauthenticated blocked
        self.assertEqual(Client().post(f"/api/v1/docs/{doc_id}/rescan").status_code, 401)

        rescan = self.client.post(
            f"/api/v1/docs/{doc_id}/rescan",
            data=json.dumps({"apply": True}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {mgr_tok}",
        )
        self.assertEqual(rescan.status_code, 200)
        body = rescan.json()
        self.assertTrue(body["applied"])
        self.assertGreaterEqual(body["indexedChunks"], 1)
        self.assertIn("chunks", body)
        self.assertEqual(body["document"]["wing"], "Signal Wing")
