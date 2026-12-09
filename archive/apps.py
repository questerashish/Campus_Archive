from django.apps import AppConfig
from django.db import connection
from django.db.backends.signals import connection_created


def _configure_sqlite_connection(sender, connection, **kwargs) -> None:
    """Enables SQLite WAL mode and foreign key constraints for concurrent kiosk/staff workloads."""
    if getattr(connection, "vendor", "") != "sqlite":
        return
    with connection.cursor() as cursor:
        cursor.execute("PRAGMA journal_mode=WAL;")
        cursor.execute("PRAGMA synchronous=NORMAL;")
        cursor.execute("PRAGMA foreign_keys=ON;")


def verify_sqlite_integrity() -> dict:
    """Runs SQLite `PRAGMA quick_check` and returns journal mode / health status."""
    if connection.vendor != "sqlite":
        return {"vendor": connection.vendor, "ok": True, "journalMode": "n/a"}
    with connection.cursor() as cursor:
        cursor.execute("PRAGMA journal_mode;")
        jm = cursor.fetchone()
        cursor.execute("PRAGMA quick_check;")
        qc = cursor.fetchone()
    ok = bool(qc and str(qc[0]).lower() == "ok")
    return {
        "vendor": "sqlite",
        "ok": ok,
        "journalMode": str(jm[0]) if jm else "unknown",
        "quickCheck": str(qc[0]) if qc else "unknown",
    }


class ArchiveConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "archive"
    verbose_name = "MCTE Mhow CampusVault Archive"

    def ready(self) -> None:
        connection_created.connect(_configure_sqlite_connection)
