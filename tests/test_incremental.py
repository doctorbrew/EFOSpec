"""Late downloads add exposures without replacing verified earlier spectra."""
from copy import deepcopy
import json
from pathlib import Path

import pytest

from efospec.incremental import load_plan, plan_reduction
from efospec.inventory import sha256
from efospec.epoch_report import EpochPage, build_epoch_page
from efospec.retained_reductions import save_report_products
from test_retained_reductions import night, save


@pytest.fixture
def history(night):
    project, root, old, new, raw, product = night
    manifest = json.loads((old/'reduction/run.json').read_text())
    save_report_products(EpochPage(root), old, [(old/'reduction', manifest)])
    frames = json.loads((new/'observing-log.json').read_text())['frames']
    state = dict(night='2026-11-25', flux_calibration='archive', reduction_mode='missing')
    return night, frames, state


def test_new_exposure_of_same_target_and_new_calibration_do_not_rerun_success(history):
    (project, root, old, new, raw, product), frames, state = history
    before = {p: sha256(p) for p in (raw, product, product.with_suffix('.asci'))}
    added = deepcopy(frames[0]); fresh = raw.with_name('late.fits'); fresh.write_bytes(b'new raw')
    added.update(path=str(fresh), sha256=sha256(fresh))
    frames.append(added)
    calibration = deepcopy(added); calibration.update(role='bias', path='new calibration')
    frames.append(calibration)
    state['targets'] = ['Old target']
    plan = plan_reduction(state, new, frames)
    assert [r['raw'] for r in plan['process']] == [str(fresh)]
    assert [r['raw'] for r in plan['reuse']] == [str(raw)]
    assert all(sha256(p) == digest for p, digest in before.items())
    # Incremental --target must not hide another retained exposure of that target.
    save(new/'night.json', state)
    save(new/'observing-log.json', dict(frames=frames[:2]))
    report = build_epoch_page(state['night'], project)
    assert 'download="old.fits"' in Path(report['path']).read_text()


@pytest.mark.parametrize('change', ['fits', 'ascii', 'missing_ascii', 'raw', 'policy', 'review', 'all'])
def test_changed_or_explicitly_requested_products_are_reprocessed(history, change):
    (_, _, _, new, raw, product), frames, state = history
    if change == 'fits': product.write_bytes(b'changed')
    if change == 'ascii': product.with_suffix('.asci').write_text('changed')
    if change == 'missing_ascii': product.with_suffix('.asci').unlink()
    if change == 'raw':
        raw.write_bytes(b'changed'); frames[0]['sha256'] = sha256(raw)
    if change == 'policy': state['flux_calibration'] = 'same-night'
    if change == 'review': state['explicit_review_raws'] = [raw.name]
    if change == 'all': state['reduction_mode'] = 'all'
    plan = plan_reduction(state, new, frames)
    assert not plan['reuse']
    assert [r['raw'] for r in plan['process']] == [str(raw)]


@pytest.mark.parametrize('outcome', ['errors', 'review_counts', 'running'])
def test_newer_unsuccessful_attempt_blocks_older_success(history, outcome):
    (_, root, old, new, raw, product), frames, state = history
    row = dict(raw=str(raw), object='Old target', product=str(product))
    manifest = dict(results=[], errors=[], skipped=[], review_counts=[])
    if outcome == 'running':
        manifest.update(execution_status='running', exposure_states=[row])
    else:
        manifest[outcome] = [row]
    save(new/'reduction/run.json', manifest)
    later = root/'nightly/20261126T030000Z-later'
    plan = plan_reduction(state, later, frames)
    assert not plan['reuse'] and len(plan['process']) == 1


def test_no_work_and_worker_dependency_recheck(history):
    (_, _, old, new, raw, product), frames, state = history
    plan = plan_reduction(state, new, frames)
    assert not plan['process'] and len(plan['reuse']) == 1
    path = new/'incremental-plan.json'; save(path, plan)
    assert load_plan(path, frames, night=state['night']) == plan
    product.write_bytes(b'changed after planning')
    with pytest.raises(ValueError, match='dependency changed'):
        load_plan(path, frames, night=state['night'])


def test_provisional_flux_is_not_a_completed_reduction(history):
    (_, root, old, new, raw, product), frames, state = history
    manifest = json.loads((old/'reduction/run.json').read_text())
    manifest['status'] = 'PROVISIONAL'
    save(old/'reduction/run.json', manifest)
    save_report_products(EpochPage(root), old, [(old/'reduction', manifest)])
    plan = plan_reduction(state, new, frames)
    assert not plan['reuse'] and len(plan['process']) == 1


def test_standard_response_reuse_requires_unchanged_dependencies(history):
    (_, _, old, new, raw, product), frames, state = history
    frames[0].update(role='standard_candidate', night='20261125')
    # A same-night standard response with recorded raw/calibration and counts hashes.
    response = old/'response.fits'; response.write_bytes(b'response')
    extinction = old/'extinction.dat'; extinction.write_bytes(b'extinction')
    standard = dict(frame=frames[0], counts=dict(product_sha256={str(product):sha256(product)}),
                    calibration=dict(raw_inputs={str(raw):sha256(raw)}),
                    fit=dict(status='response_built_unvalidated', response=dict(
                        path=str(response), sha256=sha256(response), standard_raw=str(raw),
                        standard_sha256=sha256(raw), extinction=dict(path=str(extinction), sha256=sha256(extinction)))))
    manifest = json.loads((old/'reduction/run.json').read_text())
    manifest.update(flux_calibration='same-night', standards=[standard])
    save(old/'observing-log.json', dict(frames=frames))
    save(old/'reduction/run.json', manifest)
    save_report_products(EpochPage(old.parent.parent), old, [(old/'reduction', manifest)])
    state['flux_calibration'] = 'same-night'
    plan = plan_reduction(state, new, frames)
    assert len(plan['reuse']) == 1 and plan['reuse'][0]['standard'] == standard
    response.write_bytes(b'changed response')
    plan = plan_reduction(state, new, frames)
    assert not plan['reuse'] and len(plan['process']) == 1


def test_nightly_update_noop_and_explicit_rerun(tmp_path, monkeypatch):
    from efospec import nightly
    from test_pypeit_adapter import write_raw
    original_report = nightly._report
    directory = tmp_path/'data/2026-10-28'; directory.mkdir(parents=True)
    first = write_raw(directory, 'first.fits', **{'DATE-OBS':'2026-10-29T02:00:00', 'OBJECT':'SNsame'})
    attempted = []

    def invoke(args, output, log):
        assert args[0] == 'reduce-rapid'
        plan = json.loads(Path(args[args.index('--incremental-plan')+1]).read_text())
        run = output/'reduction'; (run/'products').mkdir(parents=True)
        results = []
        for r in plan['process']:
            attempted.append(r['raw'])
            product = run/'products'/Path(r['raw']).name
            product.write_bytes(b'preserved spectrum'); product.with_suffix('.asci').write_text('1 2\n')
            results.append(dict(raw=r['raw'], raw_sha256=sha256(Path(r['raw'])), object=r['object'],
                role='science', product=str(product), product_sha256={
                    str(p):sha256(p) for p in (product, product.with_suffix('.asci'))}))
        save(run/'run.json', dict(results=results, errors=[], skipped=[],
                                 reused_exposures=plan['reuse'], execution_status='complete'))
        return 0

    monkeypatch.setattr(nightly, '_invoke', invoke)
    monkeypatch.setattr(nightly, '_report', lambda *args: dict(status='complete'))
    monkeypatch.setattr(nightly, '_lightcurves', lambda *args: dict(status='complete'))
    options = dict(project_root=tmp_path, flux_calibration='archive')
    initial = nightly.run_epoch('2026-10-28', **options)
    original = Path(initial['output_dir'])/'reduction/products/first.fits'
    digest = sha256(original)
    late = write_raw(directory, 'late.fits', **{'DATE-OBS':'2026-10-29T03:00:00', 'OBJECT':'SNsame'})
    update = nightly.run_epoch('2026-10-28', targets=['SNsame'], **options)
    assert attempted == [str(first), str(late)]
    assert update['incremental_summary'] == dict(process=1, reuse=1)
    noop = nightly.run_epoch('2026-10-28', **options)
    assert noop['incremental_summary'] == dict(process=0, reuse=2)
    assert attempted == [str(first), str(late)]
    with monkeypatch.context() as guard:
        guard.setattr(nightly, '_invoke', lambda *args: pytest.fail('no-op launched report worker'))
        guard.setattr(nightly, '_host_review', lambda *args: pytest.fail('no-op launched host worker'))
        assert original_report(noop, Path(noop['output_dir']))['status'] == 'complete'
    rerun = nightly.run_epoch('2026-10-28', rerun_all=True, **options)
    assert rerun['incremental_summary'] == dict(process=2, reuse=0)
    assert attempted == [str(first), str(late), str(first), str(late)]
    assert sha256(original) == digest


@pytest.mark.parametrize('grism', ['Gr13', 'Gr11'])
def test_native_worker_reuses_response_and_extracts_only_pending_exposure(tmp_path, monkeypatch, grism):
    from efospec import daily_reduction as daily
    from test_daily_reduction import frame, entry
    standard = entry(tmp_path)
    frames = []
    for role, name in [('standard_candidate', 'raw'), ('science', 'old'), ('science', 'late')]:
        path = tmp_path/name; path.write_text(name)
        f = frame(); f.update(path=str(path), sha256=sha256(path), role=role, issues=[])
        f['metadata'].update(OBJECT='Standard' if role == 'standard_candidate' else 'SameSN',
                             **{'DATE-OBS':'2026-10-30T01:00:00'})
        f['setup']['grism']=grism
        frames.append(f)
    save(tmp_path/'run.json', dict(wavelength_coverage='detector'))
    standard.update(frame=frames[0], counts=dict(sky_flexure={}, calibration_directory=str(tmp_path)),
                    calibration=dict(raw_inputs={}))
    hashes = {f['path']: f['sha256'] for f in frames}
    reused = [dict(raw=f['path'], source_run=str(tmp_path), product=str(tmp_path/'saved.fits'),
                   hashes={f['path']:f['sha256']}, standard=standard if i == 0 else None)
              for i, f in enumerate(frames[:2])]
    plan = dict(schema_version=1, night='2026-10-29', input_sha256=hashes,
                process=[dict(raw=frames[2]['path'])], reuse=reused)
    path = tmp_path/'plan.json'; save(path, plan)
    monkeypatch.setattr(daily, 'reduction_inventory', lambda *a: dict(frames=frames,errors=[],identity_conflicts=[]))
    monkeypatch.setattr(daily, 'assess_native_readiness', lambda *a: dict(invalid_inputs=[], exposures=[
        dict(path=f['path'], setup=f['setup'], raw_calibrations={}) for f in frames]))
    monkeypatch.setattr(daily, 'calibration_key', lambda a: 'setup')
    monkeypatch.setattr(daily, 'validate_associations', lambda *a: None)
    attempted = []

    def prepare(f, associations, directory, position, **kwargs):
        attempted.append(f['path'])
        return dict(frame=f, engine=dict(objects={}), sky={}, detector=None, data=None, waveair=None,
                    xlo=99, ylo=0, arc={'reference_lines':[3888.646,7503.869]}, shift=0, processed={},
                    bundle=dict(directory=directory, record=dict(raw_inputs={})))

    monkeypatch.setattr(daily, 'prepare', prepare)
    monkeypatch.setattr(daily, 'export_counts', lambda p, d, **kwargs:
        (dict(raw=p['frame']['path'], product=str(d/'counts.fits')), [object()]))

    def export(context, engine, identity, output, basename):
        assert context.calibration['coverage_policy']['wavelength']=='detector-review'
        assert context.sensitivity == Path(standard['fit']['response']['path'])
        return dict(raw=context.frame['path'], valid_flux_fraction=1)

    monkeypatch.setattr(daily, 'export_spectrum', export)
    monkeypatch.setattr(daily, 'fit_standard_response', lambda *a: pytest.fail('re-extracted saved standard'))
    run = daily.reduce_daily(tmp_path, tmp_path/'delta', night='2026-10-29',
                             targets=['SameSN'], incremental_plan=path)
    assert attempted == [frames[2]['path']]
    assert run['execution_status'] == 'complete', run['errors']
    assert len(run['results']) == 1 and len(run['reused_exposures']) == 2
    assert len(run['reused_standard_responses']) == 1 and not run['held_out_errors']
    # A repeat with every exposure reusable does not invoke extraction at all.
    plan['reuse'].append(dict(reused[1], raw=frames[2]['path'], hashes={frames[2]['path']:frames[2]['sha256']}))
    plan['process'] = []; save(path, plan)
    repeat = daily.reduce_daily(tmp_path, tmp_path/'noop', night='2026-10-29',
                                targets=['SameSN'], incremental_plan=path)
    assert repeat['execution_status'] == 'complete' and not repeat['results']
    assert attempted == [frames[2]['path']]


def test_archive_worker_does_not_extract_reused_raws(tmp_path, monkeypatch):
    from efospec import rapid
    from test_pypeit_adapter import write_raw
    inputs = tmp_path/'raw'; inputs.mkdir()
    raw = write_raw(inputs, 'saved.fits')
    plan = dict(schema_version=1, night='2024-11-14', process=[],
                input_sha256={str(raw):sha256(raw)}, reuse=[dict(raw=str(raw),
                    hashes={str(raw):sha256(raw)}, source_run='previous', product='saved')])
    path = tmp_path/'plan.json'; save(path, plan)
    monkeypatch.setattr(rapid, 'setup_checks', lambda *a: {})
    monkeypatch.setattr(rapid, 'select_archive', lambda *a: pytest.fail('reprocessed saved raw'))
    run = rapid.reduce_night(inputs, tmp_path/'output', tmp_path, incremental_plan=path, skip_report=True)
    assert run['execution_status'] == 'complete' and not run['results']
    assert len(run['reused_exposures']) == 1


def test_cli_modes_reach_nightly_entrypoint(monkeypatch):
    from efospec import nightly
    from efospec.__main__ import main
    calls = []
    monkeypatch.setattr(nightly, 'run_epoch', lambda *a, **k: calls.append(k) or dict(status='complete'))
    for flags, value in [([], None), (['--run-missing'], False), (['--rerun-all'], True)]:
        assert main(['night', '2026-12-08', *flags]) == 0
        assert calls[-1]['rerun_all'] is value
    with pytest.raises(SystemExit):
        main(['night', '2026-12-08', '--run-missing', '--rerun-all'])


def test_separate_stages_keep_the_selected_mode(tmp_path, monkeypatch):
    from efospec import nightly
    from test_pypeit_adapter import write_raw
    directory = tmp_path/'data/2026-10-28'; directory.mkdir(parents=True)
    write_raw(directory, 'first.fits', **{'DATE-OBS':'2026-10-29T02:00:00'})
    state = nightly.run_epoch('2026-10-28', project_root=tmp_path, stage='log', rerun_all=True)
    assert state['reduction_mode'] == 'all'
    with pytest.raises(ValueError, match='mode changed'):
        nightly.run_epoch('2026-10-28', project_root=tmp_path, stage='reduce', rerun_all=False)


@pytest.mark.parametrize('coverage,expected_reuse', [('detector', False), ('arc-bracket', True)])
@pytest.mark.parametrize('grism', ['Gr11','Gr13','Gr16'])
def test_old_product_cannot_satisfy_detector_coverage(history, coverage, expected_reuse, grism):
    (_, root, old, new, raw, _), frames, state = history
    frames[0]['setup'].update(grism=grism,filter='OG530' if grism=='Gr16' else 'Free')
    for folder in (old, new):save(folder/'observing-log.json', dict(frames=frames))
    source=json.loads((old/'reduction/run.json').read_text())
    source['flux_calibration']='same-night'
    source['results'][0]['grism']=grism
    save(old/'reduction/run.json', source)
    save_report_products(EpochPage(root), old, [(old/'reduction', source)])
    state.update(flux_calibration='same-night', wavelength_coverage=coverage)
    plan=plan_reduction(state, new, frames)
    assert bool(plan['reuse']) is expected_reuse
    assert bool(plan['process']) is not expected_reuse


def test_scoped_second_exposure_preserves_first_and_both_failed_sky_attempts(history):
    from efospec.naming import exposure_basenames
    from efospec.night_records import collect, read
    (project, root, old, new, first, product), frames, state = history
    stem = 'tOldtarget_20261125_Gr13_Free_slit1.0'
    previous = read(old/'reduction/run.json')
    row = previous['results'][0]
    first_product = product.rename(product.with_name(stem+'_1_f.fits'))
    product.with_suffix('.asci').rename(first_product.with_suffix('.asci'))
    row.update(product=str(first_product), status='PROVISIONAL')
    preview = old/'reduction/style-preview/FitSpectrum_old.json'
    save(preview, dict(read(preview), product=str(first_product),
                       input_sha256={str(first_product):sha256(first_product)}))
    before = sha256(first_product)
    for i in range(2, 5):
        path = project/f'raw{i}.fits'
        path.write_text(str(i))
        frame = deepcopy(frames[0])
        frame.update(path=str(path), sha256=sha256(path))
        frame['metadata']['DATE-OBS'] = f'2026-11-26T0{i}:00:00'
        frames.append(frame)
        if i == 2:
            second = first_product.with_name(stem+'_2_f.fits')
            second.write_bytes(b'old second')
            second.with_suffix('.asci').write_text('science')
            previous['results'].append(dict(row, raw=str(path), raw_sha256=sha256(path), product=str(second)))
            continue
        folder = old/'reduction/wavelength-review/exposures'/path.stem
        retry = folder/'arc-only-review'
        retry.mkdir(parents=True)
        for directory in (folder, retry):
            (directory/'pre-extraction.npz').write_text(str(directory))
        counts = retry/(stem+'_1_counts.fits')
        counts.write_bytes(path.read_bytes())
        ascii_file = counts.with_suffix('.asci')
        ascii_file.write_text('review')
        previous.setdefault('review_counts', []).append(dict(raw=str(path), raw_sha256=sha256(path),
            object=row['object'], role='science', setup=frame['setup'], product=str(counts),
            ascii=str(ascii_file), product_sha256={str(counts):sha256(counts)},
            pending_checks=['Failed sky check']))
        previous['errors'].append(dict(path=str(path), object=row['object'], code='wavelength_validation_failed'))
    save(old/'reduction/run.json', previous)
    save(old/'observing-log.json', dict(frames=frames))
    save_report_products(EpochPage(root), old, [(old/'reduction', previous)])
    # An even earlier raw arrived after the original sequence was numbered.
    late = project/'late.fits'
    late.write_bytes(b'late')
    frames.append(dict(frames[0], path=str(late), sha256=sha256(late),
                       metadata=dict(frames[0]['metadata'], **{'DATE-OBS':'2026-11-26T00:55:00'})))
    save(new/'observing-log.json', dict(frames=frames))
    raw = frames[1]['path']
    state['flat_selection'] = dict(raws=[raw])
    save(new/'night.json', state)
    plan = plan_reduction(state, new, frames)
    names = exposure_basenames(frames, plan['reserved_basenames'])
    assert names[str(first)] == stem+'_1' and names[raw] == stem+'_2'
    assert len(set(names.values())) == 5
    fresh = new/'reduction/products'/(names[raw]+'_f.fits')
    fresh.parent.mkdir()
    fresh.write_bytes(b'retried second')
    fresh.with_suffix('.asci').write_text('science')
    save(new/'reduction/run.json', dict(results=[dict(previous['results'][1], product=str(fresh))]))
    report = build_epoch_page(state['night'], project)
    html = Path(report['path']).read_text()
    record, files = collect(new, 'mixed')
    assert all(f'download="{p.name}"' in html for p in (first_product, fresh))
    assert html.count('Failed sky check') >= 2
    assert not record['deliverable']
    assert files['QC/diagnostics/'+fresh.name] == fresh
    assert sha256(files['QC/diagnostics/'+first_product.name]) == before
    assert sum(p.endswith('_counts.fits') for p in files) == 2
    assert sum(p.endswith('pre-extraction.npz') for p in files) == 4
