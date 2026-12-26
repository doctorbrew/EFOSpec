"""One private native engine per date, with an independently committed public view."""
from datetime import datetime, timezone
import os
from pathlib import Path
import shutil

from .epoch_report import render_night
from .night_layout import resolve_night, safe_path
from .night_publish import CURRENT, PENDING, atomic, encode, night_writer, publish, _validated
from .night_records import collect, read
from .night_recovery import check_worker, rollback_preflight
from .rerun_plan import plan_rerun
from .rerun_steps import execute_plan


def _current(layout):
    path = safe_path(layout.date_root, CURRENT)
    if not path.exists():
        return {}
    current = read(path)
    _validated(layout.date_root,current)
    return current


def _worker(project, work):
    data = project/'data'
    night = work.name.removeprefix('engine-')
    if not (data/night).is_dir():
        raise ValueError(f'{night}: raw directory missing: {data/night}')
    mirror = work/'data'
    if not mirror.exists() and not mirror.is_symlink():
        mirror.symlink_to(data,target_is_directory=True)
    if mirror.resolve() != data.resolve():
        raise ValueError('Input workspace changed')


def settle_failed(revision,state):
    """Record every attempted raw even when the child died before saving a row."""
    manifest = revision/'reduction/run.json'
    plan = read(revision/'incremental-plan.json')
    frames = {f['path']:f for f in read(revision/'observing-log.json')['frames']}
    error = state['stages']['reduce'].get('error','Reduction worker failed')
    if manifest.exists():
        backup = manifest.with_name('interrupted-run.json')
        if not backup.exists():
            atomic(backup,manifest)
    errors = [dict(path=row['raw'],object=frames[row['raw']]['metadata']['OBJECT'],
                   code='worker_failed',error=error) for row in plan['process']]
    atomic(manifest,encode(dict(execution_status='failed',errors=errors,results=[],skipped=[],
                                night=state['night'],input_dir=state['input_dir'])))


def finish(layout, work, state, *, action='reduce', selection=None, affected=None):
    """Complete one settled worker invocation under the per-night writer lock."""
    revision = Path(state['output_dir'])
    if revision.parent != work/'runs'/state['night']/'efospec/nightly':
        raise ValueError('Invalid engine revision')
    prior = _current(layout)
    now = datetime.now(timezone.utc)
    generation = now.strftime('%Y-%m-%dT%H-%M-%S.%fZ')
    manifest = revision/'reduction/run.json'
    if state['status']=='failed' and not manifest.exists():
        settle_failed(revision,state)
    if selection is None:
        selection = collect(revision,generation)
    record, files = selection
    reduced = datetime.fromtimestamp((revision/'reduction/run.json').stat().st_mtime, timezone.utc)
    affected = sorted(record['raw']) if affected is None else affected
    record.update(parent=prior.get('generation'), generation=generation, worker=str(work),
                  generated_utc=now.isoformat(), reduced_utc=reduced.isoformat(),
                  action=action, affected=affected, status=state['status'])
    record['science_selection'] = (prior.get('science_selection',prior.get('generation'))
        if action in ('report','host','acquisition') else generation)
    html = render_night(record, files)
    path = publish(layout,record,files,html)
    return dict(state, daily_log=str(path), generation=generation, affected=affected)


def finalize_transcript(project, night, receipt, transcript):
    layout = resolve_night(project, night)
    with night_writer(layout) as work:
        request = read(receipt)
        pending = safe_path(layout.date_root,PENDING)
        if read(pending) != request:
            raise ValueError('Staged revision changed')
        revision = safe_path(work,request['revision'])
        shutil.copyfile(transcript,revision/'logs'/transcript.name)
        state = read(revision/'night.json')
        result = finish(layout, work, state)
        receipt.unlink()
        return result


def _bind_revision(pending, work, marker):
    """Pin new worker identity before inventory, extraction or host review."""
    def bind(revision):
        if read(pending) != marker:
            raise ValueError('Night attempt changed during worker startup')
        atomic(pending, encode(dict(marker, revision=str(revision.relative_to(work)))))
    return bind


def run_flat(project,night,*,stage,options):
    from .nightly import run_epoch
    project = Path(project).resolve()
    layout = resolve_night(project, night)
    pending = safe_path(layout.date_root,PENDING)
    if stage == 'report' and not pending.exists() and layout.mode == 'flat':
        plan = rerun(project,night,step='report')
        result = rerun(project,night,step='report',apply=plan['digest'])
        from .progress import progress, workflow_event
        messages = ['Generation '+result['generation']]
        for step, detail in result['stages'].items():
            if detail['status'] in ('partial','failed'):
                messages.append(f"{step}: {detail['status']}")
                messages.extend(detail.get('host_review',{}).get('errors',[]))
        messages.extend(result.get('optional_failures',{}).values())
        for message in messages:
            progress(message)
            workflow_event('note', message=message)
        progress('Nightly log '+result['daily_log'])
        workflow_event('finish', status=result['status'], report=result['daily_log'])
        return result
    with night_writer(layout) as work:
        _worker(project,work)
        prior = _current(layout)
        staged = read(pending) if pending.exists() else {}
        if staged and (staged.get('stage') not in ('log','reduce') or stage in ('all','log')):
            raise ValueError(f'Unfinished attempt. Inspect with efospec recover-night {night}')
        if stage in ('reduce','report') and staged.get('stage') != {'reduce':'log','report':'reduce'}[stage]:
            raise ValueError('Complete the preceding nightly stage first')
        marker = dict(night=night, stage='running', parent=prior.get('generation'))
        check_worker(work,night,prior,staged)
        if staged:
            marker['revision'] = staged['revision']
        atomic(pending,encode(marker))
        try:
            state = run_epoch(night,project_root=work,stage=stage,worker=True,
                              on_revision=_bind_revision(pending, work, marker), **options)
        except Exception:
            rollback_preflight(layout,work,prior,staged)
            raise
        revision = Path(state['output_dir'])
        marker.update(stage=stage, revision=str(revision.relative_to(work)))
        if stage in ('log','reduce'):
            atomic(pending,encode(marker))
            return dict(state, daily_log=None)
        marker['stage']='publish'
        atomic(pending,encode(marker))
        receipt = os.environ.get('EFOSPEC_FLAT_RECEIPT')
        if receipt:
            atomic(Path(receipt),encode(marker))
            return state
        return finish(layout,work,state)


def rerun(project, night, *, step, exposure=None, calibration=None, apply=None):
    project = Path(project).resolve()
    layout = resolve_night(project,night)
    def preview():
        if layout.mode != 'flat' or safe_path(layout.date_root,PENDING).exists():
            raise ValueError('A settled flat night is required')
        from .night_records import selected_night
        current = selected_night(layout)
        return current, plan_rerun(current,step=step,exposure=exposure,calibration=calibration)
    if apply is None:
        return preview()[1]
    with night_writer(layout) as work:
        current, plan = preview()
        if plan['digest'] != apply:
            raise ValueError('Selection changed since preview')
        bind = None
        if step != 'report':
            _worker(project,work)
            if plan['blocked']:
                raise ValueError('Missing dependencies')
            check_worker(work,night,current,{})
            pending = safe_path(layout.date_root,PENDING)
            marker = dict(night=night,stage='running',plan=plan,parent=current['generation'])
            atomic(pending,encode(marker))
            bind = _bind_revision(pending,work,marker)
        try:
            selection = execute_plan(plan,current,work,on_revision=bind)
        except Exception:
            if step != 'report':
                rollback_preflight(layout,work,current,{})
            raise
        revision = work/'runs'/night/'efospec/nightly'/selection[0]['revision']
        state = read(revision/'night.json')
        if selection[0].get('optional_failures'):
            state['optional_failures'] = selection[0]['optional_failures']
            if state['status'] != 'failed':
                state['status'] = 'partial'
        state['output_dir'] = str(revision)
        return finish(layout,work,state,action=step,selection=selection,affected=plan['affected'])
