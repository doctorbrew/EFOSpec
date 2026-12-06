"""One night's selected science targets, with optional photometry failures isolated."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys

from .inventory import sha256
from .lightcurves import fetch, save_snapshot


def target_position(frames, target):
    """Require matching named OB coordinates across exposures, never pointing RA/DEC."""
    from astropy.io import fits
    from .acquisition_target import target_coordinates
    from .argus_worker import separation
    positions = []
    for frame in frames:
        raw = Path(frame['path'])
        if sha256(raw) != frame['sha256']:
            raise ValueError('Raw exposure changed since the observing log')
        position = target_coordinates(fits.getheader(raw), target)
        if position['status'] != 'coordinates_available':
            raise ValueError(position['reason'])
        positions.append(position['icrs_deg'])
    ra, dec = positions[0]
    if any(separation(ra, dec, *p) > 1. for p in positions[1:]):
        raise ValueError('Observing-block target positions disagree by more than 1 arcsec')
    return ra, dec, 'Named ESO observing-block target coordinates transformed to ICRS; raw hashes checked'


def unavailable(output, state, target, frames, reason):
    """Publish the latest failed attempt so an older success cannot look current."""
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ')
    folder = output/'lightcurves'/stamp
    folder.mkdir(parents=True, exist_ok=False)
    inventory = output/'observing-log.json'
    data = dict(night=state['night'], target=target, generated_utc=stamp,
                spectrum_mjd_utc=[f['metadata']['MJD-OBS'] for f in frames],
                inventory_path=str(inventory), inventory_sha256=sha256(inventory),
                status='unavailable', points=[], tns=[], associations=[], files={},
                warnings=[reason])
    return save_snapshot(output.parent.parent, folder, data)


def run_lightcurves(output):
    from .nightly import _save
    from .paths import dated_root
    output = Path(output).resolve()
    state = json.loads((output/'night.json').read_text())
    root = output.parent.parent
    pointer = json.loads((root/'nightly/current.json').read_text())
    if pointer != dict(night=state['night'], revision=output.name):
        raise ValueError('Light-curve worker does not match the current nightly revision')
    inventory = output/'observing-log.json'
    if sha256(inventory) != state['inventory_sha256']:
        raise ValueError('Observing log changed')
    frames = json.loads(inventory.read_text())['frames']
    selected = {}
    for frame in frames:
        target = frame['metadata']['OBJECT']
        if (frame['role'] == 'science' and 'duplicate_of' not in frame
                and not frame.get('selection_exclusion')
                and (not state.get('targets') or target in state['targets'])):
            selected.setdefault(target, []).append(frame)
    repo = Path(state.get('argus_repo') or os.environ.get('EFOSPEC_ARGUS_REPO')
                or Path.home()/'Work/PyCharm/ARGUS').expanduser().resolve()
    python = state.get('argus_python') or os.environ.get('EFOSPEC_ARGUS_PYTHON')
    result = dict(night=state['night'], status='running', targets={})
    record = output/'lightcurves.json'
    _save(record, result)
    for target, exposures in sorted(selected.items()):
        print(target+': retrieving light curve', flush=True)
        try:
            ra, dec, source = target_position(exposures, target)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            # Coordinate errors are local metadata diagnostics, not service responses.
            path = unavailable(output, state, target, exposures,
                               'Light curve unavailable: '+str(exc))
        else:
            try:
                if not (repo/'backend/adapters/babamul_adapter.py').is_file():
                    path = unavailable(output, state, target, exposures,
                        'ARGUS checkout unavailable. Set --argus-repo or EFOSPEC_ARGUS_REPO.')
                else:
                    path = fetch(state['night'], target, ra, dec, source, repo,
                                 project_root=dated_root(output).parent.parent, argus_python=python)
            except Exception as exc:
                # Never echo credential-bearing transport exception messages.
                path = unavailable(output, state, target, exposures,
                                   'ARGUS light curve unavailable: '+type(exc).__name__)
        saved = json.loads(path.read_text())
        plotted = (path.parent/'FitLightcurve.jpg').is_file()
        result['targets'][target] = dict(status=saved['status'] if plotted else 'unavailable',
                                        path=str(path), warnings=saved['warnings'])
        _save(record, result)
    result['status'] = 'complete' if all(r['status'] == 'available' for r in result['targets'].values()) else 'partial'
    _save(record, result)
    return result


if __name__ == '__main__':
    print(json.dumps(run_lightcurves(sys.argv[1])))
