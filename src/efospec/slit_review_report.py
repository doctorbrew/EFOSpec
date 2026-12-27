"""Explicit, revision-local display choices for reviewed slit emission and traces."""
import json
import math
from pathlib import Path

from .inventory import sha256


def load_slit_selection(revision, run):
    """Select a saved replay only for its own exposure. Never change a parent manifest."""
    qc = revision/'QC'
    pointer = qc/'slit-review-selection.json'
    if not pointer.exists():
        return {}, []
    selection = json.loads(pointer.read_text())
    parent = sha256(revision/'reduction/run.json')
    if selection['parent_sha256'] != parent:
        raise ValueError('Slit review reduction changed')
    reviews = {}
    replacements = []
    for raw, entry in selection['records'].items():
        for filename, expected in entry['files'].items():
            file = Path(filename).resolve()
            if not file.is_relative_to(qc.resolve()) or sha256(file) != expected:
                raise ValueError('Slit review file changed or outside QC')

        def verified(filename):
            if str(filename) not in entry['files']:
                raise ValueError('Unbound slit review artifact')
            return Path(filename)

        original, = [r for r in run['results'] if Path(r['raw']).name == raw]
        row = original
        if entry.get('replay'):
            folder = verified(entry['replay']).parent
            replay = json.loads((verified(folder/'run.json')).read_text())
            row, = replay['results']
            if (replay['input_sha256']['manifest'] != parent or replay.get('errors')
                    or replay['parent_product'] != Path(original['product']).name
                    or replay['recipe_sha256'] != sha256(verified(folder/'recipe.json'))
                    or row['target']['selected'] != entry['selected_trace']
                    or row['raw'] != original['raw'] or row['object'] != original['object']
                    or row['raw_sha256'] != original['raw_sha256']):
                raise ValueError('Slit review extraction mismatch')
            product = verified(row['product'])
            if product.parent != folder/'products':
                raise ValueError('Unexpected slit review product location')
            verified(product.with_suffix('.asci'))
            quality = row.get('calibration_coverage', {}).get('quality_ascii')
            if quality:
                verified(quality)
            verified(row['native_spec1d'])
            verified(row['native_spec2d'])
            for path in (folder/'style-preview').glob('FitSpectrum_*.json'):
                plot = json.loads(verified(path).read_text())
                for output in plot['outputs']:
                    verified(output)
            replacements.append((folder, dict(replay, slit_trace=entry['trace'])))

        path = verified(entry['evidence'])
        evidence = json.loads(path.read_text())
        if (evidence['object'] != row['object'] or evidence['trace'] != entry['trace']
                or evidence['frame'] != 'topocentric vacuum Angstrom'
                or evidence['accepted_redshift'] is not None
                or not math.isfinite(entry['z']) or entry['z'] <= -1):
            raise ValueError('Slit review identity or measurement mismatch')
        inputs = {}
        for key in ('raw', 'images', 'product'):
            name = row[key]
            digest = sha256(Path(name))
            if digest != evidence['inputs'][name] or digest != row.get(key+'_sha256', digest):
                raise ValueError('Slit review input changed')
            inputs[key] = name
            inputs[key+'_sha256'] = digest
        figures = {str(verified(f)): entry['files'][f] for f in entry['figures']}
        reviews[raw] = dict(inputs, object=row['object'], record_path=str(path),
                            figures=figures, host_identified=False, slit_review=entry,
                            spectral=dict(status='tentative_off_trace', z=None, solutions=[]))
    return reviews, replacements


def apply_slit_reviews(revision, run, redshifts):
    """Keep a selected trace across searches, binding manual z to its original evidence."""
    reviews, replacements = load_slit_selection(revision, run)
    if not reviews:
        return run, [], redshifts
    records = dict(redshifts)
    replaced = set()
    for raw, review in reviews.items():
        entry = review['slit_review']
        if entry.get('replay'):
            replaced.add(review['raw'])
        previous = records.get(raw)
        if previous is None:
            continue
        if sha256(Path(previous['record_path'])) != entry['parent_record_sha256']:
            # A fresh search supersedes the earlier estimate only on the same trace.
            if any(previous.get(k+'_sha256') != review[k+'_sha256']
                   for k in ('raw', 'images', 'product')):
                raise ValueError('New host evidence does not match the reviewed extraction')
            continue
        records[raw] = dict(review, ned=previous['ned'],
                            centred_record=None if entry.get('replay') else previous)
    return dict(run, results=[r for r in run['results'] if r['raw'] not in replaced]), replacements, records
