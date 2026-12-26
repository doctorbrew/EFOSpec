"""Explicit backup flux calibration with an off-night, exact-setup standard.

The normal daily route keeps its same-night policy. This route never changes
saved counts, their wavelength correction, or the accepted nightly products.
"""
from copy import deepcopy
from pathlib import Path
import argparse
import json
from types import SimpleNamespace

import numpy as np

from .inventory import inspect_file, sha256
from .native_calibration import save_json
from .native_sky import wavelength_accepted


POLICY = 'provisional_offnight_standard'


def verify_files(files):
    for path, digest in files.items():
        if sha256(Path(path)) != digest:
            raise ValueError('Backup input changed: '+path)


def check_transfer(science, standard):
    from .daily_reduction import SETUP_KEYS
    if science['role'] != 'science' or standard['role'] != 'standard_candidate':
        raise ValueError('Select science and a verified standard candidate')
    if any(science['setup'][k] != standard['setup'][k] for k in SETUP_KEYS):
        raise ValueError('Off-night backup requires identical grism/filter/slit/binning/readout')
    if science['night'] == standard['night']:
        raise ValueError('Use the ordinary same-night response route')


def standard_warning(sky):
    """Preserve the normal standard policy: a failed sky shift is never applied."""
    if wavelength_accepted(sky):
        return ''
    if (sky.get('status') != 'unvalidated' or sky.get('shift_angstrom') != 0.
            or sky.get('applied_shift_angstrom') is not None
            or not sky.get('policy','').startswith('raw_arc_only; standard sky check')):
        raise ValueError('Standard must retain validated sky or explicitly unshifted arc wavelengths')
    return ' Standard sky/flexure unvalidated; standard retains arc wavelengths.'


def prepare_standard(input_dir, raw, output, *, night, arc=None, flats=(), wavelength_coverage="detector"):
    """Reduce just one named standard on its own observing night."""
    from .night_selection import reduction_inventory
    from .native_readiness import assess_native_readiness
    from .native_reduction import prepare
    from .filtered_reduction import export_counts, fit_standard_response
    from .run_record import snapshot_sources
    from .spectral_coverage import nightly_coverage_policy, shifted_arc_limits
    coverage=nightly_coverage_policy({},wavelength_coverage)
    frame = inspect_file(Path(raw).resolve())
    if frame['role'] != 'standard_candidate' or frame['night'] != night.replace('-', ''):
        raise ValueError('Standard must belong to the explicitly named observing night')
    inv = reduction_inventory(input_dir)
    selected = next(e for e in assess_native_readiness(inv)['exposures'] if e['path'] == frame['path'])
    if arc:
        from .planning import _select
        selected['raw_calibrations']['arc'] = _select(frame,
            [f for f in inv['frames'] if f['role']=='arc'], 'arc', explicit=[str(Path(arc).resolve())])
    if flats:
        from .planning import compatibility
        frames = [inspect_file(Path(p).resolve()) for p in flats]
        if (len({f['path'] for f in frames}) < 3 or
                any(f['role'] != 'flat' or compatibility(frame,f,'flat') for f in frames) or
                len({(f['night'],f['metadata'].get('ESO OBS ID')) for f in frames}) != 1):
            raise ValueError('Explicit flats need three distinct compatible frames in one observing group')
        selected['raw_calibrations']['flat'] = dict(status='selected',
            files=[f['path'] for f in frames],sha256=[f['sha256'] for f in frames],
            source='explicit_raw',policy='Explicit backup standard flat group; dates retained',
            time_separation_days=abs(np.mean([f['metadata']['MJD-OBS'] for f in frames])-frame['metadata']['MJD-OBS']))
    output = Path(output).resolve(); output.mkdir(parents=True, exist_ok=False)
    record = dict(night=night, method='backup_standard_response', frame=frame,
                  status='running', wavelength_coverage=wavelength_coverage, arc_override=arc, flat_overrides=list(flats), source_sha256=snapshot_sources(output))
    save_json(output/'run.json', record)
    try:
        prepared = prepare(frame, selected['raw_calibrations'], output/'standard', 548.,
                           arc_supported_only=coverage.wavelength=='arc-bracket', adaptive_window=True, validation_policy='full-spectrum')
        counts, objects = export_counts(prepared, output/'standard', wavelength_coverage=coverage.wavelength)
        fit = fit_standard_response(frame, objects, output/'standard',
            wavelength_limits=shifted_arc_limits(prepared['arc'],prepared['shift']) if coverage.wavelength=='detector-review' else None)
        record.update(counts=counts, fit=fit, status=fit['status'])
        if fit['status'] != 'response_built_unvalidated':
            raise ValueError(fit['error'])
    except Exception as exc:
        record.update(status='failed', error=str(exc))
        raise
    finally:
        save_json(output/'run.json', record)
    return record


def apply_backup(parent, standard_run, raw, output, *, night):
    """Apply an explicit response to verified saved counts; never re-extract."""
    from astropy import units as u
    from pypeit.core.wave import vactoair
    from pypeit.specobjs import SpecObjs
    from .native_calibrations import load_calibrations, validate_associations
    from .extraction import saved_processed_planes
    from .products import PreparedExposure, export_spectrum
    from .run_record import snapshot_sources
    parent = Path(parent).resolve(); standard_run = Path(standard_run).resolve()
    old = json.loads((parent/'run.json').read_text())
    standard = json.loads((standard_run/'run.json').read_text())
    if old['night'] != night or old.get('execution_status') not in ('complete', 'partial'):
        raise ValueError('Select a completed parent for the named science night')
    frame = inspect_file(Path(raw).resolve())
    if frame['night'] != night.replace('-', ''):
        raise ValueError('Science exposure belongs to another observing night')
    check_transfer(frame, standard['frame'])
    if standard['status'] != 'response_built_unvalidated':
        raise ValueError('Standard has no successfully built response')
    standard_note = standard_warning(standard['counts']['sky_flexure'])
    candidates = {c['raw']: c for c in old.get('counts', [])+old.get('review_counts', [])}
    counts = candidates[frame['path']]
    if counts['raw_sha256'] != frame['sha256'] or counts['setup'] != frame['setup']:
        raise ValueError('Science counts identity changed')
    if counts['flux_calibrated'] or not wavelength_accepted(counts['sky_flexure']):
        raise ValueError('Backup response requires wavelength-validated, unfluxed counts')
    if counts['background'].get('pypeit_exit_status') != 0 or counts['background'].get('minimum_side_samples', 0) < 5:
        raise ValueError('Backup response requires successful two-sided background support')
    inputs = {str(parent/'run.json'): sha256(parent/'run.json'),
              str(standard_run/'run.json'): sha256(standard_run/'run.json')}
    for c in (counts, standard['counts']):
        required = {c[k] for k in ('product', 'ascii', 'native_spec1d', 'native_spec2d', 'images')}
        if not required.issubset(c['product_sha256']):
            raise ValueError('Saved counts lack required product hashes')
        inputs.update(c['product_sha256'])
        inputs[str(Path(c['calibration_directory'])/'calibration.json')] = c['calibration_manifest_sha256']
    response = deepcopy(standard['fit']['response'])
    if (response['standard_raw'] != standard['frame']['path'] or
            response['standard_sha256'] != standard['frame']['sha256']):
        raise ValueError('Response belongs to a different standard')
    for path, digest in [(response['path'], response['sha256']),
                         (response['standard_raw'], response['standard_sha256']),
                         (response['extinction']['path'], response['extinction']['sha256'])]:
        inputs[path] = digest
    verify_files(inputs)
    bundles = []
    for f, c in ((frame, counts), (standard['frame'], standard['counts'])):
        bundle = load_calibrations(c['calibration_directory'])
        validate_associations(f, bundle['record']['associations'])
        if bundle['record']['setup'] != f['setup']:
            raise ValueError('Calibration setup changed')
        bundles.append(bundle)
        inputs.update(bundle['record']['raw_inputs'])
    verify_files(inputs)
    gap = abs(frame['metadata']['MJD-OBS']-standard['frame']['metadata']['MJD-OBS'])
    label = ('Provisional flux calibration - off-night standard '
             f"{standard['frame']['metadata']['OBJECT']} ({standard['night']}); "
             f"{frame['setup']['grism']}/{frame['setup']['filter']}/{frame['setup']['slit']}; "
             f'{gap:.2f} days apart. Absolute flux and response transfer unvalidated.'+standard_note)
    response.update(selection='explicit off-night exact-setup backup', night=standard['night'],
                    setup=standard['frame']['setup'], separation_days=gap,
                    standard_wavelength_status=standard['counts']['sky_flexure'],
                    independent_flux_validation=False)
    calibration = dict(mode='native_raw_only', flux_policy=POLICY, backup_label=label,
        sensitivity=response, extinction=response['extinction'],
        groups=[str(b['directory']) for b in bundles],
        raw_inputs={p:h for b in bundles for p,h in b['record']['raw_inputs'].items()})
    if counts.get('wavelength_coverage')=='detector-review':
        from .spectral_coverage import CoveragePolicy
        calibration['coverage_policy']=CoveragePolicy(wavelength='detector-review').record()
    with np.load(counts['images']) as saved:
        arrays = {k:saved[k] for k in saved.files}
    objects = SpecObjs.from_fitsfile(counts['native_spec1d'])
    if len(objects) != 1:
        raise ValueError('Saved counts must identify one extracted source')
    selection = deepcopy(counts['selection'])
    hint_info = dict(selection, association=('operator_selected' if selection.get('identity_confirmed')
                                           else 'UNVERIFIED_target_association'))
    engine = dict(objects={'primary':objects}, found=objects,
        arrays=[arrays['sky'], arrays['object_model'], arrays['ivar'], SimpleNamespace(mask=arrays['mask'])],
        selection={k:arrays[k] for k in ('sky_input_mask','found_traces','found_names','sky_mask_stage',
                   'sky_accepted_mask','sky_valid_rows','sky_side_counts','sky_spatial_degree')},
        sky_policy='bounded_two_sided_pypeit', background_fit=counts['background'], source_selection=selection)
    arc = dict(bundles[0]['record']['wavelength'], arc=bundles[0]['record']['associations']['arc']['files'][0],
               reference_lines=vactoair(np.asarray(bundles[0]['record']['wavelength']['reference_lines_vacuum'])*u.AA).value.tolist())
    output = Path(output).resolve(); output.mkdir(parents=True, exist_ok=False)
    for name in ('products','native','qa'):(output/name).mkdir()
    run = dict(night=night, method='backup_offnight_flux', flux_policy=POLICY,
        status='PROVISIONAL', execution_status='running', input_dir=old['input_dir'], output_dir=str(output),
        parent_run=str(parent), parent_sha256=inputs[str(parent/'run.json')],
        input_sha256=inputs, source_sha256=snapshot_sources(output), results=[], errors=[], skipped=[],
        independent_flux_validation=False, limitations=[label, 'Slit losses, transparency changes and response uncertainty are not included in statistical errors.'])
    save_json(output/'run.json', run)
    try:
        sky = counts['sky_flexure']
        context = PreparedExposure(frame, output, objects[0].DETECTOR, arrays['data'], arrays['waveair'],
            counts['raw_spatial_origin']-99, counts['raw_spectral_origin'], 548.-99,
            hint_info, arc, Path(response['path']), sky['shift_angstrom'], sky, calibration,
            saved_processed_planes(arrays))
        basename = Path(counts['product']).name.removesuffix('_counts.fits')
        result = export_spectrum(context, engine, 'primary', output, basename)
        if result['valid_flux_fraction'] <= 0:raise ValueError('No supported flux samples')
        result.update(native_spec2d=counts['native_spec2d'],
                      native_spec2d_sha256=counts['product_sha256'][counts['native_spec2d']],
                      counts_product=counts['product'], interpretation=label)
        result['product_sha256'] = {str(p):sha256(p) for p in (Path(result['product']),
            Path(result['product']).with_suffix('.asci'), Path(result['native_spec1d']), Path(result['images']))}
        quality=result.get('calibration_coverage',{}).get('quality_ascii')
        if quality:result['product_sha256'][quality]=sha256(Path(quality))
        save_json(output/'qa'/(basename+'.json'),result)
        verify_files(inputs)
        run['results'].append(result);run['execution_status']='complete'
    except Exception as exc:
        run['errors'].append(dict(path=frame['path'],object=frame['metadata']['OBJECT'],error=str(exc)))
        run['execution_status']='failed'
        raise
    finally:save_json(output/'run.json',run)
    return run


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    commands=parser.add_subparsers(dest='command',required=True)
    standard=commands.add_parser('standard');standard.add_argument('input_dir');standard.add_argument('--arc')
    standard.add_argument('--flat',action='append',default=[])
    standard.add_argument('--wavelength-coverage',choices=['detector','arc-bracket'],default='detector')
    apply=commands.add_parser('apply');apply.add_argument('parent');apply.add_argument('--standard-run',required=True)
    for command in (standard,apply):
        command.add_argument('--night',required=True);command.add_argument('--raw',required=True);command.add_argument('--output',required=True)
    a=parser.parse_args()
    if a.command=='standard':prepare_standard(a.input_dir,a.raw,a.output,night=a.night,arc=a.arc,flats=a.flat,wavelength_coverage=a.wavelength_coverage)
    else:apply_backup(a.parent,a.standard_run,a.raw,a.output,night=a.night)


if __name__=='__main__':main()
