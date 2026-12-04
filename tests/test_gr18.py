"""Gr18 uses its observed narrow-band arc, without relaxing wavelength gates."""
import numpy as np
import pytest


def test_gr18_free_route_is_scoped_to_inspected_mode():
    from efospec.setup_support import nightly_route, setup_support
    setup = dict(grism='Gr18', filter='Free', slit='slit1.0', binx=2, biny=2)
    assert nightly_route(setup) == ('optical', None)
    assert setup_support(setup)['native_masters'] == 'experimental'
    assert not setup_support(setup)['scientifically_validated']
    for changes in (dict(filter='GG495'), dict(slit='slit1.5'), dict(binx=1)):
        assert nightly_route({**setup, **changes})[0] is None


def test_gr18_recovers_curved_arc_with_weak_argon_lines():
    from efospec.native_wavelength import physical_lines, fit_raw_arc_spectrum
    pixels = np.arange(1024.)
    wave = 4729. + 1.8*pixels + 200.*(pixels/1023.)**2
    references = np.asarray(physical_lines('Gr18')['wave'])
    # Keep separated lines so this tests identification, not unresolved blends.
    references = references[(references > 4800) & (references < 6740)]
    references = references[np.r_[True, np.diff(references) > 12.]]
    spectrum = np.full(1024, 30.)
    rng = np.random.default_rng(18)
    for ref in references:
        center = np.interp(ref, wave, pixels)
        spectrum += rng.uniform(1000, 4000)*np.exp(-.5*((pixels-center)/1.6)**2)
    spectrum += rng.normal(0, 2, 1024)
    fit, qa = fit_raw_arc_spectrum(spectrum, 'Gr18', fwhm=3.31, nonlinear_counts=1e6)
    lo, hi = qa['valid_wave_vacuum_angstrom']
    valid = (wave >= lo) & (wave <= hi)
    assert np.max(abs(fit.wave_soln[valid]-wave[valid])) < .5
    assert qa['n_lines'] >= 10
    assert qa['held_out_rms_pixel'] < .25
    assert 'NIST' in qa['reference_selection']


def test_gr18_does_not_accept_featureless_arc():
    from efospec.native_wavelength import fit_raw_arc_spectrum
    with pytest.raises(ValueError, match='peaks'):
        fit_raw_arc_spectrum(np.ones(1024), 'Gr18')
