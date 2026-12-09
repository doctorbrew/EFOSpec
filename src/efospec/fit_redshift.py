"""Validate chosen fit inputs and historical reviewed redshift records."""
from datetime import datetime
import math
from pathlib import PurePosixPath
import re

KINDS = {'narrow_lines', 'host_lines', 'host_catalogue', 'transient_spectral', 'user_input'}


def validate_redshift(value):
    def text(key):
        return isinstance(value.get(key), str) and bool(value[key].strip())

    if not isinstance(value, dict):
        raise ValueError('Redshift must be a record')
    z = value.get('value')
    if type(z) not in (int, float) or not math.isfinite(z) or z < 0:
        raise ValueError('Redshift must be a finite nonnegative number')
    manual = value.get('kind') == 'user_input'
    if manual:
        if value.get('confirmed') is True or value.get('host_confirmed') is True:
            raise ValueError('A chosen fit input is not a confirmed measurement or host association')
        for key in ('source', 'source_kind', 'reviewer', 'reviewed_at', 'host_name'):
            if value.get(key) is not None and not isinstance(value[key], str):
                raise ValueError('Optional redshift details must be text')
    else:
        if (not isinstance(value.get('kind'), str) or value['kind'] not in KINDS
                or value.get('confirmed') is not True or not text('source')
                or not text('reviewer') or not text('reviewed_at')):
            raise ValueError('Reviewed measurement needs a source, kind and explicit review')
        try:
            stamp = datetime.fromisoformat(value['reviewed_at'].replace('Z', '+00:00'))
            if stamp.utcoffset() is None:
                raise ValueError('missing timezone')
        except ValueError as exc:
            raise ValueError('Redshift review time must include a timezone') from exc
        if value['kind'] in {'host_catalogue', 'host_lines'}:
            if not text('host_name') or value.get('host_confirmed') is not True:
                raise ValueError('Host redshift needs a named, explicitly confirmed host association')
    uncertainty = value.get('uncertainty')
    if uncertainty is not None and (type(uncertainty) not in (int, float)
                                   or not math.isfinite(uncertainty) or uncertainty < 0):
        raise ValueError('Redshift uncertainty must be finite and nonnegative')
    for key in ('method', 'reference_frame'):
        if value.get(key) is not None and not isinstance(value[key], str):
            raise ValueError('Redshift method and frame must be text')
    spectra = value.get('spectra', [])
    if not isinstance(spectra, list) or (not manual and not spectra):
        raise ValueError('Redshift needs its reviewed spectrum and reduction identities')
    seen = set()
    for binding in spectra:
        if not isinstance(binding, dict):
            raise ValueError('Invalid redshift spectrum binding')
        for key in ('path', 'manifest'):
            path = binding.get(key)
            if (not isinstance(path, str) or not path or '\\' in path
                    or PurePosixPath(path).is_absolute() or '..' in PurePosixPath(path).parts):
                raise ValueError('Redshift binding paths must stay inside the nightly folder')
        for key in ('source_sha256', 'manifest_sha256'):
            if not isinstance(binding.get(key), str) or not re.fullmatch('[a-f0-9]{64}', binding[key]):
                raise ValueError('Redshift binding requires spectrum and manifest SHA256')
        identity = (binding['path'], binding['manifest'])
        if identity in seen:
            raise ValueError('Repeated redshift spectrum binding')
        seen.add(identity)
    return value


def spectrum_bindings(root, groups):
    """Current displayed ASCII products, keyed by exact object name."""
    from pathlib import Path
    from .inventory import sha256
    result = {}
    for folder, run in groups:
        manifest = folder / 'run.json'
        if not manifest.is_file():
            continue
        manifest_hash = sha256(manifest)
        for row in run.get('results', []):
            if row.get('role') != 'science' or not row.get('product'):
                continue
            path = (folder / Path(row['product'])).with_suffix('.asci').resolve()
            if not path.is_file():
                continue
            binding = dict(path=path.relative_to(root).as_posix(), source_sha256=sha256(path),
                           manifest=manifest.resolve().relative_to(root).as_posix(), manifest_sha256=manifest_hash)
            entries = result.setdefault(str(row['object']).strip(), [])
            if binding not in entries:
                entries.append(binding)
    return {name: sorted(rows, key=lambda row: (row['path'], row['manifest'])) for name, rows in result.items()}


def redshift_cells(name, index, choice, bindings):
    from html import escape
    review = choice.get('fixed_redshift') or {}
    source_kind = review.get('source_kind', review.get('kind', ''))
    def field(key, label, value='', *, numeric=False):
        kind = 'number" min="0" step="any' if numeric else 'text'
        return (f'<label>{label}<input type="{kind}" data-fit-z-{key} '
                f'aria-label="{label} for {escape(name, quote=True)}" value="{escape(str(value if value is not None else ""), quote=True)}"></label>')
    z = (f'<td data-label="Redshift z"><input type="number" min="0" step="any" data-fit-z '
         f'aria-label="Redshift z for {escape(name, quote=True)}" value="{review.get("value", "")}">'
         '<details><summary>Measurement details</summary>'
         + field('uncertainty', 'Uncertainty', review.get('uncertainty'), numeric=True)
         + field('frame', 'Reference frame', review.get('reference_frame'))
         + field('method', 'Method', review.get('method')) + '</details></td>')
    options = [('', 'Unspecified (optional)'), ('narrow_lines', '2D / narrow lines'),
               ('host_lines', 'Host emission lines'), ('host_catalogue', 'NED / host catalogue'),
               ('transient_spectral', 'Transient spectral estimate')]
    source = '<td data-label="Source / notes (optional)"><select data-fit-z-kind aria-label="Redshift source kind for '+escape(name, quote=True)+'">'
    source += ''.join(f'<option value="{key}"'+(' selected' if source_kind == key else '')+'>'+label+'</option>'
                      for key, label in options) + '</select>'
    source += field('source', 'Reference / notes (optional)', review.get('source'))
    host = source_kind in {'host_catalogue', 'host_lines'}
    source += '<div data-fit-z-host-fields'+('' if host else ' hidden')+'>'+field('host', 'Host name (optional)', review.get('host_name'))+'</div>'
    source += '</td>'
    return z + source

