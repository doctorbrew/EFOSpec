"""Night-wide retrieval, coordinate identity and non-blocking failure snapshots."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from astropy.io import fits

from efospec import lightcurves, nightly_lightcurves, lightcurve_plots
from efospec.inventory import sha256
from test_lightcurves import payload
from test_pypeit_adapter import write_raw


@pytest.fixture
def context(tmp_path, monkeypatch):
    root = tmp_path/'runs/2026-12-03/efospec'
    output = root/'nightly/r1'
    output.mkdir(parents=True)
    raw_dir = tmp_path/'data/2026-12-03'
    raw_dir.mkdir(parents=True)
    frames = []
    for i, (target, role) in enumerate([('AT2026alet', 'science'), ('AT2026alet', 'science'),
                                       ('ATother', 'science'), ('standard', 'standard_candidate')]):
        raw = write_raw(raw_dir, str(i)+'.fits', **{
            'OBJECT':target, 'ESO OBS TARG NAME':target, 'ESO TEL TARG ALPHA':31503.77,
            'ESO TEL TARG DELTA':-23151.84, 'ESO TEL TARG EQUINOX':2000.,
            'ESO TEL TARG COORDTYPE':'M', 'RADESYS':'FK5'})
        frames.append(dict(path=str(raw), sha256=sha256(raw), role=role,
                           metadata={'OBJECT':target, 'MJD-OBS':61378.+i/100}))
    inventory = output/'observing-log.json'
    lightcurves.write_json(inventory, {'frames':frames})
    lightcurves.write_json(root/'nightly/current.json', dict(night='2026-12-03', revision='r1'))
    state = dict(night='2026-12-03', inventory_sha256=sha256(inventory))
    lightcurves.write_json(output/'night.json', state)
    calls = []
    def transport(args, **kwargs):
        calls.append(args)
        return SimpleNamespace(returncode=0, stdout=json.dumps(payload()))
    monkeypatch.setattr(lightcurves.subprocess, 'run', transport)
    monkeypatch.setattr(lightcurve_plots, 'draw', lambda data, folder:
                        (folder/'FitLightcurve.jpg').write_bytes(b'figure fixture'))
    return SimpleNamespace(root=root, output=output, frames=frames, state=state, calls=calls)


def test_science_targets_once_with_unmatched_identity_reported(context):
    result = nightly_lightcurves.run_lightcurves(context.output)
    assert set(result['targets']) == {'AT2026alet', 'ATother'}
    assert len(context.calls) == 2
    assert result['targets']['AT2026alet']['status'] == 'available'
    assert result['targets']['ATother']['status'] == 'unavailable'
    manifest = json.loads(Path(result['targets']['AT2026alet']['path']).read_text())
    assert manifest['spectrum_mjd_utc'] == [61378., 61378.01]
    assert 48 < manifest['ra_deg'] < 49 and -3 < manifest['dec_deg'] < -2
    assert 'ICRS' in manifest['coordinate_source']
    assert manifest['inventory_sha256'] == context.state['inventory_sha256']
    assert all(sha256(Path(f['path'])) == f['sha256'] for f in context.frames)


def test_target_filter_preserves_other_saved_snapshots(context):
    first = nightly_lightcurves.run_lightcurves(context.output)
    other = Path(first['targets']['ATother']['path'])
    before = sha256(other)
    context.state['targets'] = ['AT2026alet']
    lightcurves.write_json(context.output/'night.json', context.state)
    result = nightly_lightcurves.run_lightcurves(context.output)
    assert set(result['targets']) == {'AT2026alet'}
    assert len(context.calls) == 3
    pointer = json.loads((context.root/'lightcurves/current.json').read_text())
    assert context.root/pointer['targets']['ATother']['path'] == other
    assert sha256(other) == before


@pytest.mark.parametrize('bad', ['name', 'conflicting_position', 'missing_coordinates', 'raw_hash'])
def test_bad_coordinates_cannot_fall_back_to_pointing_or_old_success(context, bad):
    context.state['targets'] = ['AT2026alet']
    lightcurves.write_json(context.output/'night.json', context.state)
    previous = nightly_lightcurves.run_lightcurves(context.output)['targets']['AT2026alet']['path']
    before = sha256(Path(previous))
    frame = context.frames[1]
    with fits.open(frame['path'], mode='update') as hdus:
        h = hdus[0].header
        if bad == 'name': h['ESO OBS TARG NAME'] = 'another target'
        elif bad == 'missing_coordinates': del h['ESO TEL TARG ALPHA']
        else: h['ESO TEL TARG ALPHA'] = 41503.77
    if bad != 'raw_hash': frame['sha256'] = sha256(Path(frame['path']))
    inventory = context.output/'observing-log.json'
    lightcurves.write_json(inventory, {'frames':context.frames})
    context.state['inventory_sha256'] = sha256(inventory)
    lightcurves.write_json(context.output/'night.json', context.state)
    result = nightly_lightcurves.run_lightcurves(context.output)
    assert result['targets']['AT2026alet']['status'] == 'unavailable'
    assert len(context.calls) == 1
    assert sha256(Path(previous)) == before
    latest = Path(result['targets']['AT2026alet']['path'])
    assert latest != Path(previous)
    page = SimpleNamespace(root=context.root, night='2026-12-03',
                           download=lambda p, label: label, figure=lambda p, label: label)
    html = lightcurves.panel(page, 'AT2026alet')
    assert 'Light curve — unavailable' in html and 'unavailable' in html


def test_public_service_failure_does_not_stop_remaining_targets(context, monkeypatch):
    def fail(*args, **kwargs):
        raise OSError('No network')
    monkeypatch.setattr(lightcurves.subprocess, 'run', fail)
    result = nightly_lightcurves.run_lightcurves(context.output)
    assert result['status'] == 'partial' and len(result['targets']) == 2
    assert not context.calls
    assert all(r['status'] == 'unavailable' for r in result['targets'].values())


@pytest.mark.parametrize('failed', [False, True])
def test_worker_uses_plot_python_and_failure_remains_optional(context, monkeypatch, failed):
    from efospec import nightly
    (context.output/'logs').mkdir()
    context.state['plot_python'] = '/fixture/plot-python'
    def run(command, **kwargs):
        assert command[:3] == ['/fixture/plot-python', '-m', 'efospec.nightly_lightcurves']
        assert kwargs['env']['MPLBACKEND'] == 'Agg'
        assert 'PYTHONPATH' in kwargs['env']
        if failed:
            raise OSError('fixture missing Python')
        lightcurves.write_json(context.output/'lightcurves.json', {'status':'complete'})
        return SimpleNamespace(returncode=0)
    monkeypatch.setattr(nightly, 'streaming_run', run)
    result = nightly._lightcurves(context.state, context.output)
    assert result['status'] == ('unavailable' if failed else 'complete')


def test_nightly_import_uses_verified_ob_target_and_selected_binning(context, tmp_path):
    directory = tmp_path / 'data/2026-12-03/photometry'
    directory.mkdir()
    (directory/'2026alet.atlas.txt').write_text(
        '###MJD uJy duJy F RA Dec err Obs\n'
        '61378.1 -10 2 c 48.76570 -2.53107 0 first\n'
        '61378.2 4 2 c 48.76570 -2.53107 0 second\n')
    context.state.update(atlas_bin_nightly=True)
    lightcurves.write_json(context.output/'night.json', context.state)
    result = nightly_lightcurves.run_lightcurves(context.output)
    saved = json.loads(Path(result['targets']['AT2026alet']['path']).read_text())
    assert saved['atlas']['bins'][0]['flux_ujy'] == -3
    assert saved['points'][0]['survey'] == 'ztf'
    assert 'atlas' not in json.loads(Path(result['targets']['ATother']['path']).read_text())
