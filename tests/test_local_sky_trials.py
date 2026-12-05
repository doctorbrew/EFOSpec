"""Background failures must remain reachable through the recovery entry point."""
import json

import pytest

from efospec import local_sky_trials


@pytest.mark.parametrize('code', ['source_selection_required', 'background_support_required'])
def test_recoverable_failure_reaches_hash_verified_exposure(tmp_path, monkeypatch, code):
    nightly = tmp_path/'runs/2026-10-28/efospec/nightly'
    run = nightly/'revision/reduction'
    run.mkdir(parents=True)
    (nightly/'current.json').write_text(json.dumps({'revision': 'revision'}))
    (run/'run.json').write_text(json.dumps({'errors': [{
        'object': 'AT2026agzp', 'path': '/raw.fits', 'code': code}]}))

    def verify(run_path, raw_name):
        assert run_path == run and raw_name == 'raw.fits'
        raise ValueError('raw input changed since source failure')

    monkeypatch.setattr(local_sky_trials, 'FailedExposure', verify)
    with pytest.raises(ValueError, match='raw input changed'):
        local_sky_trials.run_trials('2026-10-28', ['AT2026agzp'], tmp_path)
    assert not (nightly.parent/'QC').exists()


@pytest.fixture
def trial_epoch(tmp_path, monkeypatch):
    """Use real recipe/geometry checks, replacing only archived I/O and extraction."""
    from copy import deepcopy
    from types import SimpleNamespace
    import numpy as np
    from efospec.recipes import DetectorWindow
    from efospec.inventory import sha256

    night = '2026-12-03'
    root = tmp_path/'runs'/night/'efospec'
    run = root/'nightly/rev/reduction'; run.mkdir(parents=True)
    (root/'nightly/current.json').write_text(json.dumps({'revision': 'rev'}))
    manifest = {'results': [{'object': 'ATtest', 'product': 'science.fits'}]}
    (run/'run.json').write_text(json.dumps(manifest))
    hashes = {k: 'a'*64 for k in ('raw', 'images', 'manifest')}
    class SavedExposure:
        def __init__(self, *args):
            self.hashes = dict(hashes)
            self.result = {'object': 'ATtest'}
            self.frame = {'path': '/raw/science.fits'}
            self.window = DetectorWindow((10, 180), (30, 100))
            self.images = {'found_traces': np.full((1, 10), 90.)}
        def primary_object(self):
            return dict(id='primary', label='ATtest', kind='point', spec=35.,
                        spat=190., fwhm=4., radius=7.)
        def default_recipe(self):
            return dict(schema_version=1, engine_version='3.0.0',
                coordinates='raw_detector_pixels_zero_based', input_sha256=self.hashes,
                source_mode='automatic', objects=[], sky={'mode': 'automatic', 'include': [], 'exclude': []})
    monkeypatch.setattr(local_sky_trials, 'Exposure', SavedExposure)
    monkeypatch.setattr(local_sky_trials, 'plot_geometry', lambda *a: None)
    monkeypatch.setattr(local_sky_trials, 'plot_extraction', lambda *a: None)
    calls = []
    def extract(parent, product, recipe, directory, **kwargs):
        calls.append(deepcopy(recipe))
        print('native diagnostic: fitting local sky')
        if recipe['sky']['degree'] == 2:
            raise RuntimeError('solver rejected unsupported fit')
        return {'results': [{'product': str(directory/'trial.fits')}]}
    monkeypatch.setattr(local_sky_trials, 'reextract', extract)
    return SimpleNamespace(night=night, root=root, run=run, project=tmp_path,
                           calls=calls, hashes=hashes, original=sha256(run/'run.json'),
                           exposure=SavedExposure)


def test_geometry_preflight_never_reextracts_or_changes_selected_products(trial_epoch):
    from efospec.inventory import sha256
    e = trial_epoch
    out = local_sky_trials.run_trials(e.night, ['test'], e.project)
    summary = json.loads((out/'local-background.json').read_text())
    assert summary['mode'] == 'geometry_preflight' and not summary['width_policy_confirmed']
    cases = summary['targets'][0]['cases']
    assert [c['width_pixels'] for c in cases] == [30, 40, 50]
    assert all(c['status'] == 'geometry_pass' and c['identity'] == 'unverified' for c in cases)
    assert e.calls == [] and sha256(e.run/'run.json') == e.original


def test_extraction_trials_save_live_failure_output_and_continue(trial_epoch, capsys):
    from efospec.inventory import sha256
    e = trial_epoch
    out = local_sky_trials.run_trials(e.night, ['ATtest'], e.project,
                                     width_pixels=30, minimum_width_pixels=15)
    summary = json.loads((out/'local-background.json').read_text())
    case = summary['targets'][0]['cases'][0]
    assert [t['status'] for t in case['extractions']] == ['extracted_unverified', 'failed']
    assert [r['sky']['degree'] for r in e.calls] == [1, 2]
    assert e.calls[0]['sky']['minimum_width_pixels'] == 15
    for trial in case['extractions']:
        log = (out/trial['log']).read_text()
        assert 'native diagnostic: fitting local sky' in log
        recipe = json.loads((out/trial['recipe']).read_text())
        assert recipe['input_sha256'] == e.hashes
    assert 'solver rejected unsupported fit' in (out/case['extractions'][1]['log']).read_text()
    assert 'solver rejected unsupported fit' in capsys.readouterr().err
    assert sha256(e.run/'run.json') == e.original


def test_insufficient_two_sided_support_never_calls_extractor(trial_epoch, monkeypatch):
    from efospec.local_sky import BackgroundSupportError
    def no_support(*args):
        raise BackgroundSupportError('no left band', unsupported_rows=[3])
    monkeypatch.setattr(local_sky_trials, 'exposure_sky_inputs', no_support)
    e = trial_epoch
    out = local_sky_trials.run_trials(e.night, ['test'], e.project, width_pixels=30)
    case = json.loads((out/'local-background.json').read_text())['targets'][0]['cases'][0]
    assert case['status'] == 'insufficient_two_sided_space'
    assert case['diagnostics'] == {'unsupported_rows': [3]} and e.calls == []


def test_changed_inputs_abort_trial_summary(trial_epoch, monkeypatch):
    e = trial_epoch
    def changed(*args, **kwargs):
        e.hashes['raw'] = 'b'*64
        return {'results': []}
    monkeypatch.setattr(local_sky_trials, 'reextract', changed)
    with pytest.raises(ValueError, match='inputs changed'):
        local_sky_trials.run_trials(e.night, ['test'], e.project, width_pixels=30, degrees=(1,))
    assert not list((e.root/'QC').glob('*/local-background.json'))


@pytest.mark.parametrize('targets', [[], ['missing']])
def test_trials_require_explicit_present_targets(trial_epoch, targets):
    with pytest.raises(ValueError):
        local_sky_trials.run_trials(trial_epoch.night, targets, trial_epoch.project)
    assert not (trial_epoch.root/'QC').exists()
