/* =====================================================================
   Named-roll TABLE editor (Edit dialog of a course photograph).
   One line per person, grouped under Row 1 • Sitting / Row 2 • Standing 1 /
   Row 3 • Standing 2. Changed lines are highlighted and "Save names"
   (or Ctrl+S, or the ✓ on a line) saves the names straight away without
   closing the dialog. "Cards" switches back to the older card editor.
   ===================================================================== */

const ROLL_VIEW_KEY = 'mcte_roll_view';
let ROLL_VIEW_MODE = localStorage.getItem(ROLL_VIEW_KEY) === 'cards' ? 'cards' : 'table';
let ROLL_SAVED = null;        // last saved roll (clean form) for the photo being edited
let ROLL_SAVED_FOR = '';      // photo id ROLL_SAVED belongs to
let ROLL_SAVING = false;
let ROLL_LAST_SAVED_AT = null;

function rollCleanCell(c, defaultRole = 'Student') {
  const tags = Array.isArray(c.personTags)
    ? c.personTags.map((t) => String(t).trim()).filter(Boolean)
    : String(c.personTags || '').split(',').map((t) => t.trim()).filter(Boolean);
  const custom = {};
  Object.keys(c.custom || {}).sort().forEach((k) => {
    const v = String(c.custom[k] || '').trim();
    if (v) custom[k] = v;
  });
  return JSON.stringify({
    name: String(c.name || '').trim(),
    role: String(c.role || defaultRole).trim() || defaultRole,
    appointment: String(c.appointment || '').trim(),
    faculty: String(c.faculty || '').trim(),
    personTags: tags,
    custom,
  });
}

function rollSnapshot() {
  const out = {};
  ROLL_ROWS_META.forEach((m) => {
    out[m.key] = (ROLL_EDITORS.edit[m.key] || []).map((c) => rollCleanCell(c, m.defaultRole));
  });
  return out;
}

// Called whenever the dialog loads a photograph: remember what is saved.
function rollTableReset(photoId) {
  ROLL_SAVED_FOR = photoId || '';
  ROLL_SAVED = rollSnapshot();
  ROLL_LAST_SAVED_AT = null;
}

// A line counts as changed when the saved row has no identical person (moves within a row are counted once).
function rollCellChanged(rowKey, idx) {
  if (!ROLL_SAVED) return false;
  const cur = ROLL_EDITORS.edit[rowKey] && ROLL_EDITORS.edit[rowKey][idx];
  if (!cur) return false;
  const meta = ROLL_ROWS_META.find((m) => m.key === rowKey) || { defaultRole: 'Student' };
  return !(ROLL_SAVED[rowKey] || []).includes(rollCleanCell(cur, meta.defaultRole));
}

function rollChangeCount() {
  if (!ROLL_SAVED) return 0;
  const now = rollSnapshot();
  let n = 0;
  ROLL_ROWS_META.forEach((m) => {
    const a = ROLL_SAVED[m.key] || [];
    const b = now[m.key] || [];
    const left = [...a];
    let added = 0;
    b.forEach((x) => {
      const i = left.indexOf(x);
      if (i >= 0) left.splice(i, 1); else added += 1;
    });
    const diff = Math.max(added, left.length);
    n += diff || (a.join('\n') !== b.join('\n') ? 1 : 0); // same people, new order → 1 change
  });
  return n;
}

function rollTableDirty() {
  return ROLL_VIEW_MODE === 'table'
    && document.getElementById('edit-photo-modal')?.classList.contains('open')
    && document.getElementById('edit-named-roll-panel')?.style.display !== 'none'
    && rollChangeCount() > 0;
}

function setRollViewMode(mode) {
  ROLL_VIEW_MODE = mode === 'cards' ? 'cards' : 'table';
  localStorage.setItem(ROLL_VIEW_KEY, ROLL_VIEW_MODE);
  renderRollEditor('edit');
}

function rollViewToggleHtml() {
  return `
    <div class="roll-view-toggle" role="group" aria-label="Name editor layout">
      <button type="button" class="${ROLL_VIEW_MODE === 'table' ? 'active' : ''}" onclick="setRollViewMode('table')">
        <span class="material-symbols-outlined">table_rows</span>Table</button>
      <button type="button" class="${ROLL_VIEW_MODE === 'cards' ? 'active' : ''}" onclick="setRollViewMode('cards')">
        <span class="material-symbols-outlined">view_module</span>Cards</button>
    </div>`;
}

function renderRollTable(prefix) {
  const container = document.getElementById('edit-named-roll-container');
  if (!container) return;
  const editingId = document.getElementById('edit-photo-id')?.value || '';
  if (!ROLL_SAVED || ROLL_SAVED_FOR !== editingId) rollTableReset(editingId);

  const showRole = isFieldVisible('person_cell', 'person_role', true);
  const showAppt = isFieldVisible('person_cell', 'appointment', true);
  const showFac = isFieldVisible('person_cell', 'faculty', true);
  const showPTags = isFieldVisible('person_cell', 'person_tags', true);
  const extra = (STATE.fieldConfigs || []).filter((f) => f.scope === 'person_cell' && !f.isCore && f.visible);
  const colCount = 5 + (showRole ? 1 : 0) + (showAppt ? 1 : 0) + (showFac ? 1 : 0) + (showPTags ? 1 : 0) + extra.length;
  const total = ROLL_ROWS_META.reduce((n, m) => n + (ROLL_EDITORS[prefix][m.key] || []).filter((c) => String(c.name || '').trim()).length, 0);

  const head = `
    <tr>
      <th class="rt-pos" scope="col">#</th>
      <th scope="col">Name</th>
      <th scope="col" class="rt-row">Row</th>
      ${showRole ? '<th scope="col">Role</th>' : ''}
      ${showAppt ? '<th scope="col">Appointment</th>' : ''}
      ${showFac ? '<th scope="col">Faculty</th>' : ''}
      ${showPTags ? '<th scope="col">Other tags</th>' : ''}
      ${extra.map((cf) => `<th scope="col">${escapeHtml(cf.label)}</th>`).join('')}
      <th scope="col" class="rt-order">Order</th>
      <th scope="col" class="rt-act"><span class="visually-hidden">Actions</span></th>
    </tr>`;

  const bodies = ROLL_ROWS_META.map((meta, ri) => {
    const list = ROLL_EDITORS[prefix][meta.key] || [];
    const named = list.filter((c) => String(c.name || '').trim()).length;
    const rowFac = buildGroupOptionsHtml('faculty', '', { includeBlank: true, blankLabel: 'Set faculty for row…', allowOther: true });
    const rowAppt = buildGroupOptionsHtml('appointment', '', { includeBlank: true, blankLabel: 'Set appointment for row…', allowOther: true });
    const lines = list.map((cell, idx) => {
      const role = cell.role || meta.defaultRole;
      const changed = rollCellChanged(meta.key, idx);
      const rowOpts = ROLL_ROWS_META.map((m) => `<option value="${m.key}" ${m.key === meta.key ? 'selected' : ''}>${escapeHtml(m.colLabel.replace(/^Column \d • /, ''))}</option>`).join('');
      const tagsVal = Array.isArray(cell.personTags) ? cell.personTags.join(', ') : (cell.personTags || '');
      const at = `'${prefix}', '${meta.key}', ${idx}`;
      const isFirst = ri === 0 && idx === 0;
      const isLast = ri === ROLL_ROWS_META.length - 1 && idx === list.length - 1;
      return `
        <tr class="rt-line ${changed ? 'is-changed' : ''} ${String(cell.name || '').trim() ? '' : 'is-blank'}" data-roll-row="${meta.key}" data-roll-idx="${idx}">
          <td class="rt-pos font-mono">${idx + 1}</td>
          <td class="rt-name"><input type="text" class="rt-input" value="${escapeHtml(cell.name)}" placeholder="Type a name"
              aria-label="Name, ${escapeHtml(meta.rowLabel)}, position ${idx + 1}"
              oninput="updateRollCellName(${at}, this.value); rollTableTouched(this)"
              onkeydown="rollTableKey(event, '${meta.key}', ${idx})" /></td>
          <td class="rt-row"><select class="rt-select" aria-label="Row for ${escapeHtml(cell.name || 'this person')}"
              onchange="rollTableMoveTo('${meta.key}', ${idx}, this.value)">${rowOpts}</select></td>
          ${showRole ? `<td><select class="rt-select role-tag-select ${role.toLowerCase() === 'staff' ? 'is-staff' : 'is-student'}" aria-label="Role"
              onchange="updateRollCellSelect(${at}, 'role', 'person_role', this.value)">${buildGroupOptionsHtml('person_role', role, { allowOther: true })}</select></td>` : ''}
          ${showAppt ? `<td><select class="rt-select" aria-label="Appointment"
              onchange="updateRollCellSelect(${at}, 'appointment', 'appointment', this.value, '${escapeJsAttr(role)}'); rollTableTouched(this)">${buildGroupOptionsHtml('appointment', cell.appointment || '', { filterRole: role, includeBlank: true, blankLabel: '—', allowOther: true })}</select></td>` : ''}
          ${showFac ? `<td><select class="rt-select" aria-label="Faculty"
              onchange="updateRollCellSelect(${at}, 'faculty', 'faculty', this.value); rollTableTouched(this)">${buildGroupOptionsHtml('faculty', cell.faculty || '', { includeBlank: true, blankLabel: '—', allowOther: true })}</select></td>` : ''}
          ${showPTags ? `<td><input type="text" class="rt-input" value="${escapeHtml(tagsVal)}" placeholder="comma separated" aria-label="Other tags"
              oninput="updateRollCellProp(${at}, 'personTags', this.value); rollTableTouched(this)" /></td>` : ''}
          ${extra.map((cf) => {
            const cv = (cell.custom && cell.custom[cf.fieldKey]) || '';
            if (cf.fieldType === 'dropdown_with_other' && cf.tagGroupKey) {
              return `<td><select class="rt-select" aria-label="${escapeHtml(cf.label)}"
                onchange="updateRollCellCustomSelect(${at}, '${escapeJsAttr(cf.fieldKey)}', '${escapeJsAttr(cf.tagGroupKey)}', this.value); rollTableTouched(this)">${buildGroupOptionsHtml(cf.tagGroupKey, cv, { includeBlank: true, blankLabel: '—', allowOther: true })}</select></td>`;
            }
            return `<td><input type="${cf.fieldType === 'number' ? 'number' : 'text'}" class="rt-input" value="${escapeHtml(cv)}" aria-label="${escapeHtml(cf.label)}"
              oninput="updateRollCellCustomProp(${at}, '${escapeJsAttr(cf.fieldKey)}', this.value); rollTableTouched(this)" /></td>`;
          }).join('')}
          <td class="rt-order">
            <button type="button" class="rt-icon" title="Move up" aria-label="Move up" ${isFirst ? 'disabled' : ''} onclick="rollTableStep('${meta.key}', ${idx}, -1)"><span class="material-symbols-outlined">arrow_upward</span></button>
            <button type="button" class="rt-icon" title="Move down" aria-label="Move down" ${isLast ? 'disabled' : ''} onclick="rollTableStep('${meta.key}', ${idx}, 1)"><span class="material-symbols-outlined">arrow_downward</span></button>
          </td>
          <td class="rt-act">
            <button type="button" class="rt-icon rt-save-line" title="Save names now" aria-label="Save names now" onclick="saveRollNamesNow()"><span class="material-symbols-outlined">check</span></button>
            <button type="button" class="rt-icon rt-del" title="Remove this person" aria-label="Remove ${escapeHtml(cell.name || 'this person')}" onclick="rollTableRemove('${meta.key}', ${idx})"><span class="material-symbols-outlined">close</span></button>
          </td>
        </tr>`;
    }).join('');

    return `
      <tbody data-roll-group="${meta.key}">
        <tr class="rt-group">
          <th colspan="${colCount}" scope="rowgroup">
            <div class="rt-group-bar">
              <span class="rt-group-title">${escapeHtml(meta.rowLabel)} <span class="rt-count">${named} named</span></span>
              <span class="rt-group-tools">
                <button type="button" class="rt-chip" onclick="applyRoleToRow('${prefix}', '${meta.key}', 'Staff')">All Staff</button>
                <button type="button" class="rt-chip" onclick="applyRoleToRow('${prefix}', '${meta.key}', 'Student')">All Student</button>
                ${showFac ? `<select class="rt-select rt-chip-select" aria-label="Faculty for the whole row" onchange="applySelectToRow('${prefix}', '${meta.key}', 'faculty', 'faculty', this.value)">${rowFac}</select>` : ''}
                ${showAppt ? `<select class="rt-select rt-chip-select" aria-label="Appointment for the whole row" onchange="applySelectToRow('${prefix}', '${meta.key}', 'appointment', 'appointment', this.value)">${rowAppt}</select>` : ''}
                <button type="button" class="rt-chip rt-add" onclick="rollTableAdd('${meta.key}')"><span class="material-symbols-outlined">person_add</span>Add person</button>
              </span>
            </div>
          </th>
        </tr>
        ${lines || `<tr class="rt-empty"><td colspan="${colCount}">Nobody in this row yet — <button type="button" class="rt-link" onclick="rollTableAdd('${meta.key}')">add a person</button>.</td></tr>`}
      </tbody>`;
  }).join('');

  const p = typeof findPhotoById === 'function' ? findPhotoById(editingId) : null;
  const photo = p && p.mediaType !== 'video' ? safeImageUrl(p.imageUrl) : '';
  container.className = 'roll-layout-table';
  container.innerHTML = `
    ${rollViewToggleHtml()}
    <div class="rt-wrap ${photo ? 'has-photo' : ''}">
      ${photo ? `<figure class="rt-photo"><a href="${escapeHtml(photo)}" target="_blank" rel="noopener" title="Open full size"><img src="${escapeHtml(photo)}" alt="Course photograph" /></a>
        <figcaption class="font-mono">Keep the photo in view while typing • click to enlarge</figcaption></figure>` : ''}
      <div class="rt-scroll">
        <table class="roll-table">
          <thead>${head}</thead>
          ${bodies}
        </table>
      </div>
    </div>
    <div class="rt-savebar" id="rt-savebar">
      <span class="rt-total font-mono">${total} named</span>
      <span id="rt-save-state" class="rt-save-state" aria-live="polite"></span>
      <span class="rt-keys font-mono">Enter → next name • Ctrl+S → save</span>
      <button type="button" id="rt-save-btn" class="btn-primary" onclick="saveRollNamesNow()">
        <span class="material-symbols-outlined" style="font-size:18px;">save</span><span>Save names</span></button>
    </div>`;
  document.getElementById('edit-photo-modal')?.classList.add('has-roll-table');
  updateRollSaveState();
}

function updateRollSaveState() {
  const el = document.getElementById('rt-save-state');
  const btn = document.getElementById('rt-save-btn');
  const bar = document.getElementById('rt-savebar');
  if (!el || !btn) return;
  const n = rollChangeCount();
  if (ROLL_SAVING) {
    el.textContent = 'Saving…';
  } else if (n) {
    el.textContent = `${n} unsaved change${n === 1 ? '' : 's'}`;
  } else if (ROLL_LAST_SAVED_AT) {
    el.textContent = `✓ Saved at ${ROLL_LAST_SAVED_AT.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}`;
  } else {
    el.textContent = 'All names saved';
  }
  btn.disabled = ROLL_SAVING || n === 0;
  if (bar) bar.classList.toggle('is-dirty', n > 0);
}

// Highlight a line as soon as it is edited (without re-rendering, so focus stays put).
function rollTableTouched(el) {
  const tr = el && el.closest('tr.rt-line');
  if (tr) {
    tr.classList.toggle('is-changed', rollCellChanged(tr.dataset.rollRow, Number(tr.dataset.rollIdx)));
    const name = tr.querySelector('.rt-name input');
    tr.classList.toggle('is-blank', !(name && name.value.trim()));
  }
  updateRollSaveState();
}

function rollFocusName(rowKey, idx) {
  const input = document.querySelector(`#edit-named-roll-container tr.rt-line[data-roll-row="${rowKey}"][data-roll-idx="${idx}"] .rt-name input`);
  if (input) { input.focus(); input.select(); }
  return Boolean(input);
}

function rollTableAdd(rowKey, atIdx = null) {
  const meta = ROLL_ROWS_META.find((m) => m.key === rowKey);
  const list = ROLL_EDITORS.edit[rowKey];
  const pos = atIdx == null ? list.length : atIdx;
  list.splice(pos, 0, emptyRollCell(meta ? meta.defaultRole : 'Student'));
  renderRollEditor('edit');
  rollFocusName(rowKey, pos);
}

function rollTableRemove(rowKey, idx) {
  const cell = ROLL_EDITORS.edit[rowKey][idx];
  if (cell && String(cell.name || '').trim() && !window.confirm(`Remove "${cell.name.trim()}" from this photograph?`)) return;
  ROLL_EDITORS.edit[rowKey].splice(idx, 1);
  renderRollEditor('edit');
}

function rollTableMoveTo(rowKey, idx, toRow) {
  if (toRow === rowKey) return;
  const wasDirty = EDIT_PHOTO_DIRTY;
  moveRollCell('edit', rowKey, idx, toRow, ROLL_EDITORS.edit[toRow].length);
  EDIT_PHOTO_DIRTY = wasDirty; // the table tracks name changes itself
  rollFocusName(toRow, ROLL_EDITORS.edit[toRow].length - 1);
}

// Up/down within a row; past the first/last person it crosses into the neighbouring row.
function rollTableStep(rowKey, idx, delta) {
  const keys = ROLL_ROWS_META.map((m) => m.key);
  const list = ROLL_EDITORS.edit[rowKey];
  let toRow = rowKey;
  let toIdx = idx + delta;
  if (toIdx < 0) {
    const prev = keys[keys.indexOf(rowKey) - 1];
    if (!prev) return;
    toRow = prev;
    toIdx = ROLL_EDITORS.edit[prev].length;
  } else if (toIdx >= list.length) {
    const next = keys[keys.indexOf(rowKey) + 1];
    if (!next) return;
    toRow = next;
    toIdx = 0;
  }
  const wasDirty = EDIT_PHOTO_DIRTY;
  moveRollCell('edit', rowKey, idx, toRow, toIdx);
  EDIT_PHOTO_DIRTY = wasDirty;
  const btn = document.querySelector(`#edit-named-roll-container tr.rt-line[data-roll-row="${toRow}"][data-roll-idx="${toIdx}"] .rt-order button:${delta < 0 ? 'first-child' : 'last-child'}`);
  if (btn && !btn.disabled) btn.focus();
}

// Spreadsheet-style keys in the Name column.
function rollTableKey(e, rowKey, idx) {
  if (e.key === 'Enter') {
    e.preventDefault();
    const keys = ROLL_ROWS_META.map((m) => m.key);
    if (e.shiftKey) { rollTableAdd(rowKey, idx + 1); return; }
    if (rollFocusName(rowKey, idx + 1)) return;
    // Last line of the row: a filled line opens a new line below it;
    // Enter on an empty line removes it and moves on to the next row.
    if (String(e.target.value || '').trim()) { rollTableAdd(rowKey); return; }
    const next = keys[keys.indexOf(rowKey) + 1];
    const cell = ROLL_EDITORS.edit[rowKey][idx];
    if (cell && !String(cell.name || '').trim() && rollCleanCell(cell) === rollCleanCell(emptyRollCell(cell.role || 'Student'), cell.role || 'Student')) {
      ROLL_EDITORS.edit[rowKey].splice(idx, 1);
    }
    if (!next) { renderRollEditor('edit'); document.getElementById('rt-save-btn')?.focus(); return; }
    if (ROLL_EDITORS.edit[next].length) { renderRollEditor('edit'); rollFocusName(next, 0); } else rollTableAdd(next);
  } else if (e.key === 'ArrowDown' && !e.altKey) {
    e.preventDefault();
    if (!rollFocusName(rowKey, idx + 1)) {
      const keys = ROLL_ROWS_META.map((m) => m.key);
      const next = keys[keys.indexOf(rowKey) + 1];
      if (next) rollFocusName(next, 0);
    }
  } else if (e.key === 'ArrowUp' && !e.altKey) {
    e.preventDefault();
    if (!rollFocusName(rowKey, idx - 1)) {
      const keys = ROLL_ROWS_META.map((m) => m.key);
      const prev = keys[keys.indexOf(rowKey) - 1];
      if (prev) rollFocusName(prev, ROLL_EDITORS.edit[prev].length - 1);
    }
  }
}

async function saveRollNamesNow() {
  const photoId = document.getElementById('edit-photo-id')?.value;
  if (!photoId || ROLL_SAVING) return;
  if (!rollChangeCount()) { updateRollSaveState(); return; }
  ROLL_SAVING = true;
  updateRollSaveState();
  const el = document.getElementById('rt-save-state');
  try {
    const res = await fetchWithServerRetry(`/api/v1/photos/${encodeURIComponent(photoId)}`, {
      method: 'PATCH',
      headers: authHeaders(),
      body: JSON.stringify({ namedRoll: getCleanRollPayload('edit') }),
    }, (msg) => { if (el) el.textContent = msg; });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.message || data.error || `HTTP ${res.status}`);
    // Blank lines are dropped on save; drop them here too so the table matches what was stored.
    ROLL_ROWS_META.forEach((m) => {
      ROLL_EDITORS.edit[m.key] = (ROLL_EDITORS.edit[m.key] || []).filter((c) => String(c.name || '').trim());
    });
    ROLL_SAVED = rollSnapshot();
    ROLL_SAVED_FOR = photoId;
    ROLL_LAST_SAVED_AT = new Date();
    ROLL_SAVING = false;
    if (data.bootstrap) applyBootstrap(data.bootstrap);
    const focusedRow = document.activeElement && document.activeElement.closest && document.activeElement.closest('tr.rt-line');
    const keep = focusedRow ? [focusedRow.dataset.rollRow, Number(focusedRow.dataset.rollIdx)] : null;
    renderRollEditor('edit');
    if (keep) rollFocusName(keep[0], keep[1]);
  } catch (err) {
    ROLL_SAVING = false;
    updateRollSaveState();
    if (el) el.textContent = `Could not save: ${(err && err.message) || 'error'}`;
    return;
  }
  updateRollSaveState();
}

document.addEventListener('keydown', (e) => {
  if ((e.ctrlKey || e.metaKey) && (e.key === 's' || e.key === 'S')
    && ROLL_VIEW_MODE === 'table' && document.getElementById('edit-photo-modal')?.classList.contains('open')
    && document.getElementById('edit-named-roll-panel')?.style.display !== 'none') {
    e.preventDefault();
    saveRollNamesNow();
  }
});

// Edits inside the table are tracked by the table itself (not the whole-form "unsaved" flag).
document.addEventListener('DOMContentLoaded', () => {
  const box = document.getElementById('edit-named-roll-container');
  if (!box) return;
  ['input', 'change'].forEach((evt) => box.addEventListener(evt, (e) => {
    if (ROLL_VIEW_MODE === 'table' && e.target.closest('.roll-table')) e.stopPropagation();
  }));
});
