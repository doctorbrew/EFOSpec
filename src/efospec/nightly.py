"""One observing date per invocation: inventory, reduction, QC and final report."""
import argparse
from collections import Counter
import csv
from datetime import date, datetime, timezone
from html import escape
import json
import os
from pathlib import Path
from .paths import efospec_root, dated_root
import re
import shutil
import subprocess
import time
from .progress import streaming_run, unique_log, workflow_event
import sys
import traceback
from urllib.parse import quote
import uuid

from .inventory import inventory, sha256
from .night_selection import reduction_inventory
from .naming import source_order


def _save(path, value):
    temporary=path.with_suffix(path.suffix+'.tmp')
    temporary.write_text(json.dumps(value,indent=2,allow_nan=False)+'\n')
    temporary.replace(path)


def _progress(night,output,message):
    line=f'[{datetime.now(timezone.utc).isoformat()}] [{night}] {message}'
    print(line,file=sys.stderr,flush=True)
    with (output/'logs'/f'{night}-workflow.log').open('a') as log:
        log.write(datetime.now(timezone.utc).isoformat()+' '+line+'\n')


def _date(value):
    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}',value):
        raise ValueError('observing date must be YYYY-MM-DD')
    date.fromisoformat(value)
    return value


def _invoke(arguments, output, log_name):
    """Capture the complete worker output; scientific failures do not stop reporting."""
    environment=os.environ.copy()
    environment['EFOSPEC_TRANSCRIPT_ACTIVE']='1'
    environment.update(MPLBACKEND='Agg',OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1')
    source=str(Path(__file__).resolve().parents[1])
    environment['PYTHONPATH']=source+os.pathsep+environment.get('PYTHONPATH','')
    with unique_log(output/'logs', log_name) as log:
        log.write(f"Observing night: {json.loads((output/'night.json').read_text())['night']}\n")
        log.write('Command: '+json.dumps([sys.executable,'-m','efospec',*arguments])+'\n');log.flush()
        return streaming_run([sys.executable,'-m','efospec',*arguments],
                              stdout=log,stderr=subprocess.STDOUT,env=environment).returncode


def _log(state, output):
    report=reduction_inventory(state['input_dir'])
    from .night_selection import associated_standard_exclusions
    excluded = (associated_standard_exclusions(report, state['input_dir'], state['night'])
                if state.get('flux_calibration', 'archive') == 'same-night' else {})
    for frame in report['frames']:
        if frame['path'] in excluded:
            frame['selection_exclusion'] = excluded[frame['path']]
    path=output/'observing-log.json';_save(path,report)
    state['inventory_sha256']=sha256(path)
    columns=['requested_night','frame_night','utc_start','object','role','exposure_s',
             'grism','filter','slit','raw_file','sha256','issues']
    with (output/'observing-log.csv').open('w',newline='') as stream:
        writer=csv.writer(stream);writer.writerow(columns)
        for frame in sorted(report['frames'], key=source_order):
            h=frame['metadata'];setup=frame['setup']
            frame_night=datetime.strptime(frame['night'],'%Y%m%d').date().isoformat() if frame['night'] else ''
            writer.writerow([state['night'],frame_night,h['DATE-OBS'],h['OBJECT'],frame['role'],
                h['EXPTIME'],setup['grism'],setup['filter'],setup['slit'],frame['path'],
                frame['sha256'],'; '.join(frame['issues'] + ([frame['selection_exclusion']] if frame.get('selection_exclusion') else []))])
    selected=[f for f in report['frames'] if f['role'] in {'science','standard_candidate'} and 'duplicate_of' not in f
              and f['path'] not in excluded
              and (not state.get('targets') or f['metadata']['OBJECT'] in state['targets'])]
    if report['errors'] or report['identity_conflicts']:
        raise ValueError('unreadable inputs or conflicting archive identities; inspect observing-log.json')
    foreign=[Path(f['path']).name for f in selected if f['night']!=state['night'].replace('-','')]
    if foreign:raise ValueError('science/standard exposures belong to another observing night: '+', '.join(foreign))
    if not selected or any(f['issues'] for f in selected):
        raise ValueError('no usable science/standard selection; inspect observing-log.json')
    if state.get('targets') and set(state['targets']) != {f['metadata']['OBJECT'] for f in selected}:
        raise ValueError('requested target missing from observing night')
    if state.get('reviewed_sources'):
        from .reviewed_sources import load_reviewed_sources
        load_reviewed_sources(state['reviewed_sources'],selected)
    state['selected_exposures']=len(selected)
    state['excluded_associated_standards'] = excluded
    if excluded:
        _progress(state['night'], output, f'Retaining {len(excluded)} associated off-night standard(s) as reference only; excluded from same-night extraction.')
    state['input_roles']=dict(Counter(f['role'] for f in report['frames'] if 'duplicate_of' not in f))
    return {'status':'complete','selected_exposures':len(selected)}


def _verify_inputs(state, output):
    path=output/'observing-log.json'
    if sha256(path)!=state['inventory_sha256']:raise ValueError('saved observing log changed')
    old=json.loads(path.read_text());current=reduction_inventory(state['input_dir'])
    if old.get('download_manifest') and old['download_manifest'] != current.get('download_manifest'):
        raise ValueError('download manifest changed since the observing log; start a new dated revision')
    previous={f['path']:f['sha256'] for f in old['frames']}
    if current.get('download_manifest') and not old.get('download_manifest'):
        # Older revisions inventoried generated products as well. Only known
        # derivatives may be removed from that baseline; raw changes still fail.
        previous={f['path']:f['sha256'] for f in old['frames'] if f['role'] != 'processed'}
    if current['errors'] or current['identity_conflicts'] or (
        previous!={f['path']:f['sha256'] for f in current['frames']}):
        raise ValueError('raw inputs changed since the observing log; start a new dated revision')
    if state.get('reviewed_sources') and sha256(Path(state['reviewed_sources'])) != state['reviewed_sources_sha256']:
        raise ValueError('reviewed-source selection changed; start a new dated revision')
    for group,digest in state.get('calibration_group_manifests',{}).items():
        if sha256(Path(group)/'calibration.json')!=digest:
            raise ValueError('cached native calibration record changed')
    if state.get('incremental_plan'):
        if sha256(Path(state['incremental_plan'])) != state['incremental_plan_sha256']:
            raise ValueError('incremental reduction plan changed')
        from .incremental import load_plan
        load_plan(state['incremental_plan'], current['frames'], night=state['night'])


def _reduce(state, output):
    if state['stages'].get('log',{}).get('status')!='complete':
        raise ValueError('complete the observing-log step before reduction')
    if (output/'reduction').exists():raise ValueError('reduction already attempted; start a new dated revision')
    _verify_inputs(state,output)
    plan = None
    if state.get('reduction_mode'):
        from .incremental import plan_reduction
        frames = json.loads((output/'observing-log.json').read_text())['frames']
        plan = plan_reduction(state, output, frames)
        path = output/'incremental-plan.json'; _save(path, plan)
        state.update(incremental_plan=str(path), incremental_plan_sha256=sha256(path),
                     incremental_summary=dict(process=len(plan['process']), reuse=len(plan['reuse'])))
        _save(output/'night.json', state)
        _progress(state['night'], output,
                  f"Reduction plan: {len(plan['process'])} exposures to process; {len(plan['reuse'])} verified calculations retained.")
        for warning in plan['warnings']:
            _progress(state['night'], output, warning)
            workflow_event('warning', message=warning)
    if state.get('native_calibrations'):
        native=Path(state['native_calibrations'])
        groups=json.loads((native/'run.json').read_text())['groups']
        known={f['path']:f['sha256'] for f in json.loads((output/'observing-log.json').read_text())['frames']}
        supplied={f['path']:f['sha256'] for f in json.loads((native/'inputs.json').read_text())['frames']}
        associated={raw for g in groups for raw in g['associated_exposures']}
        if not associated or any(p not in known or supplied.get(p)!=known[p] for p in associated):
            raise ValueError('native calibration selection does not match this observing night and its raw hashes')
    if state.get('flux_calibration','archive') == 'same-night':
        from .spectral_coverage import saved_coverage_settings
        arguments=['reduce-daily',state['input_dir'],'--night',state['night'],
                   '--output',str(output/'reduction')]
        for key,value in saved_coverage_settings(state).items():
            arguments += ['--'+key.replace('_','-'),value]
        for group in state.get('calibration_groups',[]):arguments+=['--calibration-group',group]
    else:
        arguments=['reduce-rapid',state['input_dir'],'--output',str(output/'reduction'),
                   '--reference-root',state['reference_root'],'--include-standards','--skip-report']
    if plan is not None:arguments += ['--incremental-plan', state['incremental_plan']]
    for target in state.get('targets') or []:arguments += ['--target',target]
    if state.get('reviewed_sources'):arguments += ['--reviewed-sources',state['reviewed_sources']]
    summary = state.get('incremental_summary', {})
    workflow_event('plan', process=summary.get('process', state.get('selected_exposures', 0)),
                   retained=summary.get('reuse', 0))
    code=_invoke(arguments,output,state['night']+'-reduction.log')
    manifest=output/'reduction/run.json'
    if not manifest.is_file():return {'status':'failed','worker_exit':code,'error':'worker produced no run manifest'}
    run=json.loads(manifest.read_text())
    if code not in (0,1) or run.get('execution_status')=='running':
        return {'status':'failed','worker_exit':code,'error':'reduction worker did not finish'}
    _verify_inputs(state,output)
    if state.get('native_calibrations'):
        native_output=output/'native-validation'
        native_code=_invoke(['validate-native',state['native_calibrations'],'--output',str(native_output)],
            output,state['night']+'-native-checks.log')
        path=native_output/'validation.json'
        checked=json.loads(path.read_text()) if path.exists() else {}
        state['stages']['native_checks']={'status':('partial' if checked.get('errors') or checked.get('skipped')
            or any(r.get('status')=='processed_unvalidated' for r in checked.get('results',[])) else 'complete')
            if native_code in (0,1) and checked.get('status') in ('complete','incomplete') else 'failed',
            'worker_exit':native_code,'record':str(path),
            'note':'Native calibration diagnostics only; no native correction or sensitivity is applied to archive products.'}
    return {'status':'partial' if run['errors'] or run['skipped'] or run.get('held_out_errors') or run.get('review_counts') else 'complete','worker_exit':code,
            'spectra':len(run['results']),'review_counts':len(run.get('review_counts',[])),
            'failed':len(run['errors']),'unsupported':len(run['skipped'])}


def _host_review(state, output):
    """Run both independent analyses by default, with the plotting environment."""
    environment = os.environ.copy()
    environment['PYTHONPATH'] = str(Path(__file__).resolve().parents[1])+os.pathsep+environment.get('PYTHONPATH', '')
    environment['MPLBACKEND'] = 'Agg'
    with unique_log((output/'logs'/(state['night']+'-host-review.log')).parent, (output/'logs'/(state['night']+'-host-review.log')).name) as log:
        code = streaming_run([state.get('plot_python') or sys.executable,
            '-m', 'efospec.nightly_host', str(output)], env=environment,
            stdout=log, stderr=subprocess.STDOUT, check=False).returncode
    path = output/'host-review.json'
    if code or not path.exists():
        result = {'status':'failed', 'errors':['Host/redshift worker failed; see '+state['night']+'-host-review.log']}
        _save(path, result)
        return result
    return json.loads(path.read_text())


def _lightcurves(state, output):
    """Run optional context in the plotting environment before the final report."""
    environment = os.environ.copy()
    environment['PYTHONPATH'] = str(Path(__file__).resolve().parents[1])+os.pathsep+environment.get('PYTHONPATH', '')
    environment['MPLBACKEND'] = 'Agg'
    name = state['night']+'-lightcurves.log'
    try:
        with unique_log(output/'logs', name) as log:
            code = streaming_run([state.get('plot_python') or sys.executable,
                '-m', 'efospec.nightly_lightcurves', str(output)], env=environment,
                stdout=log, stderr=subprocess.STDOUT, check=False).returncode
        path = output/'lightcurves.json'
        if not code and path.is_file():
            return json.loads(path.read_text())
    except (OSError, ValueError):
        pass
    return {'status':'unavailable', 'error':'Light-curve worker failed; see '+name}


def _report(state, output):
    run_dir=output/'reduction';manifest=run_dir/'run.json'
    if not manifest.is_file() or state['stages'].get('reduce',{}).get('status') not in {'complete','partial'}:
        return {'status':'failed','error':'no completed reduction; see the dated worker log'}
    _verify_inputs(state,output)
    comparison_error=False
    if state.get('iraf_comparison'):
        with unique_log((output/'logs'/(state['night']+'-iraf-comparison.log')).parent, (output/'logs'/(state['night']+'-iraf-comparison.log')).name) as log:
            comparison_code=streaming_run([state.get('plot_python') or sys.executable,
                '-m','efospec.iraf_comparison',str(output)],stdout=log,stderr=subprocess.STDOUT,check=False).returncode
        comparison_error=comparison_code!=0
    if state.get('incremental_summary', {}).get('process') == 0:
        # No worker runs in this branch. Retain the review state of each
        # original reduction instead of reporting unperformed checks as passed.
        plan = json.loads((output/'incremental-plan.json').read_text())
        origins = sorted({Path(item['source_run']).parent for item in plan['reuse']})
        errors = []
        for origin in origins:
            if origin.parent != output.parent or not (origin/'night.json').is_file():
                continue
            original = json.loads((origin/'night.json').read_text())
            report = original.get('stages', {}).get('report', {})
            review = report.get('host_review', {})
            if review.get('status') in ('partial','failed'):
                errors.extend(review.get('errors') or ['Host review incomplete in '+origin.name])

        result = dict(status='partial' if comparison_error or errors else 'complete',
                      iraf_comparison_error=comparison_error,
                      note='No new extraction; retained products and plots are unchanged.')
        if errors:
            result['host_review'] = dict(status='partial', errors=list(dict.fromkeys(errors)),
                                         reused_from=[str(p) for p in origins])
            _save(output/'host-review.json', result['host_review'])
        return result
    args=['report',str(run_dir)]
    if state.get('plot_python'):args+=['--plot-python',state['plot_python']]
    code=_invoke(args,output,state['night']+'-report.log')
    review_counts=json.loads(manifest.read_text()).get('review_counts_run')
    counts_plot_error=False
    if review_counts:
        with unique_log((output/'logs'/(state['night']+'-review-counts-plots.log')).parent, (output/'logs'/(state['night']+'-review-counts-plots.log')).name) as log:
            counts_plot_error=streaming_run([state.get('plot_python') or sys.executable,
                '-m','efospec.filtered_plots',review_counts],stdout=log,stderr=subprocess.STDOUT,check=False).returncode!=0
    native_plot_error=False
    if (output/'native-validation/checks').exists():
        with unique_log((output/'logs'/(state['night']+'-native-plots.log')).parent, (output/'logs'/(state['night']+'-native-plots.log')).name) as log:
            native_plot_error=streaming_run([state.get('plot_python') or sys.executable,
                '-m','efospec.check_plots',str(output/'native-validation')],stdout=log,
                stderr=subprocess.STDOUT,check=False).returncode!=0
    report_path=run_dir/'report.json'
    rendered=json.loads(report_path.read_text()) if report_path.exists() else {}
    failures=[];packets=[]
    for failure in json.loads(manifest.read_text())['errors']:
        if state.get('flux_calibration','archive') == 'same-night':continue
        if failure.get('code') not in {'source_selection_required','background_support_required'}:continue
        if not failure.get('diagnostics',{}).get('diagnostic_file') and failure.get('code')=='background_support_required':
            failures.append(Path(failure['path']).name);continue
        raw=Path(failure['path']).name;packet=output/'QC'/Path(raw).stem
        if not packet.exists():
            qc_code=_invoke(['recovery-qc',str(run_dir),'--raw',raw,'--output',str(packet),
                '--reference-root',state['reference_root']],output,state['night']+'-QC-'+Path(raw).stem+'.log')
        else:qc_code=0
        review=packet/'review.json'
        q=json.loads(review.read_text()) if review.exists() else {}
        if qc_code or q.get('status')!='complete' or q.get('raw_name')!=raw or Path(q.get('parent_run') or '').resolve()!=run_dir.resolve():
            failures.append(raw)
        else:packets.append(str(packet/'index.html'))
    for result in json.loads(manifest.read_text())['results']:
        if not result.get('target',{}).get('reviewed_source'):continue
        raw=Path(result['raw']).name;packet=output/'QC'/Path(raw).stem
        qc_code=0 if packet.exists() else _invoke(['recovery-qc',str(run_dir),
            '--product',Path(result['product']).name,'--output',str(packet)],
            output,state['night']+'-QC-'+Path(raw).stem+'.log')
        review=packet/'review.json'
        q=json.loads(review.read_text()) if review.exists() else {}
        if qc_code or q.get('status')!='complete' or q.get('raw_name')!=raw or Path(q.get('parent_run') or '').resolve()!=run_dir.resolve():
            failures.append(raw)
        else:packets.append(str(packet/'index.html'))
    host_review = _host_review(state, output)
    return {'status':'complete' if host_review['status']=='complete' and code==0 and rendered.get('status')=='complete' and not failures and not native_plot_error and not counts_plot_error and not comparison_error else 'partial',
            'host_review':host_review,
            'iraf_comparison_error':comparison_error,
            'review_counts_plot_error':counts_plot_error,
            'native_plot_error':native_plot_error,
            'worker_exit':code,'qc_packets':packets,'qc_failures':failures,'fieldnotes':str(run_dir/'index.html')}


def _index(state, output):
    """A dated entry point; the existing Fieldnotes page keeps its full plots."""
    if state.get('flat_worker'):
        return
    links=[]
    for path,label in [(output/'observing-log.csv','Observing log (CSV)'),(output/'observing-log.json','Input records (JSON)'),
                       (output/'reduction/index.html','Spectra, traces and spatial profiles'),(output/'night.json','Workflow record')]:
        if path.is_file():links.append(f'<a href="{quote(str(path.relative_to(output)))}">{label}</a>')
    for path in sorted((output/'logs').glob('*.log')):
        links.append(f'<a href="logs/{quote(path.name)}">{escape(path.name)}</a>')
    qc=''.join(f'<li><a href="{quote(str(p.relative_to(output)))}">{escape(p.parent.name)}</a></li>' for p in sorted((output/'QC').glob('*/index.html')))
    rows=[];outcomes={}
    manifest=output/'reduction/run.json'
    if manifest.exists():
        run=json.loads(manifest.read_text())
        for group,label in [('results','Spectrum written'),('errors','Failed'),('skipped','Unsupported')]:
            for item in run[group]:outcomes[item.get('raw',item.get('path'))]=label+(': '+item['code'] if item.get('code') else '')
        for item in run.get('reused_exposures', []):
            outcomes[item['raw']] = 'Retained verified spectrum'
    log=output/'observing-log.json'
    if log.exists():
        for f in sorted(json.loads(log.read_text())['frames'], key=source_order):
            if f['role'] not in {'science','standard_candidate'} or 'duplicate_of' in f:continue
            h=f['metadata']
            missing='Outside selected targets' if state.get('targets') and h['OBJECT'] not in state['targets'] else 'Not reduced'
            values=[h['OBJECT'],h['DATE-OBS'],f['role'],h['EXPTIME'],f['setup']['grism'],f['setup']['filter'],f['setup']['slit'],outcomes.get(f['path'],missing)]
            rows.append('<tr>'+''.join('<td>'+escape(str(v))+'</td>' for v in values)+'</tr>')
    stages='; '.join(f"{name}: {value['status']}" for name,value in state['stages'].items())
    errors=''.join('<li>'+escape(v['error'])+'</li>' for v in state['stages'].values() if v.get('error'))
    calibration_note = ('Experimental same-night raw calibration. Responses match night and complete setup; absolute flux accuracy remains unvalidated.'
                        if state.get('flux_calibration','archive') == 'same-night' else
                        'Experimental archive-calibration reduction. Archived sensitivities are explicitly selected; absolute flux accuracy remains unvalidated.')
    page=f'''<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>EFOSpec — {state['night']} nightly log</title><style>body{{font:16px system-ui;margin:28px;color:#172c43;background:#faf9f5}}p{{max-width:1100px;line-height:1.6}}td,th{{padding:9px;border-bottom:1px solid #ccc;text-align:left}}table{{border-collapse:collapse}}a{{color:#1765a0}}.scroll{{overflow-x:auto}}li{{margin:8px 0}}</style></head><body><h1>Observing night {state['night']}</h1><p>One epoch: noon UTC on {state['night']} to noon the following day. Processing revision: {escape(output.name)}.</p><p>{escape(stages)}</p><ul>{errors}</ul><div class="scroll"><table><tr><th>Object</th><th>UTC exposure start</th><th>Role</th><th>Seconds</th><th>Grism</th><th>Filter</th><th>Slit</th><th>Outcome</th></tr>{''.join(rows)}</table></div><p>{calibration_note}</p><ul>{''.join('<li>'+link+'</li>' for link in links)}</ul><h2>{state['night']} — source-review QC</h2><ul>{qc or '<li>No candidate QC packets available.</li>'}</ul><p>Manual recipes remain exposure-specific; no C3 aperture or background bands are applied to a different exposure or date.</p></body></html>'''
    from .report_assets import write_timestamped_report
    write_timestamped_report(output/'index.html', page)
    (output/'index.html').write_text(page)
    relative=quote(output.name+'/index.html')
    (output.parent/'index.html').write_text(f'<!doctype html><meta charset="utf-8"><title>{state["night"]} nightly log</title><meta http-equiv="refresh" content="0;url={relative}"><a href="{relative}">Observing night {state["night"]}</a>')
    from .epoch_report import build_epoch_page
    # A new inventory has no reduction manifest yet. Keep its revision index,
    # and refresh the full dated report once products can be provenance-checked.
    if manifest.is_file():
        build_epoch_page(state['night'], dated_root(output).parent.parent)


def run_epoch(night, *, stage='all', project_root='.', plot_python=None, native_calibrations=None,
              targets=None, reviewed_sources=None, flux_calibration=None, calibration_groups=None,
              iraf_comparison=False, skip_lightcurves=False, argus_repo=None, argus_python=None,
              rerun_all=None, wavelength_coverage=None, gr11_coverage=None, worker=False, flat_selection=None, on_revision=None):
    night=_date(night)
    if not worker:
        from .night_layout import resolve_night
        if resolve_night(project_root,night).mode != 'legacy':
            from .night_workflow import run_flat
            return run_flat(project_root,night,stage=stage,options=dict(
                plot_python=plot_python,native_calibrations=native_calibrations,targets=targets,
                reviewed_sources=reviewed_sources,flux_calibration=flux_calibration,
                calibration_groups=calibration_groups,iraf_comparison=iraf_comparison,
                skip_lightcurves=skip_lightcurves,argus_repo=argus_repo,argus_python=argus_python,
                rerun_all=rerun_all,wavelength_coverage=wavelength_coverage,gr11_coverage=gr11_coverage))
    from .spectral_coverage import coverage_settings, saved_coverage_settings
    coverage=coverage_settings(wavelength_coverage,gr11_coverage)
    if flux_calibration not in {None,'same-night','archive'}:raise ValueError('unknown flux calibration policy')
    if stage not in {'all','log','reduce','report'}:raise ValueError('unknown epoch stage')
    project=Path(project_root).resolve();input_dir=project/'data'/night
    if not input_dir.is_dir():raise ValueError(f'{night}: raw directory missing: {input_dir}')
    from .night_layout import safe_path
    root=safe_path(project,Path('runs')/night/'efospec/nightly')
    safe_path(root,'current.json')
    root.mkdir(parents=True,exist_ok=True)
    lock=root/'.running'
    try:handle=lock.open('x')
    except FileExistsError:raise ValueError(f'{night}: a nightly stage is already running; inspect {lock}') from None
    try:
        with handle:handle.write(f'{os.getpid()}\n')
        if stage in {'all','log'}:
            inherited_reviews=None
            if reviewed_sources is None and (root/'current.json').exists():
                previous=json.loads((root/'current.json').read_text())
                previous_dir=(root/previous['revision']).resolve()
                if previous_dir.parent!=root:raise ValueError('invalid previous dated revision pointer')
                previous_state=json.loads((previous_dir/'night.json').read_text())
                if previous_state.get('reviewed_sources'):
                    source=Path(previous_state['reviewed_sources'])
                    if sha256(source)!=previous_state['reviewed_sources_sha256']:
                        raise ValueError('previous reviewed-source record changed')
                    inherited_reviews=json.loads(source.read_text())
                    if targets:
                        inherited_reviews['sources']=[s for s in inherited_reviews['sources'] if s['object'] in targets]
            token=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ')+'-'+uuid.uuid4().hex[:6]
            output=root/token;output.mkdir();(output/'logs').mkdir()
            state={'schema_version':1,'night':night,'input_dir':str(input_dir),'output_dir':str(output),
                   'reference_root':str(Path(__file__).resolve().parents[2]/'trunk/src/ntt'),
                   'plot_python':plot_python,
                   'native_calibrations':str(Path(native_calibrations).resolve()) if native_calibrations else None,
                   'targets':targets,'flux_calibration':flux_calibration or 'same-night',
                   **coverage,
                   'reduction_mode':'all' if rerun_all else 'missing',
                   'iraf_comparison':bool(iraf_comparison),
                   'skip_lightcurves':bool(skip_lightcurves),
                   'argus_repo':str(Path(argus_repo).expanduser().resolve()) if argus_repo else None,
                   'argus_python':str(argus_python) if argus_python else None,
                   'stages':{},'status':'running'}
            if worker:
                state['flat_worker'] = True
                state['flat_selection'] = flat_selection
            if calibration_groups:
                if state['flux_calibration']!='same-night':raise ValueError('native calibration groups require same-night flux policy')
                state['calibration_groups']=[str(Path(p).resolve()) for p in calibration_groups]
                state['calibration_group_manifests']={p:sha256(Path(p)/'calibration.json') for p in state['calibration_groups']}
            if reviewed_sources or inherited_reviews:
                selection=output/'reviewed-sources.json'
                if reviewed_sources:shutil.copyfile(reviewed_sources,selection)
                else:
                    _save(selection,inherited_reviews)
                    state['reviewed_sources_inherited_from']=str(previous_dir)
                state.update(reviewed_sources=str(selection),reviewed_sources_sha256=sha256(selection))
                if reviewed_sources:
                    state['explicit_review_raws'] = [s['raw_name'] for s in json.loads(selection.read_text())['sources']]
            _save(root/'current.json',{'night':night,'revision':token})
            if on_revision is not None:
                on_revision(output)
        else:
            pointer=json.loads((root/'current.json').read_text());output=(root/pointer['revision']).resolve()
            if pointer.get('night')!=night or output.parent!=root:raise ValueError('invalid dated revision pointer')
            state=json.loads((output/'night.json').read_text())
            if state['night']!=night or state['input_dir']!=str(input_dir):raise ValueError('revision belongs to a different date or input directory')
            if rerun_all is not None and ('all' if rerun_all else 'missing') != state.get('reduction_mode', 'all'):
                raise ValueError('reduction mode changed; start a new dated revision')
            if flux_calibration is not None and flux_calibration != state.get('flux_calibration','archive'):
                raise ValueError('flux calibration policy changed; start a new dated revision')
            if (wavelength_coverage is not None or gr11_coverage is not None) and coverage != saved_coverage_settings(state):
                raise ValueError('wavelength coverage changed; start a new dated revision')
            if calibration_groups is not None and [str(Path(p).resolve()) for p in calibration_groups]!=state.get('calibration_groups',[]):
                raise ValueError('native calibration groups changed; start a new dated revision')
            if plot_python:state['plot_python']=plot_python
            if iraf_comparison:state['iraf_comparison']=True
            if targets is not None and targets != state.get('targets'):
                raise ValueError('target selection changed; start a new dated revision')
            if reviewed_sources and sha256(Path(reviewed_sources)) != state.get('reviewed_sources_sha256'):
                raise ValueError('reviewed-source selection changed; start a new dated revision')
            if native_calibrations:
                selected=str(Path(native_calibrations).resolve())
                if state.get('native_calibrations')!=selected:
                    raise ValueError('native calibration selection changed; start a new dated revision')
        steps=['log','reduce','report'] if stage=='all' else [stage]
        state['daily_log']=None if worker else str(root.parent/'index.html')
        _save(output/'night.json',state)
        _progress(night,output,f'Python {sys.executable}; targets={state.get("targets")}; calibration={state.get("flux_calibration")}')
        workflow_event('start', night=night, python=sys.executable, targets=state.get('targets'),
                       calibration=state.get('flux_calibration'), output=str(output), steps=steps)
        for step in steps:
            started=time.monotonic()
            _progress(night,output,f'{step}: {output}')
            workflow_event('stage_start', stage=step)
            # Retain completed stages if a repeated or out-of-order invocation is rejected.
            if step=='reduce' and (output/'reduction').exists():raise ValueError('reduction already attempted; start with the log step for a new revision')
            state['stages'][step]={'status':'running'};_save(output/'night.json',state)
            if step == 'report' and stage == 'all':
                if state.get('skip_lightcurves') or state.get('incremental_summary', {}).get('process') == 0:
                    state['lightcurves'] = {'status':'skipped'}
                else:
                    _progress(night, output, 'Fetching light curves for selected science targets')
                    workflow_event('note', message='Fetching light curves for selected science targets')
                    state['lightcurves'] = _lightcurves(state, output)
                    _progress(night, output, 'Light curves: '+state['lightcurves']['status'])
                    workflow_event('note', message='Light curves: '+state['lightcurves']['status'])
                _save(output/'night.json', state)
            try:state['stages'][step]={'log':_log,'reduce':_reduce,'report':_report}[step](state,output)
            except Exception as exc:
                state['stages'][step]={'status':'failed','error':str(exc)}
                workflow_event('stage_end', stage=step, result=state['stages'][step], elapsed=time.monotonic()-started)
                (output/'logs'/f'{night}-{step}-error.log').write_text(traceback.format_exc())
                state['status']='failed';_save(output/'night.json',state);_index(state,output)
                raise
            if worker and step=='reduce' and state['stages'][step]['status']=='failed':
                from .night_workflow import settle_failed
                settle_failed(output,state)
            statuses=[v['status'] for v in state['stages'].values()]
            state['status']='failed' if 'failed' in statuses else 'partial' if 'partial' in statuses else 'complete' if all(s in state['stages'] for s in ['log','reduce','report']) else 'prepared'
            _save(output/'night.json',state);_index(state,output)
            _progress(night,output,f'{step}: {state["stages"][step]["status"]}; elapsed {time.monotonic()-started:.1f} s')
            workflow_event('stage_end', stage=step, result=state['stages'][step], elapsed=time.monotonic()-started)
        if not worker:
            _progress(night,output,f'{state["status"]}: {state["daily_log"]}')
        workflow_event('finish', status=state['status'], report=state['daily_log'])
        return state
    finally:lock.unlink()


def add_arguments(parser):
    parser.add_argument('--verbose', action='store_true', help='Show the full live worker output (always saved in logs)')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--run-missing', dest='rerun_all', action='store_false', default=None,
                      help='Default: process new or unsuccessful exposures; retain verified calculations, including eligible provisional results')
    mode.add_argument('--rerun-all', dest='rerun_all', action='store_true',
                      help='Reprocess all selected exposures into a new revision; preserve earlier products')
    parser.add_argument('--skip-lightcurves',action='store_true',help='Skip automatic ARGUS retrieval in a full nightly run')
    parser.add_argument('--argus-repo',help='ARGUS checkout (default: EFOSPEC_ARGUS_REPO or ~/Work/PyCharm/ARGUS)')
    parser.add_argument('--argus-python',help='ARGUS Python (default: EFOSPEC_ARGUS_PYTHON or ARGUS .venv/bin/python)')
    parser.add_argument('--iraf-comparison',action='store_true',
                        help='Compare matched IRAF flux products found recursively beside the raw data; no reduction changes')
    parser.add_argument('night',help='One observing date, YYYY-MM-DD (noon UTC to following noon)')
    parser.add_argument('--project-root',default='.',help='Directory containing data/ and runs/')
    parser.add_argument('--plot-python',help='Python environment for house-style figures')
    parser.add_argument('--calibration-group',action='append',help='Reuse a hash-verified native raw calibration group; repeatable')
    coverage = parser.add_mutually_exclusive_group()
    coverage.add_argument('--wavelength-coverage', choices=['detector','arc-bracket'],
                          help='New native reductions retain usable detector coverage for all supported setups (default: detector)')
    coverage.add_argument('--gr11-coverage', choices=['detector','arc-bracket'], help='Legacy Gr11-only coverage override')
    parser.add_argument('--flux-calibration',choices=['same-night','archive'],default=None,
                        help='New revisions default to same-night raw responses; archive explicitly replays the legacy bridge')
    parser.add_argument('--native-calibrations',help='Explicit calibration run for contemporary raw-arc/sky diagnostics')
    parser.add_argument('--target',action='append',help='Reduce only this OBJECT value; repeatable, recorded in the log')
    parser.add_argument('--reviewed-sources',help='Exposure-bound recipes and visual target-identification evidence')


def exit_code(state):
    return 2 if state['status']=='failed' else 1 if state['status']=='partial' else 0


def script_main(stage):
    if not os.environ.get('EFOSPEC_TRANSCRIPT_ACTIVE'):
        from .progress import supervised
        return supervised([sys.executable, '-u', str(Path(sys.argv[0]).resolve()), *sys.argv[1:]],
                          sys.argv[1:], project_root=Path(__file__).resolve().parents[2], epoch=True)
    parser=argparse.ArgumentParser(description=f'EFOSpec dated epoch workflow: {stage}')
    add_arguments(parser);parser.set_defaults(project_root=str(Path(__file__).resolve().parents[2]))
    args=parser.parse_args()
    try:return exit_code(run_epoch(args.night,stage=stage,project_root=args.project_root,plot_python=args.plot_python,
                                  native_calibrations=args.native_calibrations,targets=args.target,
                                  reviewed_sources=args.reviewed_sources,flux_calibration=args.flux_calibration,
                                  calibration_groups=args.calibration_group,iraf_comparison=args.iraf_comparison,
                                  rerun_all=args.rerun_all,wavelength_coverage=args.wavelength_coverage,gr11_coverage=args.gr11_coverage,
                                  skip_lightcurves=args.skip_lightcurves,argus_repo=args.argus_repo,argus_python=args.argus_python))
    except (OSError,ValueError,ImportError) as exc:parser.exit(2,f'[{args.night}] {exc}\n')
