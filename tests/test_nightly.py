"""Date isolation, immutable inputs and reporting after a partial reduction."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from efospec import nightly
from efospec.inventory import sha256
from test_pypeit_adapter import write_raw


@pytest.fixture(autouse=True)
def host_worker(monkeypatch):
    monkeypatch.setattr(nightly, '_host_review', lambda state, output: {'status':'complete'})
    monkeypatch.setattr(nightly, '_lightcurves', lambda state, output: {'status':'complete'})


@pytest.fixture
def epoch(tmp_path):
    (tmp_path/'runs/2026-10-28/efospec').mkdir(parents=True)
    raw=tmp_path/'data/2026-10-28';raw.mkdir(parents=True)
    file=write_raw(raw,'science.fits',**{'DATE-OBS':'2026-10-29T02:00:00','OBJECT':'SN<test>'})
    return tmp_path,file


def worker(monkeypatch, *, partial=False, crash=False, plot_failure=False):
    calls=[]
    def invoke(args,output,log_name):
        calls.append(args)
        (output/'logs'/log_name).write_text('fixture worker log')
        if args[0] in {'reduce-rapid','reduce-daily'}:
            if crash:return 2
            run=Path(args[args.index('--output')+1]);run.mkdir()
            raw=str((Path(args[1])/'science.fits').resolve())
            errors=[dict(path=raw,object='SN<test>',code='source_selection_required')] if partial else []
            result=[] if partial else [dict(raw=raw,object='SN<test>',
                product=str(run/'products/mock-spectrum.fits'))]
            if result:
                product=Path(result[0]['product'])
                product.parent.mkdir()
                from test_night_records import valid_spectrum
                valid_spectrum(product,'SN<test>')
                product.with_suffix('.asci').write_text('1 2')
                result[0].update(raw_sha256=sha256(Path(raw)),role='science',
                    product_sha256={str(p):sha256(p) for p in (product,product.with_suffix('.asci'))})
            (run/'run.json').write_text(json.dumps(dict(execution_status='partial' if partial else 'complete',results=result,errors=errors,skipped=[])))
            return int(partial)
        if args[0]=='report':
            run=Path(args[1]);(run/'index.html').write_text('Fieldnotes')
            (run/'report.json').write_text(json.dumps({'status':'incomplete' if plot_failure else 'complete'}))
            return int(plot_failure)
        assert args[0]=='recovery-qc'
        out=Path(args[args.index('--output')+1]);out.mkdir(parents=True)
        (out/'review.json').write_text(json.dumps({'status':'complete','raw_name':'science.fits','parent_run':args[1]}))
        (out/'index.html').write_text('Candidate QC')
        return 0
    monkeypatch.setattr(nightly,'_invoke',invoke)
    return calls


def test_partial_reduction_still_presents_one_dated_report_and_qc(epoch,monkeypatch,capsys):
    root,raw=epoch;before=sha256(raw);calls=worker(monkeypatch,partial=True)
    state=nightly.run_epoch('2026-10-28',flux_calibration='archive',project_root=root)
    assert state['status']=='partial' and nightly.exit_code(state)==1
    assert state['stages']['report']['status']=='complete'
    assert [c[0] for c in calls]==['reduce-rapid','report','recovery-qc']
    output=Path(state['output_dir']);page=(output/'index.html').read_text()
    snapshots=list(output.glob('NightlyLog-*.html'))
    assert snapshots and any(p.read_text()==page for p in snapshots)
    assert 'Observing night 2026-10-28' in page and 'SN&lt;test&gt;' in page
    assert 'source_selection_required' in page and 'QC/science/index.html' in page
    assert 'reduction/index.html' in page and 'observing-log.csv' in page
    assert '2026-10-28,2026-10-28,2026-10-29T02:00:00' in (output/'observing-log.csv').read_text()
    assert not (root/'runs/2026-10-29/efospec').exists()
    assert sha256(raw)==before
    assert not (output.parent/'.running').exists()
    daily_log=root/'runs/2026-10-28/efospec/index.html'
    assert state['daily_log']==str(daily_log)
    assert daily_log.is_file() and 'ePESSTO+' in daily_log.read_text()
    assert capsys.readouterr().err.splitlines()[-1].endswith(str(daily_log))
    assert json.loads((output/'night.json').read_text())['daily_log']==str(daily_log)


def test_full_run_fetches_lightcurves_before_report_but_rebuild_and_skip_do_not(epoch, monkeypatch):
    root, raw = epoch
    worker(monkeypatch)
    calls = []
    def lightcurves(state, output):
        assert (output/'reduction/run.json').is_file()
        assert not (output/'reduction/report.json').exists()
        assert state['atlas_bin_nightly'] is True
        calls.append(state['night'])
        return {'status':'unavailable', 'error':'fixture broker offline'}
    monkeypatch.setattr(nightly, '_lightcurves', lightcurves)
    before = sha256(raw)
    state = nightly.run_epoch('2026-10-28', project_root=root, atlas_bin_nightly=True)
    assert calls == ['2026-10-28']
    assert state['lightcurves']['status'] == 'unavailable'
    assert state['status'] == 'complete' and sha256(raw) == before
    nightly.run_epoch('2026-10-28', project_root=root, stage='report')
    skipped = nightly.run_epoch('2026-10-28', project_root=root, skip_lightcurves=True)
    assert skipped['lightcurves']['status'] == 'skipped'
    assert calls == ['2026-10-28']


def test_iraf_comparison_is_optional_and_report_only(epoch,monkeypatch):
    root,_=epoch;worker(monkeypatch);comparison_calls=[]
    def subprocess_run(args,**kwargs):
        comparison_calls.append(args)
        return SimpleNamespace(returncode=1)
    monkeypatch.setattr(nightly,'streaming_run',subprocess_run)
    state=nightly.run_epoch('2026-10-28',project_root=root,iraf_comparison=True)
    assert state['iraf_comparison'] is True
    assert state['stages']['reduce']['status']=='complete'
    assert state['stages']['report']['iraf_comparison_error'] is True
    assert state['status']=='partial'
    assert len(comparison_calls)==1 and comparison_calls[0][1:3]==['-m','efospec.iraf_comparison']


def test_separate_steps_preserve_products_and_new_log_starts_new_revision(epoch,monkeypatch):
    root,_=epoch;calls=worker(monkeypatch)
    first=nightly.run_epoch('2026-10-28',flux_calibration='archive',stage='log',project_root=root)
    assert first['status']=='prepared' and not calls
    reduced=nightly.run_epoch('2026-10-28',flux_calibration='archive',stage='reduce',project_root=root)
    assert reduced['output_dir']==first['output_dir']
    manifest=Path(first['output_dir'])/'reduction/run.json';before=sha256(manifest)
    with pytest.raises(ValueError,match='already attempted'):
        nightly.run_epoch('2026-10-28',flux_calibration='archive',stage='reduce',project_root=root)
    assert sha256(manifest)==before
    complete=nightly.run_epoch('2026-10-28',flux_calibration='archive',stage='report',project_root=root)
    assert nightly.exit_code(complete)==0
    second=nightly.run_epoch('2026-10-28',flux_calibration='archive',stage='log',project_root=root)
    assert first['output_dir']!=second['output_dir'] and sha256(manifest)==before


@pytest.mark.parametrize('partial', [False, True])
def test_report_recognizes_saved_qc_after_folder_rename(epoch, monkeypatch, partial):
    project, raw = epoch
    worker(monkeypatch, partial=partial)
    state = nightly.run_epoch('2026-10-28', flux_calibration='archive', project_root=project)
    root = project/'runs/2026-10-28/efospec'
    output = Path(state['output_dir'])
    manifest = output/'reduction/run.json'
    if not partial:
        saved = json.loads(manifest.read_text())
        saved['results'][0]['target'] = {'reviewed_source': True}
        saved['results'][0]['product'] = str(output/'reduction/products/science.fits')
        manifest.write_text(json.dumps(saved))
        nightly._report(state, output)
    packet = output/'QC/science/review.json'
    review = json.loads(packet.read_text())
    old = root.with_name('efosc')
    old.symlink_to('efospec', target_is_directory=True)
    review['parent_run'] = str(old/(output/'reduction').relative_to(root))
    packet.write_text(json.dumps(review))
    before = sha256(packet)
    assert nightly._report(state, output)['status'] == 'complete'
    assert sha256(packet) == before
    review['parent_run'] = str(project/'different-run')
    packet.write_text(json.dumps(review))
    assert nightly._report(state, output)['status'] == 'partial'


def test_new_inventory_with_prior_redshift_evidence_needs_no_reduction_manifest(epoch):
    root, _ = epoch
    dated = root/'runs/2026-10-28/efospec'
    qc = dated/'QC'; qc.mkdir(parents=True)
    prior = qc/'prior.json'
    prior.write_text(json.dumps(dict(night='2026-10-28',
        parent_run_sha256={'old/run.json': 'old'}, results=[])))
    (qc/'redshift-current.json').write_text(json.dumps(dict(night='2026-10-28',
        path='QC/prior.json', sha256=sha256(prior))))
    page = dated/'index.html'; page.write_text('Previous completed nightly report')
    state = nightly.run_epoch('2026-10-28', stage='log', project_root=root)
    assert state['status'] == 'prepared'
    assert (Path(state['output_dir'])/'index.html').is_file()
    assert page.read_text() == 'Previous completed nightly report'


def test_new_revision_preserves_verified_operator_selection(epoch):
    root,raw=epoch
    recipe=root/'recipe.json';recipe.write_text('{}')
    reviews=root/'reviews.json'
    reviews.write_text(json.dumps({'schema_version':1,'sources':[dict(raw_name=raw.name,
        raw_sha256=sha256(raw),object='SN<test>',recipe_path=str(recipe),recipe_sha256=sha256(recipe),
        parent_run=str(root/'earlier'),identity=dict(candidate=3,method='operator_visual',
        evidence='Previously confirmed source'))]}))
    first=nightly.run_epoch('2026-10-28',stage='log',project_root=root,reviewed_sources=reviews)
    second=nightly.run_epoch('2026-10-28',stage='log',project_root=root)
    assert second['reviewed_sources_inherited_from']==first['output_dir']
    saved=json.loads(Path(second['reviewed_sources']).read_text())
    assert saved['sources'][0]['identity']['candidate']==3
    Path(second['reviewed_sources']).write_text('{}')
    with pytest.raises(ValueError,match='previous reviewed-source record changed'):
        nightly.run_epoch('2026-10-28',stage='log',project_root=root)


def test_target_scope_is_persisted_passed_to_worker_and_reported(epoch, monkeypatch):
    root, raw = epoch
    write_raw(raw.parent,'standard.fits', **{'DATE-OBS':'2026-10-29T03:00:00','OBJECT':'vma2','ESO DPR TYPE':'STD'})
    calls = worker(monkeypatch)
    state = nightly.run_epoch('2026-10-28',flux_calibration='archive', project_root=root, targets=['SN<test>'])
    assert state['selected_exposures'] == 1
    assert calls[0][-2:] == ['--target','SN<test>']
    html = (root/'runs/2026-10-28/efospec/index.html').read_text()
    assert 'Processed in this revision: SN&lt;test&gt;' in html
    assert 'Unchanged earlier spectra remain in this log' in html
    assert 'Outside selected targets' not in html
    with pytest.raises(ValueError,match='target selection changed'):
        nightly.run_epoch('2026-10-28',flux_calibration='archive',stage='report',project_root=root,targets=['vma2'])


@pytest.mark.parametrize('change',['modify','add'])
def test_changed_or_added_raw_inputs_require_a_new_log(epoch,monkeypatch,change):
    root,raw=epoch;calls=worker(monkeypatch)
    state=nightly.run_epoch('2026-10-28',flux_calibration='archive',stage='log',project_root=root)
    if change=='modify':
        from astropy.io import fits
        with fits.open(raw,mode='update') as hdus:hdus[0].header['OBJECT']='different'
    else:write_raw(raw.parent,'added.fits',**{'DATE-OBS':'2026-10-29T03:00:00'})
    with pytest.raises(ValueError,match='raw inputs changed'):
        nightly.run_epoch('2026-10-28',flux_calibration='archive',stage='reduce',project_root=root)
    assert not calls
    saved=json.loads((Path(state['output_dir'])/'night.json').read_text())
    assert saved['status']=='failed' and (Path(state['output_dir'])/'index.html').exists()


def test_foreign_science_night_is_rejected_but_logged(epoch):
    root,raw=epoch
    write_raw(raw.parent,'other.fits',**{'DATE-OBS':'2026-10-30T03:00:00'})
    with pytest.raises(ValueError,match='another observing night'):
        nightly.run_epoch('2026-10-28',flux_calibration='archive',project_root=root)
    logs=list((root/'runs/2026-10-28/efospec/nightly').glob('*/observing-log.csv'))
    assert len(logs)==1 and 'other.fits' in logs[0].read_text()
    assert not (logs[0].parent/'reduction').exists()


def associated_standard(epoch):
    root, raw = epoch
    directory = raw.parent/'calibrations'; directory.mkdir()
    standard = write_raw(directory, 'EFOSC.2026-10-25T03:00:00.000.fits',
                         **{'DATE-OBS': '2026-10-25T03:00:00', 'ESO DPR TYPE': 'STD', 'OBJECT': 'L745a'})
    manifest = dict(night='2026-10-28', files=[dict(relation='associated', status='complete',
        dp_id=standard.stem, path='calibrations/'+standard.name, sha256=sha256(standard)),
        dict(relation='night', status='complete', dp_id=raw.stem, path=raw.name, sha256=sha256(raw))])
    path = raw.parent/'download-manifest.json'
    path.write_text(json.dumps(manifest))
    return standard, path, manifest


def test_associated_offnight_standard_is_logged_but_not_selected_by_either_stage(epoch, monkeypatch):
    root, raw = epoch
    standard, _, _ = associated_standard(epoch)
    before = sha256(standard)
    state = nightly.run_epoch('2026-10-28', stage='log', project_root=root)
    assert state['status'] == 'prepared' and state['selected_exposures'] == 1
    assert str(standard) in state['excluded_associated_standards']
    output = Path(state['output_dir'])
    report = json.loads((output/'observing-log.json').read_text())
    saved = next(f for f in report['frames'] if f['path'] == str(standard))
    assert saved['role'] == 'standard_candidate' and saved['night'] == '20261024'
    assert 'reference only' in saved['selection_exclusion']
    assert standard.name in (output/'observing-log.csv').read_text()
    assert sha256(standard) == before
    from efospec import daily_reduction, reviewed_sources
    monkeypatch.setattr(daily_reduction, 'assess_native_readiness', lambda inv: {'invalid_inputs': []})
    def checked_selection(path, selected):
        assert [f['path'] for f in selected] == [str(raw)]
        raise RuntimeError('verified selection before extraction')
    monkeypatch.setattr(reviewed_sources, 'load_reviewed_sources', checked_selection)
    with pytest.raises(RuntimeError, match='verified selection'):
        daily_reduction.reduce_daily(raw.parent, root/'unused', night='2026-10-28')
    assert not (root/'unused').exists()


@pytest.mark.parametrize('change', ['missing_manifest', 'checksum', 'identity', 'science', 'archive'])
def test_association_exception_does_not_bypass_identity_or_night_guards(epoch, change):
    from astropy.io import fits
    root, _ = epoch
    standard, path, manifest = associated_standard(epoch)
    if change == 'missing_manifest':
        path.unlink()
    elif change in {'checksum', 'identity'}:
        manifest['files'][0]['sha256' if change == 'checksum' else 'dp_id'] = 'wrong'
        path.write_text(json.dumps(manifest))
    elif change == 'science':
        with fits.open(standard, mode='update') as hdus:
            hdus[0].header['ESO DPR TYPE'] = 'OBJECT'
        manifest['files'][0]['sha256'] = sha256(standard)
        path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match='another observing night|identity/checksum changed|raw input missing or changed'):
        nightly.run_epoch('2026-10-28', stage='log', project_root=root,
                          flux_calibration='archive' if change == 'archive' else 'same-night')


@pytest.mark.parametrize('legacy', [False, True])
def test_downloaded_raw_checks_ignore_iraf_products_but_reject_raw_changes(epoch, legacy):
    from astropy.io import fits
    root, raw = epoch
    manifest = raw.parent/'download-manifest.json'
    manifest.write_text(json.dumps(dict(files=[dict(status='complete', path=raw.name, sha256=sha256(raw))])))
    derivative = write_raw(raw.parent, 'processed.fits', FILETYPE=122)
    state = nightly.run_epoch('2026-10-28', stage='log', project_root=root)
    output = Path(state['output_dir'])
    if legacy:
        # A pre-fix observing log also included the processed files.
        log = output/'observing-log.json'
        log.write_text(json.dumps(nightly.inventory([raw.parent])))
        state['inventory_sha256'] = sha256(log)
    derivative.write_bytes(b'IRAF is rewriting this product')
    (raw.parent/'oEFOSC.fits').write_bytes(b'another partial derivative')
    nightly._verify_inputs(state, output)
    with fits.open(raw, mode='update') as hdus:
        hdus[0].header['OBJECT'] = 'changed raw'
    with pytest.raises(ValueError, match='raw input missing or changed'):
        nightly._verify_inputs(state, output)


def test_download_manifest_changes_require_new_revision(epoch):
    root, raw = epoch
    manifest = raw.parent/'download-manifest.json'
    record = dict(files=[dict(status='complete', path=raw.name, sha256=sha256(raw))])
    manifest.write_text(json.dumps(record))
    state = nightly.run_epoch('2026-10-28', stage='log', project_root=root)
    record['changed'] = True
    manifest.write_text(json.dumps(record))
    with pytest.raises(ValueError, match='download manifest changed'):
        nightly._verify_inputs(state, Path(state['output_dir']))


@pytest.mark.parametrize('value',['2026-02-30','2026-1-2','../2026-10-28','2026-10-28,2026-10-29'])
def test_only_one_valid_date_is_accepted(tmp_path,value):
    with pytest.raises(ValueError):nightly.run_epoch(value,project_root=tmp_path)
    assert not (tmp_path/'runs').exists()


def test_crashed_worker_has_dated_failure_report_and_no_false_success(epoch,monkeypatch):
    root,_=epoch;calls=worker(monkeypatch,crash=True)
    state=nightly.run_epoch('2026-10-28',flux_calibration='archive',project_root=root)
    assert nightly.exit_code(state)==2
    assert state['stages']['report']['status']=='failed'
    assert [c[0] for c in calls]==['reduce-rapid']
    assert 'worker produced no run manifest' in (Path(state['output_dir'])/'index.html').read_text()


def test_report_failure_does_not_change_reduction_or_hide_results(epoch,monkeypatch):
    root,_=epoch;worker(monkeypatch,plot_failure=True)
    state=nightly.run_epoch('2026-10-28',flux_calibration='archive',project_root=root)
    assert state['status']=='partial' and state['stages']['reduce']['spectra']==1
    assert 'Spectrum written' in (Path(state['output_dir'])/'index.html').read_text()


def test_lock_and_revision_pointer_cannot_cross_dates(epoch):
    root,_=epoch;state=nightly.run_epoch('2026-10-28',flux_calibration='archive',stage='log',project_root=root)
    folder=Path(state['output_dir']).parent
    lock=folder/'.running';lock.write_text('123')
    with pytest.raises(ValueError,match='already running'):nightly.run_epoch('2026-10-28',flux_calibration='archive',stage='reduce',project_root=root)
    assert lock.read_text()=='123';lock.unlink()
    (folder/'current.json').write_text(json.dumps({'night':'2026-10-28','revision':'../../2026-10-29'}))
    with pytest.raises(ValueError,match='invalid dated'):nightly.run_epoch('2026-10-28',flux_calibration='archive',stage='reduce',project_root=root)


def test_worker_invocation_uses_current_python_and_a_dated_log(epoch,monkeypatch):
    root,_=epoch;state=nightly.run_epoch('2026-10-28',flux_calibration='archive',stage='log',project_root=root)
    output=Path(state['output_dir']);calls=[]
    def run(command,**kwargs):
        calls.append((command,kwargs));kwargs['stdout'].write('worker evidence\n')
        return SimpleNamespace(returncode=1)
    monkeypatch.setattr(nightly,'streaming_run',run)
    assert nightly._invoke(['inventory',state['input_dir']],output,'2026-10-28-check.log')==1
    assert calls[0][0][:3]==[nightly.sys.executable,'-m','efospec']
    assert calls[0][1]['env']['MPLBACKEND']=='Agg'
    log=(output/'logs/2026-10-28-check.log').read_text()
    assert 'Observing night: 2026-10-28' in log and 'worker evidence' in log


def test_cli_date_selects_only_its_epoch_log(epoch):
    root,_=epoch
    from efospec.__main__ import main
    assert main(['night','2026-10-28','--stage','log','--project-root',str(root)])==0
    assert (root/'runs/2026-10-28/efospec/nightly/index.html').exists()


def test_selected_native_diagnostics_run_after_archive_without_changing_its_manifest(epoch,monkeypatch):
    root,raw=epoch
    calls=worker(monkeypatch)
    original=nightly._invoke
    def invoke(args,out,log):
        if args[0]!='validate-native':return original(args,out,log)
        calls.append(args)
        dest=Path(args[args.index('--output')+1]);dest.mkdir()
        (dest/'validation.json').write_text(json.dumps({'status':'incomplete',
            'results':[],'errors':[{'raw':str(raw),'error':'weak sky'}],'skipped':[]}))
        return 1
    monkeypatch.setattr(nightly,'_invoke',invoke)
    native=root/'native';native.mkdir()
    (native/'inputs.json').write_text(json.dumps({'frames':[{'path':str(raw),'sha256':sha256(raw)}]}))
    (native/'run.json').write_text(json.dumps({'groups':[{'associated_exposures':[str(raw)]}]}))
    state=nightly.run_epoch('2026-10-28',flux_calibration='archive',project_root=root,native_calibrations=native)
    assert [c[0] for c in calls]==['reduce-rapid','validate-native','report']
    assert state['stages']['native_checks']['status']=='partial'
    assert state['status']=='partial'
    assert 'Contemporary raw-calibration checks' in (root/'runs/2026-10-28/efospec/index.html').read_text()
    with pytest.raises(ValueError,match='selection changed'):
        nightly.run_epoch('2026-10-28',flux_calibration='archive',stage='report',project_root=root,native_calibrations=root/'other')


def test_native_selection_cannot_process_exposures_outside_requested_night(epoch,monkeypatch):
    root,raw=epoch;calls=worker(monkeypatch)
    native=root/'native';native.mkdir()
    (native/'inputs.json').write_text(json.dumps({'frames':[]}))
    (native/'run.json').write_text(json.dumps({'groups':[{'associated_exposures':['foreign.fits']}]}))
    with pytest.raises(ValueError,match='does not match'):
        nightly.run_epoch('2026-10-28',flux_calibration='archive',project_root=root,native_calibrations=native)
    assert not calls


def test_new_nights_default_to_daily_responses_and_policy_is_immutable(epoch,monkeypatch):
    root,_=epoch;calls=worker(monkeypatch)
    state=nightly.run_epoch('2026-10-28',project_root=root)
    assert state['flux_calibration']=='same-night'
    assert state['wavelength_coverage']=='detector'
    assert calls[0][calls[0].index('--wavelength-coverage')+1]=='detector'
    assert calls[0][0]=='reduce-daily'
    assert calls[0][calls[0].index('--night')+1]=='2026-10-28'
    assert '--reference-root' not in calls[0]
    assert not any('telluric' in argument for call in calls for argument in call)
    assert not (Path(state['output_dir'])/'reduction/telluric-selection.json').exists()
    with pytest.raises(ValueError,match='policy changed'):
        nightly.run_epoch('2026-10-28',project_root=root,stage='report',flux_calibration='archive')


def test_old_revision_without_policy_replays_archive(epoch,monkeypatch):
    root,_=epoch;calls=worker(monkeypatch)
    state=nightly.run_epoch('2026-10-28',project_root=root,stage='log',flux_calibration='archive')
    path=Path(state['output_dir'])/'night.json'
    del state['flux_calibration'];path.write_text(json.dumps(state))
    nightly.run_epoch('2026-10-28',project_root=root,stage='reduce')
    assert calls[0][0]=='reduce-rapid'


def test_new_layout_preserves_legacy_and_iraf_outputs(epoch):
    project,raw=epoch
    dated=project/'runs/2026-10-28'
    legacy=dated/'nightly/current.json';legacy.parent.mkdir(parents=True)
    legacy.write_text('{"historical": true}')
    iraf=dated/'pessto/iraf-full-01/result.fits';iraf.parent.mkdir(parents=True)
    iraf.write_bytes(b'retained IRAF spectrum')
    before={p:sha256(p) for p in (raw,legacy,iraf)}
    state=nightly.run_epoch('2026-10-28',stage='log',project_root=project)
    assert Path(state['output_dir']).parent==dated/'efospec/nightly'
    assert Path(state['daily_log'])==dated/'efospec/index.html'
    assert (dated/'efospec/nightly/current.json').is_file()
    assert all(sha256(p)==digest for p,digest in before.items())


def test_default_report_attempts_host_review_and_propagates_partial(epoch, monkeypatch):
    root, raw = epoch
    worker(monkeypatch)
    calls = []
    def host(state, output):
        calls.append((state['night'], output))
        return {'status':'partial', 'errors':['catalogue unavailable']}
    monkeypatch.setattr(nightly, '_host_review', host)
    state = nightly.run_epoch('2026-10-28', project_root=root)
    assert len(calls) == 1 and calls[0][0] == '2026-10-28'
    assert state['stages']['report']['status'] == 'partial'
    assert state['stages']['report']['host_review']['errors'] == ['catalogue unavailable']


def test_old_daily_revision_retains_strict_gr11_coverage(epoch, monkeypatch):
    root, _ = epoch; calls = worker(monkeypatch)
    state = nightly.run_epoch('2026-10-28', project_root=root, stage='log')
    path = Path(state['output_dir'])/'night.json'
    del state['wavelength_coverage']; path.write_text(json.dumps(state))
    with pytest.raises(ValueError, match='wavelength coverage changed'):
        nightly.run_epoch('2026-10-28', project_root=root, stage='reduce', wavelength_coverage='detector')
    nightly.run_epoch('2026-10-28', project_root=root, stage='reduce')
    assert calls[0][calls[0].index('--gr11-coverage')+1]=='arc-bracket'


def test_fresh_script_invocation_defaults_to_detector_after_strict_run(epoch):
    root,_=epoch
    strict=nightly.run_epoch('2026-10-28',project_root=root,stage='log',wavelength_coverage='arc-bracket')
    fresh=nightly.run_epoch('2026-10-28',project_root=root,stage='log')
    assert fresh['output_dir']!=strict['output_dir']
    assert fresh['wavelength_coverage']=='detector'
    assert json.loads((Path(strict['output_dir'])/'night.json').read_text())['wavelength_coverage']=='arc-bracket'
