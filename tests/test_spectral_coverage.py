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
