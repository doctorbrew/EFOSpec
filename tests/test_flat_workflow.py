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
    revision=root/'nightly/revision-1'
    folder=revision/'reduction'
    product=folder/'products/spectrum.fits'
    product.with_suffix('.asci').write_text('science')
    raw=p/'data'/NIGHT/'science.fits'
    raw.parent.mkdir(parents=True)
    raw.write_bytes(b'raw')
    frame=read(revision/'observing-log.json')['frames'][0]
    frame.update(path=str(raw),sha256=sha256(raw))
    save(revision/'observing-log.json',dict(frames=[frame]))
    manifest=read(folder/'run.json')
    manifest['results'][0].update(raw=str(raw),product=str(product))
    manifest.update(errors=[], input_dir=str(raw.parent))
    save(folder/'run.json',manifest)
    save(folder/'style-preview/FitSpectrum_target.json',dict(product=str(product),
        input_sha256={str(product):sha256(product)},outputs=[]))
    return p


def fake_worker(night,project_root,stage,worker,**kwargs):
    assert worker
    revision=project_root/'runs'/night/'efospec/nightly/revision-1'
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
