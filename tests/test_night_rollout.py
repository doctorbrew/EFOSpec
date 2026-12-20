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
        assert not (root/'efospec').exists()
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
