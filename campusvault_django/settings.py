"""
Django settings for CampusVault (MCTE Mhow Campus Photo Archive & Air-Gapped LAN DAM).
"""

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
os.makedirs(BASE_DIR / "data", exist_ok=True)
ARCHIVE_UPLOADS_DIR = BASE_DIR / "data" / "uploads"
os.makedirs(ARCHIVE_UPLOADS_DIR, exist_ok=True)
ARCHIVE_DOCS_DIR = BASE_DIR / "data" / "docs"
os.makedirs(ARCHIVE_DOCS_DIR, exist_ok=True)
ARCHIVE_FACE_MODELS_DIR = BASE_DIR / "data" / "models" / "face"
os.makedirs(ARCHIVE_FACE_MODELS_DIR, exist_ok=True)

SECRET_KEY = os.environ.get(
    "DJANGO_SECRET_KEY",
    "django-insecure-mcte-mhow-campusvault-offline-lan-key-2026",
)

DEBUG = os.environ.get("DJANGO_DEBUG", "true").lower() == "true"

ALLOWED_HOSTS = ["*"]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "archive.apps.ArchiveConfig",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "archive.middleware.BearerTokenCsrfBypassMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "campusvault_django.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "archive" / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "campusvault_django.wsgi.application"
ASGI_APPLICATION = "campusvault_django.asgi.application"

_DB_ENGINE = os.environ.get("DB_ENGINE", "").strip()
if _DB_ENGINE and _DB_ENGINE != "django.db.backends.sqlite3":
    DATABASES = {
        "default": {
            "ENGINE": _DB_ENGINE,
            "NAME": os.environ.get("DB_NAME", "mcte_archive"),
            "USER": os.environ.get("DB_USER", ""),
            "PASSWORD": os.environ.get("DB_PASSWORD", ""),
            "HOST": os.environ.get("DB_HOST", "127.0.0.1"),
            "PORT": os.environ.get("DB_PORT", ""),
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "data" / "campusvault_django.sqlite3",
            "OPTIONS": {
                "timeout": 20,
            },
        }
    }

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATICFILES_DIRS = [
    BASE_DIR / "src" / "assets",
    BASE_DIR / "archive" / "static",
]
STATIC_ROOT = BASE_DIR / "staticfiles"

X_FRAME_OPTIONS = "SAMEORIGIN"
SECURE_CONTENT_TYPE_NOSNIFF = True
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
DATA_UPLOAD_MAX_MEMORY_SIZE = 52428800  # 50 MB for high-resolution photo uploads + OCR
