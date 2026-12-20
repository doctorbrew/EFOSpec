"""PESSTO delivery metadata derived from bound inputs, never from another reduction."""
import json
from pathlib import Path

import numpy as np
from astropy import units as u
from astropy.io import fits

from .delivery import digest, inspect_product

FLUX_UNIT = u.Unit('erg / (s cm2 Angstrom)')
OBSERVATIONAL_KEYS = {
    'ORIGIN', 'TELESCOP', 'INSTRUME', 'ORIGFILE', 'ARCFILE', 'RA', 'DEC',
    'EQUINOX', 'RADECSYS', 'EXPTIME', 'MJD-OBS', 'DATE-OBS', 'UTC', 'LST',
    'PI-COI', 'PROG_ID', 'OBID1', 'OBSTECH',
}


def saved_inputs(product):
    """Find the exact saved reduction result; do not select a different revision."""
    product = Path(product).resolve()
    if product.parent.name == 'extraction' and (product.parent.parent/'QC/metadata/current.json').exists():
        from .night_layout import resolve_night
        from .night_records import selected_night
        root = product.parent.parent
        current = selected_night(resolve_night(root.parents[1],root.name))
        name = str(product.relative_to(root))
        jobs = [key for key in current['deliverable'] if name in current['artifacts'][key]['files']]
        if len(jobs)!=1:
            raise ValueError('Missing eligible spectrum association')
        source = current['raw'][jobs[0].split('/',1)[1]]
        return dict(raw=source['path'],raw_sha256=source['sha256'])
    manifest = product.parent.parent / 'run.json'
    if not manifest.is_file():
        return {}
    results = json.loads(manifest.read_text()).get('results', [])
    matches = [r for r in results if Path(r.get('product', '')).resolve() == product]
    if len(matches) != 1:
        return {}
    r = matches[0]
    expected = r.get('product_sha256', {}).get(str(product))
    if expected is not None and digest(product) != expected:
        raise ValueError('Saved product hash mismatch: ' + product.name)
    return dict(raw=r['raw'], raw_sha256=r['raw_sha256'])


def raw_header(path, source):
    with fits.open(path, checksum=True) as hd:
        for hdu in hd:
            if (('CHECKSUM' in hdu.header and hdu.verify_checksum() != 1)
                    or ('DATASUM' in hdu.header and hdu.verify_datasum() != 1)):
                raise ValueError('Raw FITS checksum failure')
        raw = hd[0].header.copy()
    for key in ('ARCFILE', 'DATE-OBS', 'EXPTIME', 'RA', 'DEC'):
        if key not in source or raw.get(key) != source[key]:
            raise ValueError('Raw/source exposure mismatch: ' + key)
    return raw


def coverage(source, required=None):
    hd, wave, flux, sigma, good, _ = inspect_product(source)
    try:
        if 'CALIBRATION_FLAGS' in hd:
            flags = hd['CALIBRATION_FLAGS'].data.reshape(4, -1)
            if np.any((flags[0, good] | flags[3, good]) != 0):
                raise ValueError('Flagged calibration samples need upstream review before delivery')
        indices = np.flatnonzero(good)
        split = np.split(indices, np.flatnonzero(np.diff(indices) > 1) + 1)
        result = dict(
            source=str(source), grid_angstrom=[float(wave[0]), float(wave[-1])],
            step_angstrom=float(hd[0].header['CDELT1']), grid_samples=len(wave),
            ascii_angstrom=[float(wave[good][0]), float(wave[good][-1])],
            ascii_samples=int(good.sum()), invalid_samples=int((~good).sum()),
            valid_segments_angstrom=[[float(wave[s[0]]), float(wave[s[-1]])] for s in split],
            policy='Preserve saved grid; omit invalid ASCII rows; no resampling or extrapolation',
        )
    finally:
        hd.close()
    if required is not None:
        if (not isinstance(required, (list, tuple)) or len(required) != 2
                or not all(type(v) in (float, int) for v in required)
                or not np.isfinite(required).all() or not 0 < required[0] < required[1]):
            raise ValueError('Required wavelength coverage must be two increasing finite Angstrom values')
        lo, hi = result['ascii_angstrom']
        if lo > required[0] or hi < required[1]:
            raise ValueError(f'Insufficient saved wavelength coverage for {Path(source).name}: '
                             f'{lo:g}–{hi:g} A; required {required[0]:g}–{required[1]:g} A. '
                             'Re-reduce with detector coverage; packaging cannot extend wavelengths.')
        result['required_angstrom'] = list(required)
    return result


def enrich_header(header, raw, n, run_mjd):
    """Restore observing metadata but keep calibrated WCS, extraction and quality."""
    for card in raw.cards:
        key = card.keyword
        observational = key in OBSERVATIONAL_KEYS or (
            key.startswith('ESO ') and not key.startswith(('ESO PRO ', 'ESO QC ')))
        if observational and key not in header:
            header.append(card)
    for target, original in [('PROG_ID', 'ESO OBS PROG ID'), ('OBID1', 'ESO OBS ID')]:
        if target not in header and original in raw:
            header[target] = raw[original]
    step = float(header['CDELT1'])
    first = header['CRVAL1'] + (1 - header['CRPIX1']) * step
    last = first + (n - 1) * step
    lo, hi = first - step / 2, last + step / 2
    header['HIERARCH EFOSPEC EXPORT PROFILE'] = 'pessto'
    header['HIERARCH EFOSPEC RUN MJD'] = run_mjd
    header['TITLE'] = header['OBJECT']
    header['PRODCATG'] = 'SCIENCE.SPECTRUM'
    header['PROCSOFT'] = 'EFOSpec/PypeIt ' + str(header.get('PYPEITV', 'unknown'))
    header['WAVELMIN'] = (lo / 10, '[nm] lower edge of saved spectral grid')
    header['WAVELMAX'] = (hi / 10, '[nm] upper edge of saved spectral grid')
    header['XMIN'] = (lo, '[Angstrom] lower edge of saved spectral grid')
    header['XMAX'] = (hi, '[Angstrom] upper edge of saved spectral grid')
    header['SPEC_BW'] = ((hi - lo) / 10, '[nm] saved grid bandwidth')
    header['SPEC_VAL'] = ((hi + lo) / 20, '[nm] central saved grid coordinate')
    header['SPEC_BIN'] = (step / 10, '[nm/pixel] linear spectral sampling')
    header['DISPELEM'] = 'Gr#' + str(header['GRISM']).removeprefix('Gr')
    header['HISTORY'] = 'PESSTO delivery: observing metadata from hash-bound raw exposure; saved wavelength grid retained.'


def inspect_2d(path, source):
    """Accept explicitly scaled physical flux, not electron images or ambiguous units."""
    with fits.open(path) as hd:
        h, data = hd[0].header, hd[0].data
        if data is None or data.ndim != 2:
            raise ValueError('PESSTO 2D requires a calibrated primary image, not native PypeIt spec2d')
        if not np.isfinite(data).any() or np.isinf(data).any():
            raise ValueError('2D attachment has no usable finite data or contains infinity')
        if (h.get('EPSTATUS') == 'PROVISIONAL' or h.get('QUALITY') == 'Provisional'
                or h.get('WAVEVAL') is False or h.get('FLXVALID') is False
                or str(h.get('FLUXCAL', '')).upper() in {'NONE', 'COUNTS', 'UNCALIBRATED'}):
            raise ValueError('2D attachment has failed or provisional calibration')
        for key in ('OBJECT', 'DATE-OBS'):
            if h.get(key) != source[key]:
                raise ValueError('2D attachment identity/exposure mismatch: ' + key)
        for key in ('EXPTIME', 'ARCFILE'):
            if key in source and h.get(key) != source[key]:
                raise ValueError('2D attachment identity/exposure mismatch: ' + key)
        if h.get('WAVEMED') != 'air' or h.get('SPECSYS') != 'TOPOCENT':
            raise ValueError('2D attachment needs explicit air/topocentric wavelength metadata')
        try:
            unit_text = h.get('BUNIT', '')
            scale = 1.0 if unit_text == 'erg/cm2/s/Angstrom' else u.Unit(unit_text).to(FLUX_UNIT)
        except (ValueError, u.UnitConversionError) as error:
            raise ValueError('2D attachment requires calibrated physical flux units') from error
        if not np.isfinite(scale) or scale <= 0 or scale > 1:
            raise ValueError('Ambiguous 2D flux scale; supply correctly labelled physical units')
        if (h.get('DISPAXIS') != 2 or h.get('CTYPE2') != 'LINEAR'
                or not np.isfinite([h.get('CRVAL2', np.nan), h.get('CRPIX2', np.nan),
                                    h.get('CD2_2', np.nan)]).all() or h['CD2_2'] <= 0):
            raise ValueError('2D attachment needs an increasing linear wavelength axis 2')
        first = h['CRVAL2'] + (1 - h['CRPIX2']) * h['CD2_2']
        last = first + (data.shape[0] - 1) * h['CD2_2']
        if h.get('CUNIT2', 'Angstrom') != 'Angstrom' or first < 1000 or last > 30000:
            raise ValueError('2D attachment needs physical Angstrom wavelengths')
        for hdu in hd:
            if (('CHECKSUM' in hdu.header and hdu.verify_checksum() != 1)
                    or ('DATASUM' in hdu.header and hdu.verify_datasum() != 1)):
                raise ValueError('2D FITS checksum failure')
    return scale


def copy_2d(path, destination, source_header):
    scale = inspect_2d(path, source_header)
    with fits.open(path) as hd:
        primary = hd[0].copy()
    primary.data = primary.data.astype(float) * scale
    primary.header['BUNIT'] = 'erg/cm2/s/Angstrom'
    primary.header['FILETYPE'] = 22209
    primary.header['PRODCATG'] = 'ANCILLARY.2DSPECTRUM'
    primary.header['CUNIT2'] = 'Angstrom'
    primary.header['HISTORY'] = f'PESSTO delivery: converted explicit input flux unit by factor {scale:g}.'
    primary.writeto(destination, checksum=True)
