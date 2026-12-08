import json
from pathlib import Path

import numpy as np
import pytest

from efospec.inventory import sha256


def test_trial_grid_is_bounded_and_does_not_mutate_recipe():
    from efospec.recovery_workflow import trial_options
    assert trial_options((1, 2), (0,)) == ((1, 2), (0,))
    for degrees, offsets in [((0,), (0,)), ((1, 1), (0,)), ((1,), (6,)),
                             ((1,), (float('nan'),)), ((1, 2, 3), (-5, -2, 0, 2))]:
        with pytest.raises(ValueError):
            trial_options(degrees, offsets)


def test_failed_wavelength_or_empty_flux_is_not_recommended():
    from efospec.recovery_workflow import recommend
    trials = [dict(id='bad', eligible=False, holdout_mean_square=.1, degree=1, offset=0),
              dict(id='quadratic', eligible=True, holdout_mean_square=2., degree=2, offset=0),
              dict(id='linear', eligible=True, holdout_mean_square=2., degree=1, offset=0)]
    assert recommend(trials) == 'linear'
    assert recommend(trials[:1]) is None


def test_flux_comparison_uses_common_supported_bins_without_interpolation():
    from efospec.recovery_workflow import compare_flux
    wave = np.arange(4000., 4400., 10.)
    reference = np.ones(40); other = reference * 1.1
    other[10:20] = np.nan
    result = compare_flux(wave, reference, np.ones(40, bool), wave, other, np.isfinite(other))
    assert result['compared_bins'] == 3
    assert result['median_absolute_fractional_difference'] == pytest.approx(.1)
    assert result['ratios'][1] is None
    assert compare_flux(wave, -reference, np.ones(40, bool), wave, other, np.isfinite(other))['compared_bins'] == 0


def make_selection(tmp_path):
    parent = tmp_path/'runs/2026-12-07/efospec/nightly/revision/reduction'
    parent.mkdir(parents=True); (parent/'run.json').write_text('{"night":"2026-12-07"}')
    output = parent.parent/'QC/recovery'; output.mkdir(parents=True)
    trial = output/'trials/001'; trial.mkdir(parents=True)
    raw = tmp_path/'raw.fits'; raw.write_bytes(b'raw')
    product = trial/'flux.fits'; product.write_bytes(b'flux')
    native = trial/'native.fits'; native.write_bytes(b'native')
    result = dict(raw=str(raw), raw_sha256=sha256(raw), product=str(product),
                  native_spec1d=str(native), valid_flux_fraction=.9, sky_flexure={'held_out_6363_pass':True})
    manifest = dict(parent_sha256=sha256(parent/'run.json'), execution_status='complete',
                    status='EXPERIMENTAL', results=[result])
    (trial/'run.json').write_text(json.dumps(manifest))
    hashes = {str(p):sha256(p) for p in (product, native, trial/'run.json')}
    suite = dict(schema='efospec-recovery-trials/1', status='review_required', parent_run=str(parent),
                 parent_sha256=sha256(parent/'run.json'), raw=str(raw), raw_sha256=sha256(raw),
                 trials=[dict(id='001', path=str(trial), eligible=True, sha256=hashes)],
                 recommended_trial='001')
    (output/'recovery.json').write_text(json.dumps(suite))
    return parent, output, trial


def test_explicit_selection_preserves_prior_pointer_and_rejects_tampering(tmp_path):
    from efospec.recovery_workflow import select_trial
    parent, output, trial = make_selection(tmp_path)
    pointer = parent.parent/'QC/manual-recovery-selection.json'
    original = json.dumps(dict(parent_sha256=sha256(parent/'run.json'), runs=[]))
    pointer.write_text(original)
    receipt = select_trial(output, '001')
    assert Path(receipt['previous_selection']).read_text() == original
    assert json.loads(pointer.read_text())['runs'][0]['path'] == str(trial)
    saved = pointer.read_bytes()
    (trial/'flux.fits').write_bytes(b'changed')
    with pytest.raises(ValueError, match='changed'):
        select_trial(output, '001')
    assert pointer.read_bytes() == saved


def test_selection_rechecks_wavelength_status_even_if_trial_marked_eligible(tmp_path):
    from efospec.recovery_workflow import select_trial
    parent, output, trial = make_selection(tmp_path)
    m=json.loads((trial/'run.json').read_text());m['status']='PROVISIONAL'
    (trial/'run.json').write_text(json.dumps(m))
    s=json.loads((output/'recovery.json').read_text())
    s['trials'][0]['sha256'][str(trial/'run.json')]=sha256(trial/'run.json')
    (output/'recovery.json').write_text(json.dumps(s))
    with pytest.raises(ValueError,match='provisional'):
        select_trial(output,'001')
    assert not (parent.parent/'QC/manual-recovery-selection.json').exists()


def test_recovery_refuses_outputs_outside_the_selected_revision(tmp_path):
    from efospec.recovery_workflow import dated_output
    parent, output, _ = make_selection(tmp_path)
    assert dated_output(parent, output)[1] == output
    for outside in [parent/'overwrite', tmp_path/'outputs/test', parent.parent/'QC',
                    tmp_path/'runs/2026-12-08/efospec/QC/test']:
        with pytest.raises(ValueError): dated_output(parent, outside)


def test_selection_preserves_a_different_exposure(tmp_path):
    from efospec.recovery_workflow import select_trial
    parent, output, trial = make_selection(tmp_path)
    other = parent.parent/'QC/other';other.mkdir()
    raw = tmp_path/'other.fits';raw.write_bytes(b'other raw')
    product=other/'flux.fits';product.write_bytes(b'other flux')
    native=other/'native.fits';native.write_bytes(b'other counts')
    m=dict(parent_sha256=sha256(parent/'run.json'),execution_status='complete',results=[dict(
        raw=str(raw),raw_sha256=sha256(raw),product=str(product),native_spec1d=str(native),
        sky_flexure={'held_out_6363_pass':True})])
    (other/'run.json').write_text(json.dumps(m))
    entry=dict(path=str(other),sha256={str(p):sha256(p) for p in [product,native,other/'run.json']})
    pointer=parent.parent/'QC/manual-recovery-selection.json'
    pointer.write_text(json.dumps(dict(parent_sha256=sha256(parent/'run.json'),runs=[entry])))
    select_trial(output,'001')
    assert json.loads(pointer.read_text())['runs'][0] == entry


@pytest.mark.parametrize('first_status', ['failed', 'PROVISIONAL', 'unreadable'])
def test_trials_keep_a_failed_extraction_and_recommend_only_completed_flux(tmp_path, monkeypatch, first_status):
    from types import SimpleNamespace
    from efospec import recovery_workflow as workflow
    from efospec.recipes import DetectorWindow
    parent, _, _ = make_selection(tmp_path)
    raw=tmp_path/'raw.fits'; shape=(20,100)
    hashes=dict(raw=sha256(raw),images='a'*64,manifest=sha256(parent/'run.json'))
    recipe=dict(schema_version=1,engine_version='3.0.0',coordinates='raw_detector_pixels_zero_based',
                input_sha256=hashes,source_mode='manual',objects=[dict(id='primary',label='target',
                kind='point',spec=10,spat=50,fwhm=4,radius=5)],
                sky=dict(mode='polynomial',include=[[20,35],[65,80]],exclude=[],degree=1,sigma_clip=4))
    e=SimpleNamespace(window=DetectorWindow(shape,(0,0)),hashes=hashes,
        frame=dict(path=str(raw),sha256=sha256(raw)),manifest=dict(night='2026-12-07'),
        context=SimpleNamespace(calibration=True,data=np.ones(shape),waveair=np.ones(shape),
            processed=dict(ivar=np.ones(shape),bad_pixels=np.zeros(shape,bool))),
        images=dict(found_traces=np.full((1,20),50.)))
    monkeypatch.setattr('efospec.revisions.FailedExposure',lambda *a:e)
    candidates=[dict(status='fitted',degree=d,offset=0,bands=[[20,35],[65,80]],holdout_mean_square=float(d)) for d in (1,2)]
    monkeypatch.setattr('efospec.background_search.search',lambda *a,**k:(None,None,dict(trials=candidates,selection='withheld pixels')))
    monkeypatch.setattr('efospec.run_record.snapshot_sources',lambda p:{})
    def extract(parent,raw,recipe,folder,**kwargs):
        folder.mkdir(parents=True)
        if recipe['sky']['degree']==1 and first_status=='failed':raise ValueError('deliberate unsupported extraction')
        return dict(execution_status='complete', status=first_status if recipe['sky']['degree']==1 else 'EXPERIMENTAL', results=[dict(valid_flux_fraction=.8,
            sky_flexure={'held_out_6363_pass':True},product=str(folder/'flux.fits'))])
    monkeypatch.setattr('efospec.native_recovery.extract_native',extract)
    def read_flux(path):
        if first_status == 'unreadable' and path.parent.name == '001':
            raise ValueError('Unreadable exported spectrum')
        return np.arange(4000.,4200.,10.),np.ones((4,20)),{}
    monkeypatch.setattr('efospec.qa.read_flux',read_flux)
    output=parent.parent/'QC/new-trials'
    result=workflow.run_trials(parent,raw.name,recipe,output)
    assert result['status']=='review_required' and result['recommended_trial']=='002'
    assert not result['trials'][0]['eligible']
    assert not (parent.parent/'QC/manual-recovery-selection.json').exists()
    assert recipe['sky']['degree']==1
    with pytest.raises(FileExistsError):workflow.run_trials(parent,raw.name,recipe,output)


@pytest.mark.parametrize('command', ['use-extraction-in-report', 'select-recovery'])
def test_select_cli_updates_only_the_explicit_trial(tmp_path,capsys,command):
    from efospec.__main__ import main
    _, output, trial=make_selection(tmp_path)
    assert main([command,str(output),'--trial','001'])==0
    assert json.loads(capsys.readouterr().out)['path']==str(trial)


def test_new_plot_symlink_cannot_corrupt_selection(tmp_path):
    from efospec.recovery_workflow import select_trial
    parent,output,trial=make_selection(tmp_path)
    outside=tmp_path/'outside.jpg';outside.write_bytes(b'outside')
    (trial/'plot.jpg').symlink_to(outside)
    with pytest.raises(ValueError,match='file link outside'):
        select_trial(output,'001')
    assert not (parent.parent/'QC/manual-recovery-selection.json').exists()
