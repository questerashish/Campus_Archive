# MCTE Digital Archive

Offline photo and institutional knowledge archive for the **Military College of Telecommunication Engineering (MCTE), Mhow (MP)**. Built with **Django 5.1.9 ORM + SQLite (WAL & FTS5)**, a **multi-threaded WSGI server**, an **Express streaming HTTP gateway (`0.0.0.0:3000 -> 127.0.0.1:8001`)**, cross-platform **RapidOCR (ONNX)**, local **Ollama** LLMs & embeddings, and opt-in **OpenCV YuNet + SFace** facial recognition.

**100% air-gapped capable at runtime**: zero external internet CDNs, remote fonts, cloud AI calls, or telemetry.

---

## System Architecture

```mermaid
flowchart LR
    Visitor["Kiosk / Staff Browser"] -->|HTTP + multipart / JSON| Gateway["Express Streaming Gateway\n(server.ts :3000)"]
    Gateway -->|"/static/*, /src/assets/*"| Static["Local Static Assets\n(CSS, Modular JS, Local Fonts)"]
    Gateway -->|"req.pipe() / proxyRes.pipe()"| WSGI["Concurrent WSGI Runner\n(campusvault_django/wsgi_server.py :8001)\nWaitress or ThreadingWSGIServer"]
    WSGI --> Middleware["BearerTokenCsrfBypassMiddleware\n+ Django CsrfViewMiddleware"]
    Middleware --> Views["Modular Views Package\n(archive/views/*)"]
    Views --> ORM["Django ORM\n(SQLite WAL + FTS5 / Portable SQL)"]
    Views --> Disk["Persistent File Storage\n(data/uploads/, data/docs/)"]
    Views --> Workers["ThreadPoolExecutor\n(archive/tasks.py)"]
    Views --> AI["Local Offline AI Engines\n(RapidOCR, PyPDF/DOCX/PPTX/XLSX,\nOllama 127.0.0.1:11434, YuNet+SFace)"]
    Workers --> ORM
```

### Design Principles

- **Streaming End-to-End I/O**: `server.ts` pipes HTTP requests and responses without JSON-buffering payloads, and `archive/views/storage.py` writes `multipart/form-data` uploads incrementally while computing SHA-256 checksums.
- **SQL-Portable ORM**: Zero raw SQLite queries in business logic; SQLite WAL mode (`PRAGMA journal_mode=WAL`) and `FTS5` search indexes are guarded behind `connection.vendor == "sqlite"` so the database can migrate to PostgreSQL or MySQL via `.env` cleanly.
- **Strict Two-Role RBAC + Public Kiosk**:
  - **Public Visitors**: Browse landing hero, carousels, photo catalog, public Knowledge Archive documents, deep search, and lightbox/document reader with no login.
  - **Archive Manager (`archive_manager`)**: Upload photos (single/bulk) and documents (single/bulk), run OCR/LLM extraction, edit metadata/tags/visibility, and review opt-in face detections.
  - **Admin (`admin`)**: Everything above plus managing `archive_manager` accounts, modular `TagGroup`s & `MetadataFieldConfig`s, local Ollama model selection, consent records, and biometric purges.

---

## Codebase Structure

```text
mcte_arch/
├── server.ts                          # Express streaming proxy (:3000 -> :8001), static hosting & Ollama startup probe
├── manage.py                          # Django CLI entrypoint (prepends .python_packages/)
├── install.sh / install.ps1           # 100% offline installers with SQLite backup & PRAGMA quick_check
├── run.sh / run.bat                   # Launchers supporting --kiosk fullscreen Chrome/Chromium mode
├── requirements.txt / package.json    # Pinned offline Python and Node dependencies
├── scripts/prepare_offline_bundle.sh  # Downloads offline_wheels/ & npm_cache/ once on a connected host
│
├── campusvault_django/
│   ├── settings.py                    # Env-driven DATABASES (SQLite default / Postgres/MySQL), CSRF & static paths
│   ├── urls.py                        # Root URL routing including /django-admin/
│   └── wsgi_server.py                 # Waitress (if installed) or multi-threaded stdlib ThreadingWSGIServer (:8001)
│
├── archive/
│   ├── apps.py                        # SQLite WAL + foreign_keys=ON signal hook & PRAGMA quick_check helper
│   ├── admin.py                       # Django Admin registrations (biometric vectors excluded)
│   ├── middleware.py                  # Enforces Django CSRF on cookie-only mutations; exempts explicit Bearer tokens
│   ├── models.py                      # 14 Django ORM models across photos, documents, taxonomy, AI & audit logs
│   ├── services.py                    # Idempotent archive seeding & audit logging (zero fake/dummy photos)
│   ├── search_index.py                # Optional SQLite FTS5 BM25 + snippet() virtual tables with ORM fallback
│   ├── tasks.py                       # ThreadPoolExecutor worker for non-blocking chunk & embedding indexing
│   ├── ocr_llm.py                     # RapidOCR ONNX + Tesseract fallback + plaque parser + Ollama structured extraction
│   ├── doc_extractor.py               # PDF/DOCX/DOC/ODT/RTF/PPTX/XLSX/TXT extractor + RapidOCR PDF fallback + Ollama discovery
│   ├── face_recognition.py            # Offline OpenCV YuNet face detection + SFace 128-D cosine similarity matching
│   ├── ai_gateway.py                  # AI provider health checks, consent enforcement & review job adapters
│   ├── urls.py                        # REST & asset endpoints (/api/v1/*, /uploads/*, /docs/*, /)
│   ├── migrations/                    # 0001..0007 schema & lossless ForeignKey migrations
│   │
│   ├── views/
│   │   ├── __init__.py                # Clean view exports for archive/urls.py
│   │   ├── common.py                  # SessionStore auth, CSRF validation helper, RBAC decorators, compact bootstrap
│   │   ├── storage.py                 # Unified persist_asset, rename_tagged_asset, cleanup_orphaned_asset, serve_asset_response
│   │   ├── auth.py                    # /api/v1/auth/*, /api/v1/users*, /api/v1/health, /api/v1/bootstrap
│   │   ├── photos.py                  # Photo CRUD, named roll normalization, FTS5 photo search, /api/v1/photos/analyze
│   │   ├── docs.py                    # Knowledge Document CRUD, FTS5 + semantic search, /api/v1/docs/analyze & /docs/*
│   │   ├── taxonomy.py                # Categories, TagGroups, ControlledTags & MetadataFieldConfigs
│   │   └── ai.py                      # AI gateway, providers, capabilities, consents, jobs & face tagging
│   │
│   ├── static/archive/
│   │   ├── portal.css                 # Responsive light-green/sandstone kiosk stylesheet
│   │   └── js/
│   │       ├── core.js                # Global state, CSRF/Bearer headers, login/logout, applyBootstrap, view switcher
│   │       ├── photos.js              # Carousels, cross-photo search, single/bulk upload, OCR, named roll editor, lightbox
│   │       ├── docs.js                # Knowledge Archive search, streaming FormData upload, PDF viewer & slide reader
│   │       ├── taxonomy_admin.js      # Category, tag, tag-group, dynamic field config & user admin controls
│   │       ├── ai_faces.js            # Ollama model picker, AI capability toggles, consents & face tagging modal
│   │       └── init.js                # Initial render & session restoration
│   │
│   ├── templates/archive/
│   │   ├── portal.html                # 35-line compositional shell
│   │   └── partials/*.html            # Modular UI fragments & modals
│   │
│   └── tests/                         # Split Django test suite (20 tests covering E2E, security, OCR, docs, AI & FKs)
│       ├── base.py
│       ├── test_auth_rbac.py
│       ├── test_photos_search.py
│       ├── test_ocr_llm.py
│       ├── test_docs_knowledge.py
│       ├── test_ai_biometric.py
│       └── test_security.py
│
├── src/assets/                        # Local fonts (local-fonts.css + Material Symbols), campus plates
└── data/                              # Persistent runtime storage (gitignored binaries/DB backups)
    ├── campusvault_django.sqlite3     # SQLite database (WAL mode)
    ├── uploads/                       # Photo uploads renamed <Tag>_<Month>.<ext>
    ├── docs/                          # Document uploads renamed <Tag>_<Month>.<ext>
    ├── models/face/                   # Offline YuNet & SFace ONNX weights
    └── backups/                       # Verified SQLite hot backups from install.sh
```

---

## Database Schema & SQL Migration Portability

### Core Models & Relationships (`archive/models.py`)

| Group | Models | Purpose & Key Relations |
|---|---|---|
| **Photos & Biometrics** | `MediaResource`, `DetectedFaceRecord` | Stores photos, `named_roll` JSON cells, dynamic `custom_metadata`, and opt-in 128-D face records (`DetectedFaceRecord.photo` -> FK `CASCADE` to `MediaResource`) |
| **Knowledge Archive** | `KnowledgeDocument`, `KnowledgeChunk` | Stores PDF/Office/Text metadata, `visibility` (`public` vs `staff_only`), `indexing_status`, and extracted per-page/slide text + embeddings (`KnowledgeChunk.doc` -> FK `CASCADE` to `KnowledgeDocument`) |
| **Taxonomy & Schema** | `PhotoCategory`, `TagGroup`, `ControlledTag`, `MetadataFieldConfig` | Drives configurable dropdowns, `+ Other` inline persistence, and Admin-defined photo/person fields |
| **Access & Auditing** | `CampusUser`, `AuditEventRecord`, `django_session` | Two-role RBAC (`admin`, `archive_manager`), PBKDF2 password hashes, immutable audit log, DB-backed sessions |
| **AI Governance** | `AiProviderRegistry`, `AiCapabilityConfig`, `AiConsentRecord`, `AiInferenceJob` | Provider health, Admin-configured Ollama `model_adapter`, opt-in biometric consent, inference jobs (`AiInferenceJob.resource` -> FK `CASCADE` to `MediaResource`) |

### Migrating from SQLite to PostgreSQL / MySQL Later

1. Set database environment variables in `.env` (SQLite remains the default when `DB_ENGINE` is omitted):
   ```dotenv
   DB_ENGINE="django.db.backends.postgresql"
   DB_NAME="mcte_archive"
   DB_USER="mcte_user"
   DB_PASSWORD="strong-password"
   DB_HOST="127.0.0.1"
   DB_PORT="5432"
   ```
2. Install the offline Python DB driver (`psycopg` or `mysqlclient`).
3. Create schema & transfer existing data cleanly via Django's DB-agnostic serializer:
   ```bash
   python3 manage.py dumpdata --natural-foreign --natural-primary archive > archive_export.json
   python3 manage.py migrate --noinput
   python3 manage.py loaddata archive_export.json
   ```
   Binary files inside `data/uploads/` and `data/docs/` remain intact.

---

## Security Controls

- **CSRF Protection**: `BearerTokenCsrfBypassMiddleware` in [archive/middleware.py](file:///Users/akay/Downloads/mcte_arch/archive/middleware.py) exempts only non-ambient `Authorization: Bearer` headers and login/logout; cookie-only `POST`/`PATCH`/`DELETE` requests require a valid `X-CSRFToken`.
- **DB-Backed Sessions**: No process-local session dict; active status and logout revocations take effect immediately across worker threads via `django_session`.
- **Upload & Path Traversal Safety**: Strict allowlists (`IMAGE_EXTENSIONS` and `SUPPORTED_DOC_EXTENSIONS`, blocking `.html`/`.svg`/`.js`/executables), `Path.is_relative_to(...)` bounds on `/uploads/`, `/docs/`, and `/src/assets/`, `X-Content-Type-Options: nosniff`, and sanitized `escapeHtml()`/`escapeJsAttr()` + `safeImageUrl()`/`safeDocUrl()` rendering in UI JS.
- **Visibility Isolation**: `KnowledgeDocument.visibility == "staff_only"` items are omitted from unauthenticated `/api/v1/bootstrap` & `/api/v1/docs` queries and return `401 Unauthorized` on `/api/v1/docs/<id>` and `/docs/<file>`.
- **Biometric Opt-In & Privacy**: Facial recognition is off by default, gated by explicit collection consent + institutional approval reference, and raw 128-D embeddings are excluded from public payloads and Django Admin.

---

## Key REST Endpoints ([archive/urls.py](file:///Users/akay/Downloads/mcte_arch/archive/urls.py))

- **System & Auth**: `GET /api/v1/health`, `GET /api/v1/bootstrap`, `POST /api/v1/auth/login`, `POST /api/v1/auth/logout`, `GET /api/v1/auth/me`
- **Photos**: `GET/POST /api/v1/photos`, `POST /api/v1/photos/analyze`, `GET/PATCH/DELETE /api/v1/photos/<photo_id>`, `GET /uploads/<path>`
- **Knowledge Documents**: `GET/POST /api/v1/docs`, `POST /api/v1/docs/analyze`, `GET/PATCH/DELETE /api/v1/docs/<doc_id>`, `GET /docs/<path>`
- **Taxonomy & Schema**: `/api/v1/categories*`, `/api/v1/tags*`, `/api/v1/tag-groups*`, `/api/v1/field-configs*`
- **Users & Audit**: `/api/v1/users*` (Admin), `GET /api/v1/audit`
- **AI Gateway & Biometrics**: `/api/v1/ai/ollama-models`, `/api/v1/ai/providers*`, `/api/v1/ai/capabilities/<cap_key>`, `/api/v1/ai/consents*`, `/api/v1/ai/jobs*`, `/api/v1/ai/photos/<photo_id>/recognize-faces`, `/api/v1/ai/faces/<face_id>/confirm`, `POST /api/v1/ai/faces/purge`

---

## External & Pre-Downloaded Offline Dependencies

### External Host Prerequisites (Installed on Target Machine)

| Dependency | Required? | Purpose & Notes |
|---|---|---|
| **Python 3.10+** (tested `3.12.7`) with `sqlite3` (FTS5 enabled) & `pip` | Required | Runs Django ORM, Waitress/Threading WSGI, RapidOCR, document parsers, and face matching |
| **Node.js 18+** & **npm** (tested `v26.7.0` / `npm 11.19.0`) | Required | Runs the Express streaming gateway (`server.ts` via `tsx`) and TypeScript checks |
| **Ollama** (`ollama` binary + `~/.ollama/models`) | Optional (Recommended) | Enables offline local LLM metadata/tag extraction (`gemma2:2b`, `qwen2:1.5b`, `gemma4:latest`) and semantic vector search (`nomic-embed-text:latest`); falls back cleanly to deterministic parsing if omitted |
| **Tesseract OCR** (`tesseract` binary) | Optional | Secondary OCR fallback alongside bundled RapidOCR ONNX |
| **macOS `textutil`** (`/usr/bin/textutil`) | Optional (Built-in on macOS) | Extracts legacy binary `.doc` / `.rtf` files; Linux/Windows fall back to raw text scanning unless converted to `.docx` |
| **Google Chrome / Chromium** | Optional | Required only when launching fullscreen kiosk mode (`./run.sh --kiosk`) |

> **Platform Note on Binary Wheels**: `offline_wheels/` contains compiled Python wheels matching the workstation OS/architecture used when running the offline bundler (`macosx_arm64` on macOS Apple Silicon, or `win_amd64` on 64-bit Windows). When deploying to a **Windows PC** offline, run `powershell -ExecutionPolicy Bypass -File scripts\prepare_offline_bundle.ps1` once on an internet-connected Windows PC (and copy the folder + `%USERPROFILE%\.ollama` if using Ollama) before transferring to the air-gapped Windows host.

### Pre-Downloaded Offline Assets Already in Workspace

- **`offline_wheels/` (`90 MB`, 23 wheels)**: Full wheel cache for [requirements.txt](file:///Users/akay/Downloads/mcte_arch/requirements.txt) (`Django==5.1.9`, `waitress`, `rapidocr-onnxruntime`, `onnxruntime`, `opencv-python`, `pillow`, `pypdf`, `python-docx`, `openpyxl`, `numpy`, `lxml`, `pyclipper`, `shapely`, `PyYAML`, etc.).
- **`.python_packages/` (`67 MB`)**: Locally unpacked runtime libraries ready without polluting system Python.
- **`npm_cache/` (`16 MB`) & `node_modules/` (`49 MB`)**: Lean offline Node/Express/tsx/TypeScript package cache (89 packages; zero cloud SDKs).
- **`data/models/face/` (`38 MB`)**: Offline OpenCV YuNet (`face_detection_yunet_2023mar.onnx`) and SFace (`face_recognition_sface_2021dec.onnx`) weights.
- **`src/assets/fonts/` (`4.1 MB`)**: Self-hosted `local-fonts.css` and `.woff2` webfont / Material Symbols files.

---

## Offline Installation & Running

### 1. Prepare Air-Gapped Bundle (On Connected Machine Only)

```bash
chmod +x install.sh run.sh scripts/prepare_offline_bundle.sh
./scripts/prepare_offline_bundle.sh
ollama pull gemma2:2b            # Optional text/metadata model
ollama pull nomic-embed-text     # Optional semantic document search embeddings
```

Copy the project directory (plus `~/.ollama` if using Ollama) to the offline target host.

### 2. Install & Verify Completely Offline

**macOS / Linux:**
```bash
./install.sh          # Offline wheels + .env + SQLite hot backup (PRAGMA quick_check) + migrate + seed
./install.sh --test   # Also runs node --check on all JS modules, tsc --noEmit, and 20 Django tests
./install.sh --run    # Install and immediately start the server
```

**Windows (PowerShell):**
```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1
powershell -ExecutionPolicy Bypass -File .\install.ps1 -Test
powershell -ExecutionPolicy Bypass -File .\install.ps1 -Run -Kiosk
```

### 3. Run Anytime

**macOS / Linux:**
```bash
./run.sh          # Starts Ollama (if installed), WSGI backend (:8001), Express gateway (:3000)
./run.sh --kiosk  # Launches Chromium/Google Chrome in fullscreen --kiosk mode
```

**Windows (CMD or PowerShell):**
```cmd
.\run.bat          # Starts Ollama (if installed), WSGI backend (:8001), Express gateway (:3000)
.\run.bat --kiosk  # Launches Chrome or Microsoft Edge in fullscreen --kiosk mode
```

---

## Default Staff Accounts

> Seeded cleanly with **0 dummy photos/documents**. Change default passwords via `/django-admin/` or **Manage Archive Managers** before LAN deployment.

| Role | Username | Password | Scope |
|---|---|---|---|
| **Admin** | `admin` | `admin123` | Users, modular schema/tag groups, Ollama model config, consents, biometric purge, curation |
| **Archive Manager** | `manager` | `manager123` | Single/bulk photo & document uploads, OCR/LLM extraction, metadata/tags editing, face confirmation |
| **Archive Manager** | `manager2` | `manager123` | Secondary curator account |

---

## Verification Commands

```bash
./install.sh --test
./node_modules/.bin/tsc --noEmit
python3 manage.py check
python3 manage.py test archive -v 2
```
