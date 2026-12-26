"""Plan exposure-level nightly updates without modifying earlier reductions."""
import json
from pathlib import Path

from .inventory import sha256
from .retained_reductions import product_paths, raw_key, retained_reductions


class _History:
    def __init__(self, root, night):
        self.root, self.night, self.warnings = root, night, []

    def read(self, path):
        if not path.exists():
            return {}
        try:
            return json.loads(path.read_text())
        except (OSError, ValueError) as exc:
            self.warnings.append(f'{path}: {exc}')
            return {}


def _check(hashes):
    for name, digest in hashes.items():
        if not digest or sha256(Path(name)) != digest:
            raise ValueError(f'Incremental dependency changed: {name}')


def _standard_hashes(entry):
    """A response is reusable only with its original raw and calibration inputs."""
    if entry['fit']['status'] != 'response_built_unvalidated':
        raise ValueError('standard response was not completed')
    response = entry['fit']['response']
    hashes = dict(entry['calibration']['raw_inputs'])
    hashes.update(entry['counts']['product_sha256'])
    hashes.update({response['path']: response['sha256'],
                   response['standard_raw']: response['standard_sha256'],
                   response['extinction']['path']: response['extinction']['sha256']})
    if response['standard_raw'] != entry['frame']['path']:
        raise ValueError('standard response identity mismatch')
    return hashes


def _detector_hashes(source, row, frame):
    """Reuse a completed detector calculation without certifying its coverage."""
    from .native_sky import red_flux_eligible, wavelength_accepted
    from .spectral_coverage import CoveragePolicy
    from .spectrum_download import check_quality_sidecar, digest
    coverage = row['calibration_coverage']
    calibration = row['calibration']
    policy = CoveragePolicy(wavelength='detector-review').record()
    if (source.get('method') != 'native_raw_calibration_daily_standards'
            or source.get('execution_status') not in ('complete', 'partial')
            or calibration.get('mode') != 'native_raw_only'
            or calibration.get('wavelength_policy') or row.get('flux_policy')
            or coverage['policy'] != policy or calibration['coverage_policy'] != policy
            or row['role'] != frame['role'] or not 0 < row['valid_flux_fraction'] <= 1):
        raise ValueError('not a completed detector-coverage calculation')
    response = row['sensitivity']
    if response['setup'] != frame['setup'] or response['night'] != source['night']:
        raise ValueError('saved response setup or night mismatch')
    if frame['setup']['grism'] == 'Gr16':
        if not all(red_flux_eligible(sky) for sky in (row['sky_flexure'], response['standard_wavelength_status'])):
            raise ValueError('pending red sky checks')
    elif frame['role'] == 'science' and not wavelength_accepted(row['sky_flexure']):
        raise ValueError('science sky checks failed')
    product = Path(row['product'])
    quality = Path(coverage['quality_ascii'])
    if quality != product.with_suffix('.quality.asci'):
        raise ValueError('wrong detector quality sidecar')
    quality_data = quality.read_bytes()
    check_quality_sidecar(product, quality_data)
    return {**calibration['raw_inputs'], response['path']:response['sha256'],
            response['standard_raw']:response['standard_sha256'],
            response['extinction']['path']:response['extinction']['sha256'],
            row['images']:row['images_sha256'], row['native_spec2d']:row['native_spec2d_sha256'],
            row['native_spec1d']:row['native_spec1d_sha256'], str(quality):digest(quality_data)}


def plan_reduction(state, revision, frames):
    """Newest attempt wins. New calibrations do not silently replace old spectra."""
    revision = Path(revision).resolve()
    history = _History(revision.parent.parent, state['night'])
    selected = {f['path']: f for f in frames if
        f['role'] in {'science', 'standard_candidate'} and 'duplicate_of' not in f
        and not f.get('selection_exclusion')
        and (not state.get('targets') or f['metadata']['OBJECT'] in state['targets'])}
    # Include setup-matched standards as dependencies, even with --target.
    if state.get('flux_calibration', 'archive') == 'same-night':
        from .daily_reduction import matches, supported
        standards = [f for f in frames if f['role'] == 'standard_candidate'
                     and 'duplicate_of' not in f and not f.get('selection_exclusion')
                     and any(matches(t, f) for t in selected.values() if supported(t))]
        selected.update({f['path']: f for f in standards})
    groups = retained_reductions(history, revision, {}, incremental=True, current_frames=frames)
    # Reserve primary names before restricting to a target, a rerun or new files.
    # Older counts-only exports did not have unique numbers. Reserve their
    # numbers only when the run records an actual per-exposure assignment.
    reserved = {}
    for _, source in groups:
        for row in source.get('results', []):
            reserved.setdefault(raw_key(row), Path(row['product']).name.removesuffix('_f.fits'))
    for _, source in groups:
        for raw, name in source.get('product_basenames', {}).items():
            reserved.setdefault(raw, name)
    scope = state.get('flat_selection')
    if scope:
        raws = set(scope['raws'])
        if not raws or not raws.issubset(selected):
            raise ValueError('Selected raw exposure unavailable')
        return dict(schema_version=1, night=state['night'], mode='all',
                    input_sha256={k:selected[k]['sha256'] for k in sorted(raws)},
                    process=[dict(raw=k) for k in sorted(raws)], reuse=[], warnings=history.warnings,
                    reserved_basenames=reserved, scope=scope)
    reused = {}
    if state.get('reduction_mode', 'missing') != 'all':
        forced = set(state.get('explicit_review_raws', []))
        for folder, source in groups:
            policy = source.get('flux_calibration', 'same-night' if
                source.get('method') == 'native_raw_calibration_daily_standards' else 'archive')
            if policy != state.get('flux_calibration', 'archive') or source.get('status') == 'PROVISIONAL':
                continue
            unsuccessful = {raw_key(r) for k in ('errors', 'review_counts', 'skipped')
                            for r in source.get(k, [])}
            for row in source.get('results', []):
                raw = raw_key(row)
                if raw not in selected or raw in unsuccessful or Path(raw).name in forced:
                    continue
                if policy == 'same-night':
                    from .spectral_coverage import saved_coverage_policy
                    setup = selected[raw]['setup']
                    if saved_coverage_policy(setup, source) != saved_coverage_policy(setup, state):
                        continue
                if (row.get('flux_calibrated') is False
                        or row.get('valid_flux_fraction', 1) <= 0):
                    continue
                try:
                    hashes = {str(folder/'run.json'): sha256(folder/'run.json'),
                              raw: selected[raw]['sha256']}
                    hashes.update({str(p): sha256(p) for p in product_paths(folder, row, 'results')})
                    if row.get('status') == 'PROVISIONAL':
                        if policy != 'same-night' or folder.name != 'reduction':
                            continue
                        hashes.update(_detector_hashes(source, row, selected[raw]))
                    standard = None
                    if selected[raw]['role'] == 'standard_candidate' and policy == 'same-night':
                        standard = next((s for s in source.get('standards', [])
                                         if s['frame']['path'] == raw), None)
                        if standard is None:
                            raise ValueError('no saved response for this standard')
                        if (standard['frame']['sha256'] != selected[raw]['sha256'] or
                                standard['frame']['setup'] != selected[raw]['setup'] or
                                standard['frame']['night'] != selected[raw]['night']):
                            raise ValueError('saved standard identity mismatch')
                        hashes.update(_standard_hashes(standard))
                    _check(hashes)
                    reused[raw] = dict(raw=raw, object=selected[raw]['metadata']['OBJECT'],
                        source_run=str(folder), product=row['product'], hashes=hashes, standard=standard,
                        status=row.get('status'))
                except (OSError, ValueError, KeyError) as exc:
                    history.warnings.append(f'{Path(raw).name}: reprocess: {exc}')
    pending = [dict(raw=raw, object=f['metadata']['OBJECT'], role=f['role'],
                    reason='explicit rerun' if state.get('reduction_mode') == 'all' else
                    'no reusable successful reduction for the current identity and policy')
               for raw, f in selected.items() if raw not in reused]
    return dict(schema_version=1, night=state['night'],
                mode=state.get('reduction_mode', 'missing'),
                input_sha256={raw: f['sha256'] for raw, f in selected.items()},
                process=pending, reuse=list(reused.values()), warnings=history.warnings,
                reserved_basenames=reserved)


def load_plan(path, frames, *, night=None):
    """Workers recheck the plan and all reused dependencies before using it."""
    if path is None:
        return None
    plan = json.loads(Path(path).read_text())
    known = {f['path']: f['sha256'] for f in frames}
    if plan.get('schema_version') != 1 or (night and plan['night'] != night):
        raise ValueError('invalid incremental plan or observing night')
    if any(known.get(raw) != digest for raw, digest in plan['input_sha256'].items()):
        raise ValueError('incremental plan raw selection changed')
    process = [r['raw'] for r in plan['process']]
    reuse = [r['raw'] for r in plan['reuse']]
    if (len(set(process + reuse)) != len(process + reuse) or
            set(process + reuse) != set(plan['input_sha256'])):
        raise ValueError('incremental plan must partition the selected exposures')
    _check(plan['input_sha256'])
    for entry in plan['reuse']:
        _check(entry['hashes'])
    return plan
