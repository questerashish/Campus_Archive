let MANAGE_KIND = 'all';

function setManageKind(kind) {
  MANAGE_KIND = kind || 'all';
  ['all', 'photos', 'docs'].forEach((k) => {
    const btn = document.getElementById(`manage-tab-${k}`);
    if (btn) btn.className = MANAGE_KIND === k ? 'btn-primary' : 'btn-outline';
  });
  renderManagePanel();
}

function populateManageFilters() {
  const photos = STATE.photos || [];
  const docs = STATE.documents || [];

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
  setManageKind('all');
}

function renderManagePanel() {
  const listEl = document.getElementById('manage-list');
  const badgeEl = document.getElementById('manage-summary-badge');
  const statusEl = document.getElementById('manage-status');
  if (!listEl || !STATE.authenticated) return;

  const photos = STATE.photos || [];
  const docs = STATE.documents || [];
  if (badgeEl) {
    badgeEl.textContent = `${photos.length} Photos • ${docs.length} Documents`;
  }

  const q = (document.getElementById('manage-search-input')?.value || '').trim().toLowerCase();
  const typeF = (document.getElementById('manage-type-filter')?.value || '').trim().toLowerCase();
  const wingF = (document.getElementById('manage-wing-filter')?.value || '').trim().toLowerCase();
  const monthF = (document.getElementById('manage-month-filter')?.value || '').trim().toLowerCase();
  const yearF = (document.getElementById('manage-year-filter')?.value || '').trim();
  const visF = (document.getElementById('manage-vis-filter')?.value || '').trim().toLowerCase();

  const rows = [];
  if (MANAGE_KIND !== 'docs') {
    photos.forEach((p) => {
      if (visF) return;
      if (typeF && (p.category || '').toLowerCase() !== typeF) return;
      if (wingF && (p.wing || '').toLowerCase() !== wingF) return;
      if (monthF && (p.captureMonth || '').toLowerCase() !== monthF) return;
      if (yearF && String(p.year || '') !== yearF) return;
      if (q && !matchesSearchQuery(p, q) && !(p.imageFilename || '').toLowerCase().includes(q)) return;
      rows.push({ kind: 'photo', item: p, sortYear: Number(p.year || 0) });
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
      rows.push({ kind: 'doc', item: d, sortYear: Number(d.year || 0) });
    });
  }

  rows.sort((a, b) => b.sortYear - a.sortYear);
  if (statusEl) {
    statusEl.textContent = `Showing ${rows.length} record(s). Edit items, run Rescan OCR / Face Recognition, or Delete.`;
  }

  if (!rows.length) {
    listEl.innerHTML = '<div class="meta-box" style="padding:22px;">No photographs or documents match your current management filters.</div>';
    return;
  }

  const faceOn = typeof isFaceRecognitionEnabled === 'function' && isFaceRecognitionEnabled();

  listEl.innerHTML = rows.map(({ kind, item }) => {
    if (kind === 'photo') {
      return `
        <div class="archival-card" style="padding:14px 16px;flex-direction:row;align-items:center;justify-content:space-between;gap:14px;flex-wrap:wrap;">
          <div style="display:flex;align-items:center;gap:14px;min-width:260px;flex:1;">
            <img src="${escapeHtml(safeImageUrl(item.imageUrl))}" alt="${escapeHtml(item.title)}" style="width:76px;height:56px;object-fit:cover;border-radius:8px;border:1px solid var(--outline-soft);flex-shrink:0;" />
            <div style="min-width:0;">
              <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;margin-bottom:4px;">
                <span class="tag-chip" style="background:var(--primary);color:#fff;border-color:var(--primary);font-weight:700;">PHOTO</span>
                <span class="tag-chip">${escapeHtml(item.category)}</span>
                <span class="font-mono" style="font-size:11px;color:var(--secondary);">${escapeHtml(item.accessionId)}</span>
              </div>
              <div class="font-serif" style="font-size:17px;font-weight:600;">${escapeHtml(item.title)}</div>
              <div class="font-mono" style="font-size:11px;color:var(--text-muted);">
                ${escapeHtml([item.wing, item.courseDesignation, [item.captureMonth, item.year].filter(Boolean).join(' ')].filter(Boolean).join(' • '))}
                ${item.imageFilename ? ` • File: ${escapeHtml(item.imageFilename)}` : ''}
              </div>
            </div>
          </div>
          <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
            <button type="button" class="btn-primary" onclick="openEditPhotoModal('${escapeJsAttr(item.id)}')">
              <span class="material-symbols-outlined" style="font-size:16px;">edit</span>
              <span>Edit</span>
            </button>
            <button type="button" class="btn-outline" onclick="rescanPhotoFromManage('${escapeJsAttr(item.id)}')">
              <span class="material-symbols-outlined" style="font-size:16px;">document_scanner</span>
              <span>Rescan OCR</span>
            </button>
            ${faceOn ? `
              <button type="button" class="btn-outline" onclick="openFaceTaggingModal('${escapeJsAttr(item.id)}')">
                <span class="material-symbols-outlined" style="font-size:16px;">face</span>
                <span>Faces</span>
              </button>
            ` : ''}
            <button type="button" class="btn-danger" onclick="deletePhotoFromManage('${escapeJsAttr(item.id)}')">
              <span class="material-symbols-outlined" style="font-size:16px;">delete</span>
              <span>Delete</span>
            </button>
          </div>
        </div>
      `;
    }

    return `
      <div class="archival-card" style="padding:14px 16px;flex-direction:row;align-items:center;justify-content:space-between;gap:14px;flex-wrap:wrap;">
        <div style="display:flex;align-items:center;gap:14px;min-width:260px;flex:1;">
          <div style="width:76px;height:56px;border-radius:8px;background:var(--bg-low);border:1px solid var(--outline);display:flex;align-items:center;justify-content:center;font-family:'Spline Sans Mono',monospace;font-weight:700;font-size:12px;color:var(--primary);flex-shrink:0;">
            ${escapeHtml((item.fileExt || 'DOC').toUpperCase())}
          </div>
          <div style="min-width:0;">
            <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;margin-bottom:4px;">
              <span class="tag-chip" style="background:var(--secondary);color:#fff;border-color:var(--secondary);font-weight:700;">DOCUMENT</span>
              <span class="tag-chip">${escapeHtml(item.docType)}</span>
              <span class="tag-chip">${item.visibility === 'staff_only' ? 'Staff Only' : 'Public'}</span>
              <span class="font-mono" style="font-size:11px;color:var(--secondary);">${escapeHtml(item.accessionId)}</span>
            </div>
            <div class="font-serif" style="font-size:17px;font-weight:600;">${escapeHtml(item.title)}</div>
            <div class="font-mono" style="font-size:11px;color:var(--text-muted);">
              ${escapeHtml([item.wing, item.courseName, [item.captureMonth, item.year].filter(Boolean).join(' ')].filter(Boolean).join(' • '))}
              ${item.fileName ? ` • File: ${escapeHtml(item.fileName)}` : ''}
            </div>
          </div>
        </div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
          <button type="button" class="btn-primary" onclick="openDocViewerModal('${escapeJsAttr(item.id)}', { openToolbar: true })">
            <span class="material-symbols-outlined" style="font-size:16px;">edit</span>
            <span>Edit</span>
          </button>
          <button type="button" class="btn-outline" onclick="rescanDocFromManage('${escapeJsAttr(item.id)}')">
            <span class="material-symbols-outlined" style="font-size:16px;">document_scanner</span>
            <span>Rescan OCR</span>
          </button>
          <button type="button" class="btn-danger" onclick="deleteDocFromManage('${escapeJsAttr(item.id)}')">
            <span class="material-symbols-outlined" style="font-size:16px;">delete</span>
            <span>Delete</span>
          </button>
        </div>
      </div>
    `;
  }).join('');
}

async function rescanPhotoFromManage(photoId) {
  openEditPhotoModal(photoId);
  await rescanEditingPhotoOcr();
}

async function rescanDocFromManage(docId) {
  await openDocViewerModal(docId, { openToolbar: true });
  await rescanEditingDocOcr();
}

async function deletePhotoFromManage(photoId) {
  const p = (STATE.photos || []).find((x) => x.id === photoId);
  if (!window.confirm(`Delete photo "${p ? p.title : photoId}" permanently?`)) return;
  const res = await fetch(`/api/v1/photos/${encodeURIComponent(photoId)}`, {
    method: 'DELETE',
    headers: authHeaders(),
  });
  const data = await res.json();
  if (res.ok && data.bootstrap) applyBootstrap(data.bootstrap);
}

async function deleteDocFromManage(docId) {
  const d = (STATE.documents || []).find((x) => x.id === docId);
  if (!window.confirm(`Delete document "${d ? d.title : docId}" permanently?`)) return;
  const res = await fetch(`/api/v1/docs/${encodeURIComponent(docId)}`, {
    method: 'DELETE',
    headers: authHeaders(),
  });
  const data = await res.json();
  if (res.ok && data.bootstrap) applyBootstrap(data.bootstrap);
}
