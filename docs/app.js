const STOCKHOLM_TZ = 'Europe/Stockholm';
const ALL_VENUES_SLUG = '__alla__';

const state = {
  data: null,
  selectedVenueSlug: 'ostermalms-idrottsplats',
  selectedSurfaceSlug: 'all',
  selectedStickVariant: 'all',
  searchQuery: '',
  categoryFilter: 'all',
};

// --- Stockholm datum & tid (oberoende av besökarens lokala tidszon) ---
function getStockholmNow() {
  const parts = new Intl.DateTimeFormat('sv-SE', {
    timeZone: STOCKHOLM_TZ,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  }).formatToParts(new Date());
  const map = Object.fromEntries(parts.map((p) => [p.type, p.value]));
  return {
    date: `${map.year}-${map.month}-${map.day}`,
    time: `${map.hour === '24' ? '00' : map.hour}:${map.minute}`,
  };
}

function addDaysIso(isoDate, days) {
  const [y, m, d] = isoDate.split('-').map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d + days));
  return dt.toISOString().slice(0, 10);
}

const dayFormatter = new Intl.DateTimeFormat('sv-SE', {
  weekday: 'long',
  day: 'numeric',
  month: 'long',
  timeZone: 'UTC',
});

function formatDayHeading(isoDate, todayIso) {
  const [y, m, d] = isoDate.split('-').map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d));
  const raw = dayFormatter.format(dt);
  const capitalized = raw.charAt(0).toUpperCase() + raw.slice(1);
  if (isoDate === todayIso) return `Idag · ${capitalized}`;
  if (isoDate === addDaysIso(todayIso, 1)) return `Imorgon · ${capitalized}`;
  return capitalized;
}

// --- Tillgänglig Kopiera-knapp (Invoker Commands + fallback + VoiceOver-stöd) ---
const copyTimers = new WeakMap();
let lastCopyAnnouncement = '';

function legacyCopy(text) {
  const previousFocus = document.activeElement;
  const field = Object.assign(document.createElement('textarea'), { value: text });
  field.setAttribute('readonly', '');
  field.style.cssText = 'position:fixed;inset-block-start:0;opacity:0';
  document.body.append(field);
  field.select();
  try {
    return document.execCommand('copy');
  } finally {
    field.remove();
    previousFocus?.focus({ preventScroll: true });
  }
}

function reportCopyResult(button, ok) {
  const tip = button.nextElementSibling;
  clearTimeout(copyTimers.get(button));
  button.removeAttribute('data-copied');
  button.removeAttribute('data-failed');
  let message = ok ? 'Länk kopierad!' : 'Kunde inte kopiera';
  if (message === lastCopyAnnouncement) message += '\u00A0';
  lastCopyAnnouncement = message;

  if (tip) tip.textContent = '';
  void button.offsetWidth;
  button.setAttribute(ok ? 'data-copied' : 'data-failed', '');
  const labelEl = button.querySelector('.copy-label');
  if (labelEl && ok) labelEl.textContent = 'Kopierad!';
  requestAnimationFrame(() => {
    if (tip) tip.textContent = message;
  });

  copyTimers.set(
    button,
    setTimeout(() => {
      button.removeAttribute('data-copied');
      button.removeAttribute('data-failed');
      if (tip) tip.textContent = '';
      if (labelEl) labelEl.textContent = 'Kopiera länk';
    }, 2200),
  );
}

async function copyTargetText(button, target) {
  const text = target.matches('input, textarea') ? target.value.trim() : target.innerText.trim();
  if (!text) return;
  try {
    await navigator.clipboard.writeText(text);
    reportCopyResult(button, true);
  } catch {
    const ok = legacyCopy(text);
    reportCopyResult(button, ok);
  }
}

if ('CommandEvent' in window) {
  document.addEventListener(
    'command',
    (event) => {
      if (event.command === '--copy') {
        copyTargetText(event.source, event.target);
      }
    },
    true,
  );
} else {
  document.addEventListener('click', (event) => {
    if (event.defaultPrevented) return;
    const button = event.target.closest('button[command="--copy"]');
    if (!button) return;
    const target = document.getElementById(button.getAttribute('commandfor'));
    if (target) copyTargetText(button, target);
  });
}

// --- URL-synk med URLSearchParams ---
function readStateFromUrl(venues) {
  const params = new URL(window.location.href).searchParams;
  const plats = params.get('plats');
  const yta = params.get('yta');
  const klubba = params.get('klubba');

  if (plats === ALL_VENUES_SLUG || venues.some((v) => v.slug === plats)) {
    state.selectedVenueSlug = plats;
  } else if (!venues.some((v) => v.slug === state.selectedVenueSlug) && venues.length > 0) {
    state.selectedVenueSlug = venues[0].slug;
  }

  if (klubba && ['all', 'utan_klubba', 'endast_utan_klubba', 'med_klubba'].includes(klubba)) {
    state.selectedStickVariant = klubba;
  }

  if (yta) {
    state.selectedSurfaceSlug = yta;
  }
}

function syncUrlWithState() {
  const url = new URL(window.location.href);
  url.searchParams.set('plats', state.selectedVenueSlug);
  if (state.selectedSurfaceSlug && state.selectedSurfaceSlug !== 'all') {
    url.searchParams.set('yta', state.selectedSurfaceSlug);
  } else {
    url.searchParams.delete('yta');
  }
  if (state.selectedStickVariant && state.selectedStickVariant !== 'all') {
    url.searchParams.set('klubba', state.selectedStickVariant);
  } else {
    url.searchParams.delete('klubba');
  }
  window.history.replaceState(null, '', url);
}

// --- Filterlogik ---
function matchesStickVariant(ev, variant) {
  if (variant === 'all') return true;
  if (variant === 'utan_klubba') return ['utan_klubba', 'delad_is', 'allman'].includes(ev.stick_rule);
  if (variant === 'endast_utan_klubba') return ev.stick_rule === 'utan_klubba';
  if (variant === 'med_klubba') return ['med_klubba', 'delad_is'].includes(ev.stick_rule);
  return true;
}

function isEventOngoing(ev, nowSthlm) {
  return ev.date === nowSthlm.date && ev.start_time <= nowSthlm.time && nowSthlm.time < ev.end_time;
}

function getVenueStatusSummary(venue, eventsByVenue, nowSthlm) {
  if (venue.is_closed) {
    return { type: 'closed', label: 'Stängd för säsongen' };
  }
  const evs = eventsByVenue[venue.slug] ?? [];
  const ongoing = evs.find((e) => isEventOngoing(e, nowSthlm));
  if (ongoing) {
    return { type: 'open', label: `Öppet nu (till ${ongoing.end_time})` };
  }
  const laterToday = evs.find((e) => e.date === nowSthlm.date && e.start_time > nowSthlm.time);
  if (laterToday) {
    return { type: 'today', label: `Idag kl. ${laterToday.start_time}–${laterToday.end_time}` };
  }
  const nextFuture = evs.find((e) => e.date > nowSthlm.date);
  if (nextFuture) {
    return { type: 'upcoming', label: `Nästa: ${nextFuture.date.slice(5)} kl. ${nextFuture.start_time}` };
  }
  return { type: 'none', label: 'Inga publicerade tider' };
}

function createBadge(text, className) {
  const span = document.createElement('span');
  span.className = `badge ${className}`;
  span.textContent = text;
  return span;
}

function stickBadgeClass(rule) {
  if (rule === 'utan_klubba') return 'badge-utan-klubba';
  if (rule === 'med_klubba') return 'badge-med-klubba';
  if (rule === 'delad_is') return 'badge-delad-is';
  return 'badge-neutral';
}

function groupEventsByDate(events) {
  if (typeof Object.groupBy === 'function') {
    return Object.groupBy(events, (e) => e.date);
  }
  const map = Object.create(null);
  for (const e of events) {
    (map[e.date] ??= []).push(e);
  }
  return map;
}

// --- Rendering ---
function renderHeaderStatus() {
  const { data } = state;
  const updatedEl = document.getElementById('status-updated-text');
  const weeksEl = document.getElementById('status-weeks-text');

  const openCount = data.venues.filter((v) => !v.is_closed).length;
  const genDate = new Date(data.generated_at);
  const formattedTime = new Intl.DateTimeFormat('sv-SE', {
    timeZone: STOCKHOLM_TZ,
    dateStyle: 'medium',
    timeStyle: 'short',
  }).format(genDate);

  updatedEl.textContent = `${openCount} öppna isbanor · Scannad ${formattedTime}`;
  const weekLabels = (data.weeks ?? []).map((w) => w.label).join(' & ');
  weeksEl.textContent = weekLabels
    ? `Publicerade veckoscheman: ${weekLabels} + öppna parkisar`
    : 'Källa: motionera.stockholm';
}

function renderVenueList(nowSthlm, eventsByVenue) {
  const listEl = document.getElementById('venue-list');
  const countEl = document.getElementById('venue-count-status');
  const q = state.searchQuery.trim().toLowerCase();

  const filteredVenues = state.data.venues.filter((v) => {
    if (q) {
      const hay = `${v.name} ${v.district ?? ''} ${v.address ?? ''}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    if (state.categoryFilter === 'bokningsbar_anlaggning') {
      return v.category === 'bokningsbar_anlaggning';
    }
    if (state.categoryFilter === 'oppen_konstfrusen') {
      return v.category === 'oppen_konstfrusen';
    }
    if (state.categoryFilter === 'open_today') {
      const evs = eventsByVenue[v.slug] ?? [];
      return !v.is_closed && evs.some((e) => e.date === nowSthlm.date && e.end_time > nowSthlm.time);
    }
    return true;
  });

  countEl.textContent = `Visar ${filteredVenues.length} av ${state.data.venues.length} isbanor`;

  const items = [];

  // Samlad kalender för hela Stockholm högst upp om ingen textsökning exkluderar den
  if (!q || 'alla isbanor i stockholm'.includes(q)) {
    const liAll = document.createElement('li');
    const btnAll = document.createElement('button');
    btnAll.type = 'button';
    btnAll.className = 'venue-btn';
    if (state.selectedVenueSlug === ALL_VENUES_SLUG) {
      btnAll.setAttribute('aria-current', 'true');
    }
    const top = document.createElement('div');
    top.className = 'venue-btn-top';
    const nameSpan = document.createElement('span');
    nameSpan.className = 'venue-btn-name';
    nameSpan.textContent = 'Alla isbanor i Stockholm';
    top.append(nameSpan, createBadge('Samlad', 'badge-neutral'));

    const sub = document.createElement('div');
    sub.className = 'venue-btn-sub';
    sub.textContent = `Hela stadens schema i en kalender (${state.data.venues.length} platser)`;

    btnAll.append(top, sub);
    btnAll.addEventListener('click', () => {
      state.selectedVenueSlug = ALL_VENUES_SLUG;
      state.selectedSurfaceSlug = 'all';
      syncUrlWithState();
      renderAll();
    });
    liAll.append(btnAll);
    items.push(liAll);
  }

  for (const venue of filteredVenues) {
    const li = document.createElement('li');
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'venue-btn';
    if (venue.slug === state.selectedVenueSlug) {
      btn.setAttribute('aria-current', 'true');
    }

    const status = getVenueStatusSummary(venue, eventsByVenue, nowSthlm);

    const top = document.createElement('div');
    top.className = 'venue-btn-top';
    const nameSpan = document.createElement('span');
    nameSpan.className = 'venue-btn-name';
    nameSpan.textContent = venue.name;
    top.append(nameSpan);

    if (status.type === 'open') {
      top.append(createBadge('Öppet nu', 'badge-open'));
    } else if (status.type === 'closed') {
      top.append(createBadge('Stängd', 'badge-closed'));
    }

    const sub = document.createElement('div');
    sub.className = 'venue-btn-sub';
    const catLabel = venue.category === 'bokningsbar_anlaggning' ? 'Ishall / IP' : 'Öppen parkis';
    const parts = [venue.district, catLabel, status.type !== 'open' && status.type !== 'closed' ? status.label : null].filter(Boolean);
    sub.textContent = parts.join(' · ');

    btn.append(top, sub);
    btn.addEventListener('click', () => {
      state.selectedVenueSlug = venue.slug;
      state.selectedSurfaceSlug = 'all';
      syncUrlWithState();
      renderAll();
    });

    li.append(btn);
    items.push(li);
  }

  listEl.replaceChildren(...items);
}

function buildAbsoluteFeedUrl(relativeFeedPath) {
  return new URL(`./${relativeFeedPath}`, window.location.href).href;
}

function renderSubscriptionLinks(relativeFeedPath, calendarTitle) {
  const httpsUrl = buildAbsoluteFeedUrl(relativeFeedPath);
  const webcalUrl = httpsUrl.replace(/^https?:\/\//i, 'webcal://');

  const input = document.getElementById('ics-url-input');
  input.value = httpsUrl;

  const googleBtn = document.getElementById('btn-google-cal');
  googleBtn.href = `https://calendar.google.com/calendar/r?cid=${encodeURIComponent(webcalUrl)}`;

  const outlookLiveBtn = document.getElementById('btn-outlook-live');
  outlookLiveBtn.href = `https://outlook.live.com/calendar/0/addfromweb?url=${encodeURIComponent(httpsUrl)}&name=${encodeURIComponent(calendarTitle)}`;

  const outlookOfficeBtn = document.getElementById('btn-outlook-office');
  outlookOfficeBtn.href = `https://outlook.office.com/calendar/0/addfromweb?url=${encodeURIComponent(httpsUrl)}&name=${encodeURIComponent(calendarTitle)}`;

  const webcalBtn = document.getElementById('btn-webcal');
  webcalBtn.href = webcalUrl;
}

function renderSelectedVenueDetail(nowSthlm) {
  const isAll = state.selectedVenueSlug === ALL_VENUES_SLUG;
  const venue = isAll ? null : state.data.venues.find((v) => v.slug === state.selectedVenueSlug);

  const badgesEl = document.getElementById('venue-badges');
  const titleEl = document.getElementById('selected-venue-heading');
  const addrEl = document.getElementById('venue-address');
  const extLinksEl = document.getElementById('venue-external-links');
  const noticeEl = document.getElementById('venue-notice');
  const surfaceWrapper = document.getElementById('surface-select-wrapper');
  const surfaceSelect = document.getElementById('surface-select');
  const stickSelect = document.getElementById('stick-select');

  stickSelect.value = state.selectedStickVariant;

  if (isAll || !venue) {
    badgesEl.replaceChildren(createBadge('Hela Stockholm', 'badge-open'));
    titleEl.textContent = 'Alla isbanor i Stockholm';
    addrEl.textContent = 'Samlad vy och kalenderprenumeration för samtliga ishallar, idrottsplatser och parkisar.';
    noticeEl.hidden = true;

    const srcLink = document.createElement('a');
    srcLink.className = 'btn btn-sm';
    srcLink.href = 'https://motionera.stockholm/skridskoakning/';
    srcLink.target = '_blank';
    srcLink.rel = 'noopener noreferrer';
    srcLink.textContent = 'motionera.stockholm ↗';
    extLinksEl.replaceChildren(srcLink);

    surfaceWrapper.hidden = true;
    const feedPath = state.data.master_feeds[state.selectedStickVariant] ?? state.data.master_feeds.all;
    renderSubscriptionLinks(feedPath, 'Skridsko Stockholm – Alla isbanor');
  } else {
    const badgeNodes = [
      createBadge(
        venue.category === 'bokningsbar_anlaggning' ? 'Ishall / Idrottsplats' : 'Öppen konstfrusen isbana',
        'badge-neutral',
      ),
    ];
    if (venue.district) {
      badgeNodes.push(createBadge(venue.district, 'badge-neutral'));
    }
    if (venue.has_skate_rental) {
      badgeNodes.push(createBadge('Skridskouthyrning finns', 'badge-open'));
    }
    if (venue.is_closed) {
      badgeNodes.push(createBadge('Stängd för säsongen', 'badge-closed'));
    }
    badgesEl.replaceChildren(...badgeNodes);

    titleEl.textContent = venue.name;
    addrEl.textContent = venue.formatted_location || 'Stockholm';

    const linkNodes = [];
    if (venue.address) {
      const mapLink = document.createElement('a');
      mapLink.className = 'btn btn-sm';
      mapLink.href = `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(venue.formatted_location)}`;
      mapLink.target = '_blank';
      mapLink.rel = 'noopener noreferrer';
      mapLink.textContent = 'Karta ↗';
      linkNodes.push(mapLink);
    }
    if (venue.url) {
      const officialLink = document.createElement('a');
      officialLink.className = 'btn btn-sm';
      officialLink.href = venue.url;
      officialLink.target = '_blank';
      officialLink.rel = 'noopener noreferrer';
      officialLink.textContent = 'Officiell sida ↗';
      linkNodes.push(officialLink);
    }
    extLinksEl.replaceChildren(...linkNodes);

    if (venue.status_message) {
      noticeEl.hidden = false;
      noticeEl.textContent = venue.status_message;
      const isPositive = venue.status_message.toLowerCase().includes('färdig att åka') || venue.status_message.toLowerCase().includes('välkommen');
      noticeEl.classList.toggle('is-positive', isPositive && !venue.is_closed);
    } else {
      noticeEl.hidden = true;
    }

    // Fyll rullgardinsmeny för isytor
    const surfaces = venue.surfaces ?? [];
    if (surfaces.length > 1) {
      surfaceWrapper.hidden = false;
      const opts = [];
      const allOpt = document.createElement('option');
      allOpt.value = 'all';
      allOpt.textContent = `Alla isytor på ${venue.name} (${surfaces.length})`;
      opts.push(allOpt);
      for (const s of surfaces) {
        const opt = document.createElement('option');
        opt.value = s.slug;
        opt.textContent = s.name;
        opts.push(opt);
      }
      surfaceSelect.replaceChildren(...opts);
      if (!surfaces.some((s) => s.slug === state.selectedSurfaceSlug)) {
        state.selectedSurfaceSlug = 'all';
      }
      surfaceSelect.value = state.selectedSurfaceSlug;
    } else {
      surfaceWrapper.hidden = true;
      state.selectedSurfaceSlug = 'all';
    }

    // Välj exakt förgenererad .ics-fil för anläggningen eller specifik isyta + klubbregel
    let activeFeeds = venue.feeds;
    let calTitle = `Skridsko: ${venue.name}`;
    if (state.selectedSurfaceSlug !== 'all') {
      const surfObj = surfaces.find((s) => s.slug === state.selectedSurfaceSlug);
      if (surfObj && surfObj.feeds) {
        activeFeeds = surfObj.feeds;
        calTitle = `Skridsko: ${venue.name} – ${surfObj.name}`;
      }
    }
    const feedPath = activeFeeds[state.selectedStickVariant] ?? activeFeeds.all;
    renderSubscriptionLinks(feedPath, calTitle);
  }

  // Filtrera och rendera kommande skridskopass fr.o.m. idag
  const matchingEvents = state.data.events
    .filter((ev) => {
      if (ev.date < nowSthlm.date) return false;
      if (!isAll && ev.venue_slug !== venue.slug) return false;
      if (!isAll && state.selectedSurfaceSlug !== 'all' && ev.surface_slug !== state.selectedSurfaceSlug) {
        return false;
      }
      return matchesStickVariant(ev, state.selectedStickVariant);
    })
    .toSorted((a, b) => (
      a.date.localeCompare(b.date)
      || a.start_time.localeCompare(b.start_time)
      || a.venue_name.localeCompare(b.venue_name, 'sv')
    ));

  const countEl = document.getElementById('schedule-count');
  countEl.textContent = `${matchingEvents.length} kommande pass`;

  const container = document.getElementById('schedule-container');
  if (matchingEvents.length === 0) {
    const empty = document.createElement('div');
    empty.className = 'empty-state';
    empty.textContent = venue?.is_closed
      ? 'Isbanan är just nu stängd. Du kan ändå prenumerera på kalenderlänken ovan – tiderna dyker upp automatiskt i din kalender så fort Stockholms stad öppnar isen!'
      : 'Inga kommande skridskopass matchar ditt valda filter just nu. Prova att välja "Alla tider" eller en annan isyta.';
    container.replaceChildren(empty);
    return;
  }

  const byDate = groupEventsByDate(matchingEvents);
  const dateKeys = Object.keys(byDate).toSorted();
  const dayCards = [];

  for (const dKey of dateKeys) {
    const daySection = document.createElement('article');
    daySection.className = 'day-group';

    const heading = document.createElement('h4');
    heading.className = 'day-heading';
    if (dKey === nowSthlm.date) heading.classList.add('is-today');
    heading.textContent = formatDayHeading(dKey, nowSthlm.date);

    const ul = document.createElement('ul');
    ul.className = 'slot-list';
    ul.setAttribute('role', 'list');

    for (const ev of byDate[dKey] ?? []) {
      const li = document.createElement('li');
      li.className = 'slot-item';

      const mainDiv = document.createElement('div');
      mainDiv.className = 'slot-main';

      const timeRow = document.createElement('div');
      timeRow.className = 'slot-time-row';

      const timeSpan = document.createElement('span');
      timeSpan.className = 'slot-time';
      timeSpan.textContent = `${ev.start_time}–${ev.end_time}`;
      timeRow.append(timeSpan);

      const surfaceLabel = document.createElement('span');
      surfaceLabel.className = 'slot-surface';
      surfaceLabel.textContent = isAll ? `${ev.venue_name} · ${ev.surface_name}` : ev.surface_name;
      timeRow.append(surfaceLabel);

      mainDiv.append(timeRow);

      if (ev.note || ev.title_override) {
        const noteP = document.createElement('p');
        noteP.className = 'slot-note';
        noteP.textContent = [ev.title_override, ev.note].filter(Boolean).join(' – ');
        mainDiv.append(noteP);
      }

      const badgesDiv = document.createElement('div');
      badgesDiv.className = 'slot-badges';
      if (isEventOngoing(ev, nowSthlm)) {
        badgesDiv.append(createBadge('Pågår nu', 'badge-open'));
      }
      badgesDiv.append(createBadge(ev.stick_label, stickBadgeClass(ev.stick_rule)));
      if (ev.is_modified) {
        badgesDiv.append(createBadge('Ändrad tid', 'badge-closed'));
      }

      li.append(mainDiv, badgesDiv);
      ul.append(li);
    }

    daySection.append(heading, ul);
    dayCards.push(daySection);
  }

  container.replaceChildren(...dayCards);
}

function renderAll() {
  if (!state.data) return;
  const nowSthlm = getStockholmNow();
  const eventsByVenue = groupEventsByDateAndVenue(state.data.events, nowSthlm.date);
  renderVenueList(nowSthlm, eventsByVenue);
  renderSelectedVenueDetail(nowSthlm);
}

function groupEventsByDateAndVenue(events, minDate) {
  const byVenue = Object.create(null);
  for (const e of events) {
    if (e.date >= minDate) {
      (byVenue[e.venue_slug] ??= []).push(e);
    }
  }
  return byVenue;
}

// --- Initiering ---
async function init() {
  const searchInput = document.getElementById('venue-search-input');
  searchInput.addEventListener('input', (e) => {
    state.searchQuery = e.target.value;
    renderAll();
  });

  document.querySelectorAll('[data-category-filter]').forEach((chip) => {
    chip.addEventListener('click', () => {
      state.categoryFilter = chip.dataset.categoryFilter;
      document.querySelectorAll('[data-category-filter]').forEach((c) => {
        c.setAttribute('aria-pressed', String(c === chip));
      });
      renderAll();
    });
  });

  document.getElementById('surface-select').addEventListener('change', (e) => {
    state.selectedSurfaceSlug = e.target.value;
    syncUrlWithState();
    renderAll();
  });

  document.getElementById('stick-select').addEventListener('change', (e) => {
    state.selectedStickVariant = e.target.value;
    syncUrlWithState();
    renderAll();
  });

  try {
    const resp = await fetch('./data/rinks.json', {
      signal: AbortSignal.timeout(10_000),
    });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    state.data = await resp.json();
    readStateFromUrl(state.data.venues);
    renderHeaderStatus();
    renderAll();
  } catch (err) {
    const updatedEl = document.getElementById('status-updated-text');
    updatedEl.textContent = 'Kunde inte ladda skridskotider';
    const container = document.getElementById('schedule-container');
    const empty = document.createElement('div');
    empty.className = 'empty-state';
    empty.textContent = `Ett fel uppstod vid hämtning av data (${err.message}).`;
    container.replaceChildren(empty);
  }
}

init();
