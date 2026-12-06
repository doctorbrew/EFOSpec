"""Opt-in matched spatial apertures on a saved PypeIt reduction.

This diagnostic never refits the sky, identifies a host, or changes a delivery.
"""
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import re

import numpy as np

from .inventory import sha256

LIMITATIONS = [
    'Matched spatial apertures are not an SN/galaxy deblend or host subtraction.',
    'The nearby region follows the saved main trace with a constant offset; it is not independently traced.',
    'Seeing wings and extended galaxy light can contaminate both apertures.',
    'The original sky may already contain galaxy light; this experiment does not recover light removed by that sky.',
    'Narrow-aperture losses are not corrected; these are not the original optimal total-flux spectra.',
    'Errors condition on the saved sky and trace and omit shared sky covariance and calibration uncertainty.',
    'Original identity, wavelength and response warnings remain applicable.',
]


def add_arguments(parser):
    parser.add_argument('night', help='One observing date YYYY-MM-DD')
    parser.add_argument('--run', help='Explicit reduction directory containing run.json')
    parser.add_argument('--target', help='Exact saved target name')
    parser.add_argument('--raw', help='Raw basename to disambiguate multiple exposures of a target')
    parser.add_argument('--offset', type=float, help='Nearby centre minus saved main trace, in detector spatial pixels')
    parser.add_argument('--radius', type=float, default=None, help='Matched boxcar half-width in pixels (default: 3)')
    parser.add_argument('--trial-offset', type=float, action='append', help='Additional absolute offset from main; repeatable')
    parser.add_argument('--continuum', type=float, nargs=2, metavar=('LOW', 'HIGH'), help='Air-Angstrom normalization band (default: 5400 6200)')
    parser.add_argument('--exclude', type=float, nargs=2, action='append', metavar=('LOW', 'HIGH'), help='Excluded continuum band; replaces default 5550 5600; repeatable')
    parser.add_argument('--redshift', type=float, help='Optional topocentric redshift for fixed-window line diagnostics; not fitted')
    parser.add_argument('--recipe', help='Replay a saved hash-bound recipe, without overriding its settings')
    parser.add_argument('--output', help='Fresh subfolder under runs/DATE/efospec/diagnostics (default: unique UTC revision)')
    parser.add_argument('--project-root', default='.')


def settings(offset, radius=3., trial_offsets=(), continuum=(5400., 6200.), exclude=((5550., 5600.),), redshift=None):
    values = [offset, radius, *trial_offsets, *continuum, *(v for pair in exclude for v in pair)]
    if not np.isfinite(values).all() or radius <= 0 or offset == 0:
        raise ValueError('Offsets must be finite, nearby offset nonzero, and radius positive')
    offsets = [0., float(offset), *map(float, trial_offsets)]
    if len(set(offsets)) != len(offsets):
        raise ValueError('Each aperture centre must be distinct')
    if len(continuum) != 2 or continuum[0] >= continuum[1] or any(len(p) != 2 or p[0] >= p[1] for p in exclude):
        raise ValueError('Continuum and exclusion bounds must be increasing pairs')
    if redshift is not None and (not np.isfinite(redshift) or redshift <= -1):
        raise ValueError('Redshift must be finite and greater than -1')
    return dict(offset=float(offset), radius=float(radius), trial_offsets=list(map(float, trial_offsets)),
                continuum=list(continuum), exclude=[list(p) for p in exclude], redshift=redshift)


def extract_aperture(arrays, offset, radius):
    """Use native PypeIt weights; reject incomplete apertures rather than rescale."""
    from pypeit.core.extract import extract_boxcar
    a = arrays
    trace = np.asarray(a['trace'], float) + offset
    shape = a['data'].shape
    if len(shape) != 2 or trace.shape != (shape[0],) or not np.isfinite(trace).all():
        raise ValueError('Invalid saved image/trace geometry')
    for key in ('sky', 'ivar', 'mask', 'processed_bad_pixels', 'waveair'):
        if a[key].shape != shape:
            raise ValueError(f'Saved {key} shape differs from image')
    if a['sky_valid_rows'].shape != trace.shape:
        raise ValueError('Invalid saved sky row mask')
    if np.any(trace-radius < -.5) or np.any(trace+radius > shape[1]-.5):
        raise ValueError('Aperture leaves the saved spatial window; choose a smaller offset or radius')
    mask = ((a['mask'] == 0) & ~a['processed_bad_pixels'].astype(bool)
            & np.isfinite(a['data']) & np.isfinite(a['sky'])
            & np.isfinite(a['ivar']) & (a['ivar'] > 0) & np.isfinite(a['waveair']))
    # Nonfinite masked pixels must not contaminate the fractional sums via 0 * NaN.
    v = extract_boxcar(radius, trace, np.where(mask, a['data']-a['sky'], 0.),
                       np.where(mask, a['ivar'], 0.), mask, a['waveair'], np.where(mask, a['sky'], 0.))
    wave = v[0]
    valid = (v[5] & np.isclose(v[10], 2*radius, rtol=0, atol=1e-8)
             & a['sky_valid_rows'].astype(bool) & np.isfinite(v[1]) & np.isfinite(v[3]) & (v[3] > 0))
    if not np.isfinite(wave).all() or np.any(np.diff(wave) <= 0):
        raise ValueError('Extracted air wavelength grid must be finite and increasing')
    if not valid.any():
        raise ValueError('No complete valid aperture samples remain')
    return dict(wave_air=wave, counts=np.where(valid, v[1], np.nan),
                counts_sigma=np.where(valid, v[3], np.nan), valid_counts=valid, npix=v[10],
                trace_window=trace, trace_raw=trace+int(a['spatial_origin'])+99,
                offset_pixels=float(offset), aperture_radius_pixels=float(radius))


def calibrate(spectrum, parent, airmass):
    from astropy import units as u
    from pypeit.core.wave import airtovac
    from .native_flux import response_factor
    from .spectral_coverage import CoveragePolicy, INVALID, SCIENCE_WAVE_EXTRAPOLATED
    s = spectrum
    factor, supported, flags = response_factor(s['wave_air'], parent['sensitivity']['path'],
        parent['exptime_s'], airmass, coverage_policy=CoveragePolicy(wavelength='detector-review'), return_flags=True)
    lines = np.asarray(parent['arc']['reference_lines'], float)
    shift = parent['sky_flexure']['applied_shift_angstrom']
    if not len(lines) or not np.isfinite(lines).all() or not np.isfinite(shift):
        raise ValueError('Missing finite science wavelength support')
    flags[(s['wave_air'] < lines.min()+shift) | (s['wave_air'] > lines.max()+shift)] |= SCIENCE_WAVE_EXTRAPOLATED
    valid = s['valid_counts'] & supported
    flags[~valid] |= INVALID
    s.update(wave_vacuum=airtovac(s['wave_air']*u.AA).value,
             flux=np.where(valid, s['counts']*factor, np.nan),
             flux_sigma=np.where(valid, s['counts_sigma']*factor, np.nan),
             valid_flux=valid, calibration_flags=flags)
    return s


def write_spectrum(output, name, spectrum, parent, night, sky_degree):
    from astropy.io import fits
    s = spectrum
    np.savez_compressed(output/(name+'.npz'), **s)
    columns = []
    for key, column, unit in [('wave_air', 'WAVE_AIR', 'Angstrom'), ('counts', 'COUNTS', 'electron'),
            ('counts_sigma', 'COUNTS_SIGMA', 'electron'), ('flux', 'FLUX', 'erg s-1 cm-2 Angstrom-1'),
            ('flux_sigma', 'FLUX_SIGMA', 'erg s-1 cm-2 Angstrom-1'), ('trace_raw', 'TRACE_RAW', 'pixel')]:
        columns.append(fits.Column(name=column, format='D', unit=unit, array=s[key]))
    columns += [fits.Column(name='VALID_COUNTS', format='L', array=s['valid_counts']),
                fits.Column(name='VALID_FLUX', format='L', array=s['valid_flux']),
                fits.Column(name='CAL_FLAGS', format='I', array=s['calibration_flags'])]
    header = fits.Header(dict(OBJECT=parent['object'], NIGHT=night, EXPTIME=parent['exptime_s'],
        WAVEMED='air', SPECSYS='TOPOCENT', APRAD=s['aperture_radius_pixels'], TRACEOFF=s['offset_pixels'],
        EXPERIM=True, SKYMODEL='saved PypeIt', SKYDEG=int(sky_degree), EXTRACT='PypeIt boxcar'))
    header['COMMENT'] = 'Matched spatial regions; not a deblended SN/host decomposition.'
    fits.HDUList([fits.PrimaryHDU(header=header), fits.BinTableHDU.from_columns(columns, name='SPECTRUM')]).writeto(
        output/(name+'.fits'), checksum=True)
    np.savetxt(output/(name+'.asci'), np.column_stack([s[k] for k in (
        'wave_air', 'flux', 'flux_sigma', 'counts', 'counts_sigma', 'valid_counts', 'valid_flux', 'calibration_flags')]),
        header='wave_air_A flux_erg_s_cm2_A flux_sigma counts_electrons counts_sigma valid_counts valid_flux calibration_flags', fmt='%.10e')


def _json(path, value):
    path.write_text(json.dumps(value, indent=2, allow_nan=False)+'\n')


def _select(manifest, night, target, raw=None):
    run = json.loads(manifest.read_text())
    if run.get('night') != night:
        raise ValueError('Selected run does not match the requested observing night')
    selected = [r for r in run.get('results', []) if r.get('object') == target
                and (raw is None or Path(r['raw']).name == raw)]
    if len(selected) != 1:
        raise ValueError(f'Expected one successful {target} exposure, found {len(selected)}; select --raw if ambiguous')
    return selected[0]


def investigate(night, run, target, configuration, *, raw=None, project_root='.', output=None, expected_hashes=None):
    """Create a fresh diagnostic revision and hash-bind its inputs and outputs."""
    from astropy.io import fits
    import pypeit
    if pypeit.__version__ != '3.0.0':
        raise ValueError('nearby-light requires the pipeline PypeIt 3.0.0 environment')
    night = date.fromisoformat(night).isoformat()
    root = Path(project_root).resolve()
    epoch = root/'runs'/night/'efospec'
    manifest = Path(run).resolve()
    if manifest.is_dir():
        manifest /= 'run.json'
    if not manifest.is_relative_to(epoch.resolve()):
        raise ValueError('Select a run under runs/DATE/efospec for this observing night')
    config = settings(**configuration)
    if expected_hashes is not None:
        for path, digest in expected_hashes.items():
            if sha256(Path(path)) != digest:
                raise ValueError(f'Replay input hash mismatch: {path}')
    parent = _select(manifest, night, target, raw)
    protected = {str(manifest): sha256(manifest)}

    def protect(path, expected=None):
        path = Path(path).resolve()
        digest = sha256(path)
        if expected and digest != expected:
            raise ValueError(f'Saved input hash mismatch: {path}')
        protected[str(path)] = digest
        return path

    for key in ('raw', 'images', 'product', 'native_spec1d'):
        parent[key] = str(protect(parent[key], parent.get(key+'_sha256')))
    for key in ('sensitivity', 'extinction'):
        parent[key] = dict(parent[key])
        parent[key]['path'] = str(protect(parent[key]['path'], parent[key].get('sha256')))
    # response_factor loads the installed extinction file named in the response.
    from pypeit import dataPaths
    response_header = fits.getheader(parent['sensitivity']['path'])
    protect(dataPaths.extinction.get_file_path(response_header['EXTFILE']), parent['extinction']['sha256'])
    header = fits.getheader(parent['raw'])
    observed = datetime.fromisoformat(header['DATE-OBS'].replace('Z', '+00:00'))
    if (observed-timedelta(hours=12)).date().isoformat() != night or header['OBJECT'] != target:
        raise ValueError('Raw exposure night or target identity differs from the selected result')
    if not np.isclose(header['EXPTIME'], parent['exptime_s']):
        raise ValueError('Saved exposure time differs from raw metadata')
    # Protect accepted downloads, current report and report-selection pointers.
    for p in [Path(parent['product']).with_suffix('.asci'), epoch/'index.html', epoch/'index-portable.html',
              *epoch.glob('NightlyLog-*.html'), *epoch.glob('QC/*current.json'), *epoch.glob('nightly/*current.json')]:
        if p.is_file():
            protect(p)
    with np.load(parent['images'], allow_pickle=False) as archive:
        arrays = {key: archive[key].copy() for key in archive.files}
    required = {'data', 'sky', 'ivar', 'mask', 'processed_bad_pixels', 'waveair', 'trace',
                'spatial_origin', 'sky_valid_rows', 'sky_spatial_degree'}
    if missing := required-arrays.keys():
        raise ValueError(f'Saved PypeIt arrays missing: {sorted(missing)}')
    offsets = dict(main=0., nearby=config['offset'])
    offsets.update({f'trial_{i+1}': value for i, value in enumerate(config['trial_offsets'])})
    spectra = {name: calibrate(extract_aperture(arrays, offset, config['radius']), parent,
                               header['ESO TEL AIRM START']) for name, offset in offsets.items()}
    from .nearby_light_metrics import compare
    metrics = compare(spectra, config)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ')
    safe = re.sub(r'[^A-Za-z0-9.+-]', '_', target)
    output = Path(output).resolve() if output else epoch/'diagnostics'/f'{safe}-nearby-light-{stamp}'
    if not output.is_relative_to((epoch/'diagnostics').resolve()) or output == epoch/'diagnostics':
        raise ValueError('Output must be a fresh subfolder under runs/DATE/efospec/diagnostics')
    output.mkdir(parents=True, exist_ok=False)
    source_hashes = {str(p): sha256(p) for p in (Path(__file__), Path(__file__).with_name('nearby_light_metrics.py'),
        Path(__file__).with_name('nearby_light_plots.py'), Path(__file__).with_name('native_flux.py'),
        Path(__file__).with_name('spectral_coverage.py'), Path(__file__).with_name('figure_style.py'), root/'plot_style.py')}
    recipe = dict(schema_version=1, kind='nearby-light', night=night, run=str(manifest), target=target,
                  raw=Path(parent['raw']).name, settings=config,
                  input_sha256={p: h for p, h in protected.items() if not (p.endswith('.html') or p.endswith('current.json'))})
    _json(output/'recipe.json', recipe)
    _json(output/'parent-result.json', parent)
    for name, spectrum in spectra.items():
        write_spectrum(output, name, spectrum, parent, night, arrays['sky_spatial_degree'])
    result = dict(schema_version=1, kind='nearby-light', night=night, object=target, status='experimental',
                  settings=config, results=metrics, limitations=LIMITATIONS,
                  method='PypeIt matched boxcars on unchanged saved sky; complete apertures only',
                  raw_coordinates='zero-based raw spatial column = window + spatial_origin + 99',
                  parent_run=str(manifest), pypeit_version=pypeit.__version__, source_sha256=source_hashes,
                  parent_warnings='See parent-result.json for unchanged calibration, wavelength and identity evidence',
                  sky_degree=int(arrays['sky_spatial_degree']),
                  apertures_overlap=abs(config['offset']) < 2*config['radius'])
    from .nearby_light_plots import plot_comparison
    plot_comparison(output, target, arrays, spectra, config, metrics)
    _json(output/'comparison.json', result)
    _write_readme(output, result)
    for path, digest in protected.items():
        if sha256(Path(path)) != digest:
            raise ValueError(f'Protected input changed during diagnostic: {path}')
    _json(output/'verification.json', dict(protected_sha256=protected, parent_products_unchanged=True,
        nightly_report_changed=False, output_sha256={p.name: sha256(p) for p in output.iterdir() if p.is_file()}))
    return output


def _write_readme(output, result):
    rows = []
    for name, m in result['results'].items():
        ratio = m['continuum_fraction_of_main']
        shown = f'{ratio:.4f}' if ratio is not None else 'unavailable'
        rows.append(f"| [{name}]({name}.fits) | {m['offset_pixels']:+g} | {m['valid_flux_bins']} | {shown} |")
    text = f"# {result['object']} / Nearby-light investigation\n\nObserving night: {result['night']}. Experimental matched-aperture comparison.\n\n"
    text += 'The saved sky, accepted spectra and nightly report are unchanged.\n\n'
    text += f"Aperture radius: {result['settings']['radius']:g} pixels. Positive offsets increase the saved detector spatial coordinate.\n\n"
    text += '| Spectrum | Offset (pixels) | Valid flux bins | Mean continuum / main |\n|---|---:|---:|---:|\n'+'\n'.join(rows)+'\n\n'
    text += 'Each spectrum has FITS, ASCII and NPZ versions, with errors, validity masks and calibration flags. Wavelengths are observed air Angstrom; flux is erg/s/cm²/Angstrom. Partial apertures are NaN, never rescaled.\n\n'
    text += 'Continuum means use common valid native rows in the configured band/exclusions; a nonpositive main continuum yields no ratio. Normalized plots require positive continuum in both apertures. The shape panel uses labelled 30-Angstrom inverse-variance bins; its errors condition on the normalization. Files retain native samples.\n\n'
    text += 'Optional line measurements use the supplied topocentric redshift, vacuum line-window centres and air-wavelength integration widths. Halpha_NII is a blend integral. Incomplete windows are flagged and receive no EW. Errors include local continuum-fit covariance but exclude sky/model/calibration covariance. No redshift or source identity is inferred.\n\n'
    text += 'Figures: [spectra](FitQC_'+re.sub(r'[^A-Za-z0-9.+-]', '_', result['object'])+'_spectra_comparison.pdf), [apertures](FitQC_'+re.sub(r'[^A-Za-z0-9.+-]', '_', result['object'])+'_aperture_geometry.pdf); PDF plus 300-dpi JPG and PNG previews. Full-spectrum display uses 1–99% limits; downloads retain all samples.\n\n'
    text += '## Limitations\n\n'+'\n'.join('- '+s for s in result['limitations'])+'\n\n'
    text += 'Settings, input hashes and exact parent metadata are in `recipe.json`, `verification.json` and `parent-result.json`; numerical comparisons are in `comparison.json`. Replay into a new revision from the project root:\n\n'
    text += f"```sh\nefospec nearby-light {result['night']} --recipe {output/'recipe.json'}\n```\n"
    (output/'README.md').write_text(text)


def execute(args):
    if args.recipe:
        if any(getattr(args, key) is not None for key in ('run', 'target', 'raw', 'offset', 'radius', 'trial_offset', 'continuum', 'exclude', 'redshift')):
            raise ValueError('A saved recipe cannot be combined with selection or extraction overrides')
        recipe = json.loads(Path(args.recipe).read_text())
        if recipe.get('kind') != 'nearby-light' or recipe.get('schema_version') != 1 or recipe['night'] != args.night:
            raise ValueError('Recipe kind, schema or observing night differs')
        output = investigate(args.night, recipe['run'], recipe['target'], recipe['settings'], raw=recipe['raw'],
            expected_hashes=recipe['input_sha256'], project_root=args.project_root, output=args.output)
    else:
        if args.run is None or args.target is None or args.offset is None:
            raise ValueError('--run, --target and --offset are required without --recipe')
        config = settings(args.offset, 3. if args.radius is None else args.radius, args.trial_offset or (),
                          args.continuum or (5400., 6200.), args.exclude if args.exclude is not None else ((5550., 5600.),), args.redshift)
        output = investigate(args.night, args.run, args.target, config, raw=args.raw,
                             project_root=args.project_root, output=args.output)
    print(json.dumps(dict(output=str(output), summary=str(output/'README.md'), status='experimental')))
    return 0
