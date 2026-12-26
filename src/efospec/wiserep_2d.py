"""Calibrated PESSTO 2D attachments from immutable saved EFOSpec extraction inputs."""
import json
from pathlib import Path

import numpy as np
from astropy.io import fits

from .archive_calibration import rebin_density
from .delivery_source import check_destination, delivery_source
from .delivery import digest, inspect_product
from .wiserep_pessto import OBSERVATIONAL_KEYS, raw_header


def rectify_columns(image, wave, ivar, good, factor, grid):
    """Apply physical-flux factors and conserve density under bin-overlap rebinning."""
    image, wave, ivar, good, factor = map(np.asarray, (image, wave, ivar, good, factor))
    if image.ndim != 2 or any(a.shape != image.shape for a in (wave, ivar, good, factor)):
        raise ValueError('Saved 2D arrays must have matching shapes')
    if not np.isfinite(wave).all() or np.any(np.diff(wave, axis=0) <= 0):
        raise ValueError('Saved 2D wavelengths must be finite and increasing in each column')
    output = np.full((len(grid), image.shape[1]), np.nan)
    valid = np.zeros_like(output, bool)
    for col in range(image.shape[1]):
        use = good[:, col] & np.isfinite(ivar[:, col]) & (ivar[:, col] > 0)
        use &= np.isfinite(factor[:, col]) & (factor[:, col] > 0)
        variance = np.divide(factor[:, col]**2, ivar[:, col],
                             out=np.full(image.shape[0], np.nan), where=use)
        output[:, col], _, valid[:, col] = rebin_density(
            wave[:, col], image[:, col] * factor[:, col], variance, use, grid)
    return output, valid


def export_saved_2d(product, destination):
    """Create a reviewable attachment, never authorize release or replace saved products."""
    product, destination = Path(product).resolve(), Path(destination).resolve()
    check_destination(destination)
    if destination.suffix.lower() != '.fits':
        raise ValueError('2D destination must be a FITS file')
    metadata_path = destination.with_suffix('.json')
    if destination.exists() or metadata_path.exists():
        raise ValueError('2D destination exists; choose a fresh revision')
    saved = delivery_source(product)
    if not saved.result:
        raise ValueError('No unique saved reduction result for this product')
    row = saved.result
    sources = {product: digest(product), saved.manifest: saved.manifest_sha256}
    hd, grid, *_ = inspect_product(product)
    h = hd[0].header.copy()
    hd.close()
    if h.get('FLUXCAL') != 'NATIVE':
        raise ValueError('2D export currently requires a native saved response calibration')

    def checked(path, expected):
        path = Path(path).resolve()
        if not expected or digest(path) != expected:
            raise ValueError('Saved 2D input hash mismatch: ' + path.name)
        sources[path] = expected
        return path

    raw = checked(saved.raw['path'], saved.raw['sha256'])
    raw_h = raw_header(raw, h)
    images = checked(row['images'], row['images_sha256'])
    sensitivity = row['sensitivity']
    response = checked(sensitivity['path'], sensitivity['sha256'])
    extinction = checked(row['extinction']['path'], row['extinction']['sha256'])
    response_h = fits.getheader(response)
    from pypeit import dataPaths
    if Path(dataPaths.extinction.get_file_path(response_h['EXTFILE'])).resolve() != extinction:
        raise ValueError('Saved response extinction reference differs from the reduction')
    # This is the saved, already flexure-corrected AIR wavelength image. Do not shift twice.
    with np.load(images, allow_pickle=False) as arrays:
        data, wave, mask = arrays['data'], arrays['waveair'], arrays['mask']
        ivar = arrays['processed_ivar'] if 'processed_ivar' in arrays else arrays['ivar']
        raw_x = 99 + int(arrays['spatial_origin'])
        raw_y = int(arrays['raw_y_origin'])
    from .native_flux import response_factor
    from .detector_units import require_matching_response_gain
    require_matching_response_gain(response, h['GAINEPAD'])
    factor = np.full(data.shape, np.nan)
    support = np.zeros(data.shape, bool)
    # Release-ready inputs use measured response support; no new extrapolation policy.
    for col in range(data.shape[1]):
        factor[:, col], support[:, col] = response_factor(
            wave[:, col], response, h['EXPTIME'], raw_h['ESO TEL AIRM START'])
    flux, good = rectify_columns(data, wave, ivar, (mask == 0) & support, factor, grid)
    if not good.any():
        raise ValueError('No supported 2D flux samples')
    for card in raw_h.cards:
        key = card.keyword
        if ((key in OBSERVATIONAL_KEYS or key.startswith('ESO ')) and key not in h
                and not key.startswith(('ESO PRO ', 'ESO QC '))):
            h.append(card)
    # Remove 1D aperture/band WCS. Axis 1 is spatial; axis 2 is wavelength.
    for key in list(h):
        if (key.startswith(('WAT', 'LTM', 'BANDID', 'APNUM', 'NAXIS', 'CTYPE', 'CUNIT',
                            'CRPIX', 'CRVAL', 'CDELT', 'CD1_', 'CD2_', 'CD3_'))
                or key in {'CHECKSUM', 'DATASUM', 'ASSON1', 'ASSOC1', 'WCSDIM'}):
            h.remove(key, remove_all=True, ignore_missing=True)
    h['FILETYPE'] = 22209
    h['PRODCATG'] = 'ANCILLARY.2DSPECTRUM'
    h['BUNIT'] = 'erg/cm2/s/Angstrom'
    h['DISPAXIS'] = 2
    h['CTYPE1'] = 'LINEAR'; h['CUNIT1'] = 'pixel'
    h['CRPIX1'] = 1.; h['CRVAL1'] = float(raw_x + 1); h['CD1_1'] = 1.
    h['CTYPE2'] = 'LINEAR'; h['CUNIT2'] = 'Angstrom'
    h['CRPIX2'] = 1.; h['CRVAL2'] = float(grid[0]); h['CD2_2'] = float(grid[1]-grid[0])
    h['WCSDIM'] = 2; h['WAT0_001'] = 'system=world'
    h['WAT1_001'] = 'wtype=linear label=Spatial units=pixel'
    h['WAT2_001'] = 'wtype=linear label=Wavelength units=angstroms'
    h['RAWX0'] = raw_x; h['RAWY0'] = raw_y
    h['SKYSUB'] = False
    h['HIERARCH EFOSPEC 2D WINDOW'] = 'Saved extraction window; not full detector'
    h['HISTORY'] = 'Saved electron image calibrated with the bound native response; sky retained.'
    h['HISTORY'] = 'Columns rectified to saved 1D air wavelength grid; unsupported/bad pixels are NaN.'
    h['HISTORY'] = 'No new extraction, slit-loss correction, response-error propagation or release authorization.'
    record = dict(product=str(product), output=str(destination), shape=list(flux.shape),
                  grid_angstrom=[float(grid[0]), float(grid[-1])],
                  valid_pixels=int(good.sum()), invalid_pixels=int((~good).sum()),
                  raw_spatial_origin=raw_x, sky_subtracted=False,
                  units='erg / (s cm2 Angstrom)',
                  limitations=['Saved spatial extraction window only',
                               'No inter-pixel covariance or response uncertainty stored',
                               'Needs attachment review before upload'],
                  sources={str(p): expected for p, expected in sources.items()})
    for path, expected in sources.items():
        if digest(path) != expected:
            raise ValueError('Saved input changed during 2D export')
    if saved.selection:
        record['science_selection'] = saved.selection
        if delivery_source(product) != saved:
            raise ValueError('Science selection changed during 2D export')
    destination.parent.mkdir(parents=True, exist_ok=True)
    fits.PrimaryHDU(flux, h).writeto(destination, checksum=True)
    record['sha256'] = digest(destination)
    record['related_file'] = dict(path=str(destination), role='2d', sha256=record['sha256'])
    with metadata_path.open('x') as stream:
        stream.write(json.dumps(record, indent=2) + '\n')
    return destination
