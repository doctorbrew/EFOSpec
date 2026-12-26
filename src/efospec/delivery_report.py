"""Offline delivery controls for saved, eligible science products in an epoch log."""
import base64
from html import escape
from io import BytesIO, StringIO
import json
from pathlib import Path
import re

import numpy as np

from .delivery_source import check_night
from .delivery import digest, inspect_product
from .naming import source_order
from .delivery_identity import delivery_filename
from .wiserep import (_legacy_row, _safe_name, DEFAULT_SOURCE_GROUP, DEFAULT_PRIVATE_GROUPS,
                      DEFAULT_OBSERVERS, DEFAULT_REDUCERS)
from .wiserep_tar import HEADER, DEFAULTS, primary_copy


def designation_choices(name):
    """Permit a reviewed AT/SN prefix change, retaining the target designation."""
    match = re.fullmatch(r'(AT|SN)(\d{4}[a-z]+)', name)
    return [name, ('SN' if match[1] == 'AT' else 'AT') + match[2]] if match else [name]


def product_payload(path, result, night):
    """Use the same science validation and primary FITS conversion as CLI delivery."""
    before = digest(path)
    hdus, wave, flux, sigma, good, meta = inspect_product(path, object_name=result['object'])
    header = hdus[0].header
    check_night(header['DATE-OBS'], night)
    if result.get('role', 'science') != 'science':
        raise ValueError('Only science exposures are eligible for delivery')
    if 'provisional' in str(result.get('status')).lower() or result.get('wavelength_validated') is False:
        raise ValueError('Provisional reduction is not release ready')
    if header.get('QUALITY') not in {'Rapid', 'Final', 'Low', 'Med', 'High'}:
        raise ValueError('Spectrum quality has not been recorded')
    filename = delivery_filename(path, header, header['OBJECT'])
    _safe_name(filename)
    if len(filename) > 100:
        raise ValueError('Filename exceeds the upload tar format limit')
    binary = BytesIO()
    primary_copy(path, binary)
    text = StringIO()
    np.savetxt(text, np.column_stack([wave[good], flux[good]]), fmt='%.17e', delimiter='\t')
    record = dict(object=header['OBJECT'], observers='', reducers='', reduction_date='',
                  quality=header['QUALITY'], spectrum_type='Object',
                  review_notes='EFOSpec/PypeIt; ' + str(header.get('EPSTATUS', '')))
    names = dict(fits=filename, ascii=Path(filename).stem + '.asci')
    row = _legacy_row(record, header, names, [None, None], tgz=True)
    if digest(path) != before:
        raise ValueError('Science product changed while building the report')
    return dict(filename=filename, ascii_name=names['ascii'], source_sha256=before,
                fits_base64=base64.b64encode(binary.getvalue()).decode('ascii'),
                ascii=text.getvalue(), row=row, quality=header['QUALITY'],
                setup=' / '.join(str(header[k]) for k in ('GRISM', 'FILTER', 'SLIT')),
                samples=int(good.sum()), omitted=int((~good).sum()),
                original_object=header['OBJECT'], original_origin=header.get('ORIGOBJ', header['OBJECT']),
                target_keys=[key for key in ('TARGET', 'ESO OBS TARG NAME') if key in header],
                name_variants={name: delivery_filename(path, header, name)
                               for name in designation_choices(header['OBJECT'])})


def render_delivery(page, revision, run, manuals=()):
    frames = page.read(revision / 'observing-log.json').get('frames', [])
    science = {f['path']: f for f in frames if f.get('role') == 'science'}
    groups = {}
    for frame in science.values():
        name = frame.get('metadata', {}).get('OBJECT', 'Unknown')
        groups.setdefault(name, dict(object=name, observed=0, products=[], issues=[]))['observed'] += 1
    selected = {}
    for folder, manifest in [(revision / 'reduction', run), *manuals]:
        for result in manifest.get('results', []):
            raw = result.get('raw', '')
            if raw in science:
                selected[raw] = (folder, result, manifest)
    for raw, (folder, result, manifest) in selected.items():
        target = science[raw].get('metadata', {}).get('OBJECT', 'Unknown')
        group = groups[target]
        path = folder / 'products' / Path(result.get('product', '')).name
        try:
            if manifest.get('status') == 'PROVISIONAL':
                raise ValueError('Provisional reduction is not release ready')
            if result.get('raw_sha256', science[raw].get('sha256')) != science[raw].get('sha256'):
                raise ValueError('Science exposure hash mismatch')
            path.resolve().relative_to(page.root)
            group['products'].append(product_payload(path, result, page.night))
        except (OSError, ValueError, KeyError, TypeError) as error:
            group['issues'].append(str(error).replace(str(page.root), 'this night'))
    ordered = sorted(groups.values(), key=source_order)
    for i, group in enumerate(ordered):
        group['id'] = str(i)
        group['names'] = designation_choices(group['object'])
    config = dict(night=page.night, revision=revision.name, header=HEADER, defaults=DEFAULTS,
                  groups=ordered)
    rows = []
    for group in ordered:
        products = group['products']
        description = '; '.join(p['setup'] for p in products) or 'No eligible flux product'
        missing = group['observed'] - len(products)
        if missing:
            description += f'; {missing} exposure(s) unavailable for export'
        options = ('<option value="">Do not export</option><option value="public">Public</option>'
                   '<option value="private">Private</option>')
        disabled = '' if products else ' disabled'
        name_control = escape(group['object'])
        if len(group['names']) > 1:
            name_control = (f'<select data-delivery-name="{group["id"]}"'
                f' aria-label="Source name for {escape(group["object"], quote=True)}">' +
                ''.join(f'<option value="{escape(name, quote=True)}">{escape(name)}</option>'
                        for name in group['names']) + '</select>' +
                f'<small data-original-name="{group["id"]}" hidden>Reduced as {escape(group["object"])}</small>')
        rows.append(f'<tr><th scope="row">{name_control}</th><td>{len(products)}</td>'
                    f'<td>{escape(description)}</td><td><select data-delivery-type="{group["id"]}"'
                    f' aria-label="Spectrum type for {escape(group["object"], quote=True)}"{disabled}>'
                    '<option value="Object">Object</option><option value="Host">Host</option></select></td>'
                    f'<td><select data-delivery-target="{group["id"]}"'
                    f' aria-label="Access for {escape(group["object"], quote=True)}"{disabled}>{options}</select></td></tr>')
    payload = json.dumps(config, ensure_ascii=True).replace('<', '\\u003c').replace('>', '\\u003e').replace('&', '\\u0026')
    assets = Path(__file__).parent / 'web'
    return ('<style>' + (assets / 'delivery.css').read_text() + '</style>' +
        '<div id="delivery-export">'
        '<div class="table-wrap"><table><thead><tr><th>Target</th><th>Spectra</th><th>Available setups</th>'
        '<th>Spectrum type</th><th>Delivery</th></tr></thead><tbody>' + ''.join(rows) + '</tbody></table></div>'
        '<ul class="caption"><li>Access applies to all eligible flux spectra for each target.</li>'
        '<li>AT/SN changes apply to exports only. TNS registration is separate.</li></ul>'
        '<div id="delivery-identity" class="delivery-fields" hidden>'
        '<label>Name reviewer<input name="delivery-identity-reviewer" autocomplete="off"></label>'
        '<label>Classification reference or review note<input name="delivery-identity-evidence" autocomplete="off"></label>'
        '</div><p id="delivery-name-status" class="caption" role="status" aria-live="polite"></p>'
        '<details class="delivery-attribution" open><summary>Observer / reducer names and delivery details</summary>'
        '<div class="delivery-fields">'
        '<label>Observer names<input name="delivery-observers" autocomplete="off"'
        f' value="{escape(DEFAULT_OBSERVERS, quote=True)}"></label>'
        '<label>Reducer names<input name="delivery-reducers" autocomplete="off"'
        f' value="{escape(DEFAULT_REDUCERS, quote=True)}"></label>'
        '<label>Reduction date (UTC)<input name="delivery-date" type="date"></label>'
        '<label>WISeREP source group<input name="delivery-group" autocomplete="off"'
        f' value="{escape(DEFAULT_SOURCE_GROUP, quote=True)}"></label>'
        '<label>Private associated groups<input name="delivery-private-groups" autocomplete="off"'
        f' value="{escape(", ".join(DEFAULT_PRIVATE_GROUPS), quote=True)}"></label>'
        '<label>Private embargo ends (UTC)<input name="delivery-embargo" type="datetime-local" step="1"></label>'
        '</div></details>'
        '<label class="delivery-confirm"><input name="delivery-reviewed" type="checkbox"> '
        'I have reviewed the selected spectra, source names and public/private settings.</label>'
        '<div class="delivery-actions"><button type="button" id="delivery-build">Prepare public / private tarballs</button>'
        '<button type="button" id="delivery-clear">Reset delivery defaults</button></div>'
        '<p id="delivery-status" role="status" aria-live="polite">No spectra selected.</p>'
        '<div id="delivery-downloads"></div>'
        '<ul class="caption"><li>Local download only. No automatic 2D attachments.</li>'
        '<li>Private delivery does not restrict access to a published log.</li></ul>'
        '<noscript>JavaScript is required to prepare delivery tarballs. The observing log remains readable.</noscript>'
        '</div><script type="application/json" id="delivery-payload">' + payload + '</script>'
        '<script>' + (assets / 'delivery.js').read_text() + '</script>')
