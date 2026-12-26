"""Review interrupted flat nights without reviving superseded spectra."""
from hashlib import sha256
import os
from pathlib import Path

from .inventory import sha256 as file_hash
from .night_layout import resolve_night, safe_path
from .night_publish import PENDING, atomic, encode, night_writer
from .night_records import read


def engine_root(work, night):
    return safe_path(work, f'runs/{night}/efospec/nightly')


def _pointer(root, night):
    path = safe_path(root, 'current.json')
    if not path.exists():
        return None
    data = read(path)
    name = data.get('revision')
    if (data.get('night') != night or not isinstance(name, str) or
            not name or safe_path(root, name).parent != root):
        raise ValueError('Invalid worker pointer')
    return name


def check_worker(work, night, prior, staged):
    root = engine_root(work, night)
    name = _pointer(root, night)
    if staged:
        if (not staged.get('revision') or staged.get('parent') != prior.get('generation') or not name or
                safe_path(work, staged['revision']) != root/name):
            raise ValueError('Staged worker or parent changed')
    elif name != prior.get('revision'):
        raise ValueError('Worker selection changed')
    if safe_path(root, '.running').exists():
        raise ValueError('A nightly stage is already running')


def _restore(layout, root, prior):
    pointer = root/'current.json'
    if prior:
        atomic(pointer, encode(dict(night=prior['night'], revision=prior['revision'])))
    else:
        pointer.unlink(missing_ok=True)
    marker = layout.date_root/PENDING
    marker.unlink()
    if not prior:
        for directory in (marker.parent, marker.parent.parent):
            try:
                directory.rmdir()
            except OSError:
                break


def rollback_preflight(layout, work, prior, staged):
    """Only undo a failed selection or inventory. Keep its revision for diagnosis."""
    night = layout.date_root.name
    root = engine_root(work, night)
    if safe_path(root, '.running').exists():
        return
    name = _pointer(root, night)
    marker = read(layout.date_root/PENDING)
    if 'revision' in marker and (not name or safe_path(work, marker['revision']) != root/name):
        raise ValueError('Pending worker pointer changed')
    if staged.get('stage') == 'reduce':
        atomic(layout.date_root/PENDING, encode(staged))
    elif name == prior.get('revision') or (name and
            not safe_path(root/name, 'reduction').exists() and
            not (root/name/'incremental-plan.json').exists()):
        if staged and read(root/name/'night.json')['stages'].get('reduce',{}).get('status') != 'failed':
            atomic(layout.date_root/PENDING, encode(staged))
        else:
            _restore(layout, root, prior)


def _inspect(layout, work, prior, marker):
    night = layout.date_root.name
    root = engine_root(work, night)
    if marker.get('parent') != prior.get('generation'):
        raise ValueError('Recovery parent changed')
    if marker.get('stage') not in ('running','log','reduce','publish'):
        raise ValueError('Unknown pending stage')
    name = _pointer(root, night)
    lock = safe_path(root, '.running')
    pid = None
    if lock.exists():
        pid = int(lock.read_text())
        if pid <= 0:
            raise ValueError('Invalid worker PID')
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            pass
        else:
            raise ValueError('Worker is still active')
    revision = root/name if name else None
    if 'revision' in marker and safe_path(work, marker['revision']) != revision:
        raise ValueError('Pending worker pointer changed')
    if prior and (not name or prior.get('worker') != str(work)):
        raise ValueError('Missing worker or changed workspace')
    hashes, state = {}, {}
    if name != prior.get('revision'):
        if not revision.is_dir():
            raise ValueError('Missing worker revision')
        for key in ('night.json','incremental-plan.json','observing-log.json','reduction/run.json'):
            path = safe_path(revision, key)
            if path.exists():
                hashes[key] = file_hash(path)
        if 'night.json' in hashes:
            state = read(revision/'night.json')
            if (state.get('night') != night or state.get('output_dir') != str(revision)
                    or state.get('input_dir') != str(work/'data'/night) or not state.get('flat_worker')):
                raise ValueError('Unexpected recovery revision')
            for field, key in [('inventory_sha256','observing-log.json'),
                               ('incremental_plan_sha256','incremental-plan.json')]:
                if field in state and hashes.get(key) != state[field]:
                    raise ValueError('Changed recovery evidence: '+key)
    stages = state.get('stages', {})
    reduced = stages.get('reduce',{}).get('status')
    if reduced in ('complete','partial') and 'reduction/run.json' in hashes:
        action = ('publish' if stages.get('report',{}).get('status') in ('complete','partial')
                  else 'resume-report')
    elif 'incremental-plan.json' in hashes or 'reduction/run.json' in hashes:
        if not state or not state.get('incremental_plan_sha256') or 'incremental-plan.json' not in hashes:
            raise ValueError('Cannot establish attempted exposures')
        action = 'record-failure'
    elif marker['stage'] in ('publish','reduce') or (revision and name != prior.get('revision')
            and safe_path(revision, 'reduction').exists()):
        raise ValueError('Missing reduction evidence')
    else:
        action = 'abandon-preflight'
    plan = dict(night=night, parent=prior.get('generation'), revision=name, stage=marker['stage'],
                action=action, stale_pid=pid, evidence=hashes)
    if 'incremental-plan.json' in hashes:
        plan['attempted'] = [row['raw'] for row in read(revision/'incremental-plan.json')['process']]
    plan['digest'] = sha256(encode([marker,plan])).hexdigest()
    return plan, state, root, revision


def recover_night(project, night, *, apply=None):
    from .night_workflow import _current, finish, settle_failed
    layout = resolve_night(project, night)
    with night_writer(layout) as work:
        pending = safe_path(layout.date_root, PENDING)
        if not pending.exists():
            raise ValueError('No unfinished stage')
        prior, marker = _current(layout), read(pending)
        plan, state, root, revision = _inspect(layout, work, prior, marker)
        if apply is None:
            return plan
        if plan['digest'] != apply:
            raise ValueError('Recovery changed since preview')
        if plan['stale_pid']:
            (root/'.running').unlink()
        if plan['action'] == 'abandon-preflight':
            _restore(layout, root, prior)
        elif plan['action'] == 'resume-report':
            atomic(pending, encode(dict(night=night, parent=plan['parent'], stage='reduce',
                                        revision=str(revision.relative_to(work)))))
            plan['next'] = f'efospec night {night} --stage report'
        else:
            if plan['action'] == 'record-failure':
                state['status'] = 'failed'
                state['stages']['reduce'] = dict(status='failed',error='Interrupted reduction')
                settle_failed(revision, state)
                atomic(revision/'night.json', encode(state))
            scope = marker.get('plan', {})
            selection = None
            if scope:
                from .rerun_steps import collect_rerun
                selection = collect_rerun(revision, scope, prior, prior.get('optional_failures',{}))
            result = finish(layout, work, state, selection=selection, action=scope.get('step','reduce'),
                            affected=scope.get('affected'))
            plan.update(status=result['status'], daily_log=result['daily_log'])
        return plan
