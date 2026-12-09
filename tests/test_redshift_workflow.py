"""Exercise redshift workflow status, input provenance and promotion rollback.

Numerical extraction/fitting and figure rendering have separate tests. These
checks supply deterministic fit outcomes at those boundaries and use real
files/hashes to test what may enter the nightly report.
"""
import json
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from astropy.io import fits

from efospec import redshift_run as workflow
from efospec.inventory import sha256
from efospec.paths import efospec_root

NIGHT = '2026-12-03'


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value))


@pytest.fixture
def night(tmp_path, monkeypatch):
    root = efospec_root(tmp_path, NIGHT)
    parent = root/'nightly/rev/reduction'
    save(root/'nightly/current.json', dict(night=NIGHT, revision='rev'))
    raw = tmp_path/'science.fits'
    fits.PrimaryHDU(header=fits.Header({'RA': 10., 'DEC': 20.})).writeto(raw)
    images = tmp_path/'images.npz'
    np.savez(images, data=np.ones((10, 10)), raw_x_origin=120)
    product = tmp_path/'science.asci'; product.write_text('5000 1 0.1\n')
    result = dict(object='SNtest', role='science', grism='Gr13', raw=str(raw),
                  raw_sha256=sha256(raw), images=str(images), images_sha256=sha256(images),
                  product=str(product), sky_flexure={'held_out_6363_pass': True})
    run = dict(night=NIGHT, results=[result], errors=[])
    save(parent/'run.json', run)
    save(parent/'inputs.json', {'frames': [dict(path=str(raw), role='science',
        sha256=sha256(raw), metadata={'OBJECT': 'SNtest'})]})
    packet = dict(wave_vacuum=np.arange(10.)+5000, counts=np.ones(10), sigma=np.ones(10), aperture_radius_pixels=20.)
    state = SimpleNamespace(fit=dict(z=.03, status='candidate', solutions=[{'z_error': .001}]),
                            spatial=True, extracted=[], reviews=[])
    def extract(arrays, **kwargs):
        state.extracted.append(arrays)
        return packet
    monkeypatch.setattr('efospec.trace_line_search.extract_2d_line_spectrum', extract)
    monkeypatch.setattr('efospec.trace_line_search.measure_redshift', lambda *a, **k: deepcopy(state.fit))
    monkeypatch.setattr('efospec.trace_line_search.spatial_line_check', lambda *a: {'passed': state.spatial})
    monkeypatch.setattr(workflow, 'heliocentric', lambda z, h, e: {'z_heliocentric': z+.0001})
    monkeypatch.setattr(workflow, 'ned_candidate', lambda *a: {'status': 'ok', 'candidate': {'z': .9}})
    monkeypatch.setattr('efospec.trace_line_search.add_complex_candidate', lambda s, *a: s)
    monkeypatch.setattr('efospec.host_comparison.run_comparison', lambda *a: {'status': 'not_localized'})
    monkeypatch.setattr('efospec.redshift_plots.plot_redshift', lambda *a: {})
    monkeypatch.setattr('efospec.host_line_review.save_review', lambda record,*a: state.reviews.append(deepcopy(record['spectral'])))
    return SimpleNamespace(root=root, parent=parent, raw=raw, images=images,
                           result=result, run=run, project=tmp_path, state=state,
                           output=root/'QC/redshift-test')


def measure(night):
    save(night.parent/'run.json', night.run)
    return workflow.measure_night(NIGHT, night.output, project_root=night.project)


@pytest.mark.parametrize('validated,spatial,status', [
    (True, True, 'candidate'), (False, True, 'provisional_wavelength'),
    (True, False, 'spatially_inconsistent'),
])
def test_measurement_preserves_independent_evidence_and_quality_gates(night, validated, spatial, status):
    night.result['sky_flexure']['held_out_6363_pass'] = validated
    night.state.spatial = spatial
    original = {p: sha256(p) for p in (night.raw, night.images)}
    result = measure(night)
    assert result['status'] == 'complete' and result['errors'] == []
    item = result['results'][0]; record = json.loads(Path(item['path']).read_text())
    assert item['sha256'] == sha256(Path(item['path']))
    assert record['spectral']['status'] == status
    assert len(night.state.reviews)==1 and night.state.reviews[0]==record['spectral']
    assert record['spectral']['z'] == (.03 if spatial else None)
    assert record['ned']['candidate']['z'] == .9
    assert record['host_identified'] is False
    origin=record['host_origin']
    assert sha256(Path(origin['path']))==origin['sha256']
    assert json.loads(Path(origin['path']).read_text())['physical_origin']=='unconfirmed'
    assert record['spectral']['wavelength_systematic_error'] is None
    assert record['diagnostic_arrays_sha256'] == sha256(Path(record['diagnostic_arrays']))
    assert result['parent_run_sha256'] == {str(night.parent/'run.json'): sha256(night.parent/'run.json')}
    assert {p: sha256(p) for p in original} == original


def test_review_counts_keep_raw_origin_and_unvalidated_policy(night):
    row = night.result
    row.update(setup={'grism': 'Gr13'}, product_sha256={
        row['images']: row['images_sha256'], row['product']: sha256(Path(row['product']))})
    row['sky_flexure'] = {'held_out_6363_pass': False}
    night.run.update(results=[], review_counts=[row])
    result = measure(night)
    record = json.loads(Path(result['results'][0]['path']).read_text())
    assert record['evidence_kind'] == 'review_counts'
    assert record['spectral']['wavelength_acceptance_policy'] == 'raw-arc-only'
    assert night.state.extracted[0]['spatial_origin'] == 21


@pytest.mark.parametrize('changed', ['raw', 'images'])
def test_changed_input_produces_error_evidence_without_measurement(night, changed):
    getattr(night, changed).write_bytes(b'changed')
    result = measure(night)
    assert result['status'] == 'partial' and not result['results']
    assert 'changed' in result['errors'][0]['error']
    assert (night.output/'science/error.log').is_file()
    assert night.state.extracted == []


def test_failed_reduction_is_catalogue_only_not_a_line_nondetection(night):
    night.run.update(results=[], errors=[dict(path=str(night.raw), error='Trace failed')])
    result = measure(night)
    record = json.loads(Path(result['results'][0]['path']).read_text())
    assert record['evidence_kind'] == 'catalogue_only'
    assert record['spectral'] == dict(status='reduction_unavailable', z=None,
                                     wavelength_validated=False, reason='Trace failed')
    assert night.state.extracted == []


def test_changed_catalogue_only_raw_remains_partial(night):
    night.run.update(results=[], errors=[dict(path=str(night.raw), error='Trace failed')])
    night.raw.write_bytes(b'changed')
    result = measure(night)
    assert result['status'] == 'partial' and not result['results']


def rescue(night, parent_hash):
    folder = night.root/'rescue/rev'
    save(folder/'run.json', dict(night=NIGHT, parent_sha256=parent_hash, results=[]))
    save(night.root/'rescue/current.json', dict(night=NIGHT, path='rescue/rev',
                                             run_sha256=sha256(folder/'run.json')))
    return folder


def test_old_automatic_rescue_is_excluded_but_explicit_mismatch_rejected(night):
    folder = rescue(night, 'previous')
    result = measure(night)
    assert result['excluded_rescue'] == {'path': str(folder), 'reason': 'previous reduction revision'}
    assert str(folder/'run.json') not in result['parent_run_sha256']
    with pytest.raises(ValueError, match='rescue parent mismatch'):
        workflow.measure_night(NIGHT, night.root/'QC/explicit', project_root=night.project, rescue=folder)


def test_matching_rescue_is_bound_and_tampered_pointer_rejected(night):
    folder = rescue(night, sha256(night.parent/'run.json'))
    result = measure(night)
    assert str(folder/'run.json') in result['parent_run_sha256']
    (folder/'run.json').write_text('{}')
    with pytest.raises(ValueError, match='invalid current rescue pointer'):
        workflow.measure_night(NIGHT, night.root/'QC/changed', project_root=night.project)


def test_output_cannot_escape_dated_qc(night):
    with pytest.raises(ValueError, match='inside dated QC'):
        workflow.measure_night(NIGHT, night.project/'outside', project_root=night.project)
    assert not (night.project/'outside').exists()


@pytest.mark.parametrize('previous', [False, True])
def test_failed_report_promotion_restores_pointer_and_archives_portable_report(night, monkeypatch, previous):
    measure(night)
    pointer = night.root/'QC/redshift-current.json'
    old = b'{"previous": true}\n'
    if previous:
        pointer.write_bytes(old)
    (night.root/'index.html').write_text('<html data-report-assets="local">compact</html>')
    (night.root/'index-portable.html').write_text('<html>portable original</html>')
    monkeypatch.setattr('efospec.redshift_report.load_redshifts', lambda *a, **k: {})
    def fail(*a):
        assert json.loads(pointer.read_text())['sha256'] == sha256(night.output/'redshifts.json')
        raise RuntimeError('render failed')
    monkeypatch.setattr('efospec.epoch_report.build_epoch_page', fail)
    with pytest.raises(RuntimeError, match='render failed'):
        workflow.activate_measurements(night.output, project_root=night.project)
    assert pointer.read_bytes() == old if previous else not pointer.exists()
    archive = next((night.output/'previous-report').iterdir())
    assert (archive/'index.html').read_text() == '<html>portable original</html>'
    assert 'compact' in (archive/'index-local.html').read_text()


def test_promotion_rejects_stale_parent_and_partial_measurement(night):
    measure(night)
    path = night.output/'redshifts.json'
    manifest = json.loads(path.read_text()); manifest['status'] = 'partial'; save(path, manifest)
    with pytest.raises(ValueError, match='must complete'):
        workflow.activate_measurements(night.output, project_root=night.project)
    manifest['status'] = 'complete'; save(path, manifest)
    save(night.parent/'run.json', {'changed': True})
    with pytest.raises(ValueError, match='do not match'):
        workflow.activate_measurements(night.output, project_root=night.project)
    assert not (night.root/'QC/redshift-current.json').exists()
