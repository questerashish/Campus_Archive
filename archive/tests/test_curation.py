"""WordPress-style curation: status workflow, bulk actions, tag merge, categories, settings."""

from __future__ import annotations

import base64
import json

from django.test import Client

from ..models import ArchiveSettings, ControlledTag, KnowledgeDocument, MediaResource, PhotoCategory
from .base import BaseArchiveTestCase

# 1x1 transparent PNG
PNG_DATA_URL = "data:image/png;base64," + base64.b64encode(
    bytes.fromhex(
        "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
        "1f15c4890000000d49444154789c6360000002000154a24f5d0000000049454e44ae426082"
    )
).decode("ascii")
TXT_DATA_URL = "data:text/plain;base64," + base64.b64encode(b"Signal wing handbook text").decode("ascii")


class CurationTests(BaseArchiveTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.mgr = self._login("manager", "manager123").json()["sessionToken"]
        self.admin = self._login("admin", "admin123").json()["sessionToken"]

    # -- helpers ---------------------------------------------------------
    def _req(self, method: str, url: str, body=None, tok: str = ""):
        kwargs = {"content_type": "application/json"}
        if tok:
            kwargs["HTTP_AUTHORIZATION"] = f"Bearer {tok}"
        fn = getattr(self.client, method)
        if body is None:
            return fn(url, **({"HTTP_AUTHORIZATION": kwargs["HTTP_AUTHORIZATION"]} if tok else {}))
        return fn(url, data=json.dumps(body), **kwargs)

    def _photo(self, acc: str, **extra):
        body = {
            "accessionId": acc,
            "title": f"Photo {acc}",
            "category": "Course Portrait",
            "imageUrl": PNG_DATA_URL,
            "tags": ["RC 75"],
            **extra,
        }
        resp = self._req("post", "/api/v1/photos?compact=1", body, self.mgr)
        self.assertEqual(resp.status_code, 201, resp.content)
        return resp.json()["photo"]

    def _doc(self, title: str, **extra):
        body = {
            "title": title,
            "originalFileName": "note.txt",
            "fileDataUrl": TXT_DATA_URL,
            "tags": ["RC75"],
            **extra,
        }
        resp = self._req("post", "/api/v1/docs?compact=1", body, self.mgr)
        self.assertEqual(resp.status_code, 201, resp.content)
        return resp.json()["document"]

    def _bulk(self, kind, ids, action, value=None, tok=None):
        return self._req(
            "post",
            "/api/v1/bulk?compact=1",
            {"kind": kind, "ids": ids, "action": action, "value": value},
            tok or self.mgr,
        )

    # -- tests -----------------------------------------------------------
    def test_draft_items_are_hidden_from_public_visitors(self) -> None:
        pub = self._photo("CUR-PUB-01")
        draft = self._photo("CUR-DRAFT-01", status="draft")
        self.assertEqual(pub["status"], "published")
        self.assertEqual(draft["status"], "draft")
        doc = self._doc("Draft Handbook", status="draft")

        visitor = Client()
        boot = visitor.get("/api/v1/bootstrap").json()
        ids = {p["id"] for p in boot["photos"]}
        self.assertIn("CUR-PUB-01", ids)
        self.assertNotIn("CUR-DRAFT-01", ids)
        self.assertNotIn(doc["id"], {d["id"] for d in boot["documents"]})
        self.assertIn("settings", boot)

        self.assertEqual(visitor.get("/api/v1/photos/CUR-DRAFT-01").status_code, 404)
        self.assertNotIn("CUR-DRAFT-01", {p["id"] for p in visitor.get("/api/v1/photos").json()["photos"]})
        self.assertEqual(visitor.get(draft["imageUrl"]).status_code, 404)
        self.assertEqual(visitor.get(f"/api/v1/docs/{doc['id']}").status_code, 401)
        self.assertEqual(visitor.get(doc["fileUrl"]).status_code, 401)

        staff_boot = self._req("get", "/api/v1/bootstrap", tok=self.mgr).json()
        self.assertIn("CUR-DRAFT-01", {p["id"] for p in staff_boot["photos"]})
        self.assertIn("rc 75", staff_boot["tagUsage"])

    def test_bulk_tags_status_category_visibility(self) -> None:
        self._photo("CUR-B-01")
        self._photo("CUR-B-02", tags=["Convocation"])
        ids = ["CUR-B-01", "CUR-B-02"]

        r = self._bulk("photo", ids, "add_tags", "Heritage, RC 75")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(sorted(r.json()["updated"]), ids)
        self.assertEqual(MediaResource.objects.get(resource_id="CUR-B-02").tags, ["Convocation", "Heritage", "RC 75"])

        self._bulk("photo", ids, "remove_tags", ["rc 75"])
        self.assertEqual(MediaResource.objects.get(resource_id="CUR-B-01").tags, ["Heritage"])

        self._bulk("photo", ids, "set_category", "Ceremonial Parade")
        self.assertEqual(MediaResource.objects.get(resource_id="CUR-B-01").category, "Ceremonial Parade")

        self._bulk("photo", ids, "set_status", "pending")
        self.assertEqual(set(MediaResource.objects.values_list("status", flat=True)), {"pending"})
        self.assertEqual(self._bulk("photo", ids, "set_status", "trash").status_code, 400)

        doc = self._doc("Bulk Doc")
        self.assertEqual(self._bulk("photo", ids, "set_visibility", "staff_only").status_code, 400)
        self._bulk("doc", [doc["id"]], "set_visibility", "staff_only")
        self.assertEqual(KnowledgeDocument.objects.get(doc_id=doc["id"]).visibility, "staff_only")

        visitor = Client()
        self.assertEqual(visitor.post("/api/v1/bulk", data="{}", content_type="application/json").status_code, 401)

    def test_trash_restore_and_delete_permanently(self) -> None:
        photo = self._photo("CUR-T-01")
        r = self._bulk("photo", ["CUR-T-01"], "delete_permanently")
        self.assertEqual(r.json()["skipped"][0]["reason"], "move to Trash first")
        self.assertTrue(MediaResource.objects.filter(resource_id="CUR-T-01").exists())

        self._bulk("photo", ["CUR-T-01"], "trash")
        obj = MediaResource.objects.get(resource_id="CUR-T-01")
        self.assertEqual(obj.status, "trash")
        self.assertTrue(obj.trashed_at)

        self._bulk("photo", ["CUR-T-01"], "restore")
        obj.refresh_from_db()
        self.assertEqual((obj.status, obj.trashed_at), ("draft", ""))

        self._bulk("photo", ["CUR-T-01"], "trash")
        r = self._bulk("photo", ["CUR-T-01"], "delete_permanently")
        self.assertEqual(r.json()["updated"], ["CUR-T-01"])
        self.assertFalse(MediaResource.objects.filter(resource_id="CUR-T-01").exists())
        self.assertEqual(self.client.get(photo["imageUrl"]).status_code, 404)

    def test_tag_merge_and_rename_propagate_to_photos_people_and_docs(self) -> None:
        roll = {"sitting": [{"name": "Maj A", "role": "Staff", "personTags": ["RC-75"]}], "standing1": [], "standing2": []}
        self._photo("CUR-M-01", tags=["RC 75", "RC-75"], namedRoll=roll)
        doc = self._doc("Merge Doc")  # tagged RC75
        for label in ("RC 75", "RC-75", "RC75"):
            self._req("post", "/api/v1/tags", {"canonicalLabel": label, "groupKey": "subject"}, self.mgr)
        tags = {t.canonical_label: t.tag_id for t in ControlledTag.objects.filter(canonical_label__in=["RC 75", "RC-75", "RC75"])}

        r = self._req(
            "post",
            "/api/v1/tags/merge?compact=1",
            {"targetId": tags["RC 75"], "sourceIds": [tags["RC-75"], tags["RC75"]]},
            self.mgr,
        )
        self.assertEqual(r.status_code, 200, r.content)
        photo = MediaResource.objects.get(resource_id="CUR-M-01")
        self.assertEqual(photo.tags, ["RC 75"])
        self.assertEqual(photo.named_roll["sitting"][0]["personTags"], ["RC 75"])
        self.assertEqual(KnowledgeDocument.objects.get(doc_id=doc["id"]).tags, ["RC 75"])
        target = ControlledTag.objects.get(tag_id=tags["RC 75"])
        self.assertIn("RC-75", target.synonyms)
        self.assertFalse(ControlledTag.objects.filter(tag_id__in=[tags["RC-75"], tags["RC75"]]).exists())

        self._req("patch", f"/api/v1/tags/{tags['RC 75']}?compact=1", {"canonicalLabel": "Regular Course 75"}, self.mgr)
        self.assertEqual(MediaResource.objects.get(resource_id="CUR-M-01").tags, ["Regular Course 75"])
        self.assertEqual(KnowledgeDocument.objects.get(doc_id=doc["id"]).tags, ["Regular Course 75"])

    def test_hierarchical_categories_reject_cycles_and_multi_category_photos(self) -> None:
        r = self._req("post", "/api/v1/categories?compact=1", {"name": "RC", "parentId": "CAT-COURSES"}, self.mgr)
        self.assertEqual(r.status_code, 201, r.content)
        rc = r.json()["category"]
        self.assertEqual((rc["parentId"], rc["slug"]), ("CAT-COURSES", "rc"))

        bad = self._req("patch", "/api/v1/categories/CAT-COURSES?compact=1", {"parentId": rc["id"]}, self.mgr)
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(bad.json()["error"], "INVALID_PARENT")

        photo = self._photo("CUR-C-01", categories=["Course Portrait", "RC"])
        self.assertEqual(photo["category"], "Course Portrait")
        self.assertEqual(photo["categories"], ["Course Portrait", "RC"])
        self.assertEqual(photo["contentType"], "course_photo")

        self._req("delete", f"/api/v1/categories/CAT-COURSES?compact=1", tok=self.mgr)
        self.assertEqual(PhotoCategory.objects.get(category_id=rc["id"]).parent_id, "")

    def test_settings_admin_only_validated_and_applied(self) -> None:
        self.assertEqual(self._req("patch", "/api/v1/settings", {"itemsPerPage": 50}, self.mgr).status_code, 403)
        bad = self._req("patch", "/api/v1/settings", {"itemsPerPage": 1, "renamePattern": "{nope}"}, self.admin)
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(set(bad.json()["fields"]), {"itemsPerPage", "renamePattern"})

        ok = self._req(
            "patch",
            "/api/v1/settings?compact=1",
            {
                "itemsPerPage": 50,
                "renamePattern": "{year}_{tag1}",
                "defaultPostStatus": "draft",
                "defaultDocVisibility": "staff_only",
                "autoTagAuthorCourse": False,
                "maxUploadMb": 1,
            },
            self.admin,
        )
        self.assertEqual(ok.status_code, 200, ok.content)
        self.assertEqual(ArchiveSettings.objects.get().items_per_page, 50)

        photo = self._photo("CUR-S-01", captureDate="1999-05-01", tags=["Convocation"])
        self.assertEqual(photo["status"], "draft")
        self.assertEqual(photo["imageFilename"], "1999_Convocation.png")

        doc = self._doc("Settings Doc", author="Col Lark", tags=[])
        self.assertEqual(doc["visibility"], "staff_only")
        self.assertNotIn("Col Lark", doc["tags"])

        big = "data:image/png;base64," + "A" * (2 * 1024 * 1024)
        r = self._req("post", "/api/v1/photos", {"title": "Big", "imageUrl": big}, self.mgr)
        self.assertEqual(r.status_code, 413)

    def test_screen_options_saved_per_user_and_field_rules(self) -> None:
        r = self._req(
            "patch",
            "/api/v1/auth/me/screen-options",
            {"manage": {"columns": ["accession", "bogus"], "perPage": 3, "viewMode": "grid"}},
            self.mgr,
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["screenOptions"]["manage"], {"columns": ["accession"], "perPage": 6, "viewMode": "grid"})
        me = self._req("get", "/api/v1/auth/me", tok=self.mgr).json()["user"]
        self.assertEqual(me["screenOptions"]["manage"]["viewMode"], "grid")

        fc = self._req(
            "post",
            "/api/v1/field-configs?compact=1",
            {"label": "Event Venue", "fieldKey": "eventVenue", "appliesToTypes": ["event_photo", "bogus"]},
            self.admin,
        ).json()["fieldConfig"]
        self.assertEqual(fc["appliesToTypes"], ["event_photo"])
        patched = self._req(
            "patch", f"/api/v1/field-configs/{fc['id']}?compact=1", {"appliesToTypes": ["*"]}, self.admin
        ).json()["fieldConfig"]
        self.assertEqual(patched["appliesToTypes"], ["*"])

    def test_course_after_college_header_and_fccew_default_wing(self) -> None:
        from ..ocr_llm import FCC_EW_WING, _build_llm_prompt, _clean_mcte_ocr_text, _deterministic_fallback

        def extract(raw: str):
            return _deterministic_fallback(_clean_mcte_ocr_text(raw), "plate.jpg", {}, ["Course Portrait"])

        # Course printed on the same line, right after the college name
        same_line = extract(
            "MILITARY COLLEGE OF TELECOMMUNICATION ENGINEERING, MHOW (MP) SIGS (RC) 73 COURSE (13 TO 26 FEB 2026)\n"
            "Sitting: Col A B Maple (OC, Sr Wg)"
        )
        self.assertEqual(same_line["courseName"], "SIGS (RC)")
        self.assertEqual(same_line["batchNumber"], "73")
        self.assertEqual(same_line["captureDate"], "2026-02-13")
        # Nothing printed about the wing -> FCC&EW default
        self.assertEqual(same_line["wing"], FCC_EW_WING)

        # Course on the next line, without the word COURSE
        next_line = extract(
            "MILITARY COLLEGE OF TELECOMMUNICATION ENGINEERING MHOW\n"
            "TECHNICAL OFFICERS ORIENTATION CADRE (02 TO 20 JUN 2025)\nSitting: Maj E F Tango"
        )
        self.assertEqual(next_line["courseName"], "TECHNICAL OFFICERS ORIENTATION CADRE")

        # A printed wing still wins over the default
        self.assertEqual(extract("MCTE MHOW\nDE-48 BATCH PORTRAIT\nSIGNAL WING")["wing"], "Signal Wing")

        # Settings default wing is honoured and the prompt explains where the course is printed
        cfg = ArchiveSettings.objects.get_or_create(pk=1)[0]
        self.assertEqual(cfg.default_wing, FCC_EW_WING)
        cfg.default_wing = "Faculty of Telecom"
        cfg.save()
        self.assertEqual(extract("MCTE MHOW\nGroup photograph")["wing"], "Faculty of Telecom")
        prompt = _build_llm_prompt("x", "x.jpg", {}, ["Course Portrait"], [])
        self.assertIn("immediately AFTER the college name", prompt)
        self.assertIn("default wing `Faculty of Telecom`", prompt)

    def test_llm_context_correction_fixes_names_but_never_invents_people(self) -> None:
        from unittest import mock

        from .. import ocr_llm

        raw = (
            "MILITARY COLLEGE OF TELECOMMUNICATION ENGINEERING, MHOW (MP) SIGS (RC) 73 COURSE (13 TO 26 FEB 2026)\n"
            "Sltting: Co1 A B Mapie (OC, Sr Wg) Lt Co1 C D Larkk\n"
            "1ST RoW Lt G H Nimbu5"
        )
        cleaned = ocr_llm._clean_mcte_ocr_text(raw)

        def run(corrected_text: str):
            def fake_llm(prompt, configured_text_model="", num_predict=1200):
                if "STEP 1" in prompt:
                    return ({
                        "context": "SIGS (RC) 73 course plaque, two rows, three people.",
                        "correctedText": corrected_text,
                        "corrections": [{"from": "Co1 A B Mapie", "to": "Col A B Maple", "reason": "OCR 1/l and i/l"}],
                    }, "stub")
                return ({}, "stub")

            with mock.patch.object(ocr_llm, "_query_local_ollama", side_effect=fake_llm):
                return ocr_llm._context_correct_ocr(cleaned, "plate.jpg", {}, ["Course Portrait"], {}, "")

        header = "MILITARY COLLEGE OF TELECOMMUNICATION ENGINEERING, MHOW (MP)\nSIGS (RC) 73 COURSE (13 TO 26 FEB 2026)\n"
        good = run(header + "Sitting: Col A B Maple (OC, Sr Wg), Lt Col C D Lark\nStanding Row 1: Lt G H Nimbus")
        self.assertTrue(good["applied"], good["note"])
        self.assertIn("Col A B Maple (OC, Sr Wg)", good["text"])
        self.assertIn("Standing Row 1: Lt G H Nimbus", good["text"])
        self.assertEqual(good["corrections"][0]["to"], "Col A B Maple")

        # One invented name, rows line up -> that name goes back to the OCR spelling, the good fixes stay
        partly = run(header + "Sitting: Col Rajendra Prasadkumar (OC, Sr Wg), Lt Col C D Lark\nStanding Row 1: Lt G H Nimbus")
        self.assertTrue(partly["applied"], partly["note"])
        self.assertNotIn("Prasadkumar", partly["text"])
        self.assertIn("Mapie", partly["text"])
        self.assertIn("Lt Col C D Lark", partly["text"])
        self.assertIn("Kept the OCR spelling for 1 name", partly["note"])

        # Invented names and the rows no longer line up -> whole correction rejected
        invented = run(header + "Sitting: Col Rajendra Prasadkumar, Lt Col Venkataraman Iyer, Lt G H Nimbus")
        self.assertFalse(invented["applied"])
        self.assertIn("not supported", invented["note"])

        dropped = run(header + "Sitting: Col A B Maple (OC, Sr Wg)")
        self.assertFalse(dropped["applied"])
        self.assertIn("dropped people", dropped["note"])

    def test_llm_cannot_invent_course_or_dates_missing_from_ocr(self) -> None:
        from unittest import mock

        from .. import ocr_llm

        # OCR only read one row of names: no college, course or dates
        cleaned = ocr_llm._clean_mcte_ocr_text("StandingRow1:LtColSunnyKurnar,LtColAbhimanyuS1ngh,LtColRishabhSood")

        def fake_llm(prompt, configured_text_model="", num_predict=1200):
            return ({
                "context": "Course plaque.",
                "correctedText": "SIGS (RC) 73 COURSE (13 TO 26 FEB 2026)\n"
                                 "Standing Row 1: Lt Col Sunny Kumar, Lt Col Abhimanyu Singh, Lt Col Rishabh Sood",
                "corrections": [{"from": "S1ngh", "to": "Singh", "reason": "1 read as i"}],
            }, "stub")

        with mock.patch.object(ocr_llm, "_query_local_ollama", side_effect=fake_llm):
            res = ocr_llm._context_correct_ocr(cleaned, "plaque.png", {}, ["Course Portrait"], {}, "")
        self.assertTrue(res["applied"], res["note"])
        self.assertNotIn("SIGS", res["text"])
        self.assertIn("Lt Col Abhimanyu Singh", res["text"])
        self.assertIn("Ignored lines the OCR did not contain", res["note"])

        fb = ocr_llm._deterministic_fallback(res["text"], "plaque.png", {}, ["Course Portrait"])
        norm = ocr_llm._normalize_fields(
            {"courseName": "SIGS (RC)", "courseDesignation": "SIGS (RC) COURSE", "batchNumber": "73",
             "captureDate": "2026-02-13", "captureMonth": "February", "year": 2026},
            {**fb, "year": 1999},
            ["Course Portrait"],
            source_text=f"{cleaned}\n{res['text']}\nplaque.png",
        )
        self.assertEqual(norm["courseName"], "")
        self.assertEqual(norm["batchNumber"], "")
        self.assertEqual(norm["captureDate"], "")
        self.assertEqual(norm["captureMonth"], "")
        self.assertEqual(norm["year"], 1999)
        # Nothing about the wing printed -> an LLM-picked wing is ignored in favour of the FCC&EW default
        guessed = ocr_llm._normalize_fields(
            {"wing": "Faculty of Telecom"}, {**fb, "wing": ocr_llm.FCC_EW_WING}, ["Course Portrait"],
            tag_groups_options={"wing": ["Faculty of Telecom", ocr_llm.FCC_EW_WING]},
            source_text=f"{cleaned}\nplaque.png",
        )
        self.assertEqual(guessed["wing"], ocr_llm.FCC_EW_WING)

    def test_new_items_cannot_be_created_straight_into_trash(self) -> None:
        photo = self._photo("CUR-TRASH-NEW", status="trash")
        self.assertNotEqual(photo["status"], "trash")
        doc = self._doc("Trash Doc", status="trash")
        self.assertNotEqual(doc["status"], "trash")
        self.assertEqual(self._photo("CUR-DRAFT-NEW", status="draft")["status"], "draft")

    def test_login_is_throttled_after_repeated_failures(self) -> None:
        from ..views import auth as auth_views

        auth_views._LOGIN_FAILURES.clear()
        self.addCleanup(auth_views._LOGIN_FAILURES.clear)
        login = lambda pw: self.client.post(
            "/api/v1/auth/login", data=json.dumps({"username": "manager2", "password": pw}), content_type="application/json"
        )
        for _ in range(auth_views.LOGIN_MAX_FAILURES):
            self.assertEqual(login("wrong").status_code, 401)
        locked = login("wrong")
        self.assertEqual(locked.status_code, 429)
        self.assertGreater(int(locked["Retry-After"]), 0)
        # Even the right password is refused while locked out.
        self.assertEqual(login("manager123").status_code, 429)
        # Other accounts are unaffected; a successful sign-in resets the counter.
        self.assertEqual(self.client.post(
            "/api/v1/auth/login", data=json.dumps({"username": "admin", "password": "admin123"}), content_type="application/json"
        ).status_code, 200)
        auth_views._LOGIN_FAILURES.clear()
        self.assertEqual(login("wrong").status_code, 401)

    def test_accession_ids_never_duplicate_and_auto_increment(self) -> None:
        from ..curation import unique_accession_id

        first = self._photo("MCTE-2010-SIGS48")
        self.assertEqual(first["accessionId"], "MCTE-2010-SIGS48")
        r = self._req("post", "/api/v1/photos?compact=1", {
            "accessionId": "MCTE-2010-SIGS48", "title": "Second", "category": "Course Portrait", "imageUrl": PNG_DATA_URL,
        }, self.mgr)
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()["photo"]["accessionId"], "MCTE-2010-SIGS48-2")
        self.assertEqual(r.json()["accessionAdjusted"], {"requested": "MCTE-2010-SIGS48", "assigned": "MCTE-2010-SIGS48-2"})
        third = self._photo("mcte-2010-sigs48")  # case-insensitive clash
        self.assertEqual(third["accessionId"], "MCTE-2010-SIGS48-3")

        # Numeric serials increment the number itself.
        self._photo("MCTE-1999-0001")
        self.assertEqual(self._photo("MCTE-1999-0001")["accessionId"], "MCTE-1999-0002")
        # Blank id → serial for the year, never a clash.
        a = self._req("post", "/api/v1/photos?compact=1", {"title": "A", "year": 1999, "imageUrl": PNG_DATA_URL}, self.mgr).json()["photo"]
        self.assertEqual(a["accessionId"], "MCTE-1999-0003")
        # Ids reserved by other unsaved bulk rows are skipped too.
        self.assertEqual(unique_accession_id("MCTE-2010-SIGS48", reserved=["MCTE-2010-SIGS48-4"]), "MCTE-2010-SIGS48-5")

    def test_analyze_suggests_a_free_accession_id(self) -> None:
        from unittest.mock import patch as _patch

        self._photo("MCTE-2010-SIGS48")
        fake = {"fields": {"accessionId": "MCTE-2010-SIGS48", "title": "x"}, "ocrText": ""}
        with _patch("archive.views.photos.analyze_photo_offline", return_value=fake):
            r = self._req("post", "/api/v1/photos/analyze", {
                "imageUrl": PNG_DATA_URL, "filename": "p.png", "reservedAccessionIds": ["MCTE-2010-SIGS48-2"],
            }, self.mgr)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["fields"]["accessionId"], "MCTE-2010-SIGS48-3")

    def test_course_number_with_suffix_is_the_batch_number(self) -> None:
        from .. import ocr_llm

        cases = {
            "SIGS 48 COURSE (12 JUL TO 18 DEC 2010)": ("SIGS", "48"),
            "SIGS 48TH COURSE (12 JUL TO 18 DEC 2010)": ("SIGS", "48th"),
            "48TH SIGS COURSE (1 TO 5 MAY 2011)": ("SIGS", "48th"),
            "2ND TES COURSE": ("TES", "2nd"),
            "SO 12A COURSE": ("SO", "12A"),
            "TG 21 ST COURSE": ("TG", "21st"),
        }
        for text, expected in cases.items():
            desig = ocr_llm._detect_course_designation(text)
            self.assertEqual(ocr_llm._split_course_and_batch(desig), expected, text)
        # A year in the date brackets is never a batch.
        self.assertEqual(ocr_llm._detect_course_designation("Annual Course 2010"), "")
        import inspect

        self.assertIn("BATCH NUMBER RULE", inspect.getsource(ocr_llm._build_llm_prompt))
        # The LLM's answer is normalised too: a number left inside courseName becomes the batch.
        name, batch = ocr_llm._split_course_and_batch("SIGS 48th")
        self.assertEqual((name, batch), ("SIGS", "48th"))

    def _plaque_data_url(self) -> str:
        import io
        from PIL import Image, ImageDraw

        im = Image.new("RGB", (300, 400), "white")
        d = ImageDraw.Draw(im)
        d.rectangle((20, 60, 280, 260), fill=(90, 120, 80))  # "the photograph"
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()

    def test_crop_detect_apply_and_restore_original(self) -> None:
        from unittest.mock import patch as _patch
        from PIL import Image
        from ..photo_enhance import resolve_local_photo_path

        photo = self._photo("CUR-CROP-01", imageUrl=self._plaque_data_url())
        url = f"/api/v1/photos/{photo['id']}/crop?compact=1"
        # Visitors cannot crop.
        self.assertIn(Client().post(url, data=json.dumps({"detect": True}), content_type="application/json").status_code, (401, 403))

        # Auto-detect: text above (header) and below (names) → the band between them, trimmed.
        with _patch("archive.views.photo_edit._text_intervals", return_value=[(0.0, 40.0), (280.0, 400.0)]):
            sug = self._req("post", url, {"detect": True}, self.mgr).json()["suggestion"]
        self.assertEqual(sug["method"], "text-free band")
        self.assertAlmostEqual(sug["y"], 60 / 400, delta=0.02)
        self.assertAlmostEqual(sug["h"], 200 / 400, delta=0.03)

        r = self._req("post", url, {"x": sug["x"], "y": sug["y"], "w": sug["w"], "h": sug["h"]}, self.mgr)
        self.assertEqual(r.status_code, 200, r.content)
        cropped = r.json()["photo"]
        self.assertNotEqual(cropped["imageUrl"], photo["imageUrl"])
        self.assertEqual(cropped["originalImageUrl"], photo["imageUrl"])
        self.assertNotIn("originalImageUrl", cropped["customMetadata"])  # internal key never shown as a custom field
        # Saving metadata (which sends customMetadata) must not lose the kept original.
        self._req("patch", f"/api/v1/photos/{photo['id']}", {"title": "Edited", "customMetadata": {}}, self.mgr)
        self.assertEqual(MediaResource.objects.get(resource_id=photo["id"]).custom_metadata["originalImageUrl"], photo["imageUrl"])
        with Image.open(resolve_local_photo_path(cropped["imageUrl"])) as im:
            self.assertLess(im.size[1], 300)
        # The original is still on disk.
        self.assertIsNotNone(resolve_local_photo_path(photo["imageUrl"]))

        self.assertEqual(self._req("post", url, {"x": 0, "y": 0, "w": 1, "h": 1}, self.mgr).status_code, 400)
        back = self._req("post", url, {"restore": True}, self.admin)
        self.assertEqual(back.status_code, 200, back.content)
        self.assertEqual(back.json()["photo"]["imageUrl"], photo["imageUrl"])
        self.assertEqual(back.json()["photo"]["originalImageUrl"], "")

    def test_people_database_rename_and_merge_across_photos(self) -> None:
        roll1 = {"sitting": [{"name": "Col Alpha Bravo", "appointment": "OC"}, {"name": "Maj Charlie Delta"}], "standing1": [{"name": "Capt Echo Foxtrott"}], "standing2": []}
        roll2 = {"sitting": [{"name": "Col Alpha Bravo"}], "standing1": [{"name": "Capt Echo Foxtrot"}, {"name": "Capt Echo Foxtrott"}], "standing2": []}
        p1 = self._photo("CUR-PPL-01", namedRoll=roll1)
        p2 = self._photo("CUR-PPL-02", namedRoll=roll2)
        self.assertEqual(Client().get("/api/v1/people").status_code, 401)
        people = {p["name"]: p for p in self._req("get", "/api/v1/people", tok=self.mgr).json()["people"]}
        self.assertEqual(people["Col Alpha Bravo"]["photoCount"], 2)
        self.assertEqual(people["Col Alpha Bravo"]["appointments"], ["OC"])

        # Rename one person everywhere (manager may do it), changing the appointment too.
        r = self._req("post", "/api/v1/people/rename", {"names": ["col alpha  bravo"], "to": "Lt Col Alpha Bravo", "appointment": "Dy Comdt"}, self.mgr)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["changedPhotos"], 2)
        a = MediaResource.objects.get(resource_id=p1["id"]).named_roll["sitting"][0]
        self.assertEqual((a["name"], a["appointment"]), ("Lt Col Alpha Bravo", "Dy Comdt"))

        # Merge two OCR spellings; duplicates inside one row collapse to one person.
        r = self._req("post", "/api/v1/people/rename", {"names": ["Capt Echo Foxtrott", "Capt Echo Foxtrot"], "to": "Capt Echo Foxtrot"}, self.admin)
        self.assertEqual(r.json()["changedPhotos"], 2)
        row = MediaResource.objects.get(resource_id=p2["id"]).named_roll["standing1"]
        self.assertEqual([e["name"] for e in row], ["Capt Echo Foxtrot"])
        # Search finds the corrected name.
        found = self.client.get("/api/v1/photos?q=Foxtrot", HTTP_AUTHORIZATION=f"Bearer {self.mgr}").json()["photos"]
        self.assertTrue({p1["id"], p2["id"]} <= {p["id"] for p in found})
        self.assertEqual(self._req("post", "/api/v1/people/rename", {"names": ["x"], "to": " "}, self.mgr).status_code, 400)

    def test_background_ocr_queue_fills_details_one_by_one(self) -> None:
        from unittest.mock import patch as _patch
        from .. import ocr_queue

        def up(name):
            r = self._req("post", "/api/v1/photos?compact=1", {
                "title": name, "category": "Course Portrait", "imageUrl": PNG_DATA_URL, "year": 2026,
                "status": "draft", "ocrQueue": True, "ocrBatch": "B1", "originalFileName": f"{name}.jpg",
            }, self.mgr)
            self.assertEqual(r.status_code, 201, r.content)
            return r.json()["photo"]

        a, b, c = up("56"), up("57"), up("60")
        self.assertEqual(a["ocrQueue"]["status"], "queued")
        self.assertNotIn("ocrQueue", a["customMetadata"])
        summary = self._req("get", "/api/v1/photos/ocr-queue?batch=B1", tok=self.mgr).json()
        self.assertEqual((summary["counts"]["queued"], summary["pending"]), (3, 3))
        self.assertEqual(Client().get("/api/v1/photos/ocr-queue").status_code, 401)

        # Someone edits photo "57" by hand before the queue reaches it: their title must survive.
        self._req("patch", f"/api/v1/photos/{b['id']}", {"title": "Hand-typed title"}, self.mgr)

        def fake(**kw):
            if kw["filename"] == "60.jpg":
                raise RuntimeError("image unreadable")
            n = kw["filename"].split(".")[0]
            return {"fields": {
                "title": f"SIGS (YO) {n} Course", "accessionId": f"MCTE-1970-SIGSYO{n}", "courseName": "SIGS (YO)",
                "batchNumber": n, "courseDesignation": f"SIGS (YO) {n}", "captureDate": "1970-07-25", "year": 1970,
                "wing": "Faculty of Combat Communication & Electronic Warfare (FCC&EW)", "tags": "SIGS YO",
                "namedRoll": {"sitting": [{"name": f"Col Person {n}"}], "standing1": [], "standing2": []},
            }, "ocrEngine": "test", "contextCorrection": {"applied": True}}

        with _patch("archive.ocr_llm.analyze_photo_offline", side_effect=fake):
            self.assertEqual(ocr_queue.process_queue_until_empty(), 3)

        pa = MediaResource.objects.get(resource_id=a["id"]).to_dict()
        self.assertEqual((pa["title"], pa["batchNumber"], pa["year"], pa["accessionId"]), ("SIGS (YO) 56 Course", "56", 1970, "MCTE-1970-SIGSYO56"))
        self.assertEqual(pa["namedRoll"]["sitting"][0]["name"], "Col Person 56")
        self.assertEqual(pa["ocrQueue"]["status"], "done")
        self.assertEqual(pa["id"], a["id"])  # the photo keeps its id; only the accession label changes
        pb = MediaResource.objects.get(resource_id=b["id"]).to_dict()
        self.assertEqual(pb["title"], "Hand-typed title")
        self.assertEqual(pb["batchNumber"], "57")
        pc = MediaResource.objects.get(resource_id=c["id"]).to_dict()
        self.assertEqual(pc["ocrQueue"]["status"], "failed")
        self.assertIn("image unreadable", pc["ocrQueue"]["error"])
        self.assertEqual(pc["title"], "60")  # the photo itself stays saved

        s2 = self._req("get", "/api/v1/photos/ocr-queue?batch=B1", tok=self.mgr).json()
        self.assertEqual((s2["counts"]["done"], s2["counts"]["failed"], s2["pending"]), (2, 1, 0))
        r = self._req("post", "/api/v1/photos/ocr-queue", {"action": "retry_failed", "batch": "B1"}, self.mgr)
        self.assertEqual(r.json()["changed"], 1)
        self.assertEqual(MediaResource.objects.get(resource_id=c["id"]).to_dict()["ocrQueue"]["status"], "queued")

    def test_tags_bulk_add_reports_existing_and_course_group_exists(self):
        groups = {g["key"] for g in self._req("get", "/api/v1/bootstrap", tok=self.admin).json()["tagGroups"]}
        self.assertIn("course", groups)

        # Single add: a near-duplicate (spacing/punctuation) or synonym is reported, not silently "added".
        r = self._req("post", "/api/v1/tags", {"canonicalLabel": "fcc & ew", "groupKey": "faculty"}, self.admin)
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["existed"])
        self.assertEqual(r.json()["matchedBy"], "synonym")
        self.assertIn("already exists", r.json()["message"])

        r = self._req("post", "/api/v1/tags/bulk", {
            "groupKey": "course",
            "labels": ["SIGS(YO)-131", "TCC 48", "sigs (yo) 131", "", "TCC 48"],
        }, self.admin)
        self.assertEqual(r.status_code, 201)
        data = r.json()
        self.assertEqual([t["canonicalLabel"] for t in data["created"]], ["SIGS(YO)-131", "TCC 48"])
        self.assertEqual(data["duplicatesInInput"], ["sigs (yo) 131", "TCC 48"])

        again = self._req("post", "/api/v1/tags/bulk", {"groupKey": "course", "labels": ["sigs(yo)-131", "RC 75"]}, self.admin).json()
        self.assertEqual([t["canonicalLabel"] for t in again["created"]], ["RC 75"])
        self.assertEqual(again["existing"][0]["tag"]["canonicalLabel"], "SIGS(YO)-131")
        self.assertEqual(ControlledTag.objects.filter(group_key="course").count(), 3)

        bad = self._req("post", "/api/v1/tags/bulk", {"groupKey": "nope", "labels": ["x"]}, self.admin)
        self.assertEqual(bad.status_code, 400)
        anon = Client().post("/api/v1/tags/bulk", data='{"groupKey":"course","labels":["x"]}', content_type="application/json")
        self.assertIn(anon.status_code, (401, 403))

    def test_documents_of_any_format_open_on_the_site(self):
        import base64
        import io

        from PIL import Image

        # Text document, staff only → visitors are refused, staff see it rendered (escaped).
        d = self._doc("Staff note", visibility="staff_only", status="published")
        self.assertEqual(Client().get(f"/api/v1/docs/{d['id']}/preview").status_code, 401)
        r = self._req("get", f"/api/v1/docs/{d['id']}/preview", tok=self.mgr)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["kind"], "html")
        self.assertIn("dp-pre", r.json()["html"])

        # A scanned / handwritten page uploaded as a picture is accepted and shown as a page image.
        buf = io.BytesIO()
        Image.new("RGB", (120, 160), (250, 250, 245)).save(buf, "PNG")
        png = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
        resp = self._req("post", "/api/v1/docs?compact=1", {
            "title": "Handwritten page", "originalFileName": "page1.png", "fileDataUrl": png,
            "visibility": "public", "status": "published",
        }, self.mgr)
        self.assertEqual(resp.status_code, 201, resp.content)
        img_doc = resp.json()["document"]
        self.assertEqual(img_doc["fileExt"], "png")
        r = Client().get(f"/api/v1/docs/{img_doc['id']}/preview")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIn('<img src="data:image/png;base64,', r.json()["html"])

        # No LibreOffice here → there is no converted PDF to serve.
        self.assertEqual(self._req("get", f"/api/v1/docs/{img_doc['id']}/preview.pdf", tok=self.mgr).status_code, 404)

    def test_upload_by_course_with_event_video(self):
        """Course pack: event videos are stored and streamed, never analysed; docs land on the course."""
        import tempfile
        from pathlib import Path

        import cv2
        import numpy as np
        from django.core.files.uploadedfile import SimpleUploadedFile

        with tempfile.TemporaryDirectory() as td:
            mp4 = Path(td) / "parade.mp4"
            vw = cv2.VideoWriter(str(mp4), cv2.VideoWriter_fourcc(*"mp4v"), 10, (64, 48))
            for i in range(25):
                vw.write(np.full((48, 64, 3), i * 8, dtype=np.uint8))
            vw.release()
            data = mp4.read_bytes()
        self.assertGreater(len(data), 0)

        auth = {"HTTP_AUTHORIZATION": f"Bearer {self.mgr}"}
        upload = SimpleUploadedFile("parade.mp4", data, content_type="video/mp4")
        # Signed out → refused.
        self.assertIn(Client().post("/api/v1/videos", {"file": upload}).status_code, (401, 403))
        upload.seek(0)
        resp = self.client.post("/api/v1/videos?compact=1", {
            "file": upload, "title": "Passing-out Parade — SIGS-131", "courseName": "SIGS-131",
            "batchNumber": "48th", "year": "2025", "category": "Events", "status": "published",
            "tags": json.dumps(["SIGS-131", "Passing-out Parade"]),
        }, **auth)
        self.assertEqual(resp.status_code, 201, resp.content)
        v = resp.json()["photo"]
        self.assertEqual(v["mediaType"], "video")
        self.assertTrue(v["accessionId"].startswith("VID-2025-"))
        self.assertTrue(v["videoUrl"].endswith(".mp4"))
        self.assertIn("SIGS-131", v["tags"])
        self.assertAlmostEqual(v["durationSec"] or 0, 2.5, delta=0.6)

        # Poster image and the video itself are served; seeking uses HTTP Range (206).
        poster = Client().get(v["imageUrl"])
        self.assertEqual(poster.status_code, 200)
        poster.close()
        full = Client().get(v["videoUrl"])
        self.assertEqual(full.status_code, 200)
        self.assertEqual(full["Accept-Ranges"], "bytes")
        self.assertEqual(b"".join(full.streaming_content), data)
        full.close()
        part = Client().get(v["videoUrl"], HTTP_RANGE="bytes=0-9")
        self.assertEqual(part.status_code, 206)
        self.assertEqual(b"".join(part.streaming_content), data[:10])
        self.assertEqual(part["Content-Range"], f"bytes 0-9/{len(data)}")
        part.close()
        self.assertEqual(Client().get(v["videoUrl"], HTTP_RANGE=f"bytes={len(data) + 5}-").status_code, 416)

        # No AI / photo tools on videos.
        for url in (f"/api/v1/photos/{v['id']}/rescan-ocr", f"/api/v1/photos/{v['id']}/crop",
                    f"/api/v1/photos/{v['id']}/enhance", f"/api/v1/ai/photos/{v['id']}/faces"):
            r = self._req("post", url, {}, self.admin)
            self.assertEqual(r.status_code, 400, (url, r.content))
            self.assertEqual(r.json()["error"], "NOT_FOR_VIDEO", url)

        # Not a video → refused.
        bad = SimpleUploadedFile("notes.txt", b"hello", content_type="text/plain")
        self.assertEqual(self.client.post("/api/v1/videos", {"file": bad}, **auth).status_code, 400)

        # Step 4: a document uploaded for the same course (multipart, as the wizard sends it).
        doc = SimpleUploadedFile("precis.txt", b"SIGS-131 course precis", content_type="text/plain")
        r = self.client.post("/api/v1/docs?compact=1", {
            "file": doc, "title": "precis", "docType": "Course Syllabus / Precis", "courseName": "SIGS-131",
            "batchNumber": "48th", "year": "2025", "tags": json.dumps(["SIGS-131"]), "status": "published",
        }, **auth)
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()["document"]["courseName"], "SIGS-131")
        self.assertIn("SIGS-131", r.json()["document"]["tags"])

        # Permanently deleting the video removes the file from disk too.
        from django.conf import settings
        stored = Path(settings.ARCHIVE_UPLOADS_DIR) / v["videoUrl"].rsplit("/", 1)[-1]
        self.assertTrue(stored.exists())
        for action in ("trash", "delete_permanently"):
            r = self._req("post", "/api/v1/bulk", {"kind": "photo", "ids": [v["id"]], "action": action}, self.admin)
            self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(MediaResource.objects.filter(resource_id=v["id"]).exists())
        self.assertFalse(stored.exists())
