from types import SimpleNamespace
import json

import numpy as np
import pytest

from efospec.inventory import sha256


@pytest.mark.parametrize('bad', [None, 'setup', 'unbound', 'multiple'])
def test_arc_template_requires_exact_setup_and_bound_single_slit(tmp_path, monkeypatch, bad):
    from efospec import native_calibrations as cal
    from pypeit.wavecalib import WaveCalib
    group=tmp_path/'template';(group/'Calibrations').mkdir(parents=True)
    wave=group/'Calibrations/WaveCalib_test.fits';wave.write_bytes(b'wave')
    (group/'calibration.json').write_text('{}')
    setup=dict(grism='Gr11',filter='Free',slit='slit1.5')
    record=dict(setup=setup,processed_files={str(wave.relative_to(group)):sha256(wave)})
    if bad=='unbound':record['processed_files']={}
    if bad=='multiple':(group/'Calibrations/WaveCalib_second.fits').write_bytes(b'wave')
    monkeypatch.setattr(cal,'load_calibrations',lambda p:dict(record=record))
    fit=object();monkeypatch.setattr(WaveCalib,'from_file',lambda p:SimpleNamespace(
        wv_fits=[fit],arc_spectra=np.arange(20.).reshape(20,1)))
    requested={**setup,'slit':'slit1.0'} if bad=='setup' else setup
    if bad:
        with pytest.raises(ValueError):cal.load_arc_template(group,requested)
    else:
        template,provenance=cal.load_arc_template(group,requested)
        assert template[0] is fit and np.array_equal(template[1],np.arange(20.))
        assert provenance['wavecalib_sha256']==sha256(wave)


def test_standard_transfer_refuses_self_calibration_without_changing_products(tmp_path):
    from efospec.calibration_recovery import check_standard_transfer
    run=tmp_path/'runs/2026-12-07/efospec/nightly/revision/reduction';run.mkdir(parents=True)
    frame=dict(path='/not/read/raw.fits',sha256='a'*64)
    result=dict(raw=frame['path'],sensitivity=dict(standard_raw=frame['path']))
    manifest=dict(night='2026-12-07',standards=[dict(frame=frame,counts={})],results=[result])
    (run/'run.json').write_text(json.dumps(manifest));before=sha256(run/'run.json')
    output=run.parent/'QC/transfer'
    record=check_standard_transfer(run,output)
    assert record['status']=='incomplete' and 'different saved standard' in record['errors'][0]['error']
    assert not record['spectra'] and not record['independent_absolute_flux_validated']
    assert sha256(run/'run.json')==before
