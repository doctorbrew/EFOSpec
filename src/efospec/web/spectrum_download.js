/* Dependency-free ZIP (STORE) writer. Original FITS/ASCII/JPG bytes stay intact. */
var EFOSpecSpectrumDownload = (() => {
  const encoder = new TextEncoder();
  function crc32(bytes) {
    let c = 0xffffffff;
    for (const b of bytes) {
      c ^= b;
      for (let k = 0; k < 8; k++) c = (c >>> 1) ^ ((c & 1) ? 0xedb88320 : 0);
    }
    return (c ^ 0xffffffff) >>> 0;
  }
  function zip(files) {
    const local = [], central = []; let offset = 0, centralSize = 0;
    if (files.length > 65535) throw Error('Too many files for one ZIP. Select fewer targets.');
    for (const file of files) {
      const name = encoder.encode(file.name), data = Uint8Array.from(atob(file.data), c => c.charCodeAt(0));
      if (name.length > 65535 || data.length > 0xffffffff || offset + data.length > 0xffffffff)
        throw Error('ZIP is too large. Select fewer targets.');
      const crc = crc32(data), h = new Uint8Array(30), v = new DataView(h.buffer);
      v.setUint32(0, 0x04034b50, true); v.setUint16(4, 20, true); v.setUint16(6, 0x800, true);
      v.setUint16(12, 33, true); // 1980-01-01; no invented observation timestamp
      v.setUint32(14, crc, true); v.setUint32(18, data.length, true); v.setUint32(22, data.length, true);
      v.setUint16(26, name.length, true);
      local.push(h, name, data);
      const ch = new Uint8Array(46), cv = new DataView(ch.buffer);
      cv.setUint32(0, 0x02014b50, true); cv.setUint16(4, 20, true); cv.setUint16(6, 20, true);
      cv.setUint16(8, 0x800, true); cv.setUint16(14, 33, true);
      cv.setUint32(16, crc, true); cv.setUint32(20, data.length, true); cv.setUint32(24, data.length, true);
      cv.setUint16(28, name.length, true); cv.setUint32(42, offset, true);
      central.push(ch, name); centralSize += 46 + name.length; offset += 30 + name.length + data.length;
    }
    if (offset + centralSize > 0xffffffff) throw Error('ZIP is too large. Select fewer targets.');
    const end = new Uint8Array(22), ev = new DataView(end.buffer);
    ev.setUint32(0, 0x06054b50, true); ev.setUint16(8, files.length, true); ev.setUint16(10, files.length, true);
    ev.setUint32(12, centralSize, true); ev.setUint32(16, offset, true);
    return new Blob([...local, ...central, end], {type:'application/zip'});
  }
  function build(config, indices, now = new Date(), {includeHost = true} = {}) {
    const selected = [...new Set(indices)].map(i => config.targets[i]);
    if (!selected.length || selected.some(t => !t)) throw Error('Select at least one target.');
    const files = selected.flatMap(t => t.files.filter(f => includeHost || !f.name.startsWith('_hostemission/'))
      .map(f => ({...f, name:(selected.length > 1 ? t.name+'/' : '')+f.name})));
    const prefix = selected.length === 1 ? selected[0].name : 'EFOSpec-spectra';
    return {name:prefix+'-'+config.night+'-'+now.toISOString().replace(/[:.]/g,'-')+'.zip', blob:zip(files)};
  }
  return {build};
})();
if (typeof document !== 'undefined') {
  const root = document.getElementById('spectrum-download');
  if (root) {
    const config = JSON.parse(document.getElementById('spectrum-download-payload').textContent);
    const status = document.getElementById('spectrum-download-status');
    const button = document.getElementById('spectrum-download-build');
    const host = document.getElementById('spectrum-download-host');
    const chosen = () => [...root.querySelectorAll('.spectrum-download-target:checked')].map(e => Number(e.value));
    button.disabled = true;
    root.addEventListener('change', () => {
      const count = chosen().length; button.disabled = !count;
      status.textContent = count ? count+' target(s) selected.' : 'No targets selected.';
      root.querySelectorAll('.spectrum-host-note').forEach(e => { e.hidden = !host.checked; });
    });
    button.addEventListener('click', () => {
      try {
        const result = EFOSpecSpectrumDownload.build(config, chosen(), new Date(), {includeHost:host.checked});
        const url = URL.createObjectURL(result.blob), link = document.createElement('a');
        link.href = url; link.download = result.name; document.body.append(link); link.click(); link.remove();
        setTimeout(() => URL.revokeObjectURL(url), 60000);
        status.textContent = 'Prepared '+result.name;
      } catch (error) { status.textContent = error.message; }
    });
  }
}
