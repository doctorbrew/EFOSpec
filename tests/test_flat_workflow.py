import json
from pathlib import Path
import subprocess
import sys
import pytest
from efospec.night_layout import resolve_night, latest_log
from efospec.night_records import read
from efospec.night_workflow import run_flat, rerun
from efospec.inventory import sha256
from test_epoch_report import epoch_page, save

NIGHT='2026-10-28'


@pytest.fixture
def project(epoch_page):
    work,root,product=epoch_page
    p=work/'observer'
    # Keep absolute product references in the fixture's private workspace.
    engine=p/'runs/development'/('engine-'+NIGHT)
    engine.mkdir(parents=True)
    import shutil
    shutil.copytree(root,engine/'runs'/NIGHT/'efospec')
    root=engine/'runs'/NIGHT/'efospec'
    (root/'nightly/current.json').unlink()  # The worker selects its revision on launch.
    revision=root/'nightly/revision-1'
    folder=revision/'reduction'
    product=folder/'products/spectrum.fits'
    from test_night_records import valid_spectrum
    valid_spectrum(product,'SN <test>')
    product.with_suffix('.asci').write_text('science')
    raw=p/'data'/NIGHT/'science.fits'
    raw.parent.mkdir(parents=True)
    raw.write_bytes(b'raw')
    frame=read(revision/'observing-log.json')['frames'][0]
    frame.update(path=str(raw),sha256=sha256(raw))
    save(revision/'observing-log.json',dict(frames=[frame]))
    manifest=read(folder/'run.json')
    manifest['results'][0].update(raw=str(raw),product=str(product),exptime_s=60.)
    manifest.update(errors=[], input_dir=str(raw.parent))
    save(folder/'run.json',manifest)
    save(folder/'style-preview/FitSpectrum_target.json',dict(product=str(product),
        input_sha256={str(product):sha256(product)},outputs=[]))
    return p


def fake_worker(night,project_root,worker,stage='all',**kwargs):
    assert worker
    revision=project_root/'runs'/night/'efospec/nightly/revision-1'
    save(revision.parent/'current.json',dict(night=night,revision=revision.name))
    return dict(read(revision/'night.json'), output_dir=str(revision))


def test_stages_and_refresh(project,monkeypatch):
    monkeypatch.setattr('efospec.nightly.run_epoch',fake_worker)
    for stage in ['log','reduce','report']:
        state=run_flat(project,NIGHT,stage=stage,options={})
    assert state['status']=='partial'
    layout=resolve_night(project,NIGHT)
    assert latest_log(layout)==Path(state['daily_log'])
    before={p:sha256(p) for p in project.rglob('*') if p.is_file()}
    cmd=[sys.executable,'-m','efospec','rerun',NIGHT,'--project-root',str(project),'--step','report']
    preview=json.loads(subprocess.check_output(cmd))
    assert {p:sha256(p) for p in project.rglob('*') if p.is_file()}==before
    (project/'data'/NIGHT/'science.fits').unlink()
    state=rerun(project,NIGHT,step='report',apply=preview['digest'])
    assert 'unavailable' in latest_log(layout).read_text()
    with pytest.raises(ValueError,match='changed'):
        rerun(project,NIGHT,step='report',apply=preview['digest'])
    assert len(list(layout.date_root.glob('history/*/NightlyLog-*.html')))==2


def test_changed_product_blocks_apply(project,monkeypatch):
    monkeypatch.setattr('efospec.nightly.run_epoch',fake_worker)
    run_flat(project,NIGHT,stage='all',options={})
    preview=rerun(project,NIGHT,step='extraction',exposure='science.fits')
    assert preview['affected']==['science.fits']
    (project/'runs'/NIGHT/'extraction/spectrum.fits').write_bytes(b'bad')
    with pytest.raises(ValueError,match='Changed'):
        rerun(project,NIGHT,step='extraction',exposure='science.fits',apply=preview['digest'])


def test_saved_diagnostics_are_visible(project,monkeypatch):
    monkeypatch.setattr('efospec.nightly.run_epoch',fake_worker)
    folder=next(project.glob('runs/development/*/runs/*/efospec/nightly/*/reduction'))
    source=folder/'wavelength-review/exposures/science'
    for name in ('calibration/wavelength-diagnostics/arc-identification.jpg',
                 'sky-check.json','response.json','native/cosmic-mask.npz'):
        path=source/name
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(b'example')
    run_flat(project,NIGHT,stage='all',options={})
    root=project/'runs'/NIGHT
    for name in ('wavelength_calib/science_arc-identification.jpg',
                 'wavelength_calib/science_sky-check.json','flux_calib/science_response.json',
                 'QC/pypeit/science_cosmic-mask.npz'):
        assert (root/name).is_file()


def test_supervisor_publishes_one_final_transcript(project,monkeypatch):
    from efospec.night_workflow import finalize_transcript
    monkeypatch.setattr('efospec.nightly.run_epoch',fake_worker)
    receipt=project/'runs/development/test.receipt'
    transcript=receipt.with_suffix('.log')
    monkeypatch.setenv('EFOSPEC_FLAT_RECEIPT',str(receipt))
    state=run_flat(project,NIGHT,stage='all',options={})
    revision=Path(state['output_dir'])
    (revision/'logs').mkdir()
    save(revision/'night.json',state)
    transcript.write_text('final line')
    assert not list((project/'runs'/NIGHT).glob('*.html'))
    result=finalize_transcript(project,NIGHT,receipt,transcript)
    assert Path(result['daily_log']).exists()
    assert not receipt.exists()
    assert (project/'runs'/NIGHT/'QC/logs/test.log').read_text()=='final line'
    assert len(list((project/'runs'/NIGHT/'history').glob('*/NightlyLog-*.html')))==1


def test_catalogue_and_host_products(project,monkeypatch):
    from efospec.night_records import collect
    from efospec.rerun_plan import plan_rerun
    revision=next(project.glob('runs/development/*/runs/*/efospec/nightly/revision-1'))
    root=revision.parents[1]
    raw=project/'data'/NIGHT/'field.fits'
    raw.write_bytes(b'field')
    field=root/'QC/acquisition/field.json'
    jpg=field.with_suffix('.jpg')
    field.parent.mkdir(parents=True)
    jpg.write_bytes(b'overlay')
    save(field,dict(raw=str(raw),raw_sha256=sha256(raw),figures_sha256={str(jpg):sha256(jpg)}))
    save(root/'QC/catalogue-current.json',dict(night=NIGHT,fields={
        str(raw):dict(path=str(field.relative_to(root)),sha256=sha256(field))}))
    save(root/'QC/redshift-current.json',dict(night=NIGHT))
    directory=revision/'QC/redshifts'
    packet=directory/'redshift.json'
    save(packet,{})
    evidence={}
    for name in ('spectral.npz','line.pdf','aperture.npz'):
        p=directory/name
        p.write_bytes(name.encode())
        evidence[name]=str(p)
    def host(*a,**kw):
        return {'science.fits':dict(raw=str(raw.with_name('science.fits')),product='spectrum.fits',
            ned={'status':'no_match'},record_path=str(packet),diagnostic_arrays=evidence['spectral.npz'],
            diagnostic_arrays_sha256=sha256(directory/'spectral.npz'),
            figures={evidence['line.pdf']:sha256(directory/'line.pdf')},
            aperture_diagnostics={evidence['aperture.npz']:sha256(directory/'aperture.npz')})}
    monkeypatch.setattr('efospec.redshift_report.load_redshifts',host)
    record,files=collect(revision,'g')
    assert 'host_search_2Dspec/science_line.pdf' in files
    assert 'acquisition_NEDCrossmatch/field_field.jpg' in files
    plan=plan_rerun(record,step='flux',exposure='science.fits')
    assert 'host/science.fits' in plan['jobs']
    assert 'acquisition/field.fits' in plan['retain']
    raw.write_bytes(b'new')
    with pytest.raises(ValueError,match='Acquisition'):
        collect(revision,'g')
    field.write_text('{}')
    with pytest.raises(ValueError,match='Evidence'):
        collect(revision,'g')


def test_apply_night_step_and_preserve_unselected_files(project,monkeypatch):
    monkeypatch.setattr('efospec.nightly.run_epoch',fake_worker)
    run_flat(project,NIGHT,stage='all',options={})
    layout=resolve_night(project,NIGHT)
    first=read(layout.current)
    exposed=layout.date_root/'extraction/spectrum.fits'
    before=sha256(exposed)
    preview=rerun(project,NIGHT,step='extraction',exposure='science.fits')
    update=rerun(project,NIGHT,step='extraction',exposure='science.fits',apply=preview['digest'])
    assert update['generation']!=first['generation']
    assert before==sha256(exposed)
    assert read(layout.current)['parent']==first['generation']
