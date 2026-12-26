"""Restrict a new engine revision to the reviewed dependency set."""
from copy import deepcopy
from graphlib import TopologicalSorter
from pathlib import Path

from .inventory import sha256
from .night_records import read
from .rerun_plan import plan_rerun


def merge_attempt(current, attempt):
    view = deepcopy(current)
    affected = {attempt['job']}
    view['outcomes'][attempt['job']] = attempt
    if attempt['status'] in ('failed', 'blocked'):
        for job in TopologicalSorter(view['dependencies']).static_order():
            if affected.intersection(view['dependencies'].get(job, ())):
                view['outcomes'][job] = dict(status='blocked', parent=attempt['job'])
                affected.add(job)
        view['deliverable'] = [key for key in view['deliverable'] if key not in affected]
    return view


def _first_response(current, frame):
    """A failed extraction has no previous flux association to replay."""
    from .daily_reduction import matches, select_response
    from .incremental import _check, _standard_hashes
    if frame['role'] != 'science':
        return None
    standards = []
    for job in current['dependencies']:
        if not job.startswith('response/'):
            continue
        key = job.split('/', 1)[1]
        extraction = 'extraction/'+key
        if current['outcomes'].get(extraction, {}).get('status') != 'results':
            continue
        source = current['artifacts'][extraction]
        if source['setup'] != frame['setup']:
            continue
        manifest = Path(source['source'])/'run.json'
        _check({str(manifest): source['run_sha256']})
        raw = current['raw'][key]
        for standard in read(manifest).get('standards', []):
            candidate = standard['frame']
            if candidate['path'] == raw['path'] and matches(frame, candidate):
                if candidate['sha256'] != raw['sha256']:
                    raise ValueError('Selected standard raw changed')
                standards.append(standard)
    if not standards:
        return None
    chosen = select_response(frame, standards)
    _check(_standard_hashes(chosen))
    return chosen


def _bound_response(current, run, response):
    """Resolve the exact standard and response version recorded by this attempt."""
    from .incremental import _check, _standard_hashes
    raw = response['standard_raw']
    candidates = [s for s in run.get('standards', []) if s['frame']['path'] == raw]
    if not candidates:
        source = current['artifacts'].get('extraction/'+Path(raw).name)
        if not source:
            raise ValueError('Selected standard unavailable')
        manifest = Path(source['source'])/'run.json'
        _check({str(manifest): source['run_sha256']})
        candidates = [s for s in read(manifest).get('standards', []) if s['frame']['path'] == raw]
    if len(candidates) != 1:
        raise ValueError('Missing or ambiguous selected standard')
    original = candidates[0]
    saved = original['fit']['response']
    if any(saved[k] != response[k] for k in ('path', 'sha256', 'standard_raw', 'standard_sha256')):
        raise ValueError('Selected response changed')
    _check(_standard_hashes(original))
    return original


def selection(plan, current):
    """Replay the original response, or select a verified first match after failure."""
    from .incremental import _check
    rows, responses, reapply = {}, {}, {}
    for job in plan['jobs']:
        if job.startswith('arc/'):
            arc = current['arcs'][job]
            _check({arc['path']:arc['sha256']})
    for key in plan['affected']:
        if key not in current['raw']:
            continue
        entry = current['artifacts']['extraction/'+key]
        folder = Path(entry['source'])
        _check({str(folder/'run.json'):entry['run_sha256']})
        run = read(folder/'run.json')
        raw = current['raw'][key]['path']
        _check({raw: current['raw'][key]['sha256']})
        rows[raw] = entry
        result = next((r for r in run.get('results', []) if r['raw']==raw), None)
        if result is None:
            if current['outcomes']['extraction/'+key]['status'] in ('errors', 'failed', 'review_counts'):
                from .inventory import inspect_file
                frame = inspect_file(Path(raw))
                counts = next((r for r in run.get('review_counts', []) if r['raw'] == raw), {})
                response = counts.get('selected_response')
                if frame['role'] != 'science':
                    continue
                if response:
                    from .daily_reduction import select_response
                    original = _bound_response(current, run, response)
                    responses[raw] = select_response(frame, [original])
                else:
                    chosen = _first_response(current, frame)
                    if chosen is not None:
                        responses[raw] = chosen
            continue
        response = result.get('sensitivity', {})
        standard = response.get('standard_raw')
        if standard:
            responses[raw] = _bound_response(current, run, response)
        if 'flux/'+key in plan['jobs'] and 'extraction/'+key not in plan['jobs']:
            if not standard:
                raise ValueError('No verified same-night response')
            for name in ('images', 'native_spec1d', 'native_spec2d'):
                p = Path(result[name])
                if sha256(p) != entry['files']['QC/pypeit/'+p.name]:
                    raise ValueError('Changed native extraction')
            reapply[raw] = result
    return dict(raws=sorted(rows), responses=responses, reapply=reapply,
                refit=plan['calibration'] if plan['step']=='flux' else None)


def execute_plan(plan, current, work, *, on_revision=None):
    from .nightly import run_epoch
    from .nightly_host import run_host_review
    expected = plan_rerun(current, step=plan['step'], exposure=plan['exposure'],
                          calibration=plan['calibration'])
    if expected != plan:
        raise ValueError('Rerun plan changed')
    if plan['blocked']:
        raise ValueError('Missing dependency. Review the selected inputs.')
    night = current['night']
    engine = work/'runs'/night/'efospec'
    revision = engine/'nightly'/current['revision']
    failures = dict(current.get('optional_failures',{}))
    if plan['step'] in ('host', 'acquisition'):
        review = run_host_review(revision, requested=plan)
        job = plan['step']+'/'+plan['exposure']
        failures.pop(job,None)
        if review and review['status'] != 'complete':
            failures[job] = ' · '.join(review.get('errors',[])) or 'Optional review incomplete'
    elif plan['step'] != 'report':
        options = selection(plan, current)
        if not options['raws']:
            raise ValueError('No selectable spectra')
        options['jobs'] = plan['jobs']
        options['cached_ned'] = current.get('cached_ned', {})
        state = run_epoch(night, project_root=work, skip_lightcurves=True,
                          flat_selection=options, worker=True, on_revision=on_revision)
        revision = Path(state['output_dir'])
    return collect_rerun(revision, plan, current, failures)


def collect_rerun(revision, plan, current, failures):
    """Apply the same review and dependency gates after an interrupted rerun."""
    from .night_records import collect
    view, files = collect(revision, revision.name, saved=current) if plan['step']=='report' else collect(revision, revision.name)
    view['review'] = plan['review']
    view['optional_failures'] = failures
    for job,reason in failures.items():
        view['warnings'].append(job+' · '+reason)
        view['outcomes'][job] = dict(status='failed', reason=reason)
        view['dependencies'][job] = current['dependencies'].get(job,[])
        for name in view['artifacts'].pop(job,{}).get('files',{}):
            view['files'].pop(name)
            view['sources'].pop(name)
            files.pop(name)
    for job, outcome in list(view['outcomes'].items()):
        if outcome['status'] in ('errors','skipped'):
            view = merge_attempt(view, dict(job=job, status='failed', reason=outcome['reason']))
    return view, files


def response_for_replay(raw, scope, fitted):
    source = scope['responses'][raw]
    standard = source['frame']['path']
    if standard != raw and standard in scope['raws']:
        matches = [s for s in fitted if s['frame']['path']==standard]
        if len(matches) != 1:
            raise ValueError('Selected standard did not produce a replacement response')
        return matches[0]
    return source


def recalibrate(frame, scope, fitted, directory, output):
    """Reuse the actual OPT/BOX counts, masks, trace and sky in the normal exporter."""
    import numpy as np
    from astropy.io import fits
    from pypeit.specobjs import SpecObjs
    from .daily_reduction import select_response
    from .filtered_reduction import fit_standard_response
    from .products import PreparedExposure, export_spectrum
    from .spectral_coverage import shifted_arc_limits

    raw = frame['path']
    old = scope['reapply'][raw]
    source = response_for_replay(raw,scope,fitted)
    standard_raw = source['frame']['path']
    if old['raw_sha256'] != frame['sha256'] or sha256(Path(raw)) != old['raw_sha256']:
        raise ValueError('Saved spectrum belongs to another raw exposure')
    spectra = SpecObjs.from_fitsfile(old['native_spec1d'])
    shift = fits.getheader(old['product'])['WAVSHIFT']
    cal = deepcopy(old['calibration'])
    original = deepcopy(source) if standard_raw == raw else None
    if scope.get('refit') == Path(standard_raw).name:
        if original:
            limits = shifted_arc_limits(old['arc'], shift) if cal.get('coverage_policy') else None
            original['fit'] = fit_standard_response(frame, spectra, directory, wavelength_limits=limits)
            source = original
    chosen = select_response(frame, [source])
    response = dict(old['sensitivity'], **chosen['fit']['response'])
    cal.update(sensitivity=response, extinction=response['extinction'])
    if standard_raw != raw and standard_raw in scope['raws']:
        cal['groups'] = list(dict.fromkeys([source['counts']['calibration_directory'],cal['groups'][-1]]))
        cal['raw_inputs'].update(source['calibration']['raw_inputs'])
        response['standard_wavelength_status'] = source['counts']['sky_flexure']
    with np.load(old['images']) as images:
        context = PreparedExposure(frame, output, spectra[0].DETECTOR, images['data'], images['waveair'],
            int(images['spatial_origin']), int(images['raw_y_origin']), old['target']['hint_trimmed_pixel'],
            old['target'], old['arc'], Path(response['path']), shift, old['sky_flexure'], cal)
    engine = dict(saved_extraction=old, objects={'primary':spectra},
                  sky_policy=old['processing']['sky_policy'],
                  trace_geometry=old['processing'].get('trace_geometry') or {})
    if 'background_fit' in old['processing']:
        engine['background_fit'] = old['processing']['background_fit']
    result = export_spectrum(context, engine, 'primary', output, Path(old['product']).name[:-7],
                             primary_extraction=old['primary_extraction'])
    if result['valid_flux_fraction'] <= 0:
        raise ValueError('No valid calibrated pixels')
    return result, original
