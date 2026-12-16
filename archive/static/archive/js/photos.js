function populateCategoryAndTagSelects() {
  const cats = STATE.categories || [];
  const tags = STATE.tags || [];
  const groups = STATE.tagGroups || [];

  const catFilterOpts = '<option value="">All Categories</option>' +
    cats.map((c) => `<option value="${escapeHtml(c.name)}">${escapeHtml(c.name)}</option>`).join('');
  const tagOpts = '<option value="">All Tags</option>' +
    tags.map((t) => `<option value="${escapeHtml(t.canonicalLabel)}">${escapeHtml(t.canonicalLabel)}</option>`).join('');

  ['landing-category-filter', 'gallery-category-filter'].forEach((id) => {
    const el = document.getElementById(id);
    if (!el) return;
    const cur = el.value;
    el.innerHTML = catFilterOpts;
    el.value = cur;
  });

  ['landing-tag-filter', 'gallery-tag-filter'].forEach((id) => {
    const el = document.getElementById(id);
    if (!el) return;
    const cur = el.value;
    el.innerHTML = tagOpts;
    el.value = cur;
  });

  const orderedCats = typeof categoryTreeOrder === 'function' ? categoryTreeOrder() : cats.map((c) => ({ cat: c, depth: 0 }));
  const catFormOpts =
    orderedCats
      .map(({ cat: c, depth }) => `<option value="${escapeHtml(c.name)}">${'— '.repeat(depth)}${escapeHtml(c.name)}</option>`)
      .join('') +
    `<option value="${OTHER_SENTINEL}">+ Other (Add New Category)...</option>`;

  ['up-category', 'edit-category'].forEach((id) => {
    const el = document.getElementById(id);
    if (!el) return;
    const cur = el.value;
    el.innerHTML = catFormOpts;
    if (cur && cur !== OTHER_SENTINEL) el.value = cur;
  });

  const wingOpts = buildGroupOptionsHtml('wing', '', { allowOther: true });
  ['up-wing', 'edit-wing'].forEach((id) => {
    const el = document.getElementById(id);
    if (!el) return;
    const cur = el.value;
    el.innerHTML = wingOpts;
    if (cur && cur !== OTHER_SENTINEL) {
      if (![...el.options].some((o) => o.value === cur)) {
        el.insertBefore(new Option(cur, cur, true, true), el.lastElementChild);
      }
      el.value = cur;
    }
  });

  refreshFilterDropdowns('landing');
  refreshFilterDropdowns('gallery');

  ['cat-wing', 'mgr-dept'].forEach((id) => {
    const el = document.getElementById(id);
    if (!el) return;
    const cur = el.value;
    el.innerHTML = buildGroupOptionsHtml('wing', cur, { allowOther: false });
  });

  const tagGroupEl = document.getElementById('tag-group');
  if (tagGroupEl) {
    const curG = tagGroupEl.value || 'appointment';
    tagGroupEl.innerHTML = groups
      .map((g) => `<option value="${escapeHtml(g.key)}">${escapeHtml(g.label)} (${escapeHtml(g.scope)})</option>`)
      .join('');
    tagGroupEl.value = groups.some((g) => g.key === curG) ? curG : (groups[0] ? groups[0].key : 'subject');
  }

  const fcGroupEl = document.getElementById('fc-group');
  if (fcGroupEl) {
    const curFg = fcGroupEl.value;
    fcGroupEl.innerHTML =
      '<option value="">None</option>' +
      groups.map((g) => `<option value="${escapeHtml(g.key)}">${escapeHtml(g.label)}</option>`).join('');
    fcGroupEl.value = curFg;
  }
}

function renderSectionCarousel(section) {
  const list = getSectionPhotos(section);
  const img = document.getElementById(`${section}-hero-img`);
  const backdrop = img ? img.closest('.carousel-backdrop') : null;
  const strip = document.getElementById(`${section}-thumbs`);
  const tagsEl = document.getElementById(`${section}-tags`);
  const labelPrefix = section === 'courses' ? 'COURSE' : 'EVENT';

  if (!list.length) {
    if (backdrop) backdrop.style.display = 'none';
    img.style.display = 'none';
    img.src = '';
    document.getElementById(`${section}-counter`).textContent = `${labelPrefix} 0 / 0`;
    document.getElementById(`${section}-accession`).textContent = '—';
    if (section === 'courses') {
      document.getElementById('courses-designation').textContent = 'No uploads yet';
      document.getElementById('courses-kicker').textContent = 'COURSES';
      document.getElementById('courses-title').textContent = 'No course photos yet';
    } else {
      document.getElementById('events-category').textContent = 'No uploads yet';
      document.getElementById('events-kicker').textContent = 'EVENTS';
      document.getElementById('events-title').textContent = 'No event photos yet';
    }
    document.getElementById(`${section}-caption`).textContent = '';
    if (section === 'courses') { const nm = document.getElementById('courses-names'); if (nm) nm.innerHTML = ''; }
    tagsEl.innerHTML = '';
    strip.innerHTML = '';
    return;
  }

  if (backdrop) backdrop.style.display = 'flex';
  const st = SECTION_STATE[section];
  if (st.index >= list.length) st.index = 0;
  const p = list[st.index] || list[0];

  img.style.display = 'block';
  img.src = p.imageUrl;
  img.alt = p.title;
  applySectionZoom(section);
  if (typeof markCarouselVideo === 'function') markCarouselVideo(section, p);

  document.getElementById(`${section}-counter`).textContent = `${labelPrefix} ${st.index + 1} / ${list.length}`;
  document.getElementById(`${section}-accession`).textContent = p.accessionId;
  if (section === 'courses') {
    // Course plaque: one centred line with the course, then only the names, row by row.
    document.getElementById('courses-designation').textContent = p.courseDesignation || p.category;
    document.getElementById('courses-kicker').textContent = '';
    document.getElementById('courses-caption').textContent = '';
    const namesHtml = typeof rollCaptionHtml === 'function' ? rollCaptionHtml(p.namedRoll || {}, [], { dark: true }) : '';
    const namesEl = document.getElementById('courses-names');
    if (namesEl) namesEl.innerHTML = namesHtml;
    else document.getElementById('courses-caption').textContent = p.caption || '';
  } else {
    document.getElementById('events-category').textContent = p.category;
    const coursePart = p.courseName || p.courseDesignation || '';
    const datePart = [p.captureMonth, p.year].filter(Boolean).join(' ');
    document.getElementById('events-kicker').textContent =
      [p.category, coursePart, datePart].filter(Boolean).join(' • ');
    document.getElementById('events-caption').textContent = '';
  }
  document.getElementById(`${section}-title`).textContent = section === 'courses'
    ? (p.courseDesignation || [p.courseName, p.batchNumber].filter(Boolean).join(' ') || p.title)
    : p.title;

  tagsEl.innerHTML = section === 'courses' ? '' : (p.tags || [])
    .map(
      (t) => `<button type="button" class="glass-pill font-mono" style="padding:4px 10px;font-size:11px;cursor:pointer;" onclick="filterLandingByTag('${escapeJsAttr(t)}')">#${escapeHtml(t)}</button>`
    )
    .join('');

  strip.innerHTML = list
    .map(
      (item, idx) => `
      <button
        type="button"
        class="thumb-item ${idx === st.index ? 'active' : ''}"
        onclick="selectSectionPlate('${section}', ${idx})"
        title="${escapeHtml(item.accessionId)} — ${escapeHtml(item.title)}"
      >
        <img
          src="${escapeHtml(safeImageUrl(item.imageUrl))}"
          alt="${escapeHtml(item.title)}"
        />
      </button>`
    )
    .join('');
}

function applySectionZoom(section) {
  const st = SECTION_STATE[section];
  if (!st) return;
  const zoom = Number(st.zoom || 1);
  const img = document.getElementById(`${section}-hero-img`);
  const lbl = document.getElementById(`${section}-zoom-label`);
  const backdrop = img ? img.closest('.carousel-backdrop') : null;
  if (lbl) lbl.textContent = `${Math.round(zoom * 100)}%`;
  if (!img) return;
  if (Math.abs(zoom - 1) < 0.01) {
    img.style.width = '100%';
    img.style.height = '100%';
    img.style.maxWidth = '100%';
    img.style.maxHeight = '100%';
    if (backdrop) {
      backdrop.scrollTop = 0;
      backdrop.scrollLeft = 0;
      backdrop.style.cursor = 'pointer';
    }
  } else {
    const pct = `${Math.round(zoom * 100)}%`;
    img.style.width = pct;
    img.style.height = pct;
    img.style.maxWidth = zoom > 1 ? 'none' : '100%';
    img.style.maxHeight = zoom > 1 ? 'none' : '100%';
    if (backdrop) {
      backdrop.style.cursor = zoom > 1 ? 'grab' : 'pointer';
    }
  }
}

function zoomSectionPlate(section, delta) {
  const st = SECTION_STATE[section];
  if (!st) return;
  const next = Math.min(3.0, Math.max(0.5, Math.round(((st.zoom || 1) + delta) * 100) / 100));
  st.zoom = next;
  applySectionZoom(section);
}

function resetSectionZoom(section) {
  const st = SECTION_STATE[section];
  if (!st) return;
  st.zoom = 1;
  applySectionZoom(section);
}

function handleCarouselBackdropClick(section) {
  const st = SECTION_STATE[section];
  if (st && Number(st.zoom || 1) > 1.01) return;
  openFullscreenViewer(section);
}

function selectSectionPlate(section, idx) {
  const list = getSectionPhotos(section);
  if (!list.length) return;
  const st = SECTION_STATE[section];
  st.index = (idx + list.length) % list.length;
  st.progress = 0;
  st.zoom = 1;
  document.getElementById(`${section}-progress`).style.width = '0%';
  renderSectionCarousel(section);
}

function nextSectionPlate(section) {
  selectSectionPlate(section, SECTION_STATE[section].index + 1);
}

function prevSectionPlate(section) {
  selectSectionPlate(section, SECTION_STATE[section].index - 1);
}

function toggleSectionAutoplay(section) {
  const st = SECTION_STATE[section];
  st.autoplay = !st.autoplay;
  document.getElementById(`${section}-play-icon`).textContent = st.autoplay ? 'pause' : 'play_arrow';
  document.getElementById(`${section}-play-label`).textContent = st.autoplay ? 'Running' : 'Paused';
}

function attachCarouselSwipe(section) {
  const el = document.getElementById(`${section}-carousel`);
  if (!el) return;
  let startX = 0;
  let startY = 0;
  el.addEventListener('touchstart', (ev) => {
    if (!ev.touches || !ev.touches.length) return;
    startX = ev.touches[0].clientX;
    startY = ev.touches[0].clientY;
  }, { passive: true });
  el.addEventListener('touchend', (ev) => {
    if (!ev.changedTouches || !ev.changedTouches.length) return;
    const dx = ev.changedTouches[0].clientX - startX;
    const dy = ev.changedTouches[0].clientY - startY;
    if (Math.abs(dx) > 45 && Math.abs(dx) > Math.abs(dy) * 1.2) {
      if (dx < 0) nextSectionPlate(section);
      else prevSectionPlate(section);
    }
  }, { passive: true });
}
attachCarouselSwipe('courses');
attachCarouselSwipe('events');

setInterval(() => {
  const landingActive = document.getElementById('view-carousel').classList.contains('active');
  if (!landingActive) return;
  ['courses', 'events'].forEach((sec) => {
    const st = SECTION_STATE[sec];
    const list = getSectionPhotos(sec);
    if (!st.autoplay || list.length <= 1) return;
    st.progress += st.step;
    if (st.progress >= 100) {
      st.progress = 0;
      nextSectionPlate(sec);
    } else {
      document.getElementById(`${sec}-progress`).style.width = `${st.progress}%`;
    }
  });
}, 100);

function getPhotoRollEntries(item) {
  const roll = (item && item.namedRoll) || {};
  return [
    ...normalizeEntryList(roll.sitting, 'Student'),
    ...normalizeEntryList(roll.standing1, 'Student'),
    ...normalizeEntryList(roll.standing2, 'Student'),
  ];
}

function buildArchiveDirectory() {
  const peopleMap = new Map();
  const coursesMap = new Map();
  const wingFacMap = new Map();
  const roleMap = new Map();
  const apptMap = new Map();
  const tagMap = new Map();

  (STATE.tags || []).forEach((t) => {
    const gKey = t.groupKey || t.namespace || 'subject';
    if (gKey === 'wing' || gKey === 'faculty') {
      if (!wingFacMap.has(t.canonicalLabel)) wingFacMap.set(t.canonicalLabel, new Set());
    } else if (gKey === 'person_role') {
      if (!roleMap.has(t.canonicalLabel)) roleMap.set(t.canonicalLabel, new Set());
    } else if (gKey === 'appointment') {
      if (!apptMap.has(t.canonicalLabel)) apptMap.set(t.canonicalLabel, new Set());
    } else {
      if (!tagMap.has(t.canonicalLabel)) tagMap.set(t.canonicalLabel, new Set());
    }
  });

  (STATE.photos || []).forEach((p) => {
    if (p.courseDesignation) {
      if (!coursesMap.has(p.courseDesignation)) coursesMap.set(p.courseDesignation, new Set());
      coursesMap.get(p.courseDesignation).add(p.id);
    }
    if (p.wing) {
      if (!wingFacMap.has(p.wing)) wingFacMap.set(p.wing, new Set());
      wingFacMap.get(p.wing).add(p.id);
    }
    (p.tags || []).forEach((t) => {
      if (!tagMap.has(t)) tagMap.set(t, new Set());
      tagMap.get(t).add(p.id);
    });

    getPhotoRollEntries(p).forEach((e) => {
      const pKey = e.name.toLowerCase();
      if (!peopleMap.has(pKey)) {
        peopleMap.set(pKey, {
          name: e.name,
          photoIds: new Set(),
          roleCounts: {},
          appointments: new Map(),
          faculties: new Set(),
          courses: new Set(),
        });
      }
      const rec = peopleMap.get(pKey);
      rec.photoIds.add(p.id);
      if (e.role) {
        if (!rec.roleCounts[e.role]) rec.roleCounts[e.role] = new Set();
        rec.roleCounts[e.role].add(p.id);
        if (!roleMap.has(e.role)) roleMap.set(e.role, new Set());
        roleMap.get(e.role).add(p.id);
      }
      if (e.appointment) {
        if (!rec.appointments.has(e.appointment)) rec.appointments.set(e.appointment, new Set());
        rec.appointments.get(e.appointment).add(p.id);
        if (!apptMap.has(e.appointment)) apptMap.set(e.appointment, new Set());
        apptMap.get(e.appointment).add(p.id);
      }
      if (e.faculty) {
        rec.faculties.add(e.faculty);
        if (!wingFacMap.has(e.faculty)) wingFacMap.set(e.faculty, new Set());
        wingFacMap.get(e.faculty).add(p.id);
      }
      if (p.courseDesignation) rec.courses.add(p.courseDesignation);
      (e.personTags || []).forEach((pt) => {
        if (!tagMap.has(pt)) tagMap.set(pt, new Set());
        tagMap.get(pt).add(p.id);
      });
    });
  });

  return { peopleMap, coursesMap, wingFacMap, roleMap, apptMap, tagMap };
}

function getFilterValues(prefix) {
  const val = (id) => {
    const el = document.getElementById(`${prefix}-${id}`);
    return el ? el.value : '';
  };
  return {
    q: val('search-input').trim().toLowerCase(),
    sec: val('section-filter'),
    cat: val('category-filter'),
    course: val('course-filter'),
    wing: val('wing-filter'),
    person: val('person-filter'),
    role: val('role-filter'),
    appt: val('appointment-filter'),
    tag: val('tag-filter'),
    year: val('year-filter'),
    sort: val('sort'),
  };
}

function photoMatchesFilters(item, f) {
  if (f.sec) {
    const wantCourse = f.sec === 'courses';
    if (isCoursePhoto(item) !== wantCourse) return false;
  }
  if (f.cat && item.category !== f.cat) return false;
  if (f.course && item.courseDesignation !== f.course) return false;
  if (f.year && String(item.year || '') !== String(f.year)) return false;

  const entries = getPhotoRollEntries(item);
  if (f.wing) {
    const wingMatch =
      item.wing === f.wing || entries.some((e) => (e.faculty || '') === f.wing);
    if (!wingMatch) return false;
  }
  if (f.tag) {
    const tagMatch =
      (item.tags || []).includes(f.tag) ||
      entries.some((e) => (e.personTags || []).includes(f.tag));
    if (!tagMatch) return false;
  }

  if (f.person || f.role || f.appt) {
    const pLower = (f.person || '').toLowerCase();
    const rLower = (f.role || '').toLowerCase();
    const aLower = (f.appt || '').toLowerCase();
    const matchedCell = entries.some((e) => {
      if (pLower && e.name.toLowerCase() !== pLower) return false;
      if (rLower && e.role.toLowerCase() !== rLower) return false;
      if (aLower && (e.appointment || '').toLowerCase() !== aLower) return false;
      if (f.q && !pLower) {
        const cellText = `${e.name} ${e.role} ${e.appointment} ${e.faculty} ${(e.personTags || []).join(' ')}`.toLowerCase();
        if (!cellText.includes(f.q) && !matchesPhotoOnlyQuery(item, f.q)) return false;
      }
      return true;
    });
    if (!matchedCell) return false;
  }

  if (f.q && !matchesSearchQuery(item, f.q)) return false;
  return true;
}

function matchesPhotoOnlyQuery(item, q) {
  return (
    (item.title || '').toLowerCase().includes(q) ||
    (item.caption || '').toLowerCase().includes(q) ||
    (item.accessionId || '').toLowerCase().includes(q) ||
    (item.courseDesignation || '').toLowerCase().includes(q) ||
    (item.courseName || '').toLowerCase().includes(q) ||
    (item.batchNumber || '').toLowerCase().includes(q) ||
    (item.captureMonth || '').toLowerCase().includes(q) ||
    String(item.year || '').includes(q) ||
    (item.wing || '').toLowerCase().includes(q) ||
    (item.category || '').toLowerCase().includes(q) ||
    (item.tags || []).some((t) => t.toLowerCase().includes(q)) ||
    Object.values(item.customMetadata || {}).some((v) => String(v || '').toLowerCase().includes(q))
  );
}

function refreshFilterDropdowns(prefix) {
  const f = getFilterValues(prefix);
  const dir = buildArchiveDirectory();

  // Context photos scoped by current search query `q` and selected `person` (so Role/Appointment/Course/Faculty show contextual counts!)
  const contextPhotos = (STATE.photos || []).filter((item) => {
    if (f.q && !matchesSearchQuery(item, f.q)) return false;
    if (f.person) {
      const pLow = f.person.toLowerCase();
      if (!getPhotoRollEntries(item).some((e) => e.name.toLowerCase() === pLow)) return false;
    }
    return true;
  });

  const hasNarrowing = Boolean(f.q || f.person);
  const ctxRoleCounts = new Map();
  const ctxApptCounts = new Map();
  const ctxCourseCounts = new Map();
  const ctxWingFacCounts = new Map();

  contextPhotos.forEach((p) => {
    if (p.courseDesignation) {
      ctxCourseCounts.set(p.courseDesignation, (ctxCourseCounts.get(p.courseDesignation) || 0) + 1);
    }
    if (p.wing) {
      ctxWingFacCounts.set(p.wing, (ctxWingFacCounts.get(p.wing) || 0) + 1);
    }
    getPhotoRollEntries(p).forEach((e) => {
      // If q or person is specified, aggregate person's own roles/appointments/faculties when entry matches
      const entryMatchesScope =
        (!f.person || e.name.toLowerCase() === f.person.toLowerCase()) &&
        (!f.q ||
          e.name.toLowerCase().includes(f.q) ||
          (e.appointment || '').toLowerCase().includes(f.q) ||
          (e.faculty || '').toLowerCase().includes(f.q) ||
          matchesPhotoOnlyQuery(p, f.q));
      if (!entryMatchesScope) return;
      if (e.role) {
        if (!ctxRoleCounts.has(e.role)) ctxRoleCounts.set(e.role, new Set());
        ctxRoleCounts.get(e.role).add(p.id);
      }
      if (e.appointment) {
        if (!ctxApptCounts.has(e.appointment)) ctxApptCounts.set(e.appointment, new Set());
        ctxApptCounts.get(e.appointment).add(p.id);
      }
      if (e.faculty) {
        ctxWingFacCounts.set(e.faculty, (ctxWingFacCounts.get(e.faculty) || 0) + 1);
      }
    });
  });

  // 1. Person Name dropdown: when search query `q` is typed, filter options to matching people first!
  const personEl = document.getElementById(`${prefix}-person-filter`);
  if (personEl) {
    const curP = personEl.value;
    const allPeople = [...dir.peopleMap.values()].sort((a, b) => a.name.localeCompare(b.name));
    const matchingPeople = f.q
      ? allPeople.filter(
          (rec) =>
            rec.name.toLowerCase().includes(f.q) ||
            [...rec.appointments.keys()].some((a) => a.toLowerCase().includes(f.q))
        )
      : allPeople;
    const peopleList = matchingPeople.length ? matchingPeople : allPeople;
    let opts = `<option value="">${
      f.q && matchingPeople.length
        ? `All Matching People (${matchingPeople.length})`
        : 'All People (Names)'
    }</option>`;
    opts += peopleList
      .map((rec) => {
        const roleSummary = Object.entries(rec.roleCounts)
          .map(([r, set]) => `${r}:${set.size}`)
          .join(', ');
        const label = roleSummary
          ? `${rec.name} (${rec.photoIds.size} • ${roleSummary})`
          : `${rec.name} (${rec.photoIds.size})`;
        return `<option value="${escapeHtml(rec.name)}">${escapeHtml(label)}</option>`;
      })
      .join('');
    personEl.innerHTML = opts;
    personEl.value = peopleList.some((p) => p.name === curP) ? curP : '';
  }

  // 2. Role dropdown (Staff / Instructor, Student, etc. with contextual counts)
  const roleEl = document.getElementById(`${prefix}-role-filter`);
  if (roleEl) {
    const curR = roleEl.value;
    const rolesList = hasNarrowing && ctxRoleCounts.size
      ? [...ctxRoleCounts.keys()]
      : [...dir.roleMap.keys()];
    let opts = `<option value="">${hasNarrowing ? `All Roles (${contextPhotos.length})` : 'All Roles'}</option>`;
    opts += rolesList
      .sort()
      .map((r) => {
        const cnt = hasNarrowing
          ? (ctxRoleCounts.get(r) ? ctxRoleCounts.get(r).size : 0)
          : (dir.roleMap.get(r) ? dir.roleMap.get(r).size : 0);
        const displayRole = r === 'Staff' ? 'Staff / Instructor' : r;
        const suffix = cnt > 0 ? ` (${cnt})` : '';
        return `<option value="${escapeHtml(r)}">${escapeHtml(displayRole + suffix)}</option>`;
      })
      .join('');
    roleEl.innerHTML = opts;
    roleEl.value = rolesList.includes(curR) ? curR : '';
  }

  // 3. Appointment dropdown
  const apptEl = document.getElementById(`${prefix}-appointment-filter`);
  if (apptEl) {
    const curA = apptEl.value;
    const apptList = hasNarrowing && ctxApptCounts.size
      ? [...ctxApptCounts.keys()]
      : [...dir.apptMap.keys()];
    let opts = '<option value="">All Appointments</option>';
    opts += apptList
      .sort()
      .map((a) => {
        const cnt = hasNarrowing
          ? (ctxApptCounts.get(a) ? ctxApptCounts.get(a).size : 0)
          : (dir.apptMap.get(a) ? dir.apptMap.get(a).size : 0);
        return `<option value="${escapeHtml(a)}">${escapeHtml(cnt > 0 ? `${a} (${cnt})` : a)}</option>`;
      })
      .join('');
    apptEl.innerHTML = opts;
    apptEl.value = apptList.includes(curA) ? curA : '';
  }

  // 4. Course dropdown
  const courseEl = document.getElementById(`${prefix}-course-filter`);
  if (courseEl) {
    const curC = courseEl.value;
    const courseList = hasNarrowing && ctxCourseCounts.size
      ? [...ctxCourseCounts.keys()]
      : [...dir.coursesMap.keys()];
    let opts = '<option value="">All Courses</option>';
    opts += courseList
      .sort()
      .map((c) => {
        const cnt = hasNarrowing
          ? (ctxCourseCounts.get(c) || 0)
          : (dir.coursesMap.get(c) ? dir.coursesMap.get(c).size : 0);
        return `<option value="${escapeHtml(c)}">${escapeHtml(cnt > 0 ? `${c} (${cnt})` : c)}</option>`;
      })
      .join('');
    courseEl.innerHTML = opts;
    courseEl.value = courseList.includes(curC) ? curC : '';
  }

  // 5. Wing / Faculty dropdown
  const wingEl = document.getElementById(`${prefix}-wing-filter`);
  if (wingEl) {
    const curW = wingEl.value;
    const wfList = hasNarrowing && ctxWingFacCounts.size
      ? [...ctxWingFacCounts.keys()]
      : [...dir.wingFacMap.keys()];
    let opts = '<option value="">All Wings &amp; Faculties</option>';
    opts += wfList
      .sort()
      .map((w) => {
        const cnt = hasNarrowing
          ? (ctxWingFacCounts.get(w) || 0)
          : (dir.wingFacMap.get(w) ? dir.wingFacMap.get(w).size : 0);
        return `<option value="${escapeHtml(w)}">${escapeHtml(cnt > 0 ? `${w} (${cnt})` : w)}</option>`;
      })
      .join('');
    wingEl.innerHTML = opts;
    wingEl.value = wfList.includes(curW) ? curW : '';
  }

  // 6. Tag dropdown (includes photo tags & personTags)
  const tagEl = document.getElementById(`${prefix}-tag-filter`);
  if (tagEl) {
    const curT = tagEl.value;
    const tList = [...dir.tagMap.keys()].sort();
    let opts = '<option value="">All Tags</option>';
    opts += tList
      .map((t) => `<option value="${escapeHtml(t)}">${escapeHtml(t)}</option>`)
      .join('');
    tagEl.innerHTML = opts;
    tagEl.value = tList.includes(curT) ? curT : '';
  }
}

function showSearchSuggestions(prefix) {
  const input = document.getElementById(`${prefix}-search-input`);
  const box = document.getElementById(`${prefix}-search-suggestions`);
  if (!input || !box) return;
  const q = (input.value || '').trim().toLowerCase();
  const dir = buildArchiveDirectory();

  const matchedPeople = [...dir.peopleMap.values()]
    .filter((rec) =>
      !q
        ? true
        : rec.name.toLowerCase().includes(q) ||
          [...rec.appointments.keys()].some((a) => a.toLowerCase().includes(q)) ||
          [...rec.faculties].some((fc) => fc.toLowerCase().includes(q))
    )
    .sort((a, b) => b.photoIds.size - a.photoIds.size || a.name.localeCompare(b.name))
    .slice(0, 8);

  const matchedCourses = [...dir.coursesMap.keys()]
    .filter((c) => !q || c.toLowerCase().includes(q))
    .slice(0, 5);
  const matchedFaculties = [...dir.wingFacMap.keys()]
    .filter((w) => (!q ? (dir.wingFacMap.get(w)?.size || 0) > 0 : w.toLowerCase().includes(q)))
    .slice(0, 5);
  const matchedAppts = [...dir.apptMap.keys()]
    .filter((a) => (!q ? (dir.apptMap.get(a)?.size || 0) > 0 : a.toLowerCase().includes(q)))
    .slice(0, 5);

  let html = '';
  if (matchedPeople.length) {
    html += `<div class="suggestion-section-label">Matching Personnel Across Photos</div>`;
    html += matchedPeople
      .map((rec) => {
        const appts = [...rec.appointments.keys()].slice(0, 2).join(', ');
        const facs = [...rec.faculties].slice(0, 2).join(', ');
        const roleButtons = Object.entries(rec.roleCounts)
          .map(([roleName, set]) => {
            const label = roleName === 'Staff' ? 'Staff / Instructor' : roleName;
            return `<button type="button" class="suggestion-role-btn" onclick="event.stopPropagation();applySuggestionFacet('${prefix}', { person: '${escapeHtml(rec.name)}', role: '${escapeHtml(roleName)}' })">${escapeHtml(label)} (${set.size})</button>`;
          })
          .join('');
          return `
          <div class="suggestion-item" onclick="applySuggestionFacet('${prefix}', { person: '${escapeJsAttr(rec.name)}' })">
            <div>
              <div style="font-weight:600;font-size:13px;">${escapeHtml(rec.name)}</div>
              <div style="font-size:11px;color:var(--text-muted);">${escapeHtml([appts, facs].filter(Boolean).join(' • ') || 'Archive Named Roll')}</div>
            </div>
            <div style="display:flex;gap:5px;flex-wrap:wrap;align-items:center;">
              <button type="button" class="suggestion-role-btn" onclick="event.stopPropagation();applySuggestionFacet('${prefix}', { person: '${escapeJsAttr(rec.name)}' })">All (${rec.photoIds.size})</button>
              ${roleButtons}
            </div>
          </div>`;
      })
      .join('');
  }
  if (matchedCourses.length) {
    html += `<div class="suggestion-section-label">Courses</div>`;
    html += matchedCourses
      .map(
        (c) => `
        <div class="suggestion-item" onclick="applySuggestionFacet('${prefix}', { course: '${escapeHtml(c)}' })">
          <span style="font-weight:600;font-size:13px;">${escapeHtml(c)}</span>
          <span class="font-mono" style="font-size:11px;color:var(--secondary);">${dir.coursesMap.get(c)?.size || 0} photos</span>
        </div>`
      )
      .join('');
  }
  if (matchedFaculties.length) {
    html += `<div class="suggestion-section-label">Wings &amp; Faculties</div>`;
    html += matchedFaculties
      .map(
        (w) => `
        <div class="suggestion-item" onclick="applySuggestionFacet('${prefix}', { wing: '${escapeHtml(w)}' })">
          <span style="font-weight:600;font-size:13px;">${escapeHtml(w)}</span>
          <span class="font-mono" style="font-size:11px;color:var(--secondary);">${dir.wingFacMap.get(w)?.size || 0} photos</span>
        </div>`
      )
      .join('');
  }
  if (matchedAppts.length) {
    html += `<div class="suggestion-section-label">Appointments</div>`;
    html += matchedAppts
      .map(
        (a) => `
        <div class="suggestion-item" onclick="applySuggestionFacet('${prefix}', { appt: '${escapeHtml(a)}' })">
          <span style="font-weight:600;font-size:13px;">${escapeHtml(a)}</span>
          <span class="font-mono" style="font-size:11px;color:var(--secondary);">${dir.apptMap.get(a)?.size || 0} photos</span>
        </div>`
      )
      .join('');
  }

  box.innerHTML = html;
  box.classList.toggle('open', Boolean(html && (q || matchedPeople.length || matchedCourses.length)));
}

function applySuggestionFacet(prefix, opts = {}) {
  const box = document.getElementById(`${prefix}-search-suggestions`);
  if (box) box.classList.remove('open');
  const setVal = (id, v) => {
    const el = document.getElementById(`${prefix}-${id}`);
    if (el) el.value = v || '';
  };
  if ('q' in opts) setVal('search-input', opts.q);
  if (opts.person) {
    setVal('search-input', opts.person);
    refreshFilterDropdowns(prefix);
    setVal('person-filter', opts.person);
  }
  if ('role' in opts) {
    setVal('role-filter', opts.role);
  }
  if (opts.course) setVal('course-filter', opts.course);
  if (opts.wing) setVal('wing-filter', opts.wing);
  if (opts.appt) setVal('appointment-filter', opts.appt);

  refreshFilterDropdowns(prefix);
  if (prefix === 'landing') applyLandingFilters();
  else renderGalleryGrid();
}

function onSearchInput(prefix) {
  refreshFilterDropdowns(prefix);
  showSearchSuggestions(prefix);
  if (prefix === 'landing') applyLandingFilters();
  else renderGalleryGrid();
}

function onFilterControlChange(prefix) {
  refreshFilterDropdowns(prefix);
  if (prefix === 'landing') applyLandingFilters();
  else renderGalleryGrid();
}

function toggleLandingFilters(forceOpen) {
  const panel = document.getElementById('landing-filters-collapse');
  const btn = document.getElementById('landing-filters-toggle-btn');
  if (!panel) return;
  const nextOpen = typeof forceOpen === 'boolean' ? forceOpen : !panel.classList.contains('open');
  panel.classList.toggle('open', nextOpen);
  if (btn) {
    btn.classList.toggle('active', nextOpen);
    btn.setAttribute('aria-expanded', nextOpen ? 'true' : 'false');
  }
}

function filterLandingByTag(tagLabel) {
  const el = document.getElementById('landing-tag-filter');
  if (el) el.value = tagLabel;
  toggleLandingFilters(true);
  applyLandingFilters();
  document.getElementById('landing-search-results').scrollIntoView({ behavior: 'smooth', block: 'start' });
}

function clearLandingFilters() {
  ['search-input', 'section-filter', 'category-filter', 'course-filter', 'wing-filter', 'person-filter', 'role-filter', 'appointment-filter', 'tag-filter', 'year-filter', 'sort'].forEach((id) => {
    const el = document.getElementById(`landing-${id}`);
    if (el) el.value = '';
  });
  refreshFilterDropdowns('landing');
  applyLandingFilters();
}

function clearGalleryFilters() {
  ['search-input', 'category-filter', 'course-filter', 'wing-filter', 'person-filter', 'role-filter', 'appointment-filter', 'tag-filter', 'status-filter', 'year-filter', 'sort'].forEach((id) => {
    const el = document.getElementById(`gallery-${id}`);
    if (el) el.value = '';
  });
  refreshFilterDropdowns('gallery');
  renderGalleryGrid();
}

function normalizeEntryList(entries, defaultRole = 'Student') {
  return (entries || [])
    .map((e) => {
      if (typeof e === 'object' && e !== null) {
        const pTags = Array.isArray(e.personTags)
          ? e.personTags.map((t) => String(t).trim()).filter(Boolean)
          : String(e.personTags || '')
              .split(',')
              .map((t) => t.trim())
              .filter(Boolean);
        return {
          name: String(e.name || '').trim(),
          role: String(e.role || defaultRole).trim() || defaultRole,
          appointment: String(e.appointment || '').trim(),
          faculty: String(e.faculty || '').trim(),
          personTags: pTags,
          custom: typeof e.custom === 'object' && e.custom !== null ? { ...e.custom } : {},
        };
      }
      return {
        name: String(e || '').trim(),
        role: defaultRole,
        appointment: '',
        faculty: '',
        personTags: [],
        custom: {},
      };
    })
    .filter((e) => e.name);
}

function matchesSearchQuery(item, q) {
  if (!q) return true;
  const roll = item.namedRoll || {};
  const rollEntries = [
    ...normalizeEntryList(roll.sitting, 'Student'),
    ...normalizeEntryList(roll.standing1, 'Student'),
    ...normalizeEntryList(roll.standing2, 'Student'),
  ];
  const customMetaVals = Object.values(item.customMetadata || {}).map((v) =>
    String(v || '').toLowerCase()
  );
  return (
    (item.title || '').toLowerCase().includes(q) ||
    (item.caption || '').toLowerCase().includes(q) ||
    (item.accessionId || '').toLowerCase().includes(q) ||
    (item.courseDesignation || '').toLowerCase().includes(q) ||
    (item.courseName || '').toLowerCase().includes(q) ||
    (item.batchNumber || '').toLowerCase().includes(q) ||
    (item.captureMonth || '').toLowerCase().includes(q) ||
    String(item.year || '').includes(q) ||
    (item.wing || '').toLowerCase().includes(q) ||
    (item.category || '').toLowerCase().includes(q) ||
    (item.tags || []).some((t) => t.toLowerCase().includes(q)) ||
    customMetaVals.some((v) => v.includes(q)) ||
    rollEntries.some(
      (e) =>
        e.name.toLowerCase().includes(q) ||
        e.role.toLowerCase().includes(q) ||
        (e.appointment || '').toLowerCase().includes(q) ||
        (e.faculty || '').toLowerCase().includes(q) ||
        (e.personTags || []).some((pt) => pt.toLowerCase().includes(q)) ||
        Object.values(e.custom || {}).some((cv) => String(cv || '').toLowerCase().includes(q))
    )
  );
}

function renderPhotoCardHtml(item) {
  const isAuth = Boolean(STATE.authenticated && STATE.currentUser);
  const isCourse = isCoursePhoto(item);
  const tagHtml = (item.tags || [])
    .map((t) => `<span class="tag-chip">#${escapeHtml(t)}</span>`)
    .join('');
  const sectionLabel = isCourse ? 'Course' : 'Event';
  const metaHeader = isCourse
    ? `${escapeHtml(item.accessionId)} • ${sectionLabel} • ${escapeHtml(item.captureDate)}`
    : [sectionLabel, item.category, item.courseName || item.courseDesignation, [item.captureMonth, item.year].filter(Boolean).join(' ')]
        .filter(Boolean)
        .map(escapeHtml)
        .join(' • ');
  const st = item.status || 'published';
  const statusBadge = isAuth && st !== 'published'
    ? `<span class="card-status-badge status-${escapeHtml(st)}">${escapeHtml(st === 'pending' ? 'Pending Review' : st.charAt(0).toUpperCase() + st.slice(1))}</span>`
    : '';
  return `
    <article class="archival-card">
      ${statusBadge}
      ${item.mediaType === 'video' ? `<span class="video-badge" aria-label="Video"><span class="material-symbols-outlined">play_circle</span>${item.durationSec ? escapeHtml(formatDuration(item.durationSec)) : 'Video'}</span>` : ''}
      <img
        src="${escapeHtml(item.imageUrl)}"
        alt="${escapeHtml(item.title)}"
        referrerpolicy="no-referrer"
        style="cursor:pointer;"
        onclick="openPhotoLightbox('${escapeHtml(item.id)}')"
        onerror="this.src='/src/assets/images/archive_campus_arch_1975_1796666730555.jpg'"
      />
      <div class="card-body">
        <div class="font-mono" style="font-size:12px;color:var(--secondary);">
          ${metaHeader}
        </div>
        <h3 class="font-serif" style="font-size:20px;">${escapeHtml(item.title)}</h3>
        ${isCourse ? `<p style="font-size:13px;color:var(--text-muted);flex:1;">${escapeHtml(item.caption)}</p>` : '<div style="flex:1;"></div>'}
        <div style="display:flex;gap:6px;flex-wrap:wrap;">${tagHtml}</div>
        <div style="display:flex;justify-content:space-between;align-items:center;margin-top:8px;gap:8px;flex-wrap:wrap;">
          <button type="button" class="btn-outline" onclick="openPhotoLightbox('${escapeHtml(item.id)}')">
            <span class="material-symbols-outlined" style="font-size:16px;">photo_camera</span>
            <span>View Photo</span>
          </button>
          ${
            isAuth
              ? `<div style="display:flex;gap:6px;flex-wrap:wrap;">
                  ${
                    isCourse && isFaceRecognitionEnabled()
                      ? `<button type="button" class="btn-outline" onclick="openFaceTaggingModal('${escapeJsAttr(item.id)}')">
                          <span class="material-symbols-outlined" style="font-size:16px;">face</span>
                          <span>Recognize Faces</span>
                        </button>`
                      : ''
                  }
                  <button type="button" class="btn-primary" onclick="openEditPhotoModal('${escapeHtml(item.id)}')">
                    <span class="material-symbols-outlined" style="font-size:16px;">edit</span>
                    <span>Edit Metadata</span>
                  </button>
                </div>`
              : (isCourse && item.wing ? `<span class="font-mono" style="font-size:11px;color:var(--text-muted);">${escapeHtml(item.wing)}</span>` : '')
          }
        </div>
      </div>
    </article>
  `;
}

function applyLandingFilters() {
  const f = getFilterValues('landing');

  const coursesEl = document.getElementById('courses-carousel');
  const eventsEl = document.getElementById('events-carousel');
  coursesEl.style.display = f.sec === 'events' ? 'none' : 'flex';
  eventsEl.style.display = f.sec === 'courses' ? 'none' : 'flex';

  if (typeof populateYearFilter === 'function') populateYearFilter('landing');
  const activeFilterCount = [f.q, f.sec, f.cat, f.course, f.wing, f.person, f.role, f.appt, f.tag, f.year].filter(Boolean).length;
  const toggleLabel = document.getElementById('landing-filters-toggle-label');
  if (toggleLabel) {
    toggleLabel.textContent = activeFilterCount ? `Filters (${activeFilterCount})` : 'Filters';
  }

  const hasFilter = activeFilterCount > 0 || Boolean(f.sort);
  const panel = document.getElementById('landing-search-results');
  panel.classList.toggle('visible', hasFilter);
  if (!hasFilter) return;

  const filtered = sortArchiveList((STATE.photos || []).filter((item) => photoMatchesFilters(item, f)), f.sort);

  document.getElementById('landing-results-heading').textContent =
    `Showing ${filtered.length} of ${(STATE.photos || []).length} Photographs`;
  const grid = document.getElementById('landing-results-grid');
  grid.className = 'search-result-list';
  grid.innerHTML = filtered.length
    ? renderWithGroupHeads(filtered, filtered, f.sort, (p) => renderSearchResultHtml(p, f))
    : '<div class="meta-box" style="grid-column:1/-1;padding:20px;">No photographs matched your current search or filter criteria. Try clearing one of the filters.</div>';
}

function renderNamedRollHtml(roll) {
  const rows = [
    ['Sitting Row (L–R)', normalizeEntryList(roll.sitting, 'Student')],
    ['Standing Row 1 (L–R)', normalizeEntryList(roll.standing1, 'Student')],
    ['Standing Row 2 (L–R)', normalizeEntryList(roll.standing2, 'Student')],
  ];
  return rows
    .filter(([, entries]) => entries.length > 0)
    .map(
      ([label, entries]) => `
        <div class="meta-box">
          <span class="meta-label">${label}</span>
          <div class="lightbox-roll-cells">
            ${entries
              .map((e) => {
                const isStaff = e.role.toLowerCase() === 'staff';
                const apptHtml = e.appointment
                  ? `<span class="tag-chip" style="font-size:10px;padding:1px 6px;">${escapeHtml(e.appointment)}</span>`
                  : '';
                const facHtml = e.faculty
                  ? `<span class="font-mono" style="font-size:10px;color:var(--text-muted);">${escapeHtml(e.faculty)}</span>`
                  : '';
                const pTagsHtml = (e.personTags || [])
                  .map((pt) => `<span class="tag-chip" style="font-size:10px;padding:1px 6px;">#${escapeHtml(pt)}</span>`)
                  .join('');
                const customHtml = Object.entries(e.custom || {})
                  .filter(([, v]) => String(v || '').trim())
                  .map(([k, v]) => `<span class="font-mono" style="font-size:10px;color:var(--secondary);">${escapeHtml(k)}: ${escapeHtml(v)}</span>`)
                  .join('');
                return `
                  <div class="lightbox-person-cell">
                    <span style="font-weight:600;font-size:13px;">${escapeHtml(e.name)}</span>
                    <div style="display:flex;gap:4px;flex-wrap:wrap;align-items:center;margin-top:3px;">
                      <span class="person-role-pill ${isStaff ? 'staff' : 'student'}">${escapeHtml(e.role)}</span>
                      ${apptHtml}
                    </div>
                    ${facHtml}
                    ${pTagsHtml ? `<div style="display:flex;gap:4px;flex-wrap:wrap;margin-top:2px;">${pTagsHtml}</div>` : ''}
                    ${customHtml ? `<div style="display:flex;gap:4px;flex-wrap:wrap;margin-top:2px;">${customHtml}</div>` : ''}
                  </div>`;
              })
              .join('')}
          </div>
        </div>`
    )
    .join('');
}

function openLightboxForSection(section) {
  const list = getSectionPhotos(section);
  const st = SECTION_STATE[section];
  const p = list[st.index] || list[0];
  if (p) openPhotoLightbox(p.id);
}

function openPhotoLightbox(photoId) {
  const p = findPhotoById(photoId);
  if (!p) return;
  activeLightboxPhotoId = p.id;
  const isCourse = isCoursePhoto(p);
  const img = document.getElementById('lightbox-img');
  img.src = p.imageUrl;
  img.alt = p.title;
  document.getElementById('lightbox-accession').textContent = isCourse
    ? `${p.accessionId} • COURSE PHOTOGRAPH`
    : 'EVENT PHOTOGRAPH';
  document.getElementById('lightbox-title').textContent = p.title;
  const captionEl = document.getElementById('lightbox-caption');
  if (captionEl) {
    captionEl.textContent = isCourse ? (p.caption || '') : '';
    captionEl.style.display = isCourse && p.caption ? '' : 'none';
  }
  document.getElementById('lightbox-category').textContent = p.category || '';
  document.getElementById('lightbox-wing').textContent = p.wing || '';
  document.getElementById('lightbox-course').textContent = p.courseName || p.courseDesignation || '—';
  document.getElementById('lightbox-batch').textContent = p.batchNumber || '—';
  document.getElementById('lightbox-date').textContent = p.captureDate || '—';
  document.getElementById('lightbox-year-month').textContent =
    [p.captureMonth, p.year].filter(Boolean).join(' • ') || '—';
  document.getElementById('lightbox-checksum').textContent =
    isCourse && p.originalChecksum ? `SHA-256: ${p.originalChecksum.slice(0, 16)}…` : '';

  const wingBox = document.getElementById('lightbox-wing-box');
  const batchBox = document.getElementById('lightbox-batch-box');
  const dateBox = document.getElementById('lightbox-date-box');
  const rollWrap = document.getElementById('lightbox-roll-wrap');
  const faceBtn = document.getElementById('lightbox-face-btn');
  if (wingBox) wingBox.style.display = isCourse ? '' : 'none';
  if (batchBox) batchBox.style.display = isCourse ? '' : 'none';
  if (dateBox) dateBox.style.display = isCourse ? '' : 'none';
  if (rollWrap) rollWrap.style.display = isCourse ? '' : 'none';
  if (faceBtn) faceBtn.style.display = isCourse && STATE.authenticated && isFaceRecognitionEnabled() ? 'inline-flex' : 'none';

  const customMetaEl = document.getElementById('lightbox-custom-meta');
  if (customMetaEl) {
    if (!isCourse) {
      customMetaEl.style.display = 'none';
      customMetaEl.innerHTML = '';
    } else {
      const customEntries = Object.entries(p.customMetadata || {}).filter(([, v]) => String(v || '').trim());
      const extraEntries = [];
      if (p.location && p.location !== 'Mhow, MP') {
        extraEntries.push(['Location', p.location]);
      }
      if (customEntries.length || extraEntries.length) {
        customMetaEl.style.display = 'grid';
        const customHtml = customEntries.map(([k, v]) => {
          const cfg = (STATE.fieldConfigs || []).find((f) => f.fieldKey === k);
          const lbl = cfg ? cfg.label : k;
          return `<div class="meta-box"><span class="meta-label">${escapeHtml(lbl)}</span><div class="meta-value">${escapeHtml(v)}</div></div>`;
        });
        const extraHtml = extraEntries.map(([lbl, v]) =>
          `<div class="meta-box"><span class="meta-label">${escapeHtml(lbl)}</span><div class="meta-value">${escapeHtml(v)}</div></div>`
        );
        customMetaEl.innerHTML = [...extraHtml, ...customHtml].join('');
      } else {
        customMetaEl.style.display = 'none';
        customMetaEl.innerHTML = '';
      }
    }
  }

  document.getElementById('lightbox-tags').innerHTML = (p.tags || [])
    .map((t) => `<span class="tag-chip">#${escapeHtml(t)}</span>`)
    .join('');
  document.getElementById('lightbox-roll').innerHTML = isCourse ? renderNamedRollHtml(p.namedRoll || {}) : '';
  const capEl = document.getElementById('lightbox-roll-caption');
  if (capEl) {
    const lf = typeof getFilterValues === 'function' ? getFilterValues('landing') : {};
    capEl.innerHTML = isCourse ? rollCaptionHtml(p.namedRoll || {}, searchTermsFromFilters(lf), { dark: true }) : '';
    capEl.style.display = capEl.innerHTML ? '' : 'none';
  }
  if (typeof updateLightboxNav === 'function') updateLightboxNav(p.id);
  if (typeof applyLightboxMedia === 'function') applyLightboxMedia(p);
  document.getElementById('photo-lightbox-modal').classList.add('open');
}

function closePhotoLightbox() {
  document.getElementById('photo-lightbox-modal').classList.remove('open');
  const vid = document.getElementById('lightbox-video');
  if (vid) { vid.pause(); vid.removeAttribute('src'); vid.load(); }
}

function editFromLightbox() {
  const pid = activeLightboxPhotoId;
  closePhotoLightbox();
  if (pid) openEditPhotoModal(pid);
}

function isFaceRecognitionEnabled() {
  const cap = (STATE.aiCapabilities || []).find((c) => c.key === 'face_grouping');
  return Boolean(cap && cap.enabled);
}

function openFaceModalForSection(section) {
  const list = getSectionPhotos(section);
  const st = SECTION_STATE[section];
  const p = list[st.index] || list[0];
  if (p) openFaceTaggingModal(p.id);
}

function openFaceModalFromLightbox() {
  const pid = activeLightboxPhotoId;
  closePhotoLightbox();
  if (pid) openFaceTaggingModal(pid);
}

function openFaceModalFromEdit() {
  const pid = document.getElementById('edit-photo-id').value;
  closeEditPhotoModal();
  if (document.getElementById('edit-photo-modal').classList.contains('open')) return; // kept open to save names
  if (pid) openFaceTaggingModal(pid);
}

function openEditModalForSection(section) {
  const list = getSectionPhotos(section);
  const st = SECTION_STATE[section];
  const p = list[st.index] || list[0];
  if (p) openEditPhotoModal(p.id);
}

let uploadedFileName = '';
let namedRollLayout = 'row';

const ROLL_ROWS_META = [
  { key: 'sitting', rowLabel: 'Row 1 • Sitting', colLabel: 'Column 1 • Sitting', defaultRole: 'Student' },
  { key: 'standing1', rowLabel: 'Row 2 • Standing Row 1', colLabel: 'Column 2 • Standing 1', defaultRole: 'Student' },
  { key: 'standing2', rowLabel: 'Row 3 • Standing Row 2', colLabel: 'Column 3 • Standing 2', defaultRole: 'Student' },
];

function emptyRollCell(defaultRole = 'Student') {
  return {
    name: '',
    role: defaultRole,
    appointment: '',
    faculty: '',
    personTags: [],
    custom: {},
  };
}

const ROLL_EDITORS = {
  up: {
    sitting: [emptyRollCell('Student')],
    standing1: [emptyRollCell('Student')],
    standing2: [emptyRollCell('Student')],
  },
  edit: { sitting: [], standing1: [], standing2: [] },
};

function renderRollEditor(prefix) {
  const containerId = prefix === 'up' ? 'up-named-roll-container' : 'edit-named-roll-container';
  const container = document.getElementById(containerId);
  if (!container) return;
  if (prefix === 'edit') {
    if (typeof renderRollTable === 'function' && ROLL_VIEW_MODE === 'table') { renderRollTable(prefix); return; }
    document.getElementById('edit-photo-modal')?.classList.remove('has-roll-table');
  }

  const isCol = prefix === 'up' && namedRollLayout === 'column';
  container.className = isCol ? 'roll-layout-col' : 'roll-layout-row';
  const cellsClass = isCol ? 'name-cells-col' : 'name-cells-row';

  const showRole = isFieldVisible('person_cell', 'person_role', true);
  const showAppt = isFieldVisible('person_cell', 'appointment', true);
  const showFac = isFieldVisible('person_cell', 'faculty', true);
  const showPTags = isFieldVisible('person_cell', 'person_tags', true);
  const extraCellFields = (STATE.fieldConfigs || []).filter(
    (f) => f.scope === 'person_cell' && !f.isCore && f.visible
  );

  container.innerHTML = ROLL_ROWS_META.map((meta) => {
    const list = ROLL_EDITORS[prefix][meta.key] || [];
    const label = isCol ? meta.colLabel : meta.rowLabel;
    const cellsHtml = list
      .map((cell, idx) => {
        const curRole = cell.role || meta.defaultRole;
        const isStaff = curRole.toLowerCase() === 'staff';
        const roleOpts = buildGroupOptionsHtml('person_role', curRole, { allowOther: true });
        const apptOpts = buildGroupOptionsHtml('appointment', cell.appointment || '', {
          filterRole: curRole,
          includeBlank: true,
          blankLabel: 'Appointment...',
          allowOther: true,
        });
        const facOpts = buildGroupOptionsHtml('faculty', cell.faculty || '', {
          includeBlank: true,
          blankLabel: 'Faculty...',
          allowOther: true,
        });
        const pTagsVal = Array.isArray(cell.personTags)
          ? cell.personTags.join(', ')
          : (cell.personTags || '');

        const customCellsHtml = extraCellFields
          .map((cf) => {
            const cv = (cell.custom && cell.custom[cf.fieldKey]) || '';
            if (cf.fieldType === 'dropdown_with_other' && cf.tagGroupKey) {
              const cfOpts = buildGroupOptionsHtml(cf.tagGroupKey, cv, {
                includeBlank: true,
                blankLabel: `${cf.label}...`,
                allowOther: true,
              });
              return `
                <select
                  class="cell-mini-select"
                  aria-label="${escapeHtml(cf.label)}"
                  onchange="updateRollCellCustomSelect('${prefix}', '${meta.key}', ${idx}, '${escapeHtml(cf.fieldKey)}', '${escapeHtml(cf.tagGroupKey)}', this.value)"
                >${cfOpts}</select>`;
            }
            return `
              <input
                type="${cf.fieldType === 'number' ? 'number' : 'text'}"
                class="input-control"
                style="padding:4px 7px;font-size:11px;"
                placeholder="${escapeHtml(cf.label)}..."
                value="${escapeHtml(cv)}"
                oninput="updateRollCellCustomProp('${prefix}', '${meta.key}', ${idx}, '${escapeHtml(cf.fieldKey)}', this.value)"
              />`;
          })
          .join('');

        return `
          <div class="name-cell" data-roll-prefix="${prefix}" data-roll-row="${meta.key}" data-roll-idx="${idx}">
            <div class="name-cell-top">
              <button
                type="button"
                class="name-cell-handle"
                aria-label="Move ${escapeHtml(cell.name || `person ${idx + 1}`)} (drag, or use arrow keys)"
                title="Drag to reorder • ← → within the row • ↑ ↓ to another row"
                onpointerdown="startRollDrag(event, '${prefix}', '${meta.key}', ${idx})"
                onkeydown="rollHandleKey(event, '${prefix}', '${meta.key}', ${idx})"
              ><span class="material-symbols-outlined" aria-hidden="true">drag_indicator</span></button>
              <span class="name-cell-pos" aria-hidden="true">#${idx + 1}</span>
              <input
                type="text"
                class="input-control"
                style="padding:7px 9px;font-size:13px;"
                placeholder="Name"
                value="${escapeHtml(cell.name)}"
                oninput="updateRollCellName('${prefix}', '${meta.key}', ${idx}, this.value)"
              />
              <button
                type="button"
                class="name-cell-remove"
                title="Remove person cell"
                onclick="removeRollCell('${prefix}', '${meta.key}', ${idx})"
              >×</button>
            </div>
            <div class="name-cell-move">
              <button type="button" class="name-cell-shift" ${idx === 0 ? 'disabled' : ''}
                aria-label="Move ${escapeHtml(cell.name || `person ${idx + 1}`)} left" title="Move left"
                onclick="shiftRollCell('${prefix}', '${meta.key}', ${idx}, -1)">‹</button>
              <button type="button" class="name-cell-shift" ${idx === list.length - 1 ? 'disabled' : ''}
                aria-label="Move ${escapeHtml(cell.name || `person ${idx + 1}`)} right" title="Move right"
                onclick="shiftRollCell('${prefix}', '${meta.key}', ${idx}, 1)">›</button>
            </div>
            <div class="name-cell-meta-grid">
              ${
                showRole
                  ? `<select
                      class="role-tag-select ${isStaff ? 'is-staff' : 'is-student'}"
                      aria-label="Role tag for person ${idx + 1}"
                      onchange="updateRollCellSelect('${prefix}', '${meta.key}', ${idx}, 'role', 'person_role', this.value)"
                    >${roleOpts}</select>`
                  : ''
              }
              ${
                showAppt
                  ? `<select
                      class="cell-mini-select"
                      aria-label="Appointment for person ${idx + 1}"
                      onchange="updateRollCellSelect('${prefix}', '${meta.key}', ${idx}, 'appointment', 'appointment', this.value, '${escapeHtml(curRole)}')"
                    >${apptOpts}</select>`
                  : ''
              }
              ${
                showFac
                  ? `<select
                      class="cell-mini-select"
                      aria-label="Faculty for person ${idx + 1}"
                      onchange="updateRollCellSelect('${prefix}', '${meta.key}', ${idx}, 'faculty', 'faculty', this.value)"
                    >${facOpts}</select>`
                  : ''
              }
              ${
                showPTags
                  ? `<input
                      type="text"
                      class="input-control"
                      style="padding:4px 7px;font-size:11px;"
                      placeholder="Other tags (comma separated)"
                      value="${escapeHtml(pTagsVal)}"
                      oninput="updateRollCellProp('${prefix}', '${meta.key}', ${idx}, 'personTags', this.value)"
                    />`
                  : ''
              }
              ${customCellsHtml}
            </div>
          </div>
        `;
      })
      .join('');

    const namedCount = list.filter((c) => c.name.trim()).length;
    const allStaff = list.length > 0 && list.every((c) => (c.role || meta.defaultRole).toLowerCase() === 'staff');
    const allStudent = list.length > 0 && list.every((c) => (c.role || meta.defaultRole).toLowerCase() === 'student');
    const rowFacOpts = buildGroupOptionsHtml('faculty', '', {
      includeBlank: true,
      blankLabel: 'Row Faculty...',
      allowOther: true,
    });
    const rowApptOpts = buildGroupOptionsHtml('appointment', '', {
      includeBlank: true,
      blankLabel: 'Row Appointment...',
      allowOther: true,
    });

    return `
      <div class="roll-group-card" data-roll-drop="${prefix}|${meta.key}">
        <div class="roll-group-header" style="gap:8px;flex-wrap:wrap;">
          <span class="meta-label" style="margin:0;">${label} (${namedCount} named)</span>
          <div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap;">
            <button
              type="button"
              class="btn-outline"
              style="padding:4px 9px;font-size:11px;${allStaff ? 'background:var(--primary);color:#fff;border-color:var(--primary);' : ''}"
              title="Set every person in this row to Staff"
              onclick="applyRoleToRow('${prefix}', '${meta.key}', 'Staff')"
            >All → Staff</button>
            <button
              type="button"
              class="btn-outline"
              style="padding:4px 9px;font-size:11px;${allStudent ? 'background:var(--secondary);color:#fff;border-color:var(--secondary);' : ''}"
              title="Set every person in this row to Student"
              onclick="applyRoleToRow('${prefix}', '${meta.key}', 'Student')"
            >All → Student</button>
            <select
              class="cell-mini-select"
              style="width:auto;min-width:130px;padding:4px 7px;"
              aria-label="Apply Faculty to whole ${label}"
              onchange="applySelectToRow('${prefix}', '${meta.key}', 'faculty', 'faculty', this.value)"
            >${rowFacOpts}</select>
            <select
              class="cell-mini-select"
              style="width:auto;min-width:140px;padding:4px 7px;"
              aria-label="Apply Appointment to whole ${label}"
              onchange="applySelectToRow('${prefix}', '${meta.key}', 'appointment', 'appointment', this.value)"
            >${rowApptOpts}</select>
            <button type="button" class="btn-outline" style="padding:5px 10px;font-size:12px;" onclick="addRollCell('${prefix}', '${meta.key}', '${meta.defaultRole}')">
              + Add Name Cell
            </button>
          </div>
        </div>
        <div class="${cellsClass}">
          ${cellsHtml || '<span class="roll-empty-hint">No cells yet — click + Add Name Cell, or drag a name here</span>'}
        </div>
      </div>
    `;
  }).join('');
}

function applyRoleToRow(prefix, rowKey, roleVal) {
  const list = ROLL_EDITORS[prefix][rowKey] || [];
  list.forEach((cell) => {
    cell.role = roleVal;
  });
  renderRollEditor(prefix);
}

async function applySelectToRow(prefix, rowKey, prop, groupKey, val) {
  if (!val) return;
  let chosen = val;
  if (val === OTHER_SENTINEL) {
    chosen = await promptAndSaveGroupTag(groupKey, getGroupLabel(groupKey));
    if (!chosen) {
      renderRollEditor(prefix);
      return;
    }
  }
  const list = ROLL_EDITORS[prefix][rowKey] || [];
  list.forEach((cell) => {
    cell[prop] = chosen;
  });
  renderRollEditor(prefix);
}

function addRollCell(prefix, rowKey, defaultRole = 'Student') {
  ROLL_EDITORS[prefix][rowKey].push(emptyRollCell(defaultRole));
  renderRollEditor(prefix);
}

function removeRollCell(prefix, rowKey, idx) {
  ROLL_EDITORS[prefix][rowKey].splice(idx, 1);
  renderRollEditor(prefix);
}

function updateRollCellName(prefix, rowKey, idx, val) {
  if (ROLL_EDITORS[prefix][rowKey][idx]) {
    ROLL_EDITORS[prefix][rowKey][idx].name = val;
  }
}

function updateRollCellProp(prefix, rowKey, idx, prop, val) {
  if (ROLL_EDITORS[prefix][rowKey][idx]) {
    ROLL_EDITORS[prefix][rowKey][idx][prop] = val;
  }
}

function updateRollCellCustomProp(prefix, rowKey, idx, fieldKey, val) {
  const cell = ROLL_EDITORS[prefix][rowKey][idx];
  if (!cell) return;
  if (!cell.custom || typeof cell.custom !== 'object') cell.custom = {};
  cell.custom[fieldKey] = val;
}

async function updateRollCellSelect(prefix, rowKey, idx, prop, groupKey, val, appliesToRole = '') {
  const cell = ROLL_EDITORS[prefix][rowKey][idx];
  if (!cell) return;
  if (val === OTHER_SENTINEL) {
    const saved = await promptAndSaveGroupTag(groupKey, getGroupLabel(groupKey), appliesToRole);
    cell[prop] = saved || (prop === 'role' ? 'Student' : '');
    renderRollEditor(prefix);
    return;
  }
  cell[prop] = val;
  if (prop === 'role') {
    renderRollEditor(prefix);
  }
}

async function updateRollCellCustomSelect(prefix, rowKey, idx, fieldKey, groupKey, val) {
  const cell = ROLL_EDITORS[prefix][rowKey][idx];
  if (!cell) return;
  if (!cell.custom || typeof cell.custom !== 'object') cell.custom = {};
  if (val === OTHER_SENTINEL) {
    const saved = await promptAndSaveGroupTag(groupKey, getGroupLabel(groupKey));
    cell.custom[fieldKey] = saved || '';
    renderRollEditor(prefix);
    return;
  }
  cell.custom[fieldKey] = val;
}

function getCleanRollPayload(prefix) {
  const clean = (arr, defaultRole) =>
    (arr || [])
      .map((c) => {
        const pTags = Array.isArray(c.personTags)
          ? c.personTags.map((t) => String(t).trim()).filter(Boolean)
          : String(c.personTags || '')
              .split(',')
              .map((t) => t.trim())
              .filter(Boolean);
        const customClean = {};
        Object.entries(c.custom || {}).forEach(([k, v]) => {
          const s = String(v || '').trim();
          if (s) customClean[k] = s;
        });
        return {
          name: String(c.name || '').trim(),
          role: String(c.role || defaultRole).trim() || defaultRole,
          appointment: String(c.appointment || '').trim(),
          faculty: String(c.faculty || '').trim(),
          personTags: pTags,
          custom: customClean,
        };
      })
      .filter((c) => c.name);
  return {
    sitting: clean(ROLL_EDITORS[prefix].sitting, 'Student'),
    standing1: clean(ROLL_EDITORS[prefix].standing1, 'Student'),
    standing2: clean(ROLL_EDITORS[prefix].standing2, 'Student'),
  };
}

function setNamedRollLayout(mode) {
  namedRollLayout = mode === 'column' ? 'column' : 'row';
  document.getElementById('roll-mode-row').classList.toggle('active', namedRollLayout === 'row');
  document.getElementById('roll-mode-col').classList.toggle('active', namedRollLayout === 'column');
  renderRollEditor('up');
}

function updateUploadPreview() {
  const wrap = document.getElementById('up-preview-wrap');
  const preview = document.getElementById('up-preview-img');
  if (!preview || !wrap) return;
  if (uploadedDataUrl) {
    preview.src = uploadedDataUrl;
    wrap.classList.add('visible');
  } else {
    preview.src = '';
    wrap.classList.remove('visible');
  }
}

function isCourseCategoryName(name) {
  return COURSE_CATEGORIES.has(name) || /course|lab/i.test(String(name || ''));
}

let BULK_QUEUE = [];

function chooseUploadMode(mode, openPicker = false) {
  const validModes = new Set(['course_pack', 'course', 'event', 'bulk', 'doc', 'doc_bulk']);
  selectedUploadMode = validModes.has(mode) ? mode : 'course';
  const packEl = document.getElementById('up-course-pack');
  const packBtn = document.getElementById('up-btn-course-pack');
  if (packBtn) packBtn.classList.toggle('active', selectedUploadMode === 'course_pack');
  if (packEl) packEl.style.display = selectedUploadMode === 'course_pack' ? '' : 'none';
  if (selectedUploadMode === 'course_pack') {
    ['course', 'event', 'bulk', 'doc', 'doc-bulk'].forEach((k) => document.getElementById(`up-btn-${k}`)?.classList.remove('active'));
    const heading = document.getElementById('up-heading');
    if (heading) heading.textContent = 'Upload by Course';
    const photoForm = document.getElementById('upload-photo-form');
    const docsStage = document.getElementById('up-docs-stage');
    const analyzeBtn = document.getElementById('up-analyze-btn');
    if (photoForm) photoForm.style.display = 'none';
    if (docsStage) docsStage.style.display = 'none';
    if (analyzeBtn) analyzeBtn.style.display = 'none';
    if (typeof toggleDocUploadCard === 'function') toggleDocUploadCard('none');
    if (typeof cpackInit === 'function') cpackInit();
    return;
  }
  const isPhotoBulk = selectedUploadMode === 'bulk';
  const isDocMode = selectedUploadMode === 'doc' || selectedUploadMode === 'doc_bulk';

  const btnCourse = document.getElementById('up-btn-course');
  const btnEvent = document.getElementById('up-btn-event');
  const btnBulk = document.getElementById('up-btn-bulk');
  const btnDoc = document.getElementById('up-btn-doc');
  const btnDocBulk = document.getElementById('up-btn-doc-bulk');
  if (btnCourse) btnCourse.classList.toggle('active', selectedUploadMode === 'course');
  if (btnEvent) btnEvent.classList.toggle('active', selectedUploadMode === 'event');
  if (btnBulk) btnBulk.classList.toggle('active', isPhotoBulk);
  if (btnDoc) btnDoc.classList.toggle('active', selectedUploadMode === 'doc');
  if (btnDocBulk) btnDocBulk.classList.toggle('active', selectedUploadMode === 'doc_bulk');

  const heading = document.getElementById('up-heading');
  if (heading) {
    const titles = {
      course: 'Upload Course Photograph',
      event: 'Upload Event Photograph',
      bulk: 'Bulk Upload Photographs',
      doc: 'Upload Knowledge Document',
      doc_bulk: 'Bulk Upload Knowledge Documents',
    };
    heading.textContent = titles[selectedUploadMode] || 'Upload Course Photograph';
  }

  const photoForm = document.getElementById('upload-photo-form');
  const docsStage = document.getElementById('up-docs-stage');
  const analyzeBtn = document.getElementById('up-analyze-btn');

  if (isDocMode) {
    if (photoForm) photoForm.style.display = 'none';
    if (analyzeBtn) analyzeBtn.style.display = 'none';
    if (docsStage) docsStage.style.display = 'flex';
    if (typeof toggleDocUploadCard === 'function') {
      toggleDocUploadCard(selectedUploadMode === 'doc_bulk' ? 'bulk' : 'single');
    }
    return;
  }

  if (docsStage) docsStage.style.display = 'none';
  if (typeof toggleDocUploadCard === 'function') toggleDocUploadCard('none');
  if (photoForm) photoForm.style.display = 'flex';

  const singleFileWrap = document.getElementById('up-single-file-wrap');
  const ocrBand = document.getElementById('up-ocr-band');
  const singleFormBand = document.getElementById('up-single-form-band');
  const previewWrap = document.getElementById('up-preview-wrap');
  const bulkPanel = document.getElementById('up-bulk-panel');

  if (analyzeBtn) analyzeBtn.style.display = isPhotoBulk ? 'none' : 'inline-flex';
  if (singleFileWrap) singleFileWrap.style.display = isPhotoBulk ? 'none' : '';
  if (ocrBand) ocrBand.style.display = isPhotoBulk ? 'none' : '';
  if (singleFormBand) singleFormBand.style.display = isPhotoBulk ? 'none' : '';
  if (previewWrap) {
    if (isPhotoBulk) previewWrap.classList.remove('visible');
    else updateUploadPreview();
  }
  if (bulkPanel) bulkPanel.style.display = isPhotoBulk ? 'flex' : 'none';

  if (isPhotoBulk) {
    renderBulkQueue();
    if (openPicker) {
      const bulkInput = document.getElementById('up-bulk-files');
      if (bulkInput) {
        bulkInput.value = '';
        bulkInput.click();
      }
    }
    return;
  }

  const catEl = document.getElementById('up-category');
  if (catEl && catEl.options.length) {
    const opts = [...catEl.options].map((o) => o.value).filter((v) => v && v !== OTHER_SENTINEL);
    if (selectedUploadMode === 'event') {
      if (isCourseCategoryName(catEl.value) || !catEl.value) {
        const preferred = opts.includes('Ceremonial Parade')
          ? 'Ceremonial Parade'
          : (opts.find((v) => !isCourseCategoryName(v)) || opts[0] || '');
        if (preferred) catEl.value = preferred;
      }
      const bn = document.getElementById('up-batch');
      if (bn) bn.value = '';
    } else {
      if (!isCourseCategoryName(catEl.value) || !catEl.value) {
        const preferred = opts.includes('Course Portrait')
          ? 'Course Portrait'
          : (opts.find((v) => isCourseCategoryName(v)) || opts[0] || '');
        if (preferred) catEl.value = preferred;
      }
    }
  }

  applyDynamicFieldConfigs();
  if (typeof renderTagBuilder === 'function') renderTagBuilder('up');

  if (openPicker) {
    const fileEl = document.getElementById('up-file');
    if (fileEl) {
      fileEl.value = '';
      fileEl.click();
    }
  }
}

function slugFilenamePart(raw, maxLen = 32) {
  return String(raw || '')
    .trim()
    .replace(/[^A-Za-z0-9]+/g, '_')
    .replace(/^_+|_+$/g, '')
    .slice(0, maxLen)
    .replace(/^_+|_+$/g, '');
}

function previewRenamedImageName(tagsStr, monthStr, origFilename, accessionId = '') {
  const tagList = Array.isArray(tagsStr)
    ? tagsStr
    : String(tagsStr || '').split(',').map((s) => s.trim()).filter(Boolean);
  const extMatch = String(origFilename || '').match(/\.([A-Za-z0-9]+)$/);
  const ext = extMatch ? extMatch[1].toLowerCase().replace('jpeg', 'jpg') : 'jpg';
  const slugs = [];
  tagList.forEach((t) => {
    const s = slugFilenamePart(t, 28);
    if (s && !slugs.some((x) => x.toLowerCase() === s.toLowerCase()) && slugs.length < 2) {
      slugs.push(s);
    }
  });
  const tagPart = slugs.join('_').slice(0, 44).replace(/_+$/, '');
  const monthPart = slugFilenamePart(monthStr, 16);
  if (tagPart && monthPart) return `${tagPart}_${monthPart}.${ext}`;
  if (tagPart) return `${tagPart}.${ext}`;
  if (monthPart && accessionId) return `${accessionId.replace(/[^A-Za-z0-9_-]+/g, '-')}_${monthPart}.${ext}`;
  return origFilename || `photo.${ext}`;
}

function readFileAsDataUrl(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ''));
    reader.onerror = () => reject(new Error('Failed to read file'));
    reader.readAsDataURL(file);
  });
}

async function handleBulkFilesSelected(e) {
  const files = Array.from((e.target && e.target.files) || []);
  if (!files.length) return;
  const defaultType = (document.getElementById('bulk-default-type') || {}).value || 'course';
  const defaultCat = defaultType === 'event' ? 'Ceremonial Parade' : 'Course Portrait';
  for (let i = 0; i < files.length; i += 1) {
    const f = files[i];
    try {
      const dataUrl = await readFileAsDataUrl(f);
      const cleanBase = f.name.replace(/\.[^/.]+$/, '').replace(/[_-]+/g, ' ').trim();
      BULK_QUEUE.push({
        uid: `bulk_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`,
        filename: f.name || `photo_${i + 1}.jpg`,
        dataUrl,
        status: 'pending',
        statusText: 'Queued for OCR',
        accessionId: '',
        title: cleanBase || `Photo ${BULK_QUEUE.length + 1}`,
        category: defaultCat,
        wing: getDefaultWing(),
        courseName: '',
        batchNumber: '',
        captureDate: '',
        year: new Date().getFullYear(),
        captureMonth: '',
        caption: '',
        tags: '',
        namedRoll: { sitting: [], standing1: [], standing2: [] },
        savedFilename: '',
      });
    } catch (_) {}
  }
  renderBulkQueue();
  if (bulkBackgroundOcrEnabled()) await uploadAllForBackgroundOcr();
  else await processBulkQueue({ rescan: true });
}

function onBulkDefaultTypeChange() {
  const defaultType = (document.getElementById('bulk-default-type') || {}).value || 'course';
  const defaultCat = defaultType === 'event' ? 'Ceremonial Parade' : 'Course Portrait';
  BULK_QUEUE.forEach((item) => {
    if (item.status !== 'saved') {
      item.category = defaultCat;
      if (defaultType === 'event') {
        item.courseName = '';
        item.batchNumber = '';
      }
    }
  });
  renderBulkQueue();
}

function updateBulkItemField(idx, field, value) {
  const item = BULK_QUEUE[idx];
  if (!item) return;
  item[field] = value;
  if (field === 'captureDate' && value) {
    const parts = String(value).split('-');
    if (parts.length === 3) {
      if (parts[0]) item.year = Number(parts[0]) || item.year;
      const mIdx = Number(parts[1]);
      if (mIdx >= 1 && mIdx <= 12) item.captureMonth = MONTH_NAMES[mIdx];
      const yEl = document.getElementById(`bulk-year-${idx}`);
      const mEl = document.getElementById(`bulk-month-${idx}`);
      if (yEl) yEl.value = item.year;
      if (mEl) mEl.value = item.captureMonth;
    }
  }
  const previewEl = document.getElementById(`bulk-rename-${idx}`);
  if (previewEl) {
    previewEl.textContent = item.savedFilename
      ? `Saved: ${item.savedFilename}`
      : `Rename: ${previewRenamedImageName(item.tags, item.captureMonth, item.filename, item.accessionId)}`;
  }
}

function removeBulkItem(idx) {
  BULK_QUEUE.splice(idx, 1);
  renderBulkQueue();
}

function clearBulkQueue() {
  const unsaved = BULK_QUEUE.filter((x) => x.status !== 'saved' && x.status !== 'queued-ocr');
  if (unsaved.length && unsaved.length !== BULK_QUEUE.length) {
    BULK_QUEUE = unsaved;
  } else {
    BULK_QUEUE = [];
  }
  const inp = document.getElementById('up-bulk-files');
  if (inp) inp.value = '';
  renderBulkQueue();
}

let BULK_RUNNING = false;
let BULK_RUN_ID = 0;

function bulkReservedAccessionIds(except) {
  // IDs claimed by other unsaved rows of the queue, so the server never suggests them twice.
  return BULK_QUEUE.filter((x) => x !== except && x.status !== 'saved' && x.status !== 'queued-ocr' && x.accessionId).map((x) => String(x.accessionId));
}

function setBulkButtonsBusy(busy) {
  const scanBtn = document.getElementById('bulk-scan-btn');
  const saveBtn = document.getElementById('bulk-save-btn');
  if (scanBtn) scanBtn.disabled = busy;
  if (saveBtn) saveBtn.disabled = busy;
}

// OCR one queue row. Returns true when fields were filled.
async function scanBulkItem(item, defaultType) {
  item.status = 'scanning';
  item.statusText = 'Scanning OCR...';
  renderBulkQueue();
  try {
    const res = await fetchWithServerRetry('/api/v1/photos/analyze', {
      method: 'POST',
      headers: authHeaders(),
      body: JSON.stringify({ imageUrl: item.dataUrl, filename: item.filename, reservedAccessionIds: bulkReservedAccessionIds(item) }),
    }, (msg) => { item.statusText = msg; renderBulkQueue(); });
    const data = await res.json().catch(() => ({}));
    if (!(res.ok && data.fields)) {
      item.status = 'error';
      item.statusText = `Skipped — OCR failed: ${(data && (data.message || data.error)) || `HTTP ${res.status}`}`;
      return false;
    }
    const f = data.fields;
    item.accessionId = f.accessionId || item.accessionId;
    item.title = f.title || item.title;
    if (f.category) {
      const wantEvent = defaultType === 'event';
      if ((wantEvent && !isCourseCategoryName(f.category)) || (!wantEvent && isCourseCategoryName(f.category))) {
        item.category = f.category;
      }
    }
    if (defaultType !== 'event') {
      item.wing = f.wing || item.wing;
      item.courseName = f.courseName || '';
      item.batchNumber = f.batchNumber || '';
      if (f.captureDate) item.captureDate = f.captureDate;
      if (f.caption) item.caption = f.caption;
      if (f.namedRoll) item.namedRoll = f.namedRoll;
      if (f.tags) item.tags = f.tags;
    } else {
      item.wing = '';
      item.batchNumber = '';
      item.captureDate = '';
      item.caption = '';
      item.namedRoll = { sitting: [], standing1: [], standing2: [] };
      item.courseName = f.courseName || '';
      if (f.tags) {
        const skip = new Set([f.wing, f.category].filter(Boolean).map((x) => x.toLowerCase()));
        item.tags = parseTagListCsv(f.tags).filter((t) => !skip.has(t.toLowerCase())).join(', ');
      }
    }
    if (f.year) item.year = Number(f.year) || item.year;
    if (f.captureMonth) item.captureMonth = f.captureMonth;
    else if (f.captureDate) {
      const mIdx = Number((f.captureDate.split('-')[1] || '0'));
      if (mIdx >= 1 && mIdx <= 12) item.captureMonth = MONTH_NAMES[mIdx];
    }
    item.scanned = true;
    item.status = 'ready';
    item.statusText = 'OCR done — auto-saving...';
    return true;
  } catch (err) {
    item.status = 'error';
    item.statusText = `Skipped — OCR failed: ${(err && err.message) || 'network error'}`;
    return false;
  }
}

function bulkPayloadFor(item, defaultType) {
  const isBulkEvent = defaultType === 'event';
  const courseName = String(item.courseName || '').trim();
  const batchNumber = isBulkEvent ? '' : String(item.batchNumber || '').trim();
  return {
    accessionId: isBulkEvent ? '' : String(item.accessionId || '').trim(),
    title: String(item.title || item.filename || 'Uploaded Photograph').trim(),
    category: item.category || (isBulkEvent ? 'Ceremonial Parade' : 'Course Portrait'),
    wing: isBulkEvent ? '' : (item.wing || getDefaultWing()),
    courseName,
    batchNumber,
    courseDesignation: [courseName, batchNumber].filter(Boolean).join(' '),
    location: isBulkEvent ? '' : 'Mhow, MP',
    captureDate: isBulkEvent ? '' : String(item.captureDate || '').trim(),
    year: Number(item.year) || new Date().getFullYear(),
    captureMonth: String(item.captureMonth || '').trim(),
    imageUrl: item.dataUrl,
    caption: isBulkEvent ? '' : String(item.caption || '').trim(),
    tags: item.tags || '',
    namedRoll: isBulkEvent ? { sitting: [], standing1: [], standing2: [] } : (item.namedRoll || { sitting: [], standing1: [], standing2: [] }),
    customMetadata: {},
    status: (STATE.settings || {}).bulkUploadStatus || 'draft',
  };
}

// Save one queue row. The server auto-increments a duplicate accession ID; if it still answers
// ACCESSION_EXISTS (older server / race) we retry with the next suffix. Returns the response data or null.
async function saveBulkItem(item, defaultType) {
  item.status = 'saving';
  item.statusText = 'Saving...';
  renderBulkQueue();
  const payload = bulkPayloadFor(item, defaultType);
  const requested = payload.accessionId;
  for (let attempt = 0; attempt < 4; attempt += 1) {
    try {
      const res = await fetchWithServerRetry('/api/v1/photos', { method: 'POST', headers: authHeaders(), body: JSON.stringify(payload) },
        (msg) => { item.statusText = msg; renderBulkQueue(); });
      const data = await res.json().catch(() => ({}));
      if (res.ok && data.photo) {
        item.status = 'saved';
        item.savedFilename = data.photo.imageFilename || data.photo.imageUrl || '';
        item.accessionId = data.photo.accessionId || item.accessionId;
        const bumped = requested && item.accessionId && item.accessionId.toUpperCase() !== requested.toUpperCase();
        item.statusText = `${item.savedFilename ? `Saved: ${item.savedFilename}` : 'Saved'}${bumped ? ` (ID ${requested} was taken → ${item.accessionId})` : ''}`;
        return data;
      }
      if (data && data.error === 'ACCESSION_EXISTS' && payload.accessionId) {
        const base = requested.replace(/-\d+$/, '');
        payload.accessionId = `${base}-${attempt + 2}`;
        continue;
      }
      item.status = 'error';
      item.statusText = `Skipped — save failed: ${(data && (data.message || data.error)) || `HTTP ${res.status}`}`;
      return null;
    } catch (err) {
      item.status = 'error';
      item.statusText = `Skipped — save failed: ${(err && err.message) || 'network error'}`;
      return null;
    }
  }
  item.status = 'error';
  item.statusText = 'Skipped — could not get a free accession ID';
  return null;
}

// Main pipeline: each photo is scanned and immediately saved before the next one starts.
// Any failure marks that photo "Skipped" (with the reason) and the queue moves on.
async function processBulkQueue({ rescan = true } = {}) {
  if (BULK_RUNNING) { renderBulkQueue(); return; } // new files are picked up by the running loop
  BULK_RUNNING = true;
  const runId = ++BULK_RUN_ID;
  setBulkButtonsBusy(true);
  const defaultType = (document.getElementById('bulk-default-type') || {}).value || 'course';
  let lastBootstrap = null;
  let savedNow = 0;
  let skipped = 0;
  try {
    for (;;) {
      const item = BULK_QUEUE.find((x) => x.status !== 'saved' && x.status !== 'queued-ocr' && x.lastRun !== runId);
      if (!item) break;
      item.lastRun = runId;
      const needsScan = rescan ? !item.scanned : false;
      if (needsScan) {
        const ok = await scanBulkItem(item, defaultType);
        if (!ok) { skipped += 1; renderBulkQueue(); continue; }
        if (!BULK_QUEUE.includes(item)) continue; // removed while scanning
      }
      const data = await saveBulkItem(item, defaultType);
      if (data) { savedNow += 1; lastBootstrap = data.bootstrap || lastBootstrap; } else { skipped += 1; }
      renderBulkQueue();
    }
  } finally {
    BULK_RUNNING = false;
    setBulkButtonsBusy(false);
  }
  if (lastBootstrap) applyBootstrap(lastBootstrap);
  renderBulkQueue();
  const statusEl = document.getElementById('bulk-status-text');
  if (statusEl && (savedNow || skipped)) {
    const bulkStatus = (STATE.settings || {}).bulkUploadStatus || 'draft';
    statusEl.style.color = skipped ? 'var(--danger)' : 'var(--success)';
    statusEl.textContent = `Saved ${savedNow} photograph${savedNow === 1 ? '' : 's'}`
      + (savedNow ? ` as ${bulkStatus === 'pending' ? 'Pending Review' : bulkStatus}` : '')
      + (skipped ? ` • ${skipped} skipped (see red notes — fix and press Save Remaining)` : '')
      + (savedNow && bulkStatus !== 'published' ? ' — verify and publish them from Manage.' : '.');
  }
}

// "Scan & Save All": OCR + save every unsaved photo one by one.
function scanAllBulkItems() { return processBulkQueue({ rescan: true }); }

// "Save Remaining": save unsaved rows as currently edited (no new OCR) — use after fixing skipped rows.
function saveAllBulkItems() { return processBulkQueue({ rescan: false }); }

function renderBulkQueue() {
  const container = document.getElementById('bulk-queue-list');
  const statusEl = document.getElementById('bulk-status-text');
  if (!container) return;

  const total = BULK_QUEUE.length;
  const savedCount = BULK_QUEUE.filter((x) => x.status === 'saved' || x.status === 'queued-ocr').length;
  if (statusEl) {
    statusEl.style.color = savedCount && savedCount === total ? 'var(--success)' : 'var(--secondary)';
    const skippedCount = BULK_QUEUE.filter((x) => x.status === 'error').length;
    statusEl.textContent = total
      ? `${BULK_RUNNING ? 'Auto-saving each photo as soon as its OCR finishes — ' : ''}${total} selected • ${savedCount} saved${skippedCount ? ` • ${skippedCount} skipped` : ''}`
      : 'Select photographs — each one is OCR-scanned and saved automatically, one after another (no need to press Save).';
  }

  if (!total) {
    container.innerHTML = '';
    return;
  }

  const defaultType = (document.getElementById('bulk-default-type') || {}).value || 'course';
  const isBulkEvent = defaultType === 'event';
  const cats = (STATE.categories || []).filter((c) => isBulkEvent ? !isCourseCategoryName(c.name) : true);
  const wings = getGroupOptions('wing').map((t) => t.canonicalLabel);

  container.innerHTML = BULK_QUEUE.map((item, idx) => {
    const isSaved = item.status === 'saved' || item.status === 'queued-ocr';
    const disabledAttr = isSaved ? 'disabled' : '';
    const badgeColor =
      item.status === 'saved'
        ? 'var(--success)'
        : (item.status === 'error' ? 'var(--danger)' : 'var(--secondary)');
    const catOpts = (cats.length ? cats : (STATE.categories || []))
      .map((c) => `<option value="${escapeHtml(c.name)}" ${c.name === item.category ? 'selected' : ''}>${escapeHtml(c.name)}</option>`)
      .join('');
    const wingOpts = wings
      .map((w) => `<option value="${escapeHtml(w)}" ${w === item.wing ? 'selected' : ''}>${escapeHtml(w)}</option>`)
      .join('');
    const monthOpts = ['<option value="">Month...</option>']
      .concat(MONTH_NAMES.slice(1).map((m) => `<option value="${m}" ${m === item.captureMonth ? 'selected' : ''}>${m}</option>`))
      .join('');
    const renameLabel = item.savedFilename
      ? `Saved: ${item.savedFilename}`
      : `Rename: ${previewRenamedImageName(item.tags, item.captureMonth, item.filename, item.accessionId)}`;

    return `
      <div class="bulk-item-card">
        <div class="bulk-thumb-col">
          <img class="bulk-thumb-img" src="${safeImageUrl(item.dataUrl)}" alt="${escapeHtml(item.filename)}" />
          <div class="font-mono" style="font-size:11px;color:var(--text-muted);word-break:break-all;">${escapeHtml(item.filename)}</div>
          <div class="font-mono" style="font-size:11px;font-weight:700;color:${badgeColor};">${escapeHtml(item.statusText)}</div>
          <div id="bulk-rename-${idx}" class="font-mono" style="font-size:11px;color:var(--primary);word-break:break-all;">${escapeHtml(renameLabel)}</div>
          ${!isSaved ? `<button type="button" class="btn-danger" onclick="removeBulkItem(${idx})">Remove</button>` : ''}
        </div>
        <div class="bulk-fields-grid">
          ${!isBulkEvent ? `<div>
            <label class="meta-label">Accession ID</label>
            <input class="input-control" ${disabledAttr} value="${escapeHtml(item.accessionId)}" oninput="updateBulkItemField(${idx}, 'accessionId', this.value)" />
          </div>` : ''}
          <div>
            <label class="meta-label">${isBulkEvent ? 'Event Name' : 'Title'}</label>
            <input class="input-control" ${disabledAttr} value="${escapeHtml(item.title)}" oninput="updateBulkItemField(${idx}, 'title', this.value)" />
          </div>
          <div>
            <label class="meta-label">Category</label>
            <select class="select-control" ${disabledAttr} onchange="updateBulkItemField(${idx}, 'category', this.value)">${catOpts}</select>
          </div>
          ${!isBulkEvent ? `<div>
            <label class="meta-label">Wing</label>
            <select class="select-control" ${disabledAttr} onchange="updateBulkItemField(${idx}, 'wing', this.value)">${wingOpts}</select>
          </div>` : ''}
          <div>
            <label class="meta-label">${isBulkEvent ? 'Course Name' : 'Course'}</label>
            <input class="input-control" ${disabledAttr} value="${escapeHtml(item.courseName)}" oninput="updateBulkItemField(${idx}, 'courseName', this.value)" />
          </div>
          ${!isBulkEvent ? `<div>
            <label class="meta-label">Batch</label>
            <input class="input-control" ${disabledAttr} value="${escapeHtml(item.batchNumber)}" oninput="updateBulkItemField(${idx}, 'batchNumber', this.value)" />
          </div>
          <div>
            <label class="meta-label">Date</label>
            <input type="date" class="input-control" ${disabledAttr} value="${escapeHtml(item.captureDate)}" onchange="updateBulkItemField(${idx}, 'captureDate', this.value)" />
          </div>` : ''}
          <div>
            <label class="meta-label">Year</label>
            <input id="bulk-year-${idx}" type="number" class="input-control" ${disabledAttr} value="${escapeHtml(item.year)}" oninput="updateBulkItemField(${idx}, 'year', this.value)" />
          </div>
          <div>
            <label class="meta-label">Month</label>
            <select id="bulk-month-${idx}" class="select-control" ${disabledAttr} onchange="updateBulkItemField(${idx}, 'captureMonth', this.value)">${monthOpts}</select>
          </div>
          <div style="grid-column:1 / -1;">
            <label class="meta-label">Tags (comma-separated)</label>
            <input class="input-control" ${disabledAttr} value="${escapeHtml(item.tags)}" oninput="updateBulkItemField(${idx}, 'tags', this.value)" />
          </div>
          ${!isBulkEvent ? `<div style="grid-column:1 / -1;">
            <label class="meta-label">Caption</label>
            <input class="input-control" ${disabledAttr} value="${escapeHtml(item.caption)}" oninput="updateBulkItemField(${idx}, 'caption', this.value)" />
          </div>` : ''}
        </div>
      </div>
    `;
  }).join('');
}

function startUploadFlow(mode, openPicker = false) {
  if (!STATE.authenticated || !STATE.currentUser) {
    openLoginModal();
    return;
  }
  switchView('upload');
  chooseUploadMode(mode, openPicker);
}

async function handleUploadCategoryChange(val) {
  if (val === OTHER_SENTINEL) {
    await handleCategoryOther('up-category', val);
    const updated = document.getElementById('up-category').value;
    if (updated) chooseUploadMode(isCourseCategoryName(updated) ? 'course' : 'event', false);
    return;
  }
  chooseUploadMode(isCourseCategoryName(val) ? 'course' : 'event', false);
}

function handleLocalImageFile(e) {
  const file = e.target.files && e.target.files[0];
  if (!file) {
    uploadedDataUrl = '';
    uploadedFileName = '';
    updateUploadPreview();
    return;
  }
  const sizeErr = typeof checkUploadSize === 'function' ? checkUploadSize(file) : '';
  if (sizeErr) {
    const fb = document.getElementById('upload-feedback');
    if (fb) {
      fb.style.color = 'var(--danger)';
      fb.textContent = sizeErr;
    }
    e.target.value = '';
    return;
  }
  uploadedFileName = file.name || 'uploaded_photo.jpg';
  const reader = new FileReader();
  reader.onload = () => {
    uploadedDataUrl = reader.result;
    updateUploadPreview();
    if ((STATE.settings || {}).autoOcrOnUpload !== false) {
      analyzeUploadedPhoto();
    }
  };
  reader.readAsDataURL(file);
}

const MONTH_NAMES = [
  '', 'January', 'February', 'March', 'April', 'May', 'June',
  'July', 'August', 'September', 'October', 'November', 'December',
];

function syncYearMonthFromDate(prefix) {
  const dateEl = document.getElementById(`${prefix}-date`);
  if (!dateEl || !dateEl.value) return;
  const parts = dateEl.value.split('-');
  if (parts.length === 3) {
    const yEl = document.getElementById(`${prefix}-year`);
    const mEl = document.getElementById(`${prefix}-month`);
    if (yEl && parts[0]) yEl.value = Number(parts[0]);
    if (mEl) {
      const mIdx = Number(parts[1]);
      if (mIdx >= 1 && mIdx <= 12) mEl.value = MONTH_NAMES[mIdx];
    }
  }
}

async function analyzeUploadedPhoto() {
  const statusEl = document.getElementById('up-ocr-status');
  const ocrPreview = document.getElementById('up-ocr-preview');
  const btn = document.getElementById('up-analyze-btn');
  if (!uploadedDataUrl) {
    statusEl.style.color = 'var(--danger)';
    statusEl.textContent = 'Please upload a photograph file first.';
    return;
  }
  const filename = uploadedFileName || 'uploaded_photo.jpg';

  if (btn) btn.disabled = true;
  statusEl.style.color = 'var(--secondary)';
  statusEl.textContent = 'Scanning photograph...';

  try {
    const res = await fetch('/api/v1/photos/analyze', {
      method: 'POST',
      headers: authHeaders(),
      body: JSON.stringify({ imageUrl: uploadedDataUrl, filename }),
    });
    const data = await res.json();
    if (!res.ok) {
      statusEl.style.color = 'var(--danger)';
      statusEl.textContent = data.message || data.error || 'Analysis failed.';
      return;
    }

    ocrPreview.value = data.ocrText || '(No text detected)';
    renderContextCorrection('up-ocr-preview', data);
    const f = data.fields || {};
    const wantEvent = selectedUploadMode === 'event';
    if (!wantEvent && f.accessionId) document.getElementById('up-accession').value = f.accessionId;
    if (f.title) document.getElementById('up-title').value = f.title;
    if (f.category) {
      const catIsCourse = isCourseCategoryName(f.category);
      if (wantEvent && !catIsCourse) {
        document.getElementById('up-category').value = f.category;
      } else if (!wantEvent && catIsCourse) {
        document.getElementById('up-category').value = f.category;
      }
    }
    if (!wantEvent && f.wing) {
      const wEl = document.getElementById('up-wing');
      if (![...wEl.options].some((o) => o.value === f.wing)) {
        const opt = new Option(f.wing, f.wing, true, true);
        wEl.insertBefore(opt, wEl.lastElementChild);
      }
      wEl.value = f.wing;
    }
    document.getElementById('up-course-name').value = f.courseName || '';
    if (wantEvent) {
      document.getElementById('up-batch').value = '';
      document.getElementById('up-date').value = '';
      document.getElementById('up-caption').value = '';
    } else {
      document.getElementById('up-batch').value = f.batchNumber || '';
      if (f.captureDate) document.getElementById('up-date').value = f.captureDate;
      if (f.caption) document.getElementById('up-caption').value = f.caption;
    }
    if (f.year) document.getElementById('up-year').value = f.year;
    document.getElementById('up-month').value = f.captureMonth || '';
    if (f.captureDate && (!f.year || !f.captureMonth)) {
      const parts = String(f.captureDate).split('-');
      if (parts.length === 3) {
        if (!f.year && parts[0]) document.getElementById('up-year').value = Number(parts[0]);
        if (!f.captureMonth) {
          const mIdx = Number(parts[1]);
          if (mIdx >= 1 && mIdx <= 12) document.getElementById('up-month').value = MONTH_NAMES[mIdx];
        }
      }
    }
    if (f.tags) {
      if (wantEvent) {
        const skip = new Set([f.wing, f.category].filter(Boolean).map((x) => x.toLowerCase()));
        document.getElementById('up-tags').value = parseTagListCsv(f.tags).filter((t) => !skip.has(t.toLowerCase())).join(', ');
      } else {
        document.getElementById('up-tags').value = f.tags;
      }
    } else if (wantEvent) {
      document.getElementById('up-tags').value = '';
    }
    renderTagBuilder('up');
    renderCustomFields('up', wantEvent ? {} : (f.customMetadata || {}));

    if (wantEvent) {
      ROLL_EDITORS.up = {
        sitting: [emptyRollCell('Student')],
        standing1: [emptyRollCell('Student')],
        standing2: [emptyRollCell('Student')],
      };
    } else {
      const nr = f.namedRoll || {};
      ROLL_EDITORS.up.sitting = normalizeEntryList(nr.sitting, 'Student');
      ROLL_EDITORS.up.standing1 = normalizeEntryList(nr.standing1, 'Student');
      ROLL_EDITORS.up.standing2 = normalizeEntryList(nr.standing2, 'Student');
      if (!ROLL_EDITORS.up.sitting.length) ROLL_EDITORS.up.sitting = [emptyRollCell('Student')];
      if (!ROLL_EDITORS.up.standing1.length) ROLL_EDITORS.up.standing1 = [emptyRollCell('Student')];
      if (!ROLL_EDITORS.up.standing2.length) ROLL_EDITORS.up.standing2 = [emptyRollCell('Student')];
    }
    renderRollEditor('up');

    statusEl.style.color = 'var(--success)';
    statusEl.textContent = 'Details extracted.';
  } catch (err) {
    statusEl.style.color = 'var(--danger)';
    statusEl.textContent = 'Auto-fill unavailable. Enter details manually.';
  } finally {
    if (btn) btn.disabled = false;
  }
}

function resetUploadFormClean() {
  uploadedDataUrl = '';
  uploadedFileName = '';
  document.getElementById('upload-photo-form').reset();
  document.getElementById('up-ocr-preview').value = '';
  renderContextCorrection('up-ocr-preview', null);
  document.getElementById('up-ocr-status').style.color = 'var(--secondary)';
  document.getElementById('up-ocr-status').textContent = 'Select an image to extract details.';
  ROLL_EDITORS.up = {
    sitting: [emptyRollCell('Student')],
    standing1: [emptyRollCell('Student')],
    standing2: [emptyRollCell('Student')],
  };
  updateUploadPreview();
  renderCustomFields('up', {});
  renderTagBuilder('up');
  renderRollEditor('up');
  chooseUploadMode(selectedUploadMode, false);
}

function parseTagListCsv(raw) {
  const out = [];
  const seen = new Set();
  String(raw || '')
    .split(',')
    .map((t) => t.trim())
    .filter(Boolean)
    .forEach((t) => {
      const k = t.toLowerCase();
      if (!seen.has(k)) {
        seen.add(k);
        out.push(t);
      }
    });
  return out;
}

function renderTagBuilder(prefix) {
  const inputEl = document.getElementById(`${prefix}-tags`);
  const chipsEl = document.getElementById(`${prefix}-tag-chips`);
  const suggEl = document.getElementById(`${prefix}-suggested-tags`);
  if (!inputEl || !chipsEl) return;

  const activeTags = parseTagListCsv(inputEl.value);
  const activeLower = new Set(activeTags.map((t) => t.toLowerCase()));

  chipsEl.innerHTML = activeTags
    .map(
      (t) =>
        `<span class="tag-chip" style="background:#EEF4EC;border-color:var(--primary);display:inline-flex;align-items:center;gap:6px;">#${escapeHtml(t)} <button type="button" aria-label="Remove tag ${escapeHtml(t)}" onclick="removeTagChip('${prefix}','${escapeJsAttr(t)}')" style="border:none;background:none;cursor:pointer;font-weight:700;color:var(--primary);padding:0 2px;">×</button></span>`
    )
    .join('');

  if (suggEl) {
    const isEditEvent = prefix === 'edit' && !isCourseCategoryName(document.getElementById('edit-category')?.value || '');
    const isUpEvent = prefix === 'up' && selectedUploadMode === 'event';
    const isEventTagMode = isUpEvent || isEditEvent;
    const pool = isEventTagMode
      ? [...new Set((STATE.tags || []).filter((t) => (t.groupKey || t.namespace) === 'subject').map((t) => t.canonicalLabel).filter(Boolean))]
      : [...new Set(['Signal Wing', 'Course Portrait', 'Convocation', 'Faculty', ...(STATE.tags || []).map((t) => t.canonicalLabel).filter(Boolean)])];
    const remaining = pool.filter((t) => !activeLower.has(t.toLowerCase())).slice(0, 12);
    suggEl.innerHTML = remaining.length
      ? `<span class="font-mono" style="font-size:10px;color:var(--text-muted);">Quick add:</span>` +
        remaining
          .map(
            (t) =>
              `<button type="button" class="tag-chip" style="cursor:pointer;" onclick="toggleTagChip('${prefix}','${escapeJsAttr(t)}')">+ ${escapeHtml(t)}</button>`
          )
          .join('')
      : '';
  }
}

function addTagOption(prefix) {
  const addInput = document.getElementById(`${prefix}-add-tag-input`);
  if (!addInput) return;
  const val = addInput.value.trim();
  if (!val) return;
  toggleTagChip(prefix, val, true);
  addInput.value = '';
}

function toggleTagChip(prefix, label, forceAdd = false) {
  const inputEl = document.getElementById(`${prefix}-tags`);
  if (!inputEl) return;
  const list = parseTagListCsv(inputEl.value);
  const clean = String(label || '').trim();
  if (!clean) return;
  const idx = list.findIndex((t) => t.toLowerCase() === clean.toLowerCase());
  if (idx >= 0) {
    if (!forceAdd) list.splice(idx, 1);
  } else {
    list.push(clean);
  }
  inputEl.value = list.join(', ');
  renderTagBuilder(prefix);
}

function removeTagChip(prefix, label) {
  const inputEl = document.getElementById(`${prefix}-tags`);
  if (!inputEl) return;
  const list = parseTagListCsv(inputEl.value).filter((t) => t.toLowerCase() !== String(label || '').toLowerCase());
  inputEl.value = list.join(', ');
  renderTagBuilder(prefix);
}

function handleEventTypeChange(prefix, val) {
  const sel = document.getElementById(`${prefix}-event-type`);
  if (!sel) return;
  let chosen = val || sel.value;
  if (chosen === '__OTHER__') {
    const custom = window.prompt('Enter custom Event Type (e.g. Passing Out Parade, Adventure Camp):');
    if (!custom || !custom.trim()) {
      sel.value = prefix === 'up' ? 'Exercise' : '';
      return;
    }
    chosen = custom.trim();
    const opt = new Option(chosen, chosen, true, true);
    sel.insertBefore(opt, sel.lastElementChild);
    sel.value = chosen;
  }
  if (chosen && prefix === 'up' && selectedUploadMode === 'event') {
    toggleTagChip(prefix, chosen, true);
  }
}

async function submitPhotoUpload(e) {
  e.preventDefault();
  const fb = document.getElementById('upload-feedback');
  if (!uploadedDataUrl) {
    fb.style.color = 'var(--danger)';
    fb.textContent = 'Please select a photograph file before saving.';
    return;
  }
  fb.style.color = 'var(--secondary)';
  fb.textContent = 'Saving...';

  const isEvent = selectedUploadMode === 'event';
  const ct = currentUploadContentType();
  const active = (key) => isCoreFieldActive(key, ct);
  const courseName = active('courseName') ? document.getElementById('up-course-name').value.trim() : '';
  const batchNumber = active('batchNumber') ? document.getElementById('up-batch').value.trim() : '';
  const customMeta = collectCustomFields('up');
  const tagList = active('tags') ? parseTagListCsv(document.getElementById('up-tags').value) : [];
  const defaultLocation = (STATE.settings || {}).defaultLocation || '';

  const payload = {
    accessionId: active('accessionId') ? document.getElementById('up-accession').value.trim() : '',
    title: document.getElementById('up-title').value.trim(),
    category: document.getElementById('up-category').value,
    categories: typeof getChecklistCategories === 'function' ? getChecklistCategories('up-cat-checklist') : [],
    status: document.getElementById('up-status')?.value || (STATE.settings || {}).defaultPostStatus || 'published',
    wing: active('wing') ? document.getElementById('up-wing').value : '',
    courseName,
    batchNumber,
    courseDesignation: [courseName, batchNumber].filter(Boolean).join(' '),
    location: isEvent ? '' : defaultLocation,
    captureDate: active('captureDate') ? document.getElementById('up-date').value.trim() : '',
    year: Number(document.getElementById('up-year').value) || Number((STATE.settings || {}).defaultYear) || new Date().getFullYear(),
    captureMonth: active('captureMonth') ? document.getElementById('up-month').value : '',
    imageUrl: uploadedDataUrl,
    caption: active('caption') ? document.getElementById('up-caption').value.trim() : '',
    tags: tagList.join(', '),
    namedRoll: personFieldsApply(ct) ? getCleanRollPayload('up') : { sitting: [], standing1: [], standing2: [] },
    customMetadata: customMeta,
  };

  const res = await fetch('/api/v1/photos', {
    method: 'POST',
    headers: authHeaders(),
    body: JSON.stringify(payload),
  });
  const data = await res.json();
  if (!res.ok) {
    fb.style.color = 'var(--danger)';
    fb.textContent = data.message || data.error || 'Upload failed.';
    return;
  }
  resetUploadFormClean();
  if (typeof resetChecklist === 'function') resetChecklist('up-cat-checklist');
  fb.style.color = 'var(--success)';
  const statusNote = data.photo.status && data.photo.status !== 'published' ? ` Saved as ${data.photo.status === 'pending' ? 'Pending Review' : 'Draft'} — not yet visible on the kiosk.` : '';
  const accNote = data.accessionAdjusted ? ` Accession ID ${data.accessionAdjusted.requested} was already used, so it was saved as ${data.accessionAdjusted.assigned}.` : '';
  fb.textContent = `Uploaded ${data.photo.accessionId} — "${data.photo.title}"${data.photo.imageFilename ? ` (Saved as ${data.photo.imageFilename})` : ''}!${statusNote}${accNote}`;
  applyBootstrap(data.bootstrap);
}

function applyEditModalMode(isEvent) {
  const titleLbl = document.getElementById('edit-title-label');
  const courseLbl = document.getElementById('edit-course-label');
  if (titleLbl) titleLbl.textContent = isEvent ? 'Event Name *' : 'Photo Title *';
  if (courseLbl) courseLbl.textContent = isEvent ? 'Course Name' : 'Course';
  const ct = isEvent ? 'event_photo' : 'course_photo';
  document.querySelectorAll('#edit-photo-form [data-edit-field-key]').forEach((wrap) => {
    const key = wrap.getAttribute('data-edit-field-key');
    wrap.style.display = key === 'title' || isCoreFieldActive(key, ct) ? '' : 'none';
  });
  const rollPanel = document.getElementById('edit-named-roll-panel');
  if (rollPanel) rollPanel.style.display = personFieldsApply(ct) ? '' : 'none';
  const faceBtn = document.getElementById('edit-face-btn');
  if (faceBtn) faceBtn.style.display = !isEvent && isFaceRecognitionEnabled() ? 'inline-flex' : 'none';
}

function handleEditCategoryChange(val) {
  if (val === OTHER_SENTINEL) {
    handleCategoryOther('edit-category', val);
    return;
  }
  const isEvent = !isCourseCategoryName(val);
  applyEditModalMode(isEvent);
  renderCustomFields('edit', collectCustomFields('edit'));
  renderTagBuilder('edit');
  if (typeof renderCategoryChecklist === 'function') renderCategoryChecklist('edit-cat-checklist');
}

function openEditPhotoModal(photoId) {
  const p = findPhotoById(photoId);
  if (!p) return;
  const isEvent = !isCoursePhoto(p);
  document.getElementById('edit-photo-id').value = p.id;
  document.getElementById('edit-modal-heading').textContent = isEvent ? 'Edit Event Photograph' : `Edit Metadata — ${p.accessionId}`;
  document.getElementById('edit-title').value = p.title;
  document.getElementById('edit-category').value = p.category;
  const editWingEl = document.getElementById('edit-wing');
  if (p.wing && ![...editWingEl.options].some((o) => o.value === p.wing)) {
    editWingEl.insertBefore(new Option(p.wing, p.wing, true, true), editWingEl.lastElementChild);
  }
  editWingEl.value = p.wing || '';
  document.getElementById('edit-course-name').value = p.courseName || p.courseDesignation || '';
  document.getElementById('edit-batch').value = p.batchNumber || '';
  document.getElementById('edit-date').value = /^\d{4}-\d{2}-\d{2}$/.test(p.captureDate || '') ? p.captureDate : '';
  document.getElementById('edit-year').value = p.year || 2026;
  document.getElementById('edit-month').value = p.captureMonth || '';
  document.getElementById('edit-caption').value = p.caption || '';
  document.getElementById('edit-tags').value = (p.tags || []).join(', ');
  const statusSel = document.getElementById('edit-status');
  if (statusSel) statusSel.value = p.status === 'trash' ? 'draft' : (p.status || 'published');
  if (typeof setChecklistSelection === 'function') {
    setChecklistSelection('edit-cat-checklist', (p.categories || []).filter((c) => c !== p.category));
  }
  renderTagBuilder('edit');
  renderCustomFields('edit', p.customMetadata || {});
  const roll = p.namedRoll || {};
  ROLL_EDITORS.edit = {
    sitting: normalizeEntryList(roll.sitting, 'Student'),
    standing1: normalizeEntryList(roll.standing1, 'Student'),
    standing2: normalizeEntryList(roll.standing2, 'Student'),
  };
  if (typeof rollTableReset === 'function') rollTableReset(p.id);
  renderRollEditor('edit');
  applyEditModalMode(isEvent);
  const ocrSt = document.getElementById('edit-ocr-status');
  const ocrPrev = document.getElementById('edit-ocr-preview');
  if (ocrSt) {
    ocrSt.style.display = 'none';
    ocrSt.textContent = '';
  }
  if (ocrPrev) {
    ocrPrev.style.display = 'none';
    ocrPrev.value = '';
  }
  document.getElementById('edit-photo-feedback').textContent = '';
  if (typeof updateEditPhotoNav === 'function') updateEditPhotoNav(p.id);
  if (typeof showEditPhotoPreview === 'function') showEditPhotoPreview(p);
  document.getElementById('edit-photo-modal').classList.add('open');
}

async function rescanEditingPhotoOcr() {
  const photoId = document.getElementById('edit-photo-id').value;
  if (!photoId) return;
  const btn = document.getElementById('edit-rescan-ocr-btn');
  const st = document.getElementById('edit-ocr-status');
  const prev = document.getElementById('edit-ocr-preview');
  if (btn) btn.disabled = true;
  if (st) {
    st.style.display = 'block';
    st.textContent = 'Running offline RapidOCR + Local LLM extraction on saved photograph...';
  }
  try {
    const res = await fetch(`/api/v1/photos/${encodeURIComponent(photoId)}/rescan-ocr`, {
      method: 'POST',
      headers: authHeaders(),
      body: JSON.stringify({ apply: false }),
    });
    const data = await res.json();
    if (!res.ok) {
      if (st) st.textContent = (data && (data.message || data.error)) || 'OCR rescan failed.';
      return;
    }
    const f = data.fields || {};
    const editIsEvent = !isCourseCategoryName(document.getElementById('edit-category').value);
    if (f.title) document.getElementById('edit-title').value = f.title;
    if (f.category) {
      const catIsCourse = isCourseCategoryName(f.category);
      if ((editIsEvent && !catIsCourse) || (!editIsEvent && catIsCourse)) {
        document.getElementById('edit-category').value = f.category;
      }
    }
    if (!editIsEvent && f.wing) {
      const wSel = document.getElementById('edit-wing');
      if (![...wSel.options].some((o) => o.value === f.wing)) {
        wSel.insertBefore(new Option(f.wing, f.wing, true, true), wSel.lastElementChild);
      }
      wSel.value = f.wing;
    }
    if (f.courseName) document.getElementById('edit-course-name').value = f.courseName;
    if (!editIsEvent && f.batchNumber) document.getElementById('edit-batch').value = f.batchNumber;
    if (!editIsEvent && f.captureDate && /^\d{4}-\d{2}-\d{2}$/.test(f.captureDate)) {
      document.getElementById('edit-date').value = f.captureDate;
    }
    if (f.year) document.getElementById('edit-year').value = f.year;
    if (f.captureMonth) document.getElementById('edit-month').value = f.captureMonth;
    if (!editIsEvent && f.caption) document.getElementById('edit-caption').value = f.caption;
    if (Array.isArray(f.tags) && f.tags.length) {
      if (editIsEvent) {
        const skip = new Set([f.wing, f.category].filter(Boolean).map((x) => String(x).toLowerCase()));
        document.getElementById('edit-tags').value = f.tags.filter((t) => !skip.has(String(t).toLowerCase())).join(', ');
      } else {
        document.getElementById('edit-tags').value = f.tags.join(', ');
      }
      renderTagBuilder('edit');
    }
    if (!editIsEvent && f.namedRoll && typeof f.namedRoll === 'object') {
      ROLL_EDITORS.edit = {
        sitting: normalizeEntryList(f.namedRoll.sitting, 'Student'),
        standing1: normalizeEntryList(f.namedRoll.standing1, 'Student'),
        standing2: normalizeEntryList(f.namedRoll.standing2, 'Student'),
      };
      renderRollEditor('edit');
    }
    if (prev) {
      prev.style.display = 'block';
      prev.value = data.ocrText || '(No text detected)';
      renderContextCorrection('edit-ocr-preview', data);
    }
    if (st) {
      st.textContent = `Rescan complete (${data.ocrEngine || 'OCR'} • ${data.llmSource || 'parser'}). Review fields below and click Save Metadata Changes.`;
    }
  } finally {
    if (btn) btn.disabled = false;
  }
}

function closeEditPhotoModal(force = false) {
  if (!force && typeof rollTableDirty === 'function' && rollTableDirty()
    && !window.confirm('You have unsaved name changes. Close without saving them?')) return;
  document.getElementById('edit-photo-modal').classList.remove('open');
}

async function savePhotoMetadataEdits(e) {
  e.preventDefault();
  const photoId = document.getElementById('edit-photo-id').value;
  const editCategory = document.getElementById('edit-category').value;
  const isEvent = !isCourseCategoryName(editCategory);
  const ct = isEvent ? 'event_photo' : 'course_photo';
  const active = (key) => isCoreFieldActive(key, ct);
  const existing = findPhotoById(photoId) || {};
  const editCourseName = active('courseName') ? document.getElementById('edit-course-name').value.trim() : '';
  const editBatchNum = active('batchNumber') ? document.getElementById('edit-batch').value.trim() : '';
  const customMeta = collectCustomFields('edit');

  const payload = {
    title: document.getElementById('edit-title').value.trim(),
    category: editCategory,
    categories: typeof getChecklistCategories === 'function' ? getChecklistCategories('edit-cat-checklist') : undefined,
    status: document.getElementById('edit-status')?.value || existing.status || 'published',
    wing: active('wing') ? document.getElementById('edit-wing').value : '',
    courseName: editCourseName,
    batchNumber: editBatchNum,
    courseDesignation: [editCourseName, editBatchNum].filter(Boolean).join(' '),
    location: isEvent ? '' : (existing.location || (STATE.settings || {}).defaultLocation || ''),
    captureDate: active('captureDate') ? document.getElementById('edit-date').value.trim() : '',
    year: Number(document.getElementById('edit-year').value) || Number((STATE.settings || {}).defaultYear) || 2026,
    captureMonth: active('captureMonth') ? document.getElementById('edit-month').value : '',
    caption: active('caption') ? document.getElementById('edit-caption').value.trim() : '',
    tags: active('tags') ? document.getElementById('edit-tags').value : '',
    namedRoll: personFieldsApply(ct) ? getCleanRollPayload('edit') : { sitting: [], standing1: [], standing2: [] },
    customMetadata: customMeta,
  };

  const res = await fetch(`/api/v1/photos/${encodeURIComponent(photoId)}`, {
    method: 'PATCH',
    headers: authHeaders(),
    body: JSON.stringify(payload),
  });
  const data = await res.json();
  if (res.ok) {
    applyBootstrap(data.bootstrap);
    if (typeof EDIT_PHOTO_DIRTY !== 'undefined') EDIT_PHOTO_DIRTY = false;
    closeEditPhotoModal(true);
  } else {
    document.getElementById('edit-photo-feedback').textContent = data.message || data.error;
  }
}

async function deleteCurrentEditingPhoto() {
  const photoId = document.getElementById('edit-photo-id').value;
  const p = findPhotoById(photoId);
  if (!window.confirm(`Move "${p ? p.title : photoId}" to Trash? You can restore it from Manage → Trash.`)) return;
  const data = await runBulkRequest('photo', [photoId], 'trash');
  if (data) closeEditPhotoModal(true);
}

