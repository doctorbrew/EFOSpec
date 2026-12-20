import base64

import numpy as np
import pytest
from astropy.io import fits
from scipy.integrate import cumulative_trapezoid

from efospec import native_sky, wavelength_review as review
from efospec.epoch_report import EpochPage
from efospec.inventory import sha256


def sky_record():
    return dict(status='validated_sky', held_out_6363_pass=True, shift_angstrom=-5.,
                applied_shift_angstrom=-5.)


def red_diagnostic():
    def band(offset):
        return dict(status='measured', shift_angstrom=offset)
    return dict(status='unvalidated', shift_angstrom=0., applied_shift_angstrom=None,
                review_file='check.json', correlation=band(-5.),
                band_consistency=dict(status='consistent', bands=[band(-4.9), band(-5.1)]))


def test_red_shift_needs_full_fit_and_both_windows(monkeypatch):
    diagnostic = red_diagnostic()
    monkeypatch.setattr(native_sky, 'exposure_flexure', lambda *a, **k: (-5., sky_record()))
    shift, record = native_sky.red_counts_flexure(None, None, None, diagnostic)
    assert shift == -5. and record['counts_only'] and native_sky.wavelength_accepted(record)
    diagnostic['band_consistency']['bands'][0]['shift_angstrom'] = 1.
    assert not native_sky.wavelength_accepted(record)
    shift, record = native_sky.red_counts_flexure(None, None, None, diagnostic)
    assert shift == 0. and record['applied_shift_angstrom'] is None
    assert record['attempted_sky']['shift_angstrom'] == -5.

    def failed(*args, **kwargs):
        raise native_sky.SkyValidationError('weak peak', [])
    monkeypatch.setattr(native_sky, 'exposure_flexure', failed)
    shift, record = native_sky.red_counts_flexure(None, None, None, red_diagnostic())
    assert shift == 0. and record['validation_error'] == 'weak peak'


@pytest.fixture
def spectrum(tmp_path, monkeypatch):
    grid = np.arange(6650., 7950., .1)
    transmission = np.ones_like(grid)
    for center in (6860., 6885., 6910., 7600., 7640., 7680.):
        transmission -= .3*np.exp(-.5*((grid-center)/7.)**2)
    integral = cumulative_trapezoid(transmission, grid, initial=0.)
    monkeypatch.setattr(review, '_templates', lambda: ('hash', grid, {500.: integral}))
    wave = np.arange(6700., 7900., 4.)
    def make(delta, *, masked=False):
        y = (np.interp(wave+delta+2, grid, integral)-np.interp(wave+delta-2, grid, integral))/4
        header = fits.Header(dict(OBJECT='SN', CRVAL1=wave[0], CD1_1=4., WAVEMED='air',
                                  SPECSYS='TOPOCENT', WAVSHIFT=-5., TELLURIC='NONE'))
        header['DATE-OBS'] = '2026-12-08T03:00:00'
        product = tmp_path/'spectrum.fits'
        flags = np.zeros((4, len(wave)), dtype='u2')
        if masked:
            flags[:, wave > 7400.] = 4
        data = np.array([y, y, y, np.full_like(y, .01)])[:, None, :]
        fits.HDUList([fits.PrimaryHDU(data, header),
                      fits.ImageHDU(np.ones_like(flags), name='VALID'),
                      fits.ImageHDU(flags, name='CALIBRATION_FLAGS')]).writeto(product)
        return dict(product=str(product), object='SN', raw_sha256='raw', date_obs=header['DATE-OBS'],
                    sky_flexure=sky_record())
    return make


@pytest.mark.parametrize('delta', [2.4, -2.4])
def test_one_trial_on_already_shifted_grid(spectrum, tmp_path, delta):
    row = spectrum(delta)
    path = tmp_path/'spectrum.fits'
    before = sha256(path)
    review.attach_review(row, tmp_path)
    check = row['oxygen_review']
    assert check['applied_shift_angstrom'] == 0.
    assert check['trial']['delta_angstrom'] == pytest.approx(delta, abs=.02)
    assert max(abs(b['delta_angstrom']) for b in check['remeasured_bands']) < .02
    trial = tmp_path/'oxygen-trial.fits'
    with fits.open(trial, checksum=True) as hdus:
        h, t = hdus[0].header, hdus[1].data
        assert h['WAVSHIFT'] == -5. and not h['WAVEVAL'] and h['PARENT'] == before
        np.testing.assert_allclose(t['WAVE_TRIAL'] - t['WAVE_ORIGINAL'], delta, atol=.02)
        np.testing.assert_array_equal(t['FLUX'], fits.getdata(path)[0, 0])
    assert sha256(path) == before
    html = EpochPage(tmp_path).wavelength_summary(row, path)
    assert 'Sky applied -5.00' in html and 'Trial only' in html
    assert base64.b64encode(trial.read_bytes()).decode() in html
    trial.write_bytes(b'changed')
    with pytest.raises(ValueError, match='Changed O2'):
        list(review.verified_files(row, path))


@pytest.mark.parametrize('case', ['zero', 'large', 'one_band', 'no_sky', 'disagree', 'no_model'])
def test_withhold_trial(spectrum, tmp_path, monkeypatch, case):
    delta = dict(zero=0., large=6., disagree=np.where(np.arange(6700., 7900., 4.) < 7400., 2., -2.))
    row = spectrum(delta.get(case, 2.), masked=case=='one_band')
    if case == 'no_sky':
        row['sky_flexure']['status'] = 'unvalidated'
    if case == 'no_model':
        def missing():
            raise FileNotFoundError('missing PCA')
        monkeypatch.setattr(review, '_templates', missing)
    review.attach_review(row, tmp_path)
    check = row['oxygen_review']
    assert 'trial' not in check and not (tmp_path/'oxygen-trial.fits').exists()
    if case == 'one_band':
        assert check['status'] == 'single_band_review_required'
    if case == 'no_model':
        assert check['reason'] == 'missing PCA'
    if case == 'disagree':
        assert check['status'] == 'inconsistent_bands'
