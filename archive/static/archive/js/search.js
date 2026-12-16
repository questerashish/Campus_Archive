/* =====================================================================
   Universal search (sidebar → "Search Everything") + shared sort helpers.
   One query runs across Course Photographs, Event Photographs and the
   Documents Archive. Results page order: course photos (photo + names),
   then a carousel of event photos, then documents.
   ===================================================================== */

/* ---------- Shared sorting (also used by All Photos, Home results and Documents) ---------- */

const SORT_MONTHS = ['january', 'february', 'march', 'april', 'may', 'june', 'july', 'august', 'september', 'october', 'november', 'december'];

function itemCourseLabel(item) {
  return String(item.courseDesignation || item.courseName || '').trim();
}

function itemDateKey(item) {
  const y = Number(item.year) || 0;
  const m = SORT_MONTHS.indexOf(String(item.captureMonth || '').toLowerCase()) + 1;
  const d = /^\d{4}-\d{2}-\d{2}$/.test(item.captureDate || '') ? item.captureDate : '';
  return d || `${String(y).padStart(4, '0')}-${String(m).padStart(2, '0')}-00`;
}

const naturalCompare = (a, b) => String(a).localeCompare(String(b), undefined, { numeric: true, sensitivity: 'base' });

// Returns a new, sorted array. sort: '' (keep order) | newest | oldest | course | wing | title
function sortArchiveList(list, sort) {
  const arr = [...(list || [])];
  const title = (x) => x.title || '';
  const emptyLast = (va, vb) => (!va && vb ? 1 : va && !vb ? -1 : 0);
  switch (sort) {
    case 'newest':
      return arr.sort((a, b) => naturalCompare(itemDateKey(b), itemDateKey(a)) || naturalCompare(title(a), title(b)));
    case 'oldest':
      return arr.sort((a, b) => emptyLast(Number(a.year), Number(b.year)) || naturalCompare(itemDateKey(a), itemDateKey(b)) || naturalCompare(title(a), title(b)));
    case 'course':
      return arr.sort((a, b) => {
        const ca = itemCourseLabel(a);
        const cb = itemCourseLabel(b);
        return emptyLast(ca, cb) || naturalCompare(ca, cb) || naturalCompare(a.batchNumber || '', b.batchNumber || '') || naturalCompare(itemDateKey(b), itemDateKey(a));
      });
    case 'wing':
      return arr.sort((a, b) => emptyLast(a.wing, b.wing) || naturalCompare(a.wing || '', b.wing || '') || naturalCompare(itemCourseLabel(a), itemCourseLabel(b)) || naturalCompare(title(a), title(b)));
    case 'title':
      return arr.sort((a, b) => naturalCompare(title(a), title(b)));
    default:
      return arr;
  }
}

// Group label used for section headings when sorting by course / faculty / date.
function sortGroupLabel(item, sort) {
  if (sort === 'course') return itemCourseLabel(item) || 'No course recorded';
  if (sort === 'wing') return item.wing || 'No faculty / wing recorded';
  if (sort === 'newest' || sort === 'oldest') return item.year ? String(item.year) : 'Year not recorded';
  return '';
}

// Renders `pageItems` with a heading row whenever the group changes. `fullList` gives the group counts.
function renderWithGroupHeads(pageItems, fullList, sort, renderOne) {
  const grouped = ['course', 'wing', 'newest', 'oldest'].includes(sort);
  if (!grouped) return pageItems.map(renderOne).join('');
  const counts = new Map();
  (fullList || pageItems).forEach((it) => {
    const g = sortGroupLabel(it, sort);
    counts.set(g, (counts.get(g) || 0) + 1);
  });
  let last = null;
  return pageItems.map((it) => {
    const g = sortGroupLabel(it, sort);
    const head = g !== last
      ? `<div class="sort-group-head"><span>${escapeHtml(g)}</span><span class="sort-group-count">${counts.get(g) || 0}</span></div>`
      : '';
    last = g;
    return head + renderOne(it);
  }).join('');
}

/* ---------- Universal search ---------- */

const USEARCH = {
  scope: 'all',
  course: [],
  event: [],
  docs: [],
  coursePage: 1,
  docsPage: 1,
  timer: null,
  seq: 0,
  ready: false,
};
const USEARCH_COURSE_PER_PAGE = 8;
const USEARCH_DOCS_PER_PAGE = 10;

function usearchPhotoPool() {
  const isStaff = Boolean(STATE.authenticated && STATE.currentUser);
  return isStaff
    ? (STATE.allPhotos || STATE.photos || []).filter((p) => (p.status || 'published') !== 'trash')
    : (STATE.photos || []);
}

function openUniversalSearch() {
  populateUniversalFilters();
  if (!USEARCH.ready) {
    USEARCH.ready = true;
    try {
      const saved = localStorage.getItem('mcte_usearch_scope');
      if (saved) USEARCH.scope = saved;
    } catch (_) {}
    markUniversalScope();
  }
  runUniversalSearch();
  setTimeout(() => document.getElementById('usearch-q')?.focus(), 50);
}

function populateUniversalFilters() {
  const photos = usearchPhotoPool();
  const docs = STATE.documents || [];
  const fill = (id, allLabel, values) => {
    const el = document.getElementById(id);
    if (!el) return;
    const cur = el.value;
    el.innerHTML = `<option value="">${allLabel}</option>` + values.map((v) => `<option value="${escapeHtml(v)}">${escapeHtml(v)}</option>`).join('');
    if (cur && values.includes(cur)) el.value = cur;
  };
  const courses = [...new Set(photos.map(itemCourseLabel).concat(docs.map((d) => d.courseName)).filter(Boolean))].sort(naturalCompare);
  const wings = [...new Set(photos.map((p) => p.wing).concat(docs.map((d) => d.wing)).filter(Boolean))].sort(naturalCompare);
  const years = [...new Set(photos.map((p) => p.year).concat(docs.map((d) => d.year)).filter(Boolean).map(String))].sort((a, b) => b - a);
  fill('usearch-course', 'All Courses', courses);
  fill('usearch-wing', 'All Faculties / Wings', wings);
  fill('usearch-year', 'All Years', years);
}

function setUniversalScope(scope) {
  USEARCH.scope = scope;
  try { localStorage.setItem('mcte_usearch_scope', scope); } catch (_) {}
  markUniversalScope();
  renderUniversalResults();
}

function markUniversalScope() {
  document.querySelectorAll('.usearch-scope').forEach((b) => {
    const on = b.getAttribute('data-scope') === USEARCH.scope;
    b.classList.toggle('active', on);
    b.setAttribute('aria-checked', on ? 'true' : 'false');
  });
}

function scheduleUniversalSearch() {
  clearTimeout(USEARCH.timer);
  USEARCH.timer = setTimeout(runUniversalSearch, 250);
}

function clearUniversalSearch() {
  ['usearch-q', 'usearch-course', 'usearch-wing', 'usearch-year', 'usearch-sort'].forEach((id) => {
    const el = document.getElementById(id);
    if (el) el.value = '';
  });
  runUniversalSearch();
  document.getElementById('usearch-q')?.focus();
}

function universalFilterValues() {
  const v = (id) => (document.getElementById(id)?.value || '').trim();
  return { q: v('usearch-q'), course: v('usearch-course'), wing: v('usearch-wing'), year: v('usearch-year'), sort: v('usearch-sort') };
}

function photoMatchesUniversal(p, f) {
  if (f.course && itemCourseLabel(p) !== f.course && (p.courseName || '') !== f.course) return false;
  if (f.wing) {
    const inRoll = getPhotoRollEntries(p).some((e) => (e.faculty || '') === f.wing);
    if (p.wing !== f.wing && !inRoll) return false;
  }
  if (f.year && String(p.year || '') !== f.year) return false;
  if (!f.q) return true;
  // Every word must match somewhere (name, rank, course, caption, tags, people…).
  return f.q.toLowerCase().split(/\s+/).filter(Boolean).every((w) => matchesSearchQuery(p, w));
}

async function runUniversalSearch() {
  const f = universalFilterValues();
  const seq = ++USEARCH.seq;
  USEARCH.coursePage = 1;
  USEARCH.docsPage = 1;

  const hasQuery = Boolean(f.q || f.course || f.wing || f.year || f.sort);
  const pool = usearchPhotoPool().filter((p) => photoMatchesUniversal(p, f));
  const ordered = sortArchiveList(pool, f.sort);
  USEARCH.course = ordered.filter((p) => isCoursePhoto(p));
  USEARCH.event = ordered.filter((p) => !isCoursePhoto(p));
  USEARCH.docs = [];
  USEARCH.hasQuery = hasQuery;
  renderUniversalResults({ docsLoading: true });

  // Documents: server search (looks inside the text of every page/slide, not just titles).
  const params = new URLSearchParams();
  if (f.q) params.set('q', f.q);
  if (f.course) params.set('course', f.course);
  if (f.wing) params.set('wing', f.wing);
  if (f.year) params.set('year', f.year);
  params.set('status', 'published');
  params.set('semantic', 'false'); // keyword search while typing; no AI model load per keystroke
  let docs = [];
  try {
    const res = await fetch(`/api/v1/docs?${params.toString()}`, { headers: authHeaders() });
    if (res.ok) docs = ((await res.json()).documents || []).filter(isPublishedItem);
  } catch (_) {}
  if (seq !== USEARCH.seq) return; // a newer search started meanwhile
  USEARCH.docs = sortArchiveList(docs, f.sort);
  renderUniversalResults();
}

function renderUniversalResults(opts = {}) {
  const f = universalFilterValues();
  const scope = USEARCH.scope;
  const show = { course: scope === 'all' || scope === 'course', event: scope === 'all' || scope === 'event', docs: scope === 'all' || scope === 'docs' };
  const n = { course: USEARCH.course.length, event: USEARCH.event.length, docs: USEARCH.docs.length };

  // Scope buttons show live counts.
  const setCount = (key, val) => {
    const el = document.querySelector(`.usearch-count[data-count="${key}"]`);
    if (el) el.textContent = opts.docsLoading && (key === 'docs' || key === 'all') ? '…' : String(val);
  };
  setCount('course', n.course);
  setCount('event', n.event);
  setCount('docs', n.docs);
  setCount('all', n.course + n.event + n.docs);

  // Jump links to each visible section.
  const jump = document.getElementById('usearch-jump');
  if (jump) {
    const links = [
      ['course', 'Course Photographs', n.course],
      ['event', 'Event Photographs', n.event],
      ['docs', 'Documents', n.docs],
    ].filter(([k]) => show[k]);
    jump.innerHTML = links.length > 1
      ? links.map(([k, label, c]) => `<button type="button" class="usearch-jump-btn" onclick="document.getElementById('usearch-${k}-sec').scrollIntoView({behavior:'smooth',block:'start'})" ${c ? '' : 'disabled'}>${label} <strong>${opts.docsLoading && k === 'docs' ? '…' : c}</strong></button>`).join('')
      : '';
  }

  const status = document.getElementById('usearch-status');
  if (status) {
    const what = [f.q && `“${f.q}”`, f.course && `course ${f.course}`, f.wing, f.year].filter(Boolean).join(' • ');
    status.textContent = USEARCH.hasQuery
      ? `${opts.docsLoading ? 'Searching…' : `Found ${(show.course ? n.course : 0) + (show.event ? n.event : 0) + (show.docs ? n.docs : 0)} result(s)`}${what ? ` for ${what}` : ''}.`
      : 'Showing everything. Type a name or course, or pick a filter, to narrow it down.';
  }
  renderUniversalSuggestions();

  // 1. Course photographs — photo with the names row-wise below.
  const courseSec = document.getElementById('usearch-course-sec');
  courseSec.style.display = show.course ? '' : 'none';
  if (show.course) {
    document.getElementById('usearch-course-count').textContent = `(${n.course})`;
    const start = (USEARCH.coursePage - 1) * USEARCH_COURSE_PER_PAGE;
    const page = USEARCH.course.slice(start, start + USEARCH_COURSE_PER_PAGE);
    const ff = { q: (f.q || '').toLowerCase(), person: '' };
    document.getElementById('usearch-course-list').innerHTML = page.length
      ? renderWithGroupHeads(page, USEARCH.course, f.sort, (p) => renderSearchResultHtml(p, ff))
      : '<div class="meta-box usearch-empty">No course photographs matched.</div>';
    renderPagination('usearch-course-pagination', USEARCH.coursePage, n.course, USEARCH_COURSE_PER_PAGE, 'goUniversalCoursePage');
  }

  // 2. Event photographs — horizontal carousel.
  const eventSec = document.getElementById('usearch-event-sec');
  eventSec.style.display = show.event ? '' : 'none';
  if (show.event) {
    document.getElementById('usearch-event-count').textContent = `(${n.event})`;
    const strip = document.getElementById('usearch-event-strip');
    strip.innerHTML = n.event
      ? USEARCH.event.map((p) => {
        const meta = [p.category, [p.captureMonth, p.year].filter(Boolean).join(' ')].filter(Boolean).join(' • ');
        return `<button type="button" class="usearch-event-card" onclick="openPhotoLightbox('${escapeJsAttr(p.id)}')" title="${escapeHtml(p.title)}">
            <img src="${escapeHtml(safeImageUrl(p.imageUrl))}" alt="${escapeHtml(p.title)}" loading="lazy" />
            ${p.mediaType === 'video' ? `<span class="video-badge"><span class="material-symbols-outlined">play_arrow</span>${p.durationSec ? escapeHtml(formatDuration(p.durationSec)) : 'Video'}</span>` : ''}
            <span class="usearch-event-title">${typeof highlightTermsHtml === 'function' ? highlightTermsHtml(p.title || '', (f.q || '').split(/\s+/).filter(Boolean)) : escapeHtml(p.title)}</span>
            <span class="usearch-event-meta font-mono">${escapeHtml(meta)}</span>
          </button>`;
      }).join('')
      : '<div class="meta-box usearch-empty">No event photographs matched.</div>';
    strip.scrollLeft = 0;
    updateUniversalCarouselButtons();
  }

  // 3. Documents.
  const docsSec = document.getElementById('usearch-docs-sec');
  docsSec.style.display = show.docs ? '' : 'none';
  if (show.docs) {
    document.getElementById('usearch-docs-count').textContent = opts.docsLoading ? '(…)' : `(${n.docs})`;
    const list = document.getElementById('usearch-docs-list');
    if (opts.docsLoading && !n.docs) {
      list.innerHTML = '<div class="meta-box usearch-empty">Searching documents…</div>';
    } else {
      const start = (USEARCH.docsPage - 1) * USEARCH_DOCS_PER_PAGE;
      const page = USEARCH.docs.slice(start, start + USEARCH_DOCS_PER_PAGE);
      list.innerHTML = page.length
        ? renderWithGroupHeads(page, USEARCH.docs, f.sort, (d) => universalDocHtml(d, f))
        : '<div class="meta-box usearch-empty">No documents matched.</div>';
      renderPagination('usearch-docs-pagination', USEARCH.docsPage, n.docs, USEARCH_DOCS_PER_PAGE, 'goUniversalDocsPage');
    }
  }
}

function universalDocHtml(d, f) {
  const terms = (f.q || '').split(/\s+/).filter(Boolean);
  const hl = (s) => (typeof highlightTermsHtml === 'function' ? highlightTermsHtml(s || '', terms) : escapeHtml(s || ''));
  const meta = [d.docType, d.courseName, d.wing, [d.captureMonth, d.year].filter(Boolean).join(' ')].filter(Boolean).map(escapeHtml).join(' • ');
  const where = d.matchedChunkCount ? `<span class="tag-chip tag-chip-sm">found on ${d.matchedChunkCount} page/slide(s)</span>` : '';
  return `<article class="usearch-doc" onclick="openUniversalDoc('${escapeJsAttr(d.id)}')" tabindex="0" onkeydown="if(event.key==='Enter')openUniversalDoc('${escapeJsAttr(d.id)}')">
      <div class="usearch-doc-icon">${escapeHtml((d.fileExt || 'doc').toUpperCase())}</div>
      <div class="usearch-doc-body">
        <h3 class="font-serif">${hl(d.title)}</h3>
        <div class="font-mono usearch-doc-meta">${meta} ${where}</div>
        <p>${hl(d.snippet || d.summary || '')}</p>
      </div>
    </article>`;
}

function openUniversalDoc(docId) {
  // Previous/Next inside the viewer walks through these search results.
  if (typeof DOC_NAV_IDS !== 'undefined') DOC_NAV_IDS = USEARCH.docs.map((d) => d.id);
  openDocViewerModal(docId);
}

function goUniversalCoursePage(page) {
  USEARCH.coursePage = page;
  renderUniversalResults();
  document.getElementById('usearch-course-sec')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
}

function goUniversalDocsPage(page) {
  USEARCH.docsPage = page;
  renderUniversalResults();
  document.getElementById('usearch-docs-sec')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
}

function scrollUniversalCarousel(dir) {
  const strip = document.getElementById('usearch-event-strip');
  if (!strip) return;
  strip.scrollBy({ left: dir * Math.max(240, strip.clientWidth * 0.85), behavior: 'smooth' });
  setTimeout(updateUniversalCarouselButtons, 400);
}

function updateUniversalCarouselButtons() {
  const strip = document.getElementById('usearch-event-strip');
  if (!strip) return;
  const prev = document.querySelector('.usearch-car-btn.prev');
  const next = document.querySelector('.usearch-car-btn.next');
  if (prev) prev.disabled = strip.scrollLeft <= 4;
  if (next) next.disabled = strip.scrollLeft + strip.clientWidth >= strip.scrollWidth - 4;
}
document.addEventListener('scroll', (e) => {
  if (e.target && e.target.id === 'usearch-event-strip') updateUniversalCarouselButtons();
}, true);

// With nothing typed yet, offer the most-used courses as one-click searches.
function renderUniversalSuggestions() {
  const el = document.getElementById('usearch-suggest');
  if (!el) return;
  const f = universalFilterValues();
  if (f.q || f.course) { el.innerHTML = ''; return; }
  const counts = new Map();
  usearchPhotoPool().forEach((p) => {
    const c = itemCourseLabel(p);
    if (c) counts.set(c, (counts.get(c) || 0) + 1);
  });
  const top = [...counts.entries()].sort((a, b) => b[1] - a[1] || naturalCompare(a[0], b[0])).slice(0, 14);
  el.innerHTML = top.length
    ? `<span class="font-mono">Popular courses:</span> ${top.map(([c, k]) => `<button type="button" class="tag-chip usearch-chip" onclick="pickUniversalCourse('${escapeJsAttr(c)}')">${escapeHtml(c)} <span>${k}</span></button>`).join('')}`
    : '';
}

function pickUniversalCourse(course) {
  const sel = document.getElementById('usearch-course');
  if (sel) sel.value = course;
  runUniversalSearch();
}

/* Lightbox Previous/Next follows the section the photo came from. */
function universalNavIds(currentId) {
  if (!isViewActive('search')) return null;
  const c = USEARCH.course.map((p) => p.id);
  if (c.includes(currentId)) return c;
  const e = USEARCH.event.map((p) => p.id);
  if (e.includes(currentId)) return e;
  return null;
}

/* Year dropdown for All Photos / Home filters, built from the photos actually present. */
function populateYearFilter(prefix) {
  const el = document.getElementById(`${prefix}-year-filter`);
  if (!el) return;
  const pool = prefix === 'gallery' && STATE.authenticated && STATE.currentUser
    ? (STATE.allPhotos || []).filter((p) => p.status !== 'trash')
    : (STATE.photos || []);
  const years = [...new Set(pool.map((p) => p.year).filter(Boolean).map(String))].sort((a, b) => b - a);
  const sig = years.join(',');
  if (el.dataset.sig === sig) return;
  const cur = el.value;
  el.innerHTML = '<option value="">All Years</option>' + years.map((y) => `<option value="${escapeHtml(y)}">${escapeHtml(y)}</option>`).join('');
  el.dataset.sig = sig;
  if (cur && years.includes(cur)) el.value = cur;
}

/* Course boxes (upload / edit / documents) suggest the master Course tag list plus courses already used. */
document.addEventListener('focusin', (e) => {
  const ids = ['up-course-name', 'edit-course-name', 'doc-up-course', 'doc-edit-course'];
  const el = e.target;
  if (!el || !ids.includes(el.id)) return;
  let dl = document.getElementById('course-options');
  if (!dl) {
    dl = document.createElement('datalist');
    dl.id = 'course-options';
    document.body.appendChild(dl);
  }
  const values = [...new Set([
    ...getGroupOptions('course').map((t) => t.canonicalLabel),
    ...(STATE.allPhotos || STATE.photos || []).map((p) => p.courseDesignation || p.courseName),
    ...(STATE.allDocuments || STATE.documents || []).map((d) => d.courseName),
  ].filter(Boolean))].sort(naturalCompare);
  dl.innerHTML = values.map((v) => `<option value="${escapeHtml(v)}"></option>`).join('');
  el.setAttribute('list', 'course-options');
});
