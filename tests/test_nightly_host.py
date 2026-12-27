"""Default host analysis attempts independent workflows and exposes failures."""
import json
from pathlib import Path

import pytest
from efospec import nightly_host, acquisition_catalogues, redshift_run


@pytest.mark.parametrize('catalogue_failure,redshift_partial', [(False,False),(True,False),(False,True)])
def test_independent_attempts_and_complete_only_activation(tmp_path, monkeypatch, catalogue_failure, redshift_partial):
    revision = tmp_path/'runs/2026-11-25/efospec/nightly/revision'
    revision.mkdir(parents=True)
    (revision/'night.json').write_text(json.dumps({'night':'2026-11-25','targets':['ATtest']}))
    calls = []
    def catalogues(night, output, **kwargs):
        calls.append(('catalogues', output))
        assert night == '2026-11-25' and kwargs['targets'] == ['ATtest']
        assert kwargs['project_root'] == tmp_path
        if catalogue_failure: raise ValueError('No acquisition frames')
        return {'status':'complete'}
    def redshifts(night, output, **kwargs):
        calls.append(('redshifts', output))
        assert night == '2026-11-25' and kwargs['project_root'] == tmp_path
        return {'status':'partial' if redshift_partial else 'complete'}
    monkeypatch.setattr(acquisition_catalogues, 'check_acquisition_catalogues', catalogues)
    monkeypatch.setattr(redshift_run, 'measure_night', redshifts)
    monkeypatch.setattr(redshift_run, 'activate_measurements', lambda output, **kw: calls.append(('activate',output)))
    result = nightly_host.run_host_review(revision)
    assert [c[0] for c in calls] == ['catalogues','redshifts'] + ([] if redshift_partial else ['activate'])
    assert result['status'] == ('partial' if catalogue_failure or redshift_partial else 'complete')
    assert json.loads((revision/'host-review.json').read_text()) == result
    old_paths = [p for _,p in calls]
    calls.clear()
    nightly_host.run_host_review(revision)
    assert all(p not in old_paths for _,p in calls)


def test_default_nightly_host_review_finds_offset_only_emission(tmp_path, monkeypatch):
    import numpy as np
    from astropy.io import fits
    from efospec.epoch_report import EpochPage
    from efospec.inventory import sha256
    from efospec.redshift_report import load_redshifts, redshift_cells, redshift_section
    from test_trace_line_search import source_arrays

    root = tmp_path/'runs/2026-12-25/efospec'
    revision = root/'nightly/revision'
    parent = revision/'reduction'
    parent.mkdir(parents=True)
    state = dict(night='2026-12-25', revision='revision', flat_worker=True)
    (revision/'night.json').write_text(json.dumps(state))
    (root/'nightly/current.json').write_text(json.dumps(state))
    raw = parent/'raw.fits'
    fits.PrimaryHDU().writeto(raw)
    frame = dict(path=str(raw), sha256=sha256(raw), role='science')
    (revision/'observing-log.json').write_text(json.dumps(dict(frames=[frame])))
    product = parent/'products/flux.fits'
    product.parent.mkdir()
    product.with_suffix('.asci').write_text('test spectrum')
    product.write_bytes(b'preserved spectrum')
    arrays = source_arrays()
    arrays['data'] = np.roll(arrays['data'], 24, axis=1)
    arrays['sky'] = np.full_like(arrays['data'], 500.)
    images = parent/'images.npz'
    np.savez_compressed(images, **arrays)
    row = dict(raw=str(raw), raw_sha256=sha256(raw), object='SNtest', role='science',
               grism='Gr13', product=str(product), images=str(images), images_sha256=sha256(images),
               wavelength_validated=False, sky_flexure=dict(status='unvalidated'))
    (parent/'run.json').write_text(json.dumps(dict(results=[row])))

    def saved_catalogue(header, directory):
        directory.mkdir(parents=True)
        query = directory/'NED.json'
        query.write_text('{}')
        return dict(status='ok', candidate=None, query_file=str(query), query_sha256=sha256(query))

    monkeypatch.setattr(acquisition_catalogues, 'check_acquisition_catalogues',
                        lambda *args, **kwargs: dict(status='complete'))
    monkeypatch.setattr(redshift_run, 'ned_candidate', saved_catalogue)
    result = nightly_host.run_host_review(revision)
    assert result['status'] == 'complete', result['errors']
    page = EpochPage(root)
    records = load_redshifts(page, parent)
    record = records[raw.name]
    offsets = record['_host_review']['offset_review']
    assert len(offsets['strips']) == 10
    assert offsets['accepted_redshift'] is None and record['spectral']['z'] is None
    assert not record['host_identified']
    assert 'Tentative off-trace emission' in redshift_cells(record)[1]
    assert 'Offset +24 px · tentative z ≈ 0.0240' in redshift_section(page, records)
    figures = record['_host_review']['figures']
    assert {Path(f).suffix for f in figures if 'offset-line-hypothesis' in f} >= {'.pdf', '.jpg'}
    from efospec.night_records import collect
    _, files = collect(revision, 'test')
    assert files['host_search_2Dspec/raw_review.json'] == Path(record['host_review']['path'])
    assert files['host_search_2Dspec/raw_review-spectrum.npz'] == Path(record['_host_review']['arrays'])
    assert all(files['host_search_2Dspec/raw_'+Path(f).name] == Path(f) for f in figures)
