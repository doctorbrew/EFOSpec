"""One night's raw-calibrated spectra with contemporary, setup-matched responses."""
from .progress import diagnostic_tee
from datetime import date
from pathlib import Path
import sys
import json
import traceback

import numpy as np

from .inventory import sha256
from .night_selection import associated_standard_exclusions, reduction_inventory
from .native_calibration import calibration_key, save_json
from .native_calibrations import validate_associations
from .native_readiness import assess_native_readiness
from .native_reduction import prepare
from .native_sky import red_flux_eligible
from .filtered_reduction import export_counts, fit_standard_response
from .products import PreparedExposure, export_spectrum
from .setup_support import nightly_route
from .wavelength_review import attach_review

SETUP_KEYS = ('grism', 'filter', 'slit', 'binx', 'biny', 'readout')


def matches(frame, standard):
    return (frame['night'] == standard['night'] and
            all(frame['setup'][k] == standard['setup'][k] for k in SETUP_KEYS))


def select_response(frame, standards, *, allow_pending_red=False):
    """Nearest successful same-night response; ties and stale files fail closed."""
    candidates = [s for s in standards if matches(frame, s['frame'])
                  and s['fit']['status'] == 'response_built_unvalidated']
    if frame['setup']['grism'] == 'Gr16' and not allow_pending_red:
        candidates = [s for s in candidates if red_flux_eligible(s.get('counts', {}).get('sky_flexure', {}))]
    candidates.sort(key=lambda s: abs(s['frame']['metadata']['MJD-OBS']-frame['metadata']['MJD-OBS']))
    if not candidates:
        raise ValueError('no successful same-night response with identical grism/filter/slit/binning/readout')
    distance = lambda s: abs(s['frame']['metadata']['MJD-OBS']-frame['metadata']['MJD-OBS'])
    if len(candidates)>1 and np.isclose(distance(candidates[0]), distance(candidates[1]), rtol=0., atol=1e-9):
        raise ValueError('tied same-night responses require an explicit association decision')
    selected = candidates[0]
    response = selected['fit']['response']
    for path, digest in [(response['path'], response['sha256']),
                         (response['standard_raw'], response['standard_sha256']),
                         (response['extinction']['path'], response['extinction']['sha256'])]:
        if sha256(Path(path)) != digest:
            raise ValueError('selected contemporary response or input changed')
    return selected


def supported(frame):
    return nightly_route(frame['setup'])[0] is not None


def reduce_daily(input_dir, output, *, night, targets=None, reviewed_sources=None, calibration_groups=(),
                 incremental_plan=None, wavelength_coverage=None, gr11_coverage=None):
    """Standards first, then science; no archived sensitivity or geometry fallback."""
    from .spectral_coverage import coverage_settings, saved_coverage_policy, shifted_arc_limits
    coverage = coverage_settings(wavelength_coverage, gr11_coverage)
    compact = date.fromisoformat(night).strftime('%Y%m%d')
    if date.fromisoformat(night).isoformat() != night:
        raise ValueError('observing date must be YYYY-MM-DD')
    inv = reduction_inventory(input_dir)
    readiness = assess_native_readiness(inv)
    if inv['errors'] or inv['identity_conflicts'] or readiness['invalid_inputs']:
        raise ValueError('resolve invalid raw inventory before daily reduction')
    excluded = associated_standard_exclusions(inv, input_dir, night)
    frames = [f for f in inv['frames'] if f['role'] in {'science','standard_candidate'}
              and 'duplicate_of' not in f and f['path'] not in excluded]
    requested = [f for f in frames if not targets or f['metadata']['OBJECT'] in targets]
    if not requested or (targets and set(targets)-{f['metadata']['OBJECT'] for f in requested}):
        raise ValueError('no matching requested exposures')
    # Target filters must never suppress standards needed to calibrate the targets.
    standards = [f for f in frames if f['role']=='standard_candidate' and
                 any(matches(t, f) for t in requested if supported(t))]
    selected = {f['path']: f for f in requested+standards}
    if any(f['night'] != compact or f['issues'] for f in selected.values()):
        raise ValueError('selected exposures must have valid metadata and belong to the requested night')
    from .reviewed_sources import load_reviewed_sources
    reviews = load_reviewed_sources(reviewed_sources, requested)
    from .incremental import load_plan
    plan = load_plan(incremental_plan, inv['frames'], night=night)
    scope = (plan or {}).get('scope') or {}
    if scope:
        selected = {k:v for k,v in selected.items() if k in scope['raws']}
    if plan is not None and set(plan['input_sha256']) != set(selected):
        raise ValueError('incremental plan does not match daily exposure selection')
    reused = {r['raw']: r for r in plan['reuse']} if plan else {}
    for raw, entry in reused.items():
        setup = selected[raw]['setup']
        previous = json.loads((Path(entry['source_run'])/'run.json').read_text())
        if saved_coverage_policy(setup, previous) != saved_coverage_policy(setup, coverage):
            raise ValueError('incremental plan uses an incompatible wavelength coverage policy')
    associations = {e['path']:e for e in readiness['exposures']}
    output = Path(output).resolve(); output.mkdir(parents=True, exist_ok=False)
    for sub in ('products','native','qa','errors'):
        (output/sub).mkdir()
    from .run_record import snapshot_sources
    import pypeit
    run = dict(schema_version=1, night=night, status='EXPERIMENTAL', execution_status='running',
        method='native_raw_calibration_daily_standards', flux_calibration='same-night',
        **coverage,
        input_dir=str(Path(input_dir).resolve()), output_dir=str(output), targets=targets,
        excluded_associated_standards=excluded,
        python=sys.executable, pypeit_version=pypeit.__version__, source_sha256=snapshot_sources(output),
        results=[], errors=[], skipped=[], standards=[], held_out=[], held_out_errors=[],
        counts=[], exposure_states=[], review_counts=[], review_counts_errors=[], automatic_recoveries=[],
        independent_flux_validation=False,
        limitations=['Same-night responses are experimental; absolute flux accuracy is unvalidated.',
            'Optical science and standards use full-spectrum sky validation over native coverage, with three regional checks and isolated-line warnings. Explicit reviewed policies take precedence.',
            'Failed standard sky checks retain arc-only wavelengths with measured reasons. No science shift is transferred.',
            'Source position is an acquisition hypothesis, not a confirmed astrophysical identity.',
            'No slit-loss, telluric or second-order correction; response uncertainty and resampling covariance are omitted.',
            'Gr11/Gr13 Free/GG495 use exact-setup responses; Gr16/OG530 provisional flux requires two-sided withheld sky checks on both target and standard.'])
    save_json(output/'inputs.json', inv); save_json(output/'setup-checks.json', readiness)
    save_json(output/'run.json', run)
    cache = {}; fitted = []; objects = {}
    run['reused_exposures'] = [dict(raw=r['raw'], source_run=r['source_run'], product=r['product'])
                               for r in reused.values()]
    for raw, entry in reused.items():
        if selected[raw]['role'] == 'standard_candidate':
            if entry['standard'] is None:
                raise ValueError('reused standard lacks its verified response')
            fitted.append(entry['standard'])
    run['reused_standard_responses'] = [dict(raw=s['frame']['path'], response=s['fit']['response'])
                                        for s in fitted]
    for group in calibration_groups:
        group=Path(group).resolve()
        record=json.loads((group/'calibration.json').read_text())
        if record.get('status')!='experimental_complete' or record.get('mode')!='native_raw_only':
            raise ValueError('reused calibrations must be completed native raw groups')
        key=calibration_key(dict(setup=record['setup'],raw_calibrations=record['associations']))
        if key in cache:raise ValueError('duplicate cached native calibration group')
        cache[key]=group
    required_keys={calibration_key(associations[f['path']]) for f in selected.values() if supported(f)}
    if set(cache)-required_keys:
        raise ValueError('cached native group does not match a selected daily exposure')

    def failure(frame, stage, exc, directory):
        log = directory/'error.log'; log.write_text(traceback.format_exc())
        run['errors'].append(dict(path=frame['path'], object=frame['metadata']['OBJECT'],
            setup=frame['setup'], stage=stage, error=str(exc), traceback=str(log),
            code=getattr(exc, 'code', 'daily_calibration_failed'),
            diagnostics=getattr(exc, 'diagnostics', {}),
            action='Inspect the exposure log and same-night standards; no archive fallback was applied.'))

    def extract(frame, directory, *, arc_only_review=False):
        association = associations[frame['path']]
        validate_associations(frame, association['raw_calibrations'])
        key = calibration_key(association)
        from .nightly_review import validation_policy
        selection=reviews.get(Path(frame['path']).name)
        from .automatic_recovery import prepare_with_retry
        prepared = prepare_with_retry(prepare, frame, association['raw_calibrations'], directory, 548.,
                           output=output, night=night,
                           cached=cache.get(key),
                           arc_supported_only=saved_coverage_policy(frame['setup'], coverage).wavelength=='arc-bracket',
                           red_counts_only=nightly_route(frame['setup'])[0]=='red',
                           arc_only_review=arc_only_review,
                           adaptive_window=True,
                           reviewed_source=selection,validation_policy=validation_policy(selection))
        cache[key] = prepared['bundle']['directory']
        recovery = prepared['engine'].get('background_fit', {}).get('automatic_recovery')
        if recovery:
            run['automatic_recoveries'].append(dict(raw=frame['path'], object=frame['metadata']['OBJECT'], **recovery))
        return prepared

    def deliver(frame, prepared, chosen, directory):
        response = dict(chosen['fit']['response'],
            selection='nearest successful same-night response; exact grism/filter/slit/binning/readout',
            setup=chosen['frame']['setup'], night=night,
            standard_wavelength_status=chosen['counts']['sky_flexure'],
            independent_flux_validation=False)
        bundle = prepared['bundle']
        std_bundle = chosen['calibration']
        calibration = dict(mode='native_raw_only', sensitivity=response, extinction=response['extinction'],
            raw_inputs={**std_bundle['raw_inputs'], **bundle['record']['raw_inputs']},
            groups=list(dict.fromkeys([chosen['counts']['calibration_directory'],str(bundle['directory'])])))
        policy = saved_coverage_policy(frame['setup'], coverage)
        if policy.wavelength == 'detector-review':
            calibration['coverage_policy'] = policy.record()
        selection=prepared['engine'].get('source_selection',{})
        identity={'association':('operator_selected' if selection.get('identity_confirmed') else
                                 'UNVERIFIED_nominal_acquisition_position'),**selection}
        context = PreparedExposure(frame, output, prepared['detector'], prepared['data'],
            prepared['waveair'], prepared['xlo']-99, prepared['ylo'], 548.-99,
            identity, prepared['arc'],
            Path(response['path']), prepared['shift'], prepared['sky'], calibration, prepared['processed'])
        from astropy.io import fits
        from .naming import science_stem, product_name
        h, setup = frame['metadata'], frame['setup']
        registry = {p.name:fits.getheader(p).get('DATE-OBS') for p in (output/'products').glob('*_f.fits')}
        stem = science_stem(h['OBJECT'],h['DATE-OBS'],setup['grism'],setup['filter'],setup['slit'])
        basename = product_name(stem,h['DATE-OBS'],registry,'_f')[:-7]
        row = export_spectrum(context, prepared['engine'], 'primary', output, basename)
        if row['valid_flux_fraction'] <= 0:
            raise ValueError('response and extraction have no supported flux bins')
        attach_review(row, directory)
        run['results'].append(row)

    review_root = output/'wavelength-review'
    from .progress import workflow_event
    exposure_index = 0
    retained_raws = {row['raw'] for row in run.get('reused_exposures', [])}
    exposure_total = sum(frame['path'] not in retained_raws for frame in selected.values())
    for frame in sorted(selected.values(), key=lambda f:(f['role']!='standard_candidate',f['metadata']['MJD-OBS'])):
        if frame['path'] in reused:
            continue
        from .progress import progress
        exposure_index += 1
        workflow_event('exposure_start', index=exposure_index, total=exposure_total,
                       object=frame['metadata']['OBJECT'], raw=frame['path'])
        progress(f"Exposure {frame['metadata']['OBJECT']}: {frame['path']}")
        route, issue = nightly_route(frame['setup'])
        state = dict(raw=frame['path'], object=frame['metadata']['OBJECT'], setup=frame['setup'],
                     route=route, stage='native_calibration', status='pending', pending_checks=[])
        run['exposure_states'].append(state)
        if not supported(frame):
            run['skipped'].append(dict(path=frame['path'], object=frame['metadata']['OBJECT'],
                setup=frame['setup'], code='native_calibration_not_implemented',
                stage='native_calibration', reason=issue))
            state.update(status='not_implemented', pending_checks=[issue])
            save_json(output/'run.json', run)
            workflow_event('exposure_end', status=state['status'], pending=state['pending_checks'])
            continue
        directory = review_root/'exposures'/Path(frame['path']).stem; directory.mkdir(parents=True)
        stage = 'native_extraction'
        counts = None
        with (directory/'execution.log').open('w') as stream, diagnostic_tee(stream):
            try:
                if frame['path'] in scope.get('reapply', {}):
                    from .rerun_steps import recalibrate
                    result, standard = recalibrate(frame, scope, fitted, directory, output)
                    if standard:
                        fitted.append(standard)
                        run['standards'].append(standard)
                    attach_review(result, directory)
                    run['results'].append(result)
                    state.update(stage='flux_export', status='flux_calibrated_experimental')
                    continue
                wavelength_error = None
                try:
                    prepared = extract(frame, directory)
                except Exception as exc:
                    if getattr(exc, 'code', None) != 'wavelength_validation_failed':
                        raise
                    failure(frame, 'wavelength_validation', exc, directory)
                    wavelength_error = str(exc)
                    # The failed check never becomes an accepted wavelength shift.
                    key = calibration_key(associations[frame['path']])
                    if (directory/'calibration/calibration.json').is_file():
                        cache[key] = directory/'calibration'
                    directory = directory/'arc-only-review'
                    directory.mkdir()
                    prepared = extract(frame, directory, arc_only_review=True)
                workflow_event('exposure_step', step='Trace, background and extraction',
                               detail='review counts only' if wavelength_error else None)
                stage = 'counts_export'
                policy = saved_coverage_policy(frame['setup'], coverage)
                coverage_options = ({'wavelength_coverage': policy.wavelength}
                                    if policy.wavelength == 'detector-review' else {})
                counts, spectra = export_counts(prepared, directory, **coverage_options)
                workflow_event('exposure_step', step='Counts export')
                prepared['engine']['objects']['primary'] = spectra
                counts.update(role=frame['role'], route=route, pending_checks=[],
                              flux_response={'status':'not_applied','independent_flux_validation':False})
                run['counts'].append(counts)
                state.update(stage='counts_extracted', status='counts_extracted', product=counts['product'])
                if wavelength_error:
                    counts.update(wavelength_validation_error=wavelength_error)
                    counts['pending_checks'].append('Exposure-specific wavelength/flexure validation: '+wavelength_error)
                    run['errors'][-1]['counts_review']=counts['product']
                if route == 'red' and not red_flux_eligible(prepared['sky']):
                    sky = prepared['sky']
                    reason = (sky.get('validation_error') or sky.get('red_holdout', {}).get('error')
                              or 'missing or inconsistent two-sided sky residuals at 9100–9750 Å')
                    counts['pending_checks'].append('Gr16 red wavelength check pending: '+reason)
                if frame['role']=='standard_candidate':
                    stage = 'response_fit'
                    response_options = ({'wavelength_limits': shifted_arc_limits(prepared['arc'], prepared['shift'])}
                                        if policy.wavelength == 'detector-review' else {})
                    fit = fit_standard_response(frame, spectra, directory, **response_options)
                    counts['flux_response'] = fit
                    entry = dict(frame=frame, counts=counts, fit=fit, calibration=prepared['bundle']['record'])
                    run['standards'].append(entry)
                    if fit['status'] != 'response_built_unvalidated':
                        raise ValueError(fit.get('error',fit['status']))
                    workflow_event('exposure_step', step='Standard response fit', detail='unvalidated')
                    fitted.append(entry); objects[frame['path']] = spectra[0]
                stage = 'response_selection'
                saved = scope.get('responses', {}).get(frame['path'])
                candidates = fitted
                if saved and saved['frame']['path'] != frame['path']:
                    from .rerun_steps import response_for_replay
                    candidates = [response_for_replay(frame['path'],scope,fitted)]
                chosen = select_response(frame, candidates, allow_pending_red=bool(counts['pending_checks']))
                workflow_event('exposure_step', step='Same-night response selection')
                counts['selected_response'] = chosen['fit']['response']
                if counts['pending_checks']:
                    continue
                stage = 'flux_export'
                deliver(frame, prepared, chosen, directory)
                state.update(stage='flux_export', status='flux_calibrated_experimental')
                workflow_event('exposure_step', step='Flux export', detail='experimental')
            except Exception as exc:
                failure(frame, stage, exc, directory)
                state.update(stage=stage, status='failed' if counts is None else 'counts_extracted')
                if counts is not None:
                    counts['pending_checks'].append(stage.replace('_',' ')+': '+str(exc))
                    run['errors'][-1]['counts_review']=counts['product']
                else:
                    state['pending_checks'].append(str(exc))
                    run['review_counts_errors'].append(dict(raw=frame['path'], object=frame['metadata']['OBJECT'],
                        stage=stage, error=str(exc), diagnostics=getattr(exc,'diagnostics',{})))
            finally:
                if counts is not None:
                    state['pending_checks']=list(counts['pending_checks'])
                    if counts['pending_checks']:
                        counts['delivery_status']='Counts extracted; flux calibration pending'
                        attach_review(counts, directory)
                        run['review_counts'].append(counts)
                    save_json(directory/'extraction.json', counts)
                save_json(output/'run.json', run)
                workflow_event('exposure_end', status=state['status'], pending=state['pending_checks'])
        save_json(output/'run.json', run)
        progress(f"Exposure {state['object']}: {state['status']}; {state.get('product','no product')}")

    # Distinct exposures only. These diagnostics do not certify the absolute scale.
    from .native_acceptance import standard_recovery
    from .standard_reference import standard_reference
    for train in fitted:
        for test in fitted:
            a,b = train['frame'],test['frame']
            if a['sha256']==b['sha256'] or not matches(a,b) or b['path'] not in objects:
                continue
            try:
                reference = standard_reference(b, output/'physical-references')
                qa,_ = standard_recovery(b, objects[b['path']], train['fit']['response']['path'], reference)
                run['held_out'].append(dict(qa, training_raw=a['path'], setup=b['setup']))
            except Exception as exc:
                run['held_out_errors'].append(dict(training_raw=a['path'], test_raw=b['path'], error=str(exc)))
    run['execution_status'] = ('partial' if run['results'] or run['counts'] else 'failed') if (run['errors'] or run['skipped'] or run['held_out_errors'] or run['review_counts']) else 'complete'
    if run['review_counts'] or run['review_counts_errors']:
        root=output/'wavelength-review'
        save_json(root/'inputs.json',inv)
        save_json(root/'setup-checks.json',readiness)
        save_json(root/'run.json',dict(night=night,method='native_nightly_counts_diagnostic',
            status='partial' if run['review_counts_errors'] else 'complete',
            results=run['review_counts'],errors=run['review_counts_errors'],
            scientific_status='EXPERIMENTAL',limitations=[
                'Counts are retained at the actual completed stage; each exposure lists the remaining calibration checks.',
                'No flux calibration; wavelength and flexure status are exposure-specific. Target identity may remain unverified.']))
        run['review_counts_run']=str(root)
    save_json(output/'run.json', run)
    return run
