"""Failure-only background retries with bounded geometry and retained provenance."""
from copy import deepcopy
import json
from pathlib import Path

import numpy as np

from .inventory import sha256
from .local_sky import BackgroundSupportError
from .native_calibration import save_json


def _failure(exc):
    return dict(code=getattr(exc, 'code', type(exc).__name__), error=str(exc),
                diagnostics=deepcopy(getattr(exc, 'diagnostics', {})))


def nearby_polynomial_background(data, ivar, tilts, trace, *, radius, fwhm,
                                 neighbours=(), allowed_mask=None, sigma_clip=4., **unused):
    """Retry nearest finite bands, comparing degree 1/2 on identical held-out pixels."""
    from .local_sky import closest_mask, fit_background, side_counts
    mask, bounds, geometry = closest_mask(data.shape, trace, radius=radius, fwhm=fwhm,
        neighbours=neighbours, width_pixels=30, minimum_width=15)
    ivar = np.where(np.isfinite(ivar) & (ivar > 0) & np.isfinite(data), ivar, 0.)
    if allowed_mask is not None:
        ivar = np.where(allowed_mask, ivar, 0.)
    holdout = mask & (np.arange(data.shape[1])[None, :] % 3 == 0) & (ivar > 0)
    supported = np.all(side_counts(holdout, trace, radius) >= 2, axis=0)
    if supported.mean() < .9:
        raise BackgroundSupportError('Nearby retry lacks two-sided holdout on 90% of rows')
    holdout &= supported[:, None]
    trials, fits = [], []
    for degree in (1, 2):
        trial = dict(degree=degree)
        try:
            fit = fit_background(data, np.where(holdout, 0., ivar), tilts, mask, trace,
                                 radius=radius, degree=degree, sigma_clip=sigma_clip)
            trial['status'] = 'fitted'; fits.append((trial, fit))
        except BackgroundSupportError as exc:
            trial.update(status='failed', failure=_failure(exc))
        trials.append(trial)
    if not fits:
        raise BackgroundSupportError('Both nearby polynomial trials failed', trials=trials)
    rows = supported & np.logical_and.reduce([fit['valid_rows'] for _, fit in fits])
    use = holdout & rows[:, None]
    if rows.mean() < .9 or use.sum() < 50:
        raise BackgroundSupportError('Nearby retry lacks common held-out support', trials=trials)
    for trial, fit in fits:
        trial['holdout_mean_square'] = float(np.mean(((data-fit['sky'])[use]**2)*ivar[use]))
    candidates = sorted((t for t, _ in fits if np.isfinite(t['holdout_mean_square'])),
                        key=lambda t:(t['holdout_mean_square'], t['degree']))
    for chosen in candidates:
        try:
            final = fit_background(data, ivar, tilts, mask, trace, radius=radius,
                                   degree=chosen['degree'], sigma_clip=sigma_clip)
        except BackgroundSupportError as exc:
            chosen['refit_failure'] = _failure(exc)
            continue
        return mask, final, dict(policy='automatic nearby two-sided polynomial retry',
            selected_spatial_degree=chosen['degree'], selected_width_spatial_pixels=geometry['maximum_actual_width_pixels'],
            geometry=geometry, trials=trials, holdout_samples=int(use.sum()),
            selection='minimum common withheld-pixel mean squared standardized residual; degree breaks ties',
            identity_inferred=False, limitations=['Conditional background estimate; not host deblending.',
                'Background covariance and absolute flux validation are not supplied by this retry.'])
    raise BackgroundSupportError('Nearby polynomial final fits failed', trials=trials)


def select_background(data, ivar, tilts, trace, *, output, **options):
    """Keep successful defaults untouched; retry only a background support rejection."""
    from .local_sky import select_bounded_background
    try:
        return select_bounded_background(data, ivar, tilts, trace, **options)
    except BackgroundSupportError as original:
        path = Path(output)/'background-retry.json'
        path.parent.mkdir(parents=True, exist_ok=True)
        record = dict(strategy='nearest_two_sided_linear_quadratic', status='running',
                      original_failure=_failure(original), science_validated=False)
        try:
            mask, fit, selection = nearby_polynomial_background(data, ivar, tilts, trace, **options)
            record.update(status='recovered', selection=selection)
            save_json(path, record)
            fit['summary']['automatic_recovery'] = dict(status='recovered', record=str(path), sha256=sha256(path))
            return mask, fit, selection
        except Exception as retry_error:
            record.update(status='failed', retry_failure=_failure(retry_error))
            save_json(path, record)
            original.diagnostics['automatic_recovery'] = record
            raise original from retry_error


def find_reviewed_recovery(frame, output, night):
    """Find one previously selected recipe for this exact raw in this night's tree.

    This is recovery geometry, not an accepted wavelength or flux product.
    Conflicting selections are not resolved by modification time or flux quality.
    """
    from .manual_recovery_report import selected_manual_recoveries
    from .native_sky import wavelength_accepted
    output = Path(output).resolve()
    root = next((p for p in (output, *output.parents) if p.name == 'efospec'
        and p.parent.name == night and p.parent.parent.name == 'runs'), None)
    if root is None:
        return None
    roots = {root}
    # A flat worker mirrors the project's data directory. Earlier operator
    # selections stay in the original dated history beside those raw inputs.
    worker = root.parents[2]
    if worker.name == f'engine-{night}' and worker.parent.name == 'development' and worker.parent.parent.name == 'runs':
        data = (worker/'data'/night).resolve()
        history = data.parent.parent/'runs'/night/'efospec'
        if (data.name == night and data.parent.name == 'data'
                and Path(frame['path']).resolve().parent == data
                and history.is_dir() and history.resolve() == history):
            roots.add(history)
    matches = {}
    for pointer in sorted(p for tree in roots for p in (tree/'nightly').glob('*/QC/manual-recovery-selection.json')):
        parent = pointer.parent.parent/'reduction'
        document = json.loads(pointer.read_text())
        # Avoid letting an unrelated historical selection block this raw.
        pertinent = []
        for entry in document.get('runs', []):
            folder = Path(entry['path']).resolve()
            if not folder.is_relative_to(pointer.parent):
                raise ValueError('Saved recovery selection leaves its dated revision')
            manifest = json.loads((folder/'run.json').read_text())
            results = manifest.get('results', [])
            if len(results) == 1 and results[0].get('raw') == frame['path']:
                pertinent.append((entry, folder, manifest, results[0]))
        if not pertinent:
            continue
        selected_manual_recoveries(parent)  # checks parent, all products and raw identities
        inputs = json.loads((parent/'inputs.json').read_text())['frames']
        previous = [f for f in inputs if f['path'] == frame['path']]
        if len(previous) != 1 or previous[0]['setup'] != frame['setup']:
            raise ValueError('Saved recovery setup differs from current exposure')
        for entry, folder, manifest, result in pertinent:
            if (manifest.get('status') == 'PROVISIONAL' or manifest.get('wavelength_validated') is False
                    or result.get('status') == 'PROVISIONAL' or not wavelength_accepted(result['sky_flexure'])
                    or result['raw_sha256'] != frame['sha256']):
                continue
            recipe_path = folder/'recipe.json'
            if not recipe_path.is_file():
                continue
            bound = {str(Path(p).resolve()): h for p, h in entry['sha256'].items()}
            digest = sha256(recipe_path)
            if bound.get(str(recipe_path)) != digest:
                raise ValueError('Saved recovery recipe is not hash-bound')
            recipe = json.loads(recipe_path.read_text())
            if (recipe.get('source_mode') != 'manual' or len(recipe.get('objects', [])) != 1
                    or recipe['sky'].get('mode') != 'pypeit_local'
                    or len(recipe['sky'].get('include', [])) != 2
                    or recipe['input_sha256']['raw'] != frame['sha256']):
                continue
            if recipe['input_sha256']['manifest'] != sha256(parent/'run.json'):
                raise ValueError('Saved recovery recipe belongs to a changed parent')
            key = json.dumps({k: recipe[k] for k in ('objects', 'sky', 'coordinates')}, sort_keys=True)
            matches[key] = dict(recipe_path=str(recipe_path), recipe_sha256=digest,
                raw_sha256=frame['sha256'], raw_name=Path(frame['path']).name,
                parent_run=str(parent), object=frame['metadata']['OBJECT'],
                selection_path=str(pointer), selection_sha256=sha256(pointer),
                identity=dict(method='operator_background', candidate=1,
                    evidence='Previously selected, hash-verified recovery geometry for this exact raw exposure'))
    if len(matches) > 1:
        raise ValueError('Conflicting reviewed recovery geometries; select one explicitly')
    return next(iter(matches.values()), None)


def prepare_with_retry(prepare, frame, associations, directory, position, *, night, output, **options):
    """Retry failed nightly source/background extraction with exact-raw reviewed geometry."""
    try:
        return prepare(frame, associations, directory, position, **options)
    except Exception as original:
        if (getattr(original, 'code', None) not in {'background_support_required', 'source_selection_required'}
                or options.get('reviewed_source') is not None):
            raise
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        path = directory/'automatic-recovery.json'
        record = dict(strategy='previously_reviewed_exact_raw_background', status='running',
                      original_failure=_failure(original), science_validated=False)
        try:
            review = find_reviewed_recovery(frame, output, night)
            if review is None:
                record.update(status='unavailable', reason='No unambiguous hash-verified reviewed recovery for this exposure')
                save_json(path, record)
                original.diagnostics['automatic_recovery'] = record
                raise original
            from .progress import progress
            progress(f"Automatic background retry: {frame.get('path', '')}; using reviewed exact-exposure geometry")
            revised = dict(options, reviewed_source=review, adaptive_window=False, spatial_half_width=200)
            # Keep the raw calibration already built by the default attempt.
            if revised.get('cached') is None:
                for candidate in sorted(directory.rglob('calibration/calibration.json')):
                    saved = json.loads(candidate.read_text())
                    if saved.get('status') == 'experimental_complete':
                        revised['cached'] = candidate.parent
                        break
            prepared = prepare(frame, associations, directory/'automatic-background-retry', position, **revised)
            engine = prepared['engine']
            source = engine['objects']['primary'][0]
            evidence = engine.get('trace_geometry', {}).get('candidate_evidence', {}).get(str(source.NAME), {})
            if not evidence.get('accepted'):
                raise ValueError('Reviewed retry lacks positive-source evidence on the fresh pixels')
            for name in ('recipe', 'selection'):
                if name+'_path' in review and sha256(Path(review[name+'_path'])) != review[name+'_sha256']:
                    raise ValueError('Reviewed recovery inputs changed during retry')
            record.update(status='recovered', review=review)
            save_json(path, record)
            engine['background_fit']['automatic_recovery'] = dict(status='recovered', record=str(path), sha256=sha256(path),
                warning='Automatic retry used previously reviewed background geometry; identity, host subtraction and absolute flux remain unvalidated.')
            return prepared
        except Exception as retry_error:
            if retry_error is original:
                raise
            record.update(status='failed', retry_failure=_failure(retry_error))
            save_json(path, record)
            original.diagnostics['automatic_recovery'] = record
            raise original from retry_error
