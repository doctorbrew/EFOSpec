"""Explicit arc-template recovery and independent standard-transfer diagnostics."""
import json
from pathlib import Path

import numpy as np

from .inventory import sha256
from .recovery_workflow import dated_output, _read, _write


def recover_calibration(parent, raw, template, output):
    from .native_calibrations import build_calibrations
    parent, output = dated_output(parent, output)
    before = sha256(parent/'run.json')
    frames = [f for f in _read(parent/'inputs.json')['frames'] if Path(f['path']).name == raw]
    if len(frames) != 1:
        raise ValueError('Unknown or ambiguous raw exposure')
    frame = frames[0]
    associations = [e['raw_calibrations'] for e in _read(parent/'setup-checks.json')['exposures'] if e['path'] == frame['path']]
    if len(associations) != 1:
        raise ValueError('Missing or ambiguous raw calibration associations')
    output.mkdir(parents=True, exist_ok=False)
    result = dict(schema='efospec-calibration-recovery/1', status='running', parent_run=str(parent),
                  parent_sha256=before, raw=frame['path'], raw_sha256=frame['sha256'], science_validated=False)
    try:
        bundle = build_calibrations(frame, associations[0], output/'calibration', arc_template=template)
        if sha256(parent/'run.json') != before:
            raise ValueError('Parent reduction changed during calibration recovery')
        result.update(status='experimental_complete', calibration_group=str(bundle['directory']),
                      calibration_sha256=sha256(bundle['directory']/'calibration.json'),
                      template=bundle['record']['arc_template'], wavelength=bundle['record']['wavelength'])
    except BaseException as exc:
        result.update(status='failed', error=f'{type(exc).__name__}: {exc}')
        raise
    finally:
        _write(output/'recovery.json', result)
    return result


def check_standard_transfer(run, output):
    """Evaluate other-star responses without editing accepted products or flags."""
    from pypeit.specobjs import SpecObjs
    from .native_acceptance import standard_recovery
    from .native_sky import wavelength_accepted
    from .standard_reference import standard_reference
    run = Path(run).resolve(); manifest = _read(run/'run.json')
    # A recovered standard run is itself under QC; use its recorded parent to
    # keep this new diagnostic beside the trials, never inside accepted products.
    parent = Path(manifest.get('parent_run', run)).resolve()
    _, output = dated_output(parent, output)
    before = sha256(run/'run.json')
    standards = {s['frame']['path']:s for s in manifest.get('standards', [])}
    results = [r for r in manifest.get('results', []) if r['raw'] in standards]
    if not results:
        raise ValueError('No flux-exported standards with saved native counts')
    output.mkdir(parents=True, exist_ok=False)
    record = dict(schema='efospec-standard-transfer/1', run=str(run), run_sha256=before,
                  status='running', spectra=[], errors=[], independent_absolute_flux_validated=False,
                  limitations=['Ratios diagnose transfer, not absolute accuracy.',
                    'No grey rescaling, new calibration acceptance or product edits are applied.'])
    try:
        for result in results:
            try:
                own = standards[result['raw']]; frame = own['frame']; counts = own['counts']
                response = result['sensitivity']; other = standards.get(response['standard_raw'])
                if other is None or other['frame']['sha256'] == frame['sha256']:
                    raise ValueError('Cross-standard check requires a different saved standard exposure')
                if frame['setup'] != other['frame']['setup']:
                    raise ValueError('Cross-standard setups differ')
                expected_night = str(manifest['night']).replace('-', '')
                if any(str(s['frame'].get('night', '')).replace('-', '') != expected_night for s in (own, other)):
                    raise ValueError('Cross-standard exposures are not from this observing night')
                if not wavelength_accepted(result['sky_flexure']) or not wavelength_accepted(other['counts']['sky_flexure']):
                    raise ValueError('Cross-standard wavelengths are unvalidated')
                inputs = {}
                for standard in (own, other):
                    if sha256(Path(standard['frame']['path'])) != standard['frame']['sha256']:
                        raise ValueError('Raw standard changed')
                    for path, checksum in standard['counts']['product_sha256'].items():
                        if sha256(Path(path)) != checksum: raise ValueError('Standard count product changed')
                        inputs[path] = checksum
                    inputs[standard['frame']['path']] = standard['frame']['sha256']
                if sha256(Path(response['path'])) != response['sha256']:
                    raise ValueError('Response changed')
                response_record = _read(Path(response['path']).with_suffix('.json'))
                inputs[response['path']] = response['sha256']
                inputs[str(Path(response['path']).with_suffix('.json'))] = sha256(Path(response['path']).with_suffix('.json'))
                if response_record['standard_sha256'] != other['frame']['sha256']:
                    raise ValueError('Response provenance differs from the other standard')
                reference = standard_reference(frame, output/'physical-references')
                spectrum = SpecObjs.from_fitsfile(counts['native_spec1d'])
                if len(spectrum) != 1: raise ValueError('Ambiguous native standard extraction')
                check, arrays = standard_recovery(frame, spectrum[0], response['path'], reference)
                if not check['independent_exposure']:
                    raise ValueError('Self-calibration is not a cross-standard check')
                if any(sha256(Path(path)) != checksum for path, checksum in inputs.items()):
                    raise ValueError('Standard transfer inputs changed during evaluation')
                name = Path(frame['path']).stem
                np.savez_compressed(output/(name+'.npz'), **arrays)
                ratio = check['continuum_transfer']['grey_ratio']
                warning = ('Cross-standard continuum scale could not be measured; absolute flux remains unvalidated.' if ratio is None else
                           f'Cross-standard continuum scale is {ratio:.3f} times the reference; absolute flux remains unvalidated. No grey rescaling applied.')
                record['spectra'].append(dict(object=result['object'], raw=frame['path'],
                    input_sha256=inputs, response_sha256=response['sha256'], cross_standard=check, flux_warning=warning,
                    arrays=str(output/(name+'.npz')), arrays_sha256=sha256(output/(name+'.npz'))))
            except Exception as exc:
                record['errors'].append(dict(raw=result['raw'], error=f'{type(exc).__name__}: {exc}'))
        if sha256(run/'run.json') != before: raise ValueError('Standard run changed during checks')
        record['status'] = 'complete' if not record['errors'] else 'incomplete'
    except BaseException as exc:
        record.update(status='failed', error=f'{type(exc).__name__}: {exc}')
        raise
    finally:
        _write(output/'standard-transfer.json', record)
    return record


def add_arguments(commands):
    arc = commands.add_parser('refit-arc-from-template', aliases=['recover-calibration'],
        help='Refit the current raw arc using a verified exact-setup native template')
    arc.set_defaults(command='recover-calibration')
    arc.add_argument('path'); arc.add_argument('--raw', required=True)
    arc.add_argument('--template', required=True); arc.add_argument('--output', required=True)
    transfer = commands.add_parser('check-standard-flux-scale', aliases=['check-standard-transfer'],
        help='Compare flux scales between independently observed standard stars')
    transfer.set_defaults(command='check-standard-transfer')
    transfer.add_argument('path'); transfer.add_argument('--output', required=True)


def execute(args):
    result = (recover_calibration(args.path, args.raw, args.template, args.output)
              if args.command == 'recover-calibration' else check_standard_transfer(args.path, args.output))
    print(json.dumps(result, indent=2, allow_nan=False))
    return int(result['status'] in {'failed', 'incomplete'})
