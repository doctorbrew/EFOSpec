import json
from pathlib import Path
import pytest
from efospec.inventory import sha256
from efospec.night_records import collect, verify, resolve_artifact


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
        product.write_bytes(bytes([i]))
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
