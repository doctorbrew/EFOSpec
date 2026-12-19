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
