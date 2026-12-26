"""Experimental rapid reduction: archive calibration bridge + PypeIt extraction.

This deliberately does not masquerade as a native PypeIt calibration run.
Only the inspected 2x2 EFOSC2 Gr11/Gr13 Free-filter mode is enabled.
"""
import json
import re
import sys
import traceback
from pathlib import Path
import shutil
from dataclasses import replace

import numpy as np
from astropy.io import fits

from .archive_calibration import fit_arc
from .reduction_checks import check_flexure, setup_checks
from .inventory import inventory, sha256
from .naming import science_stem, exposure_basenames, product_name
from .setup_support import archive_setup_issue, setup_support


class UnsupportedSetupError(ValueError):
    code = 'unsupported_setup'
    action = 'Validate matching arc and sensitivity calibrations before enabling this setup.'

    def __init__(self, setup):
        self.support = setup_support(setup)
        self.action = ' '.join(self.support['development_required'])
        super().__init__(self.support['archive_issue'])


def save_run(output, run):
    """Replace the manifest atomically, retaining the last checkpoint on interruption."""
    pending = output/'run.json.tmp'
    pending.write_text(json.dumps(run, indent=2, allow_nan=False)+'\n')
    pending.replace(output/'run.json')


def target_hint(frame, legacy_root):
    """Use historical aperture geometry only; never use its measured flux."""
    h, setup = frame['metadata'], frame['setup']
    stem = science_stem(h['OBJECT'], h['DATE-OBS'], setup['grism'], setup['filter'], setup['slit'])
    for p in sorted(Path(legacy_root).rglob('ap'+stem+'_*')):
        match = re.search(r'^\s*center\s+([\d.]+)', p.read_text(), flags=re.M)
        if match:
            return float(match[1])-1, {'source':str(p), 'sha256':sha256(p),
                                       'association':'historical_aperture'}
    for p in sorted(Path(legacy_root).rglob(stem+'_*_ex.fits')):
        header = fits.getheader(p)
        if header.get('DATE-OBS') != h['DATE-OBS']:
            continue
        values = str(header.get('APNUM1','')).split()
        if len(values) == 4:
            return (float(values[2])+float(values[3]))/2-1, {
                'source':str(p), 'sha256':sha256(p), 'association':'historical_aperture'}
    # This is an acquisition-position hypothesis, not an astrometric identity.
    return 449., {'source':'nominal acquisition position in this dataset',
                  'association':'UNVERIFIED_target_association'}


def select_archive(frame, reference_root):
    setup, h = frame['setup'], frame['metadata']
    if archive_setup_issue(setup):
        raise UnsupportedSetupError(setup)
    base = Path(reference_root)/'archive/efosc'
    arcs = sorted((base/'arc'/setup['grism']/setup['filter']/setup['slit']).glob('*.fits'))
    if len(arcs) != 1:
        raise ValueError(f'exactly one reviewed archived arc required, found {len(arcs)}')
    candidates = []
    for p in sorted((base/'sens'/setup['grism']/setup['filter']).glob('*.fits')):
        sh = fits.getheader(p)
        if sh.get('MJD-OBS') is not None:
            candidates.append((abs(sh['MJD-OBS']-h['MJD-OBS']), p))
    candidates.sort()
    if not candidates or (len(candidates)>1 and candidates[0][0] == candidates[1][0]):
        raise ValueError('missing or tied archived sensitivity association')
    return arcs[0], candidates[0][1]


def extract_frame(frame, reference_root, output, hint, hint_info, waveair, arc_qa,
                  sensitivity, shift, sky_qa, *, basename=None, reviewed_source=None, spatial_half_width=70):
    import pypeit
    from .pypeit_adapter import EFOSpecEFOSC2Spectrograph

    if pypeit.__version__ != '3.0.0':
        raise ValueError('this runner is tested only with PypeIt 3.0.0')
    path = Path(frame['path'])
    h, setup = frame['metadata'], frame['setup']
    if basename is None:
        stem = science_stem(h['OBJECT'], h['DATE-OBS'], setup['grism'], setup['filter'], setup['slit'])
        registry = {p.name: fits.getheader(p).get('DATE-OBS') for p in (output/'products').glob('*_f.fits')}
        basename = product_name(stem, h['DATE-OBS'], registry, '_f')[:-7]
    filename = basename+'_f.fits'
    if (output/'products'/filename).exists():
        raise FileExistsError(f'product already exists: {filename}; use a fresh output directory')
    inst = EFOSpecEFOSC2Spectrograph()
    ny, nx = waveair.shape
    ymin = 4 if setup['grism']=='Gr11' else 0
    if type(spatial_half_width) is not int or not 70 <= spatial_half_width <= 200:
        raise ValueError('archive spatial half-width must be 70 to 200 detector pixels')
    xlo, xhi = max(0,int(hint)-spatial_half_width), min(nx,int(hint)+spatial_half_width+1)
    with fits.open(path) as hdus:
        det = inst.get_detector_par(1,hdus)
        data = hdus[0].data[ymin:1015,99+xlo:99+xhi].astype(float)*float(det['gain'][0])
    w = waveair[:,xlo:xhi]+shift
    from .extraction import extract_spectra
    from .products import PreparedExposure, export_spectrum
    context = PreparedExposure(frame, Path(reference_root), det, data, w, xlo, ymin,
                               hint, hint_info, arc_qa, Path(sensitivity), shift, sky_qa)
    from .extraction import SourceSelectionError
    from .local_sky import BackgroundSupportError
    arguments = {'bounded_background': True}
    background_selection = None
    if reviewed_source:
        from .reviewed_sources import prepare_reviewed_extraction
        arguments, identity, background_selection = prepare_reviewed_extraction(
            reviewed_source, frame, data, w, (ymin,99+xlo), output)
        context = replace(context, hint=identity['requested']['spat']-99, hint_info=identity)
    try:
        engine = extract_spectra(data, w, det, exposure_time=h['EXPTIME'],
                                read_noise=h['ESO DET OUT1 RON'], output=output,
                                basename=basename, target_position=hint-xlo, **arguments)
    except (SourceSelectionError,BackgroundSupportError) as exc:
        exc.diagnostics.update(spatial_origin_in_trimmed_image=xlo,
                               gain_e_per_adu=float(det['gain'][0]),
                               spatial_origin_in_raw_image=99+xlo,
                               spectral_origin_in_raw_image=ymin,
                               target_association=hint_info, sky_flexure=sky_qa,
                               raw_sha256=frame['sha256'], arc=arc_qa,
                               sensitivity={'path':str(sensitivity),'sha256':sha256(Path(sensitivity))},
                               extinction_sha256=sha256(Path(reference_root)/'standard/extinction/extinction_lasilla.dat'))
        raise
    if background_selection is not None:
        engine['background_fit']['selection'] = background_selection
    return export_spectrum(context, engine, 'primary', output, basename)


def reduce_night(input_dir, output_dir, reference_root, *, targets=None, include_standards=False,
                 plot_python=None, skip_report=False, reviewed_sources=None, incremental_plan=None):
    """Single-writer run with durable per-exposure results and explicit failures."""
    output = Path(output_dir).resolve()
    reference_root = Path(reference_root).resolve()
    if (output/'run.json').exists():
        raise FileExistsError('run.json exists; choose a new run directory to preserve source details')
    for sub in ('products','native','qa','QA/PNGs','source','errors'):
        (output/sub).mkdir(parents=True,exist_ok=True)
    from .night_selection import reduction_inventory
    report = reduction_inventory(input_dir)
    if report['errors'] or report['identity_conflicts']:
        raise ValueError('resolve unreadable inputs or conflicting archive identities first')
    roles = {'science','standard_candidate'} if include_standards else {'science'}
    frames = [f for f in report['frames'] if f['role'] in roles and 'duplicate_of' not in f
              and (not targets or f['metadata']['OBJECT'] in targets)]
    if not frames:
        raise ValueError('no matching raw exposures')
    if any(f['issues'] for f in frames):
        raise ValueError('selected frames have invalid metadata')
    from .reviewed_sources import load_reviewed_sources
    selections = load_reviewed_sources(reviewed_sources, frames)
    from .incremental import load_plan
    plan = load_plan(incremental_plan, report['frames'])
    basenames = exposure_basenames(report['frames'], (plan or {}).get('reserved_basenames', {}))
    if plan is not None:
        if set(plan['input_sha256']) != {f['path'] for f in frames}:
            raise ValueError('incremental plan does not match archive exposure selection')
        pending = {r['raw'] for r in plan['process']}
        frames = [f for f in frames if f['path'] in pending]
    readiness=setup_checks(report,output)
    import pypeit
    import astropy
    import scipy
    source_hashes={}
    for p in sorted(Path(__file__).parent.glob('*.py')):
        source_hashes[p.name]=sha256(p)
        shutil.copyfile(p,output/'source'/p.name)
    run = {'schema_version':1,'status':'EXPERIMENTAL','method':'archive_calibration_bridge_with_native_PypeIt_extraction',
           'input_dir':str(Path(input_dir).resolve()),'output_dir':str(output),
           'python':sys.executable,'pypeit_version':pypeit.__version__,'numpy_version':np.__version__,
           'python_version':sys.version.split()[0], 'astropy_version':astropy.__version__,
           'scipy_version':scipy.__version__, 'source_sha256':source_hashes,
           'limitations':['No raw arc, bias or flat calibration in this demonstration.',
                         'Archived IRAF line positions and sensitivity are imported; not native PypeIt calibration generation.',
                         'No telluric correction; absolute flux and red second-order contamination are unvalidated.',
                         'Red fringing remains because rapid processing applies no flat correction.',
                         'Source positions without a historical aperture remain unverified.',
                         'Resampling covariance is not stored; output uncertainty is diagonal only.'],
           'methodology_checks':{'setup':'setup-checks.json','flexure':'checks',
               'correlation_policy':'PypeIt comparison only; existing line gates determine the applied correction'},
           'targets':targets, 'reviewed_sources':selections, 'product_basenames':basenames,
           'execution_status':'running', 'results':[],'errors':[],'skipped':[]}
    run['reused_exposures'] = [dict(raw=r['raw'], source_run=r['source_run'], product=r['product'])
                               for r in plan['reuse']] if plan else []
    save_run(output, run)
    cache = {}
    for f in sorted(frames,key=lambda f:f['metadata']['MJD-OBS']):
        stage = 'archive_association'
        try:
            arc,sens = select_archive(f,reference_root)
            stage = 'archive_wavelength_fit'
            if str(arc) not in cache:
                cache[str(arc)]=fit_arc(arc)
            wave,arcqa=cache[str(arc)]
            stage = 'raw_geometry'
            raw = fits.getdata(f['path']).astype(float)
            ymin=4 if f['setup']['grism']=='Gr11' else 0
            data=raw[ymin:1015,99:950]
            if data.shape!=wave.shape:
                raise ValueError('archived arc and trimmed science geometry disagree')
            stage = 'sky_flexure'
            shift,skyqa=check_flexure(data,wave,output/'checks'/Path(f['path']).stem,
                {'raw':f['path'],'raw_sha256':f['sha256'],'object':f['metadata']['OBJECT'],
                 'setup':f['setup'],'arc':arcqa,'data_unit':'ADU',
                 'raw_pixel_origin_yx':[ymin,99]})
            stage = 'target_association'
            hint,hintinfo=target_hint(f,input_dir)
            print(f"Reducing {f['metadata']['OBJECT']} {f['setup']['grism']}: shift {shift:.3f} A",file=sys.stderr,flush=True)
            stage = 'extraction_and_export'
            options = {'reviewed_source':selections[Path(f['path']).name]} if Path(f['path']).name in selections else {}
            qa=extract_frame(f,reference_root,output,hint,hintinfo,wave,arcqa,sens,shift,skyqa,
                             basename=basenames[f['path']],**options)
            run['results'].append(qa)
        except UnsupportedSetupError as exc:
            run['skipped'].append({'path':f['path'], 'object':f['metadata']['OBJECT'],
                'reason':str(exc), 'code':exc.code, 'action':exc.action, 'setup':f['setup'],
                'pipeline_support':exc.support,
                'readiness':readiness.get(f['path'],{}), 'review_file':str(output/'setup-checks.json')})
        except Exception as exc:
            traceback.print_exc(file=sys.stderr)
            log = output/'errors'/(Path(f['path']).stem+'.log')
            log.write_text(traceback.format_exc())
            run['errors'].append({'path':f['path'],'object':f['metadata']['OBJECT'],'error':str(exc),
                'stage':stage, 'code':getattr(exc, 'code', 'reduction_error'),
                'exception_type':type(exc).__name__, 'traceback':str(log),
                'action':getattr(exc, 'action', 'Inspect the saved traceback and input configuration.'),
                'diagnostics':getattr(exc, 'diagnostics', {}), 'setup':f['setup']})
        finally:
            save_run(output, run)
    run['execution_status'] = ('partial' if run['results'] else 'failed') if run['errors'] or run['skipped'] else 'complete'
    save_run(output, run)
    if not skip_report:
        from .report import build_report
        try:
            run['report'] = build_report(output, plot_python=plot_python)
        except Exception as exc:
            traceback.print_exc(file=sys.stderr)
            run['report'] = {'status': 'incomplete', 'generation_error': str(exc)}
        save_run(output, run)
    return run
