"""Weak-line evidence is retained without becoming an accepted redshift."""
import numpy as np
import pytest
from efospec.host_redshift import extract_2d_line_spectrum
from test_trace_line_search import source_arrays


def test_localized_pair_is_review_only_and_preserves_input():
    from efospec.host_line_review import review_lines
    arrays=source_arrays();before=arrays['data'].copy()
    extracted=extract_2d_line_spectrum(arrays)
    result=review_lines(extracted,35.)
    assert result['status']=='review_only' and result['accepted_redshift'] is None
    assert any(abs(h['z_hypothesis']-.024)<.001 for h in result['hypotheses'])
    assert result['features'] and all(len(f['apertures'])==3 for f in result['features'])
    np.testing.assert_array_equal(before,arrays['data'])


def test_spatially_common_sky_cannot_produce_review_pair():
    from efospec.host_line_review import review_lines
    result=review_lines(extract_2d_line_spectrum(source_arrays(common_sky=True)),35.)
    assert not result['hypotheses'] and result['accepted_redshift'] is None


def test_unsupported_resolution_keeps_features_but_never_fits(monkeypatch):
    from efospec import host_line_review as review
    monkeypatch.setattr(review,'fit_group',lambda *a,**k:pytest.fail('unsupported setup fitted'))
    result=review.review_lines(extract_2d_line_spectrum(source_arrays()),None)
    assert result['features'] and not result['hypotheses']
    assert result['status']=='visual_review_only' and result['accepted_redshift'] is None
    assert result['resolution_fwhm_angstrom'] is None


def test_masked_peaks_remain_visible_but_cannot_seed_pairs():
    from efospec.host_line_review import review_lines
    arrays=source_arrays();w=arrays['waveair'][:,0];x=np.arange(151)
    arrays['data'][:]=500+200*np.exp(-.5*((w[:,None]-6890)/8)**2)*np.exp(-.5*((x-75)/2)**2)
    result=review_lines(extract_2d_line_spectrum(arrays),35.)
    assert result['features'] and result['features'][0]['terrestrial_overlap']
    assert not result['hypotheses']


def test_insufficient_data_is_explicit():
    from efospec.host_line_review import review_lines
    a=extract_2d_line_spectrum(source_arrays());a['rectified_sky_subtracted'][:]=np.nan
    result=review_lines(a,35.)
    assert result['status']=='insufficient_data' and not result['hypotheses']


def test_review_loader_checks_identity_paths_and_hashes(tmp_path):
    import json
    from efospec.inventory import sha256
    from efospec.host_review_report import load_review
    class Page:
        @staticmethod
        def read(path):return json.loads(path.read_text())
    directory=tmp_path/'revision'/'review';directory.mkdir(parents=True)
    record=dict(object='SNtest',raw='raw',raw_sha256='a',product='product',product_sha256='b',images='images',images_sha256='c')
    arrays=directory/'arrays.npz';arrays.write_bytes(b'counts')
    review=dict(schema_version=1,object='SNtest',raw='raw',accepted_redshift=None,
                inputs={'raw':'a','product':'b','images':'c'},arrays=str(arrays),arrays_sha256=sha256(arrays),figures={})
    path=directory/'review.json'
    def save():
        path.write_text(json.dumps(review));record['host_review']=dict(path=str(path),sha256=sha256(path))
    save();assert load_review(Page(),record,tmp_path/'revision')['accepted_redshift'] is None
    review['accepted_redshift']=.1;save()
    with pytest.raises(ValueError,match='contract'):load_review(Page(),record,tmp_path/'revision')
    review['accepted_redshift']=None;review['inputs']['raw']='wrong';save()
    with pytest.raises(ValueError,match='contract'):load_review(Page(),record,tmp_path/'revision')
    review['inputs']['raw']='a';save();arrays.write_bytes(b'changed')
    with pytest.raises(ValueError,match='artifact changed'):load_review(Page(),record,tmp_path/'revision')
    arrays.write_bytes(b'counts');review['arrays']=str(tmp_path/'outside.npz');(tmp_path/'outside.npz').write_bytes(b'counts');save()
    with pytest.raises(ValueError,match='outside'):load_review(Page(),record,tmp_path/'revision')


def test_spatially_separated_pair_is_retained_as_rejected_evidence():
    from efospec.host_line_review import review_lines
    from astropy import units as u
    from pypeit.core.wave import airtovac
    arrays=source_arrays();w=airtovac(arrays['waveair'][:,0]*u.AA).value;x=np.arange(151)
    arrays['ivar'][:]=1.;arrays['data'][:]=500.
    for rest,position in [(4862.68,68),(6564.61,82)]:
        arrays['data']+=20*np.exp(-.5*((w[:,None]-rest*1.024)/8)**2)*np.exp(-.5*((x-position)/1.5)**2)
    review=review_lines(extract_2d_line_spectrum(arrays),35.)
    assert not review['hypotheses']
    assert any(abs(h['z_hypothesis']-.024)<.001 for h in review['rejected_hypotheses'])
