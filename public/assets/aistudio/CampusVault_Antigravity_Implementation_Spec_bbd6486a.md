# CampusVault — Master implementation specification for Antigravity
Version 1.0 | 05 December 2026 | Air-gapped campus digital media archive

## 1. Agent mission and execution rules
Build a production-ready multi-user campus photo/video archive on an offline institutional LAN. This is an implementation contract, not a request for a mockup. Implement working persistence, authentication, permissions, uploads, search, plugins, APIs, deployment and tests. Use synthetic data only for demos. No cloud dependencies, external CDNs, telemetry, external authentication, public AI APIs or automatic downloads at runtime. Do not install or execute AI models on the archive server. All AI capabilities are optional network API integrations, off by default.
- Inspect the repository and existing instructions first. Preserve working code and existing data.
- Create a milestone checklist, architecture decision records, and a progress log. Implement vertical slices, test each, commit independently; never mark incomplete features done.
- Prefer documented upstream interfaces; inspect actual version-specific code and test contracts rather than inventing methods.
- Do not expose secrets, destructive commands, publicly accessible ports, or sample passwords in production. Never delete original media during normal operations.
- If a required dependency cannot be obtained, record the exact blocker, continue independent work, and do not silently substitute another archive engine.
- Deliver runnable software, not placeholder buttons or fabricated API results. Clearly label development fixtures.

## 2. Selected open-source base (decision locked)
**ResourceSpace 11.0 stable release branch**, released 29 June 2026; use the latest security-patched revision on that branch at acquisition time, record exact SVN revision, SHA-256 and date. Do not use trunk or bare GitHub default branch for production. It provides institutional DAM, metadata fields, collections, user groups, access controls, resource workflows, preview generation, API and native plugin hooks. Its BSD licensing is favorable for customisation; retain upstream licence, copyright and all bundled third-party notices; verify the exact checked-out licence.
Piwigo 16.5.0 is a fallback only if an explicit architecture decision changes the base; its strength is gallery-centric use, whereas ResourceSpace better fits structured metadata and workflows. Immich is not the base because personal photo-library semantics are less suited to institutional roles and structured approvals. Do not integrate multiple DAMs or duplicate originals.
Official references (consult on connected build machine):
- https://www.resourcespace.com/versions
- https://www.resourcespace.com/svn
- https://www.resourcespace.com/knowledge-base/systemadmin/install_ubuntu
- https://www.resourcespace.com/knowledge-base/systemadmin/general_requirements
- https://www.resourcespace.com/knowledge-base/api/
- https://www.resourcespace.com/knowledge-base/developers/modifications-and-writing-your-own-plugin
- https://github.com/resourcespace/resourcespace

Acquire on connected development machine:
```bash
svn checkout https://svn.resourcespace.com/svn/rs/releases/11.0 upstream/resourcespace
svn info upstream/resourcespace
svnversion upstream/resourcespace
```
After selecting the revision, reproduce using svn checkout -r REVISION. Vendor a clean exported snapshot with provenance, or use an internal Git mirror of the exact branch/revision. Commit upstream separately from changes. Release builds include Composer vendor dependencies per upstream documentation; verify platform requirements, lockfiles and licences. No SVN access from production. Prefer plugin hooks and API adapters to upstream edits. Maintain a small explicitly reviewed patch series only for gaps that cannot be extended.

## 3. Architecture and ownership
```mermaid
flowchart TD
 U[LAN browser and API clients] --> P[Internal HTTPS reverse proxy]
 P --> W[React portal and FastAPI gateway]
 P --> R[ResourceSpace internal UI]
 W --> R
 R --> M[MariaDB and private filestore]
 W --> D[PostgreSQL campus extension data]
 W --> Q[Redis job queue and workers]
 Q --> G[AI gateway and adapters]
 G --> A[Approved LAN AI endpoints]
 D --> B[Backup destination]
 M --> B
```
ResourceSpace is authoritative for media IDs, actual media bytes, core metadata, collections, DAM users and effective resource permissions. PostgreSQL is authoritative only for campus domain records, membership mapping, job orchestration, extension audit and optional vectors. Keep stable cross-system resource IDs and mapped controlled metadata vocabulary nodes. Do not create a second copy of the media library. Core database access remains internal to ResourceSpace; gateway calls signed API or a supported custom ResourceSpace plugin. Never bypass resource permissions through raw file access or SQL. Use one identity source: ResourceSpace local users initially; optional offline LDAP/AD later. Gateway must bind each authenticated session to an upstream user and use that user's effective privileges; verify native API session support and implement narrow plugin endpoints if necessary. Service accounts only for scoped, approved background operations; no universal administrator credential serving end-user requests. Internal reconciliation detects orphan references and out-of-sync metadata.

### Technology stack
| Layer | Choice |
|---|---|
| DAM | ResourceSpace 11.0 pinned SVN revision |
| DAM runtime | Apache 2.4, PHP 8.3, MariaDB 10.11 (verify compatible installed extensions) |
| Portal | React + TypeScript + Vite, local assets, accessible UI |
| Gateway | Python 3.12, FastAPI, Pydantic, SQLAlchemy, Alembic |
| Domain DB | PostgreSQL 16, optional pgvector |
| Queue | Redis + Celery, durable job state in PostgreSQL |
| Media tooling | ResourceSpace previews, ImageMagick, ExifTool, FFmpeg, Ghostscript |
| Proxy | Nginx, institutional CA TLS |
| Deployment | OCI images and Docker Compose on Ubuntu Server 24.04 LTS |
| Testing | pytest, Playwright, ResourceSpace native tests, PHP static analysis |
Pin actual supported dependency versions and image digests in a reproducible lock manifest; use supported security updates rather than immutable vulnerable versions.

## 4. Environments and topology
Development on connected workstation; staging on isolated test LAN; production on air-gapped LAN. Example addresses: archive 192.168.10.10:443; approved AI host 192.168.10.20:8443; backup 192.168.10.30. These are editable examples, never hardcoded. Internal DNS archive.campus.local and internal CA. Only reverse proxy HTTPS exposed to approved LAN clients; SSH management from admin subnet only. DB, queue, internal APIs and storage on private networks. No default internet egress. AI egress explicitly allowlisted by hostname/IP, port and certificate; block external/public IPs, redirects and DNS rebinding; no arbitrary proxy URL from users. Optional dedicated storage via authenticated NAS mount; use local bind-mounted data directories initially.
Planning baseline: CPU 8–16 cores, RAM 32–64 GB, SSD 1 TB OS/cache, 8–24 TB media storage sized from real inventory; separate backup capacity and 1/10 GbE according to concurrent throughput. GPU not required. Initial test target 100,000 photos, 50 concurrent browsing users, 5 concurrent uploaders; validate on actual hardware. Keep capacity and performance targets configurable.

## 5. Roles and authorization
| Role | Allowed operations |
|---|---|
| Super administrator | System configuration, role management, plugin install, backup/restore |
| Archive administrator | Media moderation, cataloguing, global approved archive management |
| Department coordinator | Manage assigned departments, courses, events and users within delegated scope |
| Course coordinator | Manage assigned course batches, albums, participants, review submissions |
| Photographer/contributor | Upload to assigned scope, edit own drafts, submit for review |
| Faculty | Browse authorized archives and contribute where granted |
| Student/participant | Browse approved assigned collections, favorites, request downloads |
| Alumni | Browse specifically granted archived batches |
| Guest | Only explicitly released content if guest mode enabled; default disabled |
| Auditor | Read authorized audit records, no mutation |
| API service client | Explicit scopes, resource and department restrictions |
Use role + group + object scope; deny by default. Separate view-preview, download-original, upload, tag, approve, share, export, delete, restore, administer and AI process permissions. Preview, thumbnails, original files, counts, search facets, AI search hits and exports must all enforce the same effective access. No inherited permissions may accidentally widen restricted assets; check overlapping albums and course membership. UI visibility is not authorization. Test direct object references for every API route. Admin can classify assets internal/restricted/released; released means released to the allowed LAN audience, not the internet. Provide time-limited grants, revocation, session expiry, audit trail and local password reset by authorized administrator. No biometric person identification in base build; use consent-aware manual person tagging.

## 6. Product pages and routes
All pages have loading, empty, error, access-denied states, server pagination, keyboard navigation, responsive design and working filters. Main navigation: Dashboard, Explore, Courses, Batches, Events, Albums, Departments, People, Locations, Timeline, Upload, My Library, Admin (permission gated).
| Route | Required functionality |
|---|---|
| /login | Local sign-in, password change/reset procedure |
| / | Authorized counts, recently added, featured albums, years, quick search, tasks |
| /explore | Masonry/grid/list, thumbnails, selection, filter chips, sorting, saved searches |
| /search | Keyword, tag AND/OR, year, course, batch, department, event, person, location, type and date range; optional AI tab |
| /media/:id | Preview/lightbox, zoom, prev/next, metadata, tags, provenance, versions, download/request, related assets |
| /courses | Searchable catalogue, year/category/department filters |
| /courses/:id | Course details, batches, event tabs, albums, participants, media |
| /batches/:id | Batch overview, official group photos, activities and completion |
| /departments/:id | Scoped courses, events and albums |
| /events | Calendar/list with event filters |
| /events/:id | Event details and linked media |
| /albums | Nested collections/folders, smart collections, covers |
| /albums/:id | Gallery, bulk action, description, share within ACL |
| /people | Authorized directory with identity disambiguation |
| /people/:id | Authorized tagged media and participation |
| /locations | Indoor/outdoor site hierarchy; optional entirely local campus-map image |
| /timeline | Browse by year/month/decade and milestone |
| /videos | Filtered video collection, streaming and seek support |
| /upload | Drag-drop, resumable multi-file upload, progress, metadata templates, duplicates |
| /imports | Folder/server staging import, dry run, mapping preview, retry failures |
| /my/favorites | Personal favorites |
| /my/collections | Personal collections |
| /my/contributions | Drafts, returned and approved submissions |
| /my/requests | Download and access requests |
| /notifications | In-app notifications; no external mail dependency |
| /profile | Profile, password, preferences |
| /admin | Overview and operational status |
| /admin/users | Accounts, groups, scope grants, activation/deactivation |
| /admin/roles | Permission matrix and role templates |
| /admin/courses | Course, batch and participants CRUD / CSV import |
| /admin/events | Event CRUD and template management |
| /admin/tags | Controlled vocabulary tree, merge, aliases, bulk assignment |
| /admin/metadata | Custom fields, required rules, import mapping |
| /admin/approvals | Queue, inspect, bulk approve/return/reject with reasons |
| /admin/duplicates | Exact and near-duplicate candidates, non-destructive review |
| /admin/plugins | Local package install, compatibility, settings, enable/disable |
| /admin/api-clients | Scoped service accounts, credential rotation and revocation |
| /admin/ai | AI master switch and capability switches |
| /admin/ai/providers | Register/test/list internal inference endpoints |
| /admin/ai/routes | Capability/model routing, fallbacks, policies |
| /admin/ai/jobs | Queue, retries, cancellation, throughput |
| /admin/ai/review | Generated captions/tags/OCR, accept/reject with attribution |
| /admin/storage | Capacity, file integrity, private volumes |
| /admin/backups | Backup schedules, status, restore procedure |
| /admin/audit | Filter and export authorized audit events |
| /admin/reports | Archive growth, missing metadata, usage, course completeness |
| /admin/system | Health, diagnostics, offline update and build information |
Use original premium visual style: neutral light/dark theme, institutional navy accents, clear hierarchy, photo-forward layout, local SVG icons and fonts. No stock imagery fetched at runtime.

## 7. Domain and form specifications
Every entity has immutable ID, created_at/by, updated_at/by, optional archive timestamp and optimistic concurrency version. Require normalized unique codes where noted, validate all inputs server-side.
- Department: code (unique), name, parent department (optional), description, coordinator, active flag.
- Course master: course code (unique), title, category (admin vocabulary), department, description, default album template, status active/inactive.
- Batch: course_id, batch number (unique within course), academic year, start/end date (end >= start), coordinator, instructors, participants, status planned/ongoing/completed, cover resource, visibility, notes.
- Participant/person: institutional identifier (unique if present), display name, person type student/faculty/alumni/guest, department, batch memberships, optional approved contact fields, consent/visibility flags; do not require unrelated sensitive details.
- Event: title, category, start/end timestamps, department, optional course/batch associations (many-to-many), location, organizer, description, cover, visibility, publication state.
- Location: code/name, parent_id, description, optional approved local map coordinates.
- Album: title, parent optional, type manual/smart, linked course/batch/event, description, cover, visibility, ordered items or validated smart query; guard hierarchy cycles.
- Media: ResourceSpace resource ID, display title, plain-text caption, capture date/time and date precision, original filename, attribution, rights/license, sensitivity, provenance, tags, batch/course/event/person/location associations, original checksum, workflow state. Store native fields in DAM; extension only for missing relationships.
- Tags: category, vocabulary code, canonical label, parent optional, synonyms, active/retired status. Admin edits controlled tags; contributors can propose terms. Prevent cycles and duplicate normalized names in category; merges preserve aliases and existing relationships.
- User: upstream user ID, username, name, group memberships, local status, scopes; do not duplicate password store.
- Download request: resource or collection, purpose, requester, scope, approval decision/reason, expiry, status.
- Every dropdown populated from editable master data; no hardcoded courses, dates, institutions or categories. CSV imports support mapping, validation preview, row-level errors and safe retry.
Default course album template: joining/orientation, official group photograph, classrooms, practical training, workshops, lectures, visits, sports, recreation, competitions, graduation/closing, informal, video. Admin can edit templates; batch creation idempotently creates linked empty collections. One asset may appear in multiple collections without file duplication.

## 8. Tag taxonomy and search
Controlled namespaces: year, academic-year, course, batch, department, event, activity, person (authorized manual), location, organization, occasion, media-type, photographer, heritage, achievement, sensitivity, quality, rights, custom. Examples: course:C105, batch:2026-02, activity:practical-training, event:closing-ceremony.
Store stable vocabulary identifiers not display strings as relations. Support exact and fuzzy keyword matching, synonyms, prefix search, hierarchical descendants, tag AND/OR/NOT, dates including unknown date, pagination and sorting. Show active filters and counts only after permissions. ResourceSpace search is primary for DAM fields and ACL; gateway combines campus filters with authorized IDs using bounded chunks/cursors. No giant unfiltered result transfer. Smart albums are saved validated queries, not duplicates. Preserve manual search when AI off; optional semantic results use compatible image/text embeddings and permission-filtered candidates. Never present AI-generated claims as verified facts.

## 9. Media ingest and preservation
1. Authenticate and authorize requested destination.
2. Upload chunks with idempotency token, byte limits, resumption and expiry; quarantine temp files.
3. Validate actual MIME, extension, length, image pixel bounds, archive expansion limits; optional offline malware scanner; never execute uploaded content. Protect against traversal, symlinks, malicious filenames and decompression bombs.
4. Stream SHA-256; detect exact duplicate within authorized scope without revealing restricted assets. Compute optional non-AI perceptual hash. Never auto-delete originals or silently merge metadata.
5. Create native DAM resource via supported upload API; extract EXIF/date and provenance, preserve source filename and folder mapping. Date from EXIF is suggested, not assumed infallible.
6. Link courses/events, attach tags; generate thumbnails and previews using upstream facilities. Preserve original bytes and checksum. Store derivative variants separately.
7. Save as draft, submit to moderation. Approved media visible to authorized users; rejected/returned reason logged; resubmit allowed. Approval cannot widen ACL.
8. Enqueue enabled AI capabilities only after upload finalized and permitted classification checked.
9. Report per-file status and reconciliation errors; resume interrupted imports.
Legacy importer: admin-selected read-only staging root; dry-run folder mapping, year/course/batch extraction, sample preview, duplicate report, CSV override, resumable manifest, import summary. Never delete input folder. ZIP import optional with safe path/size checks.
Video: browser-compatible derivative streaming, HTTP range requests, thumbnail, duration, original download permission. Offline transcoding non-AI.
Deletion: soft delete/recycle, configurable retention, explicit privileged purge with confirmation and audit; backup/legal hold respected. Export album ZIP with manifest/checksums and authorized metadata; remove sensitive GPS/EXIF on release derivatives if configured.

## 10. API contract
Portal and external clients use /api/v1. JSON except binary uploads/downloads. OpenAPI generated and distributed offline. Opaque cursor pagination, request IDs, UTC timestamps, stable error codes, appropriate HTTP statuses. Idempotency-Key for uploads/job/create operations, ETag/version for updates. API scopes and rate limits per client. Session cookie HttpOnly/Secure/SameSite and CSRF protection; scoped expiring API tokens for machine clients, hashes at rest.
| Method | Route family |
|---|---|
| POST | /auth/login, /auth/logout, /auth/password/change |
| GET | /auth/me, /health, /capabilities |
| GET/POST | /courses, /batches, /departments, /events, /people, /locations, /albums, /tags |
| GET/PATCH/DELETE | /{entity}/{id} (where applicable and authorized) |
| GET | /courses/{id}/media, /batches/{id}/media, /events/{id}/media, /albums/{id}/media |
| POST/PUT | /uploads, /uploads/{id}/chunks/{index}, /uploads/{id}/complete |
| GET | /uploads/{id}, /media/{id}, /media/{id}/preview, /media/{id}/thumbnail, /media/{id}/download |
| PATCH | /media/{id}/metadata |
| POST | /media/bulk-tag, /media/bulk-link, /media/{id}/submit, /media/{id}/approve, /media/{id}/return, /media/{id}/restore |
| POST | /search, /imports/validate, /imports, /exports |
| GET | /imports/{id}, /exports/{id}, /jobs/{id} |
| POST | /download-requests, /download-requests/{id}/decision |
| GET/POST/PATCH | /admin/users, /admin/roles, /admin/api-clients, /admin/plugins |
| GET | /admin/audit, /admin/system/health, /admin/storage |
| GET/POST/PATCH | /admin/ai/providers, /admin/ai/routes, /admin/ai/capabilities |
| POST | /admin/ai/providers/{id}/test, /ai/jobs, /ai/jobs/{id}/retry, /ai/jobs/{id}/cancel |
| GET | /ai/capabilities, /ai/jobs/{id}, /ai/results/{id} |
| POST | /ai/search, /ai/results/{id}/review |
Never return backend credentials, raw private storage paths or unauthorized metadata.
ResourceSpace adapter: inspect supported /api/ functions on pinned release, map search/upload/read/update/collections and permission checks; upstream signs requests using per-user key/session signing scheme documented by ResourceSpace; use HTTPS, keep keys backend-only, avoid logging signed query strings. Use custom plugin methods only for missing supported operations. Write integration tests against actual DAM, not mocks alone.

## 11. Plugin SDK and runtime
Two extension classes: trusted native ResourceSpace PHP plugins (use upstream YAML manifests/hooks; reviewed code only) and CampusVault external service plugins (preferred for AI/integration, run isolated). No arbitrary unsigned code installation, eval or shell execution from admin UI. Offline packages signed by trusted institutional key, hashes and dependency manifest, version constraints, declared permissions, rollback plan. Install into staging, validate signature/compatibility, review permissions, enable explicitly. Plugin lifecycle install/configure/enable/disable/upgrade/uninstall; disable prevents new hooks/jobs, no silent data deletion.
Campus plugin manifest example:
```json
{"id":"cv.ocr","version":"1.0.0","type":"service_adapter","core_compatibility":">=1.0,<2.0","capabilities":["image.ocr"],"scopes":["media:preview","ai:submit"],"events":["media.ingested"],"config_schema":{"type":"object","properties":{"provider_id":{"type":"string"}}}}
```
Events: media.ingested, media.metadata.updated, media.approved, media.archived, batch.created, batch.completed, album.created, ai.job.completed, backup.completed. Durable transactional outbox, event UUID, schema_version, occurred_at, actor_id and resource IDs; no unnecessary personal data. At-least-once delivery, consumers dedupe by event ID. Signed webhooks, bounded retries/dead letter, replay by authorized operator. Frontend extensions register approved menu slots/widgets with manifest and scoped access; avoid arbitrary JS injection. SDKs Python/TypeScript, example plugin and tests. Native PHP hooks publish minimal events via trusted extension; avoid blocking upload on external service.
Initial plugins: campus course/batch management bridge, legacy import, optional OCR adapter, caption adapter, embeddings adapter, yearbook export, reporting. Core app must work with all optional plugins disabled.

## 12. AI subsystem — hard boundary
Do not include model weights, CUDA, PyTorch, transformers, Ollama server, inference runtimes or model download code on the archive host. Ordinary hashing, EXIF extraction, transcoding and thumbnail generation are non-AI and permitted locally. AI gateway is a thin network client/router only. Master switch defaults false; every capability defaults false; no automatic provider discovery scans; admin adds approved endpoints manually. Capability switch controls enqueue, dispatch and UI, including jobs queued before disable. In-flight cancellation best effort; results arriving after disable are quarantined until explicit review. Existing reviewed metadata remains. Configure separately whether existing AI indexes are exposed while inference disabled; default hide semantic UI when capability off.
Capabilities (stable machine IDs): image.caption, image.tags, image.ocr, image.embedding, text.embedding, image.similarity, image.objects, image.scene, image.quality, image.restore, image.enhance, video.transcribe, video.summary, metadata.enrich, tags.normalize, album.suggest, archive.assistant, report.draft, custom.task. No face recognition in initial scope.
Per capability: enabled, provider route, model ID/version, trigger manual/upload/approval/scheduled/batch, permitted classifications, input variant, parameters schema, timeout, concurrency, retries, max bytes, review requirement, owner, fallback chain, index namespace. All manual/automatic operations authorize asset and service. No unrestricted bulk AI export.
Provider registry fields: ID, name, adapter type (custom REST, OpenAI-compatible, Ollama, TEI, Triton, ComfyUI, optional gRPC plugin), base URL, approved network allowlist, auth type, encrypted secret reference, CA certificate, TLS requirement, health/model/capability endpoints, supported operations, priority, timeout, concurrency, max payload, active state. API shape differs by provider; implement explicit adapters and test actual capability instead of assuming compatibility. Generic custom REST adapter first, OpenAI-compatible and Ollama next; specialist adapters only after actual interfaces verified. No plaintext secrets, no URL/log query secrets.
AI-specific pages show global switch, per-capability switches, health, model discovery (or manual entry), routing, policy, recent latency, queue, error codes, retry and review. Connection test is authenticated, allowlisted and explicit; use tiny synthetic sample. No real photo sent during a basic health check. Store credentials encrypted with deployment key outside database; redact diagnostics.

### External inference API standard (for separately managed servers)
GET /health; GET /v1/models; GET /v1/capabilities; POST /v1/inference; optional POST /v1/inference/batch; GET /v1/jobs/{id}; POST /v1/jobs/{id}/cancel.
Request:
```json
{"request_id":"uuid","capability":"image.caption","model":"configured-model","input":{"type":"image","asset_url":"https://archive.campus.local/api/v1/service-assets/opaque-token"},"parameters":{"language":"en"}}
```
Prefer authenticated multipart bytes when practical; otherwise short-lived single-purpose token for one approved derivative, specific service identity, max size and expiry. Never grant DAM DB or directory access. Async response may be 202 with job ID; synchronous 200 with result. Example:
```json
{"request_id":"uuid","status":"completed","model":"configured-model","model_version":"1","result":{"caption":"A classroom training session."},"processing_time_ms":842}
```
Define JSON schemas per capability: tags array with label and optional calibrated score; OCR text + optional boxes/language; embeddings numeric finite vector, dimension and model fingerprint; objects label/box; transcription timed segments; restoration binary output or trusted bounded retrieval. Validate all responses and output media. Never execute output as code or HTML. Persist request/model/provider/version/provenance, status and review state; do not log full media payloads or sensitive prompts.
Job lifecycle: queued -> dispatching -> running -> succeeded/failed/retry_wait/cancelled; durable state, idempotent dedupe on asset checksum + capability + model fingerprint + config version, exponential bounded retries and jitter, circuit breaker, dead letter, bounded concurrency, timeout/cancellation, manual retry, graceful shutdown. Archive ingest never waits for AI. Provider outage does not break browsing or uploads.
AI results separate from verified metadata. Human accept/reject/edit tags and captions; no overwrite of verified fields. OCR indexed as unverified text. Restoration creates new derivative with link to immutable original. Store vector index namespaces by exact compatible model/version/dimension/preprocessing; image and text vectors must share embedding space for image-text retrieval (do not combine unrelated text models). Model migration creates new index, batch reindex, test, atomic switch, rollback. Semantic search filters all results by live resource ACL; protect restricted counts and previews. Assistant uses retrieval only over authorized records, citation IDs, no unrestricted tool execution, prompt-injection resistance, no invented records; generated statements clearly marked. No AI service required for core acceptance.

## 13. Data design and storage
Extension PostgreSQL tables: departments, course_masters, batches, people, batch_people, events, event_batches, locations, album_links, resource_links (DAM ID + typed relationship), tag_mappings, scope_grants, favorites, download_requests, approval_extension, import_runs, import_items, upload_sessions, export_jobs, api_clients, plugin_registry, event_outbox, event_deliveries, audit_events, ai_providers, ai_credentials, ai_models, ai_capabilities, ai_routes, ai_jobs, ai_attempts, ai_results, ai_suggestions, ai_embeddings (optional), ai_health. Keep ResourceSpace fields/groups/collections authoritative where native; avoid duplicate permission state. Foreign keys, uniqueness, checks, indexes on relationship pair, scope, dates, status; transactions, optimistic locks, soft retirement; relationship reconciliation. Do not modify upstream schema directly except documented plugin migrations. Use Alembic for extension schema, native migrations for DAM.
Filesystem example: /srv/campusvault/{dam-filestore,db-dam,db-campus,redis,import-staging,export-staging,logs,backups,config}. Separate writable data from immutable application containers. Private filesystem permissions; no direct web mapping of originals. Protect preview paths. Store original checksum and periodic integrity scan. Backup both databases, DAM filestore, configuration, extension metadata and secrets recovery material; exclude regenerable caches when documented. Consistent backup snapshot coordinated across DB and media; restore test on isolated machine; aim RPO 24h, RTO 8h initially subject to capacity. RAID is not backup.

## 14. Repository and deployment deliverables
```text
campusvault/
  upstream/resourcespace/       # pinned, provenance recorded
  patches/                      # small reviewed upstream patches, if any
  dam-plugins/campusvault/
  apps/web/
  services/gateway/
  services/worker/
  packages/plugin-sdk/
  packages/api-client/
  plugins/
  migrations/
  deployment/compose/
  deployment/nginx/
  deployment/offline/
  scripts/
  tests/{unit,integration,e2e,security,offline}/
  docs/{ADR,API,INSTALL,ADMIN,BACKUP,PLUGIN_SDK,AI_ADAPTERS}/
  THIRD_PARTY_NOTICES
  BUILD_MANIFEST.json
  README.md
```
Compose services: nginx, web static build, gateway, worker, scheduler, resourcespace, mariadb, postgres, redis; optional pgvector image selected at build. No AI inference service in compose. Healthchecks, startup dependencies, restart policies, minimum permissions, non-root where compatible, private networks, volume mounts, configurable limits. Provide env.example without secrets and first-run bootstrap that creates unique admin credentials or prompts securely. Bind to approved LAN only, no anonymous production access.
Connected build:
1. Acquire immutable source/version and lock dependencies; download OS packages/image layers for target CPU architecture; verify checksums and licences.
2. Build frontend with local fonts/icons/static assets; build OCI images; run unit/integration/E2E and scan dependencies/security.
3. Export images with docker save; create signed manifest containing exact image IDs/digests, package hashes, SBOM, upstream revision, migration order and schema compatibility.
4. Bundle compose, installer, healthcheck, backup/restore and rollback scripts, CA instructions, offline Docker/Compose installation packages, documentation and verified dependencies. Include optional local scanner definitions if used.
5. Transfer via institutional approved media process; scan and verify manifest/signature before installation.
Offline install:
1. Create service account/directories/certificates and mount storage; configure internal DNS/firewall.
2. Load OCI images; set local secrets; compose up with pull_policy: never and --pull never; no downloads.
3. Initialize MariaDB and ResourceSpace; run installer/setup and native scheduled jobs per upstream; install reviewed campus plugin and metadata templates.
4. Initialize PostgreSQL and migrations; bootstrap local admin; verify identity delegation and ACL mapping.
5. Test core with network egress physically blocked, including browser assets; import small synthetic collection and validate roles.
6. Optionally register approved AI endpoint and test one capability; otherwise leave AI off.
7. Enable scheduled backup; document service operations, disaster recovery and update process.
Updates: build signed new offline bundle, staging restore and migration test, backup before update, maintenance window, apply images/migrations, health/ACL test, rollback by restoring compatible previous snapshot if migrations incompatible. Never update upstream trunk directly on production.

## 15. Phased implementation and checkpoints
P0 Base acquisition and feasibility: pin ResourceSpace revision; run native DAM; verify metadata, upload, collections, user group ACL, signed API, plugin hooks. Document actual API mapping and gaps. Gate: two distinct user accounts demonstrate restricted asset non-disclosure.
P1 Core portal: authentication delegation, dashboard, explore, media viewer, course/batch/dept/event/album CRUD, controlled tags, relationships, manual search. Gate: create course/batch, upload photo, tag, approve, browse permitted user, deny restricted user.
P2 Ingestion and moderation: resumable bulk uploads, legacy import dry run, duplicate detection, queue, notifications, download requests, audit, backup/restore. Gate: restart mid-upload and import, preserve original checksum, complete review and restore backup.
P3 Plugin and API layer: client scopes, event outbox, webhooks, native plugin and external SDK, signed offline packages, API docs. Gate: plugin receives media event exactly once logically despite retry; disabled plugin cannot enqueue.
P4 Optional AI: generic provider adapter, registry, capability switches, jobs, typed results, review, OCR/caption and compatible embeddings; extra adapters only if verified. Gate: use local mock inference HTTP service for reproducible tests and actual configured LAN endpoint where available; disabling all AI produces zero AI requests.
P5 Polish: timelines, person/location directory, video experience, yearbook/export, administrative reports, accessible responsive UI and performance tuning. Gate: no dead UI actions, permission and data tests pass.
P6 Offline release: signed bundle, air-gap staging install, operational docs, restore drill, security audit, UAT. Gate: fresh install with no internet access, no GPU or AI libraries, multiple clients use core, external AI failure isolated.
Do not skip P0; if native APIs lack ACL parity, implement narrowly scoped verified plugin bridge before building portal. Prioritize P0–P2 as usable MVP. Optional functions must not destabilize core.

## 16. Acceptance and verification matrix
| ID | Test and expected result |
|---|---|
| AC01 | Fresh offline install without external DNS, internet or CDN; dashboard and all assets load |
| AC02 | AI master default off; no outbound AI calls, no inference packages/model weights on archive host |
| AC03 | Two LAN clients concurrently operate independent authenticated sessions |
| AC04 | Restricted asset absent from browse/search/counts/tags/thumbnails/download and direct API for unauthorized account |
| AC05 | One photo linked to two batches/albums; only one native original; original hash unchanged |
| AC06 | Bulk import interrupted and resumed, no duplicate resource per idempotency key |
| AC07 | Missing required tags prevent submission; reviewer can return with reason and approve corrected draft |
| AC08 | Tag merge preserves existing links, alias and search behavior |
| AC09 | Untrusted ZIP traversal, oversized image, script disguised as photo and unauthorized upload rejected |
| AC10 | Folder import dry run identifies mapping and duplicate candidates; source remains intact |
| AC11 | Plugin signature invalid or scope excessive -> reject; disable stops new dispatch; rollback verified |
| AC12 | API token scope, expiration and revocation enforced on every endpoint |
| AC13 | AI provider unreachable -> archive remains operational; bounded retry and accurate status |
| AC14 | Enable only OCR -> only authorized OCR requests; captions and embeddings not triggered |
| AC15 | AI provider attempts external URL/private unauthorized endpoint -> blocked; restricted asset policy enforced |
| AC16 | AI output malformed -> rejected; human-verified fields unmodified |
| AC17 | Model embedding dimension/version mismatch -> refused or separate index; no mixed vector search |
| AC18 | AI results show provenance and review status; disabled feature hides live actions |
| AC19 | Restore coordinated backup on clean staging; media hashes and ACLs match |
| AC20 | Load test baseline with representative files, report p95 and resources; target p95 metadata browse <=2s on agreed hardware, no unbounded memory |
| AC21 | API schemas, pagination, idempotency, concurrency conflicts, errors and audit validated |
| AC22 | Security scan and explicit manual inspection; no production fake secrets or hardcoded external endpoints |
| AC23 | No placeholder buttons or dummy persistence; all promised MVP journeys tested end-to-end |
| AC24 | Offline upgrade and rollback rehearsal with pre-existing archive preserved |
Test suites include unit, actual ResourceSpace integration, gateway/DB migrations, browser E2E for each role, abuse/ACL testing, network-deny test, job crash recovery, and backup restore. Generate test reports and known limitations; don't invent pass results.

## 17. Definition of done and handover
Deliver versioned Git source with provenance, production Docker Compose, offline package build/install scripts, configuration templates, database migrations, synthetic seed script, automated tests and reports, OpenAPI JSON, API client examples, plugin SDK/example, AI adapter examples, screenshots of working workflows, administrator and user guide, backup/restore runbook, threat model, privilege matrix, SBOM/licences, upgrade/rollback instructions and release notes. No production data in repository.
Provide an implementation report listing actual upstream revision, build manifest, working pages/APIs, tests run and results, remaining genuine limitations, exact commands to start/stop/test and offline transfer instructions. Never claim real AI inference or production deployment has been verified unless actually tested.

## 18. First instruction to Antigravity
Read this entire specification, inspect your repository, create the implementation checklist and ADRs, acquire the ResourceSpace 11.0 stable release revision, and begin P0. Then implement P1–P6 in order, keeping the system runnable after each checkpoint. Make reversible technical decisions independently within this specification. Ask the owner only for genuine blockers such as unavailable source access, institutional network/certificate details needed for deployment, or destructive production operations. Use localhost/synthetic fixtures for development until real environment details are supplied. Do not require internet at deployment; do not install AI inference on the main server; do not replace ResourceSpace without explicit approval.
