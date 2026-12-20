"""Measure residual atmospheric offsets on the saved, sky-referenced spectrum."""
from functools import lru_cache
from pathlib import Path

import numpy as np
from astropy import units as u
from astropy.io import fits
from scipy.integrate import cumulative_trapezoid

from .inventory import sha256
from .native_sky import wavelength_accepted
from .telluric_checks import check_offsets, summarize_bands
from .telluric_model import Atmosphere, MODEL

RESOLUTIONS = (250., 350., 500., 700., 1000.)


@lru_cache(maxsize=1)
def _templates():
    """Mean atmospheric PCA at zero velocity. Never download during a reduction."""
    from pypeit.pkg import cache
    from pypeit.core.wave import vactoair
    if not cache.search_cache(MODEL):
        raise FileNotFoundError(f'PypeIt atmosphere missing from cache: {MODEL}')
    atmosphere = Atmosphere()
    if atmosphere.sha256 != '10d56a6cf5774a352507a69c5cae9a11f158866e47e962ed682bb6e39e2901df':
        raise ValueError('Unexpected atmospheric model checksum')
    vacuum = np.arange(6650., 7950., .2)
    air = vactoair(vacuum*u.AA).value
    curves = {}
    for resolution in RESOLUTIONS:
        transmission = atmosphere.evaluate(vacuum, [0., 0., resolution, 0.])
        curves[resolution] = cumulative_trapezoid(transmission, air, initial=0.)
    return atmosphere.sha256, air, curves


def measure(wave, flux, sigma, valid):
    digest, grid, curves = _templates()
    width = float(np.median(np.diff(wave)))
    tw = grid[(grid > grid[0]+width) & (grid < grid[-1]-width)]
    fits_by_band = []
    for resolution, integral in curves.items():
        # Average the convolved template over one detector sample. Keep the
        # observed pixels and their errors on the original sampling.
        transmission = (np.interp(tw+width/2, grid, integral) -
                        np.interp(tw-width/2, grid, integral))/width
        check = check_offsets(wave, flux, sigma, valid, tw, np.minimum(transmission, 1.),
            medium='air', template_medium='air', frame='topocentric', template_frame='topocentric',
            absorption_corrected=False, resolution_matched=True)
        fits_by_band.append([dict(b, resolving_power=resolution) for b in check['bands']])
    bands = []
    for fits_for_band in zip(*fits_by_band):
        usable = [b for b in fits_for_band if 'delta_angstrom' in b]
        best = min(usable or fits_for_band, key=lambda b: b.get('reduced_chi2', np.inf))
        if usable and best['continuum_delta_chi2'] < 25:
            best = dict(band=best['band'], interval=best['interval'], status='unavailable',
                        reason='absorption not detected above continuum')
        bands.append(best)
    return dict(summarize_bands(bands, 'air', 'topocentric'), model=MODEL, model_sha256=digest,
                resolution_grid=list(curves), sample_width_angstrom=width)


def candidate(check, sky):
    """Require reliable sky registration, two resolved offsets and a significant common shift."""
    if (sky.get('status') != 'validated_sky' or not wavelength_accepted(sky)
            or sky.get('applied_shift_angstrom') is None or sky['applied_shift_angstrom'] != sky['shift_angstrom']
            or check['status'] != 'bands_agree_review_required'):
        return None
    b, a = check['bands']
    delta = np.array([b['delta_angstrom'], a['delta_angstrom']])
    error = np.array([b['sigma_angstrom'], a['sigma_angstrom']])
    if (not np.isfinite([delta, error]).all() or np.any(error <= 0) or np.any(error > 1.5)
            or abs(delta[0]-delta[1]) > 1.5 or np.any(abs(delta) < 2*error)
            or delta[0]*delta[1] <= 0):
        return None
    weights = error**-2
    shift = float(np.average(delta, weights=weights))
    uncertainty = float(1/np.sqrt(weights.sum()))
    if abs(shift) < 3*uncertainty or abs(shift) > check['sample_width_angstrom']:
        return None
    return dict(delta_angstrom=shift, formal_sigma_angstrom=uncertainty)


def _samples(hdus):
    from pypeit.core.wave import vactoair
    h = hdus[0].header
    if h['SPECSYS'] != 'TOPOCENT' or h.get('TELLURIC', 'NONE') != 'NONE':
        raise ValueError('Expected topocentric wavelengths with absorption retained')
    if 'COUNTS' in hdus:
        if h['WAVEMED'] != 'vacuum' or h['FLUXCAL'] != 'NONE':
            raise ValueError('Expected native vacuum counts')
        t = hdus['COUNTS'].data
        wave = vactoair(t['OPT_WAVE']*u.AA).value
        ivar = t['OPT_COUNTS_IVAR']
        valid = t['OPT_VALID'] & np.isfinite(t['OPT_COUNTS']) & np.isfinite(ivar) & (ivar > 0)
        if 'OPT_WAVE_EXTRAPOLATED' in t.names:
            valid &= ~t['OPT_WAVE_EXTRAPOLATED']
        sigma = np.full(len(wave), np.nan)
        sigma[valid] = 1/np.sqrt(ivar[valid])
        return wave, t['OPT_COUNTS'], sigma, valid
    if h['WAVEMED'] != 'air' or h['TELLURIC'] != 'NONE':
        raise ValueError('Expected uncorrected atmospheric bands in air wavelengths')
    data = hdus[0].data[:, 0, :]
    wave = h['CRVAL1'] + (np.arange(data.shape[-1])+1-h.get('CRPIX1', 1))*h['CD1_1']
    valid = hdus['VALID'].data[[0, 3]].all(axis=0)
    if 'CALIBRATION_FLAGS' in hdus:
        valid &= ~(hdus['CALIBRATION_FLAGS'].data[[0, 3]] != 0).any(axis=0)
    return wave, data[0], data[3], valid & np.isfinite(data[0]) & np.isfinite(data[3]) & (data[3] > 0)


def _trial(path, row, samples, shift, parent_hash):
    wave, values, sigma, valid = samples
    counts = 'counts_unit' in row
    unit = 'electron' if counts else 'erg / (s cm2 Angstrom)'
    header = fits.Header(dict(OBJECT=row['object'], EPSTATUS='REVIEW',
                              WAVEMED='air', SPECSYS='TOPOCENT', WAVEVAL=False, TELLURIC='NONE',
                              WAVSHIFT=row['sky_flexure']['applied_shift_angstrom'],
                              O2SHIFT=shift['delta_angstrom'], O2ERROR=shift['formal_sigma_angstrom'],
                              PARENT=parent_hash))
    header['DATE-OBS'] = row['date_obs']
    header['HISTORY'] = 'Trial only. Add O2SHIFT in air Angstrom to the saved object grid once.'
    header['HISTORY'] = 'No flux refit, atmospheric division, resampling or change to the sky grid.'
    cols = [fits.Column(name='WAVE_ORIGINAL', format='D', unit='Angstrom', array=wave),
            fits.Column(name='WAVE_TRIAL', format='D', unit='Angstrom', array=wave + shift['delta_angstrom']),
            fits.Column(name='COUNTS' if counts else 'FLUX', format='D', unit=unit, array=values),
            fits.Column(name='SIGMA', format='D', unit=unit, array=sigma),
            fits.Column(name='SUPPORTED', format='L', array=valid)]
    fits.HDUList([fits.PrimaryHDU(header=header),
                  fits.BinTableHDU.from_columns(cols, name='OBJECT_TRIAL')]).writeto(path, checksum=True)


def review(row, directory):
    """Attach a hash-bound diagnostic to one completed primary spectrum or review extraction."""
    from .native_calibration import save_json
    product = Path(row['product'])
    parent = sha256(product)
    if row.get('product_sha256', {}).get(str(product), parent) != parent:
        raise ValueError('Saved spectrum changed before O2 check')
    sky = row['sky_flexure']
    with fits.open(product) as hdus:
        h = hdus[0].header
        if (h.get('OBJECT', h.get('TARGET')) != row['object'] or h['DATE-OBS'] != row['date_obs']
                or not np.isclose(h['WAVSHIFT'], sky['shift_angstrom'], atol=1e-8, rtol=0)):
            raise ValueError('Spectrum identity or applied sky shift differs from extraction')
        samples = _samples(hdus)
        check = measure(*samples)
        check.update(raw_sha256=row['raw_sha256'], parent_sha256=parent,
                     sky_shift_air_angstrom=sky.get('applied_shift_angstrom'))
        proposed = candidate(check, sky)
        if proposed:
            wave, *rest = samples
            after = measure(wave + proposed['delta_angstrom'], *rest)
            check['remeasured_bands'] = after['bands']
            if (after['status'] == 'bands_agree_review_required'
                    and all(abs(b['delta_angstrom']) <= 1.5 for b in after['bands'])):
                trial = directory/'oxygen-trial.fits'
                _trial(trial, row, samples, proposed, parent)
                check['trial'] = dict(proposed, path=str(trial), sha256=sha256(trial))
    if sha256(product) != parent:
        raise ValueError('Spectrum changed during O2 check')
    path = directory/'oxygen-check.json'
    if path.exists():
        raise FileExistsError(path)
    public = dict(check)
    if 'trial' in public:
        public['trial'] = dict(check['trial'], path=trial.name)
    save_json(path, public)
    return dict(check, path=str(path), sha256=sha256(path))


def attach_review(row, directory):
    """Keep extraction usable when the optional model or a band fit is unavailable."""
    try:
        row['oxygen_review'] = review(row, directory)
    except (OSError, ValueError, KeyError, RuntimeError, np.linalg.LinAlgError) as exc:
        row['oxygen_review'] = dict(status='unavailable', reason=str(exc), bands=[])


def verified_files(row, product):
    check = row.get('oxygen_review', {})
    if 'path' not in check:
        return
    if sha256(product) != check['parent_sha256'] or check['raw_sha256'] != row['raw_sha256']:
        raise ValueError('O2 check belongs to another spectrum')
    for item in (check, check.get('trial')):
        if item:
            path = Path(item['path'])
            if sha256(path) != item['sha256']:
                raise ValueError('Changed O2 evidence')
            yield path, item['sha256']
