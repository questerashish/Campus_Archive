let ENHANCE_PREVIEW_DATA_URL = '';
let ENHANCE_ACTIVE_PRESET = 'custom';

const ENHANCE_PRESETS = {
  archival_restore: { brightness: 1.05, contrast: 1.18, sharpness: 1.35, color: 1.08, denoise: 25, autoContrast: true, grayscale: false, upscale: '1' },
  clarity: { brightness: 1.0, contrast: 1.15, sharpness: 1.6, color: 1.05, denoise: 0, autoContrast: false, grayscale: false, upscale: '1' },
  fade_repair: { brightness: 1.06, contrast: 1.25, sharpness: 1.15, color: 1.22, denoise: 15, autoContrast: true, grayscale: false, upscale: '1' },
  upscale_2x: { brightness: 1.02, contrast: 1.1, sharpness: 1.35, color: 1.0, denoise: 20, autoContrast: false, grayscale: false, upscale: '2' },
  bw_crisp: { brightness: 1.04, contrast: 1.24, sharpness: 1.4, color: 0.0, denoise: 20, autoContrast: true, grayscale: true, upscale: '1' },
};

function populateEnhancePhotoSelect() {
  const sel = document.getElementById('enhance-photo-select');
  if (!sel) return;
  const q = (document.getElementById('enhance-photo-filter')?.value || '').trim().toLowerCase();
  const cur = sel.value;
  const photos = (STATE.allPhotos || STATE.photos || []).filter((p) => p.status !== 'trash').filter((p) => {
    if (!q) return true;
    return [p.title, p.accessionId, p.category, p.courseName, p.courseDesignation].join(' ').toLowerCase().includes(q);
  });
  sel.innerHTML = photos.length
    ? photos.map((p) => `<option value="${escapeHtml(p.id)}">${escapeHtml(p.title)} (${escapeHtml(p.category)} • ${escapeHtml(p.accessionId)})</option>`).join('')
    : '<option value="">No matching photographs</option>';
  if (cur && photos.some((p) => p.id === cur)) {
    sel.value = cur;
  }
}

function renderEnhancePanel() {
  if (!STATE.authenticated || !STATE.currentUser || STATE.currentUser.role !== 'admin') return;
  populateEnhancePhotoSelect();
  onEnhancePhotoSelected();
}

function getEnhanceOptionsPayload() {
  return {
    preset: ENHANCE_ACTIVE_PRESET,
    brightness: Number(document.getElementById('enh-brightness')?.value || 1.0),
    contrast: Number(document.getElementById('enh-contrast')?.value || 1.0),
    sharpness: Number(document.getElementById('enh-sharpness')?.value || 1.0),
    color: Number(document.getElementById('enh-color')?.value || 1.0),
    denoise: Number(document.getElementById('enh-denoise')?.value || 0),
    autoContrast: Boolean(document.getElementById('enh-autocontrast')?.checked),
    grayscale: Boolean(document.getElementById('enh-grayscale')?.checked),
    upscale: Number(document.getElementById('enh-upscale')?.value || 1),
  };
}

function syncEnhanceSliderLabels() {
  const b = Number(document.getElementById('enh-brightness')?.value || 1).toFixed(2);
  const c = Number(document.getElementById('enh-contrast')?.value || 1).toFixed(2);
  const s = Number(document.getElementById('enh-sharpness')?.value || 1).toFixed(2);
  const col = Number(document.getElementById('enh-color')?.value || 1).toFixed(2);
  const dn = String(document.getElementById('enh-denoise')?.value || 0);
  const setTxt = (id, val) => { const el = document.getElementById(id); if (el) el.textContent = val; };
  setTxt('enh-brightness-val', b);
  setTxt('enh-contrast-val', c);
  setTxt('enh-sharpness-val', s);
  setTxt('enh-color-val', col);
  setTxt('enh-denoise-val', dn);
}

function applyLiveCssPreviewFilter() {
  const outImg = document.getElementById('enh-out-img');
  if (!outImg || ENHANCE_PREVIEW_DATA_URL) return;
  const opts = getEnhanceOptionsPayload();
  const sat = opts.grayscale ? 0 : opts.color;
  outImg.style.filter = `brightness(${opts.brightness}) contrast(${opts.contrast}) saturate(${sat})`;
}

function onEnhanceSliderInput() {
  ENHANCE_ACTIVE_PRESET = 'custom';
  ENHANCE_PREVIEW_DATA_URL = '';
  syncEnhanceSliderLabels();
  const sel = document.getElementById('enhance-photo-select');
  const p = findPhotoById(sel && sel.value);
  const outImg = document.getElementById('enh-out-img');
  if (p && outImg) {
    outImg.src = safeImageUrl(p.imageUrl);
  }
  applyLiveCssPreviewFilter();
  const dl = document.getElementById('enh-download-link');
  if (dl) dl.style.display = 'none';
}

function applyEnhancePreset(name) {
  const cfg = ENHANCE_PRESETS[name];
  if (!cfg) return;
  ENHANCE_ACTIVE_PRESET = name;
  document.getElementById('enh-brightness').value = cfg.brightness;
  document.getElementById('enh-contrast').value = cfg.contrast;
  document.getElementById('enh-sharpness').value = cfg.sharpness;
  document.getElementById('enh-color').value = cfg.color;
  document.getElementById('enh-denoise').value = cfg.denoise;
  document.getElementById('enh-autocontrast').checked = cfg.autoContrast;
  document.getElementById('enh-grayscale').checked = cfg.grayscale;
  document.getElementById('enh-upscale').value = cfg.upscale;
  syncEnhanceSliderLabels();
  runEnhancePreview();
}

function resetEnhanceControls() {
  ENHANCE_ACTIVE_PRESET = 'custom';
  ENHANCE_PREVIEW_DATA_URL = '';
  document.getElementById('enh-brightness').value = 1.0;
  document.getElementById('enh-contrast').value = 1.0;
  document.getElementById('enh-sharpness').value = 1.0;
  document.getElementById('enh-color').value = 1.0;
  document.getElementById('enh-denoise').value = 0;
  document.getElementById('enh-autocontrast').checked = false;
  document.getElementById('enh-grayscale').checked = false;
  document.getElementById('enh-upscale').value = '1';
  syncEnhanceSliderLabels();
  onEnhancePhotoSelected();
}

function onEnhancePhotoSelected() {
  const sel = document.getElementById('enhance-photo-select');
  const p = findPhotoById(sel && sel.value);
  const origImg = document.getElementById('enh-orig-img');
  const outImg = document.getElementById('enh-out-img');
  const origInfo = document.getElementById('enh-orig-info');
  const outInfo = document.getElementById('enh-out-info');
  const dl = document.getElementById('enh-download-link');
  const st = document.getElementById('enh-status');
  ENHANCE_PREVIEW_DATA_URL = '';
  if (dl) dl.style.display = 'none';
  if (st) st.textContent = '';
  if (!p) {
    if (origImg) origImg.src = '';
    if (outImg) outImg.src = '';
    if (origInfo) origInfo.textContent = '';
    if (outInfo) outInfo.textContent = '';
    return;
  }
  const url = safeImageUrl(p.imageUrl);
  if (origImg) origImg.src = url;
  if (outImg) {
    outImg.src = url;
    outImg.style.filter = 'none';
  }
  if (origInfo) origInfo.textContent = p.accessionId;
  if (outInfo) outInfo.textContent = 'Adjust sliders or select a preset';
  applyLiveCssPreviewFilter();
}

async function runEnhancePreview() {
  const sel = document.getElementById('enhance-photo-select');
  const photoId = sel && sel.value;
  const st = document.getElementById('enh-status');
  const btn = document.getElementById('enh-preview-btn');
  if (!photoId) return;
  if (btn) btn.disabled = true;
  if (st) {
    st.style.color = 'var(--secondary)';
    st.textContent = 'Processing offline enhancement...';
  }
  try {
    const res = await fetch(`/api/v1/photos/${encodeURIComponent(photoId)}/enhance`, {
      method: 'POST',
      headers: authHeaders(),
      body: JSON.stringify({ apply: false, ...getEnhanceOptionsPayload() }),
    });
    const data = await res.json();
    if (!res.ok) {
      if (st) {
        st.style.color = 'var(--danger)';
        st.textContent = (data && (data.message || data.error)) || 'Enhance failed.';
      }
      return;
    }
    ENHANCE_PREVIEW_DATA_URL = data.dataUrl || '';
    const outImg = document.getElementById('enh-out-img');
    if (outImg && ENHANCE_PREVIEW_DATA_URL) {
      outImg.style.filter = 'none';
      outImg.src = ENHANCE_PREVIEW_DATA_URL;
    }
    const origInfo = document.getElementById('enh-orig-info');
    const outInfo = document.getElementById('enh-out-info');
    if (origInfo && data.origWidth) origInfo.textContent = `${data.origWidth}×${data.origHeight}px`;
    if (outInfo && data.width) outInfo.textContent = `${data.width}×${data.height}px • ${Math.round((data.sizeBytes || 0) / 1024)} KB`;
    const dl = document.getElementById('enh-download-link');
    if (dl && ENHANCE_PREVIEW_DATA_URL) {
      dl.href = ENHANCE_PREVIEW_DATA_URL;
      dl.download = `enhanced_${photoId}.${data.ext || 'jpg'}`;
      dl.style.display = 'inline-flex';
    }
    if (st) {
      st.style.color = 'var(--success)';
      st.textContent = 'Enhanced preview ready. Save to archive or download.';
    }
  } finally {
    if (btn) btn.disabled = false;
  }
}

async function saveEnhancedPhoto(mode) {
  const sel = document.getElementById('enhance-photo-select');
  const photoId = sel && sel.value;
  const st = document.getElementById('enh-status');
  if (!photoId) return;
  if (st) {
    st.style.color = 'var(--secondary)';
    st.textContent = mode === 'replace' ? 'Saving & replacing original...' : 'Saving enhanced copy...';
  }
  const res = await fetch(`/api/v1/photos/${encodeURIComponent(photoId)}/enhance`, {
    method: 'POST',
    headers: authHeaders(),
    body: JSON.stringify({ apply: true, mode, ...getEnhanceOptionsPayload() }),
  });
  const data = await res.json();
  if (!res.ok) {
    if (st) {
      st.style.color = 'var(--danger)';
      st.textContent = (data && (data.message || data.error)) || 'Save failed.';
    }
    return;
  }
  if (data.bootstrap) applyBootstrap(data.bootstrap);
  if (data.photo && sel) {
    populateEnhancePhotoSelect();
    sel.value = data.photo.id;
    onEnhancePhotoSelected();
  }
  if (st) {
    st.style.color = 'var(--success)';
    st.textContent = mode === 'replace'
      ? `Enhanced image saved to ${data.photo.accessionId}.`
      : `Saved new enhanced copy: ${data.photo.accessionId} — ${data.photo.title}.`;
  }
}
