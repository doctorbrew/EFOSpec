"""Resolve a reviewed science exposure and its original reduction evidence."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import hashlib
import json
from pathlib import Path

from astropy.io import fits

from .inventory import sha256
from .naming import observing_night
from .night_layout import resolve_night, safe_path
from .night_records import selected_night, worker_layout
from .paths import dated_root


def check_night(date_obs, night):
    """UTC noon inclusive to the next UTC noon exclusive, as in product naming."""
    if observing_night(date_obs) != date.fromisoformat(night).strftime('%Y%m%d'):
        raise ValueError('FITS exposure is outside the selected observing night')


def check_destination(path):
    """Never create a legacy subtree inside a flat night, even through a symlink."""
    try:
        root = dated_root(path)
    except ValueError:
        return
    if (path.is_relative_to(root/'efospec') and (root/'efospec').is_dir()
            and resolve_night(root.parents[1], root.name).mode == 'legacy'
            and not worker_layout(path)):
        return
    raise ValueError('Keep delivery outputs outside dated products. Use runs/publication/'+root.name)


@dataclass(frozen=True)
class DeliverySource:
    selection: str | None = None
    manifest: Path | None = None
    manifest_sha256: str | None = None
    result: dict | None = None
    raw: dict | None = None


def _read(path, expected=None):
    data = path.read_bytes()
    actual = hashlib.sha256(data).hexdigest()
    if expected is not None and actual != expected:
        raise ValueError('Saved delivery evidence hash mismatch: '+path.name)
    return json.loads(data), actual


def _check_frame(log, raw):
    frames = [f for f in log['frames'] if f['path'] == raw['path']]
    if (len(frames) != 1 or frames[0].get('role') != 'science'
            or frames[0].get('sha256') != raw['sha256']):
        raise ValueError('Expected a unique science exposure in the observing log')


def _flat_origin(root, product):
    current = selected_night(resolve_night(root.parents[1], root.name))
    key = str(product.relative_to(root))
    jobs = [job for job in current['deliverable'] if job.startswith('flux/')
            and key in current['artifacts'][job]['files']]
    if len(jobs) != 1 or product.parent != root/'extraction':
        raise ValueError('Spectrum is not eligible for delivery')
    exposure = jobs[0].split('/', 1)[1]
    raw = current['raw'][exposure]
    extraction = current['artifacts']['extraction/'+exposure]
    if extraction.get('role', 'science') != 'science':
        raise ValueError('Only science exposures are eligible for delivery')
    # Older inventories could include standards in deliverable. Always consult
    # the hash-bound frame, independent of both that list and the result role.
    log = 'QC/metadata/observing-log.json'
    _check_frame(_read(root/log, current['files'][log])[0], raw)
    worker = Path(current['worker'])/'runs'/root.name/'efospec'
    original = safe_path(worker, current['sources'][key])
    folder = Path(extraction['source'])
    if original.parent != folder/'products' or original.name != product.name:
        raise ValueError('Selected product and extraction origin disagree')
    manifest = safe_path(folder, 'run.json')
    return (current.get('science_selection', current['generation']), original,
            manifest, extraction['run_sha256'], raw)


def delivery_source(product):
    """Bind flat products to the selected origin, including retained revisions."""
    product = Path(product).resolve()
    try:
        root = dated_root(product)
    except ValueError:
        root = None
    selection = expected = raw = None
    original = product
    manifest = product.parent.parent/'run.json'
    if root and worker_layout(product):
        raise ValueError('Select the published science product from extraction/')
    if root and (root/'QC/metadata').exists() and not (root/'QC').is_symlink():
        selection, original, manifest, expected, raw = _flat_origin(root, product)
    elif product.parent.name != 'products' or not manifest.is_file():
        if root and product.parent == root/'extraction':
            raise ValueError('Missing settled flat night')
        return DeliverySource()  # Standalone reviewed FITS, no reduction tree.
    if root:
        check_night(fits.getheader(product)['DATE-OBS'], root.name)
    run, checksum = _read(manifest, expected)
    matches = [r for r in run.get('results', []) if Path(r.get('product', '')).resolve() == original]
    if len(matches) != 1:
        raise ValueError('No unique saved reduction result for this product')
    row = matches[0]
    if row.get('role', 'science') != 'science':
        raise ValueError('Only science exposures are eligible for delivery')
    if (run.get('status') == 'PROVISIONAL' or 'provisional' in str(row.get('status')).lower()
            or row.get('wavelength_validated') is False):
        raise ValueError('Provisional reduction is not release ready')
    bound = row.get('product_sha256', {}).get(str(original))
    if bound is not None and sha256(product) != bound:
        raise ValueError('Saved product hash mismatch: '+product.name)
    if raw is not None:
        if row['raw'] != raw['path'] or row.get('raw_sha256', raw['sha256']) != raw['sha256']:
            raise ValueError('Selected raw exposure differs from the original reduction')
    else:
        raw = dict(path=row['raw'], sha256=row.get('raw_sha256'))
        log = manifest.parent.parent/'observing-log.json'
        if log.is_file():
            frames, _ = _read(log)
            _check_frame(frames, raw)
    return DeliverySource(selection, manifest, checksum, row, raw)
