"""
Django Management Command (`python3 manage.py seed_campusvault`)
Seeds the Django SQLite database (`data/campusvault_django.sqlite3`) with MCTE Mhow
Admin and Archive Manager accounts, photo categories, tags, and archival plates.
"""

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand
from archive.models import CampusUser, ControlledTag, MediaResource, PhotoCategory
from archive.services import ensure_archive_seeded


class Command(BaseCommand):
    help = (
        "Seeds initial MCTE Mhow Archive tables when empty (preserves existing data). "
        "Pass --reset ONLY to wipe and re-seed all tables."
    )

    def add_arguments(self, parser) -> None:
        parser.add_argument(
            "--reset",
            action="store_true",
            help="Wipe existing database tables and re-seed initial defaults.",
        )

    def handle(self, *args, **options) -> None:
        force_reset = bool(options.get("reset"))
        ensure_archive_seeded(force_reset=force_reset)
        if not User.objects.filter(username="admin").exists():
            User.objects.create_superuser("admin", "admin@mcte.campus.local", "admin123")
        action_label = "Reset & seeded" if force_reset else "Verified"
        self.stdout.write(
            self.style.SUCCESS(
                f"{action_label} Django ORM: {MediaResource.objects.count()} photos, "
                f"{CampusUser.objects.count()} users (admin + archive_manager), "
                f"{PhotoCategory.objects.count()} categories, "
                f"{ControlledTag.objects.count()} tags."
            )
        )
