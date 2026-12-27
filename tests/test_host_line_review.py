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
    assert not any(s['hypotheses'] for s in result['offset_review']['strips'])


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


@pytest.mark.parametrize('offset', [-24, 24])
def test_offset_pair_in_same_strip_only(offset):
    from efospec.host_line_review import review_lines
    arrays = source_arrays()
    arrays['data'] = np.roll(arrays['data'], offset, axis=1)
    extracted = extract_2d_line_spectrum(arrays)
    before = extracted['trace'].copy()
    review = review_lines(extracted, 35.)
    assert not review['hypotheses']
    strips = review['offset_review']['strips']
    recovered = [s['offset_pixels'] for s in strips
                 if any(abs(h['z_hypothesis']-.024) < .001 for h in s['hypotheses'])]
    assert offset in recovered and all(np.sign(d) == np.sign(offset) for d in recovered)
    assert review['accepted_redshift'] is None
    np.testing.assert_array_equal(before, extracted['trace'])


def test_offset_search_never_combines_opposite_sides():
    from efospec.offset_lines import review_offsets
    arrays = source_arrays()
    wave = arrays['waveair'][:, 0]
    for region, shift in [(wave < 5500, -24), (wave >= 5500, 24)]:
        arrays['data'][region] = np.roll(arrays['data'][region], shift, axis=1)
    arrays['mask'][wave < 5050, 40:110] = 1
    result = review_offsets(extract_2d_line_spectrum(arrays), 35.)
    assert not any(s['hypotheses'] for s in result['strips'])


def test_offset_atmospheric_peak_is_visible_but_excluded_from_pairs():
    from efospec.offset_lines import review_offsets
    arrays = source_arrays()
    wave = arrays['waveair'][:, 0]
    x = np.arange(151)
    arrays['data'][:] = 500.
    for rest in (5008.24, 6564.61):
        arrays['data'] += (30*np.exp(-.5*((wave[:, None]-rest*1.058)/8)**2)
                           * np.exp(-.5*((x-99)/2)**2))
    strips = review_offsets(extract_2d_line_spectrum(arrays), 35.)['strips']
    assert any(p['terrestrial_overlap'] for s in strips for p in s['peaks'])
    assert not any(s['hypotheses'] for s in strips)


def test_offset_report_labels_tentative_system_separately():
    from efospec.host_review_report import review_section

    class Page:
        def download(self, path, label):
            return label

    system = dict(z_hypothesis=.03175, groups=[dict(group='OIII'), dict(group='Halpha_NII')])
    strip = dict(status='review_only', offset_pixels=12, hypotheses=[system])
    review = dict(resolution_fwhm_angstrom=35., status='review_only', hypotheses=[], features=[],
                  arrays='review.npz', figures={}, offset_review=dict(strips=[strip]))
    html = review_section(Page(), dict(_host_review=review, host_review=dict(path='review.json')))
    assert 'Offset +12 px' in html and 'tentative z' in html and 'OIII' in html
    assert 'No consistent line pair in the centred aperture' in html
