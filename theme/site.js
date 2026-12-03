// Keep native disclosure controls usable when opening the site from disk.
const full = document.querySelector("#full");
const notes = document.querySelector(".chapter-notes");
const atlas = document.querySelector(".atlas");
const updateAtlas = atlas ? bindAtlas(atlas) : null;
const chapterFolds = document.querySelectorAll(".world-route, .world-more, .board-drawer");
function updateReadingView() {
  for (const fold of chapterFolds) fold.open = full.checked;
  updateAtlas?.();
}
if (full) {
  try {
    full.checked = localStorage.getItem("ib-full") === "1";
  } catch { /* Storage is optional for local files. */ }
  if (notes && full.checked) notes.open = true;
  updateReadingView();
  full.addEventListener("change", () => {
    if (notes) notes.open = full.checked;
    updateReadingView();
    try {
      localStorage.setItem("ib-full", full.checked ? "1" : "0");
    } catch { /* The current page still responds. */ }
  });
}

const index = document.querySelector(".onpage");
if (index) {
  const wide = matchMedia("(min-width: 980px)");
  index.open = wide.matches;
  wide.addEventListener("change", event => { index.open = event.matches; });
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
  if (full && target.closest(".dense")) full.checked = true;
  for (let el = target; el; el = el.parentElement) {
    if (el.tagName === "DETAILS") el.open = true;
  }
  target.scrollIntoView();
}
addEventListener("hashchange", revealTarget);
addEventListener("load", revealTarget);
document.addEventListener("click", event => {
  const a = event.target.closest("a[href]");
  if (a && a.hash && a.href === location.href && !event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey) {
    revealTarget();
  }
});


const finder = document.querySelector('.finder');
if (finder) {
  const query = finder.querySelector('input');
  const status = finder.querySelector('[role="status"]');
  const results = finder.querySelector('ul');
  const normalize = text => text.normalize('NFKD').toLowerCase().replace(/[\u0300-\u036f]/g, '')
    .replace(/\b(carrying|carries|carried)\b/g, 'carry').replace(/\barmor\b/g, 'armour')
    .replace(/[^\p{L}\p{N}]+/gu, ' ').trim();
  const index = JSON.parse(document.querySelector('#concept-index').textContent)
    .map(([title, chapter, href, lead, summary]) => ({
      title, chapter, href, lead, name: normalize(title), section: normalize(chapter), text: normalize(summary)
    }));
  function search() {
    const phrase = normalize(query.value);
    results.replaceChildren();
    results.hidden = true;
    status.textContent = '';
    if (!phrase) return;
    const terms = [...new Set(phrase.split(' '))];
    const matches = [];
    for (const item of index) {
      let score = 0;
      for (const term of terms) {
        const points = item.name.includes(term) ? 8 : item.section.includes(term) ? 4 : item.text.includes(term) ? 1 : 0;
        if (!points) { score = 0; break; }
        score += points;
      }
      if (score) matches.push({item, score: score + (item.name.includes(phrase) ? 16 : 0)});
    }
    matches.sort((a, b) => b.score - a.score);
    const fragment = document.createDocumentFragment();
    for (const {item} of matches) {
      const li = document.createElement('li');
      const a = document.createElement('a');
      a.href = item.href;
      for (const [tag, value] of [['strong', item.title], ['small', item.chapter], ['span', item.lead]]) {
        const el = document.createElement(tag);
        el.textContent = value;
        a.append(el);
      }
      li.append(a);
      fragment.append(li);
    }
    results.append(fragment);
    results.hidden = !matches.length;
    status.textContent = matches.length ? `${matches.length} concept${matches.length === 1 ? '' : 's'} found` : 'No concepts found. Try a chapter name or a shorter search.';
  }
  finder.hidden = false;
  query.addEventListener('input', search);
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
  const currentHash = () => cards.find(card => '#' + card.id === location.hash);
  let active = currentHash() || cards[0];

  function showLand(card) {
    if (!card) return;
    active = card;
    select.value = card.id;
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
  for (const pin of pins) {
    pin.addEventListener('click', event => {
      if (event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      const card = document.getElementById(pin.hash.slice(1));
      choose(card);
      if (full.checked) card.scrollIntoView({block: 'nearest'});
    });
  }
  // Restore the starting land when Back returns to the page's unselected view.
  addEventListener('popstate', () => showLand(currentHash() || cards[0]));
  addEventListener('hashchange', () => { if (currentHash()) showLand(currentHash()); });
  atlas.classList.add('interactive');
  return () => showLand(active);
}
