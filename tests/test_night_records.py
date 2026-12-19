import json
from pathlib import Path
import pytest
from efospec.inventory import sha256
from efospec.night_records import collect, verify, resolve_artifact


def valid_spectrum(path,name):
    from astropy.io import fits
    from astropy.time import Time
    import numpy as np
    header=fits.Header(dict(OBJECT=name,INSTRUME='EFOSC',FILETYPE=22208,WAVEMED='air',
        SPECSYS='TOPOCENT',CTYPE1='LINEAR',CUNIT1='Angstrom',CRVAL1=4000.,
        CRPIX1=1.,CDELT1=5.5,BUNIT='erg / (s cm2 Angstrom)',EXPTIME=60.,
        RA=10.,DEC=-20.,GRISM='Gr13',FILTER='Free',SLIT='slit1.0',QUALITY='Rapid'))
    header['DATE-OBS']='2026-10-29T02:00:00'
    header['MJD-OBS']=Time(header['DATE-OBS']).mjd
    fits.HDUList([fits.PrimaryHDU(np.ones((4,1,5)),header),
                  fits.ImageHDU(np.ones((4,5),dtype=np.uint8),name='VALID')]).writeto(path,overwrite=True)


@pytest.fixture
def revision(tmp_path):
    rev = tmp_path/'nightly/r1'
    folder = rev/'reduction'
    (folder/'products').mkdir(parents=True)
    results, frames = [], []
    for i in [1, 2]:
        raw = tmp_path/f'raw{i}.fits'
        raw.write_bytes(bytes([i]))
        product = folder/'products'/f'tSN2026aadx_20261029_Gr11_Free_slit1.5_{i}_f.fits'
        valid_spectrum(product,'SN2026aadx')
        product.with_suffix('.asci').write_text(str(i))
        response = folder/f'exposures/{raw.stem}/response.fits'
        response.parent.mkdir(parents=True)
        response.write_bytes(bytes([i]))
        results.append(dict(raw=str(raw), object='SN2026aadx', raw_sha256=sha256(raw),
                            product=str(product), sensitivity=dict(path=str(response), sha256=sha256(response))))
        frames.append(dict(path=str(raw), sha256=sha256(raw)))
    (rev/'night.json').write_text(json.dumps(dict(night='2026-10-29')))
    (rev/'observing-log.json').write_text(json.dumps(dict(frames=frames)))
    (folder/'run.json').write_text(json.dumps(dict(results=results)))
    return rev


def test_bulk_selection(revision):
    record, files = collect(revision, 'g1')
    assert {p for p in files if p.startswith('extraction/') and p.endswith('.fits')} == {
        'extraction/tSN2026aadx_20261029_Gr11_Free_slit1.5_1_f.fits',
        'extraction/tSN2026aadx_20261029_Gr11_Free_slit1.5_2_f.fits'}
    assert len([p for p in files if p.startswith('flux_calib/') and p.endswith('response.fits')]) == 2
    assert all(p.count('/') == (2 if p.startswith('QC/') else 1) for p in files)
    verify(record, files)
    files[next(iter(files))].write_bytes(b'changed')
    with pytest.raises(ValueError):
        verify(record, files)


def test_wrong_raw(revision):
    (revision.parents[1]/'raw1.fits').write_bytes(b'bad')
    with pytest.raises(ValueError):
        collect(revision, 'g1')


def test_conflicting_names(revision):
    path = revision/'reduction/run.json'
    r = json.loads(path.read_text())
    a,b = r['results']
    b['product'] = a['product']
    path.write_text(json.dumps(r))
    with pytest.raises(ValueError):
        collect(revision, 'g1')


def test_corrupt_fits_excluded_from_bulk(revision):
    product=next((revision/'reduction/products').glob('*.fits'))
    product.write_bytes(b'corrupt')
    record,files=collect(revision,'g')
    assert 'QC/diagnostics/'+product.name in files
    assert 'extraction/'+product.name not in files


def test_response_versions_for_unchanged_target(revision):
    folder=revision/'reduction'
    run=json.loads((folder/'run.json').read_text())
    for i,row in enumerate(run['results']):
        row['sensitivity']['standard_raw']=str(revision.parents[1]/'S.fits')
    (folder/'run.json').write_text(json.dumps(run))
    record,files=collect(revision,'g')
    assert len({sha256(path) for name,path in files.items() if name.startswith('flux_calib/')})==2


def test_oxygen_trial_stays_out_of_delivery_even_when_parent_is_eligible(revision):
    path = revision/'reduction/run.json'
    run = json.loads(path.read_text())
    row = run['results'][0]
    trial = revision/'reduction/oxygen-trial.fits'
    trial.write_bytes(b'object wavelength trial')
    check = trial.with_name('oxygen-check.json')
    check.write_text('{}')
    row['oxygen_review'] = dict(parent_sha256=sha256(Path(row['product'])), raw_sha256=row['raw_sha256'],
        path=str(check), sha256=sha256(check), trial=dict(path=str(trial), sha256=sha256(trial)))
    path.write_text(json.dumps(run))
    record, files = collect(revision, 'g')
    name = 'wavelength_calib/raw1_oxygen-trial.fits'
    assert files[name] == trial
    assert 'flux/raw1.fits' in record['deliverable']
    assert all(name not in record['artifacts'][job]['files'] for job in record['deliverable'])
    assert record['dependencies']['oxygen/raw1.fits'] == ['flux/raw1.fits']
    trial.write_bytes(b'changed')
    with pytest.raises(ValueError, match='Changed O2'):
        collect(revision, 'next')
