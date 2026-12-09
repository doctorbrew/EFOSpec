import json
from types import SimpleNamespace
import numpy as np
import pytest
from astropy import units as u
from efospec.inventory import sha256


@pytest.mark.parametrize('with_review_counts', [False, True])
def test_native_saved_window_verification_and_raw_tampering(tmp_path,monkeypatch,with_review_counts):
    from pypeit.core.wave import vactoair
    from efospec import native_calibrations as cal
    from efospec.native_recovery import load_failed
    def save(p,value):p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(value))
    raw=tmp_path/'raw.fits';raw.write_bytes(b'raw')
    frame={'path':str(raw),'sha256':sha256(raw),'setup':{'grism':'Gr13'},'metadata':{'OBJECT':'target'}}
    run=tmp_path/'run';assoc={k:{'sha256':[k]} for k in ('bias','flat','arc')}
    save(run/'inputs.json',{'frames':[frame]});save(run/'setup-checks.json',{'exposures':[{'path':str(raw),'raw_calibrations':assoc}]})
    save(run/'group/calibration.json',{'setup':frame['setup'],'associations':assoc})
    data=np.arange(1400,dtype=float).reshape(20,70);wave=np.full(data.shape,6000.)
    path=run/'exposure/native/window.npz';path.parent.mkdir(parents=True)
    np.savez(path,data=data[5:15,10:60],waveair=vactoair(wave[5:15,10:60]*u.AA).value,found_traces=np.full((1,10),25.))
    save(run/'exposure/sky-check.json',{'raw_sha256':frame['sha256'],'shift_angstrom':0.,'held_out_6363_pass':False})
    manifest={'errors':[{'path':str(raw),'diagnostics':{'diagnostic_file':str(path)}}]}
    if with_review_counts:
        # A wavelength failure leaves a pre-extraction snapshot without a sky
        # check; the later arc-only extraction has the usable recovery bundle.
        preview=run/'failed/native/pre-extraction.npz';preview.parent.mkdir(parents=True)
        np.savez(preview,data=data[5:15,10:60],waveair=vactoair(wave[5:15,10:60]*u.AA).value)
        manifest['errors'][0]['diagnostics']['diagnostic_file']=str(preview)
        manifest['review_counts']=[dict(raw=str(raw),images=str(path),product_sha256={str(path):sha256(path)})]
    save(run/'run.json',manifest)
    bundle={'wavevac':wave,'record':{'wavelength':{'reference_lines_vacuum':[4000.,8000.]}}}
    image=SimpleNamespace(image=data,ivar=np.ones_like(data),rn2img=1.,base_var=1.,img_scale=1.,detector={},fullmask=SimpleNamespace(flagged=lambda:np.zeros_like(data,dtype=bool)))
    def replay(f,b,*,legacy_gain_replay=False):
        assert legacy_gain_replay  # This path verifies an existing saved crop.
        return image
    monkeypatch.setattr(cal,'load_calibrations',lambda p:bundle);monkeypatch.setattr(cal,'process_exposure',replay)
    e=SimpleNamespace(run=run,manifest=manifest);load_failed(e,raw.name)
    assert e.window.origin==(5,10)
    assert e.candidates==[{'raw_spatial_pixel':35.}]
    if with_review_counts:
        original=path.read_bytes();path.write_bytes(b'changed')
        with pytest.raises(ValueError,match='review image changed'):load_failed(e,raw.name)
        path.write_bytes(original)
    raw.write_bytes(b'changed')
    with pytest.raises(ValueError,match='raw input changed'):load_failed(e,raw.name)


def test_manual_recovery_selection_rejects_changed_manifest(tmp_path):
    from efospec.manual_recovery_report import selected_manual_recoveries
    parent=tmp_path/'reduction';parent.mkdir();(parent/'run.json').write_text('{}')
    qc=tmp_path/'QC';qc.mkdir();trial=qc/'trial';trial.mkdir();manifest=trial/'run.json';manifest.write_text('{}')
    (qc/'manual-recovery-selection.json').write_text(json.dumps({'parent_sha256':sha256(parent/'run.json'),'runs':[{'path':str(trial),'sha256':{str(manifest):sha256(manifest)}}]}))
    manifest.write_text('{"changed":true}')
    with pytest.raises(ValueError,match='product changed'):selected_manual_recoveries(parent)


@pytest.mark.parametrize('change',[None,'raw','product','wavelength'])
@pytest.mark.parametrize('legacy_alias',[False,True])
def test_manual_recovery_report_accepts_only_bound_supported_products(tmp_path,change,legacy_alias):
    from efospec.manual_recovery_report import selected_manual_recoveries
    parent=tmp_path/'reduction';parent.mkdir();(parent/'run.json').write_text('{}')
    trial=tmp_path/'QC/trial';trial.mkdir(parents=True)
    if legacy_alias:
        alias=tmp_path/'legacy-QC';alias.symlink_to(tmp_path/'QC',target_is_directory=True)
        trial=alias/'trial'
    raw=tmp_path/'raw.fits';raw.write_bytes(b'raw')
    product=trial/'flux.fits';product.write_bytes(b'flux')
    native=trial/'spec1d.fits';native.write_bytes(b'native')
    result=dict(raw=str(raw),raw_sha256=sha256(raw),product=str(product),native_spec1d=str(native),
                sky_flexure={'held_out_6363_pass':change!='wavelength'})
    manifest=trial/'run.json'
    manifest.write_text(json.dumps(dict(parent_sha256=sha256(parent/'run.json'),execution_status='complete',results=[result])))
    (tmp_path/'QC/manual-recovery-selection.json').write_text(json.dumps(dict(
        parent_sha256=sha256(parent/'run.json'),runs=[dict(path=str(trial),
        sha256={str(p):sha256(p) for p in (manifest,product,native)})])))
    if change in ('raw','product'):
        (raw if change=='raw' else product).write_bytes(b'changed')
    if change:
        with pytest.raises(ValueError,match={'raw':'raw changed','product':'product changed','wavelength':'wavelength check failed'}[change]):
            selected_manual_recoveries(parent)
    else:
        selected=selected_manual_recoveries(parent)
        assert selected[0][0]==trial.resolve() and selected[0][1]['results']==[result]


@pytest.mark.parametrize('valid_fraction,parent_accepted,new_accepted,sky_error',[(0.,True,True,False),(.9,True,True,False),(.9,False,True,False),(.9,False,False,False),(.9,False,False,True)])
@pytest.mark.parametrize('wide', [False, True])
def test_native_flux_export_requires_supported_response_and_records_failures(tmp_path,monkeypatch,valid_fraction,parent_accepted,new_accepted,sky_error,wide):
    from efospec.native_recovery import extract_native
    from efospec.recipes import DetectorWindow
    import efospec.revisions as revisions
    run=tmp_path/'parent';run.mkdir();(run/'run.json').write_text('{}');group=run/'calibration.json';group.write_text('{}')
    frame={'path':'/raw/test.fits','sha256':'a'*64};associations={'arc':{},'flat':{},'bias':{}}
    (run/'setup-checks.json').write_text(json.dumps({'exposures':[{'path':frame['path'],'raw_calibrations':associations}]}))
    hashes={k:'a'*64 for k in ('raw','images','manifest')};hashes['calibration']=sha256(group)
    e=SimpleNamespace(run=run,frame=frame,result={'object':'test'},window=DetectorWindow((100,201),(0,448)),images={'found_traces':np.full((1,100),100.)},hashes=hashes,context=SimpleNamespace(calibration={'mode':'native'},sky_qa={'held_out_6363_pass':parent_accepted}),manifest={'night':'2026-10-28','input_dir':'/raw','standards':[]})
    frame['setup']={'grism':'Gr11','filter':'Free'}
    if wide:e.manifest['wavelength_coverage']='detector'
    monkeypatch.setattr(revisions,'FailedExposure',lambda *a:e)
    response={'path':'response.fits','extinction':{}}
    standard_sky={'status':'unvalidated','warnings':[{'code':'standard_sky_unvalidated','message':'standard retains arc wavelengths'}]}
    monkeypatch.setattr('efospec.daily_reduction.select_response',lambda *a:dict(
        frame={'setup':{'grism':'Gr16'}},fit={'response':response},calibration={'raw_inputs':{}},
        counts={'calibration_directory':str(run),'sky_flexure':standard_sky}))
    def prepare(frame,assoc,output,position,**kw):
        assert kw['arc_supported_only'] is not wide
        if sky_error and not kw.get('arc_only_review'):
            from efospec.native_sky import SkyValidationError
            raise SkyValidationError('measured sky SNR below reference',[{'peak_snr':5.6}])
        assert kw['reviewed_source']['identity']['method']=='operator_background'
        assert kw['spatial_half_width']==100 and position==548.
        return dict(bundle={'record':{'raw_inputs':{}}},detector={},data=np.ones((100,201)),waveair=np.ones((100,201)),xlo=448,ylo=0,engine={'source_selection':{}},arc={},shift=0.,sky={'held_out_6363_pass':new_accepted},processed={},basename='test')
    monkeypatch.setattr('efospec.native_reduction.prepare',prepare)
    def export(context,*args,**kwargs):
        assert context.hint_info['association']=='UNVERIFIED_manual_background_recovery'
        assert ('coverage_policy' in context.calibration) is wide
        assert context.calibration['mode']=='native_raw_only'
        assert context.calibration['sensitivity']['standard_wavelength_status']==standard_sky
        assert context.calibration['sensitivity']['independent_flux_validation'] is False
        if sky_error:
            assert context.calibration['wavelength_policy']=='provisional_arc_only'
            assert context.shift==0. and context.sky_qa['held_out_6363_pass'] is False
            assert context.sky_qa['failed_validation']['lines'][0]['peak_snr']==5.6
        return {'valid_flux_fraction':valid_fraction}
    monkeypatch.setattr('efospec.products.export_spectrum',export)
    monkeypatch.setattr('efospec.run_record.snapshot_sources',lambda p:{})
    recipe=dict(schema_version=1,engine_version='3.0.0',coordinates='raw_detector_pixels_zero_based',input_sha256=hashes,source_mode='manual',objects=[dict(id='primary',label='test',kind='point',spec=50.,spat=548.,radius=7.,fwhm=4.)],sky=dict(mode='polynomial',include=[[500,530],[575,605]],exclude=[],degree=2,sigma_clip=4.))
    if not new_accepted and not sky_error:
        with pytest.raises(ValueError,match='New wavelength check failed'):extract_native(run,'test.fits',recipe,tmp_path/'output')
        saved=json.loads((tmp_path/'output/run.json').read_text());assert saved['execution_status']=='failed' and not saved['results']
    elif valid_fraction:
        result=extract_native(run,'test.fits',recipe,tmp_path/'output');assert result['results'][0]['role']=='science'
        if sky_error:
            assert result['status']=='PROVISIONAL' and not result['wavelength_validated']
            assert result['warnings'][0]['diagnostics']['lines'][0]['peak_snr']==5.6
    else:
        with pytest.raises(ValueError,match='supported calibrated flux'):extract_native(run,'test.fits',recipe,tmp_path/'output')
        saved=json.loads((tmp_path/'output/run.json').read_text());assert saved['execution_status']=='failed' and not saved['results']
    assert recipe['sky']['mode']=='polynomial'  # caller's saved recipe stays unchanged


def test_manual_count_presentation_requires_bound_products(tmp_path):
    from efospec.manual_recovery_report import selected_manual_recoveries
    parent=tmp_path/'reduction';parent.mkdir();(parent/'run.json').write_text('{}')
    trial=tmp_path/'QC/counts';trial.mkdir(parents=True)
    raw=tmp_path/'raw.fits';raw.write_bytes(b'raw')
    paths={key:trial/key for key in ('product','ascii','native_spec1d','images')}
    for p in paths.values():p.write_bytes(b'counts')
    hashes={str(p):sha256(p) for p in paths.values()}
    record=dict(raw=str(raw),raw_sha256=sha256(raw),flux_calibrated=False,science_validated=False,product_sha256=hashes,**{k:str(p) for k,p in paths.items()})
    manifest=trial/'run.json';manifest.write_text(json.dumps(dict(parent_sha256=sha256(parent/'run.json'),execution_status='complete',results=[],review_counts=[record])))
    pointer=tmp_path/'QC/manual-recovery-selection.json'
    selection=dict(parent_sha256=sha256(parent/'run.json'),runs=[dict(path=str(trial),sha256={**hashes,str(manifest):sha256(manifest)})])
    pointer.write_text(json.dumps(selection));assert len(selected_manual_recoveries(parent))==1
    selection['runs'][0]['sha256'].pop(str(paths['images']));pointer.write_text(json.dumps(selection))
    with pytest.raises(ValueError,match='unbound manual review'):selected_manual_recoveries(parent)
