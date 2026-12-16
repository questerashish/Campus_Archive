/* WordPress-style curation UI (curation.js):
   - Tag token box with autocomplete + "Choose from the most used tags"
   - Hierarchical category tree, inline checkbox picker, tag table with counts / quick edit / merge
   - Prev / Next navigation in the lightbox, edit modal and document reader
   - Tabbed Settings page, Screen Options, pagination and bulk-request helpers */

const STATUS_LABELS = { published: 'Published', pending: 'Pending Review', draft: 'Draft', trash: 'Trash' };
const DEFAULT_SCREEN_COLUMNS = {
  manage: ['accession', 'status', 'course', 'tags', 'file'],
  docs: ['author', 'course'],
};
const DOC_TYPE_OPTIONS = [
  'Handbook / Manual',
  'SOP / Standing Order',
  'Lecture Presentation (PPT)',
  'Course Syllabus / Precis',
  'Research Paper / Article',
  'Spreadsheet / Roster',
  'Circular / Notice',
];

/* ======================= Shared helpers ======================= */

function statusBadgeHtml(status) {
  const st = status || 'published';
  return `<span class="status-badge status-${escapeHtml(st)}">${escapeHtml(STATUS_LABELS[st] || st)}</span>`;
}

function renderPagination(containerId, page, total, perPage, fnName) {
  const el = document.getElementById(containerId);
  if (!el) return;
  const pages = Math.max(1, Math.ceil(total / perPage));
  if (total <= perPage) {
    el.innerHTML = total ? `<span class="pagination-count">${total} item${total === 1 ? '' : 's'}</span>` : '';
    return;
  }
  const btn = (p, label, aria, disabled = false, current = false) =>
    `<button type="button" class="page-btn ${current ? 'current' : ''}" ${disabled ? 'disabled' : ''} ${current ? 'aria-current="page"' : ''} aria-label="${aria}" onclick="${fnName}(${p})">${label}</button>`;
  const nums = [];
  const windowPages = new Set([1, pages, page - 1, page, page + 1].filter((p) => p >= 1 && p <= pages));
  let last = 0;
  [...windowPages].sort((a, b) => a - b).forEach((p) => {
    if (p - last > 1) nums.push('<span class="page-gap">…</span>');
    nums.push(btn(p, String(p), `Page ${p}`, false, p === page));
    last = p;
  });
  el.innerHTML = `
    <span class="pagination-count">${total} items</span>
    ${btn(1, '«', 'First page', page === 1)}
    ${btn(page - 1, '‹', 'Previous page', page === 1)}
    ${nums.join('')}
    ${btn(page + 1, '›', 'Next page', page === pages)}
    ${btn(pages, '»', 'Last page', page === pages)}`;
}

async function runBulkRequest(kind, ids, action, value = null, opts = {}) {
  runBulkRequest.lastError = '';
  try {
    const res = await fetch('/api/v1/bulk', {
      method: 'POST',
      headers: authHeaders(),
      body: JSON.stringify({ kind, ids, action, value }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      runBulkRequest.lastError = data.message || data.error || `Request failed (${res.status})`;
      if (!opts.quiet) window.alert(runBulkRequest.lastError);
      return null;
    }
    if (data.bootstrap) applyBootstrap(data.bootstrap);
    return data;
  } catch (err) {
    runBulkRequest.lastError = err.message || 'Network error';
    if (!opts.quiet) window.alert(runBulkRequest.lastError);
    return null;
  }
}

function checkUploadSize(file) {
  const mb = Number((STATE.settings || {}).maxUploadMb) || 50;
  if (file && file.size > mb * 1024 * 1024) {
    return `"${file.name}" is ${(file.size / 1048576).toFixed(1)} MB — the maximum upload size is ${mb} MB (Settings → Media & Naming).`;
  }
  return '';
}

function getScreenColumns(screen) {
  const so = STATE.currentUser && STATE.currentUser.screenOptions && STATE.currentUser.screenOptions[screen];
  const cols = so && Array.isArray(so.columns) ? so.columns : DEFAULT_SCREEN_COLUMNS[screen] || [];
  return new Set(cols);
}

/** Depth-first category order: [{cat, depth}], children sorted by name, cycle-safe. */
function categoryTreeOrder() {
  const cats = STATE.categories || [];
  const ids = new Set(cats.map((c) => c.id));
  const children = {};
  cats.forEach((c) => {
    const parent = c.parentId && ids.has(c.parentId) && c.parentId !== c.id ? c.parentId : '';
    (children[parent] = children[parent] || []).push(c);
  });
  Object.values(children).forEach((list) => list.sort((a, b) => a.name.localeCompare(b.name)));
  const out = [];
  const seen = new Set();
  const walk = (parentId, depth) => {
    (children[parentId] || []).forEach((c) => {
      if (seen.has(c.id)) return;
      seen.add(c.id);
      out.push({ cat: c, depth });
      walk(c.id, depth + 1);
    });
  };
  walk('', 0);
  cats.forEach((c) => { if (!seen.has(c.id)) out.push({ cat: c, depth: 0 }); });
  return out;
}

function tagUsageFor(label) {
  const u = (STATE.tagUsage || {})[String(label || '').trim().toLowerCase()];
  return u ? { photos: u.photos || 0, docs: u.docs || 0, total: (u.photos || 0) + (u.docs || 0) } : { photos: 0, docs: 0, total: 0 };
}

function typesInclude(types, ct) {
  const list = Array.isArray(types) ? types : ['*'];
  return !list.length || list.includes('*') || !ct || list.includes(ct);
}

/** Tags offered for a content type: tag group scope + per-tag scope (Scoped Tag Suggestions). */
function scopedTagPool(contentType) {
  const groups = {};
  (STATE.tagGroups || []).forEach((g) => { groups[g.key] = g; });
  return (STATE.tags || []).filter((t) => {
    if (t.status && t.status !== 'active') return false;
    const g = groups[t.groupKey || t.namespace];
    if (g && !typesInclude(g.contentTypes, contentType)) return false;
    return typesInclude(t.contentTypes, contentType);
  });
}

/* ======================= Tag token box ======================= */

const TOKEN_BOXES = {};
const NATIVE_VALUE = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value');

function tokenValues(inputId) {
  const input = document.getElementById(inputId);
  return input ? parseTagListCsv(NATIVE_VALUE.get.call(input)) : [];
}

function writeTokenValues(inputId, list) {
  const input = document.getElementById(inputId);
  if (!input) return;
  NATIVE_VALUE.set.call(input, list.join(', '));
  renderTokenBox(inputId);
  input.dispatchEvent(new Event('input', { bubbles: true }));
}

function initTagTokenBox(inputId, contentType) {
  const input = document.getElementById(inputId);
  if (!input) return;
  const ctFn = typeof contentType === 'function' ? contentType : () => contentType;
  if (input.dataset.tokenbox === '1' && TOKEN_BOXES[inputId]) {
    TOKEN_BOXES[inputId].ctFn = ctFn;
    renderTokenBox(inputId);
    return;
  }
  input.dataset.tokenbox = '1';
  TOKEN_BOXES[inputId] = { ctFn, active: -1, matches: [] };

  const box = document.createElement('div');
  box.className = 'tokenbox';
  box.id = `${inputId}-tokenbox`;
  box.innerHTML = `
    <div class="tokenbox-field" onclick="if(event.target===this||event.target.classList.contains('tokenbox-chips'))document.getElementById('${inputId}-tb-input').focus()">
      <span class="tokenbox-chips" id="${inputId}-tb-chips"></span>
      <input id="${inputId}-tb-input" class="tokenbox-input" autocomplete="off" placeholder="Add tag…"
        role="combobox" aria-expanded="false" aria-controls="${inputId}-tb-suggest" aria-autocomplete="list" aria-label="Add tag" />
    </div>
    <div class="tokenbox-suggest" id="${inputId}-tb-suggest" role="listbox" hidden></div>
    <div class="tokenbox-footer">
      <span class="tokenbox-hint">Enter or comma to add • Backspace removes the last tag</span>
      <button type="button" class="tokenbox-mostused-toggle" id="${inputId}-tb-mu-btn" aria-expanded="false" aria-controls="${inputId}-tb-mostused" onclick="toggleMostUsed('${inputId}')">Choose from the most used tags</button>
    </div>
    <div class="tokenbox-mostused" id="${inputId}-tb-mostused" hidden></div>`;
  input.insertAdjacentElement('afterend', box);
  input.style.display = 'none';
  input.removeAttribute('required');

  document.querySelectorAll(`label[for="${inputId}"]`).forEach((l) => {
    l.setAttribute('for', `${inputId}-tb-input`);
    l.textContent = l.textContent.replace(/\s*\((comma-separated|Comma-separated)[^)]*\)/i, '');
  });
  const prefix = inputId.replace(/-tags$/, '');
  [`${prefix}-tag-builder`, `${prefix}-tag-chips`, `${prefix}-suggested-tags`].forEach((id) => {
    const el = document.getElementById(id);
    if (el) el.style.display = 'none';
  });
  const addInput = document.getElementById(`${prefix}-add-tag-input`);
  if (addInput && addInput.parentElement && addInput.parentElement.id !== `${prefix}-tag-builder`) {
    addInput.parentElement.style.display = 'none';
  }

  // Re-render whenever other code assigns input.value (OCR fills, modal open, resets)
  Object.defineProperty(input, 'value', {
    configurable: true,
    get() { return NATIVE_VALUE.get.call(this); },
    set(v) { NATIVE_VALUE.set.call(this, v); renderTokenBox(inputId); },
  });
  if (input.form) input.form.addEventListener('reset', () => setTimeout(() => renderTokenBox(inputId), 0));

  const text = document.getElementById(`${inputId}-tb-input`);
  text.addEventListener('input', () => {
    if (text.value.includes(',')) {
      text.value.split(',').slice(0, -1).forEach((part) => addToken(inputId, part));
      text.value = text.value.split(',').pop();
    }
    showTokenSuggestions(inputId);
  });
  text.addEventListener('keydown', (e) => onTokenKeydown(e, inputId));
  text.addEventListener('focus', () => showTokenSuggestions(inputId));
  text.addEventListener('blur', () => {
    setTimeout(() => {
      hideTokenSuggestions(inputId);
      if (text.value.trim()) {
        addToken(inputId, text.value);
        text.value = '';
      }
    }, 160);
  });
  renderTokenBox(inputId);
}

function renderTokenBox(inputId) {
  const chips = document.getElementById(`${inputId}-tb-chips`);
  if (!chips) return;
  const list = tokenValues(inputId);
  chips.innerHTML = list.map((t) => `
    <span class="token-chip">${escapeHtml(t)}
      <button type="button" aria-label="Remove tag ${escapeHtml(t)}" onclick="removeToken('${inputId}', '${escapeJsAttr(t)}')">×</button>
    </span>`).join('');
  const mu = document.getElementById(`${inputId}-tb-mostused`);
  if (mu && !mu.hidden) renderMostUsed(inputId);
}

function canonicalTagLabel(raw, contentType) {
  const clean = String(raw || '').replace(/\s+/g, ' ').trim();
  if (!clean) return '';
  const low = clean.toLowerCase();
  const pool = scopedTagPool(contentType).concat(STATE.tags || []);
  const hit = pool.find((t) => t.canonicalLabel.toLowerCase() === low)
    || pool.find((t) => (t.synonyms || []).some((s) => String(s).toLowerCase() === low));
  return hit ? hit.canonicalLabel : clean;
}

function addToken(inputId, raw) {
  const st = TOKEN_BOXES[inputId];
  const label = canonicalTagLabel(raw, st ? st.ctFn() : '');
  if (!label) return;
  const list = tokenValues(inputId);
  if (list.some((t) => t.toLowerCase() === label.toLowerCase())) return;
  writeTokenValues(inputId, [...list, label]);
}

function removeToken(inputId, label) {
  writeTokenValues(inputId, tokenValues(inputId).filter((t) => t.toLowerCase() !== String(label).toLowerCase()));
}

function toggleToken(inputId, label) {
  const list = tokenValues(inputId);
  if (list.some((t) => t.toLowerCase() === String(label).toLowerCase())) removeToken(inputId, label);
  else addToken(inputId, label);
}

function showTokenSuggestions(inputId) {
  const st = TOKEN_BOXES[inputId];
  const text = document.getElementById(`${inputId}-tb-input`);
  const panel = document.getElementById(`${inputId}-tb-suggest`);
  if (!st || !text || !panel) return;
  const q = text.value.trim().toLowerCase();
  if (!q) {
    hideTokenSuggestions(inputId);
    return;
  }
  const have = new Set(tokenValues(inputId).map((t) => t.toLowerCase()));
  const groupLabel = (k) => (typeof getGroupLabel === 'function' ? getGroupLabel(k) : k);
  const scored = [];
  scopedTagPool(st.ctFn()).forEach((t) => {
    if (have.has(t.canonicalLabel.toLowerCase())) return;
    const label = t.canonicalLabel.toLowerCase();
    const syn = (t.synonyms || []).find((s) => String(s).toLowerCase().includes(q));
    let score = -1;
    if (label.startsWith(q)) score = 3;
    else if (label.includes(q)) score = 2;
    else if (syn) score = 1;
    if (score < 0) return;
    scored.push({ t, score, syn: score === 1 ? syn : '', usage: tagUsageFor(t.canonicalLabel).total });
  });
  const seen = new Set();
  st.matches = scored
    .sort((a, b) => b.score - a.score || b.usage - a.usage || a.t.canonicalLabel.localeCompare(b.t.canonicalLabel))
    .filter(({ t }) => {
      const k = t.canonicalLabel.toLowerCase();
      if (seen.has(k)) return false;
      seen.add(k);
      return true;
    })
    .slice(0, 8);
  const exact = st.matches.some(({ t }) => t.canonicalLabel.toLowerCase() === q);
  const rows = st.matches.map(({ t, syn, usage }, i) => `
    <div class="tokenbox-option ${i === st.active ? 'active' : ''}" role="option" id="${inputId}-opt-${i}" aria-selected="${i === st.active}"
      onmousedown="event.preventDefault(); pickTokenSuggestion('${inputId}', ${i})">
      <span>${escapeHtml(t.canonicalLabel)}${syn ? ` <em class="tokenbox-syn">(synonym: ${escapeHtml(syn)})</em>` : ''}</span>
      <span class="tokenbox-meta">${escapeHtml(groupLabel(t.groupKey || t.namespace))}${usage ? ` • ${usage}` : ''}</span>
    </div>`);
  if (!exact) {
    rows.push(`<div class="tokenbox-option tokenbox-new ${st.active === st.matches.length ? 'active' : ''}" role="option" id="${inputId}-opt-${st.matches.length}"
      onmousedown="event.preventDefault(); pickTokenSuggestion('${inputId}', ${st.matches.length})">+ Add “${escapeHtml(text.value.trim())}” as a new tag</div>`);
  }
  panel.innerHTML = rows.join('');
  panel.hidden = false;
  text.setAttribute('aria-expanded', 'true');
  if (st.active >= 0) text.setAttribute('aria-activedescendant', `${inputId}-opt-${st.active}`);
  else text.removeAttribute('aria-activedescendant');
}

function hideTokenSuggestions(inputId) {
  const panel = document.getElementById(`${inputId}-tb-suggest`);
  const text = document.getElementById(`${inputId}-tb-input`);
  if (panel) panel.hidden = true;
  if (text) {
    text.setAttribute('aria-expanded', 'false');
    text.removeAttribute('aria-activedescendant');
  }
  if (TOKEN_BOXES[inputId]) TOKEN_BOXES[inputId].active = -1;
}

function pickTokenSuggestion(inputId, idx) {
  const st = TOKEN_BOXES[inputId];
  const text = document.getElementById(`${inputId}-tb-input`);
  if (!st || !text) return;
  const match = st.matches[idx];
  addToken(inputId, match ? match.t.canonicalLabel : text.value);
  text.value = '';
  hideTokenSuggestions(inputId);
  text.focus();
}

function onTokenKeydown(e, inputId) {
  const st = TOKEN_BOXES[inputId];
  const text = e.target;
  const panel = document.getElementById(`${inputId}-tb-suggest`);
  const optionCount = panel && !panel.hidden ? panel.querySelectorAll('.tokenbox-option').length : 0;
  if (e.key === 'ArrowDown' && optionCount) {
    e.preventDefault();
    st.active = (st.active + 1) % optionCount;
    showTokenSuggestions(inputId);
  } else if (e.key === 'ArrowUp' && optionCount) {
    e.preventDefault();
    st.active = st.active <= 0 ? optionCount - 1 : st.active - 1;
    showTokenSuggestions(inputId);
  } else if (e.key === 'Enter' || (e.key === 'Tab' && text.value.trim())) {
    if (!text.value.trim()) return;
    e.preventDefault();
    if (st.active >= 0) pickTokenSuggestion(inputId, st.active);
    else {
      addToken(inputId, text.value);
      text.value = '';
      hideTokenSuggestions(inputId);
    }
  } else if (e.key === 'Backspace' && !text.value) {
    const list = tokenValues(inputId);
    if (list.length) removeToken(inputId, list[list.length - 1]);
  } else if (e.key === 'Escape') {
    if (optionCount) {
      e.stopPropagation();
      hideTokenSuggestions(inputId);
    }
  }
}

function toggleMostUsed(inputId) {
  const panel = document.getElementById(`${inputId}-tb-mostused`);
  const btn = document.getElementById(`${inputId}-tb-mu-btn`);
  if (!panel) return;
  panel.hidden = !panel.hidden;
  if (btn) btn.setAttribute('aria-expanded', String(!panel.hidden));
  if (!panel.hidden) renderMostUsed(inputId);
}

function renderMostUsed(inputId) {
  const st = TOKEN_BOXES[inputId];
  const panel = document.getElementById(`${inputId}-tb-mostused`);
  if (!st || !panel) return;
  const have = new Set(tokenValues(inputId).map((t) => t.toLowerCase()));
  const seen = new Set();
  const top = scopedTagPool(st.ctFn())
    .map((t) => ({ label: t.canonicalLabel, usage: tagUsageFor(t.canonicalLabel).total }))
    .filter(({ label }) => {
      const k = label.toLowerCase();
      if (seen.has(k)) return false;
      seen.add(k);
      return true;
    })
    .sort((a, b) => b.usage - a.usage || a.label.localeCompare(b.label))
    .slice(0, 20);
  panel.innerHTML = top.length
    ? top.map(({ label, usage }) => `
        <button type="button" class="tag-chip mostused-chip ${have.has(label.toLowerCase()) ? 'is-on' : ''}" aria-pressed="${have.has(label.toLowerCase())}"
          onclick="toggleToken('${inputId}', '${escapeJsAttr(label)}')">${escapeHtml(label)} <span class="mostused-count">${usage}</span></button>`).join('')
    : '<span class="font-mono" style="font-size:11px;color:var(--text-muted);">No tags yet.</span>';
}

/* ======================= Category checkbox picker ======================= */

const CHECKLIST_STATE = {};

function setChecklistSelection(id, names) {
  CHECKLIST_STATE[id] = new Set(names || []);
  renderCategoryChecklist(id);
}

function resetChecklist(id) {
  setChecklistSelection(id, []);
}

function checklistPrimary(id) {
  const el = document.getElementById(id);
  const sel = el && document.getElementById(el.dataset.primarySelect || '');
  const v = sel ? sel.value : '';
  return v && v !== OTHER_SENTINEL ? v : '';
}

function getChecklistCategories(id) {
  const primary = checklistPrimary(id);
  const extra = [...(CHECKLIST_STATE[id] || [])].filter((n) => n && n !== primary);
  return primary ? [primary, ...extra] : extra;
}

function toggleChecklistCat(id, name, checked) {
  const set = CHECKLIST_STATE[id] || (CHECKLIST_STATE[id] = new Set());
  if (checked) set.add(name);
  else set.delete(name);
}

function renderCategoryChecklist(id) {
  const el = document.getElementById(id);
  if (!el) return;
  const set = CHECKLIST_STATE[id] || (CHECKLIST_STATE[id] = new Set());
  const primary = checklistPrimary(id);
  const tree = categoryTreeOrder();
  const addOpen = el.dataset.addOpen === '1';
  const parentOpts = '<option value="">— No parent —</option>' + tree
    .map(({ cat, depth }) => `<option value="${escapeHtml(cat.id)}">${'— '.repeat(depth)}${escapeHtml(cat.name)}</option>`).join('');
  el.innerHTML = `
    <div class="cat-checklist-scroll" role="group" aria-label="Categories">
      ${tree.map(({ cat, depth }) => {
        const isPrimary = cat.name === primary;
        const checked = isPrimary || set.has(cat.name);
        return `<label class="cat-check" style="padding-left:${8 + depth * 18}px;">
          <input type="checkbox" ${checked ? 'checked' : ''} ${isPrimary ? 'disabled' : ''}
            onchange="toggleChecklistCat('${id}', '${escapeJsAttr(cat.name)}', this.checked)" />
          <span>${escapeHtml(cat.name)}</span>${isPrimary ? '<span class="cat-primary-chip">Primary</span>' : ''}
        </label>`;
      }).join('') || '<span class="font-mono" style="font-size:11px;">No categories yet.</span>'}
    </div>
    <button type="button" class="link-btn" aria-expanded="${addOpen}" onclick="toggleChecklistAdd('${id}')">+ Add New Category</button>
    <div class="cat-add-inline" ${addOpen ? '' : 'hidden'}>
      <input id="${id}-add-name" class="input-control" placeholder="New category name" onkeydown="if(event.key==='Enter'){event.preventDefault();addChecklistCategory('${id}');}" aria-label="New category name" />
      <select id="${id}-add-parent" class="select-control" aria-label="Parent category">${parentOpts}</select>
      <button type="button" class="btn-outline" onclick="addChecklistCategory('${id}')">Add</button>
      <span id="${id}-add-feedback" class="font-mono" style="font-size:11px;color:var(--danger);"></span>
    </div>`;
}

function toggleChecklistAdd(id) {
  const el = document.getElementById(id);
  if (!el) return;
  el.dataset.addOpen = el.dataset.addOpen === '1' ? '0' : '1';
  renderCategoryChecklist(id);
  if (el.dataset.addOpen === '1') document.getElementById(`${id}-add-name`)?.focus();
}

async function addChecklistCategory(id) {
  const name = (document.getElementById(`${id}-add-name`)?.value || '').trim();
  const parentId = document.getElementById(`${id}-add-parent`)?.value || '';
  const fb = document.getElementById(`${id}-add-feedback`);
  if (!name) {
    if (fb) fb.textContent = 'Enter a name.';
    return;
  }
  const res = await fetch('/api/v1/categories', {
    method: 'POST',
    headers: authHeaders(),
    body: JSON.stringify({ name, parentId, wing: getDefaultWing(), description: '' }),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    if (fb) fb.textContent = data.message || data.error || 'Could not add category.';
    return;
  }
  (CHECKLIST_STATE[id] || (CHECKLIST_STATE[id] = new Set())).add(data.category.name);
  const el = document.getElementById(id);
  if (el) el.dataset.addOpen = '0';
  applyBootstrap(data.bootstrap);
}

/* ======================= Prev / Next navigation ======================= */

let EDIT_PHOTO_DIRTY = false;

function isViewActive(name) {
  return Boolean(document.getElementById(`view-${name}`)?.classList.contains('active'));
}

function getPhotoNavIds(context, currentId) {
  const fromSearch = typeof universalNavIds === 'function' ? universalNavIds(currentId) : null;
  if (fromSearch) return fromSearch;
  if (isViewActive('manage') && typeof MANAGE_ROWS !== 'undefined') {
    const ids = MANAGE_ROWS.filter((r) => r.kind === 'photo').map((r) => r.item.id);
    if (ids.includes(currentId)) return ids;
  }
  if (isViewActive('archive') && typeof GALLERY_NAV_IDS !== 'undefined' && GALLERY_NAV_IDS.includes(currentId)) {
    return GALLERY_NAV_IDS;
  }
  if (isViewActive('carousel')) {
    const panel = document.getElementById('landing-search-results');
    if (panel && panel.classList.contains('visible')) {
      const f = getFilterValues('landing');
      const ids = sortArchiveList((STATE.photos || []).filter((item) => photoMatchesFilters(item, f)), f.sort).map((p) => p.id);
      if (ids.includes(currentId)) return ids;
    }
    const p = findPhotoById(currentId);
    if (p) {
      const ids = getSectionPhotos(isCoursePhoto(p) ? 'courses' : 'events').map((x) => x.id);
      if (ids.includes(currentId)) return ids;
    }
  }
  const pool = context === 'edit'
    ? (STATE.allPhotos || []).filter((p) => p.status !== 'trash')
    : (STATE.photos || []);
  return pool.map((p) => p.id);
}

function setStepperState(prefix, ids, currentId) {
  const idx = ids.indexOf(currentId);
  const pos = document.getElementById(`${prefix}-nav-pos`);
  if (pos) pos.textContent = idx >= 0 && ids.length > 1 ? `${idx + 1} / ${ids.length}` : '';
  const prev = document.getElementById(`${prefix}-prev-btn`);
  const next = document.getElementById(`${prefix}-next-btn`);
  if (prev) prev.disabled = idx <= 0;
  if (next) next.disabled = idx < 0 || idx >= ids.length - 1;
  return idx;
}

function updateLightboxNav(photoId) {
  const ids = getPhotoNavIds('lightbox', photoId);
  const idx = ids.indexOf(photoId);
  const pos = document.getElementById('lightbox-nav-pos');
  if (pos) pos.textContent = idx >= 0 && ids.length > 1 ? `${idx + 1} / ${ids.length}` : '';
  document.querySelectorAll('#photo-lightbox-modal .nav-stepper button').forEach((b, i) => {
    b.disabled = i === 0 ? idx <= 0 : idx < 0 || idx >= ids.length - 1;
  });
}

function stepLightbox(delta) {
  const ids = getPhotoNavIds('lightbox', activeLightboxPhotoId);
  const idx = ids.indexOf(activeLightboxPhotoId);
  const target = ids[idx + delta];
  if (idx >= 0 && target) openPhotoLightbox(target);
}

function updateEditPhotoNav(photoId) {
  EDIT_PHOTO_DIRTY = false;
  setStepperState('edit', getPhotoNavIds('edit', photoId), photoId);
}

function stepEditPhoto(delta) {
  const cur = document.getElementById('edit-photo-id')?.value;
  const ids = getPhotoNavIds('edit', cur);
  const idx = ids.indexOf(cur);
  const target = ids[idx + delta];
  if (idx < 0 || !target) return;
  const rollDirty = typeof rollTableDirty === 'function' && rollTableDirty();
  if ((EDIT_PHOTO_DIRTY || rollDirty) && !window.confirm('Discard unsaved changes to this photograph?')) return;
  openEditPhotoModal(target);
}

function getDocNavIds(currentId) {
  if (isViewActive('manage') && typeof MANAGE_ROWS !== 'undefined') {
    const ids = MANAGE_ROWS.filter((r) => r.kind === 'doc').map((r) => r.item.id);
    if (ids.includes(currentId)) return ids;
  }
  if (typeof DOC_NAV_IDS !== 'undefined' && DOC_NAV_IDS.includes(currentId)) return DOC_NAV_IDS;
  return (STATE.documents || []).map((d) => d.id);
}

function updateDocViewerNav(docId) {
  setStepperState('doc', getDocNavIds(docId), docId);
}

function stepDocViewer(delta) {
  if (typeof ACTIVE_DOC_ITEM === 'undefined' || !ACTIVE_DOC_ITEM) return;
  const ids = getDocNavIds(ACTIVE_DOC_ITEM.id);
  const idx = ids.indexOf(ACTIVE_DOC_ITEM.id);
  const target = ids[idx + delta];
  if (idx >= 0 && target) openDocViewerModal(target, { preserveToolbar: true });
}

function openEnhanceForPhoto(photoId) {
  if (!photoId) return;
  if ((EDIT_PHOTO_DIRTY || (typeof rollTableDirty === 'function' && rollTableDirty()))
    && document.getElementById('edit-photo-modal')?.classList.contains('open')
    && !window.confirm('Discard unsaved changes and open Photo Enhance?')) return;
  if (typeof rollTableReset === 'function') rollTableReset('');
  closePhotoLightbox();
  closeEditPhotoModal();
  switchView('enhance');
  const filter = document.getElementById('enhance-photo-filter');
  if (filter) filter.value = '';
  populateEnhancePhotoSelect();
  const sel = document.getElementById('enhance-photo-select');
  if (sel) sel.value = photoId;
  onEnhancePhotoSelected();
  const preset = (STATE.settings || {}).defaultEnhancePreset;
  if (preset && typeof ENHANCE_PRESETS !== 'undefined' && ENHANCE_PRESETS[preset]) applyEnhancePreset(preset);
}

/* ======================= Categories & Tags screen ======================= */

let TAG_TABLE_PAGE = 1;
const TAG_TABLE_PER_PAGE = 25;
let TAG_SELECTED = new Set();
let TAG_QUICK_EDIT = '';
let CATEGORY_EDIT = '';

function categoryPhotoCount(name) {
  return (STATE.allPhotos || STATE.photos || []).filter(
    (p) => p.status !== 'trash' && (p.category === name || (p.categories || []).includes(name))
  ).length;
}

function renderTaxonomyLists() {
  const tree = categoryTreeOrder();
  const parentSel = document.getElementById('cat-parent');
  if (parentSel) {
    const cur = parentSel.value;
    parentSel.innerHTML = '<option value="">— None (top level) —</option>' + tree
      .map(({ cat, depth }) => `<option value="${escapeHtml(cat.id)}">${'— '.repeat(depth)}${escapeHtml(cat.name)}</option>`).join('');
    parentSel.value = cur;
  }

  const catList = document.getElementById('categories-list');
  if (catList) {
    catList.innerHTML = tree.map(({ cat: c, depth }) => {
      if (CATEGORY_EDIT === c.id) {
        const opts = '<option value="">— None (top level) —</option>' + tree
          .filter(({ cat }) => cat.id !== c.id)
          .map(({ cat, depth: d }) => `<option value="${escapeHtml(cat.id)}" ${cat.id === c.parentId ? 'selected' : ''}>${'— '.repeat(d)}${escapeHtml(cat.name)}</option>`).join('');
        return `
          <form class="meta-box cat-edit-row" style="margin-left:${depth * 22}px;" onsubmit="saveCategoryEdit(event, '${escapeJsAttr(c.id)}')">
            <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:8px;">
              <div><label class="meta-label" for="ce-name">Name</label><input id="ce-name" class="input-control" value="${escapeHtml(c.name)}" required /></div>
              <div><label class="meta-label" for="ce-slug">Slug</label><input id="ce-slug" class="input-control font-mono" value="${escapeHtml(c.slug || '')}" /></div>
              <div><label class="meta-label" for="ce-parent">Parent</label><select id="ce-parent" class="select-control">${opts}</select></div>
            </div>
            <div><label class="meta-label" for="ce-desc">Description</label><input id="ce-desc" class="input-control" value="${escapeHtml(c.description || '')}" /></div>
            <div style="display:flex;gap:8px;justify-content:flex-end;align-items:center;">
              <span id="ce-feedback" class="font-mono" style="font-size:11px;color:var(--danger);"></span>
              <button type="button" class="btn-outline" onclick="CATEGORY_EDIT=''; renderTaxonomyLists();">Cancel</button>
              <button type="submit" class="btn-primary">Update</button>
            </div>
          </form>`;
      }
      const count = categoryPhotoCount(c.name);
      return `
        <div class="cat-tree-row" style="padding-left:${10 + depth * 22}px;">
          <div style="min-width:0;">
            <div style="font-weight:600;font-size:15px;">${depth ? '<span class="cat-tree-branch" aria-hidden="true">└</span> ' : ''}${escapeHtml(c.name)}</div>
            <div class="font-mono" style="font-size:11px;color:var(--secondary);">/${escapeHtml(c.slug || '')} • ${escapeHtml(c.code)} • ${escapeHtml(c.wing)}</div>
            ${c.description ? `<div style="font-size:12px;color:var(--text-muted);">${escapeHtml(c.description)}</div>` : ''}
          </div>
          <div style="display:flex;gap:6px;align-items:center;flex-shrink:0;">
            <span class="tag-chip" title="Photos in this category">${count} photo${count === 1 ? '' : 's'}</span>
            <button type="button" class="btn-outline btn-sm" onclick="CATEGORY_EDIT='${escapeJsAttr(c.id)}'; renderTaxonomyLists();">Edit</button>
            <button type="button" class="btn-danger btn-sm" onclick="deleteCategoryConfirm('${escapeJsAttr(c.id)}')">Delete</button>
          </div>
        </div>`;
    }).join('') || '<div class="meta-box">No categories yet.</div>';
  }

  const grpSel = document.getElementById('tags-table-group');
  if (grpSel) {
    const cur = grpSel.value;
    grpSel.innerHTML = '<option value="">All Groups</option>' + (STATE.tagGroups || [])
      .map((g) => `<option value="${escapeHtml(g.key)}">${escapeHtml(g.label)}</option>`).join('');
    grpSel.value = cur;
  }
  renderTagsTable();
}

async function createCategory(e) {
  e.preventDefault();
  const fb = document.getElementById('cat-feedback');
  const res = await fetch('/api/v1/categories', {
    method: 'POST',
    headers: authHeaders(),
    body: JSON.stringify({
      name: document.getElementById('cat-name').value.trim(),
      code: document.getElementById('cat-code').value.trim(),
      parentId: document.getElementById('cat-parent')?.value || '',
      wing: document.getElementById('cat-wing').value,
      description: document.getElementById('cat-desc').value.trim(),
    }),
  });
  const data = await res.json().catch(() => ({}));
  if (res.ok) {
    fb.style.color = 'var(--success)';
    fb.textContent = `Added category "${data.category.name}"`;
    ['cat-name', 'cat-code', 'cat-desc'].forEach((id) => { document.getElementById(id).value = ''; });
    applyBootstrap(data.bootstrap);
  } else {
    fb.style.color = 'var(--danger)';
    fb.textContent = data.message || data.error;
  }
}

async function saveCategoryEdit(e, catId) {
  e.preventDefault();
  const res = await fetch(`/api/v1/categories/${encodeURIComponent(catId)}`, {
    method: 'PATCH',
    headers: authHeaders(),
    body: JSON.stringify({
      name: document.getElementById('ce-name').value.trim(),
      slug: document.getElementById('ce-slug').value.trim(),
      parentId: document.getElementById('ce-parent').value,
      description: document.getElementById('ce-desc').value.trim(),
    }),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const fb = document.getElementById('ce-feedback');
    if (fb) fb.textContent = data.message || data.error || 'Update failed.';
    return;
  }
  CATEGORY_EDIT = '';
  applyBootstrap(data.bootstrap);
}

async function deleteCategoryConfirm(catId) {
  const c = (STATE.categories || []).find((x) => x.id === catId);
  const kids = (STATE.categories || []).filter((x) => x.parentId === catId).length;
  const msg = `Delete category "${c ? c.name : catId}"?` + (kids ? ` Its ${kids} sub-categor${kids === 1 ? 'y moves' : 'ies move'} up one level.` : '') + ' Photos keep their category label.';
  if (!window.confirm(msg)) return;
  await deleteCategory(catId);
}

function filteredTagRows() {
  const q = (document.getElementById('tags-table-search')?.value || '').trim().toLowerCase();
  const grp = document.getElementById('tags-table-group')?.value || '';
  const sort = document.getElementById('tags-table-sort')?.value || 'name';
  const rows = (STATE.tags || []).filter((t) => {
    if (grp && (t.groupKey || t.namespace) !== grp) return false;
    if (!q) return true;
    return [t.canonicalLabel, t.slug, ...(t.synonyms || [])].join(' ').toLowerCase().includes(q);
  }).map((t) => ({ t, usage: tagUsageFor(t.canonicalLabel) }));
  rows.sort((a, b) => {
    if (sort === 'count') return b.usage.total - a.usage.total || a.t.canonicalLabel.localeCompare(b.t.canonicalLabel);
    if (sort === 'unused') return a.usage.total - b.usage.total || a.t.canonicalLabel.localeCompare(b.t.canonicalLabel);
    return a.t.canonicalLabel.localeCompare(b.t.canonicalLabel);
  });
  return rows;
}

function contentTypesLabel(types) {
  const list = Array.isArray(types) ? types : ['*'];
  if (!list.length || list.includes('*')) return 'All';
  const names = { course_photo: 'Course Photo', event_photo: 'Event Photo', document: 'Document' };
  return list.map((t) => names[t] || t).join(', ');
}

function renderTagsTable() {
  const body = document.getElementById('tags-list');
  if (!body) return;
  const rows = filteredTagRows();
  const pages = Math.max(1, Math.ceil(rows.length / TAG_TABLE_PER_PAGE));
  TAG_TABLE_PAGE = Math.min(Math.max(1, TAG_TABLE_PAGE), pages);
  const pageRows = rows.slice((TAG_TABLE_PAGE - 1) * TAG_TABLE_PER_PAGE, TAG_TABLE_PAGE * TAG_TABLE_PER_PAGE);
  const validIds = new Set((STATE.tags || []).map((t) => t.id));
  [...TAG_SELECTED].forEach((id) => { if (!validIds.has(id)) TAG_SELECTED.delete(id); });

  body.innerHTML = pageRows.map(({ t, usage }) => {
    if (TAG_QUICK_EDIT === t.id) return tagQuickEditRow(t);
    const synonyms = (t.synonyms || []).length ? `<div class="wp-sub">Synonyms: ${escapeHtml(t.synonyms.join(', '))}</div>` : '';
    return `
      <tr class="${TAG_SELECTED.has(t.id) ? 'is-selected' : ''}">
        <td><input type="checkbox" ${TAG_SELECTED.has(t.id) ? 'checked' : ''} onchange="toggleTagSelect('${escapeJsAttr(t.id)}', this.checked)" aria-label="Select ${escapeHtml(t.canonicalLabel)}" /></td>
        <td>
          <strong>${escapeHtml(t.canonicalLabel)}</strong>${t.appliesToRole ? ` <span class="wp-sub">(${escapeHtml(t.appliesToRole)})</span>` : ''}
          ${synonyms}
          <div class="row-actions">
            <button type="button" class="link-btn" onclick="TAG_QUICK_EDIT='${escapeJsAttr(t.id)}'; renderTagsTable();">Quick Edit</button>
            <span aria-hidden="true">|</span>
            <button type="button" class="link-btn link-danger" onclick="deleteTagConfirm('${escapeJsAttr(t.id)}')">Delete</button>
          </div>
        </td>
        <td class="font-mono" style="font-size:12px;">${escapeHtml(t.slug || '')}</td>
        <td>${escapeHtml(getGroupLabel(t.groupKey || t.namespace))}</td>
        <td style="font-size:12px;">${escapeHtml(contentTypesLabel(t.contentTypes))}</td>
        <td style="text-align:right;white-space:nowrap;">
          ${usage.total
            ? `<button type="button" class="link-btn" title="Show in Manage" onclick="showTagInManage('${escapeJsAttr(t.canonicalLabel)}')">${usage.photos} photo${usage.photos === 1 ? '' : 's'} / ${usage.docs} doc${usage.docs === 1 ? '' : 's'}</button>`
            : '<span class="wp-sub">Unused</span>'}
        </td>
        <td></td>
      </tr>`;
  }).join('') || '<tr><td colspan="7" style="padding:16px;">No tags match.</td></tr>';

  renderPagination('tags-pagination', TAG_TABLE_PAGE, rows.length, TAG_TABLE_PER_PAGE, 'goTagPage');
  const allBox = document.getElementById('tags-select-all');
  if (allBox) {
    const sel = pageRows.filter(({ t }) => TAG_SELECTED.has(t.id)).length;
    allBox.checked = pageRows.length > 0 && sel === pageRows.length;
    allBox.indeterminate = sel > 0 && sel < pageRows.length;
  }
  const countEl = document.getElementById('tags-selection-count');
  if (countEl) countEl.textContent = `${TAG_SELECTED.size} selected`;
  const target = document.getElementById('tags-merge-target');
  if (target) {
    const cur = target.value;
    target.innerHTML = '<option value="">Merge into…</option>' + [...(STATE.tags || [])]
      .sort((a, b) => a.canonicalLabel.localeCompare(b.canonicalLabel))
      .map((t) => `<option value="${escapeHtml(t.id)}">${escapeHtml(t.canonicalLabel)} (${escapeHtml(getGroupLabel(t.groupKey || t.namespace))})</option>`).join('');
    target.value = cur;
  }
}

function tagQuickEditRow(t) {
  const groups = (STATE.tagGroups || []).map((g) => `<option value="${escapeHtml(g.key)}" ${g.key === (t.groupKey || t.namespace) ? 'selected' : ''}>${escapeHtml(g.label)}</option>`).join('');
  const types = Array.isArray(t.contentTypes) ? t.contentTypes : ['*'];
  const isAll = !types.length || types.includes('*');
  const ct = (v, l) => `<label><input type="checkbox" data-qe-ct value="${v}" ${!isAll && types.includes(v) ? 'checked' : ''} /> ${l}</label>`;
  return `
    <tr class="quick-edit-row"><td colspan="7">
      <form class="quick-edit" onsubmit="saveTagQuickEdit(event, '${escapeJsAttr(t.id)}')">
        <div class="kicker" style="margin:0;">QUICK EDIT TAG</div>
        <div class="quick-edit-grid">
          <div><label class="meta-label" for="tqe-label">Name</label><input id="tqe-label" class="input-control" value="${escapeHtml(t.canonicalLabel)}" required /></div>
          <div><label class="meta-label" for="tqe-slug">Slug</label><input id="tqe-slug" class="input-control font-mono" value="${escapeHtml(t.slug || '')}" /></div>
          <div><label class="meta-label" for="tqe-group">Group</label><select id="tqe-group" class="select-control">${groups}</select></div>
          <div><label class="meta-label" for="tqe-role">Applies To Role</label><select id="tqe-role" class="select-control">
            <option value="" ${!t.appliesToRole ? 'selected' : ''}>All Roles</option>
            <option value="Staff" ${t.appliesToRole === 'Staff' ? 'selected' : ''}>Staff</option>
            <option value="Student" ${t.appliesToRole === 'Student' ? 'selected' : ''}>Student</option></select></div>
          <div style="grid-column:span 2;"><label class="meta-label" for="tqe-syn">Synonyms</label><input id="tqe-syn" class="input-control" value="${escapeHtml((t.synonyms || []).join(', '))}" /></div>
          <fieldset class="show-when-fieldset" style="grid-column:1/-1;"><legend class="meta-label">Show On (leave all unticked for every content type)</legend>
            ${ct('course_photo', 'Course Photo')}${ct('event_photo', 'Event Photo')}${ct('document', 'Document')}</fieldset>
        </div>
        <p class="wp-sub" style="margin:0;">Renaming updates every photo, person cell and document that uses this tag.</p>
        <div style="display:flex;gap:8px;justify-content:flex-end;align-items:center;">
          <span id="tqe-feedback" class="font-mono" style="font-size:11px;color:var(--danger);"></span>
          <button type="button" class="btn-outline" onclick="TAG_QUICK_EDIT=''; renderTagsTable();">Cancel</button>
          <button type="submit" class="btn-primary">Update Tag</button>
        </div>
      </form>
    </td></tr>`;
}

async function saveTagQuickEdit(e, tagId) {
  e.preventDefault();
  const picked = [...e.target.querySelectorAll('[data-qe-ct]')].filter((b) => b.checked).map((b) => b.value);
  const res = await fetch(`/api/v1/tags/${encodeURIComponent(tagId)}`, {
    method: 'PATCH',
    headers: authHeaders(),
    body: JSON.stringify({
      canonicalLabel: document.getElementById('tqe-label').value.trim(),
      slug: document.getElementById('tqe-slug').value.trim(),
      groupKey: document.getElementById('tqe-group').value,
      appliesToRole: document.getElementById('tqe-role').value,
      synonyms: document.getElementById('tqe-syn').value,
      contentTypes: picked.length ? picked : ['*'],
    }),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const fb = document.getElementById('tqe-feedback');
    if (fb) fb.textContent = data.message || data.error || 'Update failed.';
    return;
  }
  TAG_QUICK_EDIT = '';
  applyBootstrap(data.bootstrap);
}

async function deleteTagConfirm(tagId) {
  const t = (STATE.tags || []).find((x) => x.id === tagId);
  if (!t) return;
  const u = tagUsageFor(t.canonicalLabel);
  const msg = u.total
    ? `Delete tag "${t.canonicalLabel}"? It will be removed from ${u.photos} photo(s) and ${u.docs} document(s).`
    : `Delete unused tag "${t.canonicalLabel}"?`;
  if (!window.confirm(msg)) return;
  await deleteTag(tagId);
}

function goTagPage(page) {
  TAG_TABLE_PAGE = page;
  renderTagsTable();
}

function toggleTagSelect(tagId, checked) {
  if (checked) TAG_SELECTED.add(tagId);
  else TAG_SELECTED.delete(tagId);
  renderTagsTable();
}

function toggleAllTags(checked) {
  const rows = filteredTagRows().slice((TAG_TABLE_PAGE - 1) * TAG_TABLE_PER_PAGE, TAG_TABLE_PAGE * TAG_TABLE_PER_PAGE);
  rows.forEach(({ t }) => { if (checked) TAG_SELECTED.add(t.id); else TAG_SELECTED.delete(t.id); });
  renderTagsTable();
}

async function postTagMerge(targetId, sourceIds) {
  const res = await fetch('/api/v1/tags/merge', {
    method: 'POST',
    headers: authHeaders(),
    body: JSON.stringify({ targetId, sourceIds }),
  });
  const data = await res.json().catch(() => ({}));
  return { ok: res.ok, data };
}

async function mergeSelectedTags() {
  const fb = document.getElementById('tags-merge-feedback');
  const targetId = document.getElementById('tags-merge-target')?.value || '';
  const sources = [...TAG_SELECTED].filter((id) => id !== targetId);
  const setFb = (msg, ok) => { if (fb) { fb.style.color = ok ? 'var(--success)' : 'var(--danger)'; fb.textContent = msg; } };
  if (!targetId) return setFb('Choose the tag to merge into.', false);
  if (!sources.length) return setFb('Tick at least one other tag to merge.', false);
  const target = (STATE.tags || []).find((t) => t.id === targetId);
  const names = sources.map((id) => (STATE.tags || []).find((t) => t.id === id)?.canonicalLabel).filter(Boolean);
  if (!window.confirm(`Merge ${names.join(', ')} into "${target ? target.canonicalLabel : targetId}"? Every photo and document is relabelled and the merged tags are deleted (kept as synonyms).`)) return;
  const { ok, data } = await postTagMerge(targetId, sources);
  if (!ok) return setFb(data.message || data.error || 'Merge failed.', false);
  TAG_SELECTED.clear();
  applyBootstrap(data.bootstrap);
  setFb(`Merged ${data.result.merged} tag(s): ${data.result.photos} photo(s), ${data.result.docs} document(s) updated.`, true);
}

function normalizeTagKey(label) {
  return String(label || '').toLowerCase().replace(/[^a-z0-9]+/g, '');
}

function findDuplicateTags() {
  const panel = document.getElementById('tags-duplicates');
  if (!panel) return;
  if (panel.style.display !== 'none' && panel.dataset.open === '1') {
    panel.style.display = 'none';
    panel.dataset.open = '0';
    return;
  }
  const groups = {};
  (STATE.tags || []).forEach((t) => {
    const k = `${t.groupKey || t.namespace}|${normalizeTagKey(t.canonicalLabel)}`;
    (groups[k] = groups[k] || []).push(t);
  });
  const dupes = Object.values(groups).filter((g) => g.length > 1);
  panel.dataset.open = '1';
  panel.style.display = 'block';
  if (!dupes.length) {
    panel.innerHTML = '<div class="meta-box" style="font-size:13px;">No duplicate tags found (spacing, punctuation and case are ignored).</div>';
    return;
  }
  panel.innerHTML = `<div class="meta-box dupes-box">
    <div class="kicker" style="margin:0 0 6px;">POSSIBLE DUPLICATES (${dupes.length})</div>
    ${dupes.map((g) => {
      const sorted = [...g].sort((a, b) => tagUsageFor(b.canonicalLabel).total - tagUsageFor(a.canonicalLabel).total);
      const keep = sorted[0];
      return `<div class="dupe-row">
        <span>${sorted.map((t) => `<span class="tag-chip">${escapeHtml(t.canonicalLabel)} <span class="mostused-count">${tagUsageFor(t.canonicalLabel).total}</span></span>`).join(' ')}</span>
        <button type="button" class="btn-primary btn-sm" onclick="mergeDuplicateGroup('${escapeJsAttr(keep.id)}', '${escapeJsAttr(sorted.slice(1).map((t) => t.id).join(','))}')">Merge into “${escapeHtml(keep.canonicalLabel)}”</button>
      </div>`;
    }).join('')}
  </div>`;
}

async function mergeDuplicateGroup(targetId, sourceCsv) {
  const sources = sourceCsv.split(',').filter(Boolean);
  const { ok, data } = await postTagMerge(targetId, sources);
  if (!ok) {
    window.alert(data.message || data.error || 'Merge failed.');
    return;
  }
  applyBootstrap(data.bootstrap);
  const panel = document.getElementById('tags-duplicates');
  if (panel) panel.dataset.open = '0';
  findDuplicateTags();
}

function showTagInManage(label) {
  switchView('manage');
  const input = document.getElementById('manage-search-input');
  if (input) input.value = label;
  resetManagePage();
  renderManagePanel();
}

/* ======================= Settings page ======================= */

let SETTINGS_FORM_DIRTY = false;

function switchSettingsTab(name) {
  document.querySelectorAll('.settings-tab').forEach((b) => {
    const on = b.id === `settings-tab-${name}`;
    b.classList.toggle('active', on);
    b.setAttribute('aria-selected', String(on));
  });
  document.querySelectorAll('[data-settings-pane]').forEach((p) => {
    p.hidden = p.getAttribute('data-settings-pane') !== name;
  });
}

function renderSettingsPanel(force = false) {
  const form = document.getElementById('settings-form');
  if (!form || !STATE.currentUser || STATE.currentUser.role !== 'admin') return;
  if (!force && (!isViewActive('settings') || SETTINGS_FORM_DIRTY)) return;
  const s = STATE.settings || {};

  const modelSel = document.getElementById('set-activeTextModel');
  if (modelSel) {
    const models = (STATE.availableOllamaModels || []).filter((m) => !m.isEmbedding).map((m) => m.name);
    if (s.activeTextModel && !models.includes(s.activeTextModel)) models.unshift(s.activeTextModel);
    modelSel.innerHTML = '<option value="">Auto (first installed model)</option>' +
      models.map((m) => `<option value="${escapeHtml(m)}">${escapeHtml(m)}</option>`).join('');
  }
  const presetSel = document.getElementById('set-defaultEnhancePreset');
  if (presetSel && typeof ENHANCE_PRESETS !== 'undefined') {
    const labels = { archival_restore: 'Archival Restore', clarity: 'Clarity', fade_repair: 'Fade Repair', upscale_2x: 'Upscale 2×', bw_crisp: 'Black & White Crisp' };
    const names = Object.keys(ENHANCE_PRESETS);
    if (s.defaultEnhancePreset && !names.includes(s.defaultEnhancePreset)) names.push(s.defaultEnhancePreset);
    presetSel.innerHTML = names.map((n) => `<option value="${escapeHtml(n)}">${escapeHtml(labels[n] || n)}</option>`).join('');
  }
  const wingList = document.getElementById('set-wing-options');
  if (wingList) wingList.innerHTML = getGroupOptions('wing').map((t) => `<option value="${escapeHtml(t.canonicalLabel)}"></option>`).join('');

  form.querySelectorAll('[data-setting]').forEach((el) => {
    const key = el.getAttribute('data-setting');
    const type = el.getAttribute('data-type');
    const v = s[key];
    if (type === 'bool') el.checked = Boolean(v);
    else if (type === 'seconds') el.value = v ? (Number(v) / 1000).toString() : '';
    else el.value = v ?? '';
    el.removeAttribute('aria-invalid');
  });
  previewRenamePattern();
  SETTINGS_FORM_DIRTY = false;
  const fb = document.getElementById('settings-feedback');
  if (fb && force) fb.textContent = '';
}

function previewRenamePattern() {
  const el = document.getElementById('set-renamePattern');
  const out = document.getElementById('set-rename-preview');
  if (!el || !out) return;
  const tokens = { tag1: 'Course_Portrait', tag2: 'RC_75', month: 'May', year: '1999', accession: 'MCTE-1999-0001' };
  const known = /\{(tag1|tag2|month|year|accession)\}/g;
  const raw = el.value.trim();
  if (!raw || !known.test(raw)) {
    out.textContent = 'Add at least one token, e.g. {tag1}_{month}';
    return;
  }
  let stem = raw.replace(known, (_, k) => tokens[k]).replace(/[^A-Za-z0-9_-]+/g, '_').replace(/_{2,}/g, '_').replace(/^[_-]+|[_-]+$/g, '');
  out.textContent = `${stem || 'asset'}.jpg`;
}

async function saveArchiveSettings(e) {
  e.preventDefault();
  const form = document.getElementById('settings-form');
  const fb = document.getElementById('settings-feedback');
  const payload = {};
  form.querySelectorAll('[data-setting]').forEach((el) => {
    const key = el.getAttribute('data-setting');
    const type = el.getAttribute('data-type');
    if (type === 'bool') payload[key] = el.checked;
    else if (type === 'int') payload[key] = Number(el.value);
    else if (type === 'seconds') payload[key] = Math.round(Number(el.value) * 1000);
    else payload[key] = el.value.trim();
  });
  fb.style.color = 'var(--secondary)';
  fb.textContent = 'Saving…';
  const res = await fetch('/api/v1/settings', { method: 'PATCH', headers: authHeaders(), body: JSON.stringify(payload) });
  const data = await res.json().catch(() => ({}));
  form.querySelectorAll('[data-setting]').forEach((el) => el.removeAttribute('aria-invalid'));
  if (!res.ok) {
    fb.style.color = 'var(--danger)';
    fb.textContent = data.message || data.error || 'Could not save settings.';
    const firstBad = Object.keys(data.fields || {});
    firstBad.forEach((k) => form.querySelector(`[data-setting="${k}"]`)?.setAttribute('aria-invalid', 'true'));
    if (firstBad.length) {
      const pane = form.querySelector(`[data-setting="${firstBad[0]}"]`)?.closest('[data-settings-pane]');
      if (pane) switchSettingsTab(pane.getAttribute('data-settings-pane'));
    }
    return;
  }
  SETTINGS_FORM_DIRTY = false;
  applyBootstrap(data.bootstrap);
  renderSettingsPanel(true);
  fb.style.color = 'var(--success)';
  fb.textContent = 'Settings saved.';
}

/* ======================= Screen Options ======================= */

function toggleScreenOptions(screen) {
  const drawer = document.getElementById(`${screen}-screen-options`);
  const btn = document.getElementById(`${screen}-screen-options-btn`);
  if (!drawer) return;
  const open = drawer.style.display === 'none';
  drawer.style.display = open ? '' : 'none';
  if (btn) btn.setAttribute('aria-expanded', String(open));
  if (!open) return;
  const cols = getScreenColumns(screen);
  drawer.querySelectorAll('[data-screen-col]').forEach((b) => { b.checked = cols.has(b.getAttribute('data-screen-col')); });
  const per = document.getElementById(`${screen}-per-page`);
  if (per) per.value = getPerPage(screen);
  const fb = document.getElementById(`${screen}-screen-options-feedback`);
  if (fb) fb.textContent = '';
}

async function persistScreenOptions(patch) {
  try {
    const res = await fetch('/api/v1/auth/me/screen-options', { method: 'PATCH', headers: authHeaders(), body: JSON.stringify(patch) });
    const data = await res.json().catch(() => ({}));
    if (res.ok && STATE.currentUser) STATE.currentUser.screenOptions = data.screenOptions || STATE.currentUser.screenOptions;
    return res.ok;
  } catch (_) {
    return false;
  }
}

async function saveScreenOptions(screen) {
  if (!STATE.currentUser) return;
  const drawer = document.getElementById(`${screen}-screen-options`);
  const columns = [...drawer.querySelectorAll('[data-screen-col]')].filter((b) => b.checked).map((b) => b.getAttribute('data-screen-col'));
  const perPage = Math.max(6, Math.min(200, Number(document.getElementById(`${screen}-per-page`)?.value) || getPerPage(screen)));
  const so = { ...(STATE.currentUser.screenOptions || {}) };
  so[screen] = { ...(so[screen] || {}), columns, perPage };
  STATE.currentUser.screenOptions = so;
  if (screen === 'manage') renderManagePanel();
  else renderDocsGrid(...DOCS_LAST_ARGS);
  const ok = await persistScreenOptions({ [screen]: { columns, perPage } });
  const fb = document.getElementById(`${screen}-screen-options-feedback`);
  if (fb) {
    fb.style.color = ok ? 'var(--success)' : 'var(--danger)';
    fb.textContent = ok ? 'Saved to your account.' : 'Applied for now, but could not be saved.';
  }
}

/* ======================= Settings applied to the UI ======================= */

let CURATION_SETTINGS_ONCE = false;
let UPLOAD_DEFAULTS_DONE = false;

function applySettingsToUI() {
  const s = STATE.settings || {};
  if (s.siteTitle) {
    document.querySelectorAll('[data-site-title]').forEach((el) => { el.textContent = s.siteTitle; });
    document.title = s.siteTitle;
  }
  const interval = Number(s.carouselIntervalMs) || 5000;
  ['courses', 'events'].forEach((sec) => {
    if (!SECTION_STATE[sec]) return;
    SECTION_STATE[sec].step = 10000 / interval;
    if (!CURATION_SETTINGS_ONCE && s.carouselAutoplay === false) {
      SECTION_STATE[sec].autoplay = false;
      const icon = document.getElementById(`${sec}-play-icon`);
      const label = document.getElementById(`${sec}-play-label`);
      if (icon) icon.textContent = 'play_arrow';
      if (label) label.textContent = 'Paused';
    }
  });
  CURATION_SETTINGS_ONCE = true;
  ['contain', 'cover', 'actual'].forEach((m) => document.body.classList.toggle(`fit-${m}`, (s.defaultZoomMode || 'contain') === m));
  const note = document.getElementById('bulk-status-note');
  if (note) {
    const st = s.bulkUploadStatus || 'draft';
    note.textContent = st === 'published' ? '' : `(saves as ${STATUS_LABELS[st] || st})`;
  }
}

function applyUploadDefaults(force = false) {
  if (!STATE.authenticated) return;
  if (UPLOAD_DEFAULTS_DONE && !force) return;
  const s = STATE.settings || {};
  const setVal = (id, v) => { const el = document.getElementById(id); if (el && v !== undefined && v !== null && v !== '') el.value = v; };
  setVal('up-status', s.defaultPostStatus || 'published');
  setVal('doc-up-status', s.defaultPostStatus || 'published');
  setVal('doc-up-visibility', s.defaultDocVisibility || 'public');
  const year = document.getElementById('up-year');
  if (year && !year.value && s.defaultYear) year.value = s.defaultYear;
  const wing = document.getElementById('up-wing');
  if (wing && s.defaultWing && [...wing.options].some((o) => o.value === s.defaultWing) && (force || !UPLOAD_DEFAULTS_DONE)) {
    wing.value = s.defaultWing;
  }
  UPLOAD_DEFAULTS_DONE = true;
}

function renderCurationUI() {
  applySettingsToUI();
  if (STATE.authenticated) {
    initTagTokenBox('up-tags', () => currentUploadContentType());
    initTagTokenBox('edit-tags', () => contentTypeForPrefix('edit'));
    initTagTokenBox('doc-up-tags', 'document');
    initTagTokenBox('doc-edit-tags', 'document');
    renderCategoryChecklist('up-cat-checklist');
    renderCategoryChecklist('edit-cat-checklist');
    renderCustomFields('doc-up', collectCustomFields('doc-up'));
    applyUploadDefaults(false);
  }
  renderSettingsPanel(false);
}

(function wireCurationHooks() {
  const upCat = document.getElementById('up-category');
  if (upCat) upCat.addEventListener('change', () => renderCategoryChecklist('up-cat-checklist'));
  const editForm = document.getElementById('edit-photo-form');
  if (editForm) {
    ['input', 'change'].forEach((evt) => editForm.addEventListener(evt, () => { EDIT_PHOTO_DIRTY = true; }));
  }
  const settingsForm = document.getElementById('settings-form');
  if (settingsForm) {
    ['input', 'change'].forEach((evt) => settingsForm.addEventListener(evt, () => { SETTINGS_FORM_DIRTY = true; }));
  }
  if (typeof resetUploadFormClean === 'function') {
    const originalReset = resetUploadFormClean;
    // eslint-disable-next-line no-global-assign
    resetUploadFormClean = function resetUploadFormCleanWithDefaults(...args) {
      const result = originalReset.apply(this, args);
      resetChecklist('up-cat-checklist');
      applyUploadDefaults(true);
      return result;
    };
  }
  if (typeof chooseUploadMode === 'function') {
    const originalChoose = chooseUploadMode;
    // eslint-disable-next-line no-global-assign
    chooseUploadMode = function chooseUploadModeWithScopes(...args) {
      const result = originalChoose.apply(this, args);
      renderTokenBox('up-tags');
      renderCustomFields('up', collectCustomFields('up'));
      return result;
    };
  }
})();

/* ======================= Full-screen carousel viewer ======================= */

const FS_VIEWER = { open: false, section: '', ids: [], index: 0, resumeAutoplay: false, zoomed: false, enteredFs: false, idleTimer: null };

function fsViewerEl() {
  return document.getElementById('fullscreen-viewer');
}

function openFullscreenViewer(section) {
  const list = getSectionPhotos(section);
  const st = SECTION_STATE[section];
  if (!list.length || !st) return;
  const viewer = fsViewerEl();
  if (!viewer) {
    openLightboxForSection(section);
    return;
  }
  FS_VIEWER.open = true;
  FS_VIEWER.section = section;
  FS_VIEWER.ids = list.map((p) => p.id);
  FS_VIEWER.index = Math.min(Math.max(0, st.index || 0), list.length - 1);
  FS_VIEWER.resumeAutoplay = Boolean(st.autoplay);
  FS_VIEWER.enteredFs = false;
  st.autoplay = false; // hold the carousel still while viewing
  viewer.hidden = false;
  document.body.classList.add('fs-viewer-open');
  renderFullscreenViewer();
  bumpFullscreenIdle();
  viewer.querySelector('.fs-btn[aria-label="Close full screen"]')?.focus({ preventScroll: true });
  if (viewer.requestFullscreen && !document.fullscreenElement) {
    viewer.requestFullscreen({ navigationUI: 'hide' })
      .then(() => { FS_VIEWER.enteredFs = true; })
      .catch(() => { /* kiosk/iframe without Fullscreen API: the fixed overlay still covers the window */ });
  }
}

function renderFullscreenViewer() {
  const p = findPhotoById(FS_VIEWER.ids[FS_VIEWER.index]);
  if (!p) return;
  const img = document.getElementById('fs-img');
  img.src = p.imageUrl;
  img.alt = p.title || 'Photograph';
  setFullscreenZoom(false);
  document.getElementById('fs-title').textContent = p.title || '';
  document.getElementById('fs-kicker').textContent = [
    isCoursePhoto(p) ? 'COURSE PHOTOGRAPH' : 'EVENT PHOTOGRAPH',
    p.courseName || '',
    [p.captureMonth, p.year].filter(Boolean).join(' '),
  ].filter(Boolean).join(' • ');
  const many = FS_VIEWER.ids.length > 1;
  document.getElementById('fs-pos').textContent = many ? `${FS_VIEWER.index + 1} / ${FS_VIEWER.ids.length}` : '';
  document.getElementById('fs-prev').hidden = !many;
  document.getElementById('fs-next').hidden = !many;
  // Preload neighbours so stepping feels instant
  [-1, 1].forEach((d) => {
    const n = findPhotoById(FS_VIEWER.ids[(FS_VIEWER.index + d + FS_VIEWER.ids.length) % FS_VIEWER.ids.length]);
    if (n && n.imageUrl) { const pre = new Image(); pre.src = n.imageUrl; }
  });
}

function stepFullscreenViewer(delta) {
  if (!FS_VIEWER.open || FS_VIEWER.ids.length < 2) return;
  FS_VIEWER.index = (FS_VIEWER.index + delta + FS_VIEWER.ids.length) % FS_VIEWER.ids.length;
  renderFullscreenViewer();
  bumpFullscreenIdle();
}

function setFullscreenZoom(on) {
  FS_VIEWER.zoomed = on;
  const viewer = fsViewerEl();
  if (viewer) viewer.classList.toggle('fs-zoomed', on);
  const icon = document.getElementById('fs-zoom-icon');
  if (icon) icon.textContent = on ? 'zoom_out' : 'zoom_in';
  const stage = document.getElementById('fs-stage');
  if (stage && on) {
    // centre the actual-size image in the scroll area
    requestAnimationFrame(() => {
      stage.scrollLeft = (stage.scrollWidth - stage.clientWidth) / 2;
      stage.scrollTop = (stage.scrollHeight - stage.clientHeight) / 2;
    });
  }
}

function toggleFullscreenZoom() {
  setFullscreenZoom(!FS_VIEWER.zoomed);
  bumpFullscreenIdle();
}

function onFullscreenStageClick(e) {
  // Clicking the dark area around the photograph closes the viewer; the photo itself does not.
  if (e.target && e.target.id === 'fs-stage' && !FS_VIEWER.zoomed) closeFullscreenViewer();
}

function closeFullscreenViewer() {
  if (!FS_VIEWER.open) return;
  FS_VIEWER.open = false;
  const viewer = fsViewerEl();
  if (viewer) {
    viewer.hidden = true;
    viewer.classList.remove('fs-idle', 'fs-zoomed');
  }
  document.body.classList.remove('fs-viewer-open');
  clearTimeout(FS_VIEWER.idleTimer);
  if (document.fullscreenElement && document.exitFullscreen) document.exitFullscreen().catch(() => {});
  const section = FS_VIEWER.section;
  const st = SECTION_STATE[section];
  if (st) {
    // Leave the carousel on the photograph that was last viewed
    const list = getSectionPhotos(section);
    const idx = list.findIndex((p) => p.id === FS_VIEWER.ids[FS_VIEWER.index]);
    if (idx >= 0) selectSectionPlate(section, idx);
    st.autoplay = FS_VIEWER.resumeAutoplay;
  }
  document.querySelector(`#${section}-carousel .carousel-backdrop`)?.focus?.({ preventScroll: true });
}

function openInfoFromFullscreen() {
  const id = FS_VIEWER.ids[FS_VIEWER.index];
  closeFullscreenViewer();
  if (id) openPhotoLightbox(id);
}

function bumpFullscreenIdle() {
  const viewer = fsViewerEl();
  if (!viewer || !FS_VIEWER.open) return;
  viewer.classList.remove('fs-idle');
  clearTimeout(FS_VIEWER.idleTimer);
  FS_VIEWER.idleTimer = setTimeout(() => { if (FS_VIEWER.open) viewer.classList.add('fs-idle'); }, 3000);
}

(function wireFullscreenViewer() {
  const viewer = fsViewerEl();
  if (!viewer) return;
  // Capture phase so the global Escape / arrow handlers in core.js don't also fire
  document.addEventListener('keydown', (e) => {
    if (!FS_VIEWER.open) return;
    const keys = { ArrowLeft: () => stepFullscreenViewer(-1), ArrowRight: () => stepFullscreenViewer(1),
      Escape: () => closeFullscreenViewer(), '+': () => setFullscreenZoom(true), '=': () => setFullscreenZoom(true),
      '-': () => setFullscreenZoom(false), i: () => openInfoFromFullscreen() };
    const fn = keys[e.key];
    if (!fn) return;
    e.preventDefault();
    e.stopPropagation();
    fn();
  }, true);
  document.addEventListener('fullscreenchange', () => {
    // Browser Esc / F11 left full screen: close the viewer too
    if (!document.fullscreenElement && FS_VIEWER.open && FS_VIEWER.enteredFs) closeFullscreenViewer();
  });
  ['mousemove', 'touchstart', 'pointerdown'].forEach((evt) => viewer.addEventListener(evt, bumpFullscreenIdle, { passive: true }));
  let sx = 0;
  let sy = 0;
  viewer.addEventListener('touchstart', (e) => {
    if (e.touches && e.touches.length === 1) { sx = e.touches[0].clientX; sy = e.touches[0].clientY; }
  }, { passive: true });
  viewer.addEventListener('touchend', (e) => {
    if (FS_VIEWER.zoomed || !e.changedTouches || !e.changedTouches.length) return;
    const dx = e.changedTouches[0].clientX - sx;
    const dy = e.changedTouches[0].clientY - sy;
    if (Math.abs(dx) > 50 && Math.abs(dx) > Math.abs(dy) * 1.5) stepFullscreenViewer(dx < 0 ? 1 : -1);
    else if (dy > 90 && Math.abs(dy) > Math.abs(dx) * 1.5) closeFullscreenViewer(); // swipe down to close
  }, { passive: true });
})();

/* ======================= OCR context-correction summary ======================= */

/** Shows what the LLM understood and which names/structure it corrected, under an OCR preview box. */
function renderContextCorrection(previewId, data) {
  const preview = document.getElementById(previewId);
  if (!preview) return;
  let panel = document.getElementById(`${previewId}-context`);
  if (!panel) {
    panel = document.createElement('div');
    panel.id = `${previewId}-context`;
    panel.className = 'ocr-context-panel';
    panel.setAttribute('aria-live', 'polite');
    preview.insertAdjacentElement('afterend', panel);
  }
  const cc = data && data.contextCorrection;
  if (!cc || (!cc.applied && !cc.note && !cc.context)) {
    panel.hidden = true;
    panel.innerHTML = '';
    return;
  }
  const list = (cc.corrections || []).slice(0, 25);
  panel.hidden = false;
  panel.innerHTML = `
    <div class="ocr-context-head">
      <span class="material-symbols-outlined" aria-hidden="true">${cc.applied ? 'auto_fix_high' : 'info'}</span>
      <strong>${cc.applied ? 'AI read the plaque in context and corrected it' : 'AI context correction not applied'}</strong>
    </div>
    ${cc.context ? `<div class="ocr-context-line">${escapeHtml(cc.context)}</div>` : ''}
    ${list.length ? `<ul class="ocr-context-fixes">${list.map((c) => `
      <li><span class="ocr-fix-from">${escapeHtml(c.from)}</span> → <span class="ocr-fix-to">${escapeHtml(c.to)}</span>${c.reason ? ` <span class="wp-sub">(${escapeHtml(c.reason)})</span>` : ''}</li>`).join('')}</ul>` : ''}
    ${cc.note ? `<div class="wp-sub">${escapeHtml(cc.note)}</div>` : ''}
    ${cc.applied ? '<div class="wp-sub">Check the names below before saving — corrections are suggestions.</div>' : ''}`;
}

/* ======================= Reorder named-roll cells (drag / buttons / keys) ======================= */

const ROLL_ROW_KEYS = ['sitting', 'standing1', 'standing2'];
const ROLL_ROW_NAMES = { sitting: 'Sitting', standing1: 'Standing Row 1', standing2: 'Standing Row 2' };
let ROLL_DRAG = null;

function announceRoll(msg) {
  let live = document.getElementById('roll-live');
  if (!live) {
    live = document.createElement('div');
    live.id = 'roll-live';
    live.className = 'visually-hidden';
    live.setAttribute('aria-live', 'polite');
    document.body.appendChild(live);
  }
  live.textContent = msg;
}

function rollIsColumnLayout(prefix) {
  return prefix === 'up' && typeof namedRollLayout !== 'undefined' && namedRollLayout === 'column';
}

/** Move one person cell; toIdx is the final position in the destination row. */
function moveRollCell(prefix, fromRow, fromIdx, toRow, toIdx, opts = {}) {
  const rows = ROLL_EDITORS[prefix];
  if (!rows || !rows[fromRow] || !rows[toRow]) return;
  const src = rows[fromRow];
  if (fromIdx < 0 || fromIdx >= src.length) return;
  const [cell] = src.splice(fromIdx, 1);
  const dst = rows[toRow];
  const finalIdx = Math.max(0, Math.min(toIdx, dst.length));
  dst.splice(finalIdx, 0, cell);
  if (prefix === 'edit') EDIT_PHOTO_DIRTY = true;
  renderRollEditor(prefix);
  const who = cell.name.trim() || 'Person';
  announceRoll(`${who} moved to ${ROLL_ROW_NAMES[toRow]}, position ${finalIdx + 1} of ${dst.length}.`);
  if (opts.focus) {
    const sel = `.name-cell[data-roll-prefix="${prefix}"][data-roll-row="${toRow}"][data-roll-idx="${finalIdx}"] .name-cell-handle`;
    document.querySelector(sel)?.focus();
  }
  const moved = document.querySelector(`.name-cell[data-roll-prefix="${prefix}"][data-roll-row="${toRow}"][data-roll-idx="${finalIdx}"]`);
  if (moved) {
    moved.classList.add('just-moved');
    setTimeout(() => moved.classList.remove('just-moved'), 700);
  }
}

function shiftRollCell(prefix, row, idx, delta) {
  const len = (ROLL_EDITORS[prefix][row] || []).length;
  const to = idx + delta;
  if (to < 0 || to >= len) return;
  moveRollCell(prefix, row, idx, row, to);
}

function rollHandleKey(e, prefix, row, idx) {
  const col = rollIsColumnLayout(prefix);
  const within = col ? { ArrowUp: -1, ArrowDown: 1 } : { ArrowLeft: -1, ArrowRight: 1 };
  const across = col ? { ArrowLeft: -1, ArrowRight: 1 } : { ArrowUp: -1, ArrowDown: 1 };
  if (within[e.key] !== undefined) {
    e.preventDefault();
    const len = (ROLL_EDITORS[prefix][row] || []).length;
    const to = idx + within[e.key];
    if (to >= 0 && to < len) moveRollCell(prefix, row, idx, row, to, { focus: true });
  } else if (across[e.key] !== undefined) {
    e.preventDefault();
    const ri = ROLL_ROW_KEYS.indexOf(row) + across[e.key];
    if (ri < 0 || ri >= ROLL_ROW_KEYS.length) return;
    const toRow = ROLL_ROW_KEYS[ri];
    moveRollCell(prefix, row, idx, toRow, Math.min(idx, ROLL_EDITORS[prefix][toRow].length), { focus: true });
  }
}

function rollScrollParent(el) {
  let n = el && el.parentElement;
  while (n && n !== document.body) {
    const oy = getComputedStyle(n).overflowY;
    if ((oy === 'auto' || oy === 'scroll') && n.scrollHeight > n.clientHeight) return n;
    n = n.parentElement;
  }
  return document.scrollingElement || document.documentElement;
}

function startRollDrag(e, prefix, row, idx) {
  if (e.button !== undefined && e.button !== 0) return;
  const cell = e.currentTarget.closest('.name-cell');
  if (!cell) return;
  ROLL_DRAG = {
    prefix, row, idx, cell, started: false, startX: e.clientX, startY: e.clientY,
    ghost: null, marker: null, target: null, pointerId: e.pointerId, scroller: rollScrollParent(cell),
  };
  document.addEventListener('pointermove', onRollDragMove);
  document.addEventListener('pointerup', onRollDragEnd);
  document.addEventListener('pointercancel', cancelRollDrag);
  document.addEventListener('keydown', onRollDragKey, true);
}

function beginRollDragVisuals(d) {
  const rect = d.cell.getBoundingClientRect();
  d.offsetX = d.startX - rect.left;
  d.offsetY = d.startY - rect.top;
  d.ghost = d.cell.cloneNode(true);
  d.ghost.classList.add('name-cell-ghost');
  d.ghost.removeAttribute('data-roll-idx');
  d.ghost.style.width = `${rect.width}px`;
  d.ghost.setAttribute('aria-hidden', 'true');
  document.body.appendChild(d.ghost);
  d.marker = document.createElement('div');
  d.marker.className = 'roll-drop-marker';
  document.body.appendChild(d.marker);
  d.cell.classList.add('is-dragging');
  document.body.classList.add('roll-dragging');
  d.started = true;
}

function onRollDragMove(e) {
  const d = ROLL_DRAG;
  if (!d) return;
  if (!d.started) {
    if (Math.hypot(e.clientX - d.startX, e.clientY - d.startY) < 5) return;
    beginRollDragVisuals(d);
  }
  e.preventDefault();
  d.ghost.style.left = `${e.clientX - d.offsetX}px`;
  d.ghost.style.top = `${e.clientY - d.offsetY}px`;

  // Auto-scroll near the top/bottom of the scrolling area (modal or page)
  const sr = d.scroller === document.scrollingElement ? { top: 0, bottom: window.innerHeight } : d.scroller.getBoundingClientRect();
  if (e.clientY < sr.top + 50) d.scroller.scrollTop -= 14;
  else if (e.clientY > sr.bottom - 50) d.scroller.scrollTop += 14;

  const under = document.elementFromPoint(e.clientX, e.clientY);
  document.querySelectorAll('.roll-drop-target').forEach((el) => el.classList.remove('roll-drop-target'));
  d.target = null;
  d.marker.style.display = 'none';
  if (!under) return;
  const col = rollIsColumnLayout(d.prefix);
  const overCell = under.closest(`.name-cell[data-roll-prefix="${d.prefix}"]:not(.name-cell-ghost)`);
  const zone = under.closest(`[data-roll-drop^="${d.prefix}|"]`);
  if (overCell) {
    const r = overCell.getBoundingClientRect();
    const toRow = overCell.dataset.rollRow;
    const overIdx = Number(overCell.dataset.rollIdx);
    const before = col ? e.clientY < r.top + r.height / 2 : e.clientX < r.left + r.width / 2;
    d.target = { row: toRow, ins: before ? overIdx : overIdx + 1 };
    Object.assign(d.marker.style, col
      ? { display: 'block', left: `${r.left}px`, top: `${(before ? r.top : r.bottom) - 3}px`, width: `${r.width}px`, height: '4px' }
      : { display: 'block', left: `${(before ? r.left : r.right) - 3}px`, top: `${r.top}px`, width: '4px', height: `${r.height}px` });
  } else if (zone) {
    const toRow = zone.dataset.rollDrop.split('|')[1];
    d.target = { row: toRow, ins: (ROLL_EDITORS[d.prefix][toRow] || []).length };
    zone.classList.add('roll-drop-target');
  }
}

function finishRollDrag() {
  const d = ROLL_DRAG;
  ROLL_DRAG = null;
  document.removeEventListener('pointermove', onRollDragMove);
  document.removeEventListener('pointerup', onRollDragEnd);
  document.removeEventListener('pointercancel', cancelRollDrag);
  document.removeEventListener('keydown', onRollDragKey, true);
  document.querySelectorAll('.roll-drop-target').forEach((el) => el.classList.remove('roll-drop-target'));
  document.body.classList.remove('roll-dragging');
  if (d) {
    d.ghost?.remove();
    d.marker?.remove();
    d.cell.classList.remove('is-dragging');
  }
  return d;
}

function onRollDragEnd() {
  const d = finishRollDrag();
  if (!d || !d.started || !d.target) return;
  let to = d.target.ins;
  if (d.target.row === d.row && to > d.idx) to -= 1;
  if (d.target.row === d.row && to === d.idx) return;
  moveRollCell(d.prefix, d.row, d.idx, d.target.row, to);
}

function cancelRollDrag() {
  finishRollDrag();
}

function onRollDragKey(e) {
  if (e.key === 'Escape' && ROLL_DRAG) {
    e.preventDefault();
    e.stopPropagation();
    finishRollDrag();
    announceRoll('Move cancelled.');
  }
}

/* ======================= Close (×) button on every info / status message ======================= */
// Any message box matching DISMISSABLE_SELECTOR gets a close button while it shows text. Closing hides
// it only until a *new* message is written into it, so later feedback is never silently lost.

const DISMISSABLE_SELECTOR = [
  '.ocr-context-panel', '[id*="-feedback"]', '#login-error', '#edit-ocr-status', '#face-modal-status',
  '#doc-up-ai-status', '#doc-up-status', '#enh-status', '#bulk-status-note', '#up-ocr-status', '#docs-search-status',
].join(',');

function dismissableText(el) {
  let t = '';
  el.childNodes.forEach((n) => {
    if (!(n.nodeType === 1 && n.classList.contains('msg-close'))) t += n.textContent || '';
  });
  return t.trim();
}

function dismissMessage(btn) {
  const el = btn.closest('.msg-dismissable');
  if (!el) return;
  el.dataset.dismissedText = dismissableText(el);
  el.classList.add('msg-dismissed');
}

function syncDismissable(el, rewritten = false) {
  if (!el || el.matches('input, select, textarea, button')) return;
  const text = dismissableText(el);
  if (el.classList.contains('msg-dismissed') && text && (rewritten || text !== (el.dataset.dismissedText || ''))) {
    el.classList.remove('msg-dismissed'); // a new message was written: show it again
  }
  const btn = el.querySelector(':scope > .msg-close');
  if (!text) { if (btn) btn.remove(); return; }
  el.classList.add('msg-dismissable');
  if (!btn) {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'msg-close';
    b.title = 'Close';
    b.setAttribute('aria-label', 'Close message');
    b.innerHTML = '<span class="material-symbols-outlined" aria-hidden="true">close</span>';
    b.addEventListener('click', (e) => { e.preventDefault(); e.stopPropagation(); dismissMessage(b); });
    el.appendChild(b);
  }
}

function initDismissableMessages() {
  if (initDismissableMessages.done || !document.body) return;
  initDismissableMessages.done = true;
  document.querySelectorAll(DISMISSABLE_SELECTOR).forEach(syncDismissable);
  const pending = new Set();
  const rewritten = new Set();
  let scheduled = false;
  const flush = () => {
    scheduled = false;
    pending.forEach((el) => syncDismissable(el, rewritten.has(el)));
    pending.clear(); rewritten.clear();
  };
  const onlyCloseBtn = (list) => list.length > 0 && [...list].every((n) => n.nodeType === 1 && n.classList.contains('msg-close'));
  new MutationObserver((muts) => {
    for (const m of muts) {
      let node = m.target.nodeType === 1 ? m.target : m.target.parentElement;
      if (!node) continue;
      const host = node.closest(DISMISSABLE_SELECTOR);
      if (host) {
        pending.add(host);
        const ownChange = m.type === 'childList' && (onlyCloseBtn(m.addedNodes) || onlyCloseBtn(m.removedNodes))
          && !(m.addedNodes.length && !onlyCloseBtn(m.addedNodes)) && !(m.removedNodes.length && !onlyCloseBtn(m.removedNodes));
        if (!ownChange && m.type !== 'attributes') rewritten.add(host);
      }
      m.addedNodes.forEach((n) => {
        if (n.nodeType !== 1) return;
        if (n.matches(DISMISSABLE_SELECTOR)) pending.add(n);
        n.querySelectorAll && n.querySelectorAll(DISMISSABLE_SELECTOR).forEach((x) => pending.add(x));
      });
    }
    if (pending.size && !scheduled) { scheduled = true; requestAnimationFrame(flush); }
  }).observe(document.body, { childList: true, subtree: true, characterData: true });
}

if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', initDismissableMessages);
else initDismissableMessages();

/* ======================= Names below the photo (search results + viewer) ======================= */
// Each row of people is printed centred under the photograph, like the plaque itself:
//   Sitting (L to R): Col <name> (OC, Sr Wg), Maj <name>, Capt <name>
// Ranks are part of each stored name; appointments follow in brackets.

const ROLL_CAPTION_ROWS = [
  ['sitting', 'Sitting (L to R)'],
  ['standing1', 'Standing Row 1 (L to R)'],
  ['standing2', 'Standing Row 2 (L to R)'],
];

function highlightTermsHtml(text, terms) {
  const safe = escapeHtml(text);
  const list = (terms || []).filter((t) => t && t.length >= 2);
  if (!list.length) return safe;
  const re = new RegExp(`(${list.map((t) => escapeHtml(t).replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|')})`, 'gi');
  return safe.replace(re, '<mark>$1</mark>');
}

function rollCaptionHtml(roll, terms = [], opts = {}) {
  const r = roll || {};
  const rows = ROLL_CAPTION_ROWS
    .map(([key, label]) => [label, normalizeEntryList(r[key], 'Student')])
    .filter(([, entries]) => entries.length);
  if (!rows.length) return opts.emptyText ? `<div class="roll-caption-empty">${escapeHtml(opts.emptyText)}</div>` : '';
  return `<div class="roll-caption${opts.dark ? ' roll-caption-dark' : ''}">${rows.map(([label, entries]) => `
      <div class="roll-caption-row">
        <span class="roll-caption-label">${escapeHtml(label)}:</span>
        <span class="roll-caption-names">${entries.map((e, i) => {
          const appt = e.appointment ? ` <span class="roll-caption-appt">(${escapeHtml(e.appointment)})</span>` : '';
          const sep = i < entries.length - 1 ? '<span class="roll-caption-sep">,</span> ' : '';
          return `<span class="roll-caption-person${(e.role || '').toLowerCase() === 'staff' ? ' is-staff' : ''}">${highlightTermsHtml(e.name, terms)}${appt}</span>${sep}`;
        }).join('')}</span>
      </div>`).join('')}</div>`;
}

function searchTermsFromFilters(f) {
  const terms = [];
  if (f && f.q) terms.push(...String(f.q).split(/\s+/).filter((t) => t.length >= 2));
  if (f && f.person) terms.push(String(f.person));
  return terms;
}

function renderSearchResultHtml(item, f) {
  const isAuth = Boolean(STATE.authenticated && STATE.currentUser);
  const isCourse = isCoursePhoto(item);
  const terms = searchTermsFromFilters(f);
  const id = escapeJsAttr(item.id);
  const line = [
    item.courseDesignation || [item.courseName, item.batchNumber].filter(Boolean).join(' '),
    item.wing,
    item.captureDate || [item.captureMonth, item.year].filter(Boolean).join(' '),
  ].filter(Boolean).map(escapeHtml).join(' • ');
  const tags = (item.tags || []).map((t) => `<span class="tag-chip">#${escapeHtml(t)}</span>`).join('');
  return `
    <article class="search-result">
      <div class="search-result-photo">
        <img src="${safeImageUrl(item.imageUrl)}" alt="${escapeHtml(item.title)}" referrerpolicy="no-referrer" loading="lazy"
          onclick="openPhotoLightbox('${id}')"
          onerror="this.src='/src/assets/images/archive_campus_arch_1975_1796666730555.jpg'" />
      </div>
      <div class="search-result-head">
        <div class="kicker">${escapeHtml(item.accessionId || '')}${isCourse ? ' • COURSE PHOTOGRAPH' : ' • EVENT'}${item.status && item.status !== 'published' && typeof statusBadgeHtml === 'function' ? ` ${statusBadgeHtml(item.status)}` : ''}</div>
        <h3 class="font-serif">${highlightTermsHtml(item.title || '', terms)}</h3>
        ${line ? `<div class="search-result-line">${line}</div>` : ''}
      </div>
      ${isCourse ? rollCaptionHtml(item.namedRoll, terms, { emptyText: 'No names recorded for this photograph yet.' }) : (item.caption ? `<p class="search-result-caption">${highlightTermsHtml(item.caption, terms)}</p>` : '')}
      ${tags ? `<div class="search-result-tags">${tags}</div>` : ''}
      <div class="search-result-actions">
        <button type="button" class="btn-outline" onclick="openPhotoLightbox('${id}')">
          <span class="material-symbols-outlined" style="font-size:16px;">photo_camera</span><span>View Photo</span>
        </button>
        ${isAuth ? `
        <button type="button" class="btn-primary" onclick="openEditPhotoModal('${id}')">
          <span class="material-symbols-outlined" style="font-size:16px;">edit</span><span>Edit Metadata &amp; Names</span>
        </button>
        <button type="button" class="btn-outline" onclick="openCropTool('${id}')">
          <span class="material-symbols-outlined" style="font-size:16px;">crop</span><span>Crop Photo</span>
        </button>` : ''}
      </div>
    </article>`;
}

/* ======================= Crop tool (Admins + Archive Managers) ======================= */
// Drag inside the box to move it, drag a handle to resize, drag on the image outside it to draw a
// new box. "Auto-detect photo" asks the server for the text-free band (cuts off the printed names).
// The original image is always kept on the server and can be restored.

const CROP = { photoId: '', box: { x: 0, y: 0, w: 1, h: 1 }, drag: null, busy: false };

function cropPhoto() {
  return (STATE.allPhotos || STATE.photos || []).find((p) => p.id === CROP.photoId) || null;
}

function ensureCropOverlay() {
  let el = document.getElementById('crop-tool');
  if (el) return el;
  el = document.createElement('div');
  el.id = 'crop-tool';
  el.className = 'crop-tool';
  el.setAttribute('role', 'dialog');
  el.setAttribute('aria-label', 'Crop photograph');
  el.innerHTML = `
    <div class="crop-bar">
      <div class="crop-title"><span class="material-symbols-outlined" aria-hidden="true">crop</span><strong>Crop Photo</strong>
        <span id="crop-subtitle" class="crop-sub"></span></div>
      <div class="crop-actions">
        <button type="button" class="btn-outline" onclick="cropAutoDetect()" id="crop-detect-btn"><span class="material-symbols-outlined">auto_awesome</span><span>Auto-detect photo</span></button>
        <button type="button" class="btn-outline" onclick="cropSetBox({x:0,y:0,w:1,h:1})"><span class="material-symbols-outlined">fullscreen</span><span>Whole image</span></button>
        <button type="button" class="btn-outline" id="crop-restore-btn" onclick="cropRestoreOriginal()" style="display:none;"><span class="material-symbols-outlined">history</span><span>Restore original</span></button>
        <button type="button" class="btn-outline" onclick="closeCropTool()">Cancel</button>
        <button type="button" class="btn-primary" id="crop-apply-btn" onclick="cropApply()"><span class="material-symbols-outlined">check</span><span>Apply crop</span></button>
      </div>
    </div>
    <div class="crop-stage" id="crop-stage">
      <div class="crop-frame" id="crop-frame">
        <img id="crop-img" alt="" draggable="false" />
        <div class="crop-shade" id="crop-shade"></div>
        <div class="crop-box" id="crop-box" tabindex="0" aria-label="Crop area (arrow keys move it, Shift+arrows resize it)">
          ${['nw', 'n', 'ne', 'e', 'se', 's', 'sw', 'w'].map((h) => `<span class="crop-handle crop-h-${h}" data-handle="${h}"></span>`).join('')}
          <span class="crop-grid"></span>
        </div>
      </div>
    </div>
    <div class="crop-foot"><span id="crop-info" class="font-mono"></span><span id="crop-status" class="font-mono"></span></div>`;
  document.body.appendChild(el);
  const frame = el.querySelector('#crop-frame');
  frame.addEventListener('pointerdown', cropPointerDown);
  el.querySelector('#crop-box').addEventListener('keydown', cropKey);
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && el.classList.contains('open')) { e.stopPropagation(); closeCropTool(); }
  }, true);
  window.addEventListener('resize', () => { if (el.classList.contains('open')) renderCropBox(); });
  return el;
}

function openCropTool(photoId) {
  if (!photoId) return;
  CROP.photoId = photoId;
  const p = cropPhoto();
  if (!p) return;
  const el = ensureCropOverlay();
  const img = el.querySelector('#crop-img');
  const status = el.querySelector('#crop-status');
  status.textContent = '';
  el.querySelector('#crop-subtitle').textContent = `${p.accessionId} — ${p.title}`;
  const cropped = Boolean(p.originalImageUrl);
  el.querySelector('#crop-restore-btn').style.display = cropped ? '' : 'none';
  CROP.box = { x: 0, y: 0, w: 1, h: 1 };
  img.onload = () => renderCropBox();
  img.src = `${safeImageUrl(p.imageUrl)}${String(p.imageUrl).includes('?') ? '&' : '?'}v=${Date.now()}`;
  el.classList.add('open');
  document.body.classList.add('crop-open');
  setTimeout(() => el.querySelector('#crop-box').focus(), 50);
}

function closeCropTool() {
  const el = document.getElementById('crop-tool');
  if (el) el.classList.remove('open');
  document.body.classList.remove('crop-open');
  CROP.drag = null;
}

function cropSetBox(b) {
  const MIN = 0.03;
  let { x, y, w, h } = b;
  w = Math.min(1, Math.max(MIN, w));
  h = Math.min(1, Math.max(MIN, h));
  x = Math.min(1 - w, Math.max(0, x));
  y = Math.min(1 - h, Math.max(0, y));
  CROP.box = { x, y, w, h };
  renderCropBox();
}

function renderCropBox() {
  const img = document.getElementById('crop-img');
  const boxEl = document.getElementById('crop-box');
  const shade = document.getElementById('crop-shade');
  if (!img || !boxEl || !img.naturalWidth) return;
  const { x, y, w, h } = CROP.box;
  Object.assign(boxEl.style, { left: `${x * 100}%`, top: `${y * 100}%`, width: `${w * 100}%`, height: `${h * 100}%` });
  // Dim everything outside the box.
  shade.style.clipPath = `polygon(0 0, 100% 0, 100% 100%, 0 100%, 0 0, ${x * 100}% ${y * 100}%, ${x * 100}% ${(y + h) * 100}%, ${(x + w) * 100}% ${(y + h) * 100}%, ${(x + w) * 100}% ${y * 100}%, ${x * 100}% ${y * 100}%)`;
  const pw = Math.round(w * img.naturalWidth);
  const ph = Math.round(h * img.naturalHeight);
  document.getElementById('crop-info').textContent = `Crop: ${pw} × ${ph}px of ${img.naturalWidth} × ${img.naturalHeight}px`;
}

function cropPointerDown(e) {
  if (e.button !== 0) return;
  const frame = document.getElementById('crop-frame');
  const rect = frame.getBoundingClientRect();
  const px = (e.clientX - rect.left) / rect.width;
  const py = (e.clientY - rect.top) / rect.height;
  const handle = e.target.closest('.crop-handle');
  const inBox = e.target.closest('#crop-box');
  CROP.drag = {
    mode: handle ? handle.dataset.handle : (inBox ? 'move' : 'draw'),
    sx: px, sy: py, start: { ...CROP.box }, rect,
  };
  if (CROP.drag.mode === 'draw') CROP.box = { x: px, y: py, w: 0.001, h: 0.001 };
  frame.setPointerCapture(e.pointerId);
  frame.addEventListener('pointermove', cropPointerMove);
  frame.addEventListener('pointerup', cropPointerUp, { once: true });
  frame.addEventListener('pointercancel', cropPointerUp, { once: true });
  e.preventDefault();
}

function cropPointerMove(e) {
  const d = CROP.drag;
  if (!d) return;
  const px = Math.min(1, Math.max(0, (e.clientX - d.rect.left) / d.rect.width));
  const py = Math.min(1, Math.max(0, (e.clientY - d.rect.top) / d.rect.height));
  const dx = px - d.sx;
  const dy = py - d.sy;
  const s = d.start;
  if (d.mode === 'move') { cropSetBox({ ...s, x: s.x + dx, y: s.y + dy }); return; }
  if (d.mode === 'draw') {
    cropSetBox({ x: Math.min(d.sx, px), y: Math.min(d.sy, py), w: Math.abs(px - d.sx), h: Math.abs(py - d.sy) });
    return;
  }
  let { x, y, w, h } = s;
  const right = s.x + s.w;
  const bottom = s.y + s.h;
  if (d.mode.includes('w')) { x = Math.min(px, right - 0.03); w = right - x; }
  if (d.mode.includes('e')) { w = Math.max(0.03, px - s.x); }
  if (d.mode.includes('n')) { y = Math.min(py, bottom - 0.03); h = bottom - y; }
  if (d.mode.includes('s')) { h = Math.max(0.03, py - s.y); }
  cropSetBox({ x, y, w, h });
}

function cropPointerUp() {
  const frame = document.getElementById('crop-frame');
  frame.removeEventListener('pointermove', cropPointerMove);
  CROP.drag = null;
}

function cropKey(e) {
  const step = e.altKey ? 0.002 : 0.01;
  const b = { ...CROP.box };
  const map = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] };
  if (map[e.key]) {
    const [dx, dy] = map[e.key];
    if (e.shiftKey) { b.w += dx; b.h += dy; } else { b.x += dx; b.y += dy; }
    cropSetBox(b);
    e.preventDefault();
  } else if (e.key === 'Enter') {
    cropApply();
    e.preventDefault();
  }
}

function cropStatus(msg, ok = null) {
  const st = document.getElementById('crop-status');
  if (!st) return;
  st.textContent = msg;
  st.style.color = ok === true ? 'var(--success)' : ok === false ? 'var(--danger)' : '';
}

async function cropRequest(body) {
  const res = await fetch(`/api/v1/photos/${encodeURIComponent(CROP.photoId)}/crop`, {
    method: 'POST', headers: authHeaders(), body: JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.message || data.error || `HTTP ${res.status}`);
  return data;
}

async function cropAutoDetect() {
  if (CROP.busy) return;
  CROP.busy = true;
  cropStatus('Looking for the photograph (reading where the text is)…');
  try {
    const data = await cropRequest({ detect: true });
    const s = data.suggestion || {};
    cropSetBox({ x: s.x, y: s.y, w: s.w, h: s.h });
    cropStatus(s.method === 'whole image'
      ? 'Could not find a clear photo area — adjust the box by hand.'
      : 'Suggested the photo area above/below the printed text — adjust if needed, then Apply.', s.method !== 'whole image');
  } catch (err) {
    cropStatus(`Auto-detect failed: ${err.message}`, false);
  } finally {
    CROP.busy = false;
  }
}

async function afterCropSaved(data, msg) {
  if (data.bootstrap) applyBootstrap(data.bootstrap);
  else if (typeof refreshBootstrap === 'function') await refreshBootstrap();
  const editOpen = document.getElementById('edit-photo-modal')?.classList.contains('open');
  if (editOpen && document.getElementById('edit-photo-id')?.value === CROP.photoId) {
    const fb = document.getElementById('edit-photo-feedback');
    if (fb) { fb.style.color = 'var(--success)'; fb.textContent = msg; }
    const fresh = findPhotoById(CROP.photoId);
    if (fresh) showEditPhotoPreview(fresh);
  }
  const lbOpen = document.getElementById('photo-lightbox-modal')?.classList.contains('open');
  if (lbOpen && typeof activeLightboxPhotoId !== 'undefined' && activeLightboxPhotoId === CROP.photoId) openPhotoLightbox(CROP.photoId);
}

async function cropApply() {
  if (CROP.busy) return;
  const b = CROP.box;
  if (b.x <= 0.001 && b.y <= 0.001 && b.w >= 0.999 && b.h >= 0.999) {
    cropStatus('The box covers the whole image — drag it smaller first.', false);
    return;
  }
  CROP.busy = true;
  document.getElementById('crop-apply-btn').disabled = true;
  cropStatus('Cropping…');
  try {
    const data = await cropRequest(b);
    closeCropTool();
    await afterCropSaved(data, `Cropped to ${data.width} × ${data.height}px. The original is kept — use Crop Photo → Restore original to undo.`);
  } catch (err) {
    cropStatus(`Crop failed: ${err.message}`, false);
  } finally {
    CROP.busy = false;
    document.getElementById('crop-apply-btn').disabled = false;
  }
}

async function cropRestoreOriginal() {
  if (CROP.busy) return;
  CROP.busy = true;
  cropStatus('Restoring the original image…');
  try {
    const data = await cropRequest({ restore: true });
    closeCropTool();
    await afterCropSaved(data, 'Original (uncropped) image restored.');
  } catch (err) {
    cropStatus(`Restore failed: ${err.message}`, false);
  } finally {
    CROP.busy = false;
  }
}

/* ======================= People database (rename / merge people across every photo) ======================= */

let PEOPLE_DB = [];
let PEOPLE_PAGE = 1;
let PEOPLE_EDIT = '';      // key of the row being edited
let PEOPLE_OPEN = '';      // key of the row whose photo list is expanded
const PEOPLE_SELECTED = new Set();
const PEOPLE_PER_PAGE = 50;

async function loadPeopleDb(force = false) {
  const list = document.getElementById('people-list');
  if (!list) return;
  if (PEOPLE_DB.length && !force) { renderPeopleTable(); }
  try {
    const res = await fetch('/api/v1/people', { headers: authHeaders() });
    const data = await res.json();
    if (!res.ok) throw new Error(data.message || data.error || `HTTP ${res.status}`);
    PEOPLE_DB = data.people || [];
    for (const k of [...PEOPLE_SELECTED]) if (!PEOPLE_DB.some((p) => p.key === k)) PEOPLE_SELECTED.delete(k);
    renderPeopleTable();
  } catch (err) {
    list.innerHTML = `<tr><td colspan="6" style="color:var(--danger);">Could not load people: ${escapeHtml(err.message)}</td></tr>`;
  }
}

function peopleFiltered() {
  const q = (document.getElementById('people-search')?.value || '').trim().toLowerCase();
  const sort = document.getElementById('people-sort')?.value || 'count';
  let rows = PEOPLE_DB.filter((p) => !q || [p.name, ...p.variants, ...p.appointments].join(' ').toLowerCase().includes(q));
  rows = rows.slice().sort(sort === 'name'
    ? (a, b) => a.name.localeCompare(b.name)
    : (a, b) => b.photoCount - a.photoCount || a.name.localeCompare(b.name));
  return rows;
}

function renderPeopleTable() {
  const list = document.getElementById('people-list');
  if (!list) return;
  const rows = peopleFiltered();
  const pages = Math.max(1, Math.ceil(rows.length / PEOPLE_PER_PAGE));
  PEOPLE_PAGE = Math.min(Math.max(1, PEOPLE_PAGE), pages);
  const pageRows = rows.slice((PEOPLE_PAGE - 1) * PEOPLE_PER_PAGE, PEOPLE_PAGE * PEOPLE_PER_PAGE);
  list.innerHTML = pageRows.length ? pageRows.map((p) => {
    const k = escapeJsAttr(p.key);
    const checked = PEOPLE_SELECTED.has(p.key) ? 'checked' : '';
    const variants = p.variants.length > 1
      ? `<div class="wp-sub">Also written: ${p.variants.slice(1, 4).map(escapeHtml).join(' · ')}${p.variants.length > 4 ? ' …' : ''}</div>` : '';
    if (PEOPLE_EDIT === p.key) {
      return `<tr class="is-editing">
        <td></td>
        <td colspan="3">
          <div style="display:grid;grid-template-columns:minmax(200px,2fr) minmax(140px,1fr) 130px;gap:8px;">
            <input id="people-edit-name" class="input-control" value="${escapeHtml(p.name)}" aria-label="Name with rank" />
            <input id="people-edit-appt" class="input-control" value="${escapeHtml(p.appointments[0] || '')}" placeholder="Appointment (blank = none)" aria-label="Appointment" />
            <select id="people-edit-role" class="select-control" aria-label="Role">
              <option value="">Keep role</option><option value="Staff">Staff</option><option value="Student">Student</option>
            </select>
          </div>
          <div class="wp-sub">Saving updates this person in all ${p.photoCount} photograph${p.photoCount === 1 ? '' : 's'}.</div>
        </td>
        <td>${p.photoCount}</td>
        <td><div style="display:flex;gap:6px;">
          <button type="button" class="btn-primary" onclick="savePersonEdit('${k}')">Save</button>
          <button type="button" class="btn-outline" onclick="PEOPLE_EDIT=''; renderPeopleTable()">Cancel</button>
        </div></td>
      </tr>`;
    }
    const photosOpen = PEOPLE_OPEN === p.key;
    const photoList = photosOpen ? `<tr class="people-photos-row"><td></td><td colspan="5">
        <div class="people-photos">${p.photos.map((ph) => `
          <button type="button" class="people-photo-chip" onclick="openEditPhotoModal('${escapeJsAttr(ph.id)}')" title="Open ${escapeHtml(ph.accessionId)} to edit">
            <span class="font-mono">${escapeHtml(ph.accessionId)}</span> ${escapeHtml(ph.course || ph.title)}${ph.year ? ` (${escapeHtml(String(ph.year))})` : ''}
            <span class="wp-sub">${escapeHtml(ph.row)} #${ph.position}</span>
          </button>`).join('')}</div></td></tr>` : '';
    return `<tr>
      <td><input type="checkbox" ${checked} onchange="togglePersonSelected('${k}', this.checked)" aria-label="Select ${escapeHtml(p.name)}" /></td>
      <td><strong>${escapeHtml(p.name)}</strong>${variants}</td>
      <td>${p.appointments.map(escapeHtml).join(', ') || '<span class="wp-sub">—</span>'}</td>
      <td>${p.roles.map(escapeHtml).join(', ')}</td>
      <td><button type="button" class="btn-link" onclick="PEOPLE_OPEN = PEOPLE_OPEN === '${k}' ? '' : '${k}'; renderPeopleTable()" aria-expanded="${photosOpen}">${p.photoCount} ${photosOpen ? '▴' : '▾'}</button></td>
      <td><div style="display:flex;gap:6px;flex-wrap:nowrap;">
        <button type="button" class="btn-outline" onclick="PEOPLE_EDIT='${k}'; renderPeopleTable(); setTimeout(()=>document.getElementById('people-edit-name')?.focus(),30)">Edit</button>
        <button type="button" class="btn-outline" onclick="searchPersonPhotos('${k}')" title="Show their photographs in the Archive">Photos</button>
      </div></td>
    </tr>${photoList}`;
  }).join('') : '<tr><td colspan="6" class="font-mono" style="color:var(--text-muted);">No people found. Names appear here once photographs have a named roll.</td></tr>';
  const sel = document.getElementById('people-selection-count');
  if (sel) sel.textContent = `${PEOPLE_SELECTED.size} selected • ${rows.length} people`;
  const dl = document.getElementById('people-merge-options');
  if (dl) dl.innerHTML = PEOPLE_DB.filter((p) => PEOPLE_SELECTED.has(p.key)).map((p) => `<option value="${escapeHtml(p.name)}"></option>`).join('');
  if (typeof renderPagination === 'function') renderPagination('people-pagination', PEOPLE_PAGE, rows.length, PEOPLE_PER_PAGE, 'goPeoplePage');
}

function goPeoplePage(page) { PEOPLE_PAGE = page; renderPeopleTable(); }

function togglePersonSelected(key, on) {
  if (on) PEOPLE_SELECTED.add(key); else PEOPLE_SELECTED.delete(key);
  const first = PEOPLE_DB.find((p) => PEOPLE_SELECTED.has(p.key));
  const inp = document.getElementById('people-merge-name');
  if (inp && !inp.value && first) inp.value = first.name;
  renderPeopleTable();
}

function toggleAllPeople(on) {
  const rows = peopleFiltered().slice((PEOPLE_PAGE - 1) * PEOPLE_PER_PAGE, PEOPLE_PAGE * PEOPLE_PER_PAGE);
  rows.forEach((p) => (on ? PEOPLE_SELECTED.add(p.key) : PEOPLE_SELECTED.delete(p.key)));
  renderPeopleTable();
}

function peopleFeedback(msg, ok = true) {
  const fb = document.getElementById('people-feedback');
  if (!fb) return;
  fb.style.color = ok ? 'var(--success)' : 'var(--danger)';
  fb.textContent = msg;
}

async function renamePeople(names, to, extra = {}) {
  const res = await fetch('/api/v1/people/rename', {
    method: 'POST', headers: authHeaders(), body: JSON.stringify({ names, to, ...extra }),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.message || data.error || `HTTP ${res.status}`);
  if (data.bootstrap) applyBootstrap(data.bootstrap);
  return data;
}

async function savePersonEdit(key) {
  const p = PEOPLE_DB.find((x) => x.key === key);
  if (!p) return;
  const to = (document.getElementById('people-edit-name')?.value || '').trim();
  const appt = (document.getElementById('people-edit-appt')?.value || '').trim();
  const role = document.getElementById('people-edit-role')?.value || '';
  if (!to) { peopleFeedback('Name cannot be empty.', false); return; }
  const extra = {};
  if (appt !== (p.appointments[0] || '') || p.appointments.length > 1) extra.appointment = appt;
  if (role) extra.role = role;
  try {
    const data = await renamePeople(p.variants, to, extra);
    PEOPLE_EDIT = '';
    peopleFeedback(`Updated "${to}" in ${data.changedPhotos} photograph${data.changedPhotos === 1 ? '' : 's'}.`);
    await loadPeopleDb(true);
  } catch (err) {
    peopleFeedback(`Update failed: ${err.message}`, false);
  }
}

async function mergeSelectedPeople() {
  const chosen = PEOPLE_DB.filter((p) => PEOPLE_SELECTED.has(p.key));
  const to = (document.getElementById('people-merge-name')?.value || '').trim();
  if (chosen.length < 2) { peopleFeedback('Select at least two people to merge.', false); return; }
  if (!to) { peopleFeedback('Type (or pick) the name to keep.', false); return; }
  const names = chosen.flatMap((p) => p.variants);
  if (!confirm(`Merge ${chosen.length} people into "${to}"?\n\n${chosen.map((p) => `• ${p.name} (${p.photoCount} photo${p.photoCount === 1 ? '' : 's'})`).join('\n')}\n\nThis renames them in every photograph.`)) return;
  try {
    const data = await renamePeople(names, to);
    PEOPLE_SELECTED.clear();
    document.getElementById('people-merge-name').value = '';
    peopleFeedback(`Merged into "${to}" across ${data.changedPhotos} photograph${data.changedPhotos === 1 ? '' : 's'}.`);
    await loadPeopleDb(true);
  } catch (err) {
    peopleFeedback(`Merge failed: ${err.message}`, false);
  }
}

function searchPersonPhotos(key) {
  const p = PEOPLE_DB.find((x) => x.key === key);
  if (!p) return;
  switchView('archive');
  setTimeout(() => {
    const inp = document.getElementById('gallery-search-input');
    if (inp) { inp.value = p.name; renderGalleryGrid(); }
  }, 60);
}

// ---- probable duplicates (OCR spelling variants of the same person)
function personCore(name) {
  // Drop the rank so "Maj A Kumar" and "Lt Col A Kumar" (promotion) still compare on the name.
  const rankRe = new RegExp(`^(?:${(window.RANK_WORDS || ['gen', 'lt gen', 'maj gen', 'brig', 'col', 'lt col', 'maj', 'capt', 'lt', '2lt', 'sub maj', 'sub', 'nb sub', 'hav', 'nk', 'sep', 'sigmn', 'wg cdr', 'sqn ldr', 'cdr', 'lt cdr', 'dr', 'prof', 'mr', 'mrs', 'ms', 'shri', 'smt']).sort((a, b) => b.length - a.length).map((r) => r.replace(/\s+/g, '\\.?\\s+')).join('|')})\\.?\\s+`, 'i');
  return String(name || '').replace(rankRe, '').toLowerCase().replace(/[^a-z ]/g, '').replace(/\s+/g, ' ').trim();
}

function similarityRatio(a, b) {
  if (a === b) return 1;
  const m = a.length, n = b.length;
  if (!m || !n) return 0;
  let prev = Array.from({ length: n + 1 }, (_, j) => j);
  for (let i = 1; i <= m; i += 1) {
    const cur = [i];
    for (let j = 1; j <= n; j += 1) cur[j] = Math.min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1));
    prev = cur;
  }
  return 1 - prev[n] / Math.max(m, n);
}

function findSimilarPeople() {
  const box = document.getElementById('people-similar');
  if (!box) return;
  const items = PEOPLE_DB.map((p) => ({ p, core: personCore(p.name) })).filter((x) => x.core.length >= 4);
  const pairs = [];
  for (let i = 0; i < items.length && pairs.length < 60; i += 1) {
    for (let j = i + 1; j < items.length; j += 1) {
      const a = items[i], b = items[j];
      if (Math.abs(a.core.length - b.core.length) > 4) continue;
      const r = similarityRatio(a.core, b.core);
      if (r >= 0.84) pairs.push({ a: a.p, b: b.p, r });
    }
  }
  pairs.sort((x, y) => y.r - x.r);
  box.style.display = '';
  box.innerHTML = pairs.length ? `
    <div class="meta-box" style="display:flex;flex-direction:column;gap:6px;">
      <div class="kicker" style="margin:0;">PROBABLY THE SAME PERSON (${pairs.length})</div>
      ${pairs.map(({ a, b, r }) => {
        const keep = a.photoCount >= b.photoCount ? a : b;
        return `<div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;font-size:13px;">
          <span><strong>${escapeHtml(a.name)}</strong> (${a.photoCount})</span> ≈ <span><strong>${escapeHtml(b.name)}</strong> (${b.photoCount})</span>
          <span class="wp-sub">${Math.round(r * 100)}% alike</span>
          <button type="button" class="btn-outline" onclick="mergePeoplePair('${escapeJsAttr(a.key)}','${escapeJsAttr(b.key)}','${escapeJsAttr(keep.name)}')">Merge as "${escapeHtml(keep.name)}"</button>
        </div>`;
      }).join('')}
    </div>` : '<div class="meta-box wp-sub">No similar names found.</div>';
}

async function mergePeoplePair(ka, kb, keepName) {
  const a = PEOPLE_DB.find((p) => p.key === ka);
  const b = PEOPLE_DB.find((p) => p.key === kb);
  if (!a || !b) return;
  const to = prompt('Name to keep for both (you can correct it):', keepName);
  if (!to || !to.trim()) return;
  try {
    const data = await renamePeople([...a.variants, ...b.variants], to.trim());
    peopleFeedback(`Merged into "${to.trim()}" across ${data.changedPhotos} photograph${data.changedPhotos === 1 ? '' : 's'}.`);
    await loadPeopleDb(true);
    findSimilarPeople();
  } catch (err) {
    peopleFeedback(`Merge failed: ${err.message}`, false);
  }
}

/* ======================= Bulk upload → background OCR queue ======================= */
// "Upload all first": every photo is saved immediately (Draft) with ocrQueue:true; the server's worker
// then OCRs them one by one. We poll the queue and update each row as its details arrive.

let BULK_OCR_BATCH = '';
let BULK_OCR_TIMER = null;

function bulkBackgroundOcrEnabled() {
  const cb = document.getElementById('bulk-bg-ocr');
  return cb ? cb.checked : false;
}

function persistBulkBgChoice(on) {
  try { localStorage.setItem('mcte_bulk_bg_ocr', on ? '1' : '0'); } catch (_) {}
}

(function restoreBulkBgChoice() {
  const apply = () => {
    const cb = document.getElementById('bulk-bg-ocr');
    let v = null;
    try { v = localStorage.getItem('mcte_bulk_bg_ocr'); } catch (_) {}
    if (cb && v !== null) cb.checked = v === '1';
  };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', apply); else apply();
})();

async function uploadAllForBackgroundOcr() {
  if (BULK_RUNNING) return;
  BULK_RUNNING = true;
  setBulkButtonsBusy(true);
  const defaultType = (document.getElementById('bulk-default-type') || {}).value || 'course';
  BULK_OCR_BATCH = BULK_OCR_BATCH || `b${Date.now().toString(36)}`;
  let uploaded = 0;
  let failed = 0;
  try {
    for (;;) {
      const item = BULK_QUEUE.find((x) => x.status !== 'saved' && x.status !== 'queued-ocr' && !x.bgTried);
      if (!item) break;
      item.bgTried = true;
      item.status = 'saving';
      item.statusText = 'Uploading…';
      renderBulkQueue();
      const payload = {
        ...bulkPayloadFor(item, defaultType),
        accessionId: '',            // auto; replaced by the OCR-based ID when OCR finishes
        ocrQueue: true,
        ocrBatch: BULK_OCR_BATCH,
        originalFileName: item.filename,
      };
      try {
        const res = await fetchWithServerRetry('/api/v1/photos?compact=1', { method: 'POST', headers: authHeaders(), body: JSON.stringify(payload) },
          (msg) => { item.statusText = msg; renderBulkQueue(); });
        const data = await res.json().catch(() => ({}));
        if (res.ok && data.photo) {
          item.photoId = data.photo.id;
          item.accessionId = data.photo.accessionId;
          item.status = 'queued-ocr';
          item.statusText = 'Uploaded — waiting for OCR';
          uploaded += 1;
        } else {
          item.status = 'error';
          item.statusText = `Skipped — upload failed: ${(data && (data.message || data.error)) || `HTTP ${res.status}`}`;
          failed += 1;
        }
      } catch (err) {
        item.status = 'error';
        item.statusText = `Skipped — upload failed: ${(err && err.message) || 'network error'}`;
        failed += 1;
      }
      renderBulkQueue();
    }
  } finally {
    BULK_RUNNING = false;
    setBulkButtonsBusy(false);
    BULK_QUEUE.forEach((x) => { delete x.bgTried; });
  }
  const st = document.getElementById('bulk-status-text');
  if (st) {
    st.style.color = failed ? 'var(--danger)' : 'var(--success)';
    st.textContent = `Uploaded ${uploaded} photo${uploaded === 1 ? '' : 's'}${failed ? ` • ${failed} failed to upload` : ''} — OCR is now running in the background, one photo at a time.`;
  }
  startBulkOcrPolling();
}

function startBulkOcrPolling() {
  clearInterval(BULK_OCR_TIMER);
  pollBulkOcrQueue();
  BULK_OCR_TIMER = setInterval(pollBulkOcrQueue, 4000);
}

async function pollBulkOcrQueue() {
  const box = document.getElementById('bulk-ocr-progress');
  if (!BULK_OCR_BATCH || !box) return;
  let data;
  try {
    const res = await fetch(`/api/v1/photos/ocr-queue?batch=${encodeURIComponent(BULK_OCR_BATCH)}`, { headers: authHeaders() });
    if (!res.ok) return; // server restarting — try again next tick
    data = await res.json();
  } catch (_) { return; }
  const c = data.counts || {};
  const finished = (c.done || 0) + (c.failed || 0) + (c.cancelled || 0);
  const pct = data.total ? Math.round((finished / data.total) * 100) : 0;
  box.style.display = '';
  box.innerHTML = `
    <div class="bulk-ocr-head">
      <span class="material-symbols-outlined" aria-hidden="true">${data.pending ? 'progress_activity' : 'task_alt'}</span>
      <strong>Background OCR: ${finished} of ${data.total} finished</strong>
      <span class="wp-sub">${c.done || 0} done • ${c.failed || 0} failed • ${c.queued || 0} waiting${c.running ? ' • 1 running' : ''}</span>
    </div>
    <div class="bulk-ocr-bar"><span style="width:${pct}%"></span></div>
    ${data.current ? `<div class="wp-sub">Now reading: ${escapeHtml(data.current.filename || data.current.title)}</div>` : ''}
    <div class="bulk-ocr-actions">
      ${c.failed ? '<button type="button" class="btn-outline" onclick="bulkOcrAction(\'retry_failed\')">Retry failed</button>' : ''}
      ${data.pending ? '<button type="button" class="btn-outline" onclick="bulkOcrAction(\'cancel\')">Stop the rest</button>' : ''}
      ${!data.pending ? '<button type="button" class="btn-primary" onclick="switchView(\'manage\')">Review in Manage</button>' : ''}
    </div>`;
  // Update each queue row.
  const byId = new Map((data.items || []).map((it) => [it.id, it]));
  let changed = false;
  BULK_QUEUE.forEach((item) => {
    const it = item.photoId && byId.get(item.photoId);
    if (!it) return;
    let text = item.statusText;
    let status = item.status;
    if (it.status === 'done') { status = 'saved'; text = `OCR done — ${it.accessionId}${it.course ? ` • ${it.course}` : ''}`; item.title = it.title; item.accessionId = it.accessionId; }
    else if (it.status === 'running') { status = 'queued-ocr'; text = 'Reading text (OCR + AI)…'; }
    else if (it.status === 'queued') { status = 'queued-ocr'; text = 'Uploaded — waiting for OCR'; }
    else if (it.status === 'failed') { status = 'saved'; text = `Saved, but OCR failed (${it.error || 'error'}) — fill details in Manage or press Retry failed`; }
    else if (it.status === 'cancelled') { status = 'saved'; text = 'Saved — OCR stopped'; }
    if (status !== item.status || text !== item.statusText) { item.status = status; item.statusText = text; changed = true; }
  });
  if (changed) renderBulkQueue();
  if (!data.pending) {
    clearInterval(BULK_OCR_TIMER);
    BULK_OCR_TIMER = null;
    try {
      const r = await fetch('/api/v1/bootstrap', { headers: authHeaders() });
      if (r.ok) applyBootstrap(await r.json());
    } catch (_) {}
  }
}

async function bulkOcrAction(action) {
  if (action === 'cancel' && !confirm('Stop OCR for the photos still waiting? They stay saved; you can fill their details by hand.')) return;
  try {
    await fetch('/api/v1/photos/ocr-queue', { method: 'POST', headers: authHeaders(), body: JSON.stringify({ action, batch: BULK_OCR_BATCH }) });
  } catch (_) {}
  startBulkOcrPolling();
}

// Small always-visible indicator for staff while the background OCR queue is working
// (also after a page reload, when the bulk screen no longer knows the batch).
let OCR_PILL_TIMER = null;
async function refreshOcrPill() {
  if (!(STATE.authenticated && STATE.currentUser)) return;
  let data;
  try {
    const res = await fetch('/api/v1/photos/ocr-queue', { headers: authHeaders() });
    if (!res.ok) return;
    data = await res.json();
  } catch (_) { return; }
  let pill = document.getElementById('ocr-queue-pill');
  if (!data.pending) {
    if (pill) pill.remove();
    clearInterval(OCR_PILL_TIMER);
    OCR_PILL_TIMER = null;
    return;
  }
  if (!pill) {
    pill = document.createElement('button');
    pill.type = 'button';
    pill.id = 'ocr-queue-pill';
    pill.className = 'ocr-queue-pill';
    pill.title = 'Background OCR is filling in photo details. Click to open Bulk Upload.';
    pill.onclick = () => { if (typeof startUploadFlow === 'function') startUploadFlow('bulk', false); };
    document.body.appendChild(pill);
  }
  const c = data.counts || {};
  pill.innerHTML = `<span class="material-symbols-outlined" aria-hidden="true">progress_activity</span> Background OCR: ${(c.done || 0) + (c.failed || 0)} of ${data.total - (c.cancelled || 0)}${c.failed ? ` • ${c.failed} failed` : ''}`;
  if (!OCR_PILL_TIMER) OCR_PILL_TIMER = setInterval(refreshOcrPill, 8000);
}
setTimeout(refreshOcrPill, 2500);

// Staff-only "status" filter on All Photographs (added from JS so no template change is needed).
function ensureGalleryStatusFilter(isStaff) {
  let sel = document.getElementById('gallery-status-filter');
  if (!isStaff) { if (sel) sel.remove(); return; }
  if (sel) return;
  const anchor = document.getElementById('gallery-tag-filter');
  if (!anchor) return;
  sel = document.createElement('select');
  sel.id = 'gallery-status-filter';
  sel.className = 'select-control';
  sel.setAttribute('aria-label', 'Filter by status (staff only)');
  sel.innerHTML = '<option value="">All Statuses</option><option value="published">Published</option>'
    + '<option value="draft">Draft</option><option value="pending">Pending Review</option>';
  sel.onchange = () => renderGalleryGrid();
  anchor.insertAdjacentElement('afterend', sel);
}

// Warn before reloading/closing the page while photos are still being sent from this browser.
// (After the upload, background OCR runs on the server and needs nothing from the browser.)
window.addEventListener('beforeunload', (e) => {
  const sending = (typeof BULK_RUNNING !== 'undefined' && BULK_RUNNING)
    || (typeof BULK_UPLOADING !== 'undefined' && BULK_UPLOADING)
    || (typeof rollTableDirty === 'function' && rollTableDirty());
  if (!sending) return;
  e.preventDefault();
  e.returnValue = '';
});

/* ---- Edit Photograph dialog: show the image first ---- */
function showEditPhotoPreview(p) {
  const modal = document.getElementById('edit-photo-modal');
  const box = modal && modal.querySelector('.modal-box');
  const form = document.getElementById('edit-photo-form');
  if (!box || !form || !p) return;
  let fig = document.getElementById('edit-photo-preview');
  if (!fig) {
    fig = document.createElement('figure');
    fig.id = 'edit-photo-preview';
    fig.className = 'edit-photo-preview';
    const anchor = document.getElementById('edit-ocr-status') || form;
    anchor.parentNode.insertBefore(fig, anchor);
  }
  const url = safeImageUrl(p.imageUrl);
  const cropped = Boolean(p.originalImageUrl);
  const isVideo = p.mediaType === 'video' && p.videoUrl;
  modal.classList.toggle('is-video', Boolean(isVideo));
  if (isVideo) {
    fig.innerHTML = `
      <video src="${escapeHtml(p.videoUrl)}" poster="${escapeHtml(url)}" controls playsinline preload="metadata"></video>
      <figcaption class="font-mono">${escapeHtml(p.accessionId || '')} • video${p.durationSec ? ` ${escapeHtml(formatDuration(p.durationSec))}` : ''} • stored as-is, no AI analysis</figcaption>`;
    return;
  }
  fig.innerHTML = `
    <a href="${escapeHtml(url)}" target="_blank" rel="noopener" title="Open the full-size image in a new tab">
      <img src="${escapeHtml(url)}" alt="${escapeHtml(p.title || 'Photograph being edited')}" />
    </a>
    <figcaption class="font-mono">${escapeHtml(p.accessionId || '')}${p.imageFilename ? ` • ${escapeHtml(p.imageFilename)}` : ''}${cropped ? ' • cropped (original kept)' : ''} • click the image to open it full size</figcaption>`;
}

/* ---- Sidebar: text labels next to the icons while the rail is expanded ---- */
const RAIL_LABELS = {
  'rail-collapse-btn': 'Collapse',
  'nav-carousel': 'Home',
  'nav-search': 'Search Everything',
  'nav-archive': 'All Photos',
  'nav-docs': 'Documents',
  'nav-upload': 'Upload',
  'nav-manage': 'Manage',
  'nav-taxonomy': 'Tags & People',
  'nav-ai': 'AI Gateway',
  'nav-users': 'Users',
  'nav-schema': 'Form Fields',
  'nav-enhance': 'Photo Enhance',
  'nav-settings': 'Settings',
  'rail-djadmin-btn': 'Django Admin',
  'rail-login-btn': 'Sign In',
  'rail-logout-btn': 'Sign Out',
};
function addRailLabels() {
  const rail = document.querySelector('aside.kiosk-rail');
  if (!rail || rail.classList.contains('with-labels')) return;
  rail.querySelectorAll('.rail-btn, .rail-crest').forEach((btn) => {
    if (btn.querySelector('.rail-label')) return;
    const text = btn.classList.contains('rail-crest') ? 'MCTE Archive' : (RAIL_LABELS[btn.id] || btn.getAttribute('title') || '');
    if (!text) return;
    const span = document.createElement('span');
    span.className = 'rail-label';
    span.textContent = text;
    btn.appendChild(span);
  });
  rail.classList.add('with-labels');
}
addRailLabels();
