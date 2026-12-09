(() => {
  'use strict';
  const payload = document.getElementById('fit-selection-data');
  if (!payload) return;
  const data = JSON.parse(payload.textContent);
  const panel = document.getElementById('spectypus-fitting');
  const inputs = [...panel.querySelectorAll('[data-fit-object]')];
  const reasons = [...panel.querySelectorAll('[data-fit-reason]')];
  const status = panel.querySelector('[data-fit-status]');
  const saveButton = panel.querySelector('[data-fit-save]');
  const loadButton = panel.querySelector('[data-fit-load]');
  const fileInput = panel.querySelector('[data-fit-file]');
  const reviewer = panel.querySelector('[data-fit-reviewer]');
  const controls = inputs.map(input => {
    const row = input.closest('tr');
    const get = name => row.querySelector(`[data-fit-z${name ? '-' + name : ''}]`);
    return {name: input.dataset.fitObject, input, z: get(''), kind: get('kind'), source: get('source'),
      host: get('host'), hostFields: get('host-fields'), uncertainty: get('uncertainty'),
      method: get('method'), frame: get('frame')};
  });
  const filename = 'spectypus-selection.json';
  let saved = data.saved;

  function sameBindings(a, b) {
    return Array.isArray(a) && Array.isArray(b) && a.length === b.length && a.every(first =>
      b.some(second => ['path', 'manifest', 'source_sha256', 'manifest_sha256'].every(key => first[key] === second[key])));
  }

  function validateRedshift(review) {
    const kinds = ['narrow_lines', 'host_lines', 'host_catalogue', 'transient_spectral'];
    if (!review || typeof review.value !== 'number' || !Number.isFinite(review.value) || review.value < 0) {
      throw Error('Enter a finite, nonnegative redshift.');
    }
    const manual = review.kind === 'user_input';
    if (manual) {
      if (review.confirmed === true || review.host_confirmed === true) throw Error('A chosen input is not a confirmed measurement.');
      if (['source', 'source_kind', 'reviewer', 'reviewed_at', 'host_name'].some(key =>
          review[key] != null && typeof review[key] !== 'string')) throw Error('Optional redshift details must be text.');
    } else {
      if (!kinds.includes(review.kind) || review.confirmed !== true ||
          ['source', 'reviewer', 'reviewed_at'].some(key => typeof review[key] !== 'string' || !review[key].trim()) ||
          !Number.isFinite(Date.parse(review.reviewed_at)) || !/(Z|[+-]\d\d:\d\d)$/.test(review.reviewed_at)) {
        throw Error('Invalid saved measurement review.');
      }
      if (['host_catalogue', 'host_lines'].includes(review.kind) &&
          (typeof review.host_name !== 'string' || !review.host_name.trim() || review.host_confirmed !== true)) {
        throw Error('Invalid saved host-association review.');
      }
    }
    if (review.uncertainty != null && (typeof review.uncertainty !== 'number' || !Number.isFinite(review.uncertainty) || review.uncertainty < 0)) {
      throw Error('Redshift uncertainty must be nonnegative.');
    }
    if (['reference_frame', 'method'].some(key => review[key] != null && typeof review[key] !== 'string')) {
      throw Error('Redshift method and frame must be text.');
    }
    const spectra = review.spectra || [];
    if (!Array.isArray(spectra) || (!manual && !spectra.length)) throw Error('Invalid saved spectrum identities.');
    const seen = new Set();
    for (const binding of spectra) {
      if (!binding || ['path', 'manifest'].some(key => typeof binding[key] !== 'string' || !binding[key] ||
          binding[key].startsWith('/') || binding[key].includes('\\') || binding[key].split('/').includes('..')) ||
          ['source_sha256', 'manifest_sha256'].some(key => typeof binding[key] !== 'string' || !/^[a-f0-9]{64}$/.test(binding[key]))) {
        throw Error('Invalid redshift spectrum or reduction identity.');
      }
      const key = JSON.stringify([binding.path, binding.manifest]);
      if (seen.has(key)) throw Error('Repeated redshift spectrum identity.');
      seen.add(key);
    }
    return review;
  }

  function validate(value) {
    if (!value || ![data.context.schema, data.redshift_schema].includes(value.schema) ||
        Object.entries(data.context).some(([key, expected]) => key !== 'schema' && value[key] !== expected) ||
        typeof value.revision !== 'string' || !/^[A-Za-z0-9_-]{1,128}$/.test(value.revision) ||
        !Array.isArray(value.objects)) throw Error('This is not a valid selection for this nightly folder.');
    const seen = new Set();
    for (const row of value.objects) {
      if (!row || typeof row.object_id !== 'string' || !row.object_id ||
          row.object_id !== row.object_id.trim() || seen.has(row.object_id) ||
          typeof row.fit !== 'boolean' || (row.reason !== undefined && typeof row.reason !== 'string')) {
        throw Error('The saved selection contains invalid or repeated objects.');
      }
      seen.add(row.object_id);
      if (row.fixed_redshift != null) {
        if (value.schema !== data.redshift_schema) throw Error('Redshift inputs require selection schema 2.');
        validateRedshift(row.fixed_redshift);
      }
    }
    return value;
  }

  function changed() {
    status.textContent = 'Unsaved changes — save fitting choices before the next Spectypus run.';
  }
  inputs.concat(reasons).forEach(input => input.addEventListener('input', changed));
  reviewer.addEventListener('input', changed);

  function showKind(control) {
    const host = ['host_lines', 'host_catalogue'].includes(control.kind.value);
    control.hostFields.hidden = !host;
  }
  controls.forEach(control => {
    [control.z, control.kind, control.source, control.host, control.uncertainty, control.method, control.frame].forEach(input =>
      input.addEventListener('input', () => {
        showKind(control); changed();
      }));
  });

  function showRedshifts(value) {
    const choices = new Map((value?.objects || []).map(row => [row.object_id, row]));
    controls.forEach(control => {
      const review = choices.get(control.name)?.fixed_redshift;
      control.z.value = review?.value ?? '';
      control.kind.value = review?.source_kind || (review?.kind !== 'user_input' ? review?.kind : '') || '';
      control.source.value = review?.source || '';
      control.host.value = review?.host_name || '';
      control.uncertainty.value = review?.uncertainty ?? '';
      control.method.value = review?.method || '';
      control.frame.value = review?.reference_frame || '';
      showKind(control);
    });
    const reviewers = [...new Set((value?.objects || []).map(row => row.fixed_redshift?.reviewer).filter(Boolean))];
    reviewer.value = reviewers.length === 1 ? reviewers[0] : '';
  }
  showRedshifts(saved);

  function apply(value) {
    saved = validate(value);
    const choices = new Map(saved.objects.map(row => [row.object_id, row]));
    inputs.forEach(input => { input.checked = choices.get(input.dataset.fitObject)?.fit === true; });
    reasons.forEach(input => { input.value = choices.get(input.dataset.fitReason)?.reason || ''; });
    showRedshifts(saved);
    status.textContent = 'Loaded saved choices. New names stay unchecked. Enter z and save to choose a fixed fit input.';
  }

  async function read(directory, name) {
    try {
      const handle = await directory.getFileHandle(name);
      return JSON.parse(await (await handle.getFile()).text());
    } catch (error) {
      if (error.name === 'NotFoundError') return null;
      throw error;
    }
  }

  async function write(directory, name, value, exclusive = false) {
    if (exclusive && await read(directory, name) !== null) throw Error('This saved revision already exists.');
    const handle = await directory.getFileHandle(name, {create: true});
    const stream = await handle.createWritable();
    try {
      await stream.write(JSON.stringify(value, null, 2) + '\n');
      await stream.close();
    } catch (error) {
      await stream.abort().catch(() => {});
      throw error;
    }
  }

  function collectRedshift(control, previous) {
    if (!control.input.checked) return previous;
    if (control.z.validity.badInput) throw Error(`Enter a valid redshift for ${control.name}.`);
    if (!control.z.value.trim()) return null;
    const value = Number(control.z.value);
    if (!Number.isFinite(value) || value < 0) throw Error(`Enter a nonnegative redshift for ${control.name}.`);
    const review = {value, kind: 'user_input', confirmed: false, spectra: data.bindings[control.name] || []};
    if (control.kind.value) review.source_kind = control.kind.value;
    if (control.source.value.trim()) review.source = control.source.value.trim();
    if (control.host.value.trim()) review.host_name = control.host.value.trim();
    if (control.uncertainty.value.trim()) review.uncertainty = Number(control.uncertainty.value);
    if (control.uncertainty.validity.badInput) throw Error('Enter a valid redshift uncertainty.');
    if (control.frame.value.trim()) review.reference_frame = control.frame.value.trim();
    if (control.method.value.trim()) review.method = control.method.value.trim();
    if (reviewer.value.trim()) review.reviewer = reviewer.value.trim();
    const fields = ['value', 'kind', 'source_kind', 'source', 'confirmed', 'host_name', 'uncertainty', 'reference_frame', 'method', 'reviewer'];
    if (previous && fields.every(key => review[key] === previous[key]) && sameBindings(review.spectra, previous.spectra)) return previous;
    if (previous && previous.kind !== 'user_input') review.prior_measurement = previous;
    return validateRedshift({...review, reviewed_at: new Date().toISOString()});
  }

  function collect() {
    // Keep choices for objects absent from this particular report/reduction.
    const choices = new Map((saved?.objects || []).map(row => [row.object_id, {...row}]));
    inputs.forEach((input, index) => {
      const fixed = collectRedshift(controls[index], choices.get(input.dataset.fitObject)?.fixed_redshift);
      const row = {object_id: input.dataset.fitObject, fit: input.checked, reason: reasons[index].value.trim()};
      if (fixed) row.fixed_redshift = fixed;
      choices.set(input.dataset.fitObject, row);
    });
    const random = Array.from(crypto.getRandomValues(new Uint8Array(16)), x => x.toString(16).padStart(2, '0')).join('');
    return {...data.context, schema: data.redshift_schema, revision: random, previous_revision: saved?.revision || null,
      saved_at: new Date().toISOString(), objects: [...choices.values()]};
  }

  function download(value) {
    const url = URL.createObjectURL(new Blob([JSON.stringify(value, null, 2) + '\n'], {type: 'application/json'}));
    const link = document.createElement('a');
    link.href = url; link.download = filename;
    document.body.append(link); link.click(); link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 30000);
    status.textContent = `Downloaded choices. Replace ${data.folder}/${filename} with this file before running Spectypus. Choices are not yet applied.`;
  }

  saveButton.addEventListener('click', async () => {
    saveButton.disabled = loadButton.disabled = true;
    try {
      const value = validate(collect());
      panel.querySelectorAll('input,select').forEach(input => { input.disabled = true; });
      if (typeof window.showDirectoryPicker !== 'function') { download(value); return; }
      let directory;
      try { directory = await window.showDirectoryPicker({mode: 'readwrite'}); }
      catch (error) {
        if (['SecurityError', 'NotSupportedError'].includes(error.name)) { download(value); return; }
        throw error;
      }
      const marker = await read(directory, 'spectypus-selection-context.json');
      if (!marker || Object.entries(data.context).some(([key, expected]) => marker[key] !== expected)) {
        throw Error('Choose the EFOSpec nightly folder shown below the controls.');
      }
      const current = await read(directory, filename);
      if (current) validate(current);
      if ((current?.revision || null) !== (saved?.revision || null)) {
        throw Error('Choices changed on disk. Load saved choices, review them, and save again.');
      }
      const history = await directory.getDirectoryHandle('spectypus-selection-revisions', {create: true});
      if (current && !await read(history, current.revision + '.json')) {
        await write(history, current.revision + '.json', current, true);
      }
      await write(history, value.revision + '.json', value, true);
      await write(directory, filename, value);
      saved = value;
      status.textContent = 'Saved for the next Spectypus run. No fits were started.';
    } catch (error) {
      status.textContent = error.name === 'AbortError' ? 'Save cancelled. Choices were not applied.' : 'Not saved: ' + error.message;
    } finally {
      saveButton.disabled = loadButton.disabled = false;
      panel.querySelectorAll('input,select').forEach(input => { input.disabled = false; });
    }
  });

  loadButton.addEventListener('click', () => fileInput.click());
  fileInput.addEventListener('change', async () => {
    saveButton.disabled = loadButton.disabled = true;
    panel.querySelectorAll('input,select').forEach(input => { input.disabled = true; });
    try {
      if (fileInput.files[0]) apply(JSON.parse(await fileInput.files[0].text()));
    } catch (error) { status.textContent = 'Not loaded: ' + error.message; }
    finally {
      fileInput.value = '';
      saveButton.disabled = loadButton.disabled = false;
      panel.querySelectorAll('input,select').forEach(input => { input.disabled = false; });
    }
  });
})();
