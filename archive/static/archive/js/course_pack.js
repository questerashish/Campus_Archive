/* =====================================================================
   Upload by Course + event videos.
   1. Choose a course (batch, year, faculty, status)
   2. Course photograph(s)  → saved at once, names read by background OCR
   3. Event photographs & videos → videos are stored/played only (no AI)
   4. Documents (any format) → text indexed in the background
   ===================================================================== */

const VIDEO_EXTS = new Set(['mp4', 'm4v', 'webm', 'mov', 'mkv', 'avi', 'wmv', '3gp', 'mpg', 'mpeg']);
const BROWSER_PLAYABLE_VIDEO = new Set(['mp4', 'm4v', 'webm', 'mov']);
const MAX_VIDEO_MB = 2048;
let BULK_UPLOADING = false; // also read by the "leave page?" guard in curation.js
const CPACK = { ready: false, busy: false, batch: '' };

async function refreshBootstrap() {
  try {
    const r = await fetch('/api/v1/bootstrap', { headers: authHeaders() });
    if (r.ok) applyBootstrap(await r.json());
  } catch (_) {}
}

function fileExt(name) {
  const m = /\.([a-z0-9]+)$/i.exec(name || '');
  return m ? m[1].toLowerCase() : '';
}

function isVideoFile(file) {
  return (file.type || '').startsWith('video/') || VIDEO_EXTS.has(fileExt(file.name));
}

function formatDuration(sec) {
  const s = Math.max(0, Math.round(Number(sec) || 0));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const r = String(s % 60).padStart(2, '0');
  return h ? `${h}:${String(m).padStart(2, '0')}:${r}` : `${m}:${r}`;
}

/* ---------------- Video display (viewer, home carousel, edit dialog) ---------------- */

function applyLightboxMedia(p) {
  const img = document.getElementById('lightbox-img');
  const box = document.querySelector('#photo-lightbox-modal .lightbox-box');
  if (!img) return;
  let vid = document.getElementById('lightbox-video');
  let note = document.getElementById('lightbox-video-note');
  const isVideo = p && p.mediaType === 'video' && p.videoUrl;
  if (box) box.classList.toggle('is-video', Boolean(isVideo));
  if (!isVideo) {
    img.style.display = '';
    if (vid) { vid.pause(); vid.style.display = 'none'; vid.removeAttribute('src'); vid.load(); }
    if (note) note.style.display = 'none';
    return;
  }
  if (!vid) {
    vid = document.createElement('video');
    vid.id = 'lightbox-video';
    vid.className = 'lightbox-video';
    vid.controls = true;
    vid.playsInline = true;
    vid.preload = 'metadata';
    img.insertAdjacentElement('afterend', vid);
  }
  if (!note) {
    note = document.createElement('div');
    note.id = 'lightbox-video-note';
    note.className = 'lightbox-video-note font-mono';
    vid.insertAdjacentElement('afterend', note);
  }
  img.style.display = 'none';
  vid.style.display = '';
  vid.poster = safeImageUrl(p.imageUrl);
  vid.src = p.videoUrl;
  const ext = fileExt(p.videoUrl);
  const playable = BROWSER_PLAYABLE_VIDEO.has(ext);
  vid.onerror = () => {
    if (vid.style.display === 'none') return;
    note.innerHTML = `This browser cannot play this video's format — <a href="${escapeHtml(p.videoUrl)}" download>download it</a> and open it in a media player (e.g. VLC). The file is stored safely.`;
  };
  note.style.display = '';
  note.innerHTML = `${playable ? '' : `This .${escapeHtml(ext)} video may not play in the browser. `}`
    + `<a href="${escapeHtml(p.videoUrl)}" download>Download video</a>`
    + `${p.durationSec ? ` • ${escapeHtml(formatDuration(p.durationSec))}` : ''} • stored as-is (no AI analysis)`;
}

function markCarouselVideo(section, p) {
  const img = document.getElementById(`${section}-hero-img`);
  const backdrop = img ? img.closest('.carousel-backdrop') : null;
  if (!backdrop) return;
  let badge = backdrop.querySelector('.carousel-video-badge');
  const isVideo = p && p.mediaType === 'video';
  if (!isVideo) { if (badge) badge.remove(); return; }
  if (!badge) {
    badge = document.createElement('button');
    badge.type = 'button';
    badge.className = 'carousel-video-badge';
    badge.setAttribute('aria-label', 'Play video');
    backdrop.appendChild(badge);
  }
  badge.innerHTML = `<span class="material-symbols-outlined">play_circle</span><span>${p.durationSec ? escapeHtml(formatDuration(p.durationSec)) : 'Play video'}</span>`;
  badge.onclick = (e) => { e.stopPropagation(); openPhotoLightbox(p.id); };
}

/* ---------------- Upload by Course ---------------- */

function cpackInit() {
  const yearEl = document.getElementById('cpack-year');
  if (yearEl && !yearEl.value) yearEl.value = new Date().getFullYear();
  if (!CPACK.ready) {
    CPACK.ready = true;
    const st = document.getElementById('cpack-status');
    if (st) st.value = (STATE.settings || {}).bulkUploadStatus || 'draft';
  }
  // Courses: master Course tags + courses already used anywhere.
  const dl = document.getElementById('cpack-course-options');
  if (dl) {
    const courses = [...new Set([
      ...getGroupOptions('course').map((t) => t.canonicalLabel),
      ...(STATE.allPhotos || STATE.photos || []).map((p) => p.courseName || p.courseDesignation),
      ...(STATE.allDocuments || STATE.documents || []).map((d) => d.courseName),
    ].filter(Boolean))].sort((a, b) => a.localeCompare(b, undefined, { numeric: true }));
    dl.innerHTML = courses.map((c) => `<option value="${escapeHtml(c)}"></option>`).join('');
  }
  const wingEl = document.getElementById('cpack-wing');
  if (wingEl) {
    const cur = wingEl.value || getDefaultWing();
    const wings = [...new Set([getDefaultWing(), ...getGroupOptions('wing').map((t) => t.canonicalLabel)].filter(Boolean))];
    wingEl.innerHTML = wings.map((w) => `<option value="${escapeHtml(w)}">${escapeHtml(w)}</option>`).join('');
    wingEl.value = wings.includes(cur) ? cur : wings[0] || '';
  }
  const catEl = document.getElementById('cpack-event-cat');
  if (catEl) {
    const cur = catEl.value || 'Events';
    const cats = (STATE.categories || []).map((c) => c.name).filter((n) => !isCourseCategoryName(n));
    if (!cats.includes('Events')) cats.unshift('Events');
    catEl.innerHTML = cats.map((c) => `<option value="${escapeHtml(c)}">${escapeHtml(c)}</option>`).join('');
    catEl.value = cats.includes(cur) ? cur : 'Events';
  }
  cpackCourseChanged();
}

function cpackMeta() {
  const v = (id) => (document.getElementById(id)?.value || '').trim();
  return {
    course: v('cpack-course').replace(/\s+/g, ' '),
    batch: v('cpack-batch'),
    year: Number(v('cpack-year')) || new Date().getFullYear(),
    wing: v('cpack-wing') || getDefaultWing(),
    status: v('cpack-status') || 'draft',
  };
}

const normCourse = (s) => String(s || '').toLowerCase().replace(/[^a-z0-9]+/g, '');

// Tell the user whether this course is new or already has material in the archive.
function cpackCourseChanged() {
  const el = document.getElementById('cpack-existing');
  if (!el) return;
  const { course } = cpackMeta();
  if (!course) {
    el.innerHTML = '<span class="cpack-hint">Type or pick a course to start.</span>';
    return;
  }
  const key = normCourse(course);
  const photos = (STATE.allPhotos || STATE.photos || []).filter((p) => p.status !== 'trash'
    && [p.courseName, p.courseDesignation].some((c) => normCourse(c) === key || (normCourse(c).startsWith(key) && key.length >= 4)));
  const docs = (STATE.allDocuments || STATE.documents || []).filter((d) => d.status !== 'trash' && normCourse(d.courseName) === key);
  const coursePhotos = photos.filter((p) => isCoursePhoto(p)).length;
  const eventItems = photos.length - coursePhotos;
  const inList = getGroupOptions('course').some((t) => normCourse(t.canonicalLabel) === key);
  if (photos.length || docs.length) {
    el.innerHTML = `<span class="cpack-exists">This course already exists in the archive: ${coursePhotos} course photograph(s), ${eventItems} event photo(s)/video(s), ${docs.length} document(s). New uploads will be added to it.</span>`;
  } else {
    el.innerHTML = `<span class="cpack-new">New course${inList ? ' (already in the Course list)' : ' — it will also be added to the Course list'}.</span>`;
  }
}

function cpackRows(kind) {
  CPACK[kind] = CPACK[kind] || [];
  return CPACK[kind];
}

function renderCpackList(kind) {
  const el = document.getElementById(`cpack-${kind}-list`);
  if (!el) return;
  el.innerHTML = cpackRows(kind).map((r) => `
    <div class="cpack-row ${escapeHtml(r.state)}">
      <span class="material-symbols-outlined">${r.state === 'done' ? 'check_circle' : r.state === 'error' ? 'error' : r.state === 'busy' ? 'progress_activity' : 'schedule'}</span>
      <span class="cpack-row-name">${escapeHtml(r.name)}</span>
      <span class="cpack-row-msg font-mono">${escapeHtml(r.msg || '')}</span>
      ${r.progress != null && r.state === 'busy' ? `<span class="cpack-bar"><span style="width:${Math.round(r.progress)}%"></span></span>` : ''}
    </div>`).join('');
}

function readAsDataUrl(file) {
  return new Promise((resolve, reject) => {
    const fr = new FileReader();
    fr.onload = () => resolve(fr.result);
    fr.onerror = () => reject(new Error('Could not read the file'));
    fr.readAsDataURL(file);
  });
}

function guessDocTypeFor(ext) {
  if (ext === 'pptx' || ext === 'ppt') return 'Lecture Presentation (PPT)';
  if (['xlsx', 'xls', 'csv'].includes(ext)) return 'Spreadsheet / Roster';
  return 'Course Syllabus / Precis';
}

async function cpackEnsureCourseTag(course) {
  if (!course || getGroupOptions('course').some((t) => normCourse(t.canonicalLabel) === normCourse(course))) return;
  try {
    await fetch('/api/v1/tags/bulk', { method: 'POST', headers: authHeaders(), body: JSON.stringify({ groupKey: 'course', labels: [course] }) });
  } catch (_) {}
}

// Upload a video with a progress bar (XMLHttpRequest reports upload progress; fetch does not).
function uploadVideoXhr(form, onProgress) {
  return new Promise((resolve) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', '/api/v1/videos?compact=1');
    const h = authHeaders(true);
    Object.entries(h).forEach(([k, v]) => xhr.setRequestHeader(k, v));
    xhr.upload.onprogress = (e) => { if (e.lengthComputable) onProgress((e.loaded / e.total) * 100); };
    xhr.onload = () => {
      let data = {};
      try { data = JSON.parse(xhr.responseText || '{}'); } catch (_) {}
      resolve({ ok: xhr.status >= 200 && xhr.status < 300, status: xhr.status, data });
    };
    xhr.onerror = () => resolve({ ok: false, status: 0, data: { message: 'Network error (is the server running?)' } });
    xhr.send(form);
  });
}

async function cpackUpload(kind) {
  if (CPACK.busy) { window.alert('An upload is already running — wait for it to finish.'); return; }
  const meta = cpackMeta();
  if (!meta.course) {
    window.alert('Choose the course first (step 1).');
    document.getElementById('cpack-course')?.focus();
    return;
  }
  const input = document.getElementById(`cpack-${kind === 'docs' ? 'doc' : kind}-files`);
  const files = [...((input && input.files) || [])];
  if (!files.length) { window.alert('Choose one or more files first.'); return; }

  const rows = cpackRows(kind);
  const startIdx = rows.length;
  files.forEach((f) => rows.push({ name: f.name, state: 'waiting', msg: 'Waiting…', file: f }));
  renderCpackList(kind);
  CPACK.busy = true;
  BULK_UPLOADING = true;
  CPACK.batch = CPACK.batch || `c${Date.now().toString(36)}`;
  await cpackEnsureCourseTag(meta.course);
  const courseLabel = [meta.course, meta.batch].filter(Boolean).join(' ');
  const maxMb = Number((STATE.settings || {}).maxUploadMb) || 50;
  let queuedOcr = 0;

  try {
    for (let i = startIdx; i < rows.length; i += 1) {
      const row = rows[i];
      const f = row.file;
      const ext = fileExt(f.name);
      row.state = 'busy';
      row.msg = 'Uploading…';
      renderCpackList(kind);
      try {
        if (kind === 'event' && isVideoFile(f)) {
          if (f.size > MAX_VIDEO_MB * 1048576) throw new Error(`larger than ${MAX_VIDEO_MB} MB`);
          const form = new FormData();
          form.append('file', f);
          const eventName = (document.getElementById('cpack-event-name')?.value || '').trim();
          form.append('title', eventName ? `${eventName} — ${courseLabel}` : `${courseLabel} — ${f.name.replace(/\.[^.]+$/, '')}`);
          form.append('category', document.getElementById('cpack-event-cat')?.value || 'Events');
          form.append('courseName', meta.course);
          form.append('batchNumber', meta.batch);
          form.append('year', String(meta.year));
          form.append('wing', meta.wing);
          form.append('status', meta.status);
          form.append('tags', JSON.stringify([meta.course, eventName].filter(Boolean)));
          row.progress = 0;
          const res = await uploadVideoXhr(form, (pct) => { row.progress = pct; row.msg = `Uploading video… ${Math.round(pct)}%`; renderCpackList(kind); });
          if (!res.ok) throw new Error(res.data.message || res.data.error || `HTTP ${res.status}`);
          row.msg = `Saved video ${res.data.photo.accessionId} — stored without AI analysis`;
        } else if (kind === 'course' || kind === 'event') {
          if (isVideoFile(f)) throw new Error('videos go in step 3 (event photographs & videos)');
          if (f.size > maxMb * 1048576) throw new Error(`larger than ${maxMb} MB`);
          const dataUrl = await readAsDataUrl(f);
          const isCourse = kind === 'course';
          const eventName = (document.getElementById('cpack-event-name')?.value || '').trim();
          const ocr = isCourse && document.getElementById('cpack-ocr')?.checked;
          const payload = {
            accessionId: '',
            title: isCourse ? `${courseLabel} — Course Photograph` : (eventName ? `${eventName} — ${courseLabel}` : `${courseLabel} — ${f.name.replace(/\.[^.]+$/, '')}`),
            category: isCourse ? 'Course Portrait' : (document.getElementById('cpack-event-cat')?.value || 'Events'),
            wing: meta.wing,
            courseName: meta.course,
            batchNumber: meta.batch,
            courseDesignation: courseLabel,
            year: meta.year,
            imageUrl: dataUrl,
            tags: [meta.course, eventName].filter(Boolean),
            status: meta.status,
            namedRoll: { sitting: [], standing1: [], standing2: [] },
            customMetadata: {},
            originalFileName: f.name,
            ...(ocr ? { ocrQueue: true, ocrBatch: CPACK.batch } : {}),
          };
          const res = await fetchWithServerRetry('/api/v1/photos?compact=1', { method: 'POST', headers: authHeaders(), body: JSON.stringify(payload) },
            (msg) => { row.msg = msg; renderCpackList(kind); });
          const data = await res.json().catch(() => ({}));
          if (!res.ok || !data.photo) throw new Error(data.message || data.error || `HTTP ${res.status}`);
          if (ocr) queuedOcr += 1;
          row.msg = `Saved ${data.photo.accessionId}${ocr ? ' — names will be read in the background' : ''}`;
        } else {
          if (f.size > maxMb * 1048576) throw new Error(`larger than ${maxMb} MB`);
          const form = new FormData();
          form.append('file', f);
          form.append('title', `${f.name.replace(/\.[^.]+$/, '').replace(/[_]+/g, ' ')}`);
          form.append('docType', guessDocTypeFor(ext));
          form.append('courseName', meta.course);
          form.append('batchNumber', meta.batch);
          form.append('year', String(meta.year));
          form.append('wing', meta.wing);
          form.append('status', meta.status);
          form.append('tags', JSON.stringify([meta.course]));
          form.append('asyncIndex', 'true');
          const res = await fetchWithServerRetry('/api/v1/docs?compact=1', { method: 'POST', headers: authHeaders(true), body: form },
            (msg) => { row.msg = msg; renderCpackList(kind); });
          const data = await res.json().catch(() => ({}));
          if (!res.ok || !data.document) throw new Error(data.message || data.error || `HTTP ${res.status}`);
          row.msg = `Saved ${data.document.accessionId} — text is being indexed`;
        }
        row.state = 'done';
      } catch (err) {
        row.state = 'error';
        row.msg = `Skipped — ${(err && err.message) || 'failed'}`;
      }
      row.progress = null;
      delete row.file;
      renderCpackList(kind);
    }
  } finally {
    CPACK.busy = false;
    BULK_UPLOADING = false;
    if (input) input.value = '';
  }
  await refreshBootstrap();
  cpackCourseChanged();
  if (queuedOcr && typeof refreshOcrPill === 'function') refreshOcrPill();
}

function cpackViewCourse() {
  const { course } = cpackMeta();
  switchView('search');
  const sel = document.getElementById('usearch-course');
  if (sel && course) {
    if (![...sel.options].some((o) => o.value === course)) sel.add(new Option(course, course));
    sel.value = course;
  }
  const q = document.getElementById('usearch-q');
  if (q) q.value = '';
  if (typeof runUniversalSearch === 'function') runUniversalSearch();
}
