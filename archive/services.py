"""
Pure Django ORM Service Layer for MCTE Mhow Campus Photo Archive (`archive/services.py`).
Enforces the two-role model:
- `admin`: can create, update, activate/deactivate, reset passwords, and delete `archive_manager` accounts, plus manage all archive data.
- `archive_manager`: can upload photos and manage all photo metadata, tags, and categories.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List

from django.db import transaction

from .models import (
    ArchiveSettings,
    AuditEventRecord,
    CampusUser,
    ControlledTag,
    MediaResource,
    MetadataFieldConfig,
    PhotoCategory,
    TagGroup,
    hash_password,
)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def compute_sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def record_audit_event(
    actor: CampusUser, action: str, target_id: str, details: str
) -> AuditEventRecord:
    return AuditEventRecord.objects.create(
        audit_id=f"aud-{uuid.uuid4().hex[:10]}",
        timestamp=utc_now_iso(),
        actor_username=actor.username,
        actor_role=actor.role,
        action=action,
        target_id=target_id,
        details=details,
    )


INITIAL_CATEGORIES: List[Dict[str, str]] = [
    {
        "category_id": "CAT-COURSES",
        "code": "COURSES",
        "name": "Courses",
        "slug": "courses",
        "parent_id": "",
        "wing": "Signal Wing",
        "description": "Parent category for course portraits, instruction and engineering photographs.",
    },
    {
        "category_id": "CAT-EVENTS",
        "code": "EVENTS",
        "name": "Events",
        "slug": "events",
        "parent_id": "",
        "wing": "Parade Ground",
        "description": "Parent category for parades, exercises and ceremonial events.",
    },
    {
        "category_id": "CAT-PORTRAIT",
        "code": "PORTRAIT",
        "name": "Course Portrait",
        "slug": "course-portrait",
        "parent_id": "CAT-COURSES",
        "wing": "Signal Wing",
        "description": "Official graduating batch portraits and faculty sittings on the Signal Wing steps.",
    },
    {
        "category_id": "CAT-LAB",
        "code": "LAB",
        "name": "Laboratory & Instruction",
        "slug": "laboratory-instruction",
        "parent_id": "CAT-COURSES",
        "wing": "Faculty of Telecom",
        "description": "Telecommunication multiplexing, switching racks, and laboratory demonstrations.",
    },
    {
        "category_id": "CAT-PARADE",
        "code": "PARADE",
        "name": "Ceremonial Parade",
        "slug": "ceremonial-parade",
        "parent_id": "CAT-EVENTS",
        "wing": "Parade Ground",
        "description": "Passing-out parades, guard of honour reviews, and Commandant inspections.",
    },
    {
        "category_id": "CAT-FIELD",
        "code": "FIELD",
        "name": "Field Communications",
        "slug": "field-communications",
        "parent_id": "CAT-EVENTS",
        "wing": "Combat Wing",
        "description": "Tactical HF/VHF radio detachment drills and field network exercises.",
    },
    {
        "category_id": "CAT-HERITAGE",
        "code": "HERITAGE",
        "name": "Campus Architecture",
        "slug": "campus-architecture",
        "parent_id": "",
        "wing": "Signal Wing",
        "description": "Sandstone heritage headquarters, clocktower, and historic campus grounds.",
    },
    {
        "category_id": "CAT-SATCOM",
        "code": "SATCOM",
        "name": "SATCOM & Engineering",
        "slug": "satcom-engineering",
        "parent_id": "CAT-COURSES",
        "wing": "Faculty of Telecom",
        "description": "Satellite communication transponder alignment and postgraduate engineering.",
    },
]

INITIAL_TAG_GROUPS: List[Dict[str, Any]] = [
    {
        "group_id": "GRP-ROLE",
        "key": "person_role",
        "content_types": ["course_photo"],
        "label": "Person Role",
        "scope": TagGroup.SCOPE_PERSON,
        "input_mode": TagGroup.INPUT_DROPDOWN_OTHER,
        "allow_inline_add": True,
        "sort_order": 1,
    },
    {
        "group_id": "GRP-APPOINTMENT",
        "key": "appointment",
        "content_types": ["course_photo"],
        "label": "Appointment",
        "scope": TagGroup.SCOPE_PERSON,
        "input_mode": TagGroup.INPUT_DROPDOWN_OTHER,
        "allow_inline_add": True,
        "sort_order": 2,
    },
    {
        "group_id": "GRP-FACULTY",
        "key": "faculty",
        "content_types": ["course_photo"],
        "label": "Faculty",
        "scope": TagGroup.SCOPE_PERSON,
        "input_mode": TagGroup.INPUT_DROPDOWN_OTHER,
        "allow_inline_add": True,
        "sort_order": 3,
    },
    {
        "group_id": "GRP-WING",
        "key": "wing",
        "content_types": [],
        "label": "Wing / Department",
        "scope": TagGroup.SCOPE_PHOTO,
        "input_mode": TagGroup.INPUT_DROPDOWN_OTHER,
        "allow_inline_add": True,
        "sort_order": 4,
    },
    {
        "group_id": "GRP-COURSE",
        "key": "course",
        "content_types": [],
        "label": "Course",
        "scope": TagGroup.SCOPE_PHOTO,
        "input_mode": TagGroup.INPUT_DROPDOWN_OTHER,
        "allow_inline_add": True,
        "sort_order": 6,
    },
    {
        "group_id": "GRP-SUBJECT",
        "key": "subject",
        "content_types": [],
        "label": "Subject & Event Tags",
        "scope": TagGroup.SCOPE_PHOTO,
        "input_mode": TagGroup.INPUT_COMMA_TAGS,
        "allow_inline_add": True,
        "sort_order": 5,
    },
]

INITIAL_FIELD_CONFIGS: List[Dict[str, Any]] = [
    {"field_id": "FLD-ACC", "field_key": "accessionId", "label": "Accession ID", "scope": "photo", "field_type": "text", "tag_group_key": "", "placeholder": "Accession ID", "required": True, "visible": True, "show_in_public_filter": False, "is_core": True, "applies_to_types": ["course_photo"], "sort_order": 10},
    {"field_id": "FLD-TITLE", "field_key": "title", "label": "Photo Title", "scope": "photo", "field_type": "text", "tag_group_key": "", "placeholder": "Photo title", "required": True, "visible": True, "show_in_public_filter": False, "is_core": True, "applies_to_types": ["course_photo", "event_photo"], "sort_order": 20},
    {"field_id": "FLD-CAT", "field_key": "category", "label": "Photo Category", "scope": "photo", "field_type": "dropdown_with_other", "tag_group_key": "", "placeholder": "", "required": True, "visible": True, "show_in_public_filter": True, "is_core": True, "applies_to_types": ["course_photo", "event_photo"], "sort_order": 30},
    {"field_id": "FLD-WING", "field_key": "wing", "label": "Wing / Department", "scope": "photo", "field_type": "dropdown_with_other", "tag_group_key": "wing", "placeholder": "", "required": True, "visible": True, "show_in_public_filter": True, "is_core": True, "applies_to_types": ["course_photo"], "sort_order": 40},
    {"field_id": "FLD-COURSE-NAME", "field_key": "courseName", "label": "Course", "scope": "photo", "field_type": "text", "tag_group_key": "", "placeholder": "Course", "required": False, "visible": True, "show_in_public_filter": True, "is_core": True, "applies_to_types": ["course_photo", "event_photo"], "sort_order": 50},
    {"field_id": "FLD-BATCH", "field_key": "batchNumber", "label": "Batch", "scope": "photo", "field_type": "text", "tag_group_key": "", "placeholder": "Batch", "required": False, "visible": True, "show_in_public_filter": False, "is_core": True, "applies_to_types": ["course_photo"], "sort_order": 55},
    {"field_id": "FLD-DATE", "field_key": "captureDate", "label": "Date Recorded", "scope": "photo", "field_type": "text", "tag_group_key": "", "placeholder": "YYYY-MM-DD", "required": False, "visible": True, "show_in_public_filter": False, "is_core": True, "applies_to_types": ["course_photo"], "sort_order": 60},
    {"field_id": "FLD-YEAR", "field_key": "year", "label": "Year", "scope": "photo", "field_type": "number", "tag_group_key": "", "placeholder": "YYYY", "required": False, "visible": True, "show_in_public_filter": False, "is_core": True, "applies_to_types": ["course_photo", "event_photo"], "sort_order": 70},
    {"field_id": "FLD-MONTH", "field_key": "captureMonth", "label": "Month", "scope": "photo", "field_type": "text", "tag_group_key": "", "placeholder": "Month", "required": False, "visible": True, "show_in_public_filter": False, "is_core": True, "applies_to_types": ["course_photo", "event_photo"], "sort_order": 80},
    {"field_id": "FLD-CAPTION", "field_key": "caption", "label": "Caption & Archival Provenance", "scope": "photo", "field_type": "textarea", "tag_group_key": "", "placeholder": "Caption", "required": True, "visible": True, "show_in_public_filter": False, "is_core": True, "applies_to_types": ["course_photo"], "sort_order": 110},
    {"field_id": "FLD-TAGS", "field_key": "tags", "label": "Tags (Comma-separated)", "scope": "photo", "field_type": "comma_tags", "tag_group_key": "subject", "placeholder": "Tags", "required": False, "visible": True, "show_in_public_filter": True, "is_core": True, "applies_to_types": ["course_photo", "event_photo"], "sort_order": 120},
    # Person-cell configurable fields
    {"field_id": "FLD-P-ROLE", "field_key": "role", "label": "Role", "scope": "person_cell", "field_type": "dropdown_with_other", "tag_group_key": "person_role", "placeholder": "", "required": True, "visible": True, "show_in_public_filter": False, "is_core": True, "applies_to_types": ["course_photo"], "sort_order": 10},
    {"field_id": "FLD-P-APPT", "field_key": "appointment", "label": "Appointment", "scope": "person_cell", "field_type": "dropdown_with_other", "tag_group_key": "appointment", "placeholder": "Select or + Other...", "required": False, "visible": True, "show_in_public_filter": False, "is_core": True, "applies_to_types": ["course_photo"], "sort_order": 20},
    {"field_id": "FLD-P-FAC", "field_key": "faculty", "label": "Faculty", "scope": "person_cell", "field_type": "dropdown_with_other", "tag_group_key": "faculty", "placeholder": "Select or + Other...", "required": False, "visible": True, "show_in_public_filter": False, "is_core": True, "applies_to_types": ["course_photo"], "sort_order": 30},
    {"field_id": "FLD-P-TAGS", "field_key": "personTags", "label": "Other Tags (comma-sep)", "scope": "person_cell", "field_type": "comma_tags", "tag_group_key": "subject", "placeholder": "Tags", "required": False, "visible": True, "show_in_public_filter": False, "is_core": True, "applies_to_types": ["course_photo"], "sort_order": 40},
]

INITIAL_TAGS: List[Dict[str, Any]] = [
    {"tag_id": "tag-role-staff", "namespace": "person_role", "group_key": "person_role", "applies_to_role": "", "code": "role:staff", "canonical_label": "Staff", "synonyms": ["Faculty", "Instructor"]},
    {"tag_id": "tag-role-student", "namespace": "person_role", "group_key": "person_role", "applies_to_role": "", "code": "role:student", "canonical_label": "Student", "synonyms": ["Officer Trainee", "Cadet"]},
    {"tag_id": "tag-appt-cmdt", "namespace": "appointment", "group_key": "appointment", "applies_to_role": "Staff", "code": "appt:commandant", "canonical_label": "Commandant", "synonyms": ["Comdt"]},
    {"tag_id": "tag-appt-dycmdt", "namespace": "appointment", "group_key": "appointment", "applies_to_role": "Staff", "code": "appt:dy-commandant", "canonical_label": "Deputy Commandant", "synonyms": ["Dy Comdt"]},
    {"tag_id": "tag-appt-ci", "namespace": "appointment", "group_key": "appointment", "applies_to_role": "Staff", "code": "appt:chief-instructor", "canonical_label": "Chief Instructor", "synonyms": ["CI"]},
    {"tag_id": "tag-appt-ds", "namespace": "appointment", "group_key": "appointment", "applies_to_role": "Staff", "code": "appt:directing-staff", "canonical_label": "Directing Staff", "synonyms": ["DS"]},
    {"tag_id": "tag-appt-prof", "namespace": "appointment", "group_key": "appointment", "applies_to_role": "Staff", "code": "appt:professor", "canonical_label": "Professor", "synonyms": ["Prof"]},
    {"tag_id": "tag-appt-instr", "namespace": "appointment", "group_key": "appointment", "applies_to_role": "Staff", "code": "appt:instructor", "canonical_label": "Instructor", "synonyms": ["Faculty Instructor"]},
    {"tag_id": "tag-appt-oc-sr", "namespace": "appointment", "group_key": "appointment", "applies_to_role": "Staff", "code": "appt:oc-sr-wg", "canonical_label": "OC, Sr Wg", "synonyms": ["OC Sr Wg", "Officer Commanding Senior Wing"]},
    {"tag_id": "tag-appt-offg-cdr", "namespace": "appointment", "group_key": "appointment", "applies_to_role": "Staff", "code": "appt:offg-cdr", "canonical_label": "Offg Cdr", "synonyms": ["Officiating Commander"]},
    {"tag_id": "tag-appt-cs", "namespace": "appointment", "group_key": "appointment", "applies_to_role": "Student", "code": "appt:course-senior", "canonical_label": "Course Senior", "synonyms": ["Senior Student"]},
    {"tag_id": "tag-appt-sl", "namespace": "appointment", "group_key": "appointment", "applies_to_role": "Student", "code": "appt:section-leader", "canonical_label": "Section Leader", "synonyms": []},
    {"tag_id": "tag-appt-ot", "namespace": "appointment", "group_key": "appointment", "applies_to_role": "Student", "code": "appt:officer-trainee", "canonical_label": "Officer Trainee", "synonyms": ["Student Officer"]},
    {"tag_id": "tag-fac-fot", "namespace": "faculty", "group_key": "faculty", "applies_to_role": "", "code": "faculty:telecom", "canonical_label": "Faculty of Telecom", "synonyms": ["FOT"]},
    {"tag_id": "tag-fac-fccew", "namespace": "faculty", "group_key": "faculty", "applies_to_role": "", "code": "faculty:fccew", "canonical_label": "Faculty of Combat Communication & Electronic Warfare (FCC&EW)", "synonyms": ["FCC&EW", "Faculty of Combat Communication", "Combat Communication & EW"]},
    {"tag_id": "tag-fac-foce", "namespace": "faculty", "group_key": "faculty", "applies_to_role": "", "code": "faculty:combat-eng", "canonical_label": "Faculty of Combat Engineering", "synonyms": ["FOCE"]},
    {"tag_id": "tag-fac-foit", "namespace": "faculty", "group_key": "faculty", "applies_to_role": "", "code": "faculty:it", "canonical_label": "Faculty of Information Technology", "synonyms": ["FOIT"]},
    {"tag_id": "tag-fac-signal", "namespace": "faculty", "group_key": "faculty", "applies_to_role": "", "code": "faculty:signal-wing", "canonical_label": "Signal Wing", "synonyms": ["Main Signal Wing"]},
    {"tag_id": "tag-fac-combat", "namespace": "faculty", "group_key": "faculty", "applies_to_role": "", "code": "faculty:combat-wing", "canonical_label": "Combat Wing", "synonyms": []},
    {"tag_id": "tag-wing-signal", "namespace": "wing", "group_key": "wing", "applies_to_role": "", "code": "wing:signal", "canonical_label": "Signal Wing", "synonyms": ["Main Signal Wing"]},
    {"tag_id": "tag-wing-telecom", "namespace": "wing", "group_key": "wing", "applies_to_role": "", "code": "wing:telecom", "canonical_label": "Faculty of Telecom", "synonyms": ["Telecom Lab", "FOT"]},
    {"tag_id": "tag-wing-fccew", "namespace": "wing", "group_key": "wing", "applies_to_role": "", "code": "wing:fccew", "canonical_label": "Faculty of Combat Communication & Electronic Warfare (FCC&EW)", "synonyms": ["FCC&EW"]},
    {"tag_id": "tag-wing-parade", "namespace": "wing", "group_key": "wing", "applies_to_role": "", "code": "wing:parade-ground", "canonical_label": "Parade Ground", "synonyms": []},
    {"tag_id": "tag-wing-combat", "namespace": "wing", "group_key": "wing", "applies_to_role": "", "code": "wing:combat", "canonical_label": "Combat Wing", "synonyms": ["Field Radio"]},
    {"tag_id": "tag-course-portrait", "namespace": "category", "group_key": "subject", "applies_to_role": "", "code": "category:course-portrait", "canonical_label": "Course Portrait", "synonyms": ["Group Portrait", "Batch Photo"]},
    {"tag_id": "tag-course-group", "namespace": "subject", "group_key": "subject", "applies_to_role": "", "code": "subject:course-group", "canonical_label": "Course Group", "synonyms": ["Course Roster", "Course Photograph"]},
    {"tag_id": "tag-parade", "namespace": "event", "group_key": "subject", "applies_to_role": "", "code": "event:parade", "canonical_label": "Ceremonial Parade", "synonyms": ["Commandant Inspection", "Passing Out"]},
    {"tag_id": "tag-satcom", "namespace": "subject", "group_key": "subject", "applies_to_role": "", "code": "subject:satcom", "canonical_label": "SATCOM", "synonyms": ["Ku-Band", "Satellite Dish"]},
    {"tag_id": "tag-heritage", "namespace": "subject", "group_key": "subject", "applies_to_role": "", "code": "subject:heritage", "canonical_label": "Campus Heritage", "synonyms": ["Clocktower", "Sandstone Arch"]},
]

INITIAL_PHOTOS: List[Dict[str, Any]] = []


@transaction.atomic
def ensure_archive_seeded(force_reset: bool = False) -> None:
    if force_reset:
        CampusUser.objects.all().delete()
        PhotoCategory.objects.all().delete()
        TagGroup.objects.all().delete()
        MetadataFieldConfig.objects.all().delete()
        ControlledTag.objects.all().delete()
        MediaResource.objects.all().delete()
        AuditEventRecord.objects.all().delete()

    # Remove any legacy roles outside {'admin', 'archive_manager'}
    CampusUser.objects.exclude(
        role__in=[CampusUser.ROLE_ADMIN, CampusUser.ROLE_ARCHIVE_MANAGER]
    ).delete()

    # Seed initial staff accounts ONLY when the user table is empty (or force_reset=True)
    # so admin modifications or account deletions persist across restarts/updates.
    if force_reset or CampusUser.objects.count() == 0:
        if not CampusUser.objects.filter(username="admin").exists():
            CampusUser.objects.create(
                user_id="usr-admin",
                username="admin",
                display_name="Administrator",
                role=CampusUser.ROLE_ADMIN,
                department="Command & Signal Wing",
                active=True,
                password_hash=hash_password("admin123"),
            )

        if not CampusUser.objects.filter(username="manager").exists():
            CampusUser.objects.create(
                user_id="usr-manager-01",
                username="manager",
                display_name="Archive Manager",
                role=CampusUser.ROLE_ARCHIVE_MANAGER,
                department="Signal Wing",
                active=True,
                password_hash=hash_password("manager123"),
            )

        if not CampusUser.objects.filter(username="manager2").exists():
            CampusUser.objects.create(
                user_id="usr-manager-02",
                username="manager2",
                display_name="Archive Manager 2",
                role=CampusUser.ROLE_ARCHIVE_MANAGER,
                department="Faculty of Telecom",
                active=True,
                password_hash=hash_password("manager123"),
            )

    if force_reset or PhotoCategory.objects.count() == 0:
        for cat in INITIAL_CATEGORIES:
            PhotoCategory.objects.get_or_create(code=cat["code"], defaults=cat)

    if force_reset or TagGroup.objects.count() == 0:
        for grp in INITIAL_TAG_GROUPS:
            TagGroup.objects.get_or_create(key=grp["key"], defaults=grp)

    MetadataFieldConfig.objects.filter(
        field_key__in=["cabinetDrawer", "photographer", "formatCaption", "courseDesignation"]
    ).delete()
    if force_reset or MetadataFieldConfig.objects.count() == 0:
        for fld in INITIAL_FIELD_CONFIGS:
            MetadataFieldConfig.objects.get_or_create(field_key=fld["field_key"], defaults=fld)
    else:
        for fld in INITIAL_FIELD_CONFIGS:
            obj, _created = MetadataFieldConfig.objects.get_or_create(
                field_key=fld["field_key"], defaults=fld
            )
            if obj.is_core and obj.placeholder != fld["placeholder"] and (
                obj.placeholder.startswith("e.g.") or "local LLM" in obj.placeholder
            ):
                obj.placeholder = fld["placeholder"]
                obj.save(update_fields=["placeholder"])

    if force_reset or ControlledTag.objects.count() == 0:
        for tag in INITIAL_TAGS:
            ControlledTag.objects.get_or_create(code=tag["code"], defaults=tag)

    ArchiveSettings.objects.get_or_create(settings_id="default")

    if MediaResource.objects.count() == 0:
        for photo in INITIAL_PHOTOS:
            MediaResource.objects.create(
                **photo,
                original_checksum=compute_sha256(
                    f"{photo['accession_id']}::{photo['title']}::{photo['capture_date']}"
                ),
                uploaded_by="manager",
            )

    if AuditEventRecord.objects.count() == 0:
        admin_user = CampusUser.objects.get(username="admin")
        record_audit_event(
            admin_user,
            "ARCHIVE_INITIALIZED",
            "MCTE-ARCHIVE",
            "Initialized MCTE Mhow Archive with Admin and Archive Manager accounts, hierarchical categories, scoped tag groups and default settings (no dummy photos).",
        )

    from .ai_gateway import seed_ai_gateway_defaults

    seed_ai_gateway_defaults(force_reset=force_reset)
