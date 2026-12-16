from django.db import migrations


def add_course_group(apps, schema_editor):
    """Courses get their own tag group (like Faculty / Wing) so admins can keep a master list."""
    TagGroup = apps.get_model("archive", "TagGroup")
    if not TagGroup.objects.exists():
        return  # fresh database: the normal seed (services.INITIAL_TAG_GROUPS) creates it with the others
    if TagGroup.objects.filter(key="course").exists():
        return
    TagGroup.objects.create(
        group_id="GRP-COURSE",
        key="course",
        content_types=[],
        label="Course",
        scope="photo",
        input_mode="dropdown_with_other",
        allow_inline_add=True,
        sort_order=6,
    )


def remove_course_group(apps, schema_editor):
    TagGroup = apps.get_model("archive", "TagGroup")
    TagGroup.objects.filter(key="course", group_id="GRP-COURSE").delete()


class Migration(migrations.Migration):

    dependencies = [
        ("archive", "0010_default_wing_fccew"),
    ]

    operations = [
        migrations.RunPython(add_course_group, remove_course_group),
    ]
