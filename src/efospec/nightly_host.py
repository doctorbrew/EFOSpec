"""Default nightly host evidence, using existing scientific workflows unchanged."""
import json
from pathlib import Path
import sys
import uuid

from .paths import dated_root


def run_host_review(output):
    from .acquisition_catalogues import check_acquisition_catalogues
    from .redshift_run import measure_night, activate_measurements
    from .nightly import _save

    output = Path(output).resolve()
    state = json.loads((output/'night.json').read_text())
    project = dated_root(output).parent.parent
    night = state['night']
    token = output.name+'-'+uuid.uuid4().hex[:12]
    result = {'status':'running', 'errors':[]}
    _save(output/'host-review.json', result)
    # Independent attempts: missing acquisition/astrometry must not skip spectra.
    for name in ('catalogues', 'redshifts'):
        directory = (dated_root(output)/'efospec/QC'/('catalogues-'+token)
                     if name == 'catalogues' else output/'QC'/('redshifts-'+token))
        try:
            if name == 'catalogues':
                record = check_acquisition_catalogues(night, directory,
                    project_root=project, targets=state.get('targets') or ())
            else:
                record = measure_night(night, directory, project_root=project)
                if record['status'] == 'complete':
                    activate_measurements(directory, project_root=project)
            result[name] = {'status':record['status'], 'path':str(directory)}
            if record['status'] != 'complete':
                result['errors'].append(name+': incomplete; see '+str(directory))
        except Exception as exc:
            result[name] = {'status':'failed', 'path':str(directory)}
            result['errors'].append(name+': '+str(exc))
        _save(output/'host-review.json', result)
    result['status'] = 'partial' if result['errors'] else 'complete'
    _save(output/'host-review.json', result)
    return result


if __name__ == '__main__':
    print(json.dumps(run_host_review(sys.argv[1])))
