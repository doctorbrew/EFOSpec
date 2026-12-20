"""Physical support and extrapolation are different properties of a spectrum."""
import numpy as np
import pytest

from efospec.spectral_coverage import (
    CoveragePolicy, INVALID, RESPONSE_EXTRAPOLATED, SCIENCE_WAVE_EXTRAPOLATED,
    STANDARD_WAVE_EXTRAPOLATED, evaluate_response, project_flags, shifted_arc_limits,
)


def test_linear_zeropoint_extension_is_bounded_and_flagged():
    ref = np.arange(4000., 7001., 10.)
    zp = 20. + (ref-5000.)/10000.
    wave = np.arange(3500., 7801., 10.)
    policy = CoveragePolicy(extrap_blu=.05, extrap_red=.05)
    values, valid, flags = evaluate_response(wave, ref, zp, np.ones(ref.size, bool), policy)
    expected = (wave >= 3800.) & (wave <= 7350.)
    np.testing.assert_array_equal(valid, expected)
    np.testing.assert_allclose(values[valid], 20.+(wave[valid]-5000.)/10000., atol=1e-12)
    np.testing.assert_array_equal((flags & RESPONSE_EXTRAPOLATED) != 0,
                                 valid & ((wave < 4000.) | (wave > 7000.)))
    assert np.isnan(values[~valid]).all()
    assert np.all(flags[~valid] & INVALID)


def test_extension_never_bridges_an_internal_gap_or_hides_standard_wave_support():
    ref = np.arange(4000., 7001., 10.)
    good = np.ones(ref.size, bool); good[100:110] = False
    wave = np.arange(3900., 7101., 5.)
    _, valid, flags = evaluate_response(wave, ref, np.full(ref.size,20.), good,
        CoveragePolicy(extrap_blu=.05, extrap_red=.05), standard_wave_limits=(4100.,6900.))
    assert not valid[(wave>4990.) & (wave<5100.)].any()
    assert np.all(flags[valid & (wave<4100.)] & STANDARD_WAVE_EXTRAPOLATED)
    assert not np.any(flags[valid & (wave>=4100.) & (wave<=6900.)] & STANDARD_WAVE_EXTRAPOLATED)
    # Default remains strict, even when the caller provides a wider wavelength grid.
    _, strict, _ = evaluate_response(wave, ref, np.full(ref.size,20.), good, CoveragePolicy())
    assert not strict[wave<4000.].any() and not strict[wave>7000.].any()


@pytest.mark.parametrize('value', [-.1, float('nan'), float('inf'), 1.])
def test_invalid_extrapolation_requests_fail(value):
    with pytest.raises(ValueError): CoveragePolicy(extrap_blu=value)


def test_unknown_wavelength_policy_fails():
    with pytest.raises(ValueError): CoveragePolicy(wavelength='full-valid')


def test_response_inherits_standard_wavelength_flag_across_bracket_boundary():
    ref=np.arange(3995.,4206.,10.)
    _,valid,flags=evaluate_response(np.array([4100.,4110.]),ref,np.full(ref.size,20.),
        np.ones(ref.size,bool),CoveragePolicy(),standard_wave_limits=(4100.,5000.))
    assert valid.all()
    assert flags[0] & STANDARD_WAVE_EXTRAPOLATED
    assert not flags[1] & STANDARD_WAVE_EXTRAPOLATED


def test_flags_follow_any_contributing_bin_and_invalid_output():
    wave=np.array([4000.,4002.,4004.,4006.])
    flags=np.array([RESPONSE_EXTRAPOLATED,0,SCIENCE_WAVE_EXTRAPOLATED,0],dtype=np.uint16)
    out=project_flags(wave,flags,np.array([4001.,4005.]),np.array([True,False]))
    assert out.tolist()==[RESPONSE_EXTRAPOLATED,SCIENCE_WAVE_EXTRAPOLATED|INVALID]


def test_arc_bracket_is_shifted_in_air_before_returning_to_vacuum():
    from astropy import units as u
    from pypeit.core.wave import airtovac
    limits=shifted_arc_limits({'reference_lines':[3888.648,7383.980]},-5.)
    np.testing.assert_allclose(limits,airtovac(np.array([3883.648,7378.980])*u.AA).value)


@pytest.mark.parametrize('grism,filter_name', [('Gr11','Free'),('Gr11','GG495'),('Gr13','Free'),('Gr13','GG495'),('Gr16','OG530')])
def test_nightly_keeps_detector_counts_but_strict_replay_masks_them(grism,filter_name):
    from efospec.spectral_coverage import nightly_coverage_policy
    from efospec.filtered_reduction import supported_counts
    from pypeit.specobj import SpecObj
    from pypeit.specobjs import SpecObjs
    spectrum = SpecObj('MultiSlit', 'DET01', SLITID=0)
    wave = np.linspace(3360., 7500., 1000)
    for kind in ('OPT', 'BOX'):
        for name, value in [('WAVE', wave), ('COUNTS', np.ones(1000)),
                            ('COUNTS_IVAR', np.ones(1000)), ('MASK', np.ones(1000, bool))]:
            setattr(spectrum, kind+'_'+name, value.copy())
    spectrum.OPT_COUNTS_IVAR[20] = 0
    original = SpecObjs(np.array([spectrum], dtype=object))
    setup = dict(grism=grism, filter=filter_name)
    policy = nightly_coverage_policy(setup)
    result = supported_counts(original, [3889.75, 7505.935], wavelength_coverage=policy.wavelength)[0]
    blue = (wave < 3889.75) & (wave > 3400)
    assert result.OPT_MASK[blue].sum() == blue.sum() - 1
    assert not result.OPT_MASK[20]
    np.testing.assert_array_equal(result.OPT_COUNTS, original[0].OPT_COUNTS)
    strict = nightly_coverage_policy(setup, 'arc-bracket')
    replay = supported_counts(original, [3889.75, 7505.935], wavelength_coverage=strict.wavelength)[0]
    assert not replay.OPT_MASK[blue].any()
    assert policy.extrap_blu == policy.extrap_red == 0


@pytest.mark.parametrize('grism', ['Gr11','Gr13','Gr16'])
def test_saved_policy_is_replayed_without_upgrading_historical_coverage(grism):
    from efospec.spectral_coverage import coverage_settings, saved_coverage_policy
    setup=dict(grism=grism,filter='Free')
    assert saved_coverage_policy(setup, {}).wavelength=='arc-bracket'
    assert saved_coverage_policy(setup, coverage_settings()).wavelength=='detector-review'
    legacy=saved_coverage_policy(setup, {'gr11_coverage':'detector'})
    assert legacy.wavelength==('detector-review' if grism=='Gr11' else 'arc-bracket')
    with pytest.raises(ValueError,match='not both'):
        coverage_settings('detector','arc-bracket')


@pytest.mark.parametrize('command,function', [('reduce-filtered','reduce_filtered_night'),('reduce-red','reduce_red_night')])
@pytest.mark.parametrize('value', [None,'arc-bracket'])
def test_counts_cli_forwards_default_and_explicit_coverage(monkeypatch,command,function,value):
    from efospec.__main__ import main
    from efospec import filtered_reduction
    calls=[]
    def run(*args,**kwargs):
        calls.append(kwargs)
        return dict(output_dir='new',results=[],errors=[],status='complete')
    monkeypatch.setattr(filtered_reduction,function,run)
    args=[command,'raw','--night','2026-12-08','--output','new']
    if value:args+=['--wavelength-coverage',value]
    assert main(args)==0
    assert calls[0]['wavelength_coverage']==(value or 'detector')


def test_partial_standard_reference_only_supports_measured_gr16_overlap(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from astropy.io import fits
    from efospec import native_flux
    wave = np.arange(9000., 10300., 4.)
    mask = np.ones(wave.size, bool)
    mask[100] = False
    spec = SimpleNamespace(OPT_WAVE=wave, OPT_MASK=mask, OPT_COUNTS=np.ones_like(wave),
                           OPT_COUNTS_IVAR=np.ones_like(wave), DETECTOR={'gain':[1.]})
    frame = dict(path='standard.fits',sha256='raw',setup=dict(grism='Gr16',filter='OG530'),
                 metadata={'MJD-OBS':61342.,'EXPTIME':30.,'ESO TEL AIRM START':1.2})
    standard = dict(wave=np.arange(9100.,10001.),name='reference',std_source='test',cal_file='test')
    def fit(w, counts, ivar, good, metadata, reference):
        assert (w[0],w[-1]) == (9100.,10000.)
        return np.full(w.shape,20.),good,{},np.full(w.shape,20.),good
    monkeypatch.setattr(native_flux, 'fit_response_curve', fit)
    path = tmp_path/'response.fits'
    response = native_flux.build_response(frame,spec,path,standard)
    outside = (wave<9100.) | (wave>10000.)
    assert response['fit_details']['outside_reference_samples'] == outside.sum()
    with fits.open(path) as hdus:
        table = hdus['RESPONSE'].data
        np.testing.assert_array_equal(table['WAVE'], wave)
        for key in ('VALID','FIT_ACCEPTED'):
            np.testing.assert_array_equal(table[key], ~outside & mask)
        assert np.isnan(table['ZEROPOINT'][outside]).all()
    assert mask[outside].all()
    frame['setup'].update(grism='Gr13',filter='Free')
    with pytest.raises(ValueError, match='does not cover'):
        native_flux.build_response(frame,spec,path,standard)
    frame['setup'].update(grism='Gr16',filter='OG530')
    standard['wave'] = np.arange(10000.,10050.)
    with pytest.raises(ValueError, match='too few'):
        native_flux.build_response(frame,spec,path,standard)
