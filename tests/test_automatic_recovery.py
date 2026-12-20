"""Automatic retries run only after an eligible failure and retain its evidence."""
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from efospec.local_sky import BackgroundSupportError


def test_successful_default_background_never_runs_retry(tmp_path, monkeypatch):
    from efospec import automatic_recovery as recovery
    expected = (object(), object(), object())
    monkeypatch.setattr('efospec.local_sky.select_bounded_background', lambda *a, **k: expected)
    monkeypatch.setattr(recovery, 'nearby_polynomial_background', lambda *a, **k: pytest.fail('unexpected retry'))
    assert recovery.select_background(None, None, None, None, output=tmp_path) is expected
    assert not list(tmp_path.iterdir())


def test_failed_default_background_retains_both_attempts(tmp_path, monkeypatch):
    from efospec import automatic_recovery as recovery
    def fail(*a, **k):
        raise BackgroundSupportError('default failed', trials=[dict(status='fit_failed')])
    monkeypatch.setattr('efospec.local_sky.select_bounded_background', fail)
    fit = dict(summary={})
    selection = dict(selected_spatial_degree=1, selected_width_spatial_pixels=30)
    monkeypatch.setattr(recovery, 'nearby_polynomial_background', lambda *a, **k: ('mask', fit, selection))
    result = recovery.select_background(None, None, None, None, output=tmp_path)
    receipt = json.loads((tmp_path/'background-retry.json').read_text())
    assert receipt['status'] == 'recovered' and receipt['original_failure']['error'] == 'default failed'
    assert result[1]['summary']['automatic_recovery']['record'] == str(tmp_path/'background-retry.json')
    monkeypatch.setattr(recovery, 'nearby_polynomial_background', fail)
    with pytest.raises(BackgroundSupportError, match='default failed') as caught:
        recovery.select_background(None, None, None, None, output=tmp_path/'failed')
    assert caught.value.diagnostics['automatic_recovery']['status'] == 'failed'
    assert caught.value.diagnostics['trials'] == [dict(status='fit_failed')]


def test_nearby_polynomial_keeps_two_sides_and_original_neighbour_guards():
    from efospec.automatic_recovery import nearby_polynomial_background
    rng=np.random.default_rng(42);ny,nx=100,121;x=np.arange(nx)
    trace=np.full(ny,60.)
    data=100+.01*(x-60)**2+70*np.exp(-.5*((x-60)/2)**2)+rng.normal(0,1,(ny,nx))
    tilts=np.broadcast_to(np.linspace(0,1,ny)[:,None],data.shape)
    mask,fit,record=nearby_polynomial_background(data,np.ones_like(data),tilts,trace,radius=6.25,fwhm=4.7)
    assert not mask[:,53:68].any()
    assert fit['valid_rows'].mean()>=.9
    assert record['selected_spatial_degree'] in (1,2)
    assert abs(np.median(fit['sky'][:,60])-100)<1.
    assert record['holdout_samples']>=50
    with pytest.raises(BackgroundSupportError):
        nearby_polynomial_background(data,np.ones_like(data),tilts,trace,radius=6.25,fwhm=4.7,
            neighbours=[(np.full(ny,40.),30.,6.25)])


@pytest.mark.parametrize('positive', [True, False])
def test_reviewed_retry_is_only_after_known_failure_and_keeps_wavelength_policy(tmp_path,monkeypatch,positive):
    from efospec import automatic_recovery as recovery
    calls=[];lookup=[]
    from efospec.inventory import sha256
    recipe=tmp_path/'recipe.json';recipe.write_text('{}')
    selection=dict(recipe_path=str(recipe),recipe_sha256=sha256(recipe))
    def discover(*a):lookup.append(1);return selection
    monkeypatch.setattr(recovery,'find_reviewed_recovery',discover)
    engine=dict(background_fit={},objects={'primary':[SimpleNamespace(NAME='target')]},
                trace_geometry={'candidate_evidence':{'target':{'accepted':positive}}})
    def prepare(frame,association,directory,position,**options):
        calls.append((directory,options))
        if len(calls)==1:raise BackgroundSupportError('original failure')
        return dict(engine=engine)
    options=dict(night='2026-12-07',output=tmp_path,reviewed_source=None,
                 validation_policy='full-spectrum',arc_only_review=False)
    if not positive:
        with pytest.raises(BackgroundSupportError,match='original failure') as caught:
            recovery.prepare_with_retry(prepare,{}, {},tmp_path,548.,**options)
        assert 'positive-source' in caught.value.diagnostics['automatic_recovery']['retry_failure']['error']
        return
    result=recovery.prepare_with_retry(prepare,{}, {},tmp_path,548.,**options)
    assert len(calls)==2 and len(lookup)==1
    assert calls[1][1]['reviewed_source'] is selection
    assert calls[1][1]['validation_policy']=='full-spectrum'
    assert calls[1][1]['arc_only_review'] is False
    assert result['engine']['background_fit']['automatic_recovery']['status']=='recovered'
    assert json.loads((tmp_path/'automatic-recovery.json').read_text())['original_failure']['error']=='original failure'


@pytest.mark.parametrize('kind',['success','wavelength','unknown','explicit'])
def test_retry_does_not_replace_success_or_bypass_other_failures(tmp_path,monkeypatch,kind):
    from efospec import automatic_recovery as recovery
    from efospec.native_sky import SkyValidationError
    monkeypatch.setattr(recovery,'find_reviewed_recovery',lambda *a:pytest.fail('must not discover recipes'))
    def prepare(*a,**k):
        if kind=='success':return {'unchanged':True}
        if kind=='wavelength':raise SkyValidationError('rejected',[])
        if kind=='explicit':raise BackgroundSupportError('explicit geometry failed')
        raise ValueError('unrelated failure')
    options=dict(night='2026-12-07',output=tmp_path,reviewed_source={} if kind=='explicit' else None)
    if kind=='success':assert recovery.prepare_with_retry(prepare,{}, {},tmp_path,548.,**options)=={'unchanged':True}
    else:
        with pytest.raises(ValueError):recovery.prepare_with_retry(prepare,{}, {},tmp_path,548.,**options)


def selected_recipe(tmp_path):
    from efospec.inventory import sha256
    root=tmp_path/'runs/2026-12-07/efospec'
    parent=root/'nightly/old/reduction';parent.mkdir(parents=True)
    raw=tmp_path/'data/2026-12-07/raw.fits'
    raw.parent.mkdir(parents=True)
    raw.write_bytes(b'raw')
    frame=dict(path=str(raw),sha256=sha256(raw),setup={'grism':'Gr13'},metadata={'OBJECT':'ATtest'})
    (parent/'run.json').write_text('{}')
    (parent/'inputs.json').write_text(json.dumps({'frames':[frame]}))
    folder=parent.parent/'QC/review';folder.mkdir(parents=True)
    product=folder/'flux.fits';product.write_bytes(b'flux')
    native=folder/'spec1d.fits';native.write_bytes(b'counts')
    recipe=dict(source_mode='manual',coordinates='raw_detector_pixels_zero_based',
        objects=[{'id':'primary'}],sky=dict(mode='pypeit_local',include=[[1,31],[60,90]]),
        input_sha256={'raw':frame['sha256'],'manifest':sha256(parent/'run.json')})
    (folder/'recipe.json').write_text(json.dumps(recipe))
    result=dict(raw=str(raw),raw_sha256=frame['sha256'],product=str(product),native_spec1d=str(native),
                sky_flexure={'held_out_6363_pass':True})
    (folder/'run.json').write_text(json.dumps(dict(parent_sha256=sha256(parent/'run.json'),execution_status='complete',results=[result])))
    pointer=parent.parent/'QC/manual-recovery-selection.json'
    pointer.write_text(json.dumps(dict(parent_sha256=sha256(parent/'run.json'),runs=[dict(path=str(folder),
        sha256={str(p):sha256(p) for p in folder.iterdir()})])))
    return root,frame,folder,pointer


def test_reviewed_retry_discovery_is_bound_to_night_raw_setup_and_files(tmp_path):
    from efospec.automatic_recovery import find_reviewed_recovery
    root,frame,folder,pointer=selected_recipe(tmp_path)
    assert find_reviewed_recovery(frame,root/'nightly/new/reduction','2026-12-07')['recipe_path']==str(folder/'recipe.json')
    assert find_reviewed_recovery(frame,root,'2026-12-08') is None
    assert find_reviewed_recovery(dict(frame,path='/different/raw.fits'),root,'2026-12-07') is None
    with pytest.raises(ValueError,match='setup differs'):
        find_reviewed_recovery(dict(frame,setup={'grism':'Gr11'}),root,'2026-12-07')
    (folder/'recipe.json').write_text('{}')
    with pytest.raises(ValueError,match='product changed'):
        find_reviewed_recovery(frame,root,'2026-12-07')


def test_conflicting_reviewed_recipes_are_not_automatically_selected(tmp_path):
    from efospec.automatic_recovery import find_reviewed_recovery
    from efospec.inventory import sha256
    root,frame,folder,pointer=selected_recipe(tmp_path)
    other=folder.parent/'other';other.mkdir()
    for p in folder.iterdir():(other/p.name).write_bytes(p.read_bytes())
    recipe=json.loads((other/'recipe.json').read_text());recipe['sky']['include']=[[2,32],[60,90]]
    (other/'recipe.json').write_text(json.dumps(recipe))
    manifest=json.loads((other/'run.json').read_text())
    for key in ('product','native_spec1d'):
        manifest['results'][0][key]=str(other/Path(manifest['results'][0][key]).name)
    (other/'run.json').write_text(json.dumps(manifest))
    selection=json.loads(pointer.read_text());selection['runs'].append(dict(path=str(other),sha256={str(p):sha256(p) for p in other.iterdir()}))
    pointer.write_text(json.dumps(selection))
    with pytest.raises(ValueError,match='Conflicting'):
        find_reviewed_recovery(frame,root,'2026-12-07')


@pytest.mark.parametrize('command,legacy', [('compare-background-extractions','recover-exposure'),
    ('use-extraction-in-report','select-recovery'),('refit-arc-from-template','recover-calibration'),
    ('check-standard-flux-scale','check-standard-transfer')])
def test_clear_command_names_and_compatibility_aliases(command,legacy,capsys):
    from efospec.__main__ import main
    for name in (command,legacy):
        with pytest.raises(SystemExit) as caught:main([name,'--help'])
        assert caught.value.code==0
        assert command in capsys.readouterr().out


def test_flat_worker_can_replay_only_verified_history_of_its_raw_directory(tmp_path):
    from efospec.automatic_recovery import find_reviewed_recovery
    night = '2026-12-07'
    root, frame, folder, pointer = selected_recipe(tmp_path)
    worker = tmp_path/'isolated/runs/development/engine-2026-12-07'
    output = worker/'runs'/night/'efospec/nightly/new/reduction'
    output.mkdir(parents=True)
    assert find_reviewed_recovery(frame, output, night) is None
    (worker/'data').symlink_to(tmp_path/'data', target_is_directory=True)
    review = find_reviewed_recovery(frame, output, night)
    assert review['selection_path'] == str(pointer)
    assert review['recipe_path'] == str(folder/'recipe.json')
    (folder/'recipe.json').write_text('{}')
    with pytest.raises(ValueError, match='product changed'):
        find_reviewed_recovery(frame, output, night)
