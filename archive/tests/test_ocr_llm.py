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


class OcrAndLlmExtractionTests(BaseArchiveTestCase):
    def test_offline_zero_internet_dependencies_and_ocr_analyze(self) -> None:
        """Verifies no external internet CDNs remain and offline OCR + local LLM analyze endpoint fills form fields."""
        import base64
        import io
        from pathlib import Path
        from PIL import Image, ImageDraw, ImageFont

        root = Path(__file__).resolve().parent.parent.parent
        portal_html = (root / "archive" / "templates" / "archive" / "portal.html").read_text(encoding="utf-8")
        rendered_home = self.client.get("/").content.decode("utf-8")
        index_html = (root / "index.html").read_text(encoding="utf-8")
        manage_py = (root / "manage.py").read_text(encoding="utf-8")
        pkg_json = (root / "package.json").read_text(encoding="utf-8")

        self.assertNotIn("@google/genai", pkg_json)
        all_js = "\n".join(
            p.read_text(encoding="utf-8")
            for p in (root / "archive" / "static" / "archive" / "js").glob("*.js")
        )
        all_css = (root / "archive" / "static" / "archive" / "portal.css").read_text(encoding="utf-8")

        for content in (portal_html, rendered_home, index_html, manage_py, pkg_json, all_js, all_css):
            self.assertNotIn("fonts.googleapis.com", content)
            self.assertNotIn("fonts.gstatic.com", content)
            self.assertNotIn("cdn.tailwindcss.com", content)
            self.assertNotIn("pypi.org", content)
        self.assertIn("/src/assets/fonts/local-fonts.css", portal_html)
        self.assertTrue((root / "src" / "assets" / "fonts" / "local-fonts.css").is_file())

        # Verify upload form puts Photo Upload Options -> full-width photo -> OCR below -> row/column named roll
        self.assertLess(
            rendered_home.index('id="up-file"'),
            rendered_home.index('id="up-preview-wrap"'),
        )
        self.assertLess(
            rendered_home.index('id="up-preview-wrap"'),
            rendered_home.index('id="up-ocr-preview"'),
        )
        self.assertLess(
            rendered_home.index('id="up-ocr-preview"'),
            rendered_home.index('id="up-named-roll-container"'),
        )
        self.assertIn('id="roll-mode-row"', rendered_home)
        self.assertIn('id="roll-mode-col"', rendered_home)

        # Verify offline OCR extraction & local LLM/fallback form auto-fill endpoint
        img = Image.new("RGB", (1400, 520), "white")
        draw = ImageDraw.Draw(img)
        font = ImageFont.load_default(size=24)
        draw.text(
            (36, 40),
            "MCTE MHOW\nDE-48 BATCH PORTRAIT\n14 NOV 1984\nSIGNAL WING\n"
            "Sitting: Brig. R. K. Maple (Comdt), Col. S. P. Quartz\n"
            "Standing Row 1: Lt. A. K. Sage, Lt. M. G. Harbor\n"
            "Standing Row 2: Capt. N. T. Thorn, Lt. V. D. Lark",
            fill="black",
            font=font,
        )
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        data_url = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")

        mgr_tok = self._login("manager", "manager123").json()["sessionToken"]
        resp = self.client.post(
            "/api/v1/photos/analyze",
            data=json.dumps({"imageUrl": data_url, "filename": "de48_signal_wing.png"}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {mgr_tok}",
        )
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertIn("fields", body)
        self.assertIn("ocrText", body)
        self.assertTrue(body["ocrText"].strip())
        self.assertIn("RapidOCR", body["ocrEngine"])
        self.assertTrue(body["fields"]["title"])
        self.assertEqual(body["fields"]["wing"], "Signal Wing")
        self.assertIn("Maple", body["fields"]["sittingRow"])
        self.assertIn("Sage", body["fields"]["standingRow1"])
        self.assertIn("Lark", body["fields"]["standingRow2"])
        roll_cells = body["fields"]["namedRoll"]
        self.assertTrue(len(roll_cells["sitting"]) >= 1)
        # First sitting officer has explicit "(Comdt)" -> Staff; second has no appointment -> Student by default
        self.assertEqual(roll_cells["sitting"][0]["role"], "Staff")
        if len(roll_cells["sitting"]) > 1:
            self.assertEqual(roll_cells["sitting"][1]["role"], "Student")
        self.assertEqual(roll_cells["standing1"][0]["role"], "Student")
        core_js = (root / "archive" / "static" / "archive" / "js" / "core.js").read_text(encoding="utf-8")
        photos_js = (root / "archive" / "static" / "archive" / "js" / "photos.js").read_text(encoding="utf-8")
        self.assertIn("+ Other (Add New)...", core_js)
        self.assertIn("buildGroupOptionsHtml('person_role'", photos_js)
        self.assertIn('id="view-schema"', rendered_home)


    def test_mcte_course_plaque_ocr_parenthetical_appointments_and_cross_role_search(self) -> None:
        """
        Verifies parsing MCTE course plaques with SIGS (RC) 73 COURSE, FCC&EW faculty,
        date range, parenthetical Staff appointments like 'Col Alpha Bravo (OC, Sr Wg)',
        and un-colonized consecutive Standing rows — plus same-person cross-role filtering.
        """
        from pathlib import Path
        from ..ocr_llm import _clean_mcte_ocr_text, _deterministic_fallback, _normalize_fields

        raw_plaque_ocr = (
            "ttLITARY COLLEGE OF TELECom[UNIcATIoN ENGINEERING, MHOW (MP.\n"
            "SIGS (RC) 73 COURSE (13 TO 26 FEB 2026\n"
            "FACULTY OF COMBAT\n"
            "COMMUNICATION\n"
            "WARFARE?\n"
            "of\n"
            "Lt Col Charlie Delta Echo, Lt Col Foxtrot Golf, Col Alpha Bravo (OC, Sr Wg), Col Hotel Juliet (Offg Cdr, FCC&EW),\n"
            "Lt Col Kilo Golf Lima, Lt Col Mike Oscar, Lt Col Papa Quebec.\n"
            "Standing Lt Col Romeo Golf, Lt Col Sierra Tango, Lt Col Uniform Victor, Lt Col Whiskey Yankee, Lt Col Delta Tango Zulu,\n"
            "LtCol Golf Amber Birch\n"
            "Standing Col Cedar Quebec, Lt Col Dune Tango, Lt Col Ember Zulu, Lt Col Fern Golf Grove."
        )
        plaque_ocr = _clean_mcte_ocr_text(raw_plaque_ocr)
        self.assertIn("MILITARY COLLEGE OF TELECOMMUNICATION ENGINEERING, MHOW (MP)", plaque_ocr)
        self.assertIn("FACULTY OF COMBAT COMMUNICATION & ELECTRONIC WARFARE (FCC&EW)", plaque_ocr)
        self.assertIn("Sitting:", plaque_ocr)
        arch_dir = Path(__file__).resolve().parent.parent
        self.assertIn("correctedOcrText", open(arch_dir / "ocr_llm.py", encoding="utf-8").read())

        rendered_home = self.client.get("/").content.decode("utf-8")
        photos_js = (arch_dir / "static" / "archive" / "js" / "photos.js").read_text(encoding="utf-8")
        self.assertIn("applyRoleToRow(", photos_js)
        self.assertIn("applySelectToRow(", photos_js)
        for removed_id in ('id="up-cabinet"', 'id="up-photographer"', 'id="up-format"', 'id="edit-cabinet"', 'id="edit-photographer"'):
            self.assertNotIn(removed_id, rendered_home)
        self.assertIn('id="up-course-name"', rendered_home)
        self.assertIn('id="up-batch"', rendered_home)
        self.assertIn('id="up-month"', rendered_home)
        self.assertIn('id="up-date" type="date"', rendered_home)

        fb = _deterministic_fallback(
            plaque_ocr,
            "sigs_rc_73.jpg",
            {},
            ["Course Portrait", "Ceremonial Parade"],
        )
        norm = _normalize_fields({}, fb, ["Course Portrait", "Ceremonial Parade"])

        self.assertEqual(norm["courseName"], "SIGS (RC)")
        self.assertEqual(norm["batchNumber"], "73")
        self.assertEqual(norm["courseDesignation"], "SIGS (RC) 73 COURSE")
        self.assertEqual(norm["captureDate"], "2026-02-13")
        self.assertEqual(norm["captureMonth"], "February")
        self.assertEqual(norm["year"], 2026)
        self.assertIn("FCC&EW", norm["wing"])

        from ..ocr_llm import _split_course_and_batch
        self.assertEqual(_split_course_and_batch("RC 75 COURSE"), ("RC", "75"))
        self.assertEqual(_split_course_and_batch("RC 75"), ("RC", "75"))

        roll = norm["namedRoll"]
        self.assertEqual(len(roll["sitting"]), 7)
        self.assertEqual(len(roll["standing1"]), 6)
        self.assertEqual(len(roll["standing2"]), 4)

        alpha_cell = next(c for c in roll["sitting"] if "Alpha Bravo" in c["name"])
        self.assertEqual(alpha_cell["name"], "Col Alpha Bravo")
        self.assertEqual(alpha_cell["role"], "Staff")
        self.assertEqual(alpha_cell["appointment"], "OC, Sr Wg")

        # Sitting officer WITHOUT any given appointment MUST default to Student
        echo_cell = next(c for c in roll["sitting"] if "Charlie Delta Echo" in c["name"])
        self.assertEqual(echo_cell["role"], "Student")
        self.assertEqual(echo_cell["appointment"], "")

        kilo_cell = next(c for c in roll["sitting"] if "Hotel Juliet" in c["name"])
        self.assertEqual(kilo_cell["name"], "Col Hotel Juliet")
        self.assertEqual(kilo_cell["appointment"], "Offg Cdr, FCC&EW")

        # Standing Lt Cols/Cols in RC course remain Student trainees (not forced to Staff)
        self.assertEqual(roll["standing1"][0]["role"], "Student")
        self.assertEqual(roll["standing1"][-1]["name"], "Lt Col Golf Amber Birch")
        self.assertEqual(roll["standing2"][0]["name"], "Col Cedar Quebec")
        self.assertEqual(roll["standing2"][0]["role"], "Student")

        # Cross-photo role intersection: Col Alpha Bravo appears as Staff (Instructor) in 2 photos and Student in 1 photo
        mgr_tok = self._login("manager", "manager123").json()["sessionToken"]
        for acc, year, course, roll_payload in (
            (
                "MCTE-2026-RC73",
                2026,
                "SIGS (RC) 73 COURSE",
                {
                    "sitting": [{"name": "Col Alpha Bravo", "role": "Staff", "appointment": "OC, Sr Wg", "faculty": "FCC&EW"}],
                    "standing1": [{"name": "Lt Col Romeo Golf", "role": "Student"}],
                    "standing2": [],
                },
            ),
            (
                "MCTE-2025-RC71",
                2025,
                "SIGS (RC) 71 COURSE",
                {
                    "sitting": [{"name": "Col Alpha Bravo", "role": "Staff", "appointment": "Instructor", "faculty": "FCC&EW"}],
                    "standing1": [{"name": "Maj. V. Nimbus", "role": "Student"}],
                    "standing2": [],
                },
            ),
            (
                "MCTE-2012-YO42",
                2012,
                "YO-42 COURSE",
                {
                    "sitting": [{"name": "Brig. K. Opal", "role": "Staff", "appointment": "Commandant"}],
                    "standing1": [{"name": "Col Alpha Bravo", "role": "Student", "appointment": "Officer Trainee"}],
                    "standing2": [],
                },
            ),
        ):
            r = self.client.post(
                "/api/v1/photos",
                data=json.dumps(
                    {
                        "accessionId": acc,
                        "title": f"{course} Group",
                        "category": "Course Portrait",
                        "wing": "Faculty of Combat Communication & Electronic Warfare (FCC&EW)",
                        "courseDesignation": course,
                        "year": year,
                        "namedRoll": roll_payload,
                    }
                ),
                content_type="application/json",
                HTTP_AUTHORIZATION=f"Bearer {mgr_tok}",
            )
            self.assertEqual(r.status_code, 201)

        # Querying Alpha overall -> 3 photos
        all_p = self.client.get("/api/v1/photos?person=Col Alpha Bravo").json()
        self.assertEqual(all_p["total"], 3)

        # Querying Alpha as Staff -> ONLY the 2 Instructor/OC photos (ignores Brig. K. Opal sitting in MCTE-2012-YO42!)
        staff_p = self.client.get("/api/v1/photos?person=Alpha&role=Staff").json()
        self.assertEqual(staff_p["total"], 2)
        self.assertEqual(
            {p["accessionId"] for p in staff_p["photos"]},
            {"MCTE-2026-RC73", "MCTE-2025-RC71"},
        )

        # Querying Alpha as Student -> ONLY the 1 Student photo (ignores Students in standing1 of 2026/2025 photos!)
        stud_p = self.client.get("/api/v1/photos?person=Alpha&role=Student").json()
        self.assertEqual(stud_p["total"], 1)
        self.assertEqual(stud_p["photos"][0]["accessionId"], "MCTE-2012-YO42")


    def test_rank_boundary_name_splitting_and_prompt_leak_guard(self) -> None:
        """
        Verifies individual name extraction splits whenever the next Rank begins
        even when OCR omits commas, keeps compound ranks & parenthetical appointments intact,
        and strips LLM schema placeholder leaks cleanly.
        """
        from ..ocr_llm import (
            _build_llm_prompt,
            _normalize_fields,
            _split_ocr_names,
            _to_role_cells,
        )

        # Comma-less plaque row with compound ranks and parenthetical appointments
        row_text = (
            "Col Alpha Bravo (OC, Sr Wg) Lt Col R K Harbor (DS) "
            "Maj A S Iris Capt M S Jasper Nb Sub Kestrel"
        )
        split_names = _split_ocr_names(row_text)
        self.assertEqual(
            split_names,
            [
                "Col Alpha Bravo (OC, Sr Wg)",
                "Lt Col R K Harbor (DS)",
                "Maj A S Iris",
                "Capt M S Jasper",
                "Nb Sub Kestrel",
            ],
        )

        # LLM dict item accidentally combining two ranked names gets split automatically
        cells = _to_role_cells(
            [{"name": "Maj Gen K K Lark Lt Col P S Maple", "role": "Staff"}],
            default_role="Staff",
        )
        self.assertEqual([c["name"] for c in cells], ["Maj Gen K K Lark", "Lt Col P S Maple"])

        # Prompt has clear Rank-Boundary rule and zero schema prose placeholders
        prompt = _build_llm_prompt("Sitting: Maj A Harbor Capt B Maple", "test.jpg", {}, ["Course Portrait"], [])
        self.assertIn("ENDS immediately BEFORE the next Rank word starts", prompt)
        self.assertNotIn("string like MCTE-YYYY-NNN", prompt)

        # Guard rejects LLM prompt template echo strings in normalized output
        fb = {
            "accessionId": "MCTE-2026-RC75",
            "title": "SIGS (RC)-75 — FCC&EW",
            "category": "Course Portrait",
            "wing": "Signal Wing",
            "year": 2026,
            "caption": "Course portrait caption",
            "tags": "Course Portrait",
            "sittingRow": split_names,
            "standingRow1": [],
            "standingRow2": [],
        }
        norm = _normalize_fields(
            {
                "accessionId": "string like MCTE-YYYY-NNN derived from year/code if found",
                "title": "concise archival title",
                "caption": "concise archival description",
                "courseName": "DE-48",
                "batchNumber": "48",
                "tags": ["DE-48 Batch", "FCC&EW"],
            },
            {**fb, "courseName": "JOINT COMMUNICATION PROCEDURE", "batchNumber": "06", "courseDesignation": ""},
            ["Course Portrait"],
            source_text="JOINT COMMUNICATION PROCEDURE-06 COURSE (13 TO 26 NOV 2026) FCC&EW",
        )
        self.assertEqual(norm["accessionId"], "MCTE-2026-RC75")
        self.assertEqual(norm["caption"], "Course portrait caption")
        self.assertEqual(norm["courseName"], "JOINT COMMUNICATION PROCEDURE")
        self.assertEqual(norm["batchNumber"], "06")
        self.assertNotIn("DE-48 Batch", norm["tags"])
        self.assertEqual(len(norm["namedRoll"]["sitting"]), 5)

    def test_llm_rank_name_student_default_and_event_photo_options(self) -> None:
        """
        Verifies:
        - Local LLM structured rank+name extraction defaults unappointed members to Student even in sittingRow
        - Only explicitly appointed personnel become Staff
        - Event Photograph form renders Course, Event Name, Date, Location, Event Type (Exercise/Social), and +Add Tag options
        - Saving an Event Photograph persists Course, Event Name, Date, Location, Event Type, and custom tags
        """
        from ..ocr_llm import _build_llm_prompt, _normalize_fields

        prompt = _build_llm_prompt("Sitting: Lt Col A B Maple (CI) Maj C D Lark", "course.jpg", {}, ["Course Portrait"], [])
        self.assertIn("ALL names WITHOUT any explicitly written appointment MUST", prompt)

        norm = _normalize_fields(
            {
                "category": "Course Portrait",
                "sittingRow": [
                    {"rank": "Lt Col", "name": "A B Maple", "appointment": "CI", "role": "Staff"},
                    {"rank": "Maj", "name": "C D Lark", "appointment": "", "role": "Staff"},
                ],
                "standingRow1": [
                    {"rank": "Capt", "name": "Capt E F Nimbus", "appointment": "", "role": ""},
                ],
            },
            {
                "accessionId": "MCTE-2026-EVT1",
                "title": "Course",
                "category": "Course Portrait",
                "wing": "Signal Wing",
                "year": 2026,
                "caption": "Caption",
                "tags": "",
                "sittingRow": [],
                "standingRow1": [],
                "standingRow2": [],
            },
            ["Course Portrait"],
        )
        sit = norm["namedRoll"]["sitting"]
        self.assertEqual(sit[0]["name"], "Lt Col A B Maple")
        self.assertEqual(sit[0]["role"], "Staff")
        self.assertEqual(sit[0]["appointment"], "CI")
        # Even though LLM sent role='Staff', missing appointment -> overridden to Student!
        self.assertEqual(sit[1]["name"], "Maj C D Lark")
        self.assertEqual(sit[1]["role"], "Student")
        self.assertEqual(sit[1]["appointment"], "")
        self.assertEqual(norm["namedRoll"]["standing1"][0]["role"], "Student")

        html = self.client.get("/").content.decode("utf-8")
        for el_id in ('id="up-title-label"', 'id="up-course-label"', 'id="up-add-tag-input"', 'id="up-add-tag-btn"', 'id="up-named-roll-panel"', 'id="edit-named-roll-panel"'):
            self.assertIn(el_id, html)
        self.assertNotIn('id="up-event-type"', html)
        self.assertNotIn('id="up-location"', html)
        self.assertNotIn('id="edit-event-type"', html)
        self.assertNotIn('id="edit-location"', html)

        mgr_tok = self._login("manager", "manager123").json()["sessionToken"]
        evt_resp = self.client.post(
            "/api/v1/photos",
            data=json.dumps({
                "title": "Field Exercise Vajra",
                "category": "Ceremonial Parade",
                "wing": "",
                "courseName": "RC 75",
                "year": 2026,
                "captureMonth": "March",
                "location": "",
                "caption": "",
                "tags": "RC 75, Signal Drill",
                "customMetadata": {},
            }),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {mgr_tok}",
        )
        self.assertEqual(evt_resp.status_code, 201)
        saved_p = evt_resp.json()["photo"]
        self.assertEqual(saved_p["title"], "Field Exercise Vajra")
        self.assertEqual(saved_p["courseName"], "RC 75")
        self.assertEqual(saved_p["captureMonth"], "March")
        self.assertEqual(saved_p["year"], 2026)
        self.assertEqual(saved_p["category"], "Ceremonial Parade")
        self.assertEqual(saved_p["wing"], "")
        self.assertEqual(saved_p["location"], "")
        self.assertEqual(saved_p["caption"], "")
        self.assertEqual(saved_p["customMetadata"], {})
        self.assertEqual(saved_p["tags"], ["RC 75", "Signal Drill"])

