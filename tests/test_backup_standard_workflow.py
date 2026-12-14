"""Backup response attempts retain explicit associations and failures."""
import json
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest

from efospec import backup_flux
from test_planning import frame, report


@pytest.fixture
def standard(tmp_path, monkeypatch):
    frames = [frame('standard', 'standard_candidate'), frame('arc', 'arc')]
    frames += [frame(f'flat{i}', 'flat') for i in range(3)]
    for value in frames:
        value['path'] = str(tmp_path/Path(value['path']).name)
    lookup = {f['path']: f for f in frames}
    monkeypatch.setattr(backup_flux, 'inspect_file', lambda p: deepcopy(lookup[str(p)]))
    monkeypatch.setattr('efospec.night_selection.reduction_inventory', lambda p: report(deepcopy(frames)))
    calls = []
    def prepare(value, selected, output, hint, **kwargs):
        calls.append((value, selected, kwargs))
        return {'frame': value, 'arc': {'reference_lines': [3900., 9000.]}, 'shift': 0.}
    monkeypatch.setattr('efospec.native_reduction.prepare', prepare)
    monkeypatch.setattr('efospec.filtered_reduction.export_counts', lambda *a, **k: ({'product': 'counts.fits'}, ['spectrum']))
    monkeypatch.setattr('efospec.filtered_reduction.fit_standard_response',
                        lambda *a, **k: {'status': 'response_built_unvalidated', 'response': {'path': 'response.fits'}})
    return SimpleNamespace(frames=frames, lookup=lookup, calls=calls, root=tmp_path,
                           raw=frames[0]['path'], output=tmp_path/'response')


def run(standard, **kwargs):
    return backup_flux.prepare_standard(standard.root, standard.raw, standard.output,
                                        night='2024-11-14', **kwargs)


def test_backup_standard_keeps_explicit_arc_flats_and_provisional_status(standard):
    e = standard
    flats = [f['path'] for f in e.frames[2:]]
    record = run(e, arc=e.frames[1]['path'], flats=flats)
    assert record['status'] == 'response_built_unvalidated'
    assert record['flat_overrides'] == flats and record['source_sha256']
    selected = e.calls[0][1]
    assert selected['arc']['files'] == [e.frames[1]['path']]
    assert selected['flat']['files'] == flats
    assert selected['flat']['source'] == 'explicit_raw'
    assert e.calls[0][2]['validation_policy'] == 'full-spectrum'
    assert json.loads((e.output/'run.json').read_text()) == record
    with pytest.raises(FileExistsError):
        run(e)


@pytest.mark.parametrize('bad_flats', ['duplicate', 'incompatible', 'different_group'])
def test_flat_overrides_cannot_bypass_calibration_compatibility(standard, bad_flats):
    e = standard
    flats = [f['path'] for f in e.frames[2:]]
    if bad_flats == 'duplicate':
        flats[-1] = flats[0]
    elif bad_flats == 'incompatible':
        e.frames[-1]['setup']['filter'] = 'GG495'
    else:
        e.frames[-1]['metadata']['ESO OBS ID'] = 999
    with pytest.raises(ValueError, match='three distinct compatible'):
        run(e, flats=flats)
    assert not e.output.exists() and e.calls == []


@pytest.mark.parametrize('failure', ['prepare', 'fit'])
def test_failed_standard_response_retains_failed_attempt_record(standard, monkeypatch, failure):
    def fail(*a, **k):
        raise ValueError('unsupported standard extraction')
    if failure == 'prepare':
        monkeypatch.setattr('efospec.native_reduction.prepare', fail)
    else:
        monkeypatch.setattr('efospec.filtered_reduction.fit_standard_response',
                            lambda *a, **k: {'status': 'failed', 'error': 'unsupported response'})
    with pytest.raises(ValueError, match='unsupported'):
        run(standard)
    record = json.loads((standard.output/'run.json').read_text())
    assert record['status'] == 'failed' and 'unsupported' in record['error']
    assert record['frame']['path'] == standard.raw and record['source_sha256']


@pytest.mark.parametrize('field,value', [('night', '20240101'), ('role', 'science')])
def test_standard_must_match_named_night_and_role(standard, field, value):
    standard.frames[0][field] = value
    with pytest.raises(ValueError, match='explicitly named'):
        run(standard)
    assert not standard.output.exists()
