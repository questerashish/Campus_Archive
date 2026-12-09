function renderTaxonomyLists() {
  const catList = document.getElementById('categories-list');
  catList.innerHTML = (STATE.categories || [])
    .map(
      (c) => `
      <div class="meta-box" style="display:flex;justify-content:space-between;align-items:center;gap:12px;">
        <div>
          <div class="font-mono" style="font-size:11px;color:var(--secondary);">${escapeHtml(c.code)} • ${escapeHtml(c.wing)}</div>
          <div style="font-weight:600;font-size:15px;">${escapeHtml(c.name)}</div>
          <div style="font-size:12px;color:var(--text-muted);">${escapeHtml(c.description || '')}</div>
        </div>
        <button type="button" class="btn-danger" onclick="deleteCategory('${escapeHtml(c.id)}')">Delete</button>
      </div>`
    )
    .join('');

  const tagList = document.getElementById('tags-list');
  tagList.innerHTML = (STATE.tags || [])
    .map(
      (t) => `
      <div class="meta-box" style="display:flex;justify-content:space-between;align-items:center;gap:12px;">
        <div>
          <div class="font-mono" style="font-size:11px;color:var(--secondary);">
            ${escapeHtml(getGroupLabel(t.groupKey || t.namespace))}
            ${t.appliesToRole ? ` • For ${escapeHtml(t.appliesToRole)}` : ''}
            • ${escapeHtml(t.code)}
          </div>
          <div style="font-weight:600;font-size:15px;">#${escapeHtml(t.canonicalLabel)}</div>
          <div style="font-size:12px;color:var(--text-muted);">
            Synonyms: ${(t.synonyms || []).length ? escapeHtml(t.synonyms.join(', ')) : 'None'}
          </div>
        </div>
        <button type="button" class="btn-danger" onclick="deleteTag('${escapeHtml(t.id)}')">Delete</button>
      </div>`
    )
    .join('');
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
      wing: document.getElementById('cat-wing').value,
      description: document.getElementById('cat-desc').value.trim(),
    }),
  });
  const data = await res.json();
  if (res.ok) {
    fb.textContent = `Added category "${data.category.name}"`;
    document.getElementById('cat-name').value = '';
    document.getElementById('cat-code').value = '';
    document.getElementById('cat-desc').value = '';
    applyBootstrap(data.bootstrap);
  } else {
    fb.textContent = data.message || data.error;
  }
}

async function deleteCategory(catId) {
  const res = await fetch(`/api/v1/categories/${encodeURIComponent(catId)}`, {
    method: 'DELETE',
    headers: authHeaders(),
  });
  const data = await res.json();
  if (res.ok) applyBootstrap(data.bootstrap);
}

async function createTag(e) {
  e.preventDefault();
  const fb = document.getElementById('tag-feedback');
  const res = await fetch('/api/v1/tags', {
    method: 'POST',
    headers: authHeaders(),
    body: JSON.stringify({
      canonicalLabel: document.getElementById('tag-label').value.trim(),
      groupKey: document.getElementById('tag-group').value,
      appliesToRole: document.getElementById('tag-applies-role').value,
      synonyms: document.getElementById('tag-synonyms').value,
    }),
  });
  const data = await res.json();
  if (res.ok) {
    fb.textContent = `Added tag "#${data.tag.canonicalLabel}"`;
    document.getElementById('tag-label').value = '';
    document.getElementById('tag-synonyms').value = '';
    applyBootstrap(data.bootstrap);
  } else {
    fb.textContent = data.message || data.error;
  }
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
    }),
  });
  const data = await res.json();
  if (res.ok) {
    fb.style.color = 'var(--success)';
    fb.textContent = `Added tag group "${data.tagGroup.label}"`;
    document.getElementById('tg-label').value = '';
    document.getElementById('tg-key').value = '';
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
    }),
  });
  const data = await res.json();
  if (res.ok) {
    fb.style.color = 'var(--success)';
    fb.textContent = `Added field "${data.fieldConfig.label}"`;
    document.getElementById('fc-label').value = '';
    document.getElementById('fc-key').value = '';
    document.getElementById('fc-placeholder').value = '';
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

