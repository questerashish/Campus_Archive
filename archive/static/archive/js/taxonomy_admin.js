/* renderTaxonomyLists() and createCategory() live in curation.js (category tree + tag table). */

async function deleteCategory(catId) {
  const res = await fetch(`/api/v1/categories/${encodeURIComponent(catId)}`, {
    method: 'DELETE',
    headers: authHeaders(),
  });
  const data = await res.json();
  if (res.ok) applyBootstrap(data.bootstrap);
}

/* ---- Add one or many tags; say clearly which ones already exist ---- */
function normTagKey(s) {
  return String(s || '').toLowerCase().replace(/[^a-z0-9]+/g, '');
}

function tagLinesFromBox() {
  return (document.getElementById('tag-label')?.value || '')
    .split(/\r?\n/)
    .map((l) => l.replace(/\s+/g, ' ').trim())
    .filter(Boolean);
}

function tagGroupLabel(key) {
  const g = (STATE.tagGroups || []).find((x) => x.key === key);
  return g ? g.label : key;
}

// Same rules as the server: same name ignoring case/spaces/punctuation, or a synonym.
function findExistingTagLocal(groupKey, label) {
  const key = normTagKey(label);
  if (!key) return null;
  const tags = STATE.tags || [];
  const inGroup = tags.filter((t) => (t.groupKey || t.namespace || 'subject') === groupKey);
  const hit = inGroup.find((t) => normTagKey(t.canonicalLabel) === key)
    || inGroup.find((t) => (t.synonyms || []).some((syn) => normTagKey(syn) === key));
  const elsewhere = tags.filter((t) => (t.groupKey || t.namespace || 'subject') !== groupKey
    && (normTagKey(t.canonicalLabel) === key || (t.synonyms || []).some((syn) => normTagKey(syn) === key)));
  return { hit, elsewhere };
}

function checkTagLabelsLive() {
  const hint = document.getElementById('tag-exists-hint');
  if (!hint) return;
  const groupKey = document.getElementById('tag-group')?.value || 'subject';
  const notes = [];
  tagLinesFromBox().forEach((label) => {
    const r = findExistingTagLocal(groupKey, label);
    if (!r) return;
    if (r.hit) {
      const how = normTagKey(r.hit.canonicalLabel) === normTagKey(label) ? '' : ' (as a synonym)';
      notes.push(`<li class="exists">“${escapeHtml(label)}” already exists in ${escapeHtml(tagGroupLabel(groupKey))} as <strong>${escapeHtml(r.hit.canonicalLabel)}</strong>${how} — it will be skipped.</li>`);
    } else if (r.elsewhere.length) {
      notes.push(`<li class="elsewhere">“${escapeHtml(label)}” exists in another group: ${r.elsewhere.map((t) => escapeHtml(tagGroupLabel(t.groupKey || t.namespace))).join(', ')} — it will still be added to ${escapeHtml(tagGroupLabel(groupKey))}.</li>`);
    }
  });
  hint.innerHTML = notes.length ? `<ul>${notes.join('')}</ul>` : '';
}

async function createTag(e) {
  e.preventDefault();
  const fb = document.getElementById('tag-feedback');
  const labels = tagLinesFromBox();
  const groupKey = document.getElementById('tag-group').value || 'subject';
  if (!labels.length) { fb.innerHTML = '<span class="bad">Type at least one tag.</span>'; return; }
  fb.textContent = 'Adding…';
  const res = await fetch('/api/v1/tags/bulk', {
    method: 'POST',
    headers: authHeaders(),
    body: JSON.stringify({
      groupKey,
      labels,
      appliesToRole: document.getElementById('tag-applies-role').value,
    }),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    fb.innerHTML = `<span class="bad">${escapeHtml(data.message || data.error || `Failed (${res.status})`)}</span>`;
    return;
  }
  // Synonyms typed in the form apply when exactly one new tag was created.
  const syn = document.getElementById('tag-synonyms').value.trim();
  if (syn && data.created.length === 1) {
    await fetch(`/api/v1/tags/${encodeURIComponent(data.created[0].id)}`, {
      method: 'PATCH', headers: authHeaders(), body: JSON.stringify({ synonyms: syn }),
    }).catch(() => {});
  }
  const grp = escapeHtml(data.groupLabel || tagGroupLabel(groupKey));
  const parts = [];
  if (data.created.length) {
    parts.push(`<div class="ok">✔ Added ${data.created.length} to ${grp}: ${data.created.map((t) => `<span class="tag-chip tag-chip-sm">${escapeHtml(t.canonicalLabel)}</span>`).join(' ')}</div>`);
  }
  if (data.existing.length) {
    parts.push(`<div class="exists">⚠ Already in ${grp} — not added again (${data.existing.length}): ${data.existing.map((x) => `<span class="tag-chip tag-chip-sm" title="matched by ${escapeHtml(x.matchedBy)}">${escapeHtml(x.label)}${normTagKey(x.label) !== normTagKey(x.tag.canonicalLabel) || x.label !== x.tag.canonicalLabel ? ` → ${escapeHtml(x.tag.canonicalLabel)}` : ''}</span>`).join(' ')}</div>`);
  }
  if ((data.duplicatesInInput || []).length) {
    parts.push(`<div class="exists">Typed twice (counted once): ${data.duplicatesInInput.map(escapeHtml).join(', ')}</div>`);
  }
  fb.innerHTML = parts.join('');
  document.getElementById('tag-label').value = '';
  document.getElementById('tag-synonyms').value = '';
  document.getElementById('tag-exists-hint').innerHTML = '';
  if (data.bootstrap) applyBootstrap(data.bootstrap);
  else if (typeof refreshBootstrap === 'function') await refreshBootstrap();
}

// Values already used on photos/documents for this group that are not tags yet → into the box for review.
function importTagCandidates() {
  const groupKey = document.getElementById('tag-group')?.value || 'subject';
  const photos = (STATE.allPhotos || STATE.photos || []).filter((p) => p.status !== 'trash');
  const docs = (STATE.allDocuments || STATE.documents || []).filter((d) => d.status !== 'trash');
  let values = [];
  if (groupKey === 'course') {
    values = photos.map((p) => p.courseDesignation || p.courseName).concat(docs.map((d) => d.courseName));
  } else if (groupKey === 'wing') {
    values = photos.map((p) => p.wing).concat(docs.map((d) => d.wing));
  } else if (groupKey === 'faculty') {
    values = photos.flatMap((p) => getPhotoRollEntries(p).map((e) => e.faculty));
  } else if (groupKey === 'appointment') {
    values = photos.flatMap((p) => getPhotoRollEntries(p).map((e) => e.appointment));
  } else if (groupKey === 'person_role') {
    values = photos.flatMap((p) => getPhotoRollEntries(p).map((e) => e.role));
  } else {
    values = photos.flatMap((p) => p.tags || []).concat(docs.flatMap((d) => d.tags || []));
  }
  const seen = new Set();
  const fresh = [];
  values.map((v) => String(v || '').replace(/\s+/g, ' ').trim()).filter(Boolean).forEach((v) => {
    const k = normTagKey(v);
    if (!k || seen.has(k)) return;
    seen.add(k);
    const r = findExistingTagLocal(groupKey, v);
    if (!r || !r.hit) fresh.push(v);
  });
  fresh.sort((a, b) => a.localeCompare(b, undefined, { numeric: true }));
  const fb = document.getElementById('tag-feedback');
  const box = document.getElementById('tag-label');
  if (!fresh.length) {
    fb.innerHTML = `<div class="ok">Every ${escapeHtml(tagGroupLabel(groupKey))} value used in the archive is already a tag.</div>`;
    return;
  }
  box.value = fresh.join('\n');
  checkTagLabelsLive();
  fb.innerHTML = `<div>Found ${fresh.length} ${escapeHtml(tagGroupLabel(groupKey))} value(s) used in the archive that are not tags yet. Remove any you don't want, then click <strong>Add Tags</strong>.</div>`;
  box.focus();
}

async function deleteTag(tagId) {
  const res = await fetch(`/api/v1/tags/${encodeURIComponent(tagId)}`, {
    method: 'DELETE',
    headers: authHeaders(),
  });
  const data = await res.json();
  if (res.ok) applyBootstrap(data.bootstrap);
}

function renderSchemaPanel() {
  const tgList = document.getElementById('schema-tag-groups-list');
  if (tgList) {
    tgList.innerHTML = (STATE.tagGroups || [])
      .map(
        (g) => `
        <div class="meta-box" style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;">
          <div>
            <div class="font-mono" style="font-size:11px;color:var(--secondary);">${escapeHtml(g.key)} • ${escapeHtml(g.scope)} • ${escapeHtml(g.inputMode)}</div>
            <div style="font-weight:600;font-size:14px;">${escapeHtml(g.label)}</div>
            ${showWhenEditorHtml('group', g.id, g.contentTypes)}
          </div>
          <button type="button" class="btn-danger" onclick="deleteTagGroup('${escapeHtml(g.id)}')">Delete</button>
        </div>`
      )
      .join('');
  }

  const fcList = document.getElementById('schema-fields-list');
  if (fcList) {
    fcList.innerHTML = (STATE.fieldConfigs || [])
      .map(
        (f) => `
        <div class="meta-box" style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;">
          <div>
            <div class="font-mono" style="font-size:11px;color:var(--secondary);">
              ${escapeHtml(f.scope)} • ${escapeHtml(f.fieldKey)} • ${escapeHtml(f.fieldType)}
              ${f.tagGroupKey ? ` • group:${escapeHtml(f.tagGroupKey)}` : ''}
            </div>
            <div style="font-weight:600;font-size:14px;">${escapeHtml(f.label)} ${f.isCore ? '<span class="tag-chip" style="font-size:10px;">Core</span>' : ''}</div>
            ${f.scope === 'photo' ? showWhenEditorHtml('field', f.id, f.appliesToTypes) : ''}
          </div>
          <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
            <label style="font-size:12px;display:flex;align-items:center;gap:4px;">
              <input type="checkbox" ${f.visible ? 'checked' : ''} onchange="toggleFieldConfigProp('${escapeHtml(f.id)}', 'visible', this.checked)" />
              Visible
            </label>
            <label style="font-size:12px;display:flex;align-items:center;gap:4px;">
              <input type="checkbox" ${f.required ? 'checked' : ''} onchange="toggleFieldConfigProp('${escapeHtml(f.id)}', 'required', this.checked)" />
              Required
            </label>
            ${
              f.isCore
                ? ''
                : `<button type="button" class="btn-danger" style="padding:4px 10px;font-size:12px;" onclick="deleteFieldConfig('${escapeHtml(f.id)}')">Delete</button>`
            }
          </div>
        </div>`
      )
      .join('');
  }
}

async function createTagGroup(e) {
  e.preventDefault();
  const fb = document.getElementById('tg-feedback');
  const res = await fetch('/api/v1/tag-groups', {
    method: 'POST',
    headers: authHeaders(),
    body: JSON.stringify({
      label: document.getElementById('tg-label').value.trim(),
      key: document.getElementById('tg-key').value.trim(),
      scope: document.getElementById('tg-scope').value,
      inputMode: document.getElementById('tg-mode').value,
      allowInlineAdd: true,
      contentTypes: readShowWhen('tg'),
    }),
  });
  const data = await res.json();
  if (res.ok) {
    fb.style.color = 'var(--success)';
    fb.textContent = `Added tag group "${data.tagGroup.label}"`;
    document.getElementById('tg-label').value = '';
    document.getElementById('tg-key').value = '';
    resetShowWhen('tg');
    applyBootstrap(data.bootstrap);
  } else {
    fb.style.color = 'var(--danger)';
    fb.textContent = data.message || data.error;
  }
}

async function deleteTagGroup(groupId) {
  const res = await fetch(`/api/v1/tag-groups/${encodeURIComponent(groupId)}`, {
    method: 'DELETE',
    headers: authHeaders(),
  });
  const data = await res.json();
  if (res.ok) applyBootstrap(data.bootstrap);
}

async function createFieldConfig(e) {
  e.preventDefault();
  const fb = document.getElementById('fc-feedback');
  const res = await fetch('/api/v1/field-configs', {
    method: 'POST',
    headers: authHeaders(),
    body: JSON.stringify({
      label: document.getElementById('fc-label').value.trim(),
      fieldKey: document.getElementById('fc-key').value.trim(),
      scope: document.getElementById('fc-scope').value,
      fieldType: document.getElementById('fc-type').value,
      tagGroupKey: document.getElementById('fc-group').value,
      placeholder: document.getElementById('fc-placeholder').value.trim(),
      required: document.getElementById('fc-required').checked,
      visible: document.getElementById('fc-visible').checked,
      showInPublicFilter: document.getElementById('fc-filter').checked,
      appliesToTypes: readShowWhen('fc'),
    }),
  });
  const data = await res.json();
  if (res.ok) {
    fb.style.color = 'var(--success)';
    fb.textContent = `Added field "${data.fieldConfig.label}"`;
    document.getElementById('fc-label').value = '';
    document.getElementById('fc-key').value = '';
    document.getElementById('fc-placeholder').value = '';
    resetShowWhen('fc');
    applyBootstrap(data.bootstrap);
  } else {
    fb.style.color = 'var(--danger)';
    fb.textContent = data.message || data.error;
  }
}

async function toggleFieldConfigProp(fieldId, prop, val) {
  const res = await fetch(`/api/v1/field-configs/${encodeURIComponent(fieldId)}`, {
    method: 'PATCH',
    headers: authHeaders(),
    body: JSON.stringify({ [prop]: Boolean(val) }),
  });
  const data = await res.json();
  if (res.ok) applyBootstrap(data.bootstrap);
}

async function deleteFieldConfig(fieldId) {
  const res = await fetch(`/api/v1/field-configs/${encodeURIComponent(fieldId)}`, {
    method: 'DELETE',
    headers: authHeaders(),
  });
  const data = await res.json();
  if (res.ok) applyBootstrap(data.bootstrap);
}

function renderUsersList() {
  const container = document.getElementById('users-list');
  if (!container) return;
  const users = STATE.users || [];
  container.innerHTML = users
    .map((u) => {
      const isAdmin = u.role === 'admin';
      return `
        <div class="meta-box" style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;">
          <div>
            <div class="font-mono" style="font-size:11px;color:var(--secondary);">
              ${escapeHtml(String(u.roleLabel || '').toUpperCase())} • @${escapeHtml(u.username)} • ${u.active ? 'ACTIVE' : 'DEACTIVATED'}
            </div>
            <div style="font-weight:600;font-size:15px;">${escapeHtml(u.displayName)}</div>
            <div style="font-size:12px;color:var(--text-muted);">Department: ${escapeHtml(u.department)}</div>
          </div>
          ${
            isAdmin
              ? '<span class="tag-chip">Primary Admin</span>'
              : `<div style="display:flex;gap:8px;">
                  <button type="button" class="btn-outline" onclick="toggleManagerActive('${escapeJsAttr(u.username)}', ${!u.active})">
                    ${u.active ? 'Deactivate' : 'Activate'}
                  </button>
                  <button type="button" class="btn-danger" onclick="deleteArchiveManager('${escapeJsAttr(u.username)}')">
                    Delete
                  </button>
                </div>`
          }
        </div>
      `;
    })
    .join('');
}

async function createArchiveManager(e) {
  e.preventDefault();
  const fb = document.getElementById('mgr-feedback');
  const payload = {
    username: document.getElementById('mgr-username').value.trim(),
    displayName: document.getElementById('mgr-display').value.trim(),
    department: document.getElementById('mgr-dept').value,
    password: document.getElementById('mgr-password').value,
  };
  const res = await fetch('/api/v1/users', {
    method: 'POST',
    headers: authHeaders(),
    body: JSON.stringify(payload),
  });
  const data = await res.json();
  if (res.ok) {
    fb.style.color = 'var(--success)';
    fb.textContent = `Created Archive Manager @${data.user.username}`;
    document.getElementById('mgr-username').value = '';
    document.getElementById('mgr-display').value = '';
    document.getElementById('mgr-password').value = '';
    STATE.users = data.users;
    renderUsersList();
  } else {
    fb.style.color = 'var(--danger)';
    fb.textContent = data.message || data.error;
  }
}

async function toggleManagerActive(username, active) {
  const res = await fetch(`/api/v1/users/${encodeURIComponent(username)}`, {
    method: 'PATCH',
    headers: authHeaders(),
    body: JSON.stringify({ active }),
  });
  const data = await res.json();
  if (res.ok) {
    STATE.users = data.users;
    renderUsersList();
  }
}

async function deleteArchiveManager(username) {
  const res = await fetch(`/api/v1/users/${encodeURIComponent(username)}`, {
    method: 'DELETE',
    headers: authHeaders(),
  });
  const data = await res.json();
  if (res.ok) {
    STATE.users = data.users;
    renderUsersList();
  }
}



/* ---------------- "Show When" (content-type) rules ---------------- */

const CONTENT_TYPE_LABELS = { course_photo: 'Course Photo', event_photo: 'Event Photo', document: 'Document' };

function showWhenEditorHtml(kind, id, types) {
  const list = Array.isArray(types) ? types : ['*'];
  const isAll = !list.length || list.includes('*');
  const box = (val, label) => `
    <label class="show-when-chip">
      <input type="checkbox" ${(val === '*' ? isAll : !isAll && list.includes(val)) ? 'checked' : ''}
        onchange="updateShowWhen('${kind}', '${escapeJsAttr(id)}', '${val}', this.checked)" />
      ${escapeHtml(label)}
    </label>`;
  return `<div class="show-when-inline" aria-label="Show when">
    <span class="font-mono" style="font-size:10px;color:var(--text-muted);">Show when:</span>
    ${box('*', 'All')}${Object.entries(CONTENT_TYPE_LABELS).map(([v, l]) => box(v, l)).join('')}
  </div>`;
}

async function updateShowWhen(kind, id, val, checked) {
  const list = kind === 'group' ? (STATE.tagGroups || []) : (STATE.fieldConfigs || []);
  const item = list.find((x) => x.id === id);
  if (!item) return;
  const cur = (kind === 'group' ? item.contentTypes : item.appliesToTypes) || ['*'];
  let next = cur.includes('*') ? [] : [...cur];
  if (val === '*') {
    next = checked ? ['*'] : [];
  } else if (checked) {
    next = [...new Set([...next, val])];
  } else {
    next = next.filter((x) => x !== val);
  }
  if (!next.length) next = ['*'];
  const url = kind === 'group' ? `/api/v1/tag-groups/${encodeURIComponent(id)}` : `/api/v1/field-configs/${encodeURIComponent(id)}`;
  const body = kind === 'group' ? { contentTypes: next } : { appliesToTypes: next };
  const res = await fetch(url, { method: 'PATCH', headers: authHeaders(), body: JSON.stringify(body) });
  const data = await res.json().catch(() => ({}));
  if (res.ok && data.bootstrap) applyBootstrap(data.bootstrap);
  else window.alert(data.message || data.error || 'Could not update rule.');
}

function syncShowWhenAll(prefix, allChecked) {
  const allBox = document.getElementById(`${prefix}-ct-all`);
  const boxes = [...document.querySelectorAll(`[data-ct-for="${prefix}"]`)];
  if (allChecked === true) {
    boxes.forEach((b) => { b.checked = false; });
  } else if (allBox) {
    allBox.checked = !boxes.some((b) => b.checked);
  }
}

function readShowWhen(prefix) {
  const picked = [...document.querySelectorAll(`[data-ct-for="${prefix}"]`)].filter((b) => b.checked).map((b) => b.value);
  return picked.length ? picked : ['*'];
}

function resetShowWhen(prefix) {
  document.querySelectorAll(`[data-ct-for="${prefix}"]`).forEach((b) => { b.checked = false; });
  const allBox = document.getElementById(`${prefix}-ct-all`);
  if (allBox) allBox.checked = true;
}
