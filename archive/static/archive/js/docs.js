let DOC_UPLOAD_FILE = null;
let DOC_UPLOAD_ORIG_NAME = '';
let DOCS_SEARCH_TIMER = null;
let ACTIVE_DOC_ITEM = null;
let ACTIVE_DOC_CHUNKS = [];

function safeDocUrl(url) {
  const u = String(url ?? '').trim();
  return u.startsWith('/docs/') && !u.includes('..') ? u : '#';
}

function toggleDocsFilters() {
  const toolbar = document.getElementById('docs-toolbar-collapse');
  if (toolbar && toolbar.classList.contains('collapsed')) {
    toggleDocsToolbar(true);
  }
  const box = document.getElementById('docs-filters-collapse');
  const btn = document.getElementById('docs-filters-toggle-btn');
  const lbl = document.getElementById('docs-filters-toggle-label');
  if (!box) return;
  const open = box.classList.toggle('open');
  if (btn) btn.setAttribute('aria-expanded', open ? 'true' : 'false');
  if (lbl) lbl.textContent = open ? 'Less Filters' : 'More Filters';
}

function toggleDocsToolbar(forceOpen) {
  const box = document.getElementById('docs-toolbar-collapse');
  const btn = document.getElementById('docs-toolbar-toggle-btn');
  const lbl = document.getElementById('docs-toolbar-toggle-label');
  if (!box) return;
  const shouldOpen = typeof forceOpen === 'boolean' ? forceOpen : box.classList.contains('collapsed');
  box.classList.toggle('collapsed', !shouldOpen);
  if (btn) btn.setAttribute('aria-expanded', shouldOpen ? 'true' : 'false');
  if (lbl) lbl.textContent = shouldOpen ? 'Hide Filter Sidebar' : 'Show Filter Sidebar';
}

function toggleDocReaderToolbar(forceOpen) {
  const bar = document.getElementById('doc-reader-toolbar');
  const btn = document.getElementById('doc-reader-toolbar-btn');
  const lbl = document.getElementById('doc-reader-toolbar-label');
  if (!bar) return;
  const open = typeof forceOpen === 'boolean' ? forceOpen : !bar.classList.contains('open');
  bar.classList.toggle('open', open);
  // Opened for editing (Manage → Edit): document on the left, edit form beside it.
  const shell = bar.closest('.doc-reader-shell');
  if (shell) shell.classList.toggle('side-panel', open && shell.dataset.editMode === '1');
  if (btn) btn.setAttribute('aria-expanded', open ? 'true' : 'false');
  if (lbl) lbl.textContent = open ? 'Hide Toolbar' : 'Show Toolbar';
}

function toggleDocUploadCard(mode) {
  const single = document.getElementById('docs-upload-card');
  const bulk = document.getElementById('docs-bulk-card');
  if (!single || !bulk) return;
  if (mode === 'single' || mode === 'doc') {
    single.style.display = 'flex';
    bulk.style.display = 'none';
  } else if (mode === 'bulk' || mode === 'doc_bulk') {
    bulk.style.display = 'flex';
    single.style.display = 'none';
  } else {
    single.style.display = 'none';
    bulk.style.display = 'none';
  }
}

const DEFAULT_KNOWLEDGE_TOPICS = [
  'Handbook / Manual',
  'SOP / Standing Order',
  'Lecture Presentation (PPT)',
  'Course Syllabus / Precis',
  'Research Paper / Article',
  'Spreadsheet / Roster',
  'Circular / Notice',
];

function renderDocsTopicAndTagFilters() {
  const docs = STATE.documents || [];
  const topicWrap = document.getElementById('docs-topic-pills');
  const tagWrap = document.getElementById('docs-tag-pills');
  const activeTopic = document.getElementById('docs-filter-type')?.value || '';
  const activeTag = document.getElementById('docs-filter-tag')?.value || '';

  if (topicWrap) {
    const counts = new Map();
    docs.forEach((d) => {
      const t = (d.docType || '').trim() || 'Article';
      counts.set(t, (counts.get(t) || 0) + 1);
    });
    const orderedTopics = [...new Set([
      ...DEFAULT_KNOWLEDGE_TOPICS.filter((t) => counts.has(t) || !docs.length),
      ...[...counts.keys()].sort(),
    ])];
    const pills = [
      `<button type="button" class="doc-filter-pill ${activeTopic === '' ? 'active' : ''}" onclick="selectDocsTopic('')">All Topics <span class="doc-pill-count">${docs.length}</span></button>`,
      ...orderedTopics.map((topic) => {
        const isOn = activeTopic === topic;
        const cnt = counts.get(topic) || 0;
        return `<button type="button" class="doc-filter-pill ${isOn ? 'active' : ''}" onclick="selectDocsTopic('${escapeJsAttr(topic)}')">${escapeHtml(topic)} <span class="doc-pill-count">${cnt}</span></button>`;
      }),
    ];
    topicWrap.innerHTML = pills.join('');
  }

  if (tagWrap) {
    const tagCounts = new Map();
    docs.forEach((d) => {
      (d.tags || []).forEach((rawT) => {
        const t = String(rawT || '').trim();
        if (t) tagCounts.set(t, (tagCounts.get(t) || 0) + 1);
      });
    });
    const sortedTags = [...tagCounts.entries()].sort((a, b) => (b[1] - a[1]) || a[0].localeCompare(b[0]));
    if (!sortedTags.length) {
      tagWrap.innerHTML = `<button type="button" class="doc-filter-pill ${activeTag === '' ? 'active' : ''}" onclick="filterDocsByTag('')">All Tags</button>`;
    } else {
      const tagPills = [
        `<button type="button" class="doc-filter-pill ${activeTag === '' ? 'active' : ''}" onclick="filterDocsByTag('')">All Tags</button>`,
        ...sortedTags.map(([tag, cnt]) => {
          const isOn = activeTag === tag;
          return `<button type="button" class="doc-filter-pill ${isOn ? 'active' : ''}" onclick="filterDocsByTag('${escapeJsAttr(tag)}')">#${escapeHtml(tag)} <span class="doc-pill-count">${cnt}</span></button>`;
        }),
      ];
      tagWrap.innerHTML = tagPills.join('');
    }
  }
}

function populateDocsFilterSelects() {
  const docs = STATE.documents || [];
  const wingOpts = buildGroupOptionsHtml('wing', '', { allowOther: false });
  const upWing = document.getElementById('doc-up-wing');
  if (upWing) {
    const cur = upWing.value;
    upWing.innerHTML = '<option value="">Select Wing...</option>' + wingOpts;
    if (cur) upWing.value = cur;
  }

  const fWing = document.getElementById('docs-filter-wing');
  if (fWing) {
    const cur = fWing.value;
    const wings = [...new Set([...getGroupOptions('wing').map((t) => t.canonicalLabel), ...docs.map((d) => d.wing).filter(Boolean)])].sort();
    fWing.innerHTML = '<option value="">All Wings</option>' + wings.map((w) => `<option value="${escapeHtml(w)}">${escapeHtml(w)}</option>`).join('');
    if (cur) fWing.value = cur;
  }

  const fYear = document.getElementById('docs-filter-year');
  if (fYear) {
    const cur = fYear.value;
    const years = [...new Set(docs.map((d) => d.year).filter(Boolean))].sort((a, b) => b - a);
    fYear.innerHTML = '<option value="">All Years</option>' + years.map((y) => `<option value="${escapeHtml(y)}">${escapeHtml(y)}</option>`).join('');
    if (cur) fYear.value = cur;
  }

  const fCourse = document.getElementById('docs-filter-course');
  if (fCourse) {
    const cur = fCourse.value;
    const courses = [...new Set([...getGroupOptions('course').map((t) => t.canonicalLabel), ...docs.map((d) => d.courseName).filter(Boolean)])]
      .sort((a, b) => a.localeCompare(b, undefined, { numeric: true }));
    fCourse.innerHTML = '<option value="">All Courses</option>' + courses.map((c) => `<option value="${escapeHtml(c)}">${escapeHtml(c)}</option>`).join('');
    if (cur) fCourse.value = cur;
  }

  const fTag = document.getElementById('docs-filter-tag');
  if (fTag) {
    const cur = fTag.value;
    const tags = [...new Set(docs.flatMap((d) => d.tags || []).filter(Boolean))].sort();
    fTag.innerHTML = '<option value="">All Tags</option>' + tags.map((t) => `<option value="${escapeHtml(t)}">${escapeHtml(t)}</option>`).join('');
    if (cur) fTag.value = cur;
  }

  renderDocsTopicAndTagFilters();
}

function syncDocDateFields() {
  const val = document.getElementById('doc-up-date').value;
  const m = /^(\d{4})-(\d{2})/.exec(val || '');
  if (!m) return;
  document.getElementById('doc-up-year').value = m[1];
  const idx = parseInt(m[2], 10);
  if (idx >= 1 && idx <= 12) {
    document.getElementById('doc-up-month').value = MONTH_NAMES_LIST[idx - 1];
  }
}

async function handleDocFilePicked(e) {
  const file = e.target.files && e.target.files[0];
  if (!file) return;
  const st = document.getElementById('doc-up-ai-status');
  const fb = document.getElementById('doc-up-feedback');
  fb.textContent = '';
  const sizeErr = typeof checkUploadSize === 'function' ? checkUploadSize(file) : '';
  if (sizeErr) {
    fb.style.color = 'var(--danger)';
    fb.textContent = sizeErr;
    e.target.value = '';
    return;
  }
  DOC_UPLOAD_FILE = file;
  DOC_UPLOAD_ORIG_NAME = file.name;
  st.textContent = `Streaming & extracting "${file.name}" offline...`;
  try {
    const fd = new FormData();
    fd.append('file', file);
    fd.append('filename', file.name);
    const res = await fetch('/api/v1/docs/analyze', {
      method: 'POST',
      headers: authHeaders(true),
      body: fd,
    });
    const data = await res.json();
    if (!res.ok) {
      st.textContent = (data && (data.message || data.error)) || 'Extraction failed; fill fields manually.';
      return;
    }
    const f = data.fields || {};
    if (f.title) document.getElementById('doc-up-title').value = f.title;
    if (f.docType) document.getElementById('doc-up-type').value = f.docType;
    if (f.author) document.getElementById('doc-up-author').value = f.author;
    if (f.wing) {
      const wSel = document.getElementById('doc-up-wing');
      if (![...wSel.options].some((o) => o.value === f.wing)) {
        wSel.add(new Option(f.wing, f.wing));
      }
      wSel.value = f.wing;
    }
    if (f.courseName) document.getElementById('doc-up-course').value = f.courseName;
    if (f.batchNumber) document.getElementById('doc-up-batch').value = f.batchNumber;
    if (f.captureDate) document.getElementById('doc-up-date').value = f.captureDate;
    if (f.year) document.getElementById('doc-up-year').value = f.year;
    if (f.captureMonth) document.getElementById('doc-up-month').value = f.captureMonth;
    if (f.summary) document.getElementById('doc-up-summary').value = f.summary;
    const tagVal = Array.isArray(f.tags) ? f.tags.join(', ') : String(f.tags || '').trim();
    if (tagVal) {
      document.getElementById('doc-up-tags').value = tagVal;
    }
    st.textContent = `Extracted ${data.chunkCount || data.pageCount || 0} section(s) via ${data.llmSource || 'offline parser'}`;
  } catch (err) {
    st.textContent = err.message || 'Document analysis failed.';
  }
}

function pollDocIndexingStatus(docId, statusEl) {
  let attempts = 0;
  const timer = setInterval(async () => {
    attempts += 1;
    if (attempts > 30) {
      clearInterval(timer);
      return;
    }
    try {
      const res = await fetch(`/api/v1/docs/${encodeURIComponent(docId)}`, { headers: authHeaders() });
      if (!res.ok) return;
      const data = await res.json();
      const doc = data.document;
      if (doc && doc.indexingStatus !== 'pending' && doc.indexingStatus !== 'indexing') {
        clearInterval(timer);
        const idx = (STATE.documents || []).findIndex((x) => x.id === doc.id);
        if (idx >= 0) STATE.documents[idx] = doc;
        renderDocsGrid();
        if (statusEl) {
          statusEl.textContent = `Saved ${doc.fileName} (${(data.chunks || []).length} indexed section(s), ${doc.indexingStatus})`;
        }
      }
    } catch (_) {}
  }, 800);
}

function mergeDocAuthorCourseTags(rawTags, author = '', courseName = '', batchNumber = '') {
  const base = Array.isArray(rawTags)
    ? rawTags.map((x) => String(x || '').trim()).filter(Boolean)
    : String(rawTags || '').split(',').map((x) => x.trim()).filter(Boolean);
  const out = [];
  const seen = new Set();
  const addTag = (val) => {
    const clean = String(val || '').replace(/\s+/g, ' ').trim();
    if (!clean) return;
    const low = clean.toLowerCase();
    if (seen.has(low)) return;
    seen.add(low);
    out.push(clean);
  };
  base.forEach(addTag);
  if ((STATE.settings || {}).autoTagAuthorCourse === false) return out;
  if (author) {
    String(author).split(/[,;\n]+/).forEach((part) => {
      const cand = part.trim();
      if (cand && !['un-named', 'unnamed', 'unknown', 'none', 'n/a', 'na'].includes(cand.toLowerCase())) {
        addTag(cand);
      }
    });
  }
  const cClean = String(courseName || '').replace(/\s+/g, ' ').trim();
  const bClean = String(batchNumber || '').replace(/\s+/g, ' ').trim();
  if (cClean) {
    addTag(cClean);
    if (bClean && !cClean.toLowerCase().includes(bClean.toLowerCase())) {
      addTag(`${cClean} ${bClean}`);
    }
  }
  return out;
}

async function submitDocUpload(e) {
  e.preventDefault();
  const fb = document.getElementById('doc-up-feedback');
  if (!DOC_UPLOAD_FILE) {
    fb.style.color = 'var(--danger)';
    fb.textContent = 'Select a PDF, Word, PowerPoint, Excel, or Text file first.';
    return;
  }
  fb.style.color = 'var(--secondary)';
  fb.textContent = 'Uploading file & indexing searchable chunks...';

  const fd = new FormData();
  fd.append('file', DOC_UPLOAD_FILE);
  fd.append('originalFileName', DOC_UPLOAD_ORIG_NAME);
  fd.append('title', document.getElementById('doc-up-title').value.trim());
  fd.append('docType', document.getElementById('doc-up-type').value);
  fd.append('visibility', document.getElementById('doc-up-visibility').value);
  const docAuthor = document.getElementById('doc-up-author').value.trim();
  const docCourse = document.getElementById('doc-up-course').value.trim();
  const docBatch = document.getElementById('doc-up-batch').value.trim();
  const mergedDocTags = mergeDocAuthorCourseTags(
    document.getElementById('doc-up-tags').value,
    docAuthor,
    docCourse,
    docBatch
  );
  fd.append('author', docAuthor);
  fd.append('wing', document.getElementById('doc-up-wing').value);
  fd.append('courseName', docCourse);
  fd.append('batchNumber', docBatch);
  fd.append('captureDate', document.getElementById('doc-up-date').value);
  fd.append('year', String(Number(document.getElementById('doc-up-year').value) || 2025));
  fd.append('captureMonth', document.getElementById('doc-up-month').value);
  fd.append('summary', document.getElementById('doc-up-summary').value.trim());
  fd.append('tags', mergedDocTags.join(', '));
  fd.append('status', document.getElementById('doc-up-status')?.value || (STATE.settings || {}).defaultPostStatus || 'published');
  fd.append('customMetadata', JSON.stringify(collectCustomFields('doc-up')));

  const res = await fetch('/api/v1/docs', {
    method: 'POST',
    headers: authHeaders(true),
    body: fd,
  });
  const data = await res.json();
  if (!res.ok) {
    fb.style.color = 'var(--danger)';
    fb.textContent = (data && (data.message || data.error)) || 'Save failed.';
    return;
  }
  fb.style.color = 'var(--success)';
  if (data.queuedAsync) {
    fb.textContent = `Saved as ${data.document.fileName} — indexing pages in background...`;
    pollDocIndexingStatus(data.document.id, fb);
  } else {
    fb.textContent = `Saved as ${data.document.fileName} (${data.indexedChunks || 0} indexed chunks)`;
  }
  DOC_UPLOAD_FILE = null;
  DOC_UPLOAD_ORIG_NAME = '';
  document.getElementById('doc-upload-form').reset();
  if (data.document.status && data.document.status !== 'published') {
    fb.textContent += ` • Saved as ${data.document.status === 'pending' ? 'Pending Review' : 'Draft'} (not yet public)`;
  }
  applyBootstrap(data.bootstrap);
  if (typeof applyUploadDefaults === 'function') applyUploadDefaults(true);
}

let DOC_BULK_RUNNING = false;
let DOC_BULK_SKIPPED = []; // File objects that failed in the last run (for "Retry Skipped")

function docBulkRow(progressEl, file) {
  const row = document.createElement('div');
  row.className = 'meta-box font-mono doc-bulk-row';
  row.style.fontSize = '12px';
  row.innerHTML = `<span class="doc-bulk-state">Queued</span> — <strong>${escapeHtml(file.name)}</strong> <span class="doc-bulk-detail"></span>`;
  progressEl.appendChild(row);
  const set = (state, detail, color) => {
    row.querySelector('.doc-bulk-state').textContent = state;
    row.querySelector('.doc-bulk-detail').textContent = detail ? `— ${detail}` : '';
    row.style.color = color || '';
  };
  return { row, set };
}

// Each document: extract → save immediately → next. Any failure skips that document only.
async function runBulkDocUpload(opts = {}) {
  if (DOC_BULK_RUNNING) return;
  const filesInput = document.getElementById('doc-bulk-files');
  const progressEl = document.getElementById('doc-bulk-progress');
  const summaryEl = document.getElementById('doc-bulk-summary');
  const startBtn = document.getElementById('doc-bulk-start-btn');
  const retryBtn = document.getElementById('doc-bulk-retry-btn');
  const files = opts.retrySkipped
    ? DOC_BULK_SKIPPED.slice()
    : (filesInput && filesInput.files ? Array.from(filesInput.files) : []);
  if (!files.length) {
    summaryEl.style.color = 'var(--danger)';
    summaryEl.textContent = opts.retrySkipped ? 'Nothing to retry.' : 'Choose one or more document files first.';
    return;
  }
  const vis = document.getElementById('doc-bulk-vis').value || 'public';
  const status = (STATE.settings || {}).bulkUploadStatus || 'draft';
  DOC_BULK_RUNNING = true;
  if (startBtn) startBtn.disabled = true;
  if (retryBtn) retryBtn.style.display = 'none';
  progressEl.innerHTML = '';
  const rows = files.map((f) => docBulkRow(progressEl, f));
  let lastBootstrap = null;
  let saved = 0;
  const skipped = [];
  try {
    for (let i = 0; i < files.length; i += 1) {
      const file = files[i];
      const ui = rows[i];
      summaryEl.style.color = 'var(--secondary)';
      summaryEl.textContent = `Processing ${i + 1} of ${files.length} • ${saved} saved • ${skipped.length} skipped`;
      const tooBig = typeof checkUploadSize === 'function' ? checkUploadSize(file) : '';
      if (tooBig) { ui.set('Skipped', tooBig, 'var(--danger)'); skipped.push(file); continue; }
      try {
        ui.set('Extracting…', '', 'var(--secondary)');
        const afd = new FormData();
        afd.append('file', file);
        afd.append('filename', file.name);
        const aRes = await fetchWithServerRetry('/api/v1/docs/analyze', { method: 'POST', headers: authHeaders(true), body: afd },
          (msg) => ui.set('Waiting…', msg, 'var(--secondary)'));
        const aData = await aRes.json().catch(() => ({}));
        if (!aRes.ok || !aData.fields) {
          ui.set('Skipped', `extraction failed: ${(aData && (aData.message || aData.error)) || `HTTP ${aRes.status}`}`, 'var(--danger)');
          skipped.push(file);
          continue;
        }
        const f = aData.fields;
        ui.set('Saving…', f.title || '', 'var(--secondary)');
        const sfd = new FormData();
        sfd.append('file', file);
        sfd.append('originalFileName', file.name);
        sfd.append('title', f.title || file.name.replace(/\.[^.]+$/, ''));
        sfd.append('docType', f.docType || 'Handbook / Manual');
        sfd.append('visibility', vis);
        sfd.append('author', f.author || '');
        sfd.append('wing', f.wing || '');
        sfd.append('courseName', f.courseName || '');
        sfd.append('batchNumber', f.batchNumber || '');
        sfd.append('captureDate', f.captureDate || '');
        sfd.append('year', String(f.year || new Date().getFullYear()));
        sfd.append('captureMonth', f.captureMonth || '');
        sfd.append('summary', f.summary || '');
        sfd.append('tags', JSON.stringify(mergeDocAuthorCourseTags(f.tags || [], f.author || '', f.courseName || '', f.batchNumber || '')));
        sfd.append('status', status);
        const sRes = await fetchWithServerRetry('/api/v1/docs', { method: 'POST', headers: authHeaders(true), body: sfd },
          (msg) => ui.set('Waiting…', msg, 'var(--secondary)'));
        const sData = await sRes.json().catch(() => ({}));
        if (!sRes.ok || !sData.document) {
          ui.set('Skipped', `save failed: ${(sData && (sData.message || sData.error)) || `HTTP ${sRes.status}`}`, 'var(--danger)');
          skipped.push(file);
          continue;
        }
        saved += 1;
        lastBootstrap = sData.bootstrap || lastBootstrap;
        ui.set('Saved', `${sData.document.accessionId} • ${sData.document.fileName}${sData.queuedAsync ? ' (indexing in background…)' : ` (${sData.indexedChunks || 0} chunks)`}`, 'var(--success)');
        if (sData.queuedAsync) pollDocIndexingStatus(sData.document.id, ui.row.querySelector('.doc-bulk-detail'));
      } catch (err) {
        ui.set('Skipped', (err && err.message) || 'network error', 'var(--danger)');
        skipped.push(file);
      }
    }
  } finally {
    DOC_BULK_RUNNING = false;
    if (startBtn) startBtn.disabled = false;
  }
  DOC_BULK_SKIPPED = skipped;
  if (retryBtn) retryBtn.style.display = skipped.length ? '' : 'none';
  summaryEl.style.color = skipped.length ? 'var(--danger)' : 'var(--success)';
  summaryEl.textContent = `Done: ${saved} saved${saved ? ` as ${status === 'pending' ? 'Pending Review' : status}` : ''} • ${skipped.length} skipped`
    + (skipped.length ? ' — press Retry Skipped, or upload those one by one.' : '.');
  if (lastBootstrap) applyBootstrap(lastBootstrap);
}

function scheduleDocsSearch() {
  clearTimeout(DOCS_SEARCH_TIMER);
  DOCS_SEARCH_TIMER = setTimeout(runDocsSearch, 260);
}

async function runDocsSearch() {
  const params = new URLSearchParams();
  const q = (document.getElementById('docs-search-input')?.value || '').trim();
  const docType = document.getElementById('docs-filter-type')?.value || '';
  const wing = document.getElementById('docs-filter-wing')?.value || '';
  const month = document.getElementById('docs-filter-month')?.value || '';
  const year = document.getElementById('docs-filter-year')?.value || '';
  const tag = document.getElementById('docs-filter-tag')?.value || '';
  const vis = document.getElementById('docs-filter-vis')?.value || '';
  const course = document.getElementById('docs-filter-course')?.value || '';

  if (q) params.set('q', q);
  if (course) params.set('course', course);
  if (docType) params.set('docType', docType);
  if (wing) params.set('wing', wing);
  if (month) params.set('month', month);
  if (year) params.set('year', year);
  if (tag) params.set('tag', tag);
  if (vis && STATE.authenticated) params.set('visibility', vis);
  params.set('status', 'published');

  const res = await fetch(`/api/v1/docs?${params.toString()}`, { headers: authHeaders() });
  if (!res.ok) return;
  const data = await res.json();
  renderDocsGrid(data.documents || [], { query: q, semanticActive: Boolean(data.semanticActive) });
}

function selectDocsTopic(topic) {
  const el = document.getElementById('docs-filter-type');
  if (el) {
    el.value = el.value === topic ? '' : topic;
    runDocsSearch();
  }
}

function clearDocsFilters() {
  ['docs-search-input', 'docs-filter-type', 'docs-filter-wing', 'docs-filter-month', 'docs-filter-year', 'docs-filter-tag', 'docs-filter-vis', 'docs-filter-course', 'docs-sort'].forEach((id) => {
    const el = document.getElementById(id);
    if (el) el.value = '';
  });
  runDocsSearch();
}

function filterDocsByTag(tag) {
  const el = document.getElementById('docs-filter-tag');
  if (el) {
    el.value = (tag && el.value === tag) ? '' : tag;
    runDocsSearch();
  }
}

let DOCS_PAGE = 1;
let DOCS_LIST_KEY = '';
let DOCS_LAST_ARGS = [null, {}];
let DOC_NAV_IDS = [];

function goDocsPage(page) {
  DOCS_PAGE = page;
  renderDocsGrid(...DOCS_LAST_ARGS);
  document.getElementById('docs-grid')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
}

function renderDocsGrid(customList = null, searchMeta = {}) {
  const grid = document.getElementById('docs-grid');
  const statusEl = document.getElementById('docs-search-status');
  renderDocsTopicAndTagFilters();
  if (!grid) return;
  const docSort = document.getElementById('docs-sort')?.value || '';
  const docCourse = document.getElementById('docs-filter-course')?.value || '';
  const list = sortArchiveList((customList !== null ? customList : (STATE.documents || []))
    .filter(isPublishedItem)
    .filter((d) => !docCourse || (d.courseName || '') === docCourse), docSort);
  DOC_NAV_IDS = list.map((d) => d.id);
  const listKey = `${searchMeta.query || ''}|${DOC_NAV_IDS.join(',')}`;
  if (listKey !== DOCS_LIST_KEY) {
    DOCS_LIST_KEY = listKey;
    DOCS_PAGE = 1;
  }
  const perPage = getPerPage('docs');
  const pages = Math.max(1, Math.ceil(list.length / perPage));
  DOCS_PAGE = Math.min(Math.max(1, DOCS_PAGE), pages);
  DOCS_LAST_ARGS = [customList, searchMeta];
  const docCols = typeof getScreenColumns === 'function' ? getScreenColumns('docs') : new Set(['author', 'course']);
  const activeTag = document.getElementById('docs-filter-tag')?.value || '';
  const activeTopic = document.getElementById('docs-filter-type')?.value || '';
  if (statusEl) {
    const scopeParts = [];
    if (activeTopic) scopeParts.push(`Topic: ${activeTopic}`);
    if (activeTag) scopeParts.push(`Tag: #${activeTag}`);
    const scopeNote = scopeParts.length ? ` (${scopeParts.join(' • ')})` : '';
    if (searchMeta.query) {
      statusEl.textContent = `Found ${list.length} matching article(s) for "${searchMeta.query}"${scopeNote}${searchMeta.semanticActive ? ' • Ollama Semantic Search Active' : ''}.`;
    } else {
      statusEl.textContent = `Showing ${list.length} available publication(s)${scopeNote}.`;
    }
  }
  if (!list.length) {
    grid.innerHTML = '<div class="meta-box" style="grid-column:1/-1;padding:24px;">No publications matched the active topic or tag filters. Try clearing filters or selecting All Topics.</div>';
    if (typeof renderPagination === 'function') renderPagination('docs-pagination', 1, 0, perPage, 'goDocsPage');
    return;
  }
  const pageList = list.slice((DOCS_PAGE - 1) * perPage, DOCS_PAGE * perPage);
  if (typeof renderPagination === 'function') {
    renderPagination('docs-pagination', DOCS_PAGE, list.length, perPage, 'goDocsPage');
  }
  grid.innerHTML = renderWithGroupHeads(pageList, list, docSort, (d) => {
    const bylineParts = [
      d.author && docCols.has('author') ? `By ${d.author}` : '',
      d.wing,
      docCols.has('course') ? [d.courseName, d.batchNumber].filter(Boolean).join(' ') : '',
      [d.captureMonth, d.year].filter(Boolean).join(' '),
    ].filter(Boolean);
    const staffMeta = STATE.authenticated ? [
      docCols.has('accession') ? d.accessionId : '',
      docCols.has('uploader') && d.uploadedBy ? `Uploaded by @${d.uploadedBy}` : '',
      docCols.has('checksum') && d.originalChecksum ? `SHA-256 ${String(d.originalChecksum).slice(0, 12)}…` : '',
    ].filter(Boolean) : [];
    const excerpt = d.snippet || d.summary || 'Open publication to read full indexed sections offline.';
    return `
    <article class="doc-blog-card">
      <div class="doc-blog-body">
        <div class="doc-blog-toprow">
          <div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap;">
            <button type="button" class="tag-chip doc-topic-badge" onclick="selectDocsTopic('${escapeJsAttr(d.docType || '')}')">${escapeHtml(d.docType || 'Article')}</button>
            <span class="tag-chip" style="background:var(--primary);color:#fff;border-color:var(--primary);font-weight:700;">${escapeHtml((d.fileExt || 'DOC').toUpperCase())}</span>
            ${d.pageCount ? `<span class="tag-chip">${escapeHtml(d.pageCount)} section(s)</span>` : ''}
          </div>
          ${d.indexingStatus === 'pending' || d.indexingStatus === 'indexing' ? `<span class="tag-chip" style="background:#E8F1FF;border-color:#9DBAE8;color:#1D4E89;">Indexing...</span>` : ''}
          ${d.visibility === 'staff_only'
            ? '<span class="tag-chip" style="background:#FFF3CD;border-color:#E0B84D;color:#7D5500;font-weight:600;">Staff Only</span>'
            : ''}
        </div>

        <h3 class="doc-blog-title" onclick="openDocViewerModal('${escapeJsAttr(d.id)}')">${escapeHtml(d.title)}</h3>
        ${bylineParts.length ? `<div class="doc-blog-byline">${escapeHtml(bylineParts.join(' • '))}</div>` : ''}
        ${staffMeta.length ? `<div class="font-mono" style="font-size:10px;color:var(--text-muted);">${escapeHtml(staffMeta.join(' • '))}</div>` : ''}

        ${d.bestLocationLabel ? `
          <div class="meta-box" style="padding:10px 12px;font-size:12px;line-height:1.5;">
            <div class="font-mono" style="font-size:10px;color:var(--secondary);font-weight:700;margin-bottom:4px;">MATCH IN ${escapeHtml(d.bestLocationLabel.toUpperCase())}${d.matchedChunkCount ? ` (${d.matchedChunkCount} hit${d.matchedChunkCount > 1 ? 's' : ''})` : ''}</div>
            <div>${escapeHtml(excerpt)}</div>
          </div>
        ` : `<p class="doc-blog-excerpt">${escapeHtml(excerpt)}</p>`}

        ${(d.tags || []).length ? `
          <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:2px;">
            ${(d.tags || []).map((t) => `<button type="button" class="tag-chip doc-inline-tag ${activeTag === t ? 'active' : ''}" onclick="filterDocsByTag('${escapeJsAttr(t)}')">#${escapeHtml(t)}</button>`).join('')}
          </div>
        ` : ''}
      </div>

      <div class="doc-blog-footer">
        <button type="button" class="btn-primary" style="flex:1;justify-content:center;" onclick="openDocViewerModal('${escapeJsAttr(d.id)}')">
          <span class="material-symbols-outlined" style="font-size:16px;">article</span>
          <span>Read Article</span>
        </button>
        <a href="${escapeHtml(safeDocUrl(d.fileUrl))}" target="_blank" class="btn-outline" download="${escapeHtml(d.fileName)}" title="Download ${escapeHtml(d.fileName)}">
          <span class="material-symbols-outlined" style="font-size:16px;">download</span>
        </a>
      </div>
    </article>
  `;
  });
}

async function openDocViewerModal(docId, opts = {}) {
  const modal = document.getElementById('doc-viewer-modal');
  const res = await fetch(`/api/v1/docs/${encodeURIComponent(docId)}`, { headers: authHeaders() });
  const data = await res.json();
  if (!res.ok) {
    window.alert((data && (data.message || data.error)) || 'Failed to open document.');
    return;
  }
  const d = data.document;
  ACTIVE_DOC_ITEM = d;
  ACTIVE_DOC_CHUNKS = data.chunks || [];

  document.getElementById('doc-viewer-badges').innerHTML = `
    <span class="tag-chip" style="background:var(--primary);color:#fff;border-color:var(--primary);">${escapeHtml((d.fileExt || '').toUpperCase())}</span>
    <span class="tag-chip">${escapeHtml(d.docType)}</span>
    <span class="tag-chip">${d.visibility === 'staff_only' ? 'Staff Only' : 'Public'}</span>
  `;
  document.getElementById('doc-viewer-title').textContent = d.title;
  document.getElementById('doc-viewer-filename').textContent = `${d.accessionId} • Saved file: ${d.fileName}`;
  const dl = document.getElementById('doc-viewer-download');
  const safeUrl = safeDocUrl(d.fileUrl);
  dl.href = safeUrl;
  dl.setAttribute('download', d.fileName);

  const iframe = document.getElementById('doc-viewer-iframe');
  const render = ensureDocRenderBox();
  render.innerHTML = '';
  if (d.fileExt === 'pdf' && safeUrl !== '#') {
    iframe.src = safeUrl;
    iframe.style.display = 'block';
    setDocTextHeading(false);
  } else {
    iframe.src = 'about:blank';
    iframe.style.display = 'none';
    // Word, PowerPoint, Excel, scans/images, text… are drawn right here on the site.
    loadDocRendering(d);
  }

  document.getElementById('doc-viewer-summary-box').textContent = d.summary || 'No abstract/summary entered.';
  document.getElementById('doc-viewer-meta-grid').innerHTML = [
    ['Author / Office', d.author || '—'],
    ['Wing / Faculty', d.wing || '—'],
    ['Course & Batch', [d.courseName, d.batchNumber].filter(Boolean).join(' • ') || '—'],
    ['Date / Month / Year', [d.captureDate, d.captureMonth, d.year].filter(Boolean).join(' • ') || '—'],
  ].map(([k, v]) => `<div class="meta-box" style="padding:8px;"><div class="meta-label">${escapeHtml(k)}</div><div style="font-size:13px;">${escapeHtml(v)}</div></div>`).join('');

  document.getElementById('doc-viewer-tags').innerHTML = (d.tags || []).map((t) => `<span class="tag-chip">#${escapeHtml(t)}</span>`).join('');

  const activeQ = (document.getElementById('docs-search-input')?.value || '').trim();
  document.getElementById('doc-viewer-chunk-filter').value = activeQ;
  renderActiveDocChunks();

  const editForm = document.getElementById('doc-edit-form');
  if (STATE.authenticated && STATE.currentUser) {
    editForm.style.display = 'flex';
    document.getElementById('doc-edit-title').value = d.title || '';
    document.getElementById('doc-edit-type').value = d.docType || 'Document';
    document.getElementById('doc-edit-visibility').value = d.visibility || 'public';
    document.getElementById('doc-edit-month').value = d.captureMonth || '';
    document.getElementById('doc-edit-year').value = d.year || 2025;
    document.getElementById('doc-edit-wing').value = d.wing || '';
    document.getElementById('doc-edit-course').value = d.courseName || '';
    document.getElementById('doc-edit-author').value = d.author || '';
    document.getElementById('doc-edit-summary').value = d.summary || '';
    document.getElementById('doc-edit-tags').value = (d.tags || []).join(', ');
    const docStatusSel = document.getElementById('doc-edit-status');
    if (docStatusSel) docStatusSel.value = d.status === 'trash' ? 'draft' : (d.status || 'published');
    renderCustomFields('doc-edit', d.customMetadata || {});
    document.getElementById('doc-edit-feedback').textContent = '';
  } else {
    editForm.style.display = 'none';
  }

  if (typeof updateDocViewerNav === 'function') updateDocViewerNav(d.id);
  const shell = modal.querySelector('.doc-reader-shell');
  if (shell && !opts.preserveToolbar) shell.dataset.editMode = opts.openToolbar && STATE.authenticated && STATE.currentUser ? '1' : '';
  if (opts.openToolbar) {
    toggleDocReaderToolbar(true);
  } else if (!opts.preserveToolbar) {
    toggleDocReaderToolbar(false);
  }
  modal.classList.add('open');
}

function renderActiveDocChunks() {
  const el = document.getElementById('doc-viewer-chunks');
  const filterQ = (document.getElementById('doc-viewer-chunk-filter')?.value || '').trim().toLowerCase();
  if (!el) return;
  const chunks = filterQ
    ? ACTIVE_DOC_CHUNKS.filter((c) => (c.content || '').toLowerCase().includes(filterQ) || (c.locationLabel || '').toLowerCase().includes(filterQ))
    : ACTIVE_DOC_CHUNKS;
  if (!chunks.length) {
    el.innerHTML = '<div class="meta-box" style="font-size:12px;">No extracted page/slide text matched this filter.</div>';
    return;
  }
  el.innerHTML = chunks.map((c) => `
    <div class="meta-box" style="padding:10px;background:#fff;">
      <div class="font-mono" style="font-size:11px;font-weight:700;color:var(--secondary);margin-bottom:4px;">${escapeHtml(c.locationLabel)}</div>
      <div style="font-size:13px;line-height:1.5;white-space:pre-wrap;">${escapeHtml(c.content)}</div>
    </div>
  `).join('');
}

function ensureDocRenderBox() {
  let box = document.getElementById('doc-viewer-render');
  if (!box) {
    box = document.createElement('div');
    box.id = 'doc-viewer-render';
    box.className = 'doc-render';
    const iframe = document.getElementById('doc-viewer-iframe');
    iframe.insertAdjacentElement('afterend', box);
  }
  return box;
}

function setDocTextHeading(rendered) {
  const h = document.getElementById('doc-viewer-chunks-heading');
  if (h) h.textContent = rendered ? 'TEXT FOUND IN THIS DOCUMENT (SEARCHABLE)' : 'DOCUMENT PAGES / SLIDES / SECTIONS';
}

let DOC_RENDER_SEQ = 0;
async function loadDocRendering(d) {
  const box = ensureDocRenderBox();
  const seq = ++DOC_RENDER_SEQ;
  box.innerHTML = '<div class="doc-render-loading"><span class="material-symbols-outlined">progress_activity</span> Opening document…</div>';
  let data = null;
  try {
    const res = await fetch(`/api/v1/docs/${encodeURIComponent(d.id)}/preview`, { headers: authHeaders() });
    data = await res.json().catch(() => null);
    if (!res.ok) throw new Error((data && (data.message || data.error)) || `HTTP ${res.status}`);
  } catch (err) {
    if (seq !== DOC_RENDER_SEQ) return;
    box.innerHTML = `<div class="doc-render-note">Could not open this document here (${escapeHtml(err.message)}). Use <strong>Open / Download</strong> for the original.</div>`;
    setDocTextHeading(false);
    return;
  }
  if (seq !== DOC_RENDER_SEQ) return; // user moved to another document
  if (data.kind === 'pdf') {
    box.innerHTML = '';
    const iframe = document.getElementById('doc-viewer-iframe');
    iframe.src = data.url;
    iframe.style.display = 'block';
    setDocTextHeading(true);
    return;
  }
  // Server-rendered HTML: all text is escaped server-side; only data: images are embedded.
  box.innerHTML = (data.note ? `<div class="doc-render-note">${escapeHtml(data.note)}</div>` : '') + (data.html || '');
  setDocTextHeading(true);
}

function closeDocViewerModal() {
  const modal = document.getElementById('doc-viewer-modal');
  const iframe = document.getElementById('doc-viewer-iframe');
  if (iframe) iframe.src = 'about:blank';
  DOC_RENDER_SEQ += 1;
  const render = document.getElementById('doc-viewer-render');
  if (render) render.innerHTML = '';
  if (modal) modal.classList.remove('open');
}

async function saveEditingDoc(e) {
  e.preventDefault();
  if (!ACTIVE_DOC_ITEM) return;
  const fb = document.getElementById('doc-edit-feedback');
  const res = await fetch(`/api/v1/docs/${encodeURIComponent(ACTIVE_DOC_ITEM.id)}`, {
    method: 'PATCH',
    headers: authHeaders(),
    body: JSON.stringify({
      title: document.getElementById('doc-edit-title').value.trim(),
      docType: document.getElementById('doc-edit-type').value,
      visibility: document.getElementById('doc-edit-visibility').value,
      captureMonth: document.getElementById('doc-edit-month').value,
      year: Number(document.getElementById('doc-edit-year').value) || 2025,
      wing: document.getElementById('doc-edit-wing').value.trim(),
      courseName: document.getElementById('doc-edit-course').value.trim(),
      author: document.getElementById('doc-edit-author').value.trim(),
      summary: document.getElementById('doc-edit-summary').value.trim(),
      tags: mergeDocAuthorCourseTags(
        document.getElementById('doc-edit-tags').value,
        document.getElementById('doc-edit-author').value.trim(),
        document.getElementById('doc-edit-course').value.trim()
      ).join(', '),
      status: document.getElementById('doc-edit-status')?.value || ACTIVE_DOC_ITEM.status || 'published',
      customMetadata: collectCustomFields('doc-edit'),
    }),
  });
  const data = await res.json();
  if (!res.ok) {
    fb.style.color = 'var(--danger)';
    fb.textContent = (data && (data.message || data.error)) || 'Update failed.';
    return;
  }
  applyBootstrap(data.bootstrap);
  await openDocViewerModal(ACTIVE_DOC_ITEM.id, { preserveToolbar: true });
  document.getElementById('doc-edit-feedback').style.color = 'var(--success)';
  document.getElementById('doc-edit-feedback').textContent = `Saved (${data.document.fileName})`;
}

async function deleteEditingDoc() {
  if (!ACTIVE_DOC_ITEM) return;
  if (!window.confirm(`Move "${ACTIVE_DOC_ITEM.title}" to Trash? You can restore it from Manage → Trash.`)) return;
  const data = await runBulkRequest('doc', [ACTIVE_DOC_ITEM.id], 'trash');
  if (data) closeDocViewerModal();
}

async function rescanEditingDocOcr() {
  if (!ACTIVE_DOC_ITEM) return;
  const btn = document.getElementById('doc-edit-rescan-btn');
  const fb = document.getElementById('doc-edit-feedback');
  if (btn) btn.disabled = true;
  if (fb) {
    fb.style.color = 'var(--secondary)';
    fb.textContent = 'Rescanning OCR & re-indexing chunks...';
  }
  try {
    const res = await fetch(`/api/v1/docs/${encodeURIComponent(ACTIVE_DOC_ITEM.id)}/rescan`, {
      method: 'POST',
      headers: authHeaders(),
      body: JSON.stringify({ apply: false }),
    });
    const data = await res.json();
    if (!res.ok) {
      if (fb) {
        fb.style.color = 'var(--danger)';
        fb.textContent = (data && (data.message || data.error)) || 'Rescan failed.';
      }
      return;
    }
    ACTIVE_DOC_CHUNKS = data.chunks || [];
    renderActiveDocChunks();
    const f = data.fields || {};
    if (f.title) document.getElementById('doc-edit-title').value = f.title;
    if (f.docType) document.getElementById('doc-edit-type').value = f.docType;
    if (f.wing) document.getElementById('doc-edit-wing').value = f.wing;
    if (f.courseName) document.getElementById('doc-edit-course').value = f.courseName;
    if (f.author) document.getElementById('doc-edit-author').value = f.author;
    if (f.captureMonth) document.getElementById('doc-edit-month').value = f.captureMonth;
    if (f.year) document.getElementById('doc-edit-year').value = f.year;
    if (f.summary) document.getElementById('doc-edit-summary').value = f.summary;
    const tagVal = Array.isArray(f.tags) ? f.tags.join(', ') : String(f.tags || '').trim();
    if (tagVal) document.getElementById('doc-edit-tags').value = tagVal;
    if (fb) {
      fb.style.color = 'var(--success)';
      fb.textContent = `Re-indexed ${data.indexedChunks || 0} section(s) via ${data.llmSource || 'offline extractor'}. Click Save Changes to persist.`;
    }
  } finally {
    if (btn) btn.disabled = false;
  }
}

