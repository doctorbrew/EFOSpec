"""Regression: neighbouring emission must not become a spatial continuum."""
import numpy as np
import pytest

from efospec.host_spatial import line_profile


def scene():
    x = np.arange(-18., 19.)
    wave = np.arange(4880., 5122., 2.)[:, None]+0.08*x[None, :]
    continuum = 30*np.exp(-0.5*(x/2.5)**2)[None, :]*(1+0.001*(wave-5007))
    extended = 70*np.exp(-0.5*((x-2)/6)**2)[None, :]
    main = extended*np.exp(-0.5*((wave-5007)/4)**2)
    neighbour = extended/2.98*np.exp(-0.5*((wave-4959)/4)**2)
    return continuum+main+neighbour, wave, main, continuum


def measure(data, wave, good=None, exclusions=((5007., 20.), (4959., 20.)), outer=110.):
    return line_profile(data, wave, np.full_like(data, 4.),
                        np.ones_like(data, bool) if good is None else good,
                        center=5007., sideband_inner=25., sideband_outer=outer,
                        line_halfwidth=16., exclusions=exclusions)


def test_neighbour_contamination_recovery_with_tilt():
    data, wave, line, continuum = scene()
    fixed = measure(data, wave)
    truth = np.where(abs(wave-5007)<16, line, 0).sum(axis=0)
    assert np.all(fixed['flags'] == 'OK')
    np.testing.assert_allclose(fixed['profile'], truth, rtol=2e-6)
    expected_continuum = 30*np.exp(-0.5*(np.arange(-18., 19.)/2.5)**2)
    np.testing.assert_allclose(fixed['continuum'], expected_continuum, atol=2e-6)
    # This intentionally unmasked historical window must fail the science check.
    contaminated = measure(data, wave, exclusions=((5007., 20.),), outer=55.)
    assert abs(contaminated['profile'].sum()/truth.sum()-1) > .05
    assert np.all(fixed['side_samples'] >= 4)


def test_missing_side_or_line_is_not_zero_flux():
    data, wave, _, _ = scene()
    good = np.ones_like(data, bool)
    good[wave[:, 0]<4982, 0] = False
    good[np.argmin(abs(wave[:, 1]-5007)), 1] = False
    data[~good] = np.nan
    out = measure(data, wave, good)
    assert out['flags'][0] == 'INSUFFICIENT_CONTINUUM'
    assert out['flags'][1] == 'INCOMPLETE_LINE_WINDOW'
    assert np.isnan(out['profile'][:2]).all()
    assert np.isfinite(out['profile'][2:]).all()


def test_continuum_covariance_noise_recovery():
    data, wave, _, _ = scene()
    data, wave = data[:, 18:19], wave[:, 18:19]
    truth = measure(data, wave)
    rng = np.random.default_rng(814)
    trials = [measure(data+rng.normal(0, 2, data.shape), wave)['profile'][0] for _ in range(500)]
    sigma = np.sqrt(truth['profile_variance'][0])
    assert abs(np.mean(trials)-truth['profile'][0]) < .2*sigma
    assert .90 < np.std(trials, ddof=1)/sigma < 1.10
    assert sigma**2 > 4*np.count_nonzero(abs(wave-5007)<16)


def test_invalid_geometry():
    data, wave, _, _ = scene()
    with pytest.raises(ValueError, match='shape'):
        measure(data, wave[:, :-1])


def test_separate_neighbour_does_not_remove_clean_intervening_continuum():
    wave=np.arange(4880.,5122.,2.)[:,None]
    data=5+20*np.exp(-.5*((wave-5007)/4)**2)
    out=measure(data,wave,exclusions=((5007.,20.),(5100.,25.)))
    assert out['flags'][0]=='OK'
    assert abs(out['continuum'][0]-5)<1e-6
