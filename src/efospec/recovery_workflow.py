"""Bounded, explicit recovery trials; recommendation is not scientific acceptance."""
from copy import deepcopy
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import uuid

import numpy as np

from .inventory import sha256


def _read(path):
    return json.loads(Path(path).read_text())


def _write(path, value):
    Path(path).write_text(json.dumps(value, indent=2, allow_nan=False)+'\n')


def dated_output(parent, output):
    """Keep new recovery artifacts in the selected night's revision QC tree."""
    parent, output = Path(parent).resolve(), Path(output).resolve()
    night = _read(parent/'run.json')['night']
    if not any(p.name == 'efospec' and p.parent.name == night and p.parent.parent.name == 'runs'
               for p in (parent, *parent.parents)):
        raise ValueError('Recovery requires a dated runs/DATE/efospec parent')
    qc = parent.parent/'QC'
    if output == qc or not output.is_relative_to(qc):
        raise ValueError('Recovery output must be a fresh subfolder of the parent revision QC directory')
    return parent, output


def trial_options(degrees, offsets):
    degrees, offsets = tuple(degrees), tuple(offsets)
    if (not degrees or len(set(degrees)) != len(degrees)
            or any(type(d) is not int or d not in (1, 2, 3) for d in degrees)):
        raise ValueError('Choose distinct spatial degrees from 1, 2 and 3')
    if (not offsets or len(set(offsets)) != len(offsets)
            or any(type(x) not in (int, float) or not np.isfinite(x) or abs(x) > 5 for x in offsets)
            or len(degrees)*len(offsets) > 9):
        raise ValueError('Choose distinct offsets within five pixels, with at most nine trials')
    return degrees, offsets


def recommend(trials):
    eligible = [t for t in trials if t.get('eligible') and np.isfinite(t['holdout_mean_square'])]
    return min(eligible, key=lambda t:(t['holdout_mean_square'], t['degree'], abs(t['offset'])))['id'] if eligible else None


def compare_flux(wave, flux, valid, other_wave, other_flux, other_valid, *, width=100.):
    """Compare common observed-air bins; no interpolation or extrapolation."""
    lo = max(float(np.min(wave)), float(np.min(other_wave)))
    hi = min(float(np.max(wave)), float(np.max(other_wave)))
    edges = np.arange(np.floor(lo/width)*width, hi+width, width) if hi > lo else []
    centers, ratios = [], []
    for left, right in zip(edges[:-1], edges[1:]):
        a = valid & np.isfinite(flux) & (wave >= max(left, lo)) & (wave < min(right, hi+1e-8))
        b = other_valid & np.isfinite(other_flux) & (other_wave >= max(left, lo)) & (other_wave < min(right, hi+1e-8))
        base = float(np.median(flux[a])) if a.any() else None
        ratio = float(np.median(other_flux[b])/base) if base is not None and base > 0 and b.any() else None
        centers.append(float((left+right)/2)); ratios.append(ratio if ratio is not None and np.isfinite(ratio) else None)
    values = np.array([abs(v-1) for v in ratios if v is not None])
    return dict(bin_width_angstrom=width, centers_air_angstrom=centers, ratios=ratios,
                compared_bins=len(values), median_absolute_fractional_difference=float(np.median(values)) if len(values) else None,
                maximum_absolute_fractional_difference=float(np.max(values)) if len(values) else None,
                limitation='Conditional sensitivity to bands and degree, not a propagated background uncertainty.')


def _eligible(manifest):
    from .native_sky import wavelength_accepted
    results = manifest.get('results', [])
    return (manifest.get('execution_status') == 'complete' and not manifest.get('errors')
            and manifest.get('status') != 'PROVISIONAL' and manifest.get('wavelength_validated') is not False
            and len(results) == 1 and results[0].get('status') != 'PROVISIONAL'
            and results[0].get('valid_flux_fraction', 0) > 0
            and wavelength_accepted(results[0]['sky_flexure']))


def run_trials(parent, raw, recipe, output, *, degrees=(1, 2), offsets=(0,), validation_policy='full-spectrum'):
    from .background_search import search
    from .native_recovery import extract_native
    from .recipes import validate_recipe
    from .revisions import FailedExposure
    from .run_record import snapshot_sources
    from .qa import read_flux
    from .progress import progress
    degrees, offsets = trial_options(degrees, offsets)
    if validation_policy not in {'three-line', 'two-anchor', 'full-spectrum'}:
        raise ValueError('Unknown wavelength validation policy')
    parent, output = dated_output(parent, output)
    e = FailedExposure(parent, raw)
    recipe = validate_recipe(recipe, e.window, e.hashes)
    if recipe['source_mode'] != 'manual' or len(recipe['objects']) != 1 or recipe['sky']['mode'] != 'polynomial':
        raise ValueError('Recovery requires one explicit source and polynomial background bands')
    if not e.context.calibration or e.context.processed is None:
        raise ValueError('Native raw calibration and verified variance planes are required')
    output.mkdir(parents=True, exist_ok=False)
    record = dict(schema='efospec-recovery-trials/1', status='running', night=e.manifest['night'],
                  parent_run=str(parent), parent_sha256=sha256(parent/'run.json'), raw=e.frame['path'],
                  raw_sha256=e.frame['sha256'], input_sha256=e.hashes, validation_policy=validation_policy,
                  source_sha256=snapshot_sources(output), trials=[], recommended_trial=None,
                  science_validated=False, limitations=['Recommendation is conditional on the explicit source and bands.',
                    'Does not identify the transient, deblend host light, or validate absolute flux.',
                    'Background-model covariance is not included in extraction errors.'])
    from .night_records import selected_night, worker_layout
    layout = worker_layout(parent)
    if layout:
        record['generation'] = selected_night(layout)['generation']
    _write(output/'input-recipe.json', recipe)
    _write(output/'recovery.json', record)
    try:
        obj = recipe['objects'][0]; row = int(obj['spec']-e.window.origin[0])
        traces = e.images['found_traces']+e.window.origin[1]
        trace = traces[np.argmin(abs(traces[:, row]-obj['spat']))].copy()
        trace += obj['spat']-trace[row]
        planes = e.context.processed
        _, _, comparison = search(e.context.data, np.where(planes['bad_pixels'], 0, planes['ivar']),
                                  e.context.waveair, trace, recipe, e.window.origin[1], offsets=offsets, degrees=degrees)
        _write(output/'background-comparison.json', comparison)
        record['holdout_comparison_sha256'] = sha256(output/'background-comparison.json')
        record['selection_policy'] = comparison['selection']
        candidates = [t for t in comparison['trials'] if t['status'] == 'fitted']
        spectra = {}
        for index, candidate in enumerate(candidates, 1):
            trial = dict(candidate, id=f'{index:03d}', eligible=False)
            folder = output/'trials'/trial['id']; trial['path'] = str(folder)
            revised = deepcopy(recipe)
            revised['sky'].update(include=candidate['bands'], degree=candidate['degree'])
            progress(f"Recovery {raw}: trial {trial['id']}, degree {trial['degree']}, offset {trial['offset']}")
            try:
                manifest = extract_native(parent, raw, revised, folder, validation_policy=validation_policy)
                trial['execution_status'] = manifest['execution_status']
                trial['eligible'] = bool(_eligible(manifest))
                if manifest.get('results'):
                    result = manifest['results'][0]
                    trial['valid_flux_fraction'] = result['valid_flux_fraction']
                    trial['wavelength_status'] = result['sky_flexure']
                    wave, bands, _ = read_flux(Path(result['product']))
                    valid = np.isfinite(bands[0]) & np.isfinite(bands[3]) & (bands[3] > 0)
                    spectra[trial['id']] = (wave, bands[0], valid)
            except Exception as exc:
                trial.update(execution_status='failed', eligible=False, error=f'{type(exc).__name__}: {exc}')
            if folder.exists():
                trial['sha256'] = {str(p):sha256(p) for p in sorted(folder.rglob('*')) if p.is_file()}
            record['trials'].append(trial)
            _write(output/'recovery.json', record)
        chosen = recommend(record['trials']); record['recommended_trial'] = chosen
        if chosen:
            for trial in record['trials']:
                if trial['id'] in spectra:
                    trial['flux_comparison_to_recommendation'] = compare_flux(*spectra[chosen], *spectra[trial['id']])
        if FailedExposure(parent, raw).hashes != e.hashes:
            raise ValueError('Recovery inputs changed during trials')
        record['status'] = 'review_required' if chosen else 'no_eligible_trial'
    except BaseException as exc:
        record.update(status='failed', error=f'{type(exc).__name__}: {exc}', recommended_trial=None)
        raise
    finally:
        _write(output/'recovery.json', record)
    return record


def select_trial(suite, trial_id):
    from .night_records import selected_night, worker_layout
    from .night_publish import night_writer, atomic, encode, PENDING
    from .night_workflow import finish
    from .rerun_plan import plan_rerun
    request = _read(Path(suite)/'recovery.json')
    layout = worker_layout(Path(suite))
    if not layout:
        return _select_trial(suite,trial_id)
    with night_writer(layout) as work:
        current = selected_night(layout)
        if current['generation'] != request.get('generation'):
            raise ValueError('Trial generation changed')
        key = Path(request['raw']).name
        plan = plan_rerun(current,step='extraction',exposure=key)
        if set(plan['affected']) != {key} or plan['blocked']:
            raise ValueError('Review shared dependencies before adoption')
        parent = Path(request['parent_run'])
        if parent.parent.name != current['revision']:
            raise ValueError('Trial parent changed')
        result = _select_trial(suite,trial_id)
        atomic(layout.date_root/PENDING,encode(dict(night=current['night'],stage='adoption',plan=plan)))
        from .night_records import collect
        selection = collect(parent.parent,current['generation'],reselect=True)
        state = _read(parent.parent/'night.json')
        update = finish(layout,work,state,action='adopt',selection=selection,affected=[key])
        return dict(result,daily_log=update['daily_log'],next_step='Inspect the new nightly log.')


def _select_trial(suite, trial_id):
    """Explicitly publish one verified trial to the manual selection pointer."""
    import fcntl
    from .manual_recovery_report import selected_manual_recoveries
    from .native_sky import wavelength_accepted
    suite = Path(suite).resolve(); record = _read(suite/'recovery.json')
    if record.get('schema') != 'efospec-recovery-trials/1':
        raise ValueError('Unsupported recovery suite')
    if record.get('status') != 'review_required':
        raise ValueError('Recovery suite did not complete with an eligible recommendation')
    parent, _ = dated_output(record['parent_run'], suite)
    if sha256(parent/'run.json') != record['parent_sha256'] or sha256(Path(record['raw'])) != record['raw_sha256']:
        raise ValueError('Recovery parent or raw input changed')
    if 'input_sha256' in record:
        from .revisions import FailedExposure
        if FailedExposure(parent, Path(record['raw']).name).hashes != record['input_sha256']:
            raise ValueError('Recovery calibration or detector inputs changed')
    matches = [t for t in record['trials'] if t['id'] == trial_id]
    if len(matches) != 1 or not matches[0].get('eligible'):
        raise ValueError('Select one eligible trial explicitly')
    trial = matches[0]; folder = Path(trial['path']).resolve()
    if not folder.is_relative_to(suite/'trials'):
        raise ValueError('Trial is outside the recovery suite')
    hashes = trial['sha256']
    for name, checksum in hashes.items():
        p = Path(name).resolve()
        if not p.is_relative_to(folder) or sha256(p) != checksum:
            raise ValueError('Recovery trial product changed')
    manifest = _read(folder/'run.json')
    if (manifest.get('status') == 'PROVISIONAL' or manifest.get('wavelength_validated') is False
            or any(r.get('status') == 'PROVISIONAL' or not wavelength_accepted(r['sky_flexure']) for r in manifest.get('results', []))):
        raise ValueError('Cannot select a provisional or wavelength-unvalidated trial')
    if (manifest.get('execution_status') != 'complete' or manifest.get('errors')
            or manifest.get('parent_sha256') != record['parent_sha256'] or len(manifest.get('results', [])) != 1):
        raise ValueError('Trial is incomplete or belongs to a different parent')
    if not _eligible(manifest):
        raise ValueError('Trial has no eligible supported flux result')
    result = manifest['results'][0]
    if result['raw'] != record['raw'] or result['raw_sha256'] != record['raw_sha256']:
        raise ValueError('Trial raw identity differs')
    required = [folder/'run.json', Path(result['product']), Path(result['native_spec1d'])]
    if any(str(p) not in hashes for p in required):
        raise ValueError('Required trial files are not hash-bound')
    # Plot generation is a separate, documented step. Bind its new files too,
    # after checking that every original trial file remains unchanged.
    current_files = [p for p in sorted(folder.rglob('*')) if p.is_file()]
    if any(not p.resolve().is_relative_to(folder) for p in current_files):
        raise ValueError('Trial contains a file link outside its revision')
    hashes = {str(p):sha256(p) for p in current_files}
    qc = parent.parent/'QC'; pointer = qc/'manual-recovery-selection.json'
    # Cooperating recovery writers serialize pointer updates; external changes
    # are checked again immediately before atomic replacement.
    with (qc/'.manual-recovery-selection.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        old = pointer.read_bytes() if pointer.exists() else None
        previous = selected_manual_recoveries(parent)
        selection = json.loads(old) if old else dict(parent_sha256=record['parent_sha256'], runs=[])
        keep = []
        for item, (_, run) in zip(selection['runs'], previous):
            raws = {r['raw'] for r in run.get('results', [])+run.get('review_counts', [])}
            if record['raw'] in raws:
                if len(raws) != 1:
                    raise ValueError('Existing selection groups other exposures with this target; preserve them explicitly before replacing')
            else:
                keep.append(item)
        selection['runs'] = keep+[dict(path=str(folder), sha256=hashes)]
        stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ')+'-'+uuid.uuid4().hex[:6]
        backup = qc/f'manual-recovery-selection-before-{stamp}.json'
        if old is not None:
            with backup.open('xb') as handle: handle.write(old)
        temporary = qc/f'.manual-recovery-selection-{stamp}.json'
        try:
            _write(temporary, selection)
            if (pointer.read_bytes() if pointer.exists() else None) != old:
                raise ValueError('Selection changed concurrently; retry after reviewing the current selection')
            os.replace(temporary, pointer)
        finally:
            temporary.unlink(missing_ok=True)
        selected_manual_recoveries(parent)
    return dict(status='selected_for_report', trial=trial_id, path=str(folder),
                selection=str(pointer), previous_selection=str(backup) if old is not None else None,
                science_validated=False, next_step='Regenerate plots if needed, then rebuild this observing night report.')


def add_arguments(commands):
    trials = commands.add_parser('compare-background-extractions', aliases=['recover-exposure'],
        help='Compare linear/quadratic background extractions for one failed exposure')
    trials.set_defaults(command='recover-exposure')
    trials.add_argument('path'); trials.add_argument('--raw', required=True)
    trials.add_argument('--recipe', required=True); trials.add_argument('--output', required=True)
    trials.add_argument('--degrees', type=int, nargs='+', default=[1, 2])
    trials.add_argument('--offsets', type=float, nargs='+', default=[0])
    trials.add_argument('--sky-validation', choices=['three-line', 'two-anchor', 'full-spectrum'], default='full-spectrum')
    selection = commands.add_parser('use-extraction-in-report', aliases=['select-recovery'],
        help='Use one checked background-extraction trial in the nightly report')
    selection.set_defaults(command='select-recovery')
    selection.add_argument('suite'); selection.add_argument('--trial', required=True)


def execute(args):
    if args.command == 'select-recovery':
        result = select_trial(args.suite, args.trial)
    else:
        result = run_trials(args.path, args.raw, _read(args.recipe), args.output,
                            degrees=args.degrees, offsets=args.offsets, validation_policy=args.sky_validation)
    print(json.dumps(result, indent=2, allow_nan=False))
    return int(result.get('status') in {'failed', 'no_eligible_trial'})
