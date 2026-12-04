"""Behavioral gates: visible 2D emission, masking, provenance and latest attempts."""
import json
from pathlib import Path
from types import SimpleNamespace
import numpy as np
import pytest
from efospec.host_redshift import GROUPS, measure_redshift
from efospec.host_comparison import line_hypotheses, choose_geometry, run_comparison
from efospec.inventory import sha256
from efospec.trace_comparison_report import trace_comparison_cards


def example(peak=112, common=False):
    wave=np.arange(3900.,9100.,5.)
    x=np.arange(201);z=.0278
    profile=np.ones(len(x)) if common else np.exp(-.5*((x-peak)/3)**2)
    emission=np.zeros(len(wave))
    for name in ('Halpha_NII','SII'):
        for rest in GROUPS[name][0]:
            emission+=20*np.exp(-.5*((wave-rest*(1+z))/9)**2)
    image=emission[:,None]*profile
    selected=abs(x-100)<=20
    return dict(wave_vacuum=wave,counts=image[:,selected].sum(axis=1),
        sigma=np.full(len(wave),np.sqrt(selected.sum())),rectified_sky_subtracted=image,
        rectified_variance=np.ones_like(image),trace=np.full(len(wave),100.),
        spatial_pixel=x+349,aperture_radius_pixels=20.)


def test_visible_two_group_host_can_trigger_but_never_promotes_masked_redshift():
    extracted=example();before=extracted['counts'].copy()
    primary=measure_redshift(extracted['wave_vacuum'],extracted['counts'],extracted['sigma'],fwhm=35)
    assert primary['z'] is None
    candidates=line_hypotheses(extracted,35)
    assert len(candidates)==1
    candidate=candidates[0]
    assert candidate['catalogue_prior_used'] is False
    assert candidate['accepted_redshift'] is None
    assert candidate['z_halpha_hypothesis']==pytest.approx(.0278,abs=1e-4)
    sulfur=next(g for g in candidate['groups'] if g['group']=='SII')
    assert sulfur['terrestrial_overlap'] and sulfur['supplemental_only']
    assert not sulfur['primary_detected']
    geometry=choose_geometry(extracted,candidate)
    transient,host=geometry['apertures_raw_half_open']
    assert transient[0]<=548<transient[1]
    assert host[0]<=560<host[1]
    assert transient[1]<=host[0]
    (lo,hi),(ll,hh)=geometry['sky_bands_raw_half_open']
    assert hi<transient[0]<host[1]<ll and hi-lo==hh-ll==30
    np.testing.assert_array_equal(extracted['counts'],before)


@pytest.mark.parametrize('peak,common',[(100,False),(112,True)])
def test_point_source_or_spatially_uniform_line_is_not_a_nearby_host(peak,common):
    extracted=example(peak,common)
    candidate=line_hypotheses(extracted,35)[0]
    with pytest.raises(ValueError,match='localized|distinct'):
        choose_geometry(extracted,candidate)


def test_host_on_left_keeps_transient_first_and_both_skies_outside():
    extracted=example(88)
    geometry=choose_geometry(extracted,line_hypotheses(extracted,35)[0])
    transient,host=geometry['apertures_raw_half_open']
    assert host[1]<transient[0]
    assert geometry['sky_bands_raw_half_open'][0][1]<host[0]
    assert geometry['sky_bands_raw_half_open'][1][0]>transient[1]


def record_files(tmp_path):
    record=dict(object='ATtest',spectral={'status':'no_reliable_line_system'})
    for key in ('raw','images','product'):
        path=tmp_path/key;path.write_bytes(b'original')
        record[key]=str(path);record[key+'_sha256']=sha256(path)
    return record


def test_no_feature_skips_before_any_paired_extraction(tmp_path,monkeypatch):
    import efospec.host_comparison as module
    root=tmp_path/'2026-12-03'/'efospec'
    record=record_files(tmp_path)
    extracted=example();extracted['counts'][:]=0
    def forbidden(*args,**kwargs):raise AssertionError('paired extraction must not run')
    monkeypatch.setattr(module,'compare_selected',forbidden)
    output=run_comparison(root,'2026-12-03',record,{},extracted,35)
    assert output['status']=='skipped_no_host_feature'
    assert json.loads(Path(output['path']).read_text())['accepted_redshift_changed'] is False
    for key in ('raw','images','product'):
        assert sha256(Path(record[key]))==record[key+'_sha256']


def test_changed_input_is_recorded_as_failed_not_an_old_success(tmp_path):
    root=tmp_path/'2026-12-03'/'efospec';record=record_files(tmp_path)
    Path(record['images']).write_bytes(b'changed')
    result=run_comparison(root,'2026-12-03',record,{},example(),35)
    saved=json.loads(Path(result['path']).read_text())
    assert saved['status']=='failed' and 'input changed' in saved['reason']


def test_latest_failed_attempt_replaces_older_success_in_report(tmp_path):
    record=record_files(tmp_path)
    root=tmp_path/'2026-12-03'/'efospec'
    for token,status in [('20261204T000000Z','provisional_comparison'),('20261204T010000Z','failed')]:
        directory=root/'diagnostics'/('host-comparison-'+token);directory.mkdir(parents=True)
        (directory/'result.json').write_text(json.dumps(dict(record,night='2026-12-03',status=status,reason='test failed')))
    page=SimpleNamespace(root=root,night='2026-12-03',download=lambda p,label:label,
        figure=lambda *a,**k:pytest.fail('old success must not be plotted'),
        redshift_records={Path(record['raw']).name:record})
    html=trace_comparison_cards(page)
    assert 'failed: test failed' in html and 'Observed fitted widths' not in html
    page.redshift_records={}
    assert trace_comparison_cards(page)==''
