"""Reviewed same-night EFOSpec coadds. Never promote a trial to a science product."""

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

import numpy as np
from astropy.io import fits

from .archive_calibration import rebin_density
from .inventory import sha256
from .night_layout import resolve_night, safe_path
from .night_records import selected_night
from .synthetic_photometry import synthetic_ab


def read_flux(path):
    with fits.open(path, memmap=False) as hdus:
        h = hdus[0].header
        expected = dict(
            WAVEMED='air',
            SPECSYS='TOPOCENT',
            CUNIT1='Angstrom',
            BUNIT='erg / (s cm2 Angstrom)',
            CTYPE1='LINEAR',
            CRPIX1=1.0,
            TELLURIC='NONE',
            FILETYPE=22208,
        )
        if any(h.get(k) != v for k, v in expected.items()) or 'VALID' not in hdus:
            raise ValueError('Expected an uncorrected EFOSpec air-wavelength flux product')
        data = hdus[0].data
        if data.ndim != 3 or data.shape[:2] != (4, 1) or data.shape[2] < 2:
            raise ValueError('Unexpected EFOSpec bands')
        flux, sigma = data[[0, 3], 0].astype(float)
        step = float(h['CDELT1'])
        wave = float(h['CRVAL1']) + step * np.arange(len(flux))
        if not np.all(np.isfinite(wave)) or step <= 0 or h.get('CD1_1', step) != step:
            raise ValueError('Invalid wavelength grid')
        valid = hdus['VALID'].data[0] == 1
        if valid.shape != flux.shape:
            raise ValueError('Unexpected mask shape')
        if 'CALIBRATION_FLAGS' in hdus:
            flags = hdus['CALIBRATION_FLAGS'].data[0]
            if flags.shape != flux.shape:
                raise ValueError('Unexpected flag shape')
            valid &= flags == 0
        elif h.get('COVPOL') == 'detector-review':
            raise ValueError('Missing detector coverage flags')
        valid &= np.isfinite(flux) & np.isfinite(sigma) & (sigma > 0)
    return h, wave, flux, sigma, valid


def combine(members):
    """Use the coarsest input sampling. Retain bins supported by at least two spectra."""
    first = max(members, key=lambda x: x[0][1] - x[0][0])[0]
    lo = max(m[0][0] for m in members)
    hi = min(m[0][-1] for m in members)
    grid = first[(first >= lo) & (first <= hi)]
    if len(grid) < 2:
        raise ValueError('No common wavelength interval')
    numer = np.zeros_like(grid)
    denom = np.zeros_like(grid)
    weights = []
    for wave, flux, sigma, valid in members:
        f, var, ok = rebin_density(wave, flux, sigma**2, valid, grid)
        ok &= np.isfinite(var) & (var > 0) & np.isfinite(f)
        w = np.zeros_like(grid)
        w[ok] = 1 / var[ok]
        numer[ok] += w[ok] * f[ok]
        denom += w
        weights.append(w)
    weights = np.array(weights)
    counts = np.sum(weights > 0, axis=0)
    good = counts >= 2
    if not good.any() or not (weights[:, good] > 0).any(axis=1).all():
        raise ValueError('Every input must contribute to a shared unflagged bin')
    flux = np.full_like(grid, np.nan)
    std = np.full_like(grid, np.nan)
    flux[good] = numer[good] / denom[good]
    std[good] = 1 / np.sqrt(denom[good])
    weights[:, good] /= denom[good]
    weights[:, ~good] = 0
    return grid, flux, std, counts, weights


def coadd(project, night, target, exposures, shifts=None, reviewed=False):
    if len(set(exposures)) != len(exposures) or len(exposures) < 2:
        raise ValueError('Choose at least two distinct raw basenames')
    shifts = [0.0] * len(exposures) if shifts is None else shifts
    if len(shifts) != len(exposures) or not np.isfinite(shifts).all():
        raise ValueError('Supply one finite additive shift in air Angstrom per exposure')
    layout = resolve_night(Path(project), night)
    record = selected_night(layout)
    members, inputs = [], []
    setup = None
    detector = None
    for raw, shift in zip(exposures, shifts):
        job = 'flux/' + raw
        if (
            record['targets'].get(raw) != target
            or 'classification/' + raw not in record['dependencies']
            or job not in record['artifacts']
        ):
            raise ValueError('Select only current science exposures of the exact target')
        meta = record['artifacts']['extraction/' + raw].get('setup') or {}
        settings = {k: meta.get(k) for k in ('binx', 'biny', 'readout')}
        if any(v is None for v in settings.values()) or (detector and detector != settings):
            raise ValueError('Incompatible detector sampling or readout')
        detector = settings
        files = record['artifacts'][job]['files']
        choices = [name for name in files if name.endswith('_f.fits')]
        if len(choices) != 1:
            raise ValueError('Expected one selected flux FITS per exposure')
        name = choices[0]
        path = safe_path(layout.date_root, name)
        header, wave, flux, sigma, valid = read_flux(path)
        if sha256(path) != files[name] or header.get('OBJECT') != target or header.get('ARCFILE') != raw:
            raise ValueError('Changed product or mismatched exposure')
        if any(header.get(k.upper()) != meta[k] for k in ('grism', 'filter', 'slit') if k in meta):
            raise ValueError('Product disagrees with the original instrument setup')
        keys = ('GRISM', 'FILTER', 'SLIT', 'EXTRPRI', 'FLUXCAL')
        current = {k: header.get(k) for k in keys}
        if any(v is None for v in current.values()) or (setup is not None and current != setup):
            raise ValueError('Mixed or missing grism, filter, slit, extraction or calibration mode')
        setup = current
        magnitudes = {b: synthetic_ab(wave, flux, valid, b) for b in 'gr'}
        inputs.append(
            dict(
                raw=raw,
                synthetic_ab=magnitudes,
                raw_sha256=record['raw'][raw]['sha256'],
                file=name,
                sha256=files[name],
                shift_air_A=shift,
                response=header.get('SENSFUN'),
                arc=header.get('ARCREF'),
                mjd=header.get('MJD-OBS'),
                quality=header.get('QUALITY'),
            )
        )
        members.append((wave + shift, flux, sigma, valid))
    if len({item['raw_sha256'] for item in inputs}) != len(inputs):
        raise ValueError('Duplicate raw exposure content')
    wave, flux, std, count, weights = combine(members)
    manifest = dict(
        night=night,
        generation=record['generation'],
        target=target,
        setup=setup,
        detector=detector,
        inputs=inputs,
        shared_bins=int((count >= 2).sum()),
        reviewed=reviewed,
        method='Bin overlap, inverse statistical variance. No flux rescaling or clipping.',
        limitations='Provisional. No shared response uncertainty, slit losses or resampling covariance.',
    )
    manifest['synthetic_range_mag'] = {}
    for band in 'gr':
        mags = [item['synthetic_ab'][band] for item in inputs]
        manifest['synthetic_range_mag'][band] = None if None in mags else max(mags) - min(mags)
    preview = {k: v for k, v in manifest.items() if k != 'reviewed'}
    manifest['digest'] = hashlib.sha256(
        json.dumps(preview, sort_keys=True, allow_nan=False).encode()
    ).hexdigest()
    if reviewed is False:
        return manifest
    if reviewed != manifest['digest']:
        raise ValueError('Preview changed. Review the current selection and use its digest.')
    manifest['reviewed'] = True
    if selected_night(layout)['generation'] != record['generation']:
        raise ValueError('Night changed during review')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ')
    out = safe_path(layout.date_root, 'coadds/' + stamp)
    out.mkdir(parents=True, exist_ok=False)
    units = header['BUNIT']
    primary = fits.PrimaryHDU(flux)
    primary.header.update(
        OBJECT=target,
        QUALITY='Provisional',
        FLXVALID=False,
        WAVEVAL=False,
        BUNIT=units,
        CTYPE1='LINEAR',
        CUNIT1='Angstrom',
        CRPIX1=1.0,
        CRVAL1=wave[0],
        CDELT1=wave[1] - wave[0],
        WAVEMED='air',
        SPECSYS='TOPOCENT',
        NCOMBINE=len(inputs),
        TELLURIC='NONE',
        **setup,
    )
    primary.header.add_history(manifest['limitations'])
    for i, member in enumerate(inputs, 1):
        primary.header['PROV' + str(i)] = member['raw']
    error = fits.ImageHDU(std, name='SIGMA')
    error.header['BUNIT'] = units
    fits.HDUList(
        [
            primary,
            error,
            fits.ImageHDU((count >= 2).astype('u1'), name='VALID'),
            fits.ImageHDU(count.astype('i4'), name='NCONTRIB'),
            fits.ImageHDU(weights, name='WEIGHTS'),
        ]
    ).writeto(out / 'coadd.fits', checksum=True)
    np.savetxt(
        out / 'coadd.asci',
        np.column_stack((wave, flux, std, count)),
        header='air_A flux_density statistical_sigma n_contributors',
    )
    manifest['products'] = {p.name: sha256(p) for p in out.iterdir()}
    (out / 'run.json').write_text(json.dumps(manifest, indent=2, allow_nan=False) + '\n')
    return dict(manifest, directory=str(out))
