let STATE = JSON.parse(document.getElementById('django-bootstrap-data').textContent);
let sessionToken = localStorage.getItem('mcte_cv_token') || '';
let uploadedDataUrl = '';
let selectedUploadMode = 'course';
let activeLightboxPhotoId = '';

const COURSE_CATEGORIES = new Set([
  'Course Portrait',
  'Laboratory & Instruction',
  'SATCOM & Engineering',
]);

const SECTION_STATE = {
  courses: { index: 0, autoplay: true, progress: 0, step: 2.0, zoom: 1 },
  events: { index: 0, autoplay: true, progress: 0, step: 1.75, zoom: 1 },
};

function toggleKioskRail(forceCollapse) {
  const collapsed =
    typeof forceCollapse === 'boolean'
      ? forceCollapse
      : !document.body.classList.contains('rail-collapsed');
  document.body.classList.toggle('rail-collapsed', collapsed);
}

function getCsrfCookie() {
  const m = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
  return m ? decodeURIComponent(m[1]) : '';
}

function authHeaders(isMultipart = false) {
  const h = isMultipart ? {} : { 'Content-Type': 'application/json' };
  if (sessionToken) h['Authorization'] = `Bearer ${sessionToken}`;
  const csrf = getCsrfCookie();
  if (csrf) h['X-CSRFToken'] = csrf;
  return h;
}

function escapeHtml(val) {
  return String(val ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function escapeJsAttr(val) {
  const jsSafe = String(val ?? '')
    .replace(/\\/g, '\\\\')
    .replace(/'/g, "\\'")
    .replace(/\r/g, '')
    .replace(/\n/g, ' ');
  return escapeHtml(jsSafe);
}

function safeImageUrl(url) {
  const u = String(url ?? '').trim();
  const low = u.toLowerCase();
  if (
    low.startsWith('/src/assets/') ||
    low.startsWith('/uploads/') ||
    low.startsWith('data:image/png;base64,') ||
    low.startsWith('data:image/jpeg;base64,') ||
    low.startsWith('data:image/jpg;base64,') ||
    low.startsWith('data:image/webp;base64,') ||
    low.startsWith('data:image/gif;base64,')
  ) {
    return u;
  }
  return '/src/assets/images/archive_campus_arch_1975_1796666730555.jpg';
}

function isCoursePhoto(photo) {
  const cat = (photo.category || '').trim();
  if (COURSE_CATEGORIES.has(cat)) return true;
  const lowerCat = cat.toLowerCase();
  return lowerCat.includes('course') || lowerCat.includes('lab');
}

// ---- Publish workflow: public views only ever see Published items ----
function isPublishedItem(item) {
  return !item || !item.status || item.status === 'published';
}

function splitPublishedContent() {
  const allP = Array.isArray(STATE.allPhotos) ? STATE.allPhotos : (STATE.photos || []);
  const allD = Array.isArray(STATE.allDocuments) ? STATE.allDocuments : (STATE.documents || []);
  STATE.allPhotos = allP;
  STATE.allDocuments = allD;
  STATE.photos = allP.filter(isPublishedItem);
  STATE.documents = allD.filter(isPublishedItem);
}

function findPhotoById(photoId) {
  return (STATE.allPhotos || STATE.photos || []).find((p) => p.id === photoId) || null;
}

function findDocById(docId) {
  return (STATE.allDocuments || STATE.documents || []).find((d) => d.id === docId) || null;
}

// ---- "Show When" field rules (MetadataFieldConfig.appliesToTypes) ----
function fieldAppliesTo(cfg, contentType) {
  const types = (cfg && cfg.appliesToTypes) || ['*'];
  return !types.length || types.includes('*') || !contentType || types.includes(contentType);
}

function currentUploadContentType() {
  return selectedUploadMode === 'event' ? 'event_photo' : 'course_photo';
}

function contentTypeForPrefix(prefix) {
  if (String(prefix).startsWith('doc')) return 'document';
  if (prefix === 'edit') {
    const cat = document.getElementById('edit-category')?.value || '';
    return isCoursePhoto({ category: cat }) ? 'course_photo' : 'event_photo';
  }
  return currentUploadContentType();
}

function personFieldsApply(contentType) {
  return (STATE.fieldConfigs || []).some(
    (f) => f.scope === 'person_cell' && f.visible && fieldAppliesTo(f, contentType)
  );
}

const FCC_EW_WING = 'Faculty of Combat Communication & Electronic Warfare (FCC&EW)';
function getDefaultWing() {
  return ((STATE.settings || {}).defaultWing || '').trim() || FCC_EW_WING;
}

function getPerPage(screen) {
  const user = STATE.currentUser;
  const own = user && user.screenOptions && user.screenOptions[screen];
  if (own && Number(own.perPage)) return Number(own.perPage);
  return Number((STATE.settings || {}).itemsPerPage) || 24;
}

function getSectionPhotos(section) {
  const all = STATE.photos || [];
  if (section === 'courses') {
    return all.filter(isCoursePhoto);
  }
  return all.filter((p) => !isCoursePhoto(p));
}

function openLoginModal() {
  document.getElementById('login-error').style.display = 'none';
  document.getElementById('login-gate').classList.remove('hidden');
}

function closeLoginModal() {
  document.getElementById('login-gate').classList.add('hidden');
}

function applyBootstrap(newBootstrap) {
  STATE = newBootstrap;
  splitPublishedContent();
  ['courses', 'events'].forEach((sec) => {
    const len = getSectionPhotos(sec).length;
    if (SECTION_STATE[sec].index >= len) SECTION_STATE[sec].index = 0;
  });

  const isAuth = Boolean(STATE.authenticated && STATE.currentUser);
  const isAdmin = isAuth && STATE.currentUser.role === 'admin';

  const userBadge = document.getElementById('session-user-badge');
  userBadge.textContent = isAuth
    ? `${STATE.currentUser.displayName} [${STATE.currentUser.roleLabel}]`
    : 'Visitor';

  document.getElementById('public-count-badge').textContent =
    `${(STATE.photos || []).length} Photos`;

  const docsCountEl = document.getElementById('docs-count-badge');
  if (docsCountEl) {
    docsCountEl.textContent = `${(STATE.documents || []).length} Documents`;
  }
  const docsVisWrap = document.getElementById('docs-filter-vis-wrap');
  if (docsVisWrap) {
    docsVisWrap.style.display = isAuth ? 'block' : 'none';
  }

  document.getElementById('nav-upload').style.display = isAuth ? 'flex' : 'none';
  const navManage = document.getElementById('nav-manage');
  if (navManage) navManage.style.display = isAuth ? 'flex' : 'none';
  document.getElementById('nav-taxonomy').style.display = isAuth ? 'flex' : 'none';
  document.getElementById('nav-ai').style.display = isAuth ? 'flex' : 'none';
  document.getElementById('nav-schema').style.display = isAdmin ? 'flex' : 'none';
  document.getElementById('nav-users').style.display = isAdmin ? 'flex' : 'none';
  const navEnhance = document.getElementById('nav-enhance');
  if (navEnhance) navEnhance.style.display = isAdmin ? 'flex' : 'none';
  const navSettings = document.getElementById('nav-settings');
  if (navSettings) navSettings.style.display = isAdmin ? 'flex' : 'none';
  document.querySelectorAll('.admin-only-btn').forEach((el) => {
    el.style.display = isAdmin ? 'inline-flex' : 'none';
  });
  document.getElementById('rail-djadmin-btn').style.display = isAuth ? 'flex' : 'none';
  document.getElementById('rail-login-btn').style.display = isAuth ? 'none' : 'flex';
  document.getElementById('rail-logout-btn').style.display = isAuth ? 'flex' : 'none';

  document.getElementById('landing-signin-btn').style.display = isAuth ? 'none' : 'inline-flex';
  document.getElementById('landing-signout-btn').style.display = isAuth ? 'inline-flex' : 'none';

  document.querySelectorAll('.staff-only-btn').forEach((el) => {
    el.style.display = isAuth ? 'inline-flex' : 'none';
  });
  const faceOn = Boolean(isAuth && isFaceRecognitionEnabled());
  document.querySelectorAll('.face-enabled-btn').forEach((el) => {
    el.style.display = faceOn ? 'inline-flex' : 'none';
  });

  if (isAuth) {
    closeLoginModal();
  }

  populateCategoryAndTagSelects();
  populateDocsFilterSelects();
  if (typeof populateManageFilters === 'function') populateManageFilters();
  applyDynamicFieldConfigs();
  renderCustomFields('up', collectCustomFields('up'));
  if (typeof renderTagBuilder === 'function') renderTagBuilder('up');
  renderRollEditor('up');
  renderSectionCarousel('courses');
  renderSectionCarousel('events');
  applyLandingFilters();
  renderGalleryGrid();
  renderDocsGrid();
  if (typeof renderManagePanel === 'function') renderManagePanel();
  renderTaxonomyLists();
  renderSchemaPanel();
  renderUsersList();
  renderAiGatewayPanel();
  if (typeof renderEnhancePanel === 'function') renderEnhancePanel();
  if (typeof renderCurationUI === 'function') renderCurationUI();
}

const OTHER_SENTINEL = '__OTHER__';

function getGroupLabel(groupKey) {
  const grp = (STATE.tagGroups || []).find((g) => g.key === groupKey);
  return grp ? grp.label : groupKey;
}

function getGroupOptions(groupKey, filterRole = '') {
  const tags = (STATE.tags || []).filter((t) => {
    const gKey = t.groupKey || t.namespace || 'subject';
    if (gKey !== groupKey) return false;
    if (filterRole && t.appliesToRole) {
      return t.appliesToRole.toLowerCase() === String(filterRole).toLowerCase();
    }
    return true;
  });
  return tags;
}

function buildGroupOptionsHtml(
  groupKey,
  selectedVal = '',
  { filterRole = '', includeBlank = false, blankLabel = 'Select...', allowOther = true } = {}
) {
  const opts = getGroupOptions(groupKey, filterRole);
  const labels = opts.map((t) => t.canonicalLabel);
  let html = includeBlank ? `<option value="">${escapeHtml(blankLabel)}</option>` : '';
  html += labels
    .map(
      (lbl) =>
        `<option value="${escapeHtml(lbl)}" ${lbl === selectedVal ? 'selected' : ''}>${escapeHtml(lbl)}</option>`
    )
    .join('');
  if (selectedVal && !labels.includes(selectedVal)) {
    html += `<option value="${escapeHtml(selectedVal)}" selected>${escapeHtml(selectedVal)}</option>`;
  }
  if (allowOther) {
    html += `<option value="${OTHER_SENTINEL}">+ Other (Add New)...</option>`;
  }
  return html;
}

async function promptAndSaveGroupTag(groupKey, labelHint, appliesToRole = '') {
  const entered = window.prompt(
    `Enter new ${labelHint}${appliesToRole ? ` (for ${appliesToRole})` : ''} — it will be saved and shown in dropdowns from next time:`
  );
  const label = (entered || '').trim();
  if (!label) return '';
  const res = await fetch('/api/v1/tags', {
    method: 'POST',
    headers: authHeaders(),
    body: JSON.stringify({
      canonicalLabel: label,
      groupKey,
      appliesToRole,
      synonyms: [],
    }),
  });
  const data = await res.json();
  if (res.ok && data.bootstrap) {
    applyBootstrap(data.bootstrap);
    return (data.tag && data.tag.canonicalLabel) || label;
  }
  window.alert((data && (data.message || data.error)) || 'Could not save new option.');
  return '';
}

async function handleGroupSelectOther(groupKey, selectId, val, appliesToRole = '') {
  if (val !== OTHER_SENTINEL) return;
  const el = document.getElementById(selectId);
  const saved = await promptAndSaveGroupTag(groupKey, getGroupLabel(groupKey), appliesToRole);
  if (el) {
    el.value = saved || '';
  }
}

async function handleCategoryOther(selectId, val) {
  if (val !== OTHER_SENTINEL) return;
  const el = document.getElementById(selectId);
  const entered = window.prompt('Enter new Photo Category name (saved for future dropdowns):');
  const name = (entered || '').trim();
  if (!name) {
    if (el) el.value = (STATE.categories && STATE.categories[0] && STATE.categories[0].name) || '';
    return;
  }
  const code = name.toUpperCase().replace(/[^A-Z0-9]+/g, '_').replace(/^_+|_+$/g, '').slice(0, 24) || 'CUSTOM';
  const res = await fetch('/api/v1/categories', {
    method: 'POST',
    headers: authHeaders(),
    body: JSON.stringify({ name, code, wing: getDefaultWing(), description: '' }),
  });
  const data = await res.json();
  if (res.ok && data.bootstrap) {
    applyBootstrap(data.bootstrap);
    if (el) el.value = (data.category && data.category.name) || name;
  } else {
    window.alert((data && (data.message || data.error)) || 'Could not add category.');
    if (el) el.value = '';
  }
}

function isFieldVisible(scope, fieldKey, fallback = true) {
  const cfg = (STATE.fieldConfigs || []).find((f) => f.scope === scope && f.fieldKey === fieldKey);
  return cfg ? Boolean(cfg.visible) : fallback;
}

function applyDynamicFieldConfigs() {
  const configs = STATE.fieldConfigs || [];
  const isEventUpload = selectedUploadMode === 'event';
  const ct = currentUploadContentType();
  document.querySelectorAll('[data-event-only="true"]').forEach((wrap) => {
    wrap.style.display = isEventUpload ? '' : 'none';
  });
  const titleLbl = document.getElementById('up-title-label');
  const titleInput = document.getElementById('up-title');
  if (titleLbl) titleLbl.textContent = isEventUpload ? 'Event Name *' : 'Photo Title *';
  if (titleInput) titleInput.placeholder = isEventUpload ? 'Event name' : 'Photo title';
  const courseLbl = document.getElementById('up-course-label');
  const courseInput = document.getElementById('up-course-name');
  if (courseLbl) courseLbl.textContent = isEventUpload ? 'Course Name' : 'Course';
  if (courseInput) courseInput.placeholder = isEventUpload ? 'Course name (e.g. RC 75)' : 'Course (e.g. RC 75)';
  const rollPanel = document.getElementById('up-named-roll-panel');
  if (rollPanel) rollPanel.style.display = personFieldsApply(ct) ? '' : 'none';

  document.querySelectorAll('#upload-photo-form [data-field-scope="photo"][data-field-key]').forEach((wrap) => {
    const key = wrap.getAttribute('data-field-key');
    const cfg = configs.find((f) => f.scope === 'photo' && f.fieldKey === key);
    if (!cfg) return;
    const isVis = Boolean(cfg.visible) && fieldAppliesTo(cfg, ct);
    wrap.style.display = isVis ? '' : 'none';
    const ctrl = wrap.querySelector('input, select, textarea');
    if (ctrl) {
      ctrl.required = Boolean(isVis && cfg.required);
    }
  });
}

/** True when the named core field should be shown/saved for a content type. */
function isCoreFieldActive(fieldKey, contentType) {
  const cfg = (STATE.fieldConfigs || []).find((f) => f.scope === 'photo' && f.fieldKey === fieldKey);
  if (!cfg) return true;
  return Boolean(cfg.visible) && fieldAppliesTo(cfg, contentType);
}

function collectCustomFields(prefix) {
  const container = document.getElementById(`${prefix}-custom-fields-grid`);
  if (!container) return {};
  const result = {};
  container.querySelectorAll('[data-custom-field]').forEach((el) => {
    const key = el.getAttribute('data-custom-field');
    const val = (el.value || '').trim();
    if (key && val) result[key] = val;
  });
  return result;
}

async function handleCustomFieldSelectOther(groupKey, elId) {
  const el = document.getElementById(elId);
  if (!el || el.value !== OTHER_SENTINEL) return;
  const saved = await promptAndSaveGroupTag(groupKey, getGroupLabel(groupKey));
  el.value = saved || '';
}

function renderCustomFields(prefix, customValues = {}) {
  const container = document.getElementById(`${prefix}-custom-fields-grid`);
  if (!container) return;
  const ct = contentTypeForPrefix(prefix);
  const fields = (STATE.fieldConfigs || []).filter(
    (f) => f.scope === 'photo' && !f.isCore && f.visible && fieldAppliesTo(f, ct)
  );
  container.style.display = fields.length ? 'grid' : 'none';
  container.innerHTML = fields
    .map((cfg) => {
      const val = (customValues && customValues[cfg.fieldKey]) || '';
      const id = `${prefix}-cf-${cfg.fieldKey}`;
      const reqAttr = cfg.required ? 'required' : '';
      let control = '';
      if (cfg.fieldType === 'dropdown_with_other' && cfg.tagGroupKey) {
        const opts = buildGroupOptionsHtml(cfg.tagGroupKey, val, {
          includeBlank: true,
          blankLabel: `Select ${cfg.label}...`,
          allowOther: true,
        });
        control = `<select id="${id}" data-custom-field="${escapeHtml(cfg.fieldKey)}" class="select-control" ${reqAttr} onchange="handleCustomFieldSelectOther('${escapeHtml(cfg.tagGroupKey)}', '${id}')">${opts}</select>`;
      } else if (cfg.fieldType === 'textarea') {
        control = `<textarea id="${id}" data-custom-field="${escapeHtml(cfg.fieldKey)}" rows="2" class="textarea-control" placeholder="${escapeHtml(cfg.placeholder || '')}" ${reqAttr}>${escapeHtml(val)}</textarea>`;
      } else {
        const t = cfg.fieldType === 'number' ? 'number' : 'text';
        control = `<input id="${id}" type="${t}" data-custom-field="${escapeHtml(cfg.fieldKey)}" class="input-control" value="${escapeHtml(val)}" placeholder="${escapeHtml(cfg.placeholder || '')}" ${reqAttr} />`;
      }
      return `
        <div>
          <label class="meta-label" for="${id}">${escapeHtml(cfg.label)}${cfg.required ? ' *' : ''}</label>
          ${control}
        </div>
      `;
    })
    .join('');
}

function fillDemoLogin(username, password) {
  document.getElementById('login-username').value = username;
  document.getElementById('login-password').value = password;
  document.getElementById('login-error').style.display = 'none';
}

async function submitLoginForm(e) {
  e.preventDefault();
  const username = document.getElementById('login-username').value.trim();
  const password = document.getElementById('login-password').value;
  const errEl = document.getElementById('login-error');
  errEl.style.display = 'none';

  const res = await fetch('/api/v1/auth/login', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username, password }),
  });
  const data = await res.json();
  if (!res.ok) {
    errEl.textContent = data.message || data.error || 'Invalid credentials.';
    errEl.style.display = 'block';
    return;
  }
  sessionToken = data.sessionToken;
  localStorage.setItem('mcte_cv_token', sessionToken);
  applyBootstrap(data.bootstrap);
}

async function logoutSession() {
  await fetch('/api/v1/auth/logout', {
    method: 'POST',
    headers: authHeaders(),
  });
  sessionToken = '';
  localStorage.removeItem('mcte_cv_token');
  STATE.authenticated = false;
  STATE.currentUser = null;
  // Drop staff-only / unpublished content from memory before re-rendering the kiosk.
  STATE.allPhotos = (STATE.allPhotos || []).filter(isPublishedItem);
  STATE.allDocuments = (STATE.allDocuments || []).filter(
    (d) => isPublishedItem(d) && d.visibility !== 'staff_only'
  );
  STATE.tagUsage = {};
  applyBootstrap(STATE);
  switchView('carousel');
}

function switchView(viewName) {
  if (['upload', 'manage', 'taxonomy', 'ai', 'schema', 'users', 'enhance', 'settings'].includes(viewName) && (!STATE.authenticated || !STATE.currentUser)) {
    openLoginModal();
    return;
  }
  if (['users', 'schema', 'enhance', 'settings'].includes(viewName) && STATE.currentUser.role !== 'admin') {
    return;
  }
  ['carousel', 'search', 'archive', 'docs', 'upload', 'manage', 'taxonomy', 'ai', 'schema', 'users', 'enhance', 'settings'].forEach((v) => {
    const panel = document.getElementById(`view-${v}`);
    const btn = document.getElementById(`nav-${v}`);
    if (panel) panel.classList.toggle('active', v === viewName);
    if (btn) btn.classList.toggle('active', v === viewName);
  });
  if (viewName === 'taxonomy' && typeof loadPeopleDb === 'function') loadPeopleDb();
  if (viewName === 'search' && typeof openUniversalSearch === 'function') openUniversalSearch();
  if (viewName === 'archive') {
    if (typeof clearGalleryFilters === 'function') {
      clearGalleryFilters();
    } else {
      renderGalleryGrid();
    }
  }
  if (viewName === 'docs') {
    ['docs-search-input', 'docs-filter-type', 'docs-filter-wing', 'docs-filter-month', 'docs-filter-year', 'docs-filter-tag', 'docs-filter-vis', 'docs-filter-course', 'docs-sort'].forEach((id) => {
      const el = document.getElementById(id);
      if (el) el.value = '';
    });
    populateDocsFilterSelects();
    renderDocsGrid();
  }
  if (viewName === 'manage' && typeof renderManagePanel === 'function') {
    populateManageFilters();
    renderManagePanel();
  }
  if (viewName === 'upload') {
    chooseUploadMode(selectedUploadMode, false);
  }
  if (viewName === 'ai') {
    renderAiGatewayPanel();
  }
  if (viewName === 'enhance' && typeof renderEnhancePanel === 'function') {
    renderEnhancePanel();
  }
  if (viewName === 'settings' && typeof renderSettingsPanel === 'function') {
    renderSettingsPanel(true);
  }
}

let GALLERY_PAGE = 1;
let GALLERY_FILTER_KEY = '';
let GALLERY_NAV_IDS = [];

function renderGalleryGrid() {
  const grid = document.getElementById('gallery-grid');
  const f = getFilterValues('gallery');
  // Visitors see Published only; signed-in staff see every photo (drafts too, never Trash).
  const isStaff = Boolean(STATE.authenticated && STATE.currentUser);
  if (typeof ensureGalleryStatusFilter === 'function') ensureGalleryStatusFilter(isStaff);
  if (typeof populateYearFilter === 'function') populateYearFilter('gallery');
  const statusWanted = isStaff ? (document.getElementById('gallery-status-filter')?.value || '') : 'published';
  f.status = statusWanted;
  const source = isStaff
    ? (STATE.allPhotos || STATE.photos || []).filter((p) => (p.status || 'published') !== 'trash')
    : (STATE.photos || []);
  const filtered = sortArchiveList(source
    .filter((item) => !statusWanted || (item.status || 'published') === statusWanted)
    .filter((item) => photoMatchesFilters(item, f)), f.sort);
  GALLERY_NAV_IDS = filtered.map((p) => p.id);

  const key = JSON.stringify(f);
  if (key !== GALLERY_FILTER_KEY) {
    GALLERY_FILTER_KEY = key;
    GALLERY_PAGE = 1;
  }
  const perPage = getPerPage('gallery');
  const pages = Math.max(1, Math.ceil(filtered.length / perPage));
  GALLERY_PAGE = Math.min(Math.max(1, GALLERY_PAGE), pages);
  const pageItems = filtered.slice((GALLERY_PAGE - 1) * perPage, GALLERY_PAGE * perPage);

  // While searching (text or person filter) show each match as photo + names below, row-wise.
  const searching = Boolean(f.q || f.person);
  grid.className = searching ? 'search-result-list' : 'card-grid';
  grid.innerHTML = pageItems.length
    ? renderWithGroupHeads(pageItems, filtered, f.sort, (p) => (searching ? renderSearchResultHtml(p, f) : renderPhotoCardHtml(p)))
    : '<div class="meta-box" style="grid-column:1/-1;padding:24px;">No photographs matched your filters. Try clearing filters or upload a new photograph.</div>';
  if (typeof renderPagination === 'function') {
    renderPagination('gallery-pagination', GALLERY_PAGE, filtered.length, perPage, 'goGalleryPage');
  }
}

function goGalleryPage(page) {
  GALLERY_PAGE = page;
  renderGalleryGrid();
  document.getElementById('view-archive')?.scrollTo?.({ top: 0, behavior: 'smooth' });
}

document.addEventListener('click', (e) => {
  if (!e.target.closest('.filter-search-wrap')) {
    document.querySelectorAll('.search-suggestions-dropdown.open').forEach((el) => {
      el.classList.remove('open');
    });
  }
});

document.addEventListener('keydown', (e) => {
  const lightboxOpen = document.getElementById('photo-lightbox-modal')?.classList.contains('open');
  const typing = /^(INPUT|TEXTAREA|SELECT)$/.test((e.target && e.target.tagName) || '');
  if (lightboxOpen && !typing && (e.key === 'ArrowLeft' || e.key === 'ArrowRight') && typeof stepLightbox === 'function') {
    e.preventDefault();
    stepLightbox(e.key === 'ArrowLeft' ? -1 : 1);
    return;
  }
  if (e.key === 'Escape') {
    closePhotoLightbox();
    closeLoginModal();
    closeEditPhotoModal();
    closeFaceTaggingModal();
    closeDocViewerModal();
  }
});


/* ---- Survive a server restart during long jobs (bulk upload) ----
   A restart makes the gateway answer 502 DJANGO_SERVER_STARTING, or the connection fails outright.
   Wait and retry (about 3 minutes in total) instead of failing the item. `onWait(msg)` shows progress. */
const SERVER_RETRY_DELAYS = [2, 3, 5, 5, 10, 10, 15, 15, 20, 20, 30, 30, 30];

async function fetchWithServerRetry(url, opts = {}, onWait = null) {
  for (let attempt = 0; ; attempt += 1) {
    let transient = '';
    try {
      const res = await fetch(url, opts);
      if (![502, 503, 504].includes(res.status)) return res;
      transient = `server is restarting (HTTP ${res.status})`;
      if (attempt >= SERVER_RETRY_DELAYS.length) return res;
    } catch (err) {
      transient = 'server not reachable';
      if (attempt >= SERVER_RETRY_DELAYS.length) throw err;
    }
    const wait = SERVER_RETRY_DELAYS[attempt];
    if (onWait) onWait(`Waiting for the server (${transient}) — retrying in ${wait}s…`);
    await new Promise((r) => setTimeout(r, wait * 1000));
  }
}
