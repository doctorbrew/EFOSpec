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
  const filename = 'spectypus-selection.json';
  let saved = data.saved;

  function validate(value) {
    if (!value || Object.entries(data.context).some(([key, expected]) => value[key] !== expected) ||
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
    }
    return value;
  }

  function changed() {
    status.textContent = 'Unsaved changes — save fitting choices before the next Spectypus run.';
  }
  inputs.concat(reasons).forEach(input => input.addEventListener('input', changed));

  function apply(value) {
    saved = validate(value);
    const choices = new Map(saved.objects.map(row => [row.object_id, row]));
    inputs.forEach(input => { input.checked = choices.get(input.dataset.fitObject)?.fit === true; });
    reasons.forEach(input => { input.value = choices.get(input.dataset.fitReason)?.reason || ''; });
    status.textContent = 'Loaded saved choices. New object names remain unchecked until selected.';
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

  function collect() {
    // Keep choices for objects absent from this particular report/reduction.
    const choices = new Map((saved?.objects || []).map(row => [row.object_id, {...row}]));
    inputs.forEach((input, index) => {
      choices.set(input.dataset.fitObject, {object_id: input.dataset.fitObject,
        fit: input.checked, reason: reasons[index].value.trim()});
    });
    const random = Array.from(crypto.getRandomValues(new Uint8Array(16)), x => x.toString(16).padStart(2, '0')).join('');
    return {...data.context, revision: random, previous_revision: saved?.revision || null,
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
    inputs.concat(reasons).forEach(input => { input.disabled = true; });
    try {
      const value = validate(collect());
      if (typeof window.showDirectoryPicker !== 'function') { download(value); return; }
      const directory = await window.showDirectoryPicker({mode: 'readwrite'});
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
      inputs.concat(reasons).forEach(input => { input.disabled = false; });
    }
  });

  loadButton.addEventListener('click', () => fileInput.click());
  fileInput.addEventListener('change', async () => {
    try {
      if (fileInput.files[0]) apply(JSON.parse(await fileInput.files[0].text()));
    } catch (error) { status.textContent = 'Not loaded: ' + error.message; }
    finally { fileInput.value = ''; }
  });
})();
