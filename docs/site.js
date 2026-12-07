// Keep native disclosure controls usable when opening the site from disk.
const full = document.querySelector("#full");
const notes = document.querySelector(".chapter-notes");
const atlas = document.querySelector(".atlas");
const updateAtlas = atlas ? bindAtlas(atlas) : null;
const chapterFolds = document.querySelectorAll(".world-route, .world-more");
const boards = document.querySelectorAll(".board-drawer");
function updateReadingView() {
  for (const fold of chapterFolds) fold.open = full.checked;
  if (full.checked) for (const board of boards) board.open = true;
  updateAtlas?.();
}
if (full) {
  try {
    full.checked = localStorage.getItem("middlerealm-full") === "1";
  } catch { /* Storage is optional for local files. */ }
  if (notes && full.checked) notes.open = true;
  updateReadingView();
  full.addEventListener("change", () => {
    if (notes) notes.open = full.checked;
    updateReadingView();
    try {
      localStorage.setItem("middlerealm-full", full.checked ? "1" : "0");
    } catch { /* The current page still responds. */ }
  });
}

function revealTarget() {
  if (!location.hash) return;
  if (location.hash === "#full" && full) {
    full.checked = true;
    if (notes) notes.open = true;
    updateReadingView();
    return;
  }
  let id;
  try { id = decodeURIComponent(location.hash.slice(1)); } catch { return; }
  const target = document.getElementById(id);
  if (!target) return;
  const entry = target.closest(".entry");
  if (entry) entry.querySelector(".morecb").checked = true;
  if (target.matches(".brow[hidden]")) {
    const filters = target.closest(".board").querySelector(".board-filters");
    for (const input of filters.querySelectorAll("input:checked")) {
      if (target.dataset[input.value] !== "1") input.checked = false;
    }
    filters.dispatchEvent(new Event("change"));
  }
  for (let el = target; el; el = el.parentElement) {
    if (el.tagName === "DETAILS") el.open = true;
  }
  const position = target.matches(".land-card") && target.closest(".atlas.interactive")
    ? target.closest(".atlas") : target;
  position.scrollIntoView();
}
addEventListener("hashchange", revealTarget);
addEventListener("load", revealTarget);
document.addEventListener("click", event => {
  const a = event.target.closest("a[href]");
  if (!event.defaultPrevented && a?.hash && a.href === location.href && !event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey) {
    revealTarget();
  }
});


const finder = document.querySelector('.finder');
if (finder && typeof siteSearchIndex !== 'undefined') {
  const toggle = document.querySelector('.find-toggle');
  const query = finder.querySelector('input');
  const status = finder.querySelector('[role="status"]');
  const results = finder.querySelector('ul');
  const inline = finder.classList.contains('finder-inline');
  const stopWords = new Set('a an the to of in on is are do does can i you my where how what'.split(' '));
  const normalize = text => text.normalize('NFKD').toLowerCase().replace(/[\u0300-\u036f]/g, '')
    .replace(/\b(carrying|carries|carried)\b/g, 'carry').replace(/\barmor\b/g, 'armour')
    .replace(/[^\p{L}\p{N}]+/gu, ' ').trim();
  const singular = word => word.length > 3 ? word.replace(/([^sui])s$/, '$1') : word;
  const tokens = text => text.split(' ').filter(word => word && !stopWords.has(word)).map(singular);
  const words = text => new Set(tokens(normalize(text)));
  const entries = siteSearchIndex.map(([title, label, href, lead, text, aliases]) => ({
    title, label, href, lead, name: normalize(title), names: words(title), labels: words(label),
    body: words(lead + ' ' + text), aliases: aliases.map(normalize), aliasWords: words(aliases.join(' '))
  }));

  function rank(item, phrase, terms) {
    if (item.name === phrase) return 120;
    if (item.aliases.includes(phrase)) return 95;
    let score = 0;
    for (const [i, term] of terms.entries()) {
      const prefix = i === terms.length - 1 && term.length >= 3
        && [...item.names].some(word => word.startsWith(term));
      const points = item.names.has(term) ? 15 : item.aliasWords.has(term) ? 10
        : prefix ? 7 : item.body.has(term) ? 4 : item.labels.has(term) ? 2 : 0;
      if (!points) return 0;
      score += points;
    }
    return Math.min(score + (item.name.includes(phrase) ? 20 : 0), 90);
  }

  function search() {
    const phrase = normalize(query.value);
    const terms = [...new Set(tokens(phrase))];
    results.replaceChildren();
    results.hidden = true;
    status.textContent = '';
    if (!terms.length) return;
    const matches = entries.map(item => ({item, score: rank(item, phrase, terms)}))
      .filter(match => match.score > 0).sort((a, b) => b.score - a.score);
    const fragment = document.createDocumentFragment();
    for (const {item} of matches) {
      const li = document.createElement('li');
      const a = document.createElement('a');
      a.href = item.href.startsWith('https://') ? item.href : finder.dataset.root + item.href;
      for (const [tag, value] of [['strong', item.title], ['small', item.label], ['span', item.lead]]) {
        if (!value) continue;
        const el = document.createElement(tag);
        el.textContent = value;
        a.append(el);
      }
      li.append(a);
      fragment.append(li);
    }
    results.append(fragment);
    results.hidden = !matches.length;
    status.textContent = matches.length ? matches.length + (matches.length === 1 ? ' result' : ' results')
      : 'No matches. Try a place, an animal, or a shorter phrase.';
  }

  function openFinder() {
    finder.hidden = false;
    if (!inline) toggle.setAttribute('aria-expanded', 'true');
    document.querySelector('.chapters').open = false;
    query.focus();
  }

  function closeFinder() {
    if (!inline) {
      finder.hidden = true;
      toggle.setAttribute('aria-expanded', 'false');
    }
    toggle.focus();
  }

  toggle.hidden = false;
  if (inline) {
    finder.hidden = false;
    toggle.removeAttribute('aria-expanded');
  }
  toggle.addEventListener('click', () => {
    if (!inline && !finder.hidden) closeFinder();
    else openFinder();
  });
  query.addEventListener('input', search);
  finder.querySelector('form').addEventListener('submit', event => {
    event.preventDefault();
    results.querySelector('a')?.click();
  });
  finder.addEventListener('keydown', event => {
    if (event.key === 'Escape') {
      event.preventDefault();
      closeFinder();
    } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      const links = [...results.querySelectorAll('a')];
      const i = links.indexOf(event.target);
      const next = event.key === 'ArrowDown' ? links[i + 1] : links[i - 1] || query;
      if (links.length && next) {
        event.preventDefault();
        next.focus();
      }
    }
  });
  results.addEventListener('click', event => {
    const link = event.target.closest('a[href]');
    if (inline || !link || event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    if (link.pathname === location.pathname && link.origin === location.origin) closeFinder();
  });
  function findOnFragment() {
    if (location.hash === '#finder-title' || location.hash === '#finder') openFinder();
  }
  addEventListener('hashchange', findOnFragment);
  addEventListener('load', () => requestAnimationFrame(findOnFragment));
  search();
}

for (const filters of document.querySelectorAll('.board-filters')) {
  const rows = [...filters.closest('.board').querySelectorAll('.brow')];
  const controls = [...filters.querySelectorAll('input')];
  const count = filters.querySelector('.filter-count');
  function applyFilters() {
    const active = controls.filter(input => input.checked).map(input => input.value);
    let shown = 0;
    for (const row of rows) {
      row.hidden = !active.every(key => row.dataset[key] === '1');
      if (!row.hidden) shown++;
    }
    count.textContent = active.length ? `${shown} of ${rows.length} shown` : '';
  }
  filters.hidden = false;
  filters.addEventListener('change', applyFilters);
  applyFilters();
}

// Ordinary fragment links and disclosures remain available without scripting.
function bindAtlas(atlas) {
  const picker = atlas.querySelector('.atlas-picker');
  const select = picker.querySelector('select');
  const cards = [...atlas.querySelectorAll('.land-card')];
  const pins = [...atlas.querySelectorAll('.land-pin')];
  const jump = atlas.querySelector('.atlas-jump');
  const currentHash = () => cards.find(card => '#' + card.id === location.hash);
  let active = currentHash() || cards[0];

  function showLand(card) {
    if (!card) return;
    active = card;
    select.value = card.id;
    const name = select.selectedOptions[0].textContent.replace(/^The /, 'the ');
    jump.textContent = 'Read about ' + name;
    jump.setAttribute('aria-controls', card.id);
    jump.hidden = false;
    picker.hidden = full.checked;
    for (const other of cards) {
      other.hidden = !full.checked && other !== card;
      other.open = !other.hidden;
    }
    for (const pin of pins) {
      if (pin.hash === '#' + card.id) pin.setAttribute('aria-current', 'true');
      else pin.removeAttribute('aria-current');
    }
  }

  function choose(card) {
    showLand(card);
    if (location.hash !== '#' + card.id) {
      try { history.pushState(null, '', '#' + card.id); }
      catch { location.hash = card.id; }
    }
  }

  select.addEventListener('change', () => choose(document.getElementById(select.value)));
  jump.addEventListener('click', () => {
    active.focus({preventScroll: true});
    active.scrollIntoView({block: 'start'});
  });
  for (const pin of pins) {
    pin.addEventListener('click', event => {
      if (event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      const card = document.getElementById(pin.hash.slice(1));
      choose(card);
    });
  }
  // Restore the starting land when Back returns to the page's unselected view.
  addEventListener('popstate', () => showLand(currentHash() || cards[0]));
  addEventListener('hashchange', () => { if (currentHash()) showLand(currentHash()); });
  atlas.classList.add('interactive');
  return () => showLand(active);
}

// The Chronicle: the ribbon that follows the reader, and headings written in at first sight.
(function () {
  const root = document.documentElement;
  if (!document.querySelector('.wrap')) return;
  const ribbon = document.createElement('div');
  ribbon.className = 'ribbon';
  ribbon.setAttribute('aria-hidden', 'true');
  ribbon.innerHTML = '<i></i>';
  document.body.appendChild(ribbon);
  let waiting = false;
  const read = () => {
    waiting = false;
    const room = root.scrollHeight - innerHeight;
    root.style.setProperty('--read', room > 0 ? Math.min(1, scrollY / room).toFixed(4) : '0');
  };
  addEventListener('scroll', () => { if (!waiting) { waiting = true; requestAnimationFrame(read); } }, {passive: true});
  addEventListener('resize', read);
  read();

  // Nothing is ever hidden unless it can be shown again. A heading that is still unwritten
  // has no visible area, so the browser's own "is it in view" watcher never reports it:
  // measure where each one sits instead.
  if (matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  let unseen = [];
  const mark = (selector, name) => {
    for (const el of document.querySelectorAll(selector)) { el.classList.add(name); unseen.push(el); }
  };
  mark('.home-play > h2, .home-next > h2, .play-group, h2.contents, .world-guides > h2, .feature-head h1', 'write');
  mark('.play-list li, .home-next li, .toc li', 'rise');
  root.classList.add('inked');
  let looking = false;
  const look = () => {
    looking = false;
    const floor = innerHeight * 0.95;
    let n = 0;
    unseen = unseen.filter(el => {
      const box = el.getBoundingClientRect();
      if (box.top > floor || (box.width === 0 && box.height === 0)) return true;
      el.style.setProperty('--d', (box.bottom < 0 ? 0 : n++ * 45) + 'ms');
      el.classList.add('in');
      return false;
    });
  };
  const soon = () => { if (unseen.length && !looking) { looking = true; requestAnimationFrame(look); } };
  for (const kind of ['scroll', 'resize', 'click', 'keyup', 'toggle']) addEventListener(kind, soon, {passive: true, capture: true});
  addEventListener('load', soon);
  look();
})();
