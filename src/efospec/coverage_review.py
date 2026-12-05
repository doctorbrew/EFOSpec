"""Isolated single-night coverage experiments, never selected nightly deliveries.

Run with ``python -m efospec.coverage_review DATE --run RUN --target NAME``.
The saved run supplies hash-verified raw/calibration/source associations only;
counts, backgrounds and responses are recomputed in a new revision.
"""
import argparse
from contextlib import redirect_stdout, redirect_stderr
from datetime import date, datetime, timezone
import json
from pathlib import Path
import traceback

from .inventory import inspect_file, sha256
from .spectral_coverage import CoveragePolicy, shifted_arc_limits


def select_inputs(run, night, target, science_frame):
    from .daily_reduction import matches
    if run.get('night')!=night or science_frame['night']!=date.fromisoformat(night).strftime('%Y%m%d'):
        raise ValueError('coverage review requires one matching observing night')
    rows=[r for r in run.get('results',[]) if r.get('object')==target and r.get('role')=='science']
    if len(rows)!=1 or rows[0]['raw']!=science_frame['path']:
        raise ValueError('coverage review requires exactly one saved science exposure for the target')
    standards=[s for s in run.get('standards',[]) if s['frame'].get('role')=='standard_candidate'
               and matches(science_frame,s['frame'])]
    if not standards:raise ValueError('no same-night exact-setup standard exposures')
    if len({s['frame']['path'] for s in standards})!=len(standards):
        raise ValueError('duplicate standard exposure associations')
    return rows[0],standards


def review_coverage(source, output, *, night, target, policy=None, reviewed_sources=None, render=True,
                    rebuild_calibrations=False):
    from .native_reduction import prepare
    from .native_calibration import save_json
    from .daily_reduction import matches
    from .native_calibrations import load_calibrations, validate_associations
    from .filtered_reduction import export_counts, fit_standard_response
    from .reviewed_sources import load_reviewed_sources
    from .nightly_review import validation_policy
    from .products import PreparedExposure, export_spectrum
    from .standard_reference import standard_reference
    from .native_acceptance import standard_recovery
    from .coverage_diagnostics import arc_edge_holdouts, response_edge_holdouts, transfer_bins, plot_review
    from .run_record import snapshot_sources
    from pypeit.wavecalib import WaveCalib
    import numpy as np
    import pypeit

    policy=policy or CoveragePolicy()
    source,output=Path(source).resolve(),Path(output).resolve()
    manifest=source/'run.json';parent=json.loads(manifest.read_text())
    candidates=[r for r in parent.get('results',[]) if r.get('object')==target and r.get('role')=='science']
    if len(candidates)!=1:raise ValueError('select a saved run with exactly one science exposure for the target')
    science=inspect_file(Path(candidates[0]['raw']))
    original,standards=select_inputs(parent,night,target,science)
    if science['setup']['grism'] not in {'Gr11','Gr13'} or science['setup']['filter']!='Free':
        raise ValueError('coverage review currently supports optical Gr11/Gr13 Free only')
    root=Path(__file__).resolve().parents[2]
    allowed=root/'runs'/night/'efospec'
    if not output.is_relative_to(allowed) or output==allowed:
        raise ValueError('coverage review output must be a new directory within runs/DATE/efospec/')
    if source.is_relative_to(output) or output.is_relative_to(source):
        raise ValueError('coverage review must be separate from its original reduction')
    if output.exists():raise FileExistsError('coverage review requires a fresh revision directory')
    if science['sha256']!=original['raw_sha256']:raise ValueError('science raw identity changed')
    sources=reviewed_sources or source.parent/'reviewed-sources.json'
    if reviewed_sources is not None and not Path(reviewed_sources).is_file():
        raise ValueError('specified reviewed-source file does not exist')
    selections=load_reviewed_sources(sources if Path(sources).is_file() else None,[science])
    selection=selections.get(Path(science['path']).name)
    if original.get('target',{}).get('method')=='reviewed_raw_coordinate_reselection' and selection is None:
        raise ValueError('saved reviewed source requires its explicit recipe for re-extraction')
    protected={str(manifest):sha256(manifest)}
    # Preserve the selected original tree, raw files, report and selection pointer.
    for path in source.rglob('*'):
        if path.is_file():protected[str(path)]=sha256(path)
    for path in (allowed/'index.html',allowed/'nightly/current.json',Path(sources)):
        if path.is_file():protected[str(path)]=sha256(path)
    entries=[]
    for s in standards:
        f=inspect_file(Path(s['frame']['path']))
        if f['sha256']!=s['frame']['sha256'] or not matches(science,f):
            raise ValueError('standard raw identity or setup changed')
        entries.append((f,s['counts']))
    science_counts=[c for c in parent.get('counts',[]) if c['raw']==science['path']]
    if len(science_counts)!=1:raise ValueError('saved science counts/calibration association is ambiguous')
    entries.append((science,science_counts[0]))
    for f,c in entries:
        group=load_calibrations(c['calibration_directory'])
        validate_associations(f,group['record']['associations'])
        protected[f['path']]=f['sha256']
        for path,digest in group['record']['raw_inputs'].items():protected[path]=digest
        for path,digest in c['product_sha256'].items():
            if sha256(Path(path))!=digest:raise ValueError('saved extraction product changed')
    output.mkdir(parents=True,exist_ok=False)
    run=dict(schema_version=1,night=night,target=target,method='spectral_coverage_review',
        status='running',accepted_science_delivery=False,independent_flux_validation=False,
        source_run=str(source),source_manifest_sha256=protected[str(manifest)],
        coverage_policy=policy.record(),rebuild_calibrations=bool(rebuild_calibrations),original_product=original['product'],
        original_standard_raw=original['sensitivity']['standard_raw'],
        pypeit_version=pypeit.__version__,source_sha256=snapshot_sources(output),
        results=[],review_products=[],counts=[],standards=[],transfers=[],errors=[],
        protected_sha256=protected,limitations=[
            'Review only: no nightly pointer, classification or accepted product is updated.',
            'Response extrapolation and science/standard wavelength extrapolation have separate pixel flags.',
            'Finite flux, sky-line alignment and arc-edge holdouts do not validate unanchored blue wavelengths.',
            'Statistical errors omit response, wavelength, slit-loss and transparency systematics.'])
    save_json(output/'run.json',run)
    prepared_science=None;fitted=[];rebuilt={}
    for frame,old_counts in entries:
        folder=output/'extractions'/Path(frame['path']).stem;folder.mkdir(parents=True)
        print('Extracting '+frame['metadata']['OBJECT']+' '+Path(frame['path']).name,flush=True)
        try:
            with (folder/'execution.log').open('w') as stream,redirect_stdout(stream),redirect_stderr(stream):
                bundle=load_calibrations(old_counts['calibration_directory'])
                chosen=selection if frame['role']=='science' else None
                cache=rebuilt.get(str(bundle['directory'])) if rebuild_calibrations else bundle['directory']
                p=prepare(frame,bundle['record']['associations'],folder,548.,cached=cache,
                    arc_supported_only=policy.wavelength=='arc-bracket',adaptive_window=True,
                    reviewed_source=chosen,validation_policy=validation_policy(chosen))
                if rebuild_calibrations:rebuilt[str(bundle['directory'])]=p['bundle']['directory']
                record,objects=export_counts(p,folder,wavelength_coverage=policy.wavelength)
                p['engine']['objects']['primary']=objects
                run['counts'].append(record)
                # With a raw rebuild, diagnose the model actually used for
                # these new counts, not the source revision's cached arc fit.
                files=list((p['bundle']['directory']/'Calibrations').glob('WaveCalib_*.fits'))
                if len(files)!=1:raise ValueError('ambiguous cached wavelength model')
                fit=WaveCalib.from_file(files[0]).wv_fits[0];mask=np.asarray(fit.pypeitfit.gpm,dtype=bool)
                record['arc_edge_holdouts']=arc_edge_holdouts(np.asarray(fit.pixel_fit)[mask],
                    np.asarray(fit.wave_fit)[mask],len(fit.pypeitfit.fitc)-1,len(fit.wave_soln))
                if frame['role']=='standard_candidate':
                    limits=shifted_arc_limits(p['arc'],p['shift'])
                    result=fit_standard_response(frame,objects,folder,wavelength_limits=limits)
                    entry=dict(frame=frame,counts=record,fit=result)
                    run['standards'].append(entry)
                    if result['status']!='response_built_unvalidated':raise ValueError(result.get('error',result['status']))
                    reference=standard_reference(frame,folder/'physical-references')
                    entry['response_edge_holdouts']=response_edge_holdouts(frame,objects[0],reference)
                    fitted.append((entry,p,objects[0],reference))
                else:
                    prepared_science=p
        except Exception as exc:
            (folder/'error.log').write_text(traceback.format_exc())
            run['errors'].append(dict(raw=frame['path'],stage='extraction_or_response',error=str(exc),
                                     diagnostics=getattr(exc,'diagnostics',{})))
        finally:save_json(output/'run.json',run)
    for entry,std,_,_ in fitted:
        if prepared_science is None:break
        p=prepared_science;response=entry['fit']['response']
        folder=output/'response-comparisons'/Path(entry['frame']['path']).stem
        for sub in ('products','native','qa','QA/PNGs'):(folder/sub).mkdir(parents=True,exist_ok=True)
        try:
            with (folder/'execution.log').open('w') as stream,redirect_stdout(stream),redirect_stderr(stream):
                calibration=dict(mode='native_raw_only',coverage_policy=policy.record(),
                    sensitivity=dict(response,selection='explicit same-night exact-setup coverage comparison',
                                     standard_wavelength_status=std['sky']),extinction=response['extinction'],
                    raw_inputs={**std['bundle']['record']['raw_inputs'],**p['bundle']['record']['raw_inputs']},
                    groups=list(dict.fromkeys([str(std['bundle']['directory']),str(p['bundle']['directory'])])))
                context=PreparedExposure(science,output,p['detector'],p['data'],p['waveair'],p['xlo']-99,p['ylo'],
                    449.,original['target'],p['arc'],Path(response['path']),p['shift'],p['sky'],calibration,p['processed'])
                result=export_spectrum(context,p['engine'],'primary',folder,p['basename'])
                if result['valid_flux_fraction']<=0:raise ValueError('no finite calibrated flux bins')
                run['review_products'].append(result)
        except Exception as exc:
            (folder/'error.log').write_text(traceback.format_exc())
            run['errors'].append(dict(stage='flux_export',standard_raw=entry['frame']['path'],error=str(exc)))
        finally:save_json(output/'run.json',run)
    for train,_,_,_ in fitted:
        for test,_,spectrum,reference in fitted:
            if train['frame']['sha256']==test['frame']['sha256']:continue
            try:
                qa,arrays=standard_recovery(test['frame'],spectrum,train['fit']['response']['path'],reference,
                                            coverage_policy=policy)
                name=Path(train['frame']['path']).stem+'-to-'+Path(test['frame']['path']).stem
                np.savez_compressed(output/(name+'.npz'),**arrays)
                run['transfers'].append(dict(qa,label=train['fit']['response']['standard_name']+' to '+reference['name'],
                    response=train['fit']['response']['path'],arrays=str(output/(name+'.npz')),
                    continuum_bins=transfer_bins(arrays)))
            except Exception as exc:run['errors'].append(dict(stage='standard_transfer',error=str(exc)))
    run['preserved_inputs_unchanged']=all(Path(p).is_file() and sha256(Path(p))==digest for p,digest in protected.items())
    if not run['preserved_inputs_unchanged']:run['errors'].append(dict(stage='preservation',error='protected input changed'))
    run['status']='partial' if run['errors'] else 'complete_review_only'
    save_json(output/'run.json',run)
    if render:
        run['plots']=plot_review(run,output/'plots')
        save_json(output/'run.json',run)
    return run


def add_arguments(p):
    p.add_argument('night',help='One observing date YYYY-MM-DD')
    p.add_argument('--run',required=True,type=Path,help='Saved native reduction directory containing run.json')
    p.add_argument('--target',required=True,help='Exact target name with one saved science exposure')
    p.add_argument('--output',type=Path,help='Fresh directory under runs/DATE/efospec/; default: coverage/UTC timestamp')
    p.add_argument('--reviewed-sources',type=Path)
    p.add_argument('--wavelength-coverage',choices=['arc-bracket','detector-review'],default='arc-bracket')
    p.add_argument('--extrap-blu',type=float,default=0.)
    p.add_argument('--extrap-red',type=float,default=0.);p.add_argument('--skip-plots',action='store_true')
    p.add_argument('--rebuild-calibrations',action='store_true',
                   help='Build fresh masters from the same raw associations; required after gain-convention changes')
def execute(a):
    date.fromisoformat(a.night)
    policy=CoveragePolicy(a.wavelength_coverage,a.extrap_blu,a.extrap_red)
    stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ')
    output=a.output or Path(__file__).resolve().parents[2]/'runs'/a.night/'efospec/coverage'/stamp
    run=review_coverage(a.run,output,night=a.night,target=a.target,policy=policy,
                        reviewed_sources=a.reviewed_sources,render=not a.skip_plots,
                        rebuild_calibrations=a.rebuild_calibrations)
    print(json.dumps(dict(output=str(output.resolve()),status=run['status'],
                          review_products=len(run['review_products']),errors=run['errors']),indent=2))
    return 0 if run['status']=='complete_review_only' and run['review_products'] else 2


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    add_arguments(p)
    return execute(p.parse_args(argv))


if __name__=='__main__':
    raise SystemExit(main())
