import numpy as np
import pytest


def test_standard_flexure_is_measured_and_failures_retain_arc_grid():
    from efospec.native_sky import exposure_flexure, SkyValidationError
    # Same independent line gate for science and standards; only failure delivery differs.
    wave = np.broadcast_to(np.arange(5400.,6500.,2.)[:,None], (550,60)).copy()
    rng = np.random.default_rng(34)
    image = rng.normal(20.,1.,wave.shape)
    for rest, amplitude in [(5577.338,1200.),(6300.304,600.),(6363.776,200.)]:
        image += amplitude*np.exp(-.5*((wave-(rest-4.))/7.)**2)
    shift, qa = exposure_flexure(image,wave,required=False)
    assert shift == pytest.approx(4.,abs=.1) and qa['held_out_6363_pass']
    image -= 200.*np.exp(-.5*((wave-(6363.776-4.))/7.)**2)
    shift, qa = exposure_flexure(image,wave,required=False)
    assert shift == 0. and qa['applied_shift_angstrom'] is None
    assert qa['status']=='unvalidated' and qa['validation_error'] and qa['lines']
    with pytest.raises(SkyValidationError):exposure_flexure(image,wave,required=True)
    # Malformed input is a programming/data error, not an allowed arc-only fallback.
    with pytest.raises(ValueError):exposure_flexure(image[0],wave,required=False)


def sky_image(include_check=True):
    rng=np.random.default_rng(42)
    w=np.linspace(3600.,9300.,1024)
    wave=w[:,None]+np.linspace(-2,2,141)[None,:]
    image=np.full(wave.shape,120.)
    for rest,amp in [(5577.338,1200.),(6300.304,600.),(6363.776,200. if include_check else 0.)]:
        image+=amp*np.exp(-.5*((wave-(rest+6.))/7.5)**2)
    return image+rng.normal(0,8,image.shape),wave


def test_held_out_6363_fit_is_not_seeded_by_stronger_6300_wing():
    from efospec.native_sky import measure_flexure
    image,wave=sky_image()
    shift,qa=measure_flexure(image,wave)
    assert shift==pytest.approx(-6.,abs=.2)
    assert qa['held_out_6363_pass']
    assert abs(qa['held_out_6363_residual_angstrom'])<.3


def test_missing_independent_sky_line_stops_native_delivery():
    from efospec.native_sky import measure_flexure
    image,wave=sky_image(False)
    with pytest.raises(ValueError,match='6363'):measure_flexure(image,wave)


def test_high_snr_line_reports_centroid_failure_without_calling_it_weak(monkeypatch):
    from efospec import native_sky
    original = native_sky.curve_fit
    calls = []
    def uncertain_centroid(*args, **kwargs):
        parameters, covariance = original(*args, **kwargs)
        calls.append(1)
        if len(calls)==3:
            covariance[1,1] = 3.33**2
        return parameters, covariance
    monkeypatch.setattr(native_sky,'curve_fit',uncertain_centroid)
    image,wave = sky_image()
    with pytest.raises(native_sky.SkyValidationError,match='centroid uncertainty 3.33 A exceeds 1.50 A') as caught:
        native_sky.measure_flexure(image,wave)
    line = caught.value.diagnostics['lines'][-1]
    assert line['peak_snr']>5
    assert len(line['quality']['failed_gates'])==1
    assert 'weak' not in str(caught.value)
    assert caught.value.diagnostics['held_out_6363_pass'] is False


def test_sky_measurement_excludes_masked_detector_artifacts():
    from efospec.native_sky import measure_flexure
    image,wave=sky_image()
    good=np.ones(image.shape,bool)
    good[:,20:80]=False
    image[:,20:80]=1e9
    shift,qa=measure_flexure(image,wave,good_pixels=good)
    assert shift==pytest.approx(-6.,abs=.2)
    assert qa['held_out_6363_pass']
    with pytest.raises(ValueError,match='sky mask'):
        measure_flexure(image,wave,good_pixels=good[:-1])


def test_uniformly_illuminated_slit_is_not_misfit_as_a_gaussian():
    from scipy.special import erf
    from efospec.native_sky import measure_flexure
    rng=np.random.default_rng(74)
    wave=np.linspace(3600.,9300.,1024)[:,None]+np.linspace(-2,2,201)[None,:]
    width_pixels=1.5/.24; width=width_pixels*(9300-3600)/1023
    image=120.-.01*(wave-6000)
    for rest,amplitude in [(5577.338,250.),(6300.304,125.),(6363.776,42.)]:
        u=wave-(rest+5.)
        image+=amplitude*.5*(erf((u+width/2)/(np.sqrt(2)*3.5))-erf((u-width/2)/(np.sqrt(2)*3.5)))
    image+=rng.normal(0,8,image.shape)
    with pytest.raises(ValueError,match='fitted width'):
        measure_flexure(image,wave)
    shift,qa=measure_flexure(image,wave,slit_width_pixels=width_pixels)
    assert shift==pytest.approx(-5.,abs=.3)
    assert qa['held_out_6363_pass']
    assert abs(qa['held_out_6363_residual_angstrom'])<.5
    assert all(x['centroid_error_angstrom']<1.5 for x in qa['lines'])
    held_out=qa['lines'][2]
    assert held_out['fit_half_window_angstrom']>39
    assert held_out['neighbour_guard_air_angstrom'] is not None
    assert min(held_out['fit_samples']['wave_air'])>held_out['neighbour_guard_air_angstrom']
    assert len(held_out['fit_samples']['wave_air'])>=11
    # A missing held-out line must still stop delivery under the slit model.
    image[abs(wave-6368.776)<35]=120.
    with pytest.raises(ValueError,match='6363'):
        measure_flexure(image,wave,slit_width_pixels=width_pixels)


def test_displaced_held_out_line_does_not_validate_anchor_shift():
    from scipy.special import erf
    from efospec.native_sky import SkyValidationError, measure_flexure
    wave=np.linspace(3600.,9300.,1024)[:,None]+np.linspace(-2,2,201)[None,:]
    width_pixels=1.5/.24; width=width_pixels*(9300-3600)/1023
    image=np.full(wave.shape,120.)
    for rest,amplitude,shift in [(5577.338,250.,5.),(6300.304,125.,5.),(6363.776,90.,11.)]:
        u=wave-(rest+shift)
        image+=amplitude*.5*(erf((u+width/2)/(np.sqrt(2)*3.5))-erf((u-width/2)/(np.sqrt(2)*3.5)))
    image+=np.random.default_rng(43).normal(0,8,image.shape)
    with pytest.raises(SkyValidationError,match='residual'):
        measure_flexure(image,wave,slit_width_pixels=width_pixels)


@pytest.mark.parametrize('check', [False, True])
def test_two_anchor_acceptance_preserves_failed_6363_diagnostic(check):
    from efospec.native_sky import measure_flexure, wavelength_accepted
    image,wave=sky_image(check)
    if check:
        image-=200.*np.exp(-.5*((wave-(6363.776+6.))/7.5)**2)
        image+=200.*np.exp(-.5*((wave-(6363.776+13.))/7.5)**2)
    shift,qa=measure_flexure(image,wave,validation_policy='two-anchor')
    assert shift==pytest.approx(-6.,abs=.2)
    assert wavelength_accepted(qa) and not qa['held_out_6363_pass']
    assert qa['diagnostic_6363_error'] and qa['validation_policy']=='two-anchor'
    if check:assert abs(qa['held_out_6363_residual_angstrom'])>3
    # A label alone never promotes the historical failure.
    assert not wavelength_accepted(dict(qa,validation_passed=False))


@pytest.mark.parametrize('failure', ['missing_anchor','disagree','centroid'])
def test_two_anchor_policy_keeps_anchor_gates(failure,monkeypatch):
    from efospec import native_sky
    image,wave=sky_image()
    if failure in {'missing_anchor','disagree'}:
        image-=600.*np.exp(-.5*((wave-(6300.304+6.))/7.5)**2)
        if failure=='disagree':image+=600.*np.exp(-.5*((wave-(6300.304+13.))/7.5)**2)
    else:
        original=native_sky.curve_fit
        def uncertain(*args,**kwargs):
            p,cov=original(*args,**kwargs);cov[1,1]=4.;return p,cov
        monkeypatch.setattr(native_sky,'curve_fit',uncertain)
    with pytest.raises(native_sky.SkyValidationError):
        native_sky.measure_flexure(image,wave,validation_policy='two-anchor')


def test_unknown_policy_cannot_accept_wavelength():
    from efospec.native_sky import measure_flexure,wavelength_accepted
    image,wave=sky_image()
    with pytest.raises(ValueError,match='unknown'):
        measure_flexure(image,wave,validation_policy='unchecked')
    assert not wavelength_accepted({'validation_policy':'unchecked','held_out_6363_pass':True})


@pytest.mark.parametrize('required',[True,False])
def test_full_sky_single_line_disagreement_warns_for_science_and_standards(monkeypatch,required):
    from efospec import native_sky,sky_comparison
    image,wave=sky_image(False)
    monkeypatch.setattr(sky_comparison,'measure_validated',lambda *args:(-6.,dict(
        warnings=[],held_out_6363_pass=False,validation_passed=True,validation_policy='full-spectrum')))
    shift,record=native_sky.exposure_flexure(image,wave,required=required,validation_policy='full-spectrum')
    assert shift==-6. and record['status']=='validated_sky'
    assert record['warnings'][0]['code']=='individual_sky_line_disagreement'
    assert record['individual_line_check']['error']


def test_red_full_sky_records_uncovered_optical_lines_without_false_disagreement(monkeypatch):
    from efospec import native_sky,sky_comparison
    wave=np.broadcast_to(np.linspace(6680.,9780.,729)[:,None],(729,201))
    monkeypatch.setattr(sky_comparison,'measure_validated',lambda *args:(-5.7,dict(
        warnings=[],held_out_6363_pass=False,validation_passed=True,validation_policy='full-spectrum')))
    shift,record=native_sky.measure_flexure(np.ones_like(wave),wave,validation_policy='full-spectrum')
    assert shift==-5.7 and record['warnings']==[]
    assert record['individual_line_check']['status']=='not_covered'
    assert record['individual_line_check']['missing_rest_air_angstrom']==[5577.338,6300.304,6363.776]
    assert record['individual_line_check']['held_out_6363_pass'] is False
