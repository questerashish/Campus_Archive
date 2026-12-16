# MCTE Digital Archive (CampusVault) — Technical Handover & Developer Guide

**Project Location:** `Campus_Archive/` (inside `Archive_Project/`)  
**Target Domain:** Offline Photo, Event Video & Institutional Knowledge Archive for the **Military College of Telecommunication Engineering (MCTE), Mhow (MP)**  
**Runtime Guarantee:** **100% air-gapped capable** — zero external CDNs, remote fonts, cloud AI calls, or telemetry at runtime.

---

## Table of Contents

1. [Workspace Layout & Companion Assets](#1-workspace-layout--companion-assets)
2. [System Architecture & Request Lifecycle](#2-system-architecture--request-lifecycle)
3. [Complete Codebase Structure](#3-complete-codebase-structure)
4. [All URLs, Links, Views & Modals](#4-all-urls-links-views--modals)
5. [Complete REST API Reference](#5-complete-rest-api-reference)
6. [Detailed Feature Documentation](#6-detailed-feature-documentation)
7. [Database Schema, Migrations & Portability](#7-database-schema-migrations--portability)
8. [Where to Change in Code (Developer Cookbook)](#8-where-to-change-in-code-developer-cookbook)
9. [Environment Variables, Installation & Operations](#9-environment-variables-installation--operations)
10. [Security Controls, Backups & Verification](#10-security-controls-backups--verification)

---

## 1. Workspace Layout & Companion Assets

| Path | Purpose | Notes |
|---|---|---|
| `Campus_Archive/` | Main git-tracked application repository | Django 5.1.9 + Express streaming gateway + offline AI/OCR/face assets |
| `YO_BACKUP/` | Standalone raw photo backup folder (`150` `.JPG` files) | Outside the web app; archival source backup, not served directly by Django |

---

## 2. System Architecture & Request Lifecycle

```mermaid
flowchart LR
    Browser["Kiosk / Staff Browser"] -->|"HTTP :3000"| Gateway["Express Streaming Gateway\n(server.ts :3000)"]
    Gateway -->|"/src/assets, /static, /public"| Static["Local Static Assets\n(CSS, Modular JS, WOFF2 Fonts)"]
    Gateway -->|"req.pipe() / proxyRes.pipe()"| WSGI["Concurrent WSGI Server\n(campusvault_django/wsgi_server.py :8001)\nWaitress or ThreadingWSGIServer"]
    WSGI --> MW["BearerTokenCsrfBypassMiddleware\n+ Django CsrfViewMiddleware"]
    MW --> URLs["campusvault_django/urls.py\n-> archive/urls.py"]
    URLs --> Views["Modular Views Package\n(archive/views/*)"]
    Views --> DB["Django ORM\n(data/campusvault_django.sqlite3 WAL + FTS5)"]
    Views --> Disk["Local Storage\n(data/uploads/, data/docs/, data/doc_previews/)"]
    Views --> Bg["Background Workers\n(archive/ocr_queue.py, archive/tasks.py)"]
    Views --> AI["Local Offline AI\n(RapidOCR ONNX, Tesseract, Ollama :11434,\nOpenCV YuNet+SFace, Pillow/OpenCV Enhance)"]
```

### Runtime Ports & Processes

| Component | Default Bind | Entrypoint | Responsibility |
|---|---|---|---|
| **Express Streaming Gateway** | `0.0.0.0:3000` (`PORT`) | `server.ts` (via `scripts/start_prod.mjs` or `npm run dev`) | Serves `/src/assets`, `/static`, `/public`; auto-probes/starts Ollama; spawns & proxies all dynamic/API/media routes to Django (`180s` upstream timeout, retries startup `15` times at `250ms`); adds `X-Content-Type-Options: nosniff` and `Referrer-Policy: no-referrer`. |
| **Django WSGI Backend** | `127.0.0.1:8001` (`DJANGO_HOST`, `DJANGO_PORT`) | `campusvault_django/wsgi_server.py` | Runs `migrate --noinput` first (from `server.ts`), then serves Django via **Waitress** (`threads=8`, `max_request_body_size=2_300_000_000` bytes ≈ 2.1 GB for event videos) or falls back to stdlib `ThreadingWSGIServer`. |
| **Local Ollama Daemon** *(optional)* | `127.0.0.1:11434` (`OLLAMA_HOST`) | `ollama serve` | Provides offline LLM JSON extraction (`gemma2:2b`, `qwen2`, etc.) and semantic embeddings (`nomic-embed-text`). All features degrade gracefully to deterministic parsers if absent. |
| **Background Photo OCR Queue** | In-process daemon thread (`mcte-photo-ocr-queue`) | `archive/ocr_queue.py` | Processes bulk-uploaded photos sequentially; state is persisted inside `MediaResource.custom_metadata["ocrQueue"]` so interrupted jobs resume after restart. |
| **Background Doc Indexer** | `ThreadPoolExecutor(max_workers=2)` | `archive/tasks.py` | Extracts text chunks and optional embeddings asynchronously for documents `>= 350 KB` (inline for smaller files and `:memory:` test DBs). |

---

## 3. Complete Codebase Structure

### 3.1 Root & Launchers (`Campus_Archive/`)

| File / Folder | Purpose |
|---|---|
| `server.ts` | Express gateway (:3000 -> :8001), static file mounts, Python/venv resolution, Ollama probe, child process supervision |
| `manage.py` | Django CLI entrypoint; prepends `.python_packages/` and loads `.env` |
| `package.json` / `package-lock.json` | Node scripts (`dev`, `start`, `build`, `lint`, `test`) and dependencies (`express`, `dotenv`, `tsx`, `typescript`) |
| `requirements.txt` | Pinned offline Python packages (`Django==5.1.9`, `waitress`, `rapidocr-onnxruntime==1.4.4`, `onnxruntime`, `opencv-python`, `pillow`, `pypdf`, `python-docx`, `openpyxl`, `numpy`, etc.) |
| `tsconfig.json` | TypeScript config (`tsc --noEmit` lint check) |
| `.env` / `.env.example` | Runtime environment variables (`DJANGO_SECRET_KEY`, `DJANGO_DEBUG`, `OLLAMA_HOST`, optional `PORT`, `DB_*`) |
| `install.ps1` / `install.sh` | 100% offline installers (Windows & macOS/Linux): installs wheels from `offline_wheels/` into `.python_packages/`, installs `node_modules` from `npm_cache/`, generates `.env`, hot-backs up SQLite DB with `PRAGMA quick_check`, migrates, seeds, verifies OCR/face models, and optionally runs tests or launches kiosk |
| `run.bat` / `run.sh` | Runtime launchers supporting `--kiosk` (launches Chrome or Edge in fullscreen `--kiosk` mode once `/api/v1/health` returns `200`) |
| `README.md` | High-level project overview |
| `docs/AI_MODEL_SELECTION_AND_WORKFLOW.md` | Companion spec on offline AI models, face weights checksums, and biometric consent workflow |
| `docs/HANDOVER_DOCUMENTATION.md` | This handover document |

### 3.2 `scripts/` (Windows Operations & Bundling)

| File | Purpose |
|---|---|
| `scripts/archive_server.ps1` | PowerShell controller used by desktop shortcuts (`-Action Start \| Restart \| Open`, optional `-NoBrowser`); safely targets only processes bound to `PORT`/`DJANGO_PORT` belonging to this folder |
| `scripts/start_server_boot.ps1` | Headless startup script (checks if port `3000` is free, rotates `data/logs/server.log` at 10 MB, launches `node scripts/start_prod.mjs` hidden) |
| `scripts/start_server_hidden.vbs` | VBScript wrapper to invoke `start_server_boot.ps1` with zero console window flash |
| `scripts/start_prod.mjs` | Runs `server.ts` via `tsx/cli` with `NODE_ENV=production` |
| `scripts/py_run.mjs` | Cross-platform Node wrapper that prepends `.python_packages/` and executes `python` / `py -3` / `python3` |
| `scripts/prepare_offline_bundle.ps1` / `.sh` | Online pre-bundler that downloads Python wheels into `offline_wheels/` and warms `npm_cache/` |
| `scripts/icons/*.ico` | Windows shortcut icons (`archive_start.ico`, `archive_restart.ico`, `archive_open.ico`) |

### 3.3 `campusvault_django/` (Django Project Config)

| File | Purpose |
|---|---|
| `campusvault_django/settings.py` | Paths (`BASE_DIR`, `ARCHIVE_UPLOADS_DIR`, `ARCHIVE_DOCS_DIR`, `ARCHIVE_FACE_MODELS_DIR`), env-driven `DATABASES` (SQLite default with `timeout: 20`, or PostgreSQL/MySQL via `DB_ENGINE`), `MIDDLEWARE`, `STATICFILES_DIRS`, `DATA_UPLOAD_MAX_MEMORY_SIZE = 50 MB`, cookie security flags |
| `campusvault_django/urls.py` | Root URL conf: `/django-admin/` -> Django Admin, `""` -> `include("archive.urls")` |
| `campusvault_django/wsgi_server.py` | Multi-threaded WSGI runner (`Waitress` with 2.3 GB body limit, or `ThreadingWSGIServer`) |
| `campusvault_django/wsgi.py` / `asgi.py` | Standard Django WSGI/ASGI application callables |

### 3.4 `archive/` (Core Django App)

| File | Purpose |
|---|---|
| `archive/apps.py` | `ArchiveConfig.ready()` connects `connection_created` to `_configure_sqlite_connection` (`WAL`, `synchronous=NORMAL`, `foreign_keys=ON`); provides `verify_sqlite_integrity()` |
| `archive/middleware.py` | `BearerTokenCsrfBypassMiddleware`: skips Django CSRF only for explicit `Authorization: Bearer <token>` headers and `/api/v1/auth/login` + `/api/v1/auth/logout`; cookie mutations still require `X-CSRFToken` |
| `archive/models.py` | All 15 Django ORM models (`CampusUser`, `PhotoCategory`, `TagGroup`, `ControlledTag`, `MetadataFieldConfig`, `MediaResource`, `AuditEventRecord`, `AiProviderRegistry`, `AiCapabilityConfig`, `AiConsentRecord`, `AiInferenceJob`, `DetectedFaceRecord`, `KnowledgeDocument`, `KnowledgeChunk`, `ArchiveSettings`) |
| `archive/admin.py` | Django Admin registrations for all models (`DetectedFaceRecordAdmin` explicitly excludes `embedding`) |
| `archive/services.py` | `ensure_archive_seeded()`, `record_audit_event()`, `utc_now_iso()`, `compute_sha256()`, and initial seed definitions (`INITIAL_CATEGORIES`, `INITIAL_TAG_GROUPS`, `INITIAL_FIELD_CONFIGS`, `INITIAL_TAGS`) |
| `archive/curation.py` | Validated `ArchiveSettings` schema/updates, upload size guards, publish status helpers, tag usage counters, tag rename/merge propagation across photos & docs, unique auto-incrementing `accession_id` generator |
| `archive/search_index.py` | SQLite FTS5 virtual tables (`archive_docs_fts`, `archive_photos_fts`) with `unicode61` tokenizer, BM25 ranking & `snippet()`, guarded behind `connection.vendor == "sqlite"` |
| `archive/ocr_llm.py` | Offline OCR (`RapidOCR` ONNX primary -> `Tesseract` CLI -> macOS Vision), MCTE plaque text cleaner, rank-boundary named-roll parser, Ollama JSON extraction + context-correction pass, deterministic fallback parser |
| `archive/ocr_queue.py` | Persistent background OCR worker thread for bulk photo uploads (`custom_metadata["ocrQueue"]`) |
| `archive/doc_extractor.py` | Multi-format text chunk extraction (`.pdf` via `pypdf` + RapidOCR fallback on scanned pages, `.docx`, `.doc`, `.odt`, `.rtf`, `.pptx`, `.ppt`, `.xlsx`, `.xls`, `.csv`, `.txt`, `.md`, image scans) + Ollama model discovery & `compute_text_embedding` |
| `archive/doc_preview.py` | In-site offline document viewer renderer: LibreOffice PDF conversion (if installed) or pure-Python HTML renderers for `.docx`, `.pptx` (positioned slides), `.xlsx`, `.csv`, `.odt`, `.rtf`, `.txt`/`.md`, and scanned images, with an LRU cache (`_CACHE_MAX = 12`) |
| `archive/photo_enhance.py` | Offline Pillow + OpenCV CLAHE/denoising/Lanczos 2x upscaling engine with 5 presets (`archival_restore`, `clarity`, `fade_repair`, `upscale_2x`, `bw_crisp`) |
| `archive/face_recognition.py` | Offline OpenCV YuNet (`face_detection_yunet_2023mar.onnx`) + SFace (`face_recognition_sface_2021dec.onnx`) 128-D L2-normalized cosine matching & anonymous `Cluster-XX` grouping |
| `archive/ai_gateway.py` | Default AI providers/capabilities/consents seeding, `validate_internal_endpoint()` (blocks non-LAN/non-localhost URLs), provider health checks, job adapter execution (`ocr`, `text_metadata`, `exact_duplicate`, `near_duplicate` dHash, `face_grouping`) |
| `archive/tasks.py` | Background `ThreadPoolExecutor` for document chunking & semantic embedding indexing |
| `archive/management/commands/seed_campusvault.py` | `python manage.py seed_campusvault [--reset]` CLI command |
| `archive/urls.py` | All web, media, and `/api/v1/*` URL routes |

### 3.5 `archive/views/` (Modular Views Package)

| File | Responsibilities |
|---|---|
| `archive/views/__init__.py` | Re-exports all view callables for `archive/urls.py` |
| `archive/views/common.py` | `SessionStore` auth (`cv_session` cookie + `Bearer`), `_StrictCookieCsrfCheck`, `@require_staff` / `@require_admin` decorators, `parse_request_payload` (JSON & multipart), `build_bootstrap_payload()`, `optional_bootstrap()` (`?compact=1`) |
| `archive/views/auth.py` | `/api/v1/health`, `/api/v1/bootstrap`, login (with per-username rate limit: 8 failures / 15 min -> HTTP `429`), logout, `/api/v1/auth/me`, Admin user CRUD, audit log |
| `archive/views/storage.py` | Unified `persist_asset`, `rename_tagged_asset`, `cleanup_orphaned_asset`, Windows-safe `unlink_when_free`, HTTP Range byte-serving (`serve_asset_response`), allowlists (`IMAGE_EXTENSIONS`, `VIDEO_EXTENSIONS`, `DOC_MIME_TO_EXT`) |
| `archive/views/photos.py` | Portal HTML rendering, `/src/assets/*` & `/uploads/*` serving, `/api/v1/photos/analyze`, photo CRUD + cross-photo/named-roll search, `rescan-ocr`, `enhance` |
| `archive/views/photo_edit.py` | `POST /api/v1/photos/<id>/crop` (auto-detect photo inside plaque, crop & preserve `originalImageUrl`, restore original), `GET /api/v1/people`, `POST /api/v1/people/rename`, `GET/POST /api/v1/photos/ocr-queue` |
| `archive/views/videos.py` | `POST /api/v1/videos` (streams up to `2048 MB`, extracts JPEG poster via OpenCV at ~1s or builds fallback card, stores `media_type="video"` with zero AI/OCR) |
| `archive/views/docs.py` | `/docs/*` serving (visibility + status gated), `/api/v1/ai/ollama-models`, `/api/v1/docs/analyze`, doc CRUD + FTS5/semantic search, `/preview` & `/preview.pdf`, `rescan` |
| `archive/views/taxonomy.py` | `PhotoCategory` CRUD (cycle prevention), `ControlledTag` CRUD, bulk tag import (`POST /api/v1/tags/bulk`), synonym-aware dedupe, `POST /api/v1/tags/merge`, `TagGroup` CRUD, `MetadataFieldConfig` CRUD |
| `archive/views/curation.py` | `GET/PATCH /api/v1/settings`, `PATCH /api/v1/auth/me/screen-options`, `POST /api/v1/bulk` (max 500 items; max 25 for `rescan_ocr`) |
| `archive/views/ai.py` | AI model catalogue, providers, health checks, capabilities, consents, inference job queue & review, per-photo face recognition, confirmation (syncing into `named_roll`), and biometric purge |

### 3.6 `archive/templates/archive/` & `archive/static/archive/`

| File | Purpose |
|---|---|
| `templates/archive/portal.html` | Single-page compositional shell embedding `#django-bootstrap-data` JSON and loading all partials + JS modules |
| `templates/archive/partials/kiosk_rail.html` | Collapsible left icon rail (`#nav-*` buttons with role-based visibility) |
| `templates/archive/partials/login_modal.html` | Staff sign-in dialog |
| `templates/archive/partials/modals.html` | Photo lightbox, Edit Photo modal, Crop overlay, Document Reader/Edit modal, Face Recognition & Tagging modal |
| `templates/archive/partials/view_*.html` | 12 view panels: `carousel` (includes `#view-landing`), `search`, `archive`, `docs`, `upload`, `manage`, `taxonomy`, `users`, `schema`, `enhance`, `settings`, `ai` |
| `static/archive/portal.css` | Complete responsive styling (`~91 KB`) |
| `static/archive/js/core.js` | Global `STATE`, CSRF/Bearer `authHeaders()`, XSS helpers (`escapeHtml`, `escapeJsAttr`, `safeImageUrl`), `applyBootstrap()`, `switchView()`, `renderGalleryGrid()`, `fetchWithServerRetry()`, `+ Other` inline tag prompts |
| `static/archive/js/photos.js` | Carousels, zoom/swipe, archive filters & search suggestions, photo cards, lightbox, Named Roll editor, single & bulk photo upload, edit modal |
| `static/archive/js/docs.js` | Knowledge Archive search, filters, single & bulk doc upload, indexing status polling, in-site document preview & chunk reader, doc edit/rescan |
| `static/archive/js/manage.js` | Manage Console (Photos/Docs tabs, Draft/Pending/Published/Trash tabs, list/grid toggle, Quick Edit, bulk action bar) |
| `static/archive/js/curation.js` | Status badges, pagination, Screen Options, category tree & tag table + duplicate finder/merge, Settings tabs, Fullscreen carousel viewer, Named Roll drag-and-drop & keyboard reorder, Crop tool, People Database tab, Background OCR Queue poller |
| `static/archive/js/search.js` | Universal Cross-Archive Search (Course Photos, Event Photos, Documents, facet filters, grouped headers, carousel scrolling) |
| `static/archive/js/course_pack.js` | Upload-by-Course workspace: course/batch selection, course photo bulk upload with background OCR, event photos/videos upload (up to 2048 MB), and multi-format document upload |
| `static/archive/js/roll_table.js` | Named-roll inline Table editor (`Sitting` / `Standing 1` / `Standing 2` rows, dirty-row highlighting, `Ctrl+S` save-in-place, Table/Cards mode toggle) |
| `static/archive/js/enhance.js` | Admin Photo Enhance panel (live CSS filter preview + server OpenCV/Pillow render + replace/copy save) |
| `static/archive/js/taxonomy_admin.js` | Category/Tag creation & live duplicate checking, TagGroup & MetadataFieldConfig builders, `Show When` rules, Admin Archive Manager user management |
| `static/archive/js/ai_faces.js` | AI Providers, Capabilities, Consents, Job Queue, Ollama model picker, Face Tagging modal & bounding-box overlays |
| `static/archive/js/init.js` | Initial `renderRollEditor('up')`, `applyBootstrap(STATE)`, and `restoreSessionIfNeeded()` |

### 3.7 `archive/tests/`, `src/assets/`, & `data/`

- **Tests (`archive/tests/`):** `base.py`, `test_auth_rbac.py`, `test_photos_search.py`, `test_ocr_llm.py`, `test_docs_knowledge.py`, `test_ai_biometric.py`, `test_curation.py`, `test_security.py`.
- **Bundled Static Assets (`src/assets/`):** `fonts/local-fonts.css` + 13 `.woff2` font files (including Material Symbols Outlined) + 3 heritage campus fallback images (`archive_campus_arch_1975_*.jpg`, `archive_radio_drill_1968_*.jpg`, `archive_satcom_wing_2004_*.jpg`).
- **Runtime Data (`data/`):**
  - `data/campusvault_django.sqlite3` (`-shm`, `-wal`) — Live SQLite WAL database
  - `data/uploads/` — Uploaded photos, crops, video files, and `_poster.jpg` frames
  - `data/docs/` — Uploaded documents
  - `data/doc_previews/` — Cached LibreOffice-converted PDFs (outside public `/docs/` mount)
  - `data/models/face/` — `face_detection_yunet_2023mar.onnx` (`0.22 MB`) & `face_recognition_sface_2021dec.onnx` (`36.90 MB`)
  - `data/backups/` — Verified SQLite hot backups from `install.ps1`/`install.sh`
  - `data/logs/` — `server.log` & `server.prev.log` from Windows boot launcher

---

## 4. All URLs, Links, Views & Modals

### 4.1 Entry & Static URLs

| URL | Target | Access |
|---|---|---|
| `http://localhost:3000/` (or `/django/`) | Main Kiosk & Staff Portal (`portal.html`) | Public |
| `http://localhost:3000/django-admin/` | Built-in Django Admin Console | Django Superuser / Staff |
| `http://localhost:3000/uploads/<filename>` | Uploaded photos, crops, videos & video posters (supports HTTP `Range` for video seeking) | Public for non-restricted assets (`nosniff`) |
| `http://localhost:3000/docs/<filename>` | Knowledge Archive documents | Public if `visibility="public"` & `status="published"`; otherwise `401` unless authenticated |
| `http://localhost:3000/src/assets/<path>` | Self-hosted fonts (`local-fonts.css`, `.woff2`) & fallback campus plates | Public |
| `http://localhost:3000/static/<path>` | CSS (`portal.css`) & modular JS (`archive/static/archive/js/*`) | Public |

### 4.2 Single-Page UI Views (`switchView(viewName)` in `core.js`)

| `viewName` | Rail Button ID | Template Partial | Role Required | Features Inside View |
|---|---|---|---|---|
| `carousel` | `#nav-carousel` | `view_carousel.html` | Public | `#view-landing` hero, Courses & Events auto-advancing carousels, zoom/pan, fullscreen viewer trigger, search/filter bar |
| `search` | `#nav-search` | `view_search.html` | Public | Universal Search across Course Photos, Event Photos & Knowledge Docs, facet filters, grouped sorting |
| `archive` | `#nav-archive` | `view_archive.html` | Public (Staff sees status filter) | Paginated All Photos & Videos grid, multi-facet filters, tag chips |
| `docs` | `#nav-docs` | `view_docs.html` | Public (Staff sees upload & `staff_only`) | Knowledge Archive grid, topic/tag filters, FTS5 + semantic search, single/bulk upload drawer, reader modal trigger |
| `upload` | `#nav-upload` | `view_upload.html` | Staff (`archive_manager` / `admin`) | Mode switcher: Course Photo, Event Photo, Event Video, Single/Bulk Document; OCR Scan & Fill; Named Roll editor; Bulk Queue with Background OCR option |
| `manage` | `#nav-manage` | `view_manage.html` | Staff | WordPress-style Manage Console: Photos/Docs tabs, status tabs (`Published`/`Draft`/`Pending`/`Trash`), Screen Options drawer, Quick Edit, Bulk Actions, **People Database** sub-tab |
| `taxonomy` | `#nav-taxonomy` | `view_taxonomy.html` | Staff | Hierarchical Categories editor, Controlled Tags table, Bulk Import, Duplicate Tag Finder & Merge |
| `ai` | `#nav-ai` | `view_ai.html` | Staff (toggles/consents/purge: Admin) | Offline AI Catalogue, Local Ollama model picker, Provider health checks, Capability toggles, Biometric Consents, AI Review Job Queue, Purge Face Embeddings |
| `users` | `#nav-users` | `view_users.html` | **Admin only** | Create, activate/deactivate, reset password, and delete `archive_manager` accounts |
| `schema` | `#nav-schema` | `view_schema.html` | **Admin only** | Create/delete `TagGroup`s and `MetadataFieldConfig`s, toggle visibility/required/public-filter, configure `"Show When"` content-type rules |
| `enhance` | `#nav-enhance` | `view_enhance.html` | **Admin only** | Select photo, apply presets or adjust sliders (brightness, contrast, sharpness, color, denoise, autoContrast, grayscale, 2x upscale), preview & save (Replace or Copy) |
| `settings` | `#nav-settings` | `view_settings.html` | **Admin only** | 4-tab global settings: General, Media & Naming (filename tokens + max upload MB + enhance preset), Reading & Kiosk, AI & OCR |

---

## 5. Complete REST API Reference

All routes are defined in [archive/urls.py](file:///c:/Users/IT/Desktop/Archive_Project/Campus_Archive/archive/urls.py). Authentication accepts either the HttpOnly `cv_session` cookie (requires `X-CSRFToken` on mutations) or `Authorization: Bearer <sessionToken>`.

### 5.1 System, Auth, Users & Audit

| Method & Endpoint | Auth | View Function | Purpose |
|---|---|---|---|
| `GET /api/v1/health` | Public | `auth.health_view` | DB `PRAGMA quick_check` status, model counts, resumes OCR worker, sets CSRF cookie |
| `GET /api/v1/bootstrap` | Public / Auth | `auth.bootstrap_view` | Full initial state (public gets published photos & public docs; staff/admin get drafts, AI, users, settings, tag usage) |
| `POST /api/v1/auth/login` | Public | `auth.auth_login_view` | Validates username/password (throttled after 8 failures / 15 min), returns `sessionToken`, `csrfToken`, `user`, `bootstrap` |
| `POST /api/v1/auth/logout` | Any | `auth.auth_logout_view` | Revokes session from `django_session` and clears cookie |
| `GET /api/v1/auth/me` | Staff | `auth.auth_me_view` | Current authenticated user (`401` if unauthenticated) |
| `PATCH /api/v1/auth/me/screen-options` | Staff | `curation.screen_options_view` | Saves per-user `columns`, `perPage` (6–200), `viewMode` (`list`/`grid`) for `manage`/`docs`/`gallery` |
| `GET /api/v1/audit` | Staff | `auth.audit_log_view` | Latest 50 `AuditEventRecord` entries |
| `GET, POST /api/v1/users` | **Admin** | `auth.users_collection_view` | List all users; create `archive_manager` |
| `PATCH, DELETE /api/v1/users/<username>` | **Admin** | `auth.user_detail_view` | Update `displayName`, `department`, `active`, `password`, or delete manager |

### 5.2 Photos, Videos, Editing, People & OCR Queue

| Method & Endpoint | Auth | View Function | Purpose |
|---|---|---|---|
| `GET /api/v1/photos` | Public / Staff | `photos.photos_collection_view` | Filter by `q`, `category`, `wing`, `course`, `batch`, `month`, `year`, `tag`, `person`, `role`, `appointment`, `faculty`, `status` (SQLite FTS5 + ORM) |
| `POST /api/v1/photos` | Staff | `photos.photos_collection_view` | Create photo (multipart `file` or base64 `imageUrl`); auto-renames file; optional `ocrQueue=true` |
| `POST /api/v1/photos/analyze` | Staff | `photos.analyze_photo_view` | Runs RapidOCR + Ollama/deterministic extraction on uploaded file or imageUrl; suggests free `accessionId` |
| `GET, PATCH, DELETE /api/v1/photos/<photo_id>` | GET: Public (published) / Staff; PATCH/DELETE: Staff | `photos.photo_detail_view` | Read, update metadata/namedRoll/tags/status/image (auto-renames file), or delete (cascades faces/jobs & orphaned disk file) |
| `POST /api/v1/photos/<photo_id>/rescan-ocr` | Staff | `photos.photo_rescan_ocr_view` | Re-runs OCR + LLM on saved photo (`apply=true` persists extracted fields; rejects videos with `NOT_FOR_VIDEO`) |
| `POST /api/v1/photos/<photo_id>/enhance` | **Admin** | `photos.photo_enhance_view` | Preview (`apply=false`) or save (`apply=true`, `mode=replace\|copy`) enhanced image |
| `POST /api/v1/photos/<photo_id>/crop` | Staff | `photo_edit.photo_crop_view` | `{"detect":true}` suggests photo area inside plaque; `{"x","y","w","h"}` crops & backs up `originalImageUrl`; `{"restore":true}` restores original |
| `GET /api/v1/people` | Staff | `photo_edit.people_collection_view` | Aggregated People database across all non-trashed photos' `named_roll` |
| `POST /api/v1/people/rename` | Staff | `photo_edit.people_rename_view` | Renames or merges `names[]` -> `to` (with optional `appointment`/`role`) across all photos + FTS5 |
| `GET, POST /api/v1/photos/ocr-queue` | Staff | `photo_edit.ocr_queue_view` | `GET` queue progress (`?batch=&ids=`); `POST` `{"action": "retry_failed" \| "cancel", "batch"?}` |
| `POST /api/v1/videos` | Staff | `videos.videos_collection_view` | Multipart upload of event video (max `2048 MB`), generates poster frame, saves `media_type="video"` |

### 5.3 Knowledge Archive & Documents

| Method & Endpoint | Auth | View Function | Purpose |
|---|---|---|---|
| `GET, POST /api/v1/docs` | GET: Public (`public` + `published`) / Staff; POST: Staff | `docs.docs_collection_view` | Search (`q`, `docType`, `wing`, `course`, `batch`, `month`, `year`, `tag`, `visibility`, `status`, `semantic=true`) or upload document (multipart or base64) |
| `POST /api/v1/docs/analyze` | Staff | `docs.analyze_doc_view` | Extracts preview text & suggests title/docType/author/course/summary/tags via Ollama or rules |
| `GET, PATCH, DELETE /api/v1/docs/<doc_id>` | GET: visibility-gated; PATCH/DELETE: Staff | `docs.doc_detail_view` | Fetch doc + chunks, update metadata/visibility/status (renames file), or delete |
| `GET /api/v1/docs/<doc_id>/preview` | Visibility-gated | `docs.doc_preview_view` | Returns `{kind:"pdf", url, converted}` or `{kind:"html", html, note}` for in-site viewing |
| `GET /api/v1/docs/<doc_id>/preview.pdf` | Visibility-gated | `docs.doc_preview_pdf_view` | Streams LibreOffice-converted PDF stored in `data/doc_previews/` |
| `POST /api/v1/docs/<doc_id>/rescan` | Staff | `docs.doc_rescan_view` | Re-extracts chunks, FTS5, embeddings, and re-runs LLM field extraction |
| `GET /api/v1/ai/ollama-models` | Staff | `docs.ai_ollama_models_view` | Lists locally installed Ollama models from `OLLAMA_HOST/api/tags` |

### 5.4 Taxonomy, Dynamic Schema, Settings & Bulk Actions

| Method & Endpoint | Auth | View Function | Purpose |
|---|---|---|---|
| `GET, POST /api/v1/categories` | GET: Public; POST: Staff | `taxonomy.categories_collection_view` | List/create categories (supports hierarchical `parentId`) |
| `PATCH, DELETE /api/v1/categories/<category_id>` | Staff | `taxonomy.category_detail_view` | Update (with cycle check) or delete category |
| `GET, POST /api/v1/tags` | GET: Public; POST: Staff | `taxonomy.tags_collection_view` | List/create controlled tags (synonym/punctuation dedupe) |
| `POST /api/v1/tags/bulk` | Staff | `taxonomy.tags_bulk_view` | Bulk import newline/comma tag labels into a `groupKey` |
| `PATCH, DELETE /api/v1/tags/<tag_id>` | Staff | `taxonomy.tag_detail_view` | Rename (propagates across all photos/people/docs), edit synonyms/contentTypes, or delete |
| `POST /api/v1/tags/merge` | Staff | `taxonomy.tags_merge_view` | Merge `sourceIds[]` into `targetId`, recording old labels as synonyms and updating all items |
| `GET, POST /api/v1/tag-groups` | GET: Public; POST: **Admin** | `taxonomy.tag_groups_collection_view` | List/create modular tag groups |
| `PATCH, DELETE /api/v1/tag-groups/<group_id>` | **Admin** | `taxonomy.tag_group_detail_view` | Update/delete tag group |
| `GET, POST /api/v1/field-configs` | GET: Public; POST: **Admin** | `taxonomy.field_configs_collection_view` | List/create custom photo or person-cell metadata fields |
| `PATCH, DELETE /api/v1/field-configs/<field_id>` | **Admin** | `taxonomy.field_config_detail_view` | Toggle `visible`, `required`, `showInPublicFilter`, `appliesToTypes`, or delete |
| `GET, PATCH /api/v1/settings` | GET: Public; PATCH: **Admin** | `curation.settings_view` | Read/update global `ArchiveSettings` singleton + `activeTextModel` |
| `POST /api/v1/bulk` | Staff | `curation.bulk_action_view` | Bulk `add_tags`, `remove_tags`, `set_category`, `set_visibility`, `set_status`, `trash`, `restore`, `delete_permanently`, `rescan_ocr` |

### 5.5 AI Gateway & Facial Recognition

| Method & Endpoint | Auth | View Function | Purpose |
|---|---|---|---|
| `GET /api/v1/ai/catalogue` | Staff | `ai.ai_catalogue_view` | Verified offline engines & candidate model shortlist |
| `GET, POST /api/v1/ai/providers` | GET: Staff; POST: **Admin** | `ai.ai_providers_collection_view` | List/register local or internal LAN AI providers (`validate_internal_endpoint`) |
| `POST /api/v1/ai/providers/<provider_id>/health` | Staff | `ai.ai_provider_health_view` | Probe provider health (RapidOCR, CPU hash, Face ONNX, Ollama, LAN HTTP) |
| `PATCH /api/v1/ai/providers/<provider_id>` | **Admin** | `ai.ai_provider_detail_view` | Enable/disable or update provider |
| `GET /api/v1/ai/capabilities` | Staff | `ai.ai_capabilities_collection_view` | List AI capabilities |
| `PATCH /api/v1/ai/capabilities/<cap_key>` | **Admin** | `ai.ai_capability_detail_view` | Enable/disable capability (biometric requires consent + approval ref), change `modelAdapter` / `similarityThreshold` |
| `GET, POST /api/v1/ai/consents` | Staff (POST: **Admin**) | `ai.ai_consents_collection_view` | List/create opt-in collection consent records |
| `POST /api/v1/ai/consents/<consent_id>/revoke` | **Admin** | `ai.ai_consent_revoke_view` | Revoke consent (auto-disables `face_grouping` if no active biometric consents remain) |
| `GET, POST /api/v1/ai/jobs` | Staff | `ai.ai_jobs_collection_view` | List/submit AI inference jobs (`ocr`, `text_metadata`, `exact_duplicate`, `near_duplicate`, `face_grouping`, etc.) |
| `POST /api/v1/ai/jobs/<job_id>/review` | Staff | `ai.ai_job_review_view` | Approve/reject job output (optionally applying suggested fields to photo) |
| `POST /api/v1/ai/jobs/<job_id>/cancel` | Staff | `ai.ai_job_cancel_view` | Cancel job |
| `DELETE /api/v1/ai/jobs/<job_id>` | Staff | `ai.ai_job_detail_view` | Scrub/remove job output |
| `GET /api/v1/ai/photos/<photo_id>/faces` | Staff | `ai.ai_photo_faces_view` | List `DetectedFaceRecord`s (without raw 128-D embeddings) |
| `POST /api/v1/ai/photos/<photo_id>/recognize-faces` | Staff | `ai.ai_photo_recognize_faces_view` | Run YuNet + SFace detection/matching on photo |
| `POST /api/v1/ai/faces/<face_id>/confirm` | Staff | `ai.ai_face_confirm_view` | Confirm (`confirmedName`, `role`, `targetRow`) or reject face; syncs into `named_roll` and updates pending matches |
| `DELETE /api/v1/ai/faces/<face_id>` | Staff | `ai.ai_face_detail_view` | Delete a face record |
| `POST /api/v1/ai/faces/purge` | **Admin** | `ai.ai_faces_purge_view` | Delete all (or `unconfirmedOnly`) biometric face records and scrub biometric job payloads |

---

## 6. Detailed Feature Documentation

### 6.1 Authentication, Roles & Brute-Force Protection
- **Strictly Two Roles** (`CampusUser` in `archive/models.py`):
  - `admin`: Full access including `archive_manager` accounts, `TagGroup` & `MetadataFieldConfig` schema, global `ArchiveSettings`, photo enhancement, AI capability toggles, consents, and biometric purge.
  - `archive_manager`: Upload photos/videos/documents, run OCR/LLM, edit metadata/tags/categories, crop photos, manage People DB, run face recognition & confirm tags, manage status workflow.
- **Sessions & CSRF:** Login creates a 7-day DB-backed `SessionStore` entry (`django_session`) returned both as an `HttpOnly` cookie (`cv_session`) and a Bearer `sessionToken` (`localStorage.mcte_cv_token`). Cookie-only mutations must send `X-CSRFToken`.
- **Login Throttling** (`archive/views/auth.py`): Per-username in-memory sliding window (`LOGIN_MAX_FAILURES = 8`, `LOGIN_WINDOW_SECONDS = 900`). Exceeding 8 failures returns HTTP `429` with `Retry-After`.

### 6.2 Photos, Event Videos & Non-Destructive Crop
- **Course vs Event Split:** `photo_content_type()` in `archive/models.py` (and `isCoursePhoto()` in `core.js`) classifies categories containing `"course"`, `"lab"`, or matching `{"course portrait", "laboratory & instruction", "satcom & engineering"}` as `course_photo`; all others are `event_photo`.
- **Automatic Asset Renaming:** `persist_asset()` and `rename_tagged_asset()` in `archive/views/storage.py` rename files on disk using `ArchiveSettings.rename_pattern` (default `{tag1}_{tag2}_{month}`, supporting `{tag1}`, `{tag2}`, `{month}`, `{year}`, `{accession}`), adding `_2`, `_3` suffixes on collision and avoiding Windows reserved device names (`CON`, `PRN`, etc.).
- **Event Videos (`archive/views/videos.py`):** Supports `.mp4`, `.m4v`, `.webm`, `.mov`, `.mkv`, `.avi`, `.wmv`, `.3gp`, `.mpg`, `.mpeg` up to `2048 MB`. OpenCV extracts a JPEG poster frame at ~1s (with PIL fallback) so videos render seamlessly in carousels/galleries, while `media_type="video"` blocks all OCR/LLM/face/enhance actions with `NOT_FOR_VIDEO`. `/uploads/*` serves HTTP `206 Partial Content` ranges for video scrubbing.
- **Crop Tool (`archive/views/photo_edit.py`):** `detect_photo_region()` uses RapidOCR text bounding intervals + pixel standard-deviation border trimming to suggest the photograph area inside a plaque scan. Cropping preserves the first original path inside `custom_metadata["originalImageUrl"]` so staff can restore the uncropped image anytime.

### 6.3 Named Roll & People Database
- **Named Roll Structure:** `MediaResource.named_roll` holds `{"sitting": [...], "standing1": [...], "standing2": [...]}`. Each entry stores `name`, `role` (`Staff`/`Student`), `appointment`, `faculty`, `personTags`, and `custom`.
- **UI Reordering:** `curation.js` supports drag-and-drop and keyboard reordering across rows (`sitting` / `standing1` / `standing2`).
- **People Database (`#view-manage` -> People tab):** `GET /api/v1/people` aggregates people across non-trashed photos normalized by `person_key()`. Staff can find near-duplicate names (`findSimilarPeople()` in `curation.js`) and rename/merge across every photo atomically via `POST /api/v1/people/rename`.

### 6.4 Offline OCR, Plaque Parsing & Background OCR Queue
- **OCR Cascade (`archive/ocr_llm.py`):**
  1. **RapidOCR ONNX** (`rapidocr-onnxruntime 1.4.4`, cross-platform primary)
  2. **Tesseract CLI** (`tesseract`, secondary fallback)
  3. **macOS Vision** (`VNRecognizeTextRequest`, optional on macOS)
- **Structured Extraction:** Cleans MCTE plaque noise, splits rank-prefixed names, detects wing/faculty/course/batch/date, and queries local **Ollama** (`_ollama_generate_json`) when available—with strict context-correction guards that fix OCR typos on names without inventing absent people, courses, or dates. Falls back to deterministic parsing if Ollama is offline.
- **Background Queue (`archive/ocr_queue.py`):** Bulk photo uploads can save immediately as `draft` with `ocrQueue=true`. The background worker processes oldest-first without overwriting fields edited by staff in the meantime.

### 6.5 Knowledge Document Archive & In-Site Previews
- **Supported Formats (`archive/doc_extractor.py`):** `pdf`, `docx`, `doc`, `pptx`, `ppt`, `xlsx`, `xls`, `csv`, `txt`, `md`, `rtf`, `odt`, and scanned images (`jpg`, `jpeg`, `png`, `gif`, `bmp`, `webp`, `tif`, `tiff`).
- **Chunking & Search:** Extracts per-page/slide/sheet `KnowledgeChunk` rows, indexes them in SQLite `archive_docs_fts` (`BM25` + snippets), and optionally computes Ollama embeddings when `semantic_search` is enabled.
- **Visibility Isolation:** `staff_only` or non-`published` docs are excluded from unauthenticated `/api/v1/bootstrap` & `/api/v1/docs` and return `401` on `/api/v1/docs/<id>`, `/preview`, `/preview.pdf`, and `/docs/<file>`.
- **In-Site Preview (`archive/doc_preview.py`):** Native PDFs open inline; Office docs use LibreOffice PDF conversion if `soffice`/`libreoffice` is installed on PATH, or fall back to pure-Python HTML renderers (preserving `.pptx` slide geometry, `.docx` tables/images, `.xlsx`/`.csv` tables, and image scans).

### 6.6 Publish Workflow, Settings, Screen Options & Bulk Actions
- **Statuses:** `draft`, `pending`, `published`, `trash` (new items cannot start in `trash`; `delete_permanently` only deletes items already in `trash`).
- **Settings Singleton (`ArchiveSettings`):** Controls `siteTitle`, `defaultWing`, `defaultLocation`, `defaultYear`, `renamePattern`, `maxUploadMb` (1–1024 MB), `defaultEnhancePreset`, `carouselAutoplay`, `carouselIntervalMs`, `defaultZoomMode`, `itemsPerPage`, `defaultDocVisibility`, `autoOcrOnUpload`, `autoTagAuthorCourse`, `defaultPostStatus`, `bulkUploadStatus`, plus `activeTextModel`.

### 6.7 Taxonomy & Dynamic Schema (`Show When` Rules)
- **Hierarchical Categories (`PhotoCategory`):** Supports `parentId` with cycle prevention and multi-category assignment on photos.
- **Controlled Tags & Tag Groups (`TagGroup`, `ControlledTag`):** Supports `photo` and `person` scopes, `dropdown_with_other` vs `comma_tags`, `appliesToRole` (`Staff`/`Student`), `synonyms`, punctuation/case-insensitive deduplication, and `merge_tags()` propagation across all photos, named-roll cells, and documents.
- **Dynamic Fields (`MetadataFieldConfig`):** Admin can add custom fields to Photo forms or Person cells and restrict visibility by content type (`course_photo`, `event_photo`, `document`, or `*`).

### 6.8 Photo Enhancement & Biometric Face Recognition
- **Photo Enhance (`archive/photo_enhance.py`):** 5 presets (`archival_restore`, `clarity`, `fade_repair`, `upscale_2x`, `bw_crisp`) using Pillow `ImageEnhance` + OpenCV `fastNlMeansDenoisingColored` + LAB `CLAHE` + Lanczos 2x upscaling (capped at 4096 px).
- **Face Recognition (`archive/face_recognition.py`):** Uses bundled YuNet + SFace ONNX weights in `data/models/face/`. Requires `face_grouping` enabled, `institutional_approval_ref`, and an active `AiConsentRecord` (`biometric_allowed=True`). Matches against human-confirmed faces only (default cosine `similarity_threshold = 0.38`) and groups unknowns as `Cluster-XX`. Raw 128-D embeddings never leave the server.

---

## 7. Database Schema, Migrations & Portability

### 7.1 Django ORM Models (`archive/models.py`)

| Model | Key Fields & Relations |
|---|---|
| `CampusUser` | `user_id`, `username` (unique), `role` (`admin` \| `archive_manager`), PBKDF2 `password_hash`, `screen_options` JSON |
| `PhotoCategory` | `category_id`, `code`, `name`, `slug`, `parent_id`, `wing` |
| `TagGroup` | `group_id`, `key`, `label`, `scope` (`photo` \| `person`), `input_mode`, `content_types` JSON, `sort_order` |
| `ControlledTag` | `tag_id`, `namespace`, `group_key`, `applies_to_role`, `code`, `canonical_label`, `content_types` JSON, `synonyms` JSON |
| `MetadataFieldConfig` | `field_id`, `field_key`, `scope` (`photo` \| `person_cell`), `field_type`, `tag_group_key`, `visible`, `required`, `show_in_public_filter`, `is_core`, `applies_to_types` JSON |
| `MediaResource` | `resource_id`, `accession_id`, `title`, `image_url`, `category`, `categories` JSON, `year`, `decade`, `wing`, `course_name`, `batch_number`, `status`, `tags` JSON, `named_roll` JSON, `custom_metadata` JSON, `media_type` (`image`\|`video`), `media_url`, `duration_sec` |
| `DetectedFaceRecord` | `face_id`, FK `photo` -> `MediaResource` (`CASCADE`), `bbox` JSON, `embedding` JSON (server-only), `cluster_label`, `suggested_name`, `confirmed_name`, `status` |
| `KnowledgeDocument` | `doc_id`, `accession_id`, `title`, `doc_type`, `author`, `wing`, `course_name`, `batch_number`, `visibility` (`public`\|`staff_only`), `indexing_status`, `status`, `file_url`, `file_ext`, `page_count`, `tags` JSON |
| `KnowledgeChunk` | FK `doc` -> `KnowledgeDocument` (`CASCADE`), `chunk_index`, `location_label`, `content`, `embedding` JSON |
| `AuditEventRecord` | `audit_id`, `timestamp`, `actor_username`, `actor_role`, `action`, `target_id`, `details` |
| `AiProviderRegistry` | `provider_id`, `adapter_type`, `endpoint_url`, `model_version`, `enabled`, `health_status` |
| `AiCapabilityConfig` | `capability_key`, `is_biometric`, `enabled`, `provider_id`, `model_adapter`, `allowed_collections`, `consent_required`, `institutional_approval_ref`, `similarity_threshold` |
| `AiConsentRecord` | `consent_id`, `collection_name`, `purpose`, `approved_by`, `retention_days`, `biometric_allowed`, `active` |
| `AiInferenceJob` | `job_id`, FK `resource` -> `MediaResource` (`CASCADE`), `capability_key`, `status`, `is_biometric`, `suggested_payload` JSON |
| `ArchiveSettings` | Singleton (`settings_id="default"`) storing global site, media naming, kiosk, and OCR settings |

### 7.2 Migrations (`archive/migrations/`)

- `0001_initial` – Base tables (`CampusUser`, `PhotoCategory`, `ControlledTag`, `MediaResource`, `AuditEventRecord`)
- `0002_metadatafieldconfig_taggroup_and_more` – Modular `TagGroup`, `MetadataFieldConfig`, `custom_metadata`
- `0003_mediaresource_batch_number_and_more` – `course_name`, `batch_number`, `capture_month`, `categories`
- `0004`–`0005` – AI Gateway models & `DetectedFaceRecord`
- `0006`–`0007` – `KnowledgeDocument`, `KnowledgeChunk`, cascading `ForeignKey`s, `indexing_status`
- `0008_enable_face_grouping_default` – Default `face_grouping` + `CNS-MCTE-DEFAULT` consent migration
- `0009_wordpress_curation` – `ArchiveSettings`, `status`/`trashed_at`, `screen_options`, `content_types`
- `0010_default_wing_fccew` – Sets default wing to `Faculty of Combat Communication & Electronic Warfare (FCC&EW)`
- `0011_course_tag_group` – Adds `course` `TagGroup`
- `0012_media_video` – Adds `media_type`, `media_url`, `duration_sec` to `MediaResource`

### 7.3 Switching SQLite to PostgreSQL / MySQL

1. Install the offline Python driver (`psycopg` or `mysqlclient`).
2. Add `DB_ENGINE`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT` to `.env`.
3. Transfer data with Django's DB-agnostic serializer:
   ```bash
   python manage.py dumpdata --natural-foreign --natural-primary archive > archive_export.json
   python manage.py migrate --noinput
   python manage.py loaddata archive_export.json
   ```
   (`archive/search_index.py` and `archive/apps.py` automatically skip SQLite-only `PRAGMA` and `FTS5` code when `connection.vendor != "sqlite"`.)

---

## 8. Where to Change in Code (Developer Cookbook)

| What You Want to Change | Exact File(s) & Symbol(s) to Edit |
|---|---|
| **Change server ports (`3000` / `8001`) or proxy timeouts** | `.env` (`PORT`, `DJANGO_PORT`), `server.ts` (`PORT`, `DJANGO_BACKEND_PORT`, `timeout: 180000`), `scripts/archive_server.ps1`, `scripts/start_server_boot.ps1`, `run.bat` |
| **Change default seeded accounts, categories, tag groups, or core fields** | `archive/services.py` (`INITIAL_CATEGORIES`, `INITIAL_TAG_GROUPS`, `INITIAL_FIELD_CONFIGS`, `INITIAL_TAGS`, `ensure_archive_seeded`); update `INITIAL_PROVIDERS` / `INITIAL_CAPABILITIES` in `archive/ai_gateway.py` |
| **Add a new UI tab / view** | 1) Create `archive/templates/archive/partials/view_<name>.html`; 2) Include it in `portal.html`; 3) Add rail button `#nav-<name>` in `kiosk_rail.html`; 4) Add visibility toggle in `applyBootstrap()` (`core.js`); 5) Wire view switching in `switchView()` (`core.js`) |
| **Change styling, colors, or fonts** | `archive/static/archive/portal.css`; self-hosted fonts live in `src/assets/fonts/local-fonts.css` |
| **Change Course vs Event classification** | Keep **both** in sync: `photo_content_type()` in `archive/models.py` and `isCoursePhoto()` / `COURSE_CATEGORIES` in `archive/static/archive/js/core.js` |
| **Add a new photo/doc metadata field without code changes** | Use the **Admin -> Schema (`#view-schema`)** UI (`POST /api/v1/field-configs`); for hard-coded core columns, edit `MediaResource`/`KnowledgeDocument` in `archive/models.py`, run `makemigrations`, and update `to_dict()`, `photos.py`/`docs.py`, and `photos.js`/`docs.js` |
| **Change file naming tokens or allowed upload types** | Rename tokens: `RENAME_TOKENS` in `archive/curation.py` and `build_tagged_stem()` in `archive/views/storage.py`. Allowed extensions: `IMAGE_EXTENSIONS`, `VIDEO_EXTENSIONS` (`storage.py`) and `SUPPORTED_DOC_EXTENSIONS` (`doc_extractor.py`) |
| **Change max upload limits** | Photos/Docs: Settings -> Media (`ArchiveSettings.max_upload_mb`, clamped `1..1024` in `archive/curation.py`), `DATA_UPLOAD_MAX_MEMORY_SIZE` in `settings.py`. Videos: `MAX_VIDEO_MB = 2048` in `archive/views/videos.py` and `max_request_body_size` in `wsgi_server.py` |
| **Modify OCR plaque parsing or Ollama LLM prompts** | `archive/ocr_llm.py` (`analyze_photo_offline`, `_ollama_generate_json`, context correction) and `archive/doc_extractor.py` (`analyze_document_offline`); Background queue field-merge rules live in `_fields_to_apply()` in `archive/ocr_queue.py` |
| **Modify Document Types or in-site preview rendering** | `DOC_TYPES` in `archive/doc_extractor.py`; renderers (`render_docx`, `render_pptx`, `render_xlsx`, `convert_with_libreoffice`) in `archive/doc_preview.py` |
| **Modify Photo Enhancement presets or limits** | `PRESET_DEFAULTS` and `enhance_photo_file()` in `archive/photo_enhance.py`; sliders/presets UI in `archive/static/archive/js/enhance.js` and `view_enhance.html` |
| **Change Face Recognition threshold or models** | Default `similarity_threshold` (`0.38`) in `archive/models.py` / `ai_gateway.py` (also editable in `#view-ai` UI); model filenames in `face_models_paths()` (`archive/face_recognition.py`); weights stored in `data/models/face/` |
| **Change RBAC permissions or CSRF/session behavior** | `@require_staff`, `@require_admin`, `resolve_authenticated_user()` in `archive/views/common.py`; `BearerTokenCsrfBypassMiddleware` in `archive/middleware.py`; login lockout constants in `archive/views/auth.py` |
| **Modify Bulk Actions** | `BULK_ACTIONS` in `archive/curation.py`, `bulk_action_view` (`MAX_BULK_ITEMS = 500`, `MAX_BULK_OCR_PHOTOS = 25`) in `archive/views/curation.py`, and `manage.js` |

---

## 9. Environment Variables, Installation & Operations

### 9.1 Environment Variables (`.env`)

| Variable | Default | Purpose |
|---|---|---|
| `DJANGO_SECRET_KEY` | Auto-generated by `install.ps1` / `install.sh` | Django cryptographic signing key (change before production/LAN deployment) |
| `DJANGO_DEBUG` | `"false"` (generated) / `"true"` (dev) | Django debug mode |
| `OLLAMA_HOST` | `"127.0.0.1:11434"` | Local Ollama endpoint for LLM extraction & embeddings |
| `PORT` | `3000` | Express gateway listening port |
| `DJANGO_PORT` | `8001` | Internal WSGI backend port |
| `DJANGO_HOST` | `127.0.0.1` | Internal WSGI bind host |
| `WSGI_THREADS` | `8` | Waitress worker thread count |
| `DJANGO_PYTHON` | *(unset)* | Optional explicit path to Python 3.10+ binary |
| `DB_ENGINE`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT` | *(unset -> SQLite)* | Optional external SQL DB settings (`campusvault_django/settings.py`) |

### 9.2 Offline Installation & Startup

- **Windows (first-time offline setup):**
  ```powershell
  powershell -ExecutionPolicy Bypass -File .\install.ps1
  powershell -ExecutionPolicy Bypass -File .\install.ps1 -Test
  ```
- **Windows (running):**
  - Interactive: `.\run.bat` (or `.\run.bat --kiosk` for fullscreen Chrome/Edge)
  - Desktop/Shortcut controller: `powershell -ExecutionPolicy Bypass -File scripts\archive_server.ps1 -Action Start|Restart|Open`
  - Headless boot launcher: `scripts\start_server_hidden.vbs` -> `scripts\start_server_boot.ps1` (logs to `data\logs\server.log`)
- **macOS / Linux:**
  ```bash
  ./install.sh --test
  ./run.sh --kiosk
  ```

---

## 10. Security Controls, Backups & Verification

### 10.1 Default Staff Accounts (Change Before LAN Handover!)

| Role | Username | Default Password |
|---|---|---|
| `admin` | `admin` | `admin123` |
| `archive_manager` | `manager` | `manager123` |
| `archive_manager` | `manager2` | `manager123` |

> Change `admin` password via `/django-admin/` or `manage.py changepassword` (or shell `CampusUser.set_raw_password(...)`), and change/remove `manager` / `manager2` via the **Users** UI (`#view-users`).

### 10.2 Backup & Restore Checklist

To back up or move the live archive to another machine, preserve **all three**:
1. **SQLite Database:** `data/campusvault_django.sqlite3` (use SQLite online backup API or stop server first so `-wal` is checkpointed; `install.ps1` writes verified snapshots to `data/backups/`).
2. **Media & Documents:** `data/uploads/` and `data/docs/`.
3. **Configuration:** `.env` and `data/models/face/` (plus `%USERPROFILE%\.ollama` / `~/.ollama` if using Ollama models).

### 10.3 Verification & Health Commands

Run from `Campus_Archive/`:
```powershell
# 1. JS syntax check across all frontend modules
Get-ChildItem archive\static\archive\js\*.js | ForEach-Object { node --check $_.FullName }

# 2. TypeScript check for Express gateway (server.ts)
npm run lint

# 3. Django configuration check
node scripts\py_run.mjs manage.py check

# 4. Full automated Django test suite (auth/RBAC, photos/search, OCR/LLM, docs, AI/biometrics, curation, security)
node scripts\py_run.mjs manage.py test archive -v 2

# 5. Live health endpoint check (when server is running)
curl.exe http://127.0.0.1:3000/api/v1/health
```
