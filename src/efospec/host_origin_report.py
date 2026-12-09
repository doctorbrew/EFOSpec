"""Read-only, hash-checked spatial-origin evidence in the nightly source card."""
from html import escape
from pathlib import Path

from .host_origin import spectral_signature, MESSAGES
from .inventory import sha256


def load_origin(page, record):
    saved = record.get('host_origin')
    pointer = page.root/'QC/host-origin-current.json'
    parent = Path(record['record_path']).resolve()
    if pointer.exists():
        entries = page.read(pointer)
        if entries['night'] != page.night:
            raise ValueError('Spatial-origin pointer night mismatch')
        entry = entries['records'].get(Path(record['raw']).name)
        if entry and entry['parent_sha256'] == sha256(parent) and Path(entry['parent']).resolve() == parent:
            saved = entry
    if not saved:
        return None
    from .redshift_report import evidence_inside_night
    path = Path(saved['path']).resolve()
    if not evidence_inside_night(path, page.root) or sha256(path) != saved['sha256']:
        raise ValueError('Spatial-origin evidence changed or outside observing night')
    review = page.read(path)
    expected = {record[k]:record[k+'_sha256'] for k in ('raw', 'product', 'images')}
    if (review.get('schema_version') != 1 or review.get('physical_origin') != 'unconfirmed'
            or review.get('accepted_redshift') is not None or review.get('object') != record['object']
            or review.get('raw') != record['raw'] or review.get('inputs') != expected):
        raise ValueError('Spatial-origin identity or scientific contract changed')
    # A redshift refinement can invalidate windows without changing products.
    if review.get('spectral_sha256') != spectral_signature(record):
        return None
    for name, digest in {**review['artifacts'], **review['figures']}.items():
        artifact = Path(name).resolve()
        if not artifact.is_relative_to(path.parent) or sha256(artifact) != digest:
            raise ValueError('Spatial-origin artifact changed or outside evidence directory')
    for name, digest in expected.items():
        if sha256(Path(name)) != digest:
            raise ValueError('Spatial-origin scientific input changed')
    return dict(review, record_path=str(path))


def origin_section(page, record):
    review = load_origin(page, record)
    if review is None:
        return ''
    content = '<div class="host-origin"><h4>Narrow-line spatial origin check</h4>'
    content += '<p class="qc-status-bad">'+escape(MESSAGES.get(review['status'], review['reason']))+'</p>'
    content += '<p>Native detector profiles before and after the saved sky subtraction, with varied line and bracketing continuum windows. Scaled continuum is a shape reference, not a measured PSF. Physical origin remains unconfirmed; accepted spectra and redshifts are unchanged.</p>'
    if review.get('wavelength_validated') is False:
        content += '<p class="qc-status-bad">Wavelength calibration is unvalidated; line identities and windows remain provisional.</p>'
    if review['lines']:
        content += '<table><thead><tr><th>Line group</th><th>Spatial result</th><th>Peak offset (pixels)</th></tr></thead><tbody>'
        for line in review['lines']:
            value = line.get('peak_offset_pixels')
            offset = 'Not measured' if value is None else f'{value:+.1f}'
            content += '<tr><td>'+escape(line['group'])+'</td><td>'+escape(line['status'])+'</td><td>'+offset+'</td></tr>'
        content += '</tbody></table>'
    links = [page.download(Path(review['record_path']), 'Spatial assessment and provenance')]
    links += [page.download(Path(p), 'Spatial figure PDF') for p in review['figures'] if p.endswith('.pdf')]
    content += '<p>'+' · '.join(links)+'</p>'
    for p in review['figures']:
        if p.endswith('.jpg'):
            content += page.figure(Path(p), record['object']+' / narrow-line spatial origin', full_width=True)
    content += '<details><summary>Spatial arrays, windows and masks</summary><p>'
    content += ' · '.join(page.download(Path(p), Path(p).stem) for p in review['artifacts'])
    return content+'</p></details></div>'
