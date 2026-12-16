/* Manage console: WordPress-style status views, bulk actions, quick edit,
   grid/list view, pagination and per-user Screen Options. */

let MANAGE_KIND = 'all';
let MANAGE_STATUS = 'all';
let MANAGE_PAGE = 1;
let MANAGE_SELECTED = new Set();
let MANAGE_QUICK_EDIT = '';
let MANAGE_ROWS = [];

const MANAGE_STATUS_VIEWS = [
  { key: 'all', label: 'All' },
  { key: 'published', label: 'Published' },
  { key: 'pending', label: 'Pending Review' },
  { key: 'draft', label: 'Draft' },
  { key: 'trash', label: 'Trash' },
];

function manageKey(kind, id) {
  return `${kind}:${id}`;
}

function resetManagePage() {
  MANAGE_PAGE = 1;
}

function setManageKind(kind) {
  MANAGE_KIND = kind || 'all';
  ['all', 'photos', 'docs'].forEach((k) => {
    const btn = document.getElementById(`manage-tab-${k}`);
    if (btn) btn.className = MANAGE_KIND === k ? 'btn-primary' : 'btn-outline';
  });
  MANAGE_PAGE = 1;
  MANAGE_SELECTED.clear();
  renderManagePanel();
}

function setManageStatus(status) {
  MANAGE_STATUS = status || 'all';
  MANAGE_PAGE = 1;
  MANAGE_SELECTED.clear();
  MANAGE_QUICK_EDIT = '';
  renderManagePanel();
}

function getManageViewMode() {
  const opts = (STATE.currentUser && STATE.currentUser.screenOptions && STATE.currentUser.screenOptions.manage) || {};
  return opts.viewMode === 'grid' ? 'grid' : 'list';
}

function setManageViewMode(mode) {
  if (!STATE.currentUser) return;
  const so = { ...(STATE.currentUser.screenOptions || {}) };
  so.manage = { ...(so.manage || {}), viewMode: mode === 'grid' ? 'grid' : 'list' };
  STATE.currentUser.screenOptions = so;
  renderManagePanel();
  persistScreenOptions({ manage: { viewMode: so.manage.viewMode } });
}

function populateManageFilters() {
  const photos = STATE.allPhotos || STATE.photos || [];
  const docs = STATE.allDocuments || STATE.documents || [];

  const typeSel = document.getElementById('manage-type-filter');
  if (typeSel) {
    const cur = typeSel.value;
    const vals = [
      ...new Set([
        ...photos.map((p) => p.category).filter(Boolean),
        ...docs.map((d) => d.docType).filter(Boolean),
      ]),
    ].sort();
    typeSel.innerHTML =
      '<option value="">All Categories &amp; Types</option>' +
      vals.map((v) => `<option value="${escapeHtml(v)}">${escapeHtml(v)}</option>`).join('');
    if (cur) typeSel.value = cur;
  }

  const wingSel = document.getElementById('manage-wing-filter');
  if (wingSel) {
    const cur = wingSel.value;
    const wings = [
      ...new Set([
        ...photos.map((p) => p.wing).filter(Boolean),
        ...docs.map((d) => d.wing).filter(Boolean),
      ]),
    ].sort();
    wingSel.innerHTML =
      '<option value="">All Wings</option>' +
      wings.map((w) => `<option value="${escapeHtml(w)}">${escapeHtml(w)}</option>`).join('');
    if (cur) wingSel.value = cur;
  }

  const yearSel = document.getElementById('manage-year-filter');
  if (yearSel) {
    const cur = yearSel.value;
    const years = [
      ...new Set([
        ...photos.map((p) => p.year).filter(Boolean),
        ...docs.map((d) => d.year).filter(Boolean),
      ]),
    ].sort((a, b) => b - a);
    yearSel.innerHTML =
      '<option value="">All Years</option>' +
      years.map((y) => `<option value="${escapeHtml(y)}">${escapeHtml(y)}</option>`).join('');
    if (cur) yearSel.value = cur;
  }
}

function clearManageFilters() {
  ['manage-search-input', 'manage-type-filter', 'manage-wing-filter', 'manage-month-filter', 'manage-year-filter', 'manage-vis-filter'].forEach((id) => {
    const el = document.getElementById(id);
    if (el) el.value = '';
  });
  MANAGE_STATUS = 'all';
  setManageKind('all');
}

function collectManageRows() {
  const photos = STATE.allPhotos || STATE.photos || [];
  const docs = STATE.allDocuments || STATE.documents || [];
  const q = (document.getElementById('manage-search-input')?.value || '').trim().toLowerCase();
  const typeF = (document.getElementById('manage-type-filter')?.value || '').trim().toLowerCase();
  const wingF = (document.getElementById('manage-wing-filter')?.value || '').trim().toLowerCase();
  const monthF = (document.getElementById('manage-month-filter')?.value || '').trim().toLowerCase();
  const yearF = (document.getElementById('manage-year-filter')?.value || '').trim();
  const visF = (document.getElementById('manage-vis-filter')?.value || '').trim().toLowerCase();

  const base = [];
  if (MANAGE_KIND !== 'docs') {
    photos.forEach((p) => {
      if (visF) return;
      if (typeF && (p.category || '').toLowerCase() !== typeF) return;
      if (wingF && (p.wing || '').toLowerCase() !== wingF) return;
      if (monthF && (p.captureMonth || '').toLowerCase() !== monthF) return;
      if (yearF && String(p.year || '') !== yearF) return;
      if (q && !matchesSearchQuery(p, q) && !(p.imageFilename || '').toLowerCase().includes(q)) return;
      base.push({ kind: 'photo', item: p });
    });
  }
  if (MANAGE_KIND !== 'photos') {
    docs.forEach((d) => {
      if (visF && (d.visibility || '').toLowerCase() !== visF) return;
      if (typeF && (d.docType || '').toLowerCase() !== typeF) return;
      if (wingF && (d.wing || '').toLowerCase() !== wingF) return;
      if (monthF && (d.captureMonth || '').toLowerCase() !== monthF) return;
      if (yearF && String(d.year || '') !== yearF) return;
      if (q) {
        const blob = [d.title, d.accessionId, d.docType, d.wing, d.courseName, d.author, d.fileName, d.summary, ...(d.tags || [])].join(' ').toLowerCase();
        if (!blob.includes(q)) return;
      }
      base.push({ kind: 'doc', item: d });
    });
  }

  const counts = { all: 0, published: 0, pending: 0, draft: 0, trash: 0 };
  base.forEach(({ item }) => {
    const st = item.status || 'published';
    if (counts[st] !== undefined) counts[st] += 1;
    if (st !== 'trash') counts.all += 1;
  });

  const rows = base.filter(({ item }) => {
    const st = item.status || 'published';
    return MANAGE_STATUS === 'all' ? st !== 'trash' : st === MANAGE_STATUS;
  });
  rows.sort((a, b) => Number(b.item.year || 0) - Number(a.item.year || 0) || String(a.item.title).localeCompare(String(b.item.title)));
  return { rows, counts };
}

function renderManageStatusTabs(counts) {
  const nav = document.getElementById('manage-status-tabs');
  if (!nav) return;
  nav.innerHTML = MANAGE_STATUS_VIEWS.map((v, i) => `
    ${i ? '<span class="status-views-sep" aria-hidden="true">|</span>' : ''}
    <button type="button" class="status-view ${MANAGE_STATUS === v.key ? 'current' : ''}" onclick="setManageStatus('${v.key}')" aria-pressed="${MANAGE_STATUS === v.key}">
      ${escapeHtml(v.label)} <span class="status-count">(${counts[v.key] || 0})</span>
    </button>`).join('');
}

function renderBulkActionOptions() {
  const sel = document.getElementById('manage-bulk-action');
  if (!sel) return;
  const cur = sel.value;
  const opts = MANAGE_STATUS === 'trash'
    ? [
        ['', 'Bulk Actions'],
        ['restore', 'Restore'],
        ['delete_permanently', 'Delete Permanently'],
      ]
    : [
        ['', 'Bulk Actions'],
        ['add_tags', 'Add Tags'],
        ['remove_tags', 'Remove Tags'],
        ['set_category', 'Change Category / Doc Type'],
        ['set_visibility:public', 'Set Visibility: Public (docs)'],
        ['set_visibility:staff_only', 'Set Visibility: Staff Only (docs)'],
        ['set_status:published', 'Set Status: Published'],
        ['set_status:pending', 'Set Status: Pending Review'],
        ['set_status:draft', 'Set Status: Draft'],
        ['rescan_ocr', 'Re-run OCR / Re-index'],
        ['trash', 'Move to Trash'],
      ];
  sel.innerHTML = opts.map(([v, l]) => `<option value="${v}">${escapeHtml(l)}</option>`).join('');
  sel.value = opts.some(([v]) => v === cur) ? cur : '';
  renderBulkValueControl();
}

function renderBulkValueControl() {
  const wrap = document.getElementById('manage-bulk-value-wrap');
  const action = document.getElementById('manage-bulk-action')?.value || '';
  if (!wrap) return;
  if (action === 'add_tags' || action === 'remove_tags') {
    const existing = document.getElementById('manage-bulk-value');
    if (existing && existing.dataset.mode === 'tags') return;
    wrap.innerHTML = `<input id="manage-bulk-value" data-mode="tags" class="input-control" style="max-width:260px;" placeholder="Tags, comma-separated" list="manage-bulk-tag-options" aria-label="Tags" />
      <datalist id="manage-bulk-tag-options">${(STATE.tags || []).map((t) => `<option value="${escapeHtml(t.canonicalLabel)}"></option>`).join('')}</datalist>`;
  } else if (action === 'set_category') {
    const cats = typeof categoryTreeOrder === 'function' ? categoryTreeOrder() : (STATE.categories || []).map((c) => ({ cat: c, depth: 0 }));
    const docTypes = [...new Set([...(STATE.documents || []), ...(STATE.allDocuments || [])].map((d) => d.docType).filter(Boolean)
      .concat(['Handbook / Manual', 'SOP / Standing Order', 'Lecture Presentation (PPT)', 'Course Syllabus / Precis', 'Research Paper / Article', 'Spreadsheet / Roster', 'Circular / Notice']))];
    wrap.innerHTML = `<select id="manage-bulk-value" data-mode="category" class="select-control" style="max-width:260px;" aria-label="Category">
      <optgroup label="Photo Categories">${cats.map(({ cat, depth }) => `<option value="photo::${escapeHtml(cat.name)}">${'— '.repeat(depth)}${escapeHtml(cat.name)}</option>`).join('')}</optgroup>
      <optgroup label="Document Types">${docTypes.map((t) => `<option value="doc::${escapeHtml(t)}">${escapeHtml(t)}</option>`).join('')}</optgroup>
    </select>`;
  } else {
    wrap.innerHTML = '';
  }
}

function updateManageSelectionUi() {
  const countEl = document.getElementById('manage-selection-count');
  const pageKeys = [...document.querySelectorAll('#manage-list [data-select-key]')].map((el) => el.getAttribute('data-select-key'));
  if (countEl) {
    // WordPress-style: after ticking the whole page, offer to select every matching item on all pages.
    const total = (MANAGE_ROWS || []).length;
    const pageAll = pageKeys.length > 0 && pageKeys.every((k) => MANAGE_SELECTED.has(k));
    if (!MANAGE_SELECTED.size) {
      countEl.textContent = '';
    } else if (total > pageKeys.length && MANAGE_SELECTED.size >= total) {
      countEl.innerHTML = `<strong>All ${total} items on every page are selected.</strong> <button type="button" class="link-btn" onclick="clearManageSelection()">Clear selection</button>`;
    } else if (pageAll && total > pageKeys.length) {
      countEl.innerHTML = `${MANAGE_SELECTED.size} selected (this page only). <button type="button" class="link-btn" onclick="selectAllManageRows()">Select all ${total} items on every page</button>`;
    } else {
      countEl.textContent = `${MANAGE_SELECTED.size} selected`;
    }
  }
  const allBox = document.getElementById('manage-select-all');
  if (allBox) {
    const sel = pageKeys.filter((k) => MANAGE_SELECTED.has(k)).length;
    allBox.checked = pageKeys.length > 0 && sel === pageKeys.length;
    allBox.indeterminate = sel > 0 && sel < pageKeys.length;
  }
}

function toggleManageSelect(key, checked) {
  if (checked) MANAGE_SELECTED.add(key);
  else MANAGE_SELECTED.delete(key);
  const card = document.querySelector(`#manage-list [data-row-key="${CSS.escape(key)}"]`);
  if (card) card.classList.toggle('is-selected', checked);
  updateManageSelectionUi();
}

function selectAllManageRows() {
  (MANAGE_ROWS || []).forEach((r) => MANAGE_SELECTED.add(manageKey(r.kind, r.item.id)));
  document.querySelectorAll('#manage-list [data-select-key]').forEach((el) => { el.checked = true; });
  updateManageSelectionUi();
}

function clearManageSelection() {
  MANAGE_SELECTED.clear();
  document.querySelectorAll('#manage-list [data-select-key]').forEach((el) => { el.checked = false; });
  document.querySelectorAll('#manage-list .is-selected').forEach((el) => el.classList.remove('is-selected'));
  updateManageSelectionUi();
}

function toggleManageSelectAll(checked) {
  document.querySelectorAll('#manage-list [data-select-key]').forEach((el) => {
    el.checked = checked;
    toggleManageSelect(el.getAttribute('data-select-key'), checked);
  });
}

function goManagePage(page) {
  MANAGE_PAGE = page;
  MANAGE_QUICK_EDIT = '';
  renderManagePanel();
  document.getElementById('manage-list')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
}

function manageStatusBadge(item) {
  const st = item.status || 'published';
  if (st === 'published') return '';
  return statusBadgeHtml(st);
}

function manageMetaLine(kind, item, cols) {
  const parts = [];
  if (kind === 'photo') {
    parts.push(item.wing);
    if (cols.has('course')) parts.push(item.courseDesignation || item.courseName);
    parts.push([item.captureMonth, item.year].filter(Boolean).join(' '));
    if (cols.has('file') && item.imageFilename) parts.push(`File: ${item.imageFilename}`);
  } else {
    if (cols.has('author') && item.author) parts.push(`By ${item.author}`);
    parts.push(item.wing);
    if (cols.has('course')) parts.push(item.courseName);
    parts.push([item.captureMonth, item.year].filter(Boolean).join(' '));
    if (cols.has('file') && item.fileName) parts.push(`File: ${item.fileName}`);
  }
  if (cols.has('uploader') && item.uploadedBy) parts.push(`@${item.uploadedBy}`);
  if (cols.has('checksum') && item.originalChecksum) parts.push(`SHA-256 ${String(item.originalChecksum).slice(0, 12)}…`);
  return parts.filter(Boolean).join(' • ');
}

function manageActionsHtml(kind, item, faceOn) {
  const id = escapeJsAttr(item.id);
  if ((item.status || 'published') === 'trash') {
    return `
      <button type="button" class="btn-outline" onclick="restoreFromManage('${kind}', '${id}')">
        <span class="material-symbols-outlined" style="font-size:16px;">restore_from_trash</span><span>Restore</span>
      </button>
      <button type="button" class="btn-danger" onclick="deletePermanentlyFromManage('${kind}', '${id}')">
        <span class="material-symbols-outlined" style="font-size:16px;">delete_forever</span><span>Delete Permanently</span>
      </button>`;
  }
  const editFn = kind === 'photo' ? `openEditPhotoModal('${id}')` : `openDocViewerModal('${id}', { openToolbar: true })`;
  const rescanFn = kind === 'photo' ? `rescanPhotoFromManage('${id}')` : `rescanDocFromManage('${id}')`;
  return `
    <button type="button" class="btn-primary" onclick="${editFn}">
      <span class="material-symbols-outlined" style="font-size:16px;">edit</span><span>Edit</span>
    </button>
    <button type="button" class="btn-outline" onclick="toggleQuickEdit('${kind}', '${id}')" aria-expanded="${MANAGE_QUICK_EDIT === manageKey(kind, item.id)}">
      <span class="material-symbols-outlined" style="font-size:16px;">bolt</span><span>Quick Edit</span>
    </button>
${item.mediaType === 'video' ? '' : `    <button type="button" class="btn-outline" onclick="${rescanFn}" title="Rescan OCR">
      <span class="material-symbols-outlined" style="font-size:16px;">document_scanner</span><span>Rescan</span>
    </button>`}
    ${kind === 'photo' && faceOn && item.mediaType !== 'video' ? `
      <button type="button" class="btn-outline" onclick="openFaceTaggingModal('${id}')">
        <span class="material-symbols-outlined" style="font-size:16px;">face</span><span>Faces</span>
      </button>` : ''}
    <button type="button" class="btn-danger" onclick="trashFromManage('${kind}', '${id}')" title="Move to Trash">
      <span class="material-symbols-outlined" style="font-size:16px;">delete</span><span>Trash</span>
    </button>`;
}

function manageRowHtml({ kind, item }, cols, faceOn, viewMode) {
  const key = manageKey(kind, item.id);
  const checked = MANAGE_SELECTED.has(key);
  const isVideo = kind === 'photo' && item.mediaType === 'video';
  const thumb = kind === 'photo'
    ? `<span class="manage-thumb-wrap"><img src="${escapeHtml(safeImageUrl(item.imageUrl))}" alt="" class="manage-thumb" loading="lazy" />${isVideo ? '<span class="material-symbols-outlined manage-thumb-play">play_circle</span>' : ''}</span>`
    : `<div class="manage-thumb manage-thumb-doc">${escapeHtml((item.fileExt || 'DOC').toUpperCase())}</div>`;
  const kindChip = isVideo
    ? '<span class="tag-chip" style="background:#7a3e9d;color:#fff;border-color:#7a3e9d;font-weight:700;">VIDEO</span>'
    : kind === 'photo'
    ? '<span class="tag-chip" style="background:var(--primary);color:#fff;border-color:var(--primary);font-weight:700;">PHOTO</span>'
    : '<span class="tag-chip" style="background:var(--secondary);color:#fff;border-color:var(--secondary);font-weight:700;">DOCUMENT</span>';
  const typeChip = `<span class="tag-chip">${escapeHtml(kind === 'photo' ? item.category : item.docType)}</span>`;
  const visChip = kind === 'doc' ? `<span class="tag-chip">${item.visibility === 'staff_only' ? 'Staff Only' : 'Public'}</span>` : '';
  const statusChip = cols.has('status') ? manageStatusBadge(item) : '';
  const accession = cols.has('accession') ? `<span class="font-mono" style="font-size:11px;color:var(--secondary);">${escapeHtml(item.accessionId)}</span>` : '';
  const tagsLine = cols.has('tags') && (item.tags || []).length
    ? `<div class="manage-tags">${item.tags.slice(0, 8).map((t) => `<span class="tag-chip tag-chip-sm">#${escapeHtml(t)}</span>`).join('')}${item.tags.length > 8 ? `<span class="font-mono" style="font-size:10px;">+${item.tags.length - 8}</span>` : ''}</div>`
    : '';
  const quick = MANAGE_QUICK_EDIT === key ? quickEditFormHtml(kind, item) : '';

  return `
    <div class="archival-card manage-row ${viewMode === 'grid' ? 'manage-row-grid' : ''} ${checked ? 'is-selected' : ''}" data-row-key="${escapeHtml(key)}">
      <div class="manage-row-main">
        <label class="manage-check" title="Select">
          <input type="checkbox" data-select-key="${escapeHtml(key)}" ${checked ? 'checked' : ''} onchange="toggleManageSelect('${escapeJsAttr(key)}', this.checked)" aria-label="Select ${escapeHtml(item.title)}" />
        </label>
        ${thumb}
        <div class="manage-row-body">
          <div class="manage-chips">${kindChip}${typeChip}${visChip}${statusChip}${accession}</div>
          <div class="font-serif manage-title">${escapeHtml(item.title)}</div>
          <div class="font-mono manage-meta">${escapeHtml(manageMetaLine(kind, item, cols))}</div>
          ${tagsLine}
        </div>
        <div class="manage-actions">${manageActionsHtml(kind, item, faceOn)}</div>
      </div>
      ${quick}
    </div>`;
}

function renderManagePanel() {
  const listEl = document.getElementById('manage-list');
  const badgeEl = document.getElementById('manage-summary-badge');
  const statusEl = document.getElementById('manage-status');
  if (!listEl || !STATE.authenticated) return;

  const photos = STATE.allPhotos || STATE.photos || [];
  const docs = STATE.allDocuments || STATE.documents || [];
  if (badgeEl) {
    badgeEl.textContent = `${photos.filter((p) => p.status !== 'trash').length} Photos • ${docs.filter((d) => d.status !== 'trash').length} Documents`;
  }

  const { rows, counts } = collectManageRows();
  MANAGE_ROWS = rows;
  renderManageStatusTabs(counts);
  renderBulkActionOptions();

  // Drop selections that are no longer visible in this view
  const visibleKeys = new Set(rows.map((r) => manageKey(r.kind, r.item.id)));
  [...MANAGE_SELECTED].forEach((k) => { if (!visibleKeys.has(k)) MANAGE_SELECTED.delete(k); });

  const perPage = getPerPage('manage');
  const pages = Math.max(1, Math.ceil(rows.length / perPage));
  MANAGE_PAGE = Math.min(Math.max(1, MANAGE_PAGE), pages);
  const pageRows = rows.slice((MANAGE_PAGE - 1) * perPage, MANAGE_PAGE * perPage);

  const viewMode = getManageViewMode();
  listEl.classList.toggle('manage-grid', viewMode === 'grid');
  document.getElementById('manage-view-list')?.classList.toggle('active', viewMode === 'list');
  document.getElementById('manage-view-grid')?.classList.toggle('active', viewMode === 'grid');

  if (statusEl) {
    statusEl.textContent = MANAGE_STATUS === 'trash'
      ? `${rows.length} item(s) in Trash. Restore them, or delete permanently (removes the file from disk).`
      : `Showing ${rows.length} record(s). Tick items and use Bulk Actions, or Quick Edit a row inline.`;
  }

  if (!pageRows.length) {
    listEl.innerHTML = `<div class="meta-box" style="padding:22px;">${MANAGE_STATUS === 'trash' ? 'Trash is empty.' : 'No photographs or documents match your current management filters.'}</div>`;
  } else {
    const cols = getScreenColumns('manage');
    const faceOn = typeof isFaceRecognitionEnabled === 'function' && isFaceRecognitionEnabled();
    listEl.innerHTML = pageRows.map((r) => manageRowHtml(r, cols, faceOn, viewMode)).join('');
    pageRows.forEach(({ kind, item }) => {
      if (MANAGE_QUICK_EDIT === manageKey(kind, item.id)) {
        initTagTokenBox(`qe-tags-${kind}-${item.id}`, kind === 'photo' ? (item.contentType || 'course_photo') : 'document');
      }
    });
  }
  renderPagination('manage-pagination', MANAGE_PAGE, rows.length, perPage, 'goManagePage');
  updateManageSelectionUi();
}

/* ---------------- Quick Edit ---------------- */

function toggleQuickEdit(kind, id) {
  const key = manageKey(kind, id);
  MANAGE_QUICK_EDIT = MANAGE_QUICK_EDIT === key ? '' : key;
  renderManagePanel();
  if (MANAGE_QUICK_EDIT) {
    setTimeout(() => document.getElementById(`qe-title-${kind}-${id}`)?.focus(), 0);
  }
}

function quickEditFormHtml(kind, item) {
  const sfx = `${kind}-${item.id}`;
  const months = ['', 'January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
  const monthOpts = months.map((m) => `<option value="${m}" ${m === (item.captureMonth || '') ? 'selected' : ''}>${m || 'Month...'}</option>`).join('');
  const statusOpts = [['published', 'Published'], ['pending', 'Pending Review'], ['draft', 'Draft']]
    .map(([v, l]) => `<option value="${v}" ${v === (item.status || 'published') ? 'selected' : ''}>${l}</option>`).join('');
  let typeCtrl;
  if (kind === 'photo') {
    const cats = typeof categoryTreeOrder === 'function' ? categoryTreeOrder() : (STATE.categories || []).map((c) => ({ cat: c, depth: 0 }));
    const names = cats.map(({ cat }) => cat.name);
    typeCtrl = `<select id="qe-type-${sfx}" class="select-control">
      ${cats.map(({ cat, depth }) => `<option value="${escapeHtml(cat.name)}" ${cat.name === item.category ? 'selected' : ''}>${'— '.repeat(depth)}${escapeHtml(cat.name)}</option>`).join('')}
      ${names.includes(item.category) ? '' : `<option value="${escapeHtml(item.category)}" selected>${escapeHtml(item.category)}</option>`}
    </select>`;
  } else {
    const types = ['Handbook / Manual', 'SOP / Standing Order', 'Lecture Presentation (PPT)', 'Course Syllabus / Precis', 'Research Paper / Article', 'Spreadsheet / Roster', 'Circular / Notice'];
    typeCtrl = `<select id="qe-type-${sfx}" class="select-control">${types.map((t) => `<option value="${escapeHtml(t)}" ${t === item.docType ? 'selected' : ''}>${escapeHtml(t)}</option>`).join('')}</select>`;
  }
  return `
    <form class="quick-edit" onsubmit="saveQuickEdit(event, '${kind}', '${escapeJsAttr(item.id)}')">
      <div class="kicker" style="margin:0;">QUICK EDIT</div>
      <div class="quick-edit-grid">
        <div style="grid-column:span 2;"><label class="meta-label" for="qe-title-${sfx}">Title</label><input id="qe-title-${sfx}" class="input-control" value="${escapeHtml(item.title)}" required /></div>
        <div><label class="meta-label" for="qe-type-${sfx}">${kind === 'photo' ? 'Category' : 'Document Type'}</label>${typeCtrl}</div>
        <div><label class="meta-label" for="qe-course-${sfx}">Course</label><input id="qe-course-${sfx}" class="input-control" value="${escapeHtml(item.courseName || '')}" /></div>
        <div><label class="meta-label" for="qe-month-${sfx}">Month</label><select id="qe-month-${sfx}" class="select-control">${monthOpts}</select></div>
        <div><label class="meta-label" for="qe-year-${sfx}">Year</label><input id="qe-year-${sfx}" type="number" class="input-control" value="${escapeHtml(item.year || '')}" /></div>
        ${kind === 'doc' ? `<div><label class="meta-label" for="qe-vis-${sfx}">Visibility</label><select id="qe-vis-${sfx}" class="select-control">
          <option value="public" ${item.visibility !== 'staff_only' ? 'selected' : ''}>Public</option>
          <option value="staff_only" ${item.visibility === 'staff_only' ? 'selected' : ''}>Staff Only</option></select></div>` : ''}
        <div><label class="meta-label" for="qe-status-${sfx}">Status</label><select id="qe-status-${sfx}" class="select-control">${statusOpts}</select></div>
        <div style="grid-column:1/-1;"><label class="meta-label" for="qe-tags-${sfx}">Tags</label><input id="qe-tags-${sfx}" class="input-control" value="${escapeHtml((item.tags || []).join(', '))}" /></div>
      </div>
      <div style="display:flex;gap:8px;align-items:center;justify-content:flex-end;">
        <span id="qe-feedback-${sfx}" class="font-mono" style="font-size:11px;color:var(--danger);"></span>
        <button type="button" class="btn-outline" onclick="toggleQuickEdit('${kind}', '${escapeJsAttr(item.id)}')">Cancel</button>
        <button type="submit" class="btn-primary">Update</button>
      </div>
    </form>`;
}

async function saveQuickEdit(e, kind, id) {
  e.preventDefault();
  const sfx = `${kind}-${id}`;
  const val = (p) => (document.getElementById(`qe-${p}-${sfx}`)?.value || '').trim();
  const payload = {
    title: val('title'),
    courseName: val('course'),
    captureMonth: val('month'),
    year: Number(val('year')) || undefined,
    status: val('status'),
    tags: val('tags'),
  };
  if (kind === 'photo') payload.category = val('type');
  else {
    payload.docType = val('type');
    payload.visibility = val('vis');
  }
  const url = kind === 'photo' ? `/api/v1/photos/${encodeURIComponent(id)}` : `/api/v1/docs/${encodeURIComponent(id)}`;
  const res = await fetch(url, { method: 'PATCH', headers: authHeaders(), body: JSON.stringify(payload) });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const fb = document.getElementById(`qe-feedback-${sfx}`);
    if (fb) fb.textContent = data.message || data.error || 'Update failed.';
    return;
  }
  MANAGE_QUICK_EDIT = '';
  applyBootstrap(data.bootstrap);
  flashManageFeedback(`Updated "${payload.title}".`, true);
}

/* ---------------- Row & bulk actions ---------------- */

function flashManageFeedback(msg, ok = true) {
  const fb = document.getElementById('manage-bulk-feedback');
  if (!fb) return;
  fb.style.color = ok ? 'var(--success)' : 'var(--danger)';
  fb.textContent = msg;
  clearTimeout(flashManageFeedback._t);
  flashManageFeedback._t = setTimeout(() => { fb.textContent = ''; }, 15000);
}

async function trashFromManage(kind, id) {
  const data = await runBulkRequest(kind, [id], 'trash');
  if (data) flashManageFeedback('Moved 1 item to Trash.', true);
}

async function restoreFromManage(kind, id) {
  const data = await runBulkRequest(kind, [id], 'restore');
  if (data) flashManageFeedback('Restored 1 item as Draft.', true);
}

async function deletePermanentlyFromManage(kind, id) {
  const item = kind === 'photo' ? findPhotoById(id) : findDocById(id);
  if (!window.confirm(`Delete "${item ? item.title : id}" permanently? The file is removed from disk and this cannot be undone.`)) return;
  const data = await runBulkRequest(kind, [id], 'delete_permanently');
  if (data) flashManageFeedback('Deleted 1 item permanently.', true);
}

async function applyManageBulkAction() {
  const raw = document.getElementById('manage-bulk-action')?.value || '';
  if (!raw) {
    flashManageFeedback('Choose a bulk action first.', false);
    return;
  }
  if (!MANAGE_SELECTED.size) {
    flashManageFeedback('Select at least one item.', false);
    return;
  }
  let [action, preset] = raw.split(':');
  let value = preset || null;
  const byKind = { photo: [], doc: [] };
  MANAGE_SELECTED.forEach((k) => {
    const idx = k.indexOf(':');
    byKind[k.slice(0, idx)].push(k.slice(idx + 1));
  });
  const skippedNotes = [];

  if (action === 'add_tags' || action === 'remove_tags') {
    value = (document.getElementById('manage-bulk-value')?.value || '').trim();
    if (!value) {
      flashManageFeedback('Enter one or more tags.', false);
      return;
    }
  }
  if (action === 'set_category') {
    const chosen = document.getElementById('manage-bulk-value')?.value || '';
    const [targetKind, catVal] = chosen.split('::');
    value = catVal;
    const other = targetKind === 'photo' ? 'doc' : 'photo';
    if (byKind[other].length) skippedNotes.push(`${byKind[other].length} ${other === 'photo' ? 'photo(s)' : 'document(s)'} skipped (choose a ${other === 'photo' ? 'photo category' : 'document type'} for those)`);
    byKind[other] = [];
  }
  if (action === 'set_visibility' && byKind.photo.length) {
    skippedNotes.push(`${byKind.photo.length} photo(s) skipped (visibility applies to documents)`);
    byKind.photo = [];
  }
  if (action === 'delete_permanently') {
    const n = byKind.photo.length + byKind.doc.length;
    if (!window.confirm(`Permanently delete ${n} item(s)? Files are removed from disk and this cannot be undone.`)) return;
  }
  if (action === 'rescan_ocr' && byKind.photo.length > 25) {
    flashManageFeedback('Re-run OCR handles up to 25 photographs at a time.', false);
    return;
  }

  let alreadyNote = '';
  if (action === 'set_status') {
    const already = byKind.photo.filter((id) => (findPhotoById(id)?.status || 'published') === value).length
      + byKind.doc.filter((id) => (findDocById(id)?.status || 'published') === value).length;
    const total = byKind.photo.length + byKind.doc.length;
    const label = { published: 'Published', pending: 'Pending Review', draft: 'Draft' }[value] || value;
    if (already === total) alreadyNote = `Nothing changed — all ${total} selected item(s) were already ${label}. "Select all on page" only ticks this page: use the Draft tab, or the "Select all … on every page" link, to reach the rest.`;
    else if (already) alreadyNote = ` (${already} of them were already ${label}.)`;
  }
  const btn = document.getElementById('manage-bulk-apply');
  if (btn) btn.disabled = true;
  flashManageFeedback(action === 'rescan_ocr' ? 'Running OCR… this can take a while.' : 'Applying…', true);
  let updated = 0;
  let skipped = 0;
  try {
    for (const kind of ['photo', 'doc']) {
      if (!byKind[kind].length) continue;
      const data = await runBulkRequest(kind, byKind[kind], action, value, { quiet: true });
      if (!data) {
        skipped += byKind[kind].length;
        skippedNotes.push(`${kind === 'photo' ? 'Photos' : 'Documents'}: ${runBulkRequest.lastError || 'request failed'}`);
        continue;
      }
      updated += (data.updated || []).length;
      skipped += (data.skipped || []).length;
      (data.skipped || []).slice(0, 3).forEach((s) => skippedNotes.push(`${s.id}: ${s.reason}`));
    }
  } finally {
    if (btn) btn.disabled = false;
  }
  MANAGE_SELECTED.clear();
  renderManagePanel();
  if (alreadyNote.startsWith('Nothing changed')) {
    flashManageFeedback(alreadyNote, false);
    return;
  }
  flashManageFeedback(`Updated ${updated} item(s)${skipped ? `, skipped ${skipped}` : ''}.${alreadyNote}${skippedNotes.length ? ` ${skippedNotes.join('; ')}` : ''}`, updated > 0);
}

async function rescanPhotoFromManage(photoId) {
  openEditPhotoModal(photoId);
  await rescanEditingPhotoOcr();
}

async function rescanDocFromManage(docId) {
  await openDocViewerModal(docId, { openToolbar: true });
  await rescanEditingDocOcr();
}

/* Legacy names kept for any external callers: now move to Trash instead of deleting. */
async function deletePhotoFromManage(photoId) {
  return trashFromManage('photo', photoId);
}

async function deleteDocFromManage(docId) {
  return trashFromManage('doc', docId);
}
