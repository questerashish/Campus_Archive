function renderAiGatewayPanel() {
  if (!STATE.authenticated || !STATE.currentUser) return;
  const isAdmin = STATE.currentUser.role === 'admin';
  const provForm = document.getElementById('ai-provider-form');
  const cnsCard = document.getElementById('ai-consents-card');
  if (provForm) provForm.style.display = isAdmin ? 'flex' : 'none';
  if (cnsCard) cnsCard.style.display = isAdmin ? 'flex' : 'none';

  const provList = document.getElementById('ai-providers-list');
  if (provList) {
    provList.innerHTML = (STATE.aiProviders || []).map((p) => `
      <div class="meta-box" style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;">
        <div>
          <div style="font-weight:700;font-size:14px;">${escapeHtml(p.name)}</div>
          <div class="font-mono" style="font-size:11px;color:var(--text-muted);">${escapeHtml(p.endpointUrl)} • ${escapeHtml(p.modelVersion || p.adapterType)} • status=${escapeHtml(p.healthStatus)}</div>
        </div>
        <button type="button" class="btn-outline" onclick="checkAiProviderHealth('${escapeJsAttr(p.id)}')">Health</button>
      </div>
    `).join('');
  }

  const capList = document.getElementById('ai-capabilities-list');
  if (capList) {
    const installedModels = STATE.availableOllamaModels || [];
    capList.innerHTML = (STATE.aiCapabilities || []).map((c) => {
      const isModelConfigurable = c.key === 'text_metadata' || c.key === 'semantic_search';
      const filteredModels = installedModels.filter((m) =>
        c.key === 'semantic_search'
          ? (m.isEmbedding || installedModels.every((x) => !x.isEmbedding))
          : !m.isEmbedding
      );
      const curAdapter = c.modelAdapter || '';
      const modelOpts = [
        `<option value="">Auto-select best local Ollama model</option>`,
        ...filteredModels.map((m) => `<option value="${escapeHtml(m.name)}" ${curAdapter === m.name ? 'selected' : ''}>${escapeHtml(m.name)}${m.sizeLabel ? ' (' + escapeHtml(m.sizeLabel) + ')' : ''}</option>`),
      ];
      if (curAdapter && !filteredModels.some((m) => m.name === curAdapter)) {
        modelOpts.push(`<option value="${escapeHtml(curAdapter)}" selected>${escapeHtml(curAdapter)} (saved)</option>`);
      }
      return `
      <div class="meta-box" style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;">
        <div>
          <div style="font-weight:700;font-size:14px;">${escapeHtml(c.label)}</div>
          <div class="font-mono" style="font-size:11px;color:var(--text-muted);">${escapeHtml(c.modelAdapter || 'Auto')} • ${c.isBiometric ? 'BIOMETRIC (OPT-IN ONLY)' : 'NON-BIOMETRIC'}</div>
          ${isAdmin && isModelConfigurable ? `
            <div style="display:flex;gap:8px;align-items:center;margin-top:8px;flex-wrap:wrap;">
              <label class="meta-label" style="margin:0;">Local Ollama Model:</label>
              <select id="ai-model-select-${escapeHtml(c.key)}" class="select-control" style="max-width:250px;padding:4px 8px;">${modelOpts.join('')}</select>
              <button type="button" class="btn-outline" onclick="saveAiCapabilityModel('${escapeJsAttr(c.key)}')">Save Model</button>
              <button type="button" class="btn-outline" onclick="refreshOllamaModels()">Refresh Models</button>
            </div>
          ` : ''}
          ${isAdmin && c.key === 'face_grouping' ? `
            <div style="display:flex;gap:8px;align-items:center;margin-top:8px;flex-wrap:wrap;">
              <label class="meta-label" style="margin:0;">Match Threshold:</label>
              <input id="ai-face-threshold" type="number" step="0.02" min="0.15" max="0.90" class="input-control" style="width:90px;padding:4px 8px;" value="${escapeHtml(c.similarityThreshold ?? 0.38)}" />
              <button type="button" class="btn-outline" onclick="saveFaceThreshold()">Save Threshold</button>
              <button type="button" class="btn-danger" onclick="purgeFaceEmbeddings()">Purge Face Embeddings</button>
            </div>
          ` : ''}
        </div>
        ${isAdmin ? `
          <button type="button" class="${c.enabled ? 'btn-primary' : 'btn-outline'}" onclick="toggleAiCapability('${escapeJsAttr(c.key)}', ${!c.enabled}, ${Boolean(c.isBiometric)})">
            ${c.enabled ? 'Enabled' : 'Disabled'}
          </button>
        ` : `<span class="tag-chip">${c.enabled ? 'Enabled' : 'Disabled'}</span>`}
      </div>`;
    }).join('');
  }

  const cnsList = document.getElementById('ai-consents-list');
  if (cnsList && isAdmin) {
    cnsList.innerHTML = (STATE.aiConsents || []).map((r) => `
      <div class="meta-box" style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
        <div>
          <div style="font-weight:600;font-size:13px;">${escapeHtml(r.collectionName)} (${escapeHtml(r.id)})</div>
          <div class="font-mono" style="font-size:11px;color:var(--text-muted);">biometric=${r.biometricAllowed} • retention=${r.retentionDays}d • ${r.active ? 'ACTIVE' : 'REVOKED'}</div>
        </div>
        ${r.active ? `<button type="button" class="btn-danger" onclick="revokeAiConsent('${escapeJsAttr(r.id)}')">Revoke</button>` : ''}
      </div>
    `).join('');
  }

  const photoSel = document.getElementById('ai-job-photo');
  if (photoSel) {
    const curP = photoSel.value;
    photoSel.innerHTML = (STATE.photos || []).map((p) => `<option value="${escapeHtml(p.id)}">${escapeHtml(p.accessionId)} — ${escapeHtml(p.title)}</option>`).join('');
    if (curP) photoSel.value = curP;
  }
  const capSel = document.getElementById('ai-job-cap');
  if (capSel) {
    const curC = capSel.value;
    capSel.innerHTML = (STATE.aiCapabilities || []).filter((c) => c.enabled).map((c) => `<option value="${escapeHtml(c.key)}">${escapeHtml(c.label)}</option>`).join('');
    if (curC) capSel.value = curC;
  }

  const jobsList = document.getElementById('ai-jobs-list');
  if (jobsList) {
    jobsList.innerHTML = (STATE.aiJobs || []).map((j) => `
      <div class="meta-box" style="display:flex;flex-direction:column;gap:6px;">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
          <strong>${escapeHtml(j.capabilityKey)} — ${escapeHtml(j.resourceId)}</strong>
          <span class="tag-chip">${escapeHtml(j.status)}</span>
        </div>
        ${j.errorMessage ? `<div class="font-mono" style="font-size:11px;color:var(--danger);">${escapeHtml(j.errorMessage)}</div>` : ''}
        <div class="font-mono" style="font-size:11px;color:var(--text-muted);word-break:break-word;">${escapeHtml(JSON.stringify(j.suggestedPayload || {}))}</div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          ${j.status === 'needs_review' ? `
            <button type="button" class="btn-primary" onclick="reviewAiJob('${escapeJsAttr(j.id)}', 'approve', true)">Approve</button>
            <button type="button" class="btn-outline" onclick="reviewAiJob('${escapeJsAttr(j.id)}', 'reject', false)">Reject</button>
          ` : ''}
          ${j.status !== 'removed' ? `<button type="button" class="btn-danger" onclick="removeAiJobOutput('${escapeJsAttr(j.id)}')">Remove Derived Data</button>` : ''}
        </div>
      </div>
    `).join('');
  }
}

async function checkAiProviderHealth(providerId) {
  const res = await fetch(`/api/v1/ai/providers/${encodeURIComponent(providerId)}/health`, {
    method: 'POST',
    headers: authHeaders(),
  });
  const data = await res.json();
  if (res.ok && data.bootstrap) applyBootstrap(data.bootstrap);
}

async function saveAiProvider(e) {
  e.preventDefault();
  const res = await fetch('/api/v1/ai/providers', {
    method: 'POST',
    headers: authHeaders(),
    body: JSON.stringify({
      name: document.getElementById('ai-prov-name').value.trim(),
      endpointUrl: document.getElementById('ai-prov-url').value.trim(),
      modelVersion: document.getElementById('ai-prov-ver').value.trim(),
    }),
  });
  const data = await res.json();
  if (res.ok && data.bootstrap) {
    e.target.reset();
    applyBootstrap(data.bootstrap);
  } else {
    window.alert((data && (data.message || data.error)) || 'Failed to save provider.');
  }
}

async function toggleAiCapability(capKey, enable, isBio) {
  let approvalRef = '';
  if (enable && isBio) {
    approvalRef = window.prompt('Enter institutional approval reference for biometric evaluation:') || '';
    if (!approvalRef.trim()) return;
  }
  const res = await fetch(`/api/v1/ai/capabilities/${encodeURIComponent(capKey)}`, {
    method: 'PATCH',
    headers: authHeaders(),
    body: JSON.stringify({ enabled: enable, ...(approvalRef ? { institutionalApprovalRef: approvalRef.trim() } : {}) }),
  });
  const data = await res.json();
  if (res.ok && data.bootstrap) applyBootstrap(data.bootstrap);
  else window.alert((data && (data.message || data.error)) || 'Capability update blocked.');
}

async function createAiConsent(e) {
  e.preventDefault();
  const fb = document.getElementById('ai-cns-feedback');
  const res = await fetch('/api/v1/ai/consents', {
    method: 'POST',
    headers: authHeaders(),
    body: JSON.stringify({
      collectionName: document.getElementById('ai-cns-collection').value.trim(),
      purpose: document.getElementById('ai-cns-purpose').value.trim(),
      licenseTerms: document.getElementById('ai-cns-license').value.trim(),
      retentionDays: Number(document.getElementById('ai-cns-retention').value) || 30,
      biometricAllowed: document.getElementById('ai-cns-bio').checked,
    }),
  });
  const data = await res.json();
  if (res.ok && data.bootstrap) {
    fb.style.color = 'var(--success)';
    fb.textContent = 'Consent recorded.';
    applyBootstrap(data.bootstrap);
  } else {
    fb.style.color = 'var(--danger)';
    fb.textContent = (data && (data.message || data.error)) || 'Failed.';
  }
}

async function revokeAiConsent(consentId) {
  const res = await fetch(`/api/v1/ai/consents/${encodeURIComponent(consentId)}/revoke`, {
    method: 'POST',
    headers: authHeaders(),
  });
  const data = await res.json();
  if (res.ok && data.bootstrap) applyBootstrap(data.bootstrap);
}

async function submitAiJob(e) {
  e.preventDefault();
  const fb = document.getElementById('ai-job-feedback');
  const res = await fetch('/api/v1/ai/jobs', {
    method: 'POST',
    headers: authHeaders(),
    body: JSON.stringify({
      resourceId: document.getElementById('ai-job-photo').value,
      capabilityKey: document.getElementById('ai-job-cap').value,
    }),
  });
  const data = await res.json();
  if (res.ok && data.bootstrap) {
    fb.style.color = 'var(--success)';
    fb.textContent = `Job ${data.job.id}: ${data.job.status}`;
    applyBootstrap(data.bootstrap);
  } else {
    fb.style.color = 'var(--danger)';
    fb.textContent = (data && (data.message || data.error)) || 'Job rejected.';
  }
}

async function reviewAiJob(jobId, action, applyToPhoto) {
  const res = await fetch(`/api/v1/ai/jobs/${encodeURIComponent(jobId)}/review`, {
    method: 'POST',
    headers: authHeaders(),
    body: JSON.stringify({ action, applyToPhoto }),
  });
  const data = await res.json();
  if (res.ok && data.bootstrap) applyBootstrap(data.bootstrap);
}

async function removeAiJobOutput(jobId) {
  const res = await fetch(`/api/v1/ai/jobs/${encodeURIComponent(jobId)}`, {
    method: 'DELETE',
    headers: authHeaders(),
  });
  const data = await res.json();
  if (res.ok && data.bootstrap) applyBootstrap(data.bootstrap);
}

let activeFacePhotoId = '';
let ACTIVE_FACES = [];

async function openFaceTaggingModal(photoId) {
  if (!STATE.authenticated || !STATE.currentUser) {
    openLoginModal();
    return;
  }
  const p = (STATE.photos || []).find((item) => item.id === photoId);
  if (!p) return;
  activeFacePhotoId = p.id;
  document.getElementById('face-modal-img').src = p.imageUrl;
  document.getElementById('face-modal-heading').textContent = `Face Recognition — ${p.accessionId}`;
  document.getElementById('face-modal-status').textContent = 'Loading faces...';
  document.getElementById('face-boxes-layer').innerHTML = '';
  document.getElementById('face-review-list').innerHTML = '';
  document.getElementById('face-tagging-modal').classList.add('open');

  const res = await fetch(`/api/v1/ai/photos/${encodeURIComponent(p.id)}/faces`, {
    headers: authHeaders(),
  });
  const data = await res.json();
  ACTIVE_FACES = (data && data.faces) || [];
  renderFaceTaggingOverlay(p);
  if (!ACTIVE_FACES.length && isFaceRecognitionEnabled()) {
    await runFaceRecognitionOnModalPhoto();
  }
}

function closeFaceTaggingModal() {
  document.getElementById('face-tagging-modal').classList.remove('open');
}

async function runFaceRecognitionOnModalPhoto() {
  if (!activeFacePhotoId) return;
  const btn = document.getElementById('face-run-btn');
  const statusEl = document.getElementById('face-modal-status');
  if (btn) btn.disabled = true;
  if (statusEl) statusEl.textContent = 'Running offline YuNet + SFace face recognition...';
  try {
    const res = await fetch(`/api/v1/ai/photos/${encodeURIComponent(activeFacePhotoId)}/recognize-faces`, {
      method: 'POST',
      headers: authHeaders(),
    });
    const data = await res.json();
    if (!res.ok) {
      if (statusEl) statusEl.textContent = (data && (data.message || data.error)) || 'Recognition blocked.';
      return;
    }
    ACTIVE_FACES = data.faces || [];
    if (data.bootstrap) applyBootstrap(data.bootstrap);
    const p = (STATE.photos || []).find((item) => item.id === activeFacePhotoId);
    renderFaceTaggingOverlay(p);
  } finally {
    if (btn) btn.disabled = false;
  }
}

function renderFaceTaggingOverlay(photo) {
  const boxesEl = document.getElementById('face-boxes-layer');
  const listEl = document.getElementById('face-review-list');
  const statusEl = document.getElementById('face-modal-status');
  if (!boxesEl || !listEl) return;

  const roll = (photo && photo.namedRoll) || {};
  const rollChoices = []
    .concat((roll.sitting || []).map((c) => ({ name: c.name, role: c.role || 'Staff', row: 'sitting' })))
    .concat((roll.standing1 || []).map((c) => ({ name: c.name, role: c.role || 'Student', row: 'standing1' })))
    .concat((roll.standing2 || []).map((c) => ({ name: c.name, role: c.role || 'Student', row: 'standing2' })))
    .filter((c) => c.name);

  if (statusEl) {
    statusEl.textContent = ACTIVE_FACES.length
      ? `${ACTIVE_FACES.length} face(s) detected • Click a face or confirm tags below`
      : 'No faces detected yet. Click Run Recognition.';
  }

  boxesEl.innerHTML = ACTIVE_FACES.map((f) => {
    const b = f.bbox || { x: 0, y: 0, w: 0, h: 0 };
    const cls = f.status === 'confirmed' ? 'confirmed' : (f.status === 'rejected' ? 'rejected' : '');
    const label = f.confirmedName || f.suggestedName || `#${f.faceIndex}`;
    return `
      <div
        class="face-bbox-overlay ${cls}"
        style="left:${b.x}%;top:${b.y}%;width:${b.w}%;height:${b.h}%;"
        onclick="focusFaceReviewRow('${escapeJsAttr(f.id)}')"
        title="Face #${f.faceIndex}: ${escapeHtml(label)}"
      >
        <span class="face-bbox-badge">${f.faceIndex}: ${escapeHtml(label)}</span>
      </div>
    `;
  }).join('');

  listEl.innerHTML = ACTIVE_FACES.map((f) => {
    const defaultName = f.confirmedName || f.suggestedName || '';
    const defaultRole = f.confirmedRole || 'Student';
    const pickOpts = ['<option value="">Pick from Named Roll...</option>']
      .concat(rollChoices.map((rc) => `<option value="${escapeHtml(rc.name)}" data-role="${escapeHtml(rc.role)}">${escapeHtml(rc.name)} (${escapeHtml(rc.role)})</option>`))
      .join('');
    return `
      <div id="face-row-${escapeHtml(f.id)}" class="meta-box" style="display:flex;flex-direction:column;gap:8px;">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
          <strong>Face #${f.faceIndex} • ${escapeHtml(f.clusterLabel || '')}</strong>
          <span class="tag-chip">${escapeHtml(f.status)}${f.similarity ? ` • sim ${Number(f.similarity).toFixed(2)}` : ''}</span>
        </div>
        ${f.suggestedName ? `<div class="font-mono" style="font-size:11px;color:var(--primary);">Suggested match: ${escapeHtml(f.suggestedName)}</div>` : ''}
        ${rollChoices.length ? `
          <select class="select-control" onchange="onFaceRollPick('${escapeJsAttr(f.id)}', this)">${pickOpts}</select>
        ` : ''}
        <div style="display:grid;grid-template-columns:1fr 120px;gap:8px;">
          <input id="face-name-${escapeHtml(f.id)}" class="input-control" placeholder="Name" value="${escapeHtml(defaultName)}" />
          <select id="face-role-${escapeHtml(f.id)}" class="select-control">
            <option value="Student" ${defaultRole === 'Student' ? 'selected' : ''}>Student</option>
            <option value="Staff" ${defaultRole === 'Staff' ? 'selected' : ''}>Staff</option>
          </select>
        </div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          <button type="button" class="btn-primary" onclick="confirmFaceTag('${escapeJsAttr(f.id)}', false)">Confirm &amp; Tag</button>
          <button type="button" class="btn-outline" onclick="confirmFaceTag('${escapeJsAttr(f.id)}', true)">Reject</button>
          <button type="button" class="btn-danger" onclick="deleteFaceRecord('${escapeJsAttr(f.id)}')">Delete Box</button>
        </div>
      </div>
    `;
  }).join('');
}

function focusFaceReviewRow(faceId) {
  const row = document.getElementById(`face-row-${faceId}`);
  if (row) {
    row.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    const inp = document.getElementById(`face-name-${faceId}`);
    if (inp) inp.focus();
  }
}

function onFaceRollPick(faceId, sel) {
  const val = sel.value;
  const opt = sel.options[sel.selectedIndex];
  const role = (opt && opt.getAttribute('data-role')) || 'Student';
  const inp = document.getElementById(`face-name-${faceId}`);
  const rSel = document.getElementById(`face-role-${faceId}`);
  if (inp && val) inp.value = val;
  if (rSel && role) rSel.value = role;
}

async function confirmFaceTag(faceId, reject) {
  const nameEl = document.getElementById(`face-name-${faceId}`);
  const roleEl = document.getElementById(`face-role-${faceId}`);
  const res = await fetch(`/api/v1/ai/faces/${encodeURIComponent(faceId)}/confirm`, {
    method: 'POST',
    headers: authHeaders(),
    body: JSON.stringify({
      reject: Boolean(reject),
      confirmedName: nameEl ? nameEl.value.trim() : '',
      role: roleEl ? roleEl.value : 'Student',
    }),
  });
  const data = await res.json();
  if (!res.ok) {
    window.alert((data && (data.message || data.error)) || 'Failed to update face tag.');
    return;
  }
  ACTIVE_FACES = data.faces || [];
  if (data.bootstrap) applyBootstrap(data.bootstrap);
  const p = (STATE.photos || []).find((item) => item.id === activeFacePhotoId);
  renderFaceTaggingOverlay(p);
}

async function deleteFaceRecord(faceId) {
  const res = await fetch(`/api/v1/ai/faces/${encodeURIComponent(faceId)}`, {
    method: 'DELETE',
    headers: authHeaders(),
  });
  const data = await res.json();
  if (res.ok) {
    ACTIVE_FACES = data.faces || [];
    if (data.bootstrap) applyBootstrap(data.bootstrap);
    const p = (STATE.photos || []).find((item) => item.id === activeFacePhotoId);
    renderFaceTaggingOverlay(p);
  }
}

async function saveFaceThreshold() {
  const inp = document.getElementById('ai-face-threshold');
  if (!inp) return;
  const res = await fetch('/api/v1/ai/capabilities/face_grouping', {
    method: 'PATCH',
    headers: authHeaders(),
    body: JSON.stringify({ similarityThreshold: Number(inp.value) || 0.38 }),
  });
  const data = await res.json();
  if (res.ok && data.bootstrap) applyBootstrap(data.bootstrap);
}

async function purgeFaceEmbeddings() {
  const res = await fetch('/api/v1/ai/faces/purge', {
    method: 'POST',
    headers: authHeaders(),
    body: JSON.stringify({ unconfirmedOnly: false }),
  });
  const data = await res.json();
  if (res.ok && data.bootstrap) applyBootstrap(data.bootstrap);
}

async function saveAiCapabilityModel(capKey) {
  const sel = document.getElementById(`ai-model-select-${capKey}`);
  if (!sel) return;
  const res = await fetch(`/api/v1/ai/capabilities/${encodeURIComponent(capKey)}`, {
    method: 'PATCH',
    headers: authHeaders(),
    body: JSON.stringify({ modelAdapter: sel.value }),
  });
  const data = await res.json();
  if (res.ok && data.bootstrap) {
    applyBootstrap(data.bootstrap);
  } else {
    window.alert((data && (data.message || data.error)) || 'Failed to save local Ollama model.');
  }
}

async function refreshOllamaModels() {
  try {
    const res = await fetch('/api/v1/ai/ollama-models', { headers: authHeaders() });
    if (!res.ok) return;
    const data = await res.json();
    STATE.availableOllamaModels = data.models || [];
    renderAiGatewayPanel();
  } catch (_) {}
}

// ───────────────────────────────────────────────────────────────────────────
// Knowledge & Document Archive JS Controller
// ───────────────────────────────────────────────────────────────────────────
