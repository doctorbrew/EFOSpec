"""Plan exposure-scoped work, with a reproducible fingerprint for explicit reruns."""
from graphlib import TopologicalSorter
from hashlib import sha256
import json


def plan_rerun(current, *, step, exposure=None, calibration=None):
    if step not in {'extraction','wavelength','flux','host','acquisition','report'}:
        raise ValueError('Unknown reduction step')
    if step == 'report':
        if exposure or calibration:
            raise ValueError('Report refresh takes no selection')
    elif bool(exposure) == bool(calibration) or (calibration and step not in ('flux','wavelength')):
        raise ValueError('Select one exposure or shared calibration')
    graph = current['dependencies']
    kind = {'flux':'response','wavelength':'arc'}[step] if calibration else step
    start = kind+'/'+str(exposure or calibration)
    if step != 'report' and start not in graph:
        raise ValueError('Unknown exposure or calibration')
    jobs, review, blocked, retain = [], [], [], []
    changed = set()
    for key in TopologicalSorter({k: sorted(graph[k]) for k in sorted(graph)}).static_order():
        if key not in graph:
            continue
        parents = set(graph[key])
        if key != start and not parents.intersection(changed):
            retain.append(key)
            continue
        changed.add(key)
        kind, raw = key.split('/', 1)
        if not parents.issubset(graph) or parents.intersection(blocked+review):
            blocked.append(key)
        elif kind in ('classification','adoption','export'):
            review.append(key)
        else:
            jobs.append(key)
    result = dict(step=step, exposure=exposure, calibration=calibration, parent=current['generation'],
                  jobs=jobs, review=review, blocked=blocked, retain=retain,
                  affected=sorted({key.split('/', 1)[1] for key in changed if not key.startswith(('arc/','sensitivity/'))}))
    payload = json.dumps([result, current], sort_keys=True, separators=(',', ':'))
    result['digest'] = sha256(payload.encode()).hexdigest()
    return result
