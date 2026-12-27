(() => {
  // The unenhanced document remains a complete, linkable nightly log.
  const panel = document.getElementById('night-content');
  const spectra = document.getElementById('spectra');
  const bar = document.querySelector('.view-bar');
  const jump = bar.querySelector('select');
  const tabs = [...bar.querySelectorAll('[data-mode]')];
  const groups = new Map();
  const lightCurves = new Set();
  const element = (tag, cls, text) => {
    const node = document.createElement(tag);
    node.className = cls;
    if (text) node.textContent = text;
    return node;
  };

  function fold(card, label, selector) {
    const nodes = [...card.children].filter(node =>
      node.matches(selector) || (node.matches('p:not(.qc-status-bad)') && node.querySelector('a[download]')));
    const warnings = nodes.some(n => n.querySelector('.qc-status-bad'));
    if (warnings) label += ' · check warnings';
    if (!nodes.length) return;
    const details = element('details', 'plot-details');
    if (warnings) details.classList.add('qc-unvalidated');
    details.append(element('summary', '', label), ...nodes);
    card.append(details);
  }

  function add(name, kind, card) {
    if (!groups.has(name)) groups.set(name, new Map());
    const views = groups.get(name);
    if (!views.has(kind)) {
      const row = element('div', 'view-row');
      row.dataset.kind = kind;
      views.set(kind, row);
    }
    views.get(kind).append(card);
  }

  // Only top-level, current cards participate. Never lift a rejected attempt
  // out of its historical disclosure or match exposures by their caption text.
  const cards = panel.querySelectorAll('#spectra > [data-view], #qc > [data-view], #background > [data-view]');
  if (!cards.length) return;
  for (const card of cards) {
    const {source, view} = card.dataset;
    add(source, view, card);
    if (view === 'extraction') {
      const heading = card.querySelector('h3');
      if (heading.textContent.startsWith(source + ' · ')) heading.textContent = heading.textContent.slice(source.length + 3);
      // Keep the full archived warning in the adjacent reduction log and in
      // the collage. Other warnings (including custom ones) remain verbatim.
      const notice = card.querySelector('.reduction-log')?.previousElementSibling;
      if (notice?.matches('p.qc-status-bad')) {
        notice.textContent = notice.textContent.replace(
          'Full detector coverage retained; wavelengths outside the identified arc-line bracket are extrapolated and unvalidated. ' +
          'Inspect CALIBRATION_FLAGS and the quality ASCII; no response extrapolation is implied by detector coverage.',
          'Provisional · wavelengths outside the arc bracket are extrapolated and unvalidated');
      }
      const light = card.querySelector(':scope > .lightcurve');
      if (light) {
        // A saved light curve belongs to the target, independent of grism.
        if (lightCurves.has(source)) light.remove();
        else {
          lightCurves.add(source);
          light.open = Boolean(light.querySelector('img, .tns-discovery'));
          add(source, light.open ? 'lightcurve' : 'qc', light);
        }
      }
    } else if (view === 'acquisition') {
      if (card.querySelector('.qc-plots img')) {
        card.querySelector('h3').hidden = true;
        if (card.querySelector('.table-wrap')) {
          fold(card, 'Field details', '.table-wrap, p:not(.qc-status-bad)');
        }
      }
    } else if (view === 'host') {
      const heading = card.querySelector('h3');
      heading.textContent = card.dataset.raw;
      fold(heading.parentElement, 'Measurements and files', '.caption');
      for (const evidence of card.querySelectorAll('.host-review,.host-origin')) {
        fold(evidence, 'Line data', 'table, .caption');
      }
    }
    for (const caption of card.querySelectorAll('figcaption')) {
      // The image alt text and enlargement dialog retain the full title.
      const title = caption.textContent;
      if (title.startsWith(source + ' / ') || title.startsWith(source + ' · ')) {
        const label = title.split(' / ').slice(1).join(' / ');
        if (label) caption.textContent = label;
      }
    }
  }

  const gallery = element('div', 'source-gallery');
  spectra.querySelector('h2').textContent = 'Source plots';
  spectra.querySelector('h2').after(gallery);
  const blocks = [];
  for (const [name, views] of groups) {
    const block = element('div', 'source-group');
    block.id = 'source-group-' + blocks.length;
    block.append(element('h2', 'source-name', name));
    for (const tab of tabs) {
      const row = views.get(tab.dataset.mode);
      if (!row) continue;
      if (tab.dataset.mode !== 'lightcurve') {
        row.prepend(element('h3', 'view-label', tab.textContent));
      }
      block.append(row);
    }
    gallery.append(block);
    blocks.push({name, views, block});
  }
  // Leave the night-wide warnings, background table and archive in the log.
  const qc = document.getElementById('qc');
  const link = panel.querySelector('a[href="#qc"]');
  if (qc.children.length === 1) { qc.hidden = true; link.hidden = true; }
  else { qc.firstElementChild.textContent = 'Host analysis status'; link.textContent = 'Host status'; }
  panel.querySelector('a[href="#spectra"]').textContent = 'Source plots';

  // QC reuses the saved trace and spatial profile in each extraction triplet.
  const matches = (kind, mode) => mode === 'overview' || kind === mode ||
    (['qc','spectra','atmosphere'].includes(mode) && kind === 'extraction');
  const available = tabs.filter(tab => {
    if (tab.dataset.mode === 'downloads') {
      tab.hidden = !document.querySelector('#download-spectra #spectrum-download');
    } else if (tab.dataset.mode === 'atmosphere') {
      tab.hidden = !gallery.querySelector('.atmosphere-review');
    } else tab.hidden = !blocks.some(b => [...b.views.keys()].some(kind => matches(kind, tab.dataset.mode)));
    return !tab.hidden;
  });
  function select(tab, scroll = false) {
    const mode = tab.dataset.mode;
    for (const item of available) {
      item.setAttribute('aria-selected', String(item === tab));
      item.tabIndex = item === tab ? 0 : -1;
    }
    panel.setAttribute('aria-labelledby', tab.id);
    panel.dataset.mode = mode;
    jump.hidden = mode === 'downloads';
    for (const card of gallery.querySelectorAll('[data-view="extraction"]')) {
      card.hidden = mode === 'atmosphere' && !card.querySelector('.atmosphere-review');
    }
    for (const details of gallery.querySelectorAll('.synthetic-review')) {
      details.open = mode === 'spectra';
    }
    jump.replaceChildren(new Option('Jump to target', ''));
    for (const {name, block, views} of blocks) {
      for (const [kind, row] of views) row.hidden = !matches(kind, mode) ||
        (mode === 'atmosphere' && !row.querySelector('.atmosphere-review'));
      block.hidden = ![...views.values()].some(row => !row.hidden);
      if (!block.hidden) jump.add(new Option(name, block.id));
    }
    if (scroll) {
      if (location.hash) history.replaceState(history.state, '', location.href.split('#')[0]);
      window.scrollTo({top: 0, behavior: 'instant'});
    }
  }
  for (const tab of available) {
    tab.addEventListener('click', () => select(tab, true));
    tab.addEventListener('keydown', event => {
      const i = available.indexOf(tab), n = available.length;
      const next = {ArrowLeft: (i+n-1)%n, ArrowRight: (i+1)%n, Home: 0, End: n-1}[event.key];
      if (next === undefined) return;
      event.preventDefault();
      available[next].focus();
      select(available[next], true);
    });
  }
  jump.addEventListener('change', () => {
    if (jump.value) document.getElementById(jump.value).scrollIntoView();
    jump.value = '';
  });
  function revealAnchor() {
    if (!location.hash) return;
    let id;
    try { id = decodeURIComponent(location.hash.slice(1)); } catch { return; }
    const target = document.getElementById(id);
    if (!target || !panel.contains(target)) return;
    if (id === 'qc' && qc.hidden) select(available.find(t => t.dataset.mode === 'qc') || tabs[0]);
    if (!target.getClientRects().length && panel.dataset.mode !== 'overview') select(tabs[0]);
    for (let p = target.parentElement; p; p = p.parentElement) {
      if (p.tagName === 'DETAILS') p.open = true;
    }
    (target.hidden ? spectra : target).scrollIntoView({behavior: 'instant'});
  }
  panel.setAttribute('role', 'tabpanel');
  panel.tabIndex = 0;
  select(tabs[0]);
  bar.hidden = false;
  const sizeBar = () => document.documentElement.style.setProperty('--bar-height', bar.offsetHeight + 'px');
  sizeBar();
  new ResizeObserver(sizeBar).observe(bar);
  window.addEventListener('hashchange', revealAnchor);
  revealAnchor();
})();
