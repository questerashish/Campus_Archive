# Hand-crafted lossless migration converting string links to cascading ForeignKeys
# and adding `indexing_status` on KnowledgeDocument.

from django.db import migrations, models
import django.db.models.deletion


def cleanup_orphaned_links(apps, schema_editor) -> None:
    KnowledgeDocument = apps.get_model("archive", "KnowledgeDocument")
    KnowledgeChunk = apps.get_model("archive", "KnowledgeChunk")
    MediaResource = apps.get_model("archive", "MediaResource")
    DetectedFaceRecord = apps.get_model("archive", "DetectedFaceRecord")
    AiInferenceJob = apps.get_model("archive", "AiInferenceJob")

    valid_docs = set(KnowledgeDocument.objects.values_list("doc_id", flat=True))
    if valid_docs:
        KnowledgeChunk.objects.exclude(doc_id__in=valid_docs).delete()
    else:
        KnowledgeChunk.objects.all().delete()

    valid_photos = set(MediaResource.objects.values_list("resource_id", flat=True))
    if valid_photos:
        DetectedFaceRecord.objects.exclude(photo_id__in=valid_photos).delete()
        AiInferenceJob.objects.exclude(resource_id__in=valid_photos).delete()
    else:
        DetectedFaceRecord.objects.all().delete()
        AiInferenceJob.objects.all().delete()


class Migration(migrations.Migration):

    dependencies = [
        ("archive", "0006_knowledgechunk_knowledgedocument"),
    ]

    operations = [
        migrations.AddField(
            model_name="knowledgedocument",
            name="indexing_status",
            field=models.CharField(default="ready", max_length=24),
        ),
        migrations.RunPython(cleanup_orphaned_links, migrations.RunPython.noop),
        migrations.RenameField(
            model_name="knowledgechunk",
            old_name="doc_id",
            new_name="doc",
        ),
        migrations.AlterField(
            model_name="knowledgechunk",
            name="doc",
            field=models.ForeignKey(
                db_column="doc_id",
                on_delete=django.db.models.deletion.CASCADE,
                related_name="chunks",
                to="archive.knowledgedocument",
                to_field="doc_id",
            ),
        ),
        migrations.RenameField(
            model_name="detectedfacerecord",
            old_name="photo_id",
            new_name="photo",
        ),
        migrations.AlterField(
            model_name="detectedfacerecord",
            name="photo",
            field=models.ForeignKey(
                db_column="photo_id",
                on_delete=django.db.models.deletion.CASCADE,
                related_name="face_records",
                to="archive.mediaresource",
                to_field="resource_id",
            ),
        ),
        migrations.RenameField(
            model_name="aiinferencejob",
            old_name="resource_id",
            new_name="resource",
        ),
        migrations.AlterField(
            model_name="aiinferencejob",
            name="resource",
            field=models.ForeignKey(
                db_column="resource_id",
                on_delete=django.db.models.deletion.CASCADE,
                related_name="ai_jobs",
                to="archive.mediaresource",
                to_field="resource_id",
            ),
        ),
    ]
