"""
Taxonomy, Categories, Modular Tag Groups & Dynamic Field Config Views
(`archive/views/taxonomy.py`).
"""

from __future__ import annotations

import re
import uuid
from typing import Any, Dict, List, Optional

from django.http import HttpRequest, JsonResponse

from ..curation import merge_tags, normalize_content_types, replace_tag_everywhere
from ..models import (
    CampusUser,
    ControlledTag,
    KnowledgeDocument,
    MediaResource,
    MetadataFieldConfig,
    PhotoCategory,
    TagGroup,
)
from ..services import ensure_archive_seeded, record_audit_event
from .common import (
    auth_or_error,
    optional_bootstrap,
    parse_int,
    parse_json_body,
)


def normalize_tag_list(raw_tags: Any) -> List[str]:
    if isinstance(raw_tags, str):
        items = [t.strip() for t in re.split(r"[,\n]+", raw_tags) if t.strip()]
    elif isinstance(raw_tags, list):
        items = [str(t).strip() for t in raw_tags if str(t).strip()]
    else:
        items = []
    seen: List[str] = []
    for item in items:
        if item not in seen:
            seen.append(item)
    return seen


def ensure_group_tag(group_key: str, label: str, applies_to_role: str = "") -> None:
    clean_label = (label or "").strip()
    if not clean_label:
        return
    clean_group = (group_key or "subject").strip() or "subject"
    if not ControlledTag.objects.filter(
        group_key__iexact=clean_group, canonical_label__iexact=clean_label
    ).exists():
        slug = clean_label.lower().replace(" ", "-")[:40]
        ControlledTag.objects.create(
            tag_id=f"tag-{uuid.uuid4().hex[:8]}",
            namespace=clean_group,
            group_key=clean_group,
            applies_to_role=applies_to_role or "",
            code=f"{clean_group}:{slug}-{uuid.uuid4().hex[:4]}",
            canonical_label=clean_label,
            synonyms=[],
            status="active",
        )


def ensure_tags_and_category_exist(
    category_name: str,
    tag_labels: List[str],
    wing: str,
    named_roll: Optional[Dict[str, Any]] = None,
) -> None:
    if category_name:
        code = category_name.upper().replace(" ", "_")[:32]
        if PhotoCategory.objects.filter(code=code).exists():
            code = f"{code[:26]}_{uuid.uuid4().hex[:5].upper()}"
        if not PhotoCategory.objects.filter(name__iexact=category_name).exists():
            PhotoCategory.objects.create(
                category_id=f"CAT-{uuid.uuid4().hex[:6].upper()}",
                code=code,
                name=category_name,
                wing=wing or "Signal Wing",
                description=f"Archival category for {category_name}.",
            )
    if wing:
        ensure_group_tag("wing", wing)
    for label in tag_labels:
        if not ControlledTag.objects.filter(canonical_label__iexact=label).exists():
            ensure_group_tag("subject", label)
    if isinstance(named_roll, dict):
        for row_key in ("sitting", "standing1", "standing2"):
            for cell in named_roll.get(row_key) or []:
                if not isinstance(cell, dict):
                    continue
                role = str(cell.get("role", "")).strip()
                if cell.get("appointment"):
                    ensure_group_tag("appointment", str(cell["appointment"]), applies_to_role=role)
                if cell.get("faculty"):
                    ensure_group_tag("faculty", str(cell["faculty"]))
                for ptag in cell.get("personTags") or []:
                    if ptag:
                        ensure_group_tag("subject", ptag)


def _slugify(raw: str, max_len: int = 120) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (raw or "").lower()).strip("-")[:max_len]


def _norm_label(raw: str) -> str:
    """Comparison key: case, spaces and punctuation ignored ("FCC & EW" == "fcc&ew")."""
    return re.sub(r"[^a-z0-9]+", "", (raw or "").lower())


def find_existing_tag(group_key: str, label: str):
    """Returns (tag, matched_by) for a tag in `group_key` that already means `label`, else (None, "")."""
    exact = ControlledTag.objects.filter(group_key__iexact=group_key, canonical_label__iexact=label).first()
    if exact:
        return exact, "same name"
    key = _norm_label(label)
    if not key:
        return None, ""
    for tag in ControlledTag.objects.filter(group_key__iexact=group_key):
        if _norm_label(tag.canonical_label) == key:
            return tag, "same name (spacing/punctuation differs)"
        if any(_norm_label(s) == key for s in (tag.synonyms or [])):
            return tag, "synonym"
    return None, ""


def _create_tag(actor, label: str, group_key: str, body: Dict[str, Any]) -> ControlledTag:
    namespace = str(body.get("namespace", group_key)).strip().lower() or group_key
    slug = label.lower().replace(" ", "-")[:40]
    code = str(body.get("code", "")).strip() or f"{group_key}:{slug}"
    if ControlledTag.objects.filter(code=code).exists():
        code = f"{group_key}:{slug}-{uuid.uuid4().hex[:4]}"
    tag = ControlledTag.objects.create(
        tag_id=f"tag-{uuid.uuid4().hex[:8]}",
        namespace=namespace,
        group_key=group_key,
        applies_to_role=str(body.get("appliesToRole", "")).strip(),
        code=code,
        canonical_label=label,
        slug=_slugify(str(body.get("slug", "")).strip() or label),
        content_types=normalize_content_types(body.get("contentTypes", [])),
        synonyms=normalize_tag_list(body.get("synonyms", [])),
        status="active",
    )
    record_audit_event(
        actor,
        "CREATE_TAG",
        tag.code,
        f"{actor.display_name} created tag '{tag.canonical_label}' ({tag.code}) in group '{group_key}'.",
    )
    return tag


def _group_label(group_key: str) -> str:
    grp = TagGroup.objects.filter(key=group_key).first()
    return grp.label if grp else group_key


def _category_parent_error(cat_id: str, parent_id: str) -> Optional[str]:
    """Validates a parent assignment (exists, not self, no cycles)."""
    if not parent_id:
        return None
    if parent_id == cat_id:
        return "A category cannot be its own parent."
    parents = dict(PhotoCategory.objects.values_list("category_id", "parent_id"))
    if parent_id not in parents:
        return "Parent category not found."
    seen = set()
    cur = parent_id
    while cur:
        if cur == cat_id:
            return "That parent would create a category loop."
        if cur in seen:
            break
        seen.add(cur)
        cur = parents.get(cur, "")
    return None


def categories_collection_view(request: HttpRequest) -> JsonResponse:
    ensure_archive_seeded()
    if request.method == "GET":
        return JsonResponse(
            {"categories": [c.to_dict() for c in PhotoCategory.objects.all()]}
        )

    actor, err = auth_or_error(request)
    if err is not None:
        return err

    if request.method == "POST":
        body = parse_json_body(request)
        name = str(body.get("name", "")).strip()
        code = (
            str(body.get("code", "")).strip().upper()
            or name.upper().replace(" ", "_")[:24]
        )
        wing = str(body.get("wing", "Signal Wing")).strip() or "Signal Wing"
        description = str(body.get("description", "")).strip()
        parent_id = str(body.get("parentId", "")).strip()
        slug = _slugify(str(body.get("slug", "")).strip() or name)

        if not name:
            return JsonResponse({"error": "CATEGORY_NAME_REQUIRED"}, status=400)
        parent_err = _category_parent_error("", parent_id)
        if parent_err:
            return JsonResponse({"error": "INVALID_PARENT", "message": parent_err}, status=400)
        if PhotoCategory.objects.filter(name__iexact=name).exists():
            return JsonResponse(
                {"error": "CATEGORY_EXISTS", "message": f"Category '{name}' already exists."},
                status=400,
            )
        if PhotoCategory.objects.filter(code=code).exists():
            if str(body.get("code", "")).strip():
                return JsonResponse(
                    {"error": "CATEGORY_CODE_EXISTS", "message": f"Category code '{code}' already exists."},
                    status=400,
                )
            code = f"{code[:24]}_{uuid.uuid4().hex[:5].upper()}"

        cat = PhotoCategory.objects.create(
            category_id=f"CAT-{uuid.uuid4().hex[:6].upper()}",
            code=code,
            name=name,
            slug=slug,
            parent_id=parent_id,
            wing=wing,
            description=description,
        )
        record_audit_event(
            actor,
            "CREATE_CATEGORY",
            cat.code,
            f"{actor.display_name} created category '{cat.name}' ({cat.code}).",
        )
        return JsonResponse(
            {"category": cat.to_dict(), **optional_bootstrap(request, actor)},
            status=201,
        )

    return JsonResponse({"error": "METHOD_NOT_ALLOWED"}, status=405)


def category_detail_view(request: HttpRequest, category_id: str) -> JsonResponse:
    actor, err = auth_or_error(request)
    if err is not None:
        return err

    cat = PhotoCategory.objects.filter(category_id=category_id).first()
    if not cat:
        return JsonResponse({"error": "CATEGORY_NOT_FOUND"}, status=404)

    if request.method == "PATCH":
        body = parse_json_body(request)
        old_name = cat.name
        if "name" in body and str(body["name"]).strip():
            cat.name = str(body["name"]).strip()
        if "wing" in body and str(body["wing"]).strip():
            cat.wing = str(body["wing"]).strip()
        if "description" in body:
            cat.description = str(body["description"]).strip()
        if "slug" in body:
            cat.slug = _slugify(str(body["slug"]).strip() or cat.name)
        if "parentId" in body:
            new_parent = str(body["parentId"] or "").strip()
            parent_err = _category_parent_error(cat.category_id, new_parent)
            if parent_err:
                return JsonResponse({"error": "INVALID_PARENT", "message": parent_err}, status=400)
            cat.parent_id = new_parent
        cat.save()

        if old_name != cat.name:
            MediaResource.objects.filter(category=old_name).update(category=cat.name)
            for model in (MediaResource, KnowledgeDocument):
                for item in model.objects.all():
                    cats = list(item.categories or [])
                    if old_name in cats:
                        item.categories = [cat.name if c == old_name else c for c in cats]
                        item.save(update_fields=["categories", "updated_at"])

        record_audit_event(
            actor,
            "UPDATE_CATEGORY",
            cat.code,
            f"{actor.display_name} updated category '{cat.name}'.",
        )
        return JsonResponse({"category": cat.to_dict(), **optional_bootstrap(request, actor)})

    if request.method == "DELETE":
        code = cat.code
        PhotoCategory.objects.filter(parent_id=cat.category_id).update(parent_id=cat.parent_id or "")
        cat.delete()
        record_audit_event(
            actor,
            "DELETE_CATEGORY",
            code,
            f"{actor.display_name} deleted category '{code}'.",
        )
        return JsonResponse({"deleted": category_id, **optional_bootstrap(request, actor)})

    return JsonResponse({"error": "METHOD_NOT_ALLOWED"}, status=405)


def tags_collection_view(request: HttpRequest) -> JsonResponse:
    ensure_archive_seeded()
    if request.method == "GET":
        return JsonResponse({"tags": [t.to_dict() for t in ControlledTag.objects.all()]})

    actor, err = auth_or_error(request)
    if err is not None:
        return err

    if request.method == "POST":
        body = parse_json_body(request)
        label = str(body.get("canonicalLabel", "")).strip()
        group_key = (
            str(body.get("groupKey", "")).strip()
            or str(body.get("namespace", "subject")).strip().lower()
            or "subject"
        )
        if not label:
            return JsonResponse({"error": "TAG_LABEL_REQUIRED"}, status=400)

        existing, matched_by = find_existing_tag(group_key, label)
        if existing:
            # Not an error (callers such as "+ Other" just reuse it), but say so clearly.
            return JsonResponse(
                {
                    "tag": existing.to_dict(),
                    "existed": True,
                    "matchedBy": matched_by,
                    "message": f"'{existing.canonical_label}' already exists in {_group_label(group_key)} ({matched_by}) — nothing added.",
                    **optional_bootstrap(request, actor),
                },
                status=200,
            )

        tag = _create_tag(actor, label, group_key, body)
        return JsonResponse(
            {"tag": tag.to_dict(), "existed": False, **optional_bootstrap(request, actor)},
            status=201,
        )

    return JsonResponse({"error": "METHOD_NOT_ALLOWED"}, status=405)


MAX_BULK_TAGS = 500


def tags_bulk_view(request: HttpRequest) -> JsonResponse:
    """
    `POST /api/v1/tags/bulk` `{groupKey, labels: [...], appliesToRole?}`
    Creates every label that is new in the group and reports the ones that already exist.
    """
    if request.method != "POST":
        return JsonResponse({"error": "METHOD_NOT_ALLOWED"}, status=405)
    actor, err = auth_or_error(request)
    if err is not None:
        return err
    body = parse_json_body(request)
    group_key = str(body.get("groupKey", "")).strip() or "subject"
    if not TagGroup.objects.filter(key=group_key).exists():
        return JsonResponse({"error": "TAG_GROUP_NOT_FOUND", "message": f"Tag group '{group_key}' does not exist."}, status=400)
    raw = body.get("labels") or []
    if isinstance(raw, str):
        raw = raw.splitlines()
    labels: List[str] = []
    seen = set()
    duplicates_in_input: List[str] = []
    for item in raw:
        label = re.sub(r"\s+", " ", str(item or "")).strip()[:120]
        if not label:
            continue
        key = _norm_label(label) or label.lower()
        if key in seen:
            duplicates_in_input.append(label)
            continue
        seen.add(key)
        labels.append(label)
    if not labels:
        return JsonResponse({"error": "TAG_LABEL_REQUIRED", "message": "Enter at least one tag."}, status=400)
    if len(labels) > MAX_BULK_TAGS:
        return JsonResponse({"error": "TOO_MANY_ITEMS", "message": f"Add at most {MAX_BULK_TAGS} tags at a time."}, status=400)

    created: List[Dict[str, Any]] = []
    existing: List[Dict[str, Any]] = []
    extra = {"appliesToRole": body.get("appliesToRole", "")}
    for label in labels:
        tag, matched_by = find_existing_tag(group_key, label)
        if tag:
            existing.append({"label": label, "tag": tag.to_dict(), "matchedBy": matched_by})
            continue
        created.append(_create_tag(actor, label, group_key, extra).to_dict())
    return JsonResponse(
        {
            "groupKey": group_key,
            "groupLabel": _group_label(group_key),
            "created": created,
            "existing": existing,
            "duplicatesInInput": duplicates_in_input,
            **optional_bootstrap(request, actor),
        },
        status=201 if created else 200,
    )


def tag_detail_view(request: HttpRequest, tag_id: str) -> JsonResponse:
    actor, err = auth_or_error(request)
    if err is not None:
        return err

    tag = ControlledTag.objects.filter(tag_id=tag_id).first()
    if not tag:
        return JsonResponse({"error": "TAG_NOT_FOUND"}, status=404)

    if request.method == "PATCH":
        body = parse_json_body(request)
        old_label = tag.canonical_label
        if "canonicalLabel" in body and str(body["canonicalLabel"]).strip():
            tag.canonical_label = str(body["canonicalLabel"]).strip()
        if "namespace" in body and str(body["namespace"]).strip():
            tag.namespace = str(body["namespace"]).strip().lower()
        if "synonyms" in body:
            tag.synonyms = normalize_tag_list(body["synonyms"])
        if "groupKey" in body and str(body["groupKey"]).strip():
            tag.group_key = str(body["groupKey"]).strip()
        if "appliesToRole" in body:
            tag.applies_to_role = str(body["appliesToRole"] or "").strip()
        if "slug" in body:
            tag.slug = _slugify(str(body["slug"]).strip() or tag.canonical_label)
        if "contentTypes" in body:
            tag.content_types = normalize_content_types(body["contentTypes"])
        if old_label != tag.canonical_label:
            clash = (
                ControlledTag.objects.filter(
                    group_key__iexact=tag.group_key, canonical_label__iexact=tag.canonical_label
                )
                .exclude(pk=tag.pk)
                .first()
            )
            if clash:
                return JsonResponse(
                    {
                        "error": "TAG_EXISTS",
                        "message": f"'{tag.canonical_label}' already exists in this group — use Merge instead.",
                    },
                    status=400,
                )
        tag.save()

        if old_label != tag.canonical_label:
            replace_tag_everywhere([old_label], tag.canonical_label)

        record_audit_event(
            actor,
            "UPDATE_TAG",
            tag.code,
            f"{actor.display_name} updated tag '{tag.canonical_label}'.",
        )
        return JsonResponse({"tag": tag.to_dict(), **optional_bootstrap(request, actor)})

    if request.method == "DELETE":
        label = tag.canonical_label
        code = tag.code
        tag.delete()
        if not ControlledTag.objects.filter(canonical_label__iexact=label).exists():
            replace_tag_everywhere([label], None)
        record_audit_event(
            actor,
            "DELETE_TAG",
            code,
            f"{actor.display_name} deleted tag '{label}'.",
        )
        return JsonResponse({"deleted": tag_id, **optional_bootstrap(request, actor)})

    return JsonResponse({"error": "METHOD_NOT_ALLOWED"}, status=405)


def tags_merge_view(request: HttpRequest) -> JsonResponse:
    """
    `POST /api/v1/tags/merge` `{targetId, sourceIds: [...]}`
    Rewrites every photo / person-cell / document tag from the sources to the target,
    keeps the source labels as target synonyms, and deletes the source tags.
    """
    if request.method != "POST":
        return JsonResponse({"error": "METHOD_NOT_ALLOWED"}, status=405)
    actor, err = auth_or_error(request)
    if err is not None:
        return err
    body = parse_json_body(request)
    target = ControlledTag.objects.filter(tag_id=str(body.get("targetId", ""))).first()
    if not target:
        return JsonResponse({"error": "TAG_NOT_FOUND", "message": "Choose a tag to merge into."}, status=404)
    source_ids = [str(x) for x in (body.get("sourceIds") or []) if str(x) != target.tag_id]
    sources = list(ControlledTag.objects.filter(tag_id__in=source_ids))
    if not sources:
        return JsonResponse(
            {"error": "NO_SOURCE_TAGS", "message": "Select at least one other tag to merge."},
            status=400,
        )
    counts = merge_tags(target, sources)
    record_audit_event(
        actor,
        "MERGE_TAGS",
        target.code,
        f"{actor.display_name} merged {', '.join(s.canonical_label for s in sources)} into "
        f"'{target.canonical_label}' ({counts['photos']} photo(s), {counts['docs']} document(s) updated).",
    )
    return JsonResponse({"tag": target.to_dict(), "result": counts, **optional_bootstrap(request, actor)})


def tag_groups_collection_view(request: HttpRequest) -> JsonResponse:
    ensure_archive_seeded()
    if request.method == "GET":
        return JsonResponse({"tagGroups": [g.to_dict() for g in TagGroup.objects.all()]})

    actor, err = auth_or_error(request, require_admin=True)
    if err is not None:
        return err

    if request.method == "POST":
        body = parse_json_body(request)
        label = str(body.get("label", "")).strip()
        key = (
            str(body.get("key", "")).strip().lower().replace(" ", "_")
            or label.lower().replace(" ", "_")[:48]
        )
        scope = str(body.get("scope", TagGroup.SCOPE_PERSON)).strip()
        input_mode = str(body.get("inputMode", TagGroup.INPUT_DROPDOWN_OTHER)).strip()
        allow_inline_add = bool(body.get("allowInlineAdd", True))
        sort_order = parse_int(body.get("sortOrder"), 50)

        if not label or not key:
            return JsonResponse({"error": "TAG_GROUP_LABEL_REQUIRED"}, status=400)
        if TagGroup.objects.filter(key=key).exists():
            return JsonResponse(
                {"error": "TAG_GROUP_EXISTS", "message": f"Tag group '{key}' already exists."},
                status=400,
            )

        grp = TagGroup.objects.create(
            group_id=f"GRP-{uuid.uuid4().hex[:6].upper()}",
            key=key,
            label=label,
            scope=scope if scope in (TagGroup.SCOPE_PHOTO, TagGroup.SCOPE_PERSON) else TagGroup.SCOPE_PERSON,
            input_mode=input_mode if input_mode in (TagGroup.INPUT_DROPDOWN_OTHER, TagGroup.INPUT_COMMA_TAGS) else TagGroup.INPUT_DROPDOWN_OTHER,
            allow_inline_add=allow_inline_add,
            content_types=normalize_content_types(body.get("contentTypes", [])),
            sort_order=sort_order,
        )
        record_audit_event(
            actor,
            "CREATE_TAG_GROUP",
            grp.key,
            f"Admin created tag group '{grp.label}' ({grp.key}).",
        )
        return JsonResponse(
            {"tagGroup": grp.to_dict(), **optional_bootstrap(request, actor)},
            status=201,
        )

    return JsonResponse({"error": "METHOD_NOT_ALLOWED"}, status=405)


def tag_group_detail_view(request: HttpRequest, group_id: str) -> JsonResponse:
    actor, err = auth_or_error(request, require_admin=True)
    if err is not None:
        return err

    grp = TagGroup.objects.filter(group_id=group_id).first()
    if not grp:
        return JsonResponse({"error": "TAG_GROUP_NOT_FOUND"}, status=404)

    if request.method == "PATCH":
        body = parse_json_body(request)
        if "label" in body and str(body["label"]).strip():
            grp.label = str(body["label"]).strip()
        if "allowInlineAdd" in body:
            grp.allow_inline_add = bool(body["allowInlineAdd"])
        if "sortOrder" in body:
            grp.sort_order = parse_int(body["sortOrder"], grp.sort_order)
        if "contentTypes" in body:
            grp.content_types = normalize_content_types(body["contentTypes"])
        grp.save()
        return JsonResponse({"tagGroup": grp.to_dict(), **optional_bootstrap(request, actor)})

    if request.method == "DELETE":
        key = grp.key
        grp.delete()
        record_audit_event(actor, "DELETE_TAG_GROUP", key, f"Admin deleted tag group '{key}'.")
        return JsonResponse({"deleted": group_id, **optional_bootstrap(request, actor)})

    return JsonResponse({"error": "METHOD_NOT_ALLOWED"}, status=405)


def field_configs_collection_view(request: HttpRequest) -> JsonResponse:
    ensure_archive_seeded()
    if request.method == "GET":
        return JsonResponse(
            {"fieldConfigs": [f.to_dict() for f in MetadataFieldConfig.objects.all()]}
        )

    actor, err = auth_or_error(request, require_admin=True)
    if err is not None:
        return err

    if request.method == "POST":
        body = parse_json_body(request)
        label = str(body.get("label", "")).strip()
        raw_key = str(body.get("fieldKey", "")).strip() or label.lower().replace(" ", "_")
        field_key = "".join(ch if ch.isalnum() or ch == "_" else "_" for ch in raw_key).strip("_")[:48]
        scope = str(body.get("scope", MetadataFieldConfig.SCOPE_PHOTO)).strip()
        field_type = str(body.get("fieldType", MetadataFieldConfig.TYPE_TEXT)).strip()
        tag_group_key = str(body.get("tagGroupKey", "")).strip()
        placeholder = str(body.get("placeholder", "")).strip()
        required = bool(body.get("required", False))
        visible = bool(body.get("visible", True))
        show_in_public_filter = bool(body.get("showInPublicFilter", False))
        sort_order = parse_int(body.get("sortOrder"), 150)

        if not label or not field_key:
            return JsonResponse({"error": "FIELD_LABEL_REQUIRED"}, status=400)
        if MetadataFieldConfig.objects.filter(field_key=field_key).exists():
            return JsonResponse(
                {"error": "FIELD_EXISTS", "message": f"Field '{field_key}' already exists."},
                status=400,
            )

        cfg = MetadataFieldConfig.objects.create(
            field_id=f"FLD-{uuid.uuid4().hex[:6].upper()}",
            field_key=field_key,
            label=label,
            scope=scope if scope in (MetadataFieldConfig.SCOPE_PHOTO, MetadataFieldConfig.SCOPE_PERSON_CELL) else MetadataFieldConfig.SCOPE_PHOTO,
            field_type=field_type if field_type in dict(MetadataFieldConfig.TYPE_CHOICES) else MetadataFieldConfig.TYPE_TEXT,
            tag_group_key=tag_group_key,
            placeholder=placeholder,
            required=required,
            visible=visible,
            show_in_public_filter=show_in_public_filter,
            is_core=False,
            applies_to_types=normalize_content_types(body.get("appliesToTypes", [])),
            sort_order=sort_order,
        )
        record_audit_event(
            actor,
            "CREATE_FIELD_CONFIG",
            cfg.field_key,
            f"Admin added configurable field '{cfg.label}' ({cfg.scope}:{cfg.field_key}).",
        )
        return JsonResponse(
            {"fieldConfig": cfg.to_dict(), **optional_bootstrap(request, actor)},
            status=201,
        )

    return JsonResponse({"error": "METHOD_NOT_ALLOWED"}, status=405)


def field_config_detail_view(request: HttpRequest, field_id: str) -> JsonResponse:
    actor, err = auth_or_error(request, require_admin=True)
    if err is not None:
        return err

    cfg = MetadataFieldConfig.objects.filter(field_id=field_id).first()
    if not cfg:
        return JsonResponse({"error": "FIELD_NOT_FOUND"}, status=404)

    if request.method == "PATCH":
        body = parse_json_body(request)
        if "label" in body and str(body["label"]).strip():
            cfg.label = str(body["label"]).strip()
        if "placeholder" in body:
            cfg.placeholder = str(body["placeholder"]).strip()
        if "tagGroupKey" in body:
            cfg.tag_group_key = str(body["tagGroupKey"]).strip()
        if "fieldType" in body and str(body["fieldType"]) in dict(MetadataFieldConfig.TYPE_CHOICES):
            cfg.field_type = str(body["fieldType"])
        if "required" in body:
            cfg.required = bool(body["required"])
        if "visible" in body:
            cfg.visible = bool(body["visible"])
        if "showInPublicFilter" in body:
            cfg.show_in_public_filter = bool(body["showInPublicFilter"])
        if "sortOrder" in body:
            cfg.sort_order = parse_int(body["sortOrder"], cfg.sort_order)
        if "appliesToTypes" in body:
            cfg.applies_to_types = normalize_content_types(body["appliesToTypes"])
        cfg.save()
        record_audit_event(
            actor,
            "UPDATE_FIELD_CONFIG",
            cfg.field_key,
            f"Admin updated field '{cfg.label}' (visible={cfg.visible}, required={cfg.required}).",
        )
        return JsonResponse({"fieldConfig": cfg.to_dict(), **optional_bootstrap(request, actor)})

    if request.method == "DELETE":
        if cfg.is_core:
            return JsonResponse(
                {"error": "CANNOT_DELETE_CORE_FIELD", "message": "Core fields can be hidden via visible=false instead of deleted."},
                status=400,
            )
        fkey = cfg.field_key
        cfg.delete()
        record_audit_event(actor, "DELETE_FIELD_CONFIG", fkey, f"Admin deleted custom field '{fkey}'.")
        return JsonResponse({"deleted": field_id, **optional_bootstrap(request, actor)})

    return JsonResponse({"error": "METHOD_NOT_ALLOWED"}, status=405)
