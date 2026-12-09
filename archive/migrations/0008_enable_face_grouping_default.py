# Enables default on-demand face recognition & tagging in Admin settings with default institutional consent.

from django.db import migrations


def enable_face_grouping_default(apps, schema_editor) -> None:
    AiConsentRecord = apps.get_model("archive", "AiConsentRecord")
    AiCapabilityConfig = apps.get_model("archive", "AiCapabilityConfig")

    if not AiConsentRecord.objects.filter(biometric_allowed=True).exists():
        AiConsentRecord.objects.get_or_create(
            consent_id="CNS-MCTE-DEFAULT",
            defaults={
                "collection_name": "*",
                "purpose": "On-demand offline staff face recognition & roll tagging",
                "approved_by": "admin",
                "license_terms": "Internal institutional archive curation only",
                "retention_days": 365,
                "biometric_allowed": True,
                "active": True,
                "expires_at": "",
            },
        )

    cap = AiCapabilityConfig.objects.filter(capability_key="face_grouping").first()
    if cap and not cap.enabled and not cap.institutional_approval_ref:
        cap.enabled = True
        cap.allowed_collections = ["*"]
        cap.institutional_approval_ref = "MCTE-ARCH-DEFAULT-01"
        cap.save(update_fields=["enabled", "allowed_collections", "institutional_approval_ref"])


class Migration(migrations.Migration):

    dependencies = [
        ("archive", "0007_foreignkeys_and_indexing_status"),
    ]

    operations = [
        migrations.RunPython(enable_face_grouping_default, migrations.RunPython.noop),
    ]
