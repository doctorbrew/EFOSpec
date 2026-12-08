import json
from pathlib import Path
import numpy as np
import pytest
from scipy.special import erf
from efospec.halpha_redshift import fit_complex,add_complex_candidate
from efospec.redshift_refinement import apply_refinements
from efospec.inventory import sha256


def spectrum(nii=400.,sigma=8.,z=.0278,seed=8):
    w=np.arange(3900.,9100.,5.);rest=np.array([6549.86,6564.61,6585.27]);c=rest*(1+z)
    profiles=.5*(erf((w[:,None]+2.5-c)/(2**.5*sigma))-erf((w[:,None]-2.5-c)/(2**.5*sigma)))/5
    f=profiles@np.array([nii/3,1200,nii])+30+np.random.default_rng(seed).normal(size=len(w))
    return w,f,np.ones_like(w)


def test_complex_recovers_redshift_without_blue_lines_and_preserves_input():
    w,f,e=spectrum();original=f.copy();r=fit_complex(w,f,e,.028,35)
    assert r['passed'] and abs(r['z']-.0278)<1e-4
    assert r['nii6584_snr']>=5 and r['delta_chi2_over_halpha_only']>=30
    np.testing.assert_array_equal(f,original)


@pytest.mark.parametrize('sigma',[8.,20.])
def test_halpha_alone_cannot_gain_redshift_from_assumed_nitrogen(sigma):
    for seed in range(5):
        w,f,e=spectrum(nii=0,sigma=sigma,seed=seed)
        r=fit_complex(w,f,e,.0278,35)
        assert not r['passed']


def test_terrestrial_mask_blocks_nitrogen_core():
    w,f,e=spectrum(z=.05)
    with pytest.raises(ValueError,match='Masked'):
        fit_complex(w,f,e,.05,35)


def packet(peak):
    w,f,e=spectrum();x=np.arange(201);profile=np.exp(-.5*((x-peak)/3)**2)
    im=(f-30)[:,None]*profile
    selected=abs(x-100)<=20
    return dict(wave_vacuum=w,counts=im[:,selected].sum(axis=1),sigma=np.ones(len(w))*np.sqrt(selected.sum()),
        rectified_sky_subtracted=im,rectified_variance=np.ones_like(im),spatial_pixel=x+349,
        trace=np.full(len(w),100.),aperture_radius_pixels=20.)


@pytest.mark.parametrize('peak',[100,104,112])
def test_route_accepts_localized_emission_on_or_near_trace_without_overriding_ambiguity(peak):
    original=dict(status='no_reliable_line_system',z=None,solutions=[])
    result=add_complex_candidate(original,packet(peak),35)
    assert result['method']=='halpha_nii_complex' and result['z']==pytest.approx(.0278,abs=1e-4)
    assert result['solutions'][0]['number_of_groups']==1
    assert original['z'] is None
    assert abs(result['spatial_validation']['geometry']['offset_from_trace_pixels']-(peak-100))<=1
    ambiguous=dict(status='ambiguous',z=None,solutions=[])
    assert add_complex_candidate(ambiguous,packet(112),35)==ambiguous


def test_coincident_complex_cannot_be_spatially_uniform_sky():
    a=packet(100)
    a['rectified_sky_subtracted']=np.repeat(a['rectified_sky_subtracted'][:,100,None],201,axis=1)
    assert add_complex_candidate(dict(status='no_reliable_line_system',z=None,solutions=[]),a,35)['z'] is None


def test_refinement_applies_only_to_exact_unchanged_parent(tmp_path):
    from types import SimpleNamespace
    root=tmp_path;directory=root/'QC/redshift-refinements/rev';directory.mkdir(parents=True)
    record=dict(figures={})
    for key in ('raw','product','images','diagnostic_arrays'):
        p=root/key;p.write_bytes(b'original');record[key]=str(p);record[key+'_sha256']=sha256(p)
    parent=root/'parent.json';parent.write_text(json.dumps(record))
    record['record_path']=str(parent)
    replacement=directory/'redshift.json';replacement.write_text(json.dumps(dict(record,spectral={'method':'halpha_nii_complex'})))
    pointer=dict(night='2026-12-03',records={'raw':dict(path=str(replacement.relative_to(root)),sha256=sha256(replacement),parent_sha256=sha256(parent))})
    (root/'QC/redshift-refinements.json').write_text(json.dumps(pointer))
    page=SimpleNamespace(root=root,night='2026-12-03')
    assert apply_refinements(page,{'raw':record})['raw']['spectral']['method']=='halpha_nii_complex'
    parent.write_text('{}')
    assert apply_refinements(page,{'raw':record})=={'raw':record}


def test_reference_frame_retry_keeps_detection_method_and_age_checks(monkeypatch):
    from astropy.coordinates import SkyCoord
    from astropy.utils import iers
    from astropy import units as u
    from efospec.redshift_run import heliocentric
    calls=[]
    def correction(*args,**kwargs):
        calls.append(iers.conf.auto_download)
        if not iers.conf.auto_download:
            raise ValueError('interpolating using predictive values older than allowed')
        assert iers.conf.auto_max_age is not None
        return 30*u.km/u.s
    monkeypatch.setattr(SkyCoord,'radial_velocity_correction',correction)
    record=dict(method='halpha_nii_complex')
    record.update(heliocentric(.03,dict(RA=10.,DEC=20.,**{'ESO TEL GEOLON':-70.,
        'ESO TEL GEOLAT':-29.,'ESO TEL GEOELEV':2377.,'MJD-OBS':61377.,'EXPTIME':1000.}),1e-4))
    assert record['method']=='halpha_nii_complex' and record['iers_refreshed']
    assert calls==[False,True]
    assert record['z_heliocentric']==pytest.approx(1.03*(1+30/299792.458)-1)


def test_heliocentric_restores_freshness_after_pypeit_import(monkeypatch):
    from astropy.coordinates import SkyCoord
    from astropy.utils import iers
    from astropy import units as u
    from efospec.redshift_run import heliocentric
    calls=[]
    def correction(*args,**kwargs):
        calls.append(iers.conf.auto_max_age)
        assert iers.conf.auto_max_age is not None
        return 0*u.km/u.s
    monkeypatch.setattr(SkyCoord,'radial_velocity_correction',correction)
    with iers.conf.set_temp('auto_max_age',None), iers.conf.set_temp('auto_download',True):
        heliocentric(.03,dict(RA=10.,DEC=20.,**{'ESO TEL GEOLON':-70.,
            'ESO TEL GEOLAT':-29.,'ESO TEL GEOELEV':2377.,'MJD-OBS':61377.,'EXPTIME':1000.}))
        assert iers.conf.auto_max_age is None and iers.conf.auto_download is True
    assert calls==[30.]
