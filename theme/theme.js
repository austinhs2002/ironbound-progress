// Apply the stored choice before the stylesheet paints. File links also carry the
// choice for browsers that isolate storage separately for each local document.
(() => {
  const key = 'middlerealm-theme';
  const system = matchMedia('(prefers-color-scheme: dark)');
  const current = new URL(location.href);
  const isFile = current.protocol === 'file:';
  const valid = value => ['light', 'dark', 'system'].includes(value);
  let choice = 'light';
  try {
    const saved = localStorage.getItem(key);
    if (valid(saved)) choice = saved;
  } catch { /* A theme choice still works with storage disabled. */ }
  const incoming = current.searchParams.get('theme');
  if (isFile && valid(incoming)) {
    choice = incoming;
    try { localStorage.setItem(key, choice); } catch {}
  }
  function paint() {
    document.documentElement.dataset.theme = choice === 'system' ? (system.matches ? 'dark' : 'light') : choice;
    const picker = document.querySelector('.theme-choice select');
    if (picker) picker.value = choice;
  }
  paint();
  system.addEventListener('change', paint);
  addEventListener('storage', event => {
    if (event.key === key || event.key === null) {
      choice = valid(event.newValue) ? event.newValue : 'light';
      paint();
    }
  });
  document.addEventListener('DOMContentLoaded', () => {
    const control = document.querySelector('.theme-choice');
    if (!control) return;
    const picker = control.querySelector('select');
    picker.value = choice;
    control.hidden = false;
    picker.addEventListener('change', () => {
      choice = picker.value;
      try { localStorage.setItem(key, choice); } catch {}
      if (isFile && current.searchParams.has('theme')) {
        current.searchParams.set('theme', choice);
        current.hash = location.hash;
        try { history.replaceState(null, '', current); } catch {}
      }
      paint();
    });
  });
  function carryChoice(event) {
    const link = event.target.closest?.('a[href]');
    if (!link || link.getAttribute('href').startsWith('#')) return;
    const url = new URL(link.href);
    if (url.protocol !== 'file:' || !url.pathname.endsWith('.html')) return;
    url.searchParams.set('theme', choice);
    link.href = url.href;
  }
  if (isFile) {
    document.addEventListener('click', carryChoice, true);
    document.addEventListener('auxclick', carryChoice, true);
    document.addEventListener('contextmenu', carryChoice, true);
  }
})();
