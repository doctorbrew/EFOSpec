from pathlib import Path
import subprocess
import sys
import pytest
from efospec import nightly
from efospec.cleanup import cleanup_night
from efospec.night_layout import latest_log,resolve_night
from efospec.night_records import read
from test_pypeit_adapter import write_raw
from test_nightly import worker

NIGHT='2026-10-28'


@pytest.fixture
def fresh(tmp_path,monkeypatch):
    folder=tmp_path/'data'/NIGHT
    folder.mkdir(parents=True)
    write_raw(folder,'science.fits',**{'DATE-OBS':'2026-10-29T02:00:00','OBJECT':'SNtest'})
    monkeypatch.setattr(nightly,'_host_review',lambda *a: {'status':'complete'})
    monkeypatch.setattr(nightly,'_lightcurves',lambda *a: {'status':'complete'})
    return tmp_path


@pytest.mark.parametrize('legacy',[True,False])
def test_routing(fresh,monkeypatch,legacy):
    root=fresh/'runs'/NIGHT
    (root/('efospec' if legacy else 'pyraf')).mkdir(parents=True)
    worker(monkeypatch)
    state=nightly.run_epoch(NIGHT,project_root=fresh)
    layout=resolve_night(fresh,NIGHT)
    assert latest_log(layout)==Path(state['daily_log'])
    if legacy:
        assert layout.mode=='legacy'
    else:
        assert layout.mode=='flat'
        assert latest_log(layout).name.startswith('NightlyLog_')
        assert '../'+latest_log(layout).name in (root/'efospec/index.html').read_text()
        with pytest.raises(ValueError,match='flat'):
            cleanup_night(NIGHT,fresh,apply=True)


def test_failed_worker(fresh,monkeypatch):
    worker(monkeypatch,crash=True)
    state=nightly.run_epoch(NIGHT,project_root=fresh)
    assert state['status']=='failed'
    layout=resolve_night(fresh,NIGHT)
    assert layout.mode=='flat' and not read(layout.current)['deliverable']
    assert 'failed' in latest_log(layout).read_text().lower()


def test_supervised_log_stage(fresh):
    cmd=[sys.executable,'-m','efospec','night',NIGHT,'--stage','log','--project-root',str(fresh)]
    result=subprocess.run(cmd,capture_output=True,text=True)
    assert result.returncode==0,result.stderr
    layout=resolve_night(fresh,NIGHT)
    assert layout.mode=='flat' and not (layout.date_root/'efospec').exists()
    assert read(layout.date_root/'QC/metadata/pending.json')['stage']=='log'


def test_shared_arc_selection_and_review_flags(tmp_path):
    from efospec.night_records import collect
    from efospec.inventory import sha256
    from efospec.rerun_plan import plan_rerun
    from test_epoch_report import save
    root=tmp_path/'runs'/NIGHT/'efospec'
    revision=root/'nightly/rev'
    run=revision/'reduction'
    (run/'products').mkdir(parents=True)
    frames,rows=[],[]
    arc=tmp_path/'shared.fits'
    arc.write_bytes(b'arc')
    frames.append(dict(path=str(arc),sha256=sha256(arc),role='arc'))
    for i in [1,2]:
        raw=tmp_path/f'{i}.fits'
        raw.write_bytes(bytes([i]))
        frames.append(dict(path=str(raw),sha256=sha256(raw),role='science'))
        product=run/'products'/raw.name
        product.write_bytes(b'calibrated')
        product.with_suffix('.asci').write_text('1 2')
        rows.append(dict(raw=str(raw),role='science',product=str(product),
                         calibration=dict(raw_inputs={str(arc):sha256(arc)})))
    save(revision/'night.json',dict(night=NIGHT))
    save(revision/'observing-log.json',dict(frames=frames))
    save(run/'run.json',dict(results=rows))
    record,_=collect(revision,'g')
    plan=plan_rerun(record,step='wavelength',calibration=arc.name)
    assert set(plan['affected'])=={'1.fits','2.fits'}
    assert 'classification/2.fits' in plan['review']
    assert 'wavelength/1.fits' in plan['jobs']
    assert plan_rerun(record,step='wavelength',exposure='1.fits')['affected']==['1.fits']
    arc.write_bytes(b'changed')
    with pytest.raises(ValueError,match='arc'):
        collect(revision,'g2')


def test_scoped_host_refresh_preserves_other_targets(tmp_path,monkeypatch):
    from efospec import redshift_report
    from efospec.epoch_report import EpochPage
    from efospec.inventory import sha256
    from test_epoch_report import save
    root=tmp_path/'runs'/NIGHT/'efospec'
    parent=root/'nightly/r/reduction'
    save(parent/'run.json',{})
    common=dict(night=NIGHT,status='complete',parent_run_sha256={str(parent/'run.json'):sha256(parent/'run.json')})
    old=root/'QC/original/redshifts.json'
    new=root/'QC/updated/redshifts.json'
    save(old,dict(common,results=[dict(raw='a'),dict(raw='b')]))
    save(new,dict(common,results=[dict(raw='b')],raw_names=['b'],
                  previous=dict(path=str(old.relative_to(root)),sha256=sha256(old))))
    save(root/'QC/redshift-current.json',dict(night=NIGHT,path=str(new.relative_to(root)),sha256=sha256(new)))
    def records(page,path,manifest,selected_raws=None):
        return {row['raw']:path for row in manifest['results']
                if selected_raws is None or row['raw'] in selected_raws}
    monkeypatch.setattr(redshift_report,'_read_redshift_records',records)
    assert redshift_report.load_redshifts(EpochPage(root), parent)==dict(a=old,b=new)
    old.write_bytes(b'changed')
    with pytest.raises(ValueError):
        redshift_report.load_redshifts(EpochPage(root),parent)


def test_failed_exposure_keeps_original_diagnostic(fresh,monkeypatch):
    worker(monkeypatch,partial=True)
    invoke=nightly._invoke
    def save_evidence(args,output,log_name):
        code=invoke(args,output,log_name)
        if args[0]=='reduce-daily':
            directory=output/'reduction/wavelength-review/exposures/science'
            directory.mkdir(parents=True)
            (directory/'execution.log').write_text('wavelength check rejected')
            for size in ('window-half-150','window-half-200'):
                (directory/size).mkdir()
                (directory/size/'sky-check.json').write_text(size)
        return code
    monkeypatch.setattr(nightly,'_invoke',save_evidence)
    state=nightly.run_epoch(NIGHT,project_root=fresh)
    assert state['status']=='partial'
    assert (fresh/'runs'/NIGHT/'QC/logs/science_execution.log').read_text()=='wavelength check rejected'
    for size in ('window-half-150','window-half-200'):
        assert (fresh/'runs'/NIGHT/'wavelength_calib'/f'science_{size}_sky-check.json').read_text()==size


def test_killed_worker_cannot_restore_an_earlier_success(fresh,monkeypatch):
    from test_epoch_report import save
    worker(monkeypatch)
    nightly.run_epoch(NIGHT,project_root=fresh)
    layout=resolve_night(fresh,NIGHT)
    assert read(layout.current)['deliverable']
    def killed(args,output,log):
        save(output/'reduction/run.json',dict(execution_status='running',results=[],errors=[],skipped=[]))
        return 2
    monkeypatch.setattr(nightly,'_invoke',killed)
    state=nightly.run_epoch(NIGHT,project_root=fresh,rerun_all=True)
    assert state['status']=='failed'
    assert not read(layout.current)['deliverable']
    assert read(layout.current)['outcomes']['extraction/science.fits']['status']=='errors'


def test_pending_interrupted_attempt_blocks_new_attempt(fresh,monkeypatch):
    from test_epoch_report import save
    marker=fresh/'runs'/NIGHT/'QC/metadata/pending.json'
    initial=dict(night=NIGHT,stage='running',plan={'affected':['A']})
    save(marker,initial)
    worker(monkeypatch)
    with pytest.raises(ValueError,match='Unfinished'):
        nightly.run_epoch(NIGHT,project_root=fresh)
    assert read(marker)==initial


def test_typo_retries_and_preserves_existing_selection(fresh,monkeypatch):
    from efospec.night_records import selected_night
    worker(monkeypatch)
    for existing in (False,True):
        with pytest.raises(ValueError,match='no usable'):
            nightly.run_epoch(NIGHT,project_root=fresh,stage='log',targets=['typo'])
        layout=resolve_night(fresh,NIGHT)
        if existing:
            assert selected_night(layout)['generation']==first['generation']
        else:
            assert layout.mode=='new'
            first=nightly.run_epoch(NIGHT,project_root=fresh)
    assert nightly.run_epoch(NIGHT,project_root=fresh,stage='log')['status']=='prepared'


def test_correct_inventory_and_restart(fresh):
    nightly.run_epoch(NIGHT,project_root=fresh,stage='log')
    write_raw(fresh/'data'/NIGHT,'extra.fits',**{'DATE-OBS':'2026-10-29T04:00:00','OBJECT':'SN2'})
    with pytest.raises(ValueError,match='inputs changed'):
        nightly.run_epoch(NIGHT,project_root=fresh,stage='reduce')
    assert nightly.run_epoch(NIGHT,project_root=fresh,stage='log')['selected_exposures']==2


@pytest.mark.parametrize('partial',[False,True])
def test_refresh_displays_result(fresh,monkeypatch,partial):
    worker(monkeypatch)
    if partial:
        monkeypatch.setattr(nightly,'_host_review',lambda *a: dict(status='partial',errors=['Missing acquisitions']))
    state=nightly.run_epoch(NIGHT,project_root=fresh)
    result=subprocess.run([sys.executable,'-m','efospec','night',NIGHT,'--stage','report',
                           '--project-root',str(fresh)],capture_output=True,text=True)
    view=result.stdout+result.stderr
    assert result.returncode==int(partial),view
    layout=resolve_night(fresh,NIGHT)
    assert read(layout.current)['science_selection']==state['generation']
    assert str(latest_log(layout)) in view and read(layout.current)['generation'] in view
    assert ('Result: Partial' if partial else 'Result: Complete') in view
    if partial:
        assert 'Missing acquisitions' in view


def test_recover_stale_log(fresh):
    import os
    from efospec.night_recovery import recover_night
    from efospec.night_publish import atomic,encode,PENDING
    state=nightly.run_epoch(NIGHT,project_root=fresh,stage='log')
    root=Path(state['output_dir']).parent
    pending=fresh/'runs'/NIGHT/PENDING
    atomic(pending,encode(dict(night=NIGHT,stage='running',parent=None)))
    (root/'.running').write_text(str(os.getpid()))
    with pytest.raises(ValueError,match='active'):
        recover_night(fresh,NIGHT)
    (root/'.running').write_text('99999999')
    plan=recover_night(fresh,NIGHT)
    assert plan['action']=='abandon-preflight' and pending.exists()
    with pytest.raises(ValueError,match='preview'):
        recover_night(fresh,NIGHT,apply='stale')
    recover_night(fresh,NIGHT,apply=plan['digest'])
    assert not pending.exists() and not (root/'.running').exists()
    assert Path(state['output_dir']).exists()
    nightly.run_epoch(NIGHT,project_root=fresh,stage='log')


def test_record_interruption_over_success(fresh,monkeypatch):
    from efospec.night_recovery import recover_night
    from efospec.night_records import selected_night
    worker(monkeypatch)
    nightly.run_epoch(NIGHT,project_root=fresh)
    def interrupt(*args):
        raise KeyboardInterrupt
    monkeypatch.setattr(nightly,'_invoke',interrupt)
    with pytest.raises(KeyboardInterrupt):
        nightly.run_epoch(NIGHT,project_root=fresh,rerun_all=True)
    plan=recover_night(fresh,NIGHT)
    assert plan['action']=='record-failure'
    result=recover_night(fresh,NIGHT,apply=plan['digest'])
    assert result['status']=='failed'
    assert not selected_night(resolve_night(fresh,NIGHT))['deliverable']


def test_resume_failed_publication(fresh,monkeypatch):
    from efospec import night_workflow
    from efospec.night_recovery import recover_night
    worker(monkeypatch)
    with monkeypatch.context() as m:
        def full(*args):
            raise OSError('disk full')
        m.setattr(night_workflow,'publish',full)
        with pytest.raises(OSError):
            nightly.run_epoch(NIGHT,project_root=fresh)
    plan=recover_night(fresh,NIGHT)
    assert plan['action']=='publish'
    result=recover_night(fresh,NIGHT,apply=plan['digest'])
    assert latest_log(resolve_night(fresh,NIGHT))==Path(result['daily_log'])


def test_initial_commit_interruption_can_be_republished(fresh,monkeypatch):
    from efospec import night_publish
    from efospec.night_recovery import recover_night
    from efospec.night_records import selected_night
    worker(monkeypatch)
    current=fresh/'runs'/NIGHT/night_publish.CURRENT
    replace=night_publish.os.replace
    def interrupt(src,dst):
        if dst==current:
            raise OSError('stopped before commit')
        return replace(src,dst)
    with monkeypatch.context() as m:
        m.setattr(night_publish.os,'replace',interrupt)
        with pytest.raises(OSError):
            nightly.run_epoch(NIGHT,project_root=fresh)
    plan=recover_night(fresh,NIGHT)
    assert plan['action']=='publish'
    recover_night(fresh,NIGHT,apply=plan['digest'])
    layout=resolve_night(fresh,NIGHT)
    assert selected_night(layout)['status']=='complete'
    assert 'manual_pessto.html' in latest_log(layout).read_text()
    (layout.date_root/'efospec/index.html').write_text('external change')
    with pytest.raises(ValueError,match='index'):
        selected_night(layout)


def test_resume_after_reduction_and_verify_pointer(fresh,monkeypatch):
    from efospec.night_recovery import recover_night
    from efospec.night_publish import atomic,encode
    worker(monkeypatch)
    nightly.run_epoch(NIGHT,stage='log',project_root=fresh)
    result=nightly.run_epoch(NIGHT,stage='reduce',project_root=fresh)
    plan=recover_night(fresh,NIGHT)
    assert plan['action']=='resume-report'
    pointer=Path(result['output_dir']).parent/'current.json'
    original=pointer.read_bytes()
    atomic(pointer,encode(dict(night=NIGHT,revision='wrong')))
    with pytest.raises(ValueError,match='pointer changed'):
        recover_night(fresh,NIGHT,apply=plan['digest'])
    atomic(pointer,original)
    assert '--stage report' in recover_night(fresh,NIGHT,apply=plan['digest'])['next']
    assert nightly.run_epoch(NIGHT,stage='report',project_root=fresh)['status']=='complete'


def test_reusing_all_spectra_preserves_partial_host_review(fresh,monkeypatch):
    from efospec.night_publish import atomic,encode
    worker(monkeypatch)
    reason='No matching acquisition'
    monkeypatch.setattr(nightly,'_host_review',lambda *a: dict(status='partial',errors=[reason]))
    first=nightly.run_epoch(NIGHT,project_root=fresh,flux_calibration='archive')
    def reuse(args,output,log):
        assert args[0]=='reduce-rapid'
        plan=read(output/'incremental-plan.json')
        assert len(plan['reuse'])==1 and not plan['process']
        atomic(output/'reduction/run.json',encode(dict(execution_status='complete',results=[],
               errors=[],skipped=[],reused_exposures=plan['reuse'])))
        return 0
    monkeypatch.setattr(nightly,'_invoke',reuse)
    monkeypatch.setattr(nightly,'_host_review',lambda *a: pytest.fail('must not launch host worker'))
    again=nightly.run_epoch(NIGHT,project_root=fresh,flux_calibration='archive')
    assert first['status']==again['status']=='partial'
    assert again['stages']['report']['host_review']['errors']==[reason]
    assert reason in Path(again['daily_log']).read_text()


def test_interrupted_inventory_cannot_be_redirected_to_older_worker(fresh,monkeypatch):
    from efospec.night_recovery import recover_night
    from efospec.night_publish import atomic,encode
    worker(monkeypatch)
    first=nightly.run_epoch(NIGHT,project_root=fresh)
    root=Path(first['output_dir']).parent
    original=(root/'current.json').read_bytes()
    def interrupt(*args):
        raise KeyboardInterrupt
    monkeypatch.setattr(nightly,'_log',interrupt)
    with pytest.raises(KeyboardInterrupt):
        nightly.run_epoch(NIGHT,project_root=fresh)
    interrupted=read(root/'current.json')
    atomic(root/'current.json',original)
    with pytest.raises(ValueError,match='pointer changed'):
        recover_night(fresh,NIGHT)
    atomic(root/'current.json',encode(interrupted))
    plan=recover_night(fresh,NIGHT)
    recover_night(fresh,NIGHT,apply=plan['digest'])
    assert read(root/'current.json')['revision']==Path(first['output_dir']).name
