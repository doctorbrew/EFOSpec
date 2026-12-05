from pathlib import Path

import pytest
from efospec.nightly_review import validation_policy, search_review


def test_nightly_uses_full_sky_and_preserves_explicit_review_policy():
    assert validation_policy(None)=='full-spectrum'
    assert validation_policy({'validation_policy':'three-line'})=='three-line'
    assert validation_policy({'validation_policy':'full-spectrum'})=='full-spectrum'
    assert validation_policy({'validation_policy':'two-anchor'})=='two-anchor'
    with pytest.raises(ValueError):validation_policy({'validation_policy':'ignore'})


def test_fixed_review_never_starts_dynamic_search():
    arguments={'manual':[{'spat':50}]}
    actual,evidence=search_review({},None,None,None,None,None,arguments,None)
    assert actual is arguments and evidence is None


@pytest.fixture
def reviewed_background(tmp_path, monkeypatch):
    import json
    from types import SimpleNamespace
    import numpy as np
    from efospec.recipes import DetectorWindow
    from efospec.inventory import sha256
    from test_background_search import fixture
    data, ivar, wave, trace, small, _ = fixture()
    hashes = {k: 'a'*64 for k in ('raw', 'images', 'manifest')}
    obj = dict(id='primary', label='SNtest', kind='point', spec=45., spat=50., radius=6., fwhm=4.7)
    recipe = dict(schema_version=1, engine_version='3.0.0',
        coordinates='raw_detector_pixels_zero_based', input_sha256=hashes,
        source_mode='manual', objects=[obj], sky=dict(small['sky'], mode='pypeit_local', degree=1))
    path = tmp_path/'review.json'; path.write_text(json.dumps(recipe))
    exposure = SimpleNamespace(window=DetectorWindow(data.shape, (0, 0)),
        hashes=hashes, images={'found_traces': trace[None,:]}, run=tmp_path/'parent')
    monkeypatch.setattr('efospec.revisions.FailedExposure', lambda *a: exposure)
    selection = dict(dynamic_background=True, parent_run=str(exposure.run), raw_name='raw.fits',
                     recipe_path=str(path), recipe_sha256=sha256(path))
    processed = dict(ivar=ivar, bad_pixels=np.zeros_like(data, bool))
    processed['bad_pixels'][3, 25] = True
    return selection, {'sha256': hashes['raw']}, data, wave, processed, (0, 0), {}, tmp_path


def test_review_search_saves_verified_models_and_protects_source(reviewed_background):
    import json
    import numpy as np
    from efospec.inventory import sha256
    args, evidence = search_review(*reviewed_background)
    assert not args['sky_input_mask'][:, 43:58].any()
    assert args['sky_trace'].shape == (90,)
    path = Path(evidence['record'])
    record = json.loads(path.read_text())
    assert evidence['sha256'] == sha256(path)
    assert record['raw_sha256'] == reviewed_background[1]['sha256']
    with np.load(path.with_name('search-model.npz')) as saved:
        assert not saved['accepted_mask'][3, 25]
        assert np.isfinite(saved['sky']).all()
    assert record['reviewed_recipe_sha256'] == reviewed_background[0]['recipe_sha256']


def test_review_search_rejects_changed_recipe_and_extrapolation(reviewed_background):
    args = list(reviewed_background)
    args[5] = (1, 0)
    with pytest.raises(ValueError, match='no extrapolation'):
        search_review(*args)
    args[0]['recipe_sha256'] = 'changed'
    with pytest.raises(ValueError, match='inputs changed'):
        search_review(*args)
