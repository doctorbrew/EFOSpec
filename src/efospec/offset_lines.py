"""Exploratory emission systems in fixed strips beside the saved trace."""
from itertools import combinations

import numpy as np
from scipy.ndimage import gaussian_filter1d, median_filter
from scipy.signal import find_peaks

from .host_redshift import (ANCHORS, TERRESTRIAL_WINDOWS, fit_group,
                            spatial_line_check, sum_trace_aperture)


def _clear(centre, width):
    return not any(centre+width/2 >= lo and centre-width/2 <= hi
                   for lo, hi in TERRESTRIAL_WINDOWS)


def _strip(strip, width):
    wave, flux, error = (strip[k] for k in ('wave_vacuum', 'counts', 'sigma'))
    good = np.isfinite(flux) & np.isfinite(error) & (error > 0)
    result = dict(valid_rows=int(good.sum()), peaks=[], hypotheses=[])
    if good.sum() < 100:
        return dict(result, status='insufficient_data')
    result['status'] = 'review_only'
    step = float(np.median(np.diff(wave)))
    # Interpolation for continuum estimation only. Require complete peak cores.
    continuum = median_filter(np.interp(wave, wave[good], flux[good]), 61)
    kernel = max(1., width/2.355/step)
    residual = np.divide(flux-continuum, error, out=np.zeros_like(flux), where=good)
    score = gaussian_filter1d(residual, kernel)
    score *= np.sqrt(2*np.sqrt(np.pi)*kernel)
    peaks = find_peaks(score, height=4., prominence=3., distance=max(2, int(width/step)))[0]
    for i in sorted(peaks, key=lambda i: -score[i]):
        centre = float(wave[i])
        if not good[abs(wave-centre) <= width/2].all():
            continue
        result['peaks'].append(dict(wavelength=centre, template_snr=float(score[i]),
                                    terrestrial_overlap=not _clear(centre, width)))
        if len(result['peaks']) == 10:
            break

    # Only fit groups with independently observed, unmasked peaks in this strip.
    centres = [p['wavelength'] for p in result['peaks'] if not p['terrestrial_overlap']]
    mask = good.copy()
    for lo, hi in TERRESTRIAL_WINDOWS:
        mask &= (wave < lo) | (wave > hi)
    masked = np.where(mask, flux, np.nan)
    for z, names in _seeds(centres, width):
        system = _fit_system(strip, masked, z, names, width)
        if system is not None:
            result['hypotheses'].append(system)
    return result


def _seeds(centres, width):
    seeds = []
    for centre in centres:
        for rest in ANCHORS.values():
            z = centre/rest-1
            if not -.003 <= z <= 1 or any(abs(z-old) < .001 for old in seeds):
                continue
            names = [name for name, anchor in ANCHORS.items()
                     if any(abs(other-anchor*(1+z)) < .4*width for other in centres)]
            if len(seeds) >= 12:
                return
            if len(names) < 2:
                continue
            seeds.append(z)
            yield z, names


def _fit_system(strip, masked, z, names, width):
    wave, error = strip['wave_vacuum'], strip['sigma']
    fits = []
    for name in names:
        fit = fit_group(wave, masked, error, z, name, width)
        if not fit or not fit['detected'] or fit['chi2_reduced'] > 3:
            continue
        if not all(_clear(c, width) for c in fit['observed_vacuum_angstrom']):
            continue
        if name in ('OIII', 'Halpha_NII') and fit['component_snr'][1] < 5:
            continue
        fits.append(fit)
    if len(fits) < 2:
        return None
    spatial = spatial_line_check(strip, dict(groups=fits,
        consistent_groups=[g['group'] for g in fits]), width)
    strong = {g['group']: g for g in spatial['groups'] if g['snr'] >= 3}
    supported = [g for g in fits if g['group'] in strong]
    # Require all reported groups to agree pairwise, including position.
    for size in range(len(supported), 1, -1):
        for subset in combinations(supported, size):
            loc = [strong[g['group']]['peak_spatial_pixel'] for g in subset]
            if np.ptp(loc) > 5:
                continue
            if any(abs(a['z']-b['z'])*max(ANCHORS[a['group']], ANCHORS[b['group']]) > .35*width
                   for a, b in combinations(subset, 2)):
                continue
            return dict(z_hypothesis=float(np.median([g['z'] for g in subset])),
                        groups=list(subset), peak_spatial_pixels=loc,
                        spatial_snr=[strong[g['group']]['snr'] for g in subset])
    return None


def review_offsets(extracted, fwhm):
    """Reuse the original rectification, mask, sky and common sky variance."""
    review = dict(radius_pixels=3., strips=[], accepted_redshift=None,
                  status='visual_review_only' if fwhm is None else 'review_only')
    if fwhm is None:
        return review
    for offset in (-30, -24, -18, -12, -6, 6, 12, 18, 24, 30):
        shifted = dict(extracted, trace=extracted['trace']+offset)
        strip = sum_trace_aperture(shifted, review['radius_pixels'])
        review['strips'].append(dict(offset_pixels=offset, **_strip(strip, fwhm)))
    return review
