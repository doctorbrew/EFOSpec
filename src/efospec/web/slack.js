/* Copy a handover and the selected saved fit pixels, offline and without refitting. */
(() => {
  'use strict';
  let data = JSON.parse(document.getElementById('slack-data').textContent);
  const root = document.getElementById('slack-objects');
  const intro = document.getElementById('slack-intro');
  const text = document.getElementById('slack-text');
  const status = document.getElementById('slack-status');
  const labels = {snid: 'SNID', ngsf: 'NGSF'};
  const clean = value => String(value || '').replace(/[\r\n\t`]/g, ' ').trim();
  const slug = value => clean(value).replace(/[^A-Za-z0-9_.-]/g, '_').slice(0, 100) || 'spectrum';
  const rows = [];
  function element(tag, value, parent) {
    const node = document.createElement(tag);
    if (value) node.textContent = value;
    if (parent) parent.appendChild(node);
    return node;
  }
  function field(parent, label, value = '') {
    const wrapper = element('label', label, parent);
    const input = element('input', '', wrapper);
    input.value = value;
    input.addEventListener('input', update);
    return input;
  }
  function chosen(row, engine) {
    const value = row.selects[engine].value;
    return value === '' ? null : row.source.engines[engine][Number(value)];
  }
  function update() {
    const table = [['Name', 'Type', 'z', 'Phase', 'Survey']];
    for (const row of rows) {
      for (const engine of Object.keys(labels)) {
        const option = chosen(row, engine);
        for (const button of row.buttons[engine]) button.disabled = !option?.image;
      }
      if (row.include.checked) table.push([clean(row.source.object), clean(row.kind.value) || 'Unclear',
        clean(row.redshift.value) || '-', clean(row.phase.value) || '-', clean(row.survey.value) || '-']);
    }
    const widths = table[0].map((_, col) => Math.max(...table.map(row => row[col].length)));
    const lines = table.map(row => row.map((cell, col) => cell.padEnd(widths[col])).join('  ').trimEnd());
    text.value = intro.value.trim() + '\n\n```\n' + lines.join('\n') + '\n```';
    status.textContent = '';
  }
  async function plot(option) {
    const saved = data.images[option.image];
    if (!saved || !option.panel) throw Error('This selection has no saved plot.');
    const bytes = Uint8Array.from(atob(saved.base64), c => c.charCodeAt(0));
    const hash = new Uint8Array(await crypto.subtle.digest('SHA-256', bytes));
    if (Array.from(hash, x => x.toString(16).padStart(2, '0')).join('') !== saved.sha256)
      throw Error('Saved plot checksum failed. Rebuild the report.');
    const image = new Image();
    image.src = 'data:' + 'image/jpeg;base64,' + saved.base64;
    await image.decode();
    if (image.naturalWidth !== saved.width || image.naturalHeight !== saved.height)
      throw Error('Saved plot dimensions changed.');
    const panel = option.panel;
    if (![panel.width, panel.height].every(n => Number.isInteger(n) && n > 0 && n <= 20000))
      throw Error('Invalid plot dimensions.');
    const canvas = document.createElement('canvas');
    canvas.width = panel.width; canvas.height = panel.height;
    const ctx = canvas.getContext('2d');
    ctx.fillStyle = 'white'; ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.imageSmoothingEnabled = false;
    for (const part of panel.pieces) {
      const [x,y,w,h] = part.source, [dx,dy] = part.at;
      if (![x,y,w,h,dx,dy].every(Number.isInteger) || x < 0 || y < 0 || w <= 0 || h <= 0 ||
          x+w > image.naturalWidth || y+h > image.naturalHeight || dx < 0 || dy < 0 ||
          dx+w > canvas.width || dy+h > canvas.height) throw Error('Invalid saved plot layout.');
      ctx.drawImage(image, x,y,w,h, dx,dy,w,h);
    }
    const blob = await new Promise(resolve => canvas.toBlob(resolve, 'image/png'));
    if (!blob) throw Error('Could not prepare image.');
    return blob;
  }
  async function shareImage(row, engine, copy, button) {
    const option = chosen(row, engine);
    if (!option?.image) return;
    button.disabled = true;
    status.textContent = 'Preparing selected plot…';
    try {
      if (copy) {
        if (!navigator.clipboard?.write || !window.ClipboardItem)
          throw Error('Image copying is unavailable. Use Download PNG and attach that file to Slack.');
        // Start the clipboard operation in the click gesture; rendering resolves its PNG promise.
        await navigator.clipboard.write([new ClipboardItem({'image/png': plot(option)})]);
        status.textContent = 'Image copied — paste it into Slack as an attachment.';
      } else {
        const blob = await plot(option), url = URL.createObjectURL(blob);
        const anchor = element('a', '', document.body);
        anchor.href = url;
        anchor.download = `${slug(row.source.object)}_${slug(option.spectrum)}_${labels[engine]}_${slug(option.mode)}_r${option.rank}.png`;
        anchor.click(); anchor.remove();
        setTimeout(() => URL.revokeObjectURL(url), 60000);
        status.textContent = 'PNG prepared — attach it to Slack.';
      }
    } catch (error) {
      status.textContent = copy ? `Image not copied: ${error.message} Use Download PNG if clipboard access is blocked.` : error.message;
    } finally { button.disabled = !chosen(row, engine)?.image; }
  }
  function render(saved = null) {
  rows.length = 0; root.replaceChildren();
  for (const source of [...data.rows].sort((a,b) => (a.summary_order ?? 999) - (b.summary_order ?? 999))) {
    const card = element('div', '', root); card.className = 'slack-card';
    element('h4', source.object, card);
    const inclusion = element('label', '', card);
    const include = element('input', '', inclusion); include.type = 'checkbox'; include.checked = source.include !== false;
    inclusion.appendChild(document.createTextNode(` Include ${source.object} in summary`));
    include.addEventListener('change', update);
    const fields = element('div', '', card); fields.className = 'slack-fields';
    const row = {source, include,
      kind: field(fields, `Type for ${source.object}`, source.summary_type || 'Unclear'),
      redshift: field(fields, `z for ${source.object}`, source.summary_z || '-'),
      phase: field(fields, `Phase for ${source.object}`, source.lcphase || '-'),
      survey: field(fields, `Survey for ${source.object}`, source.survey || '-'), selects: {}, buttons: {}};
    const discovery = element('p', `TNS discovery (UTC): ${source.discovery_date || 'unavailable'}. `, card);
    discovery.className = 'caption';
    if (/^https:\/\/www\.wis-tns\.org\/object\/\d{4}[a-z]+$/.test(source.source_url || '')) {
      const link = element('a', 'TNS discovery record', discovery);
      link.href = source.source_url; link.target = '_blank'; link.rel = 'noopener';
    }
    const attachments = element('details', '', card);
    element('summary', 'Saved template matches and plot attachments', attachments);
    for (const [engine, label] of Object.entries(labels)) {
      const wrap = element('div', '', attachments); wrap.className = 'slack-match';
      const title = element('label', `${label} match for ${source.object}`, wrap);
      const select = element('select', '', title); row.selects[engine] = select;
      select.setAttribute('aria-label', `${label} match for ${source.object}`);
      const empty = element('option', source.engines[engine].length ? 'Choose a saved match' : 'No verified saved result', select);
      empty.value = '';
      source.engines[engine].forEach((option, i) => {const node = element('option', option.label, select); node.value = String(i);});
      // Only a unique configuration gets its top candidate/status preselected.
      if (new Set(source.engines[engine].map(o => o.run)).size === 1) select.value = '0';
      select.addEventListener('change', update);
      const actions = element('div', '', wrap); actions.className = 'slack-actions';
      row.buttons[engine] = [true, false].map(copy => {
        const button = element('button', copy ? 'Copy image' : 'Download PNG', actions);
        button.type = 'button';
        button.setAttribute('aria-label', `${copy ? 'Copy '+label+' image' : 'Download '+label+' PNG'} for ${source.object}`);
        button.addEventListener('click', () => shareImage(row, engine, copy, button));
        return button;
      });
    }
    if (source.warning) { const warning = element('p', source.warning, attachments); warning.className = 'slack-warning'; }
    if (saved?.has(source.object)) {
      const previous = saved.get(source.object);
      row.survey.value = previous.survey; row.phase.value = previous.phase;
      row.kind.value = previous.kind; row.redshift.value = previous.redshift; row.include.checked = previous.include;
      for (const engine of Object.keys(labels)) {
        if (!previous.hadOptions[engine]) continue;
        const index = source.engines[engine].findIndex(option => optionKey(option) === previous.matches[engine]);
        row.selects[engine].value = index < 0 ? '' : String(index);
      }
    }
    rows.push(row);
  }
  if (!rows.length) element('p', 'No science targets are recorded for this night.', root);
  }
  function optionKey(option) {
    return option ? JSON.stringify([option.run, option.engine, option.mode, option.spectrum, option.rank, option.template]) : '';
  }
  const refreshStatus = document.getElementById('spectypus-status');
  function validOption(option) {
    return option && ['text', 'label', 'run', 'engine', 'mode', 'spectrum', 'template']
      .every(key => typeof option[key] === 'string') &&
      (option.rank === null || (Number.isInteger(option.rank) && option.rank > 0)) &&
      (option.image === null || /^[a-f0-9]{64}$/.test(option.image));
  }
  function applySnapshot(next) {
    if (!next || next.schema !== data.schema || next.night !== data.night || next.binding !== data.binding)
      throw Error('This snapshot belongs to another night or reduction. Open the latest nightly HTML.');
    const names = data.rows.map(row => row.object);
    if (!Array.isArray(next.rows) || next.rows.length !== names.length ||
        next.rows.some((row, i) => !row || row.object !== names[i] || !row.engines ||
          Object.keys(labels).some(engine => !Array.isArray(row.engines[engine]) ||
            !row.engines[engine].every(validOption))) ||
        !next.images || typeof next.images !== 'object' || !Array.isArray(next.warnings) ||
        !Array.isArray(next.reports) || typeof next.generated_at !== 'string' ||
        next.reports.some(report => !report || typeof report.label !== 'string' ||
          !/^spectypus-reports\/[a-f0-9]{64}\.html$/.test(report.href)))
      throw Error('Invalid Spectypus snapshot. Existing results have been kept.');
    const saved = new Map(rows.map(row => [row.source.object, {
      survey: row.survey.value, phase: row.phase.value, kind: row.kind.value,
      redshift: row.redshift.value, include: row.include.checked,
      hadOptions: Object.fromEntries(Object.keys(labels).map(engine => [engine, row.source.engines[engine].length > 0])),
      matches: Object.fromEntries(Object.keys(labels).map(engine => [engine, optionKey(chosen(row, engine))]))
    }]));
    data = next; render(saved); update();
    const links = document.getElementById('spectypus-reports'); links.replaceChildren();
    for (const report of data.reports) {
      const link = element('a', report.label, element('li', '', links));
      link.href = report.href; link.target = '_blank'; link.rel = 'noopener';
    }
    const warnings = document.getElementById('spectypus-warnings'); warnings.replaceChildren();
    if (data.warnings.length) {
      const details = element('details', '', warnings);
      element('summary', 'Unavailable classification evidence', details);
      const list = element('ul', '', details);
      for (const warning of data.warnings) element('li', warning, list);
    }
    refreshStatus.textContent = `Spectypus results refreshed (${data.generated_at}). Drafts and handover edits preserved; unavailable selections cleared.`;
  }
  document.getElementById('spectypus-refresh').addEventListener('click', async function () {
    if (location.protocol === 'file:') {
      this.disabled = true;
      refreshStatus.textContent = 'Loading local Spectypus results…';
      const script = document.createElement('script');
      delete window.efospecSpectypusRefresh;
      script.src = 'spectypus-refresh.js?t=' + Date.now();
      const finish = () => { script.remove(); this.disabled = false; delete window.efospecSpectypusRefresh; };
      script.onload = () => {
        try { applySnapshot(window.efospecSpectypusRefresh); }
        catch (error) { refreshStatus.textContent = `Refresh failed: ${error.message}`; }
        finally { finish(); }
      };
      script.onerror = () => {
        refreshStatus.textContent = 'Local refresh file unavailable. Keep this HTML in the nightly folder, or use Import saved refresh file.';
        finish();
      };
      document.body.appendChild(script);
      return;
    }
    this.disabled = true;
    refreshStatus.textContent = 'Loading saved Spectypus results…';
    try {
      const url = new URL('spectypus-refresh.json', location.href); url.searchParams.set('t', Date.now());
      const response = await fetch(url, {cache: 'no-store', credentials: 'same-origin'});
      if (!response.ok) throw Error(`HTTP ${response.status}`);
      applySnapshot(await response.json());
    } catch (error) { refreshStatus.textContent = `Refresh failed: ${error.message}`; }
    finally { this.disabled = false; }
  });
  document.getElementById('spectypus-import').addEventListener('change', async function () {
    const file = this.files[0]; if (!file) return;
    try { applySnapshot(JSON.parse(await file.text())); }
    catch (error) { refreshStatus.textContent = `Import failed: ${error.message}`; }
    finally { this.value = ''; }
  });
  render();
  intro.addEventListener('input', update);
  const copy = document.getElementById('slack-copy'); copy.hidden = false;
  copy.addEventListener('click', async () => {
    let copied = false;
    try { if (navigator.clipboard?.writeText) { await navigator.clipboard.writeText(text.value); copied = true; } } catch (_) {}
    if (!copied) { text.focus(); text.select(); try { copied = document.execCommand('copy'); } catch (_) {} }
    status.textContent = copied ? 'Slack summary copied.' : 'Text selected — press ⌘C or Ctrl+C to copy.';
  });
  update();
})();
