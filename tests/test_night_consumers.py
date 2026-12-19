import pytest
from efospec.night_layout import resolve_night, latest_log
from efospec.night_records import selected_night, read
from efospec.night_workflow import run_flat
from efospec.report_assets import export_compat
from efospec.desktop_session import resolve_session
from efospec.inventory import sha256
from efospec.wiserep_pessto import saved_inputs
from efospec.typing_metadata import refresh_report
from test_flat_workflow import project, fake_worker, NIGHT
from test_epoch_report import epoch_page


@pytest.fixture
def flat(project,monkeypatch):
    monkeypatch.setattr('efospec.nightly.run_epoch',fake_worker)
    run_flat(project,NIGHT,stage='all',options={})
    return resolve_night(project,NIGHT)


def test_same_generation(flat,project):
    record=selected_night(flat)
    session=resolve_session(flat.date_root)
    assert session.generation==record['generation']
    assert session.run.parent.name==record['revision']
    index=export_compat(flat,project/'runs/publication/example')
    assert index.name=='index.html' and sha256(index)==sha256(latest_log(flat))
    assert not (flat.date_root/'index.html').exists()
    assert read(index.parent/'nightly/current.json')['revision']==record['revision']
    assert next(index.parent.glob('nightly/*/reduction/products/*.fits')).is_file()
    assert saved_inputs(flat.date_root/'extraction/spectrum.fits')['raw'].endswith('science.fits')
    refresh_report(session.run)
    assert selected_night(flat)['generation']!=session.generation
    with pytest.raises(ValueError,match='generation'):
        session.check_generation()


def test_stale_selection(flat,project):
    session=resolve_session(flat.date_root)
    (session.run/'products/spectrum.fits').write_bytes(b'changed')
    with pytest.raises(ValueError):
        session.check_generation()
    with pytest.raises(ValueError):
        export_compat(flat,project/'runs/publication/stale')


def test_export_location(flat):
    with pytest.raises(ValueError):
        export_compat(flat,flat.date_root/'extra')


def test_staged_campaign_survives_report_refresh(flat,project,epoch_page):
    from test_slack_report import classified_night
    from test_epoch_report import save
    from efospec.spectypus_sync import refresh
    import shutil
    # Saved, externally completed campaign, with the exact staged science bytes.
    _,_,_,campaign,attempt=classified_night.__wrapped__(epoch_page)
    package=export_compat(flat,project/'runs/publication/example').parent
    ascii_path=next(package.glob('nightly/*/reduction/products/*.asci'))
    evidence=campaign/'classification-report-evidence.json'
    data=read(evidence)
    data['records'][0]['source'].update(path=str(ascii_path),source_sha256=sha256(ascii_path),
        reduction_manifest_sha256=sha256(ascii_path.parents[1]/'run.json'))
    trial=read(attempt/'record.json')
    trial['staging']['source_sha256']=sha256(ascii_path)
    save(attempt/'record.json',trial)
    data['records'][0]['runs'][0]['record_sha256']=sha256(attempt/'record.json')
    save(evidence,data)
    summary=read(campaign/'summary.json')
    summary['report']['evidence_sha256']=sha256(evidence)
    save(campaign/'summary.json',summary)
    assert refresh(flat.date_root,campaign)['status']=='updated'
    html=latest_log(flat).read_text()
    assert 'stale classification generation' not in html and 'SN1991T' in html
    ascii_path.write_bytes(b'changed')
    (campaign/'index.html').write_bytes(b'stale')
    summary['report']['sha256']=sha256(campaign/'index.html')
    save(campaign/'summary.json',summary)
    refresh(flat.date_root,campaign)
    html=latest_log(flat).read_text()
    assert 'staged spectrum changed' in html and 'Spectypus log —' not in html


def test_desktop_sees_retained_after_noop(flat,project):
    from test_epoch_report import save
    from efospec.night_workflow import finish
    from efospec.night_publish import night_writer
    from efospec.jobs import Workbench
    session=resolve_session(flat.date_root)
    root=session.run.parents[2]
    rev=root/'nightly/revision-2'
    save(root/'nightly/current.json',dict(night=NIGHT,revision=rev.name))
    state=dict(night=NIGHT,status='complete',output_dir=str(rev),stages={})
    save(rev/'night.json',state)
    save(rev/'observing-log.json',read(session.run.parent/'observing-log.json'))
    save(rev/'reduction/run.json',dict(input_dir=str(project/'data'/NIGHT),results=[],errors=[],skipped=[]))
    with night_writer(flat) as work:
        finish(flat,work,state)
    new=resolve_session(flat.date_root)
    assert new.manifest['results']==session.manifest['results']
    workbench=Workbench(new.run,session=new)
    assert str(session.run) in workbench.worker_command('spectrum.fits','recipe','output')


def test_pending_prevents_both_release_paths(flat,project):
    from efospec.delivery import prepare
    from efospec.wiserep import init_manifest
    from test_epoch_report import save
    from test_wiserep import reviewed
    import shutil
    m,rows=reviewed.__wrapped__(project)
    file=flat.date_root/'extraction'/rows[0]['product']
    shutil.copyfile(project/file.name,file)
    save(flat.date_root/'QC/metadata/pending.json',dict(night=NIGHT,stage='running'))
    rows[0]['product']=str(file)
    save(m,dict(spectra=rows[:1]))
    with pytest.raises(ValueError,match='settled'):
        prepare(m,project/'prepared')
    with pytest.raises(ValueError,match='settled'):
        init_manifest(NIGHT,[file],project/'draft.json')


def test_partial_optional_step_still_allows_valid_products(flat,project,monkeypatch):
    from efospec.night_workflow import rerun
    from efospec.night_publish import night_writer
    from efospec.night_workflow import finish
    from test_epoch_report import save
    session=resolve_session(flat.date_root)
    root=session.run.parents[2]
    acquisition=project/'data'/NIGHT/'field.fits'
    acquisition.write_bytes(b'field')
    field=root/'QC/field.json'
    save(field,dict(raw=str(acquisition),raw_sha256=sha256(acquisition),science_raws=[]))
    save(root/'QC/catalogue-current.json',dict(night=NIGHT,fields={
        str(acquisition):dict(path='QC/field.json',sha256=sha256(field))}))
    with night_writer(flat) as work:
        finish(flat,work,dict(read(session.run.parent/'night.json'),output_dir=str(session.run.parent)))
    monkeypatch.setattr('efospec.nightly_host.run_host_review',lambda *a,**kw:dict(status='partial',errors=['timed out']))
    params=dict(step='acquisition',exposure=acquisition.name)
    plan=rerun(project,NIGHT,**params)
    status=rerun(project,NIGHT,apply=plan['digest'],**params)
    assert status['status']=='partial'
    assert selected_night(flat)['deliverable']
    assert 'timed out' in latest_log(flat).read_text()
