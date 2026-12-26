"""Daily response isolation and failure policy."""
from copy import deepcopy
from pathlib import Path
import pytest
from efospec.daily_reduction import select_response, matches
from efospec.inventory import sha256


def frame(mjd=61342.2):
    return dict(night='20261029', setup=dict(grism='Gr13',filter='Free',slit='slit1.5',
                binx=2,biny=2,readout='fastL'), metadata={'MJD-OBS':mjd})


def entry(tmp_path, mjd=61342.1):
    paths=[]
    for name in ('response','raw','extinction'):
        p=tmp_path/name;p.write_text(name);paths.append(p)
    response=dict(path=str(paths[0]),sha256=sha256(paths[0]), standard_raw=str(paths[1]),
                  standard_sha256=sha256(paths[1]),extinction=dict(path=str(paths[2]),sha256=sha256(paths[2])))
    return dict(frame=frame(mjd),fit=dict(status='response_built_unvalidated',response=response))


@pytest.mark.parametrize('key,value', [('filter','GG495'),('grism','Gr11'),('slit','slit1.0'),
    ('binx',1),('biny',1),('readout','slow')])
def test_no_cross_setup_response(tmp_path,key,value):
    std=entry(tmp_path); std['frame']['setup'][key]=value
    with pytest.raises(ValueError,match='no successful same-night'):
        select_response(frame(),[std])


def test_same_night_required_even_for_nearby_mjd(tmp_path):
    std=entry(tmp_path);std['frame']['night']='20261028'
    with pytest.raises(ValueError,match='no successful same-night'):select_response(frame(),[std])


def test_failed_response_is_not_selected_and_ties_fail(tmp_path):
    std=entry(tmp_path);other=deepcopy(std);other['fit']['status']='response_failed'
    other['frame']['metadata']['MJD-OBS']=61342.2
    assert select_response(frame(),[other,std]) is std
    other['fit']['status']='response_built_unvalidated'
    other['frame']['metadata']['MJD-OBS']=61342.3
    with pytest.raises(ValueError,match='tied'):select_response(frame(),[std,other])


@pytest.mark.parametrize('filename',['response','raw','extinction'])
def test_changed_inputs_cannot_be_applied(tmp_path,filename):
    std=entry(tmp_path);(tmp_path/filename).write_text('changed')
    with pytest.raises(ValueError,match='changed'):select_response(frame(),[std])

@pytest.mark.parametrize('grism,filter_name,route', [('Gr13','GG495','optical'), ('Gr16','OG530','red'), ('Gr11','Free','optical')])
def test_nightly_extracts_before_response_selection_and_retains_counts_on_failure(
        tmp_path, monkeypatch, capsys, grism, filter_name, route):
    """Exercise lifecycle independently of the expensive photon/calibration tests."""
    from efospec import daily_reduction as daily
    monkeypatch.setenv('EFOSPEC_COMPACT_EPOCH', '1')
    frames = []
    for role, name in [('standard_candidate','Standard'), ('science','Transient')]:
        f=frame(); f.update(path=str(tmp_path/(name+'.fits')), role=role, sha256=name, issues=[])
        f['setup'].update(grism=grism, filter=filter_name)
        f['metadata'].update(OBJECT=name, **{'DATE-OBS':'2026-10-30T01:00:00'})
        frames.append(f)
    monkeypatch.setattr(daily, 'reduction_inventory', lambda *a: dict(frames=frames,errors=[],identity_conflicts=[]))
    monkeypatch.setattr(daily, 'assess_native_readiness', lambda *a: dict(invalid_inputs=[],exposures=[
        dict(path=f['path'],setup=f['setup'],raw_calibrations={}) for f in frames]))
    monkeypatch.setattr(daily, 'calibration_key', lambda a: 'setup')
    monkeypatch.setattr(daily, 'validate_associations', lambda *a: None)
    attempted=[]
    def prepare(f, associations, directory, position, **kwargs):
        assert kwargs['validation_policy']=='full-spectrum'  # science and standards use the same default
        assert not kwargs['arc_supported_only']
        attempted.append((f['role'], kwargs['red_counts_only']))
        return dict(frame=f,engine=dict(objects={}),sky={},directory=directory,
                    arc={'reference_lines':[3888.646,7503.869]},shift=-3.,
                    bundle=dict(directory=directory,record={}))
    def counts(p, directory, **kwargs):
        assert kwargs.get('wavelength_coverage','arc-bracket') == 'detector-review'
        product=directory/'counts.fits'; product.write_text('retained counts')
        return dict(raw=p['frame']['path'],object=p['frame']['metadata']['OBJECT'],
            setup=p['frame']['setup'],product=str(product),flux_calibrated=False,
            product_sha256={str(product):sha256(product)}), []
    monkeypatch.setattr(daily, 'prepare', prepare)
    monkeypatch.setattr(daily, 'export_counts', counts)
    def fit(*args, **kwargs):
        assert 'wavelength_limits' in kwargs
        return dict(status='reference_unavailable',error='physical reference unavailable')
    monkeypatch.setattr(daily, 'fit_standard_response', fit)
    run=daily.reduce_daily(tmp_path,tmp_path/'new',night='2026-10-29',targets=['Transient'])
    assert attempted == [('standard_candidate', route=='red'), ('science', route=='red')]
    assert run['execution_status']=='partial' and not run['skipped'] and not run['results']
    assert len(run['review_counts'])==len(run['counts'])==2
    assert [e['stage'] for e in run['errors']]==['response_fit','response_selection']
    for r in run['review_counts']:
        assert Path(r['product']).read_text()=='retained counts'
        assert r['pending_checks'] and not r['flux_calibrated']
        assert r['route']==route
    from efospec.review_handoff import failures
    manifest=dict(review_counts=run['review_counts'],errors=[],skipped=[])
    assert all(e['code']=='calibration_pending' for e in failures(manifest))
    import json
    events = [json.loads(line[len('@EFOSPEC '):]) for line in capsys.readouterr().err.splitlines()
              if line.startswith('@EFOSPEC ')]
    starts = [event for event in events if event['kind'] == 'exposure_start']
    ends = [event for event in events if event['kind'] == 'exposure_end']
    assert [(event['index'], event['total']) for event in starts] == [(1, 2), (2, 2)]
    assert len(ends) == 2 and all(event['pending'] for event in ends)
    completed = [event['step'] for event in events if event['kind'] == 'exposure_step']
    assert completed == ['Trace, background and extraction', 'Counts export'] * 2
    # Failed response fits/selections must never print a completed flux export.
    assert 'Flux export' not in completed


from test_native_end_to_end import synthetic_raw_night


@pytest.mark.parametrize('filter_name', ['Free','GG495'])
def test_daily_raw_photons_preserve_flux_scale_and_include_unrequested_standard(
        synthetic_raw_night,tmp_path,monkeypatch,filter_name):
    # This photon/flux fixture contains only the legacy three sky lines, not
    # a full physical sky template. Replay that explicit validation policy.
    monkeypatch.setattr('efospec.nightly_review.validation_policy',lambda selection:'three-line')
    import builtins
    import io
    import numpy as np
    from astropy import units as u
    from astropy.io import fits
    from efospec import standard_reference
    from efospec.daily_reduction import reduce_daily
    root,science,standard=synthetic_raw_night
    if filter_name!='Free':
        import shutil
        source=root; root=tmp_path/'filtered-raw';root.mkdir()
        for path in source.glob('*.fits'):
            dest=root/path.name;shutil.copyfile(path,dest)
            with fits.open(dest,mode='update') as hdus:
                hdus[0].header['HIERARCH ESO INS FILT1 NAME']=filter_name
        science=root/science.name;standard=root/standard.name
    wave=np.arange(3000.,11001.,2.)
    def physical(frame,cache):
        return dict(name='SyntheticStandard',std_ra=0.,std_dec=0.,cal_file='synthetic-truth',
            std_source='test_photons',wave=wave*u.AA,
            flux=np.full(wave.shape,1000.)*u.erg/u.s/u.cm**2/u.AA)
    monkeypatch.setattr(standard_reference,'standard_reference',physical)
    def guard(original):
        def guarded(file,*args,**kwargs):
            if isinstance(file,(str,Path)) and any(s in str(file) for s in ('trunk/src/ntt','/archive/efosc','/database/')):
                raise AssertionError('daily route attempted to read archived calibration')
            return original(file,*args,**kwargs)
        return guarded
    monkeypatch.setattr(builtins,'open',guard(builtins.open))
    monkeypatch.setattr(io,'open',guard(io.open))
    revision=tmp_path/'nightly/r1'
    revision.mkdir(parents=True)
    daily=revision/'reduction'
    run=reduce_daily(root,daily,night='2024-11-14',targets=['SyntheticSN'])
    assert run['execution_status']=='complete', run['errors']
    assert len(run['standards'])==1 and len(run['results'])==2
    result=next(r for r in run['results'] if r['role']=='science')
    assert result['sky_flexure']['held_out_6363_pass']
    assert 'oxygen_review' in result and 'trial' not in result['oxygen_review']
    assert result['processing']['bias'] and result['processing']['flat']
    assert result['sensitivity']['standard_raw']==str(standard)
    assert result['sensitivity']['night']=='2024-11-14'
    assert result['sensitivity']['setup']['filter']==filter_name
    assert len(run['counts'])==2 and not run['review_counts']
    with fits.open(result['product']) as h:
        assert h[0].header['FLUXCAL']=='NATIVE' and h[0].header['WAVEMED']=='air'
        assert h[0].header['COVPOL']=='detector-review' and not h[0].header['WAVEVAL']
        assert h[0].header['EXTRBLUE']==h[0].header['EXTRRED']==0
        assert 'CALIBRATION_FLAGS' in h
        good=h['VALID'].data[0].astype(bool)
        # Known independent photon rate ratio: 3000/1200 versus 20000/100.
        assert np.median(h[0].data[0,0,good])/1.25e-16==pytest.approx(1.,rel=.08)
        assert np.all(np.isfinite(h[0].data[3,0,good]) & (h[0].data[3,0,good]>0))
    assert not run['held_out'] and not run['independent_flux_validation']
    with pytest.raises(FileExistsError):
        reduce_daily(root,daily,night='2024-11-14',targets=['SyntheticSN'])

    # Exercise both a single response application and a shared refit on these photons.
    from efospec.night_records import collect, read
    from efospec.rerun_plan import plan_rerun
    from efospec.rerun_steps import selection
    from efospec.incremental import plan_reduction
    import json
    from shutil import copyfile
    copyfile(daily/'inputs.json',revision/'observing-log.json')
    (revision/'night.json').write_text(json.dumps(dict(night=run['night'])))
    current,files=collect(revision,'original')
    assert current['deliverable']==[]
    assert any(p.startswith('flux_calib/') for p in files)
    frames=read(daily/'inputs.json')['frames']
    from efospec.epoch_report import EpochPage
    from efospec.retained_reductions import save_report_products
    save_report_products(EpochPage(tmp_path), revision, [(daily, run)])
    state = dict(night=run['night'], flux_calibration='same-night', wavelength_coverage='detector')
    update = plan_reduction(state, revision.parent/'r2', frames)
    assert not update['process'], update['warnings']
    assert {r['raw']:r['status'] for r in update['reuse']} == {
        str(science):'PROVISIONAL', str(standard):'PROVISIONAL'}
    # A reusable calculation must bind the native and detector quality evidence
    # to the same worker plan as the flux product.
    hashes = next(r['hashes'] for r in update['reuse'] if r['raw'] == str(science))
    for path in (result['native_spec1d'], result['native_spec2d'], result['images'],
                 result['calibration_coverage']['quality_ascii'], result['sensitivity']['path']):
        assert hashes[path] == sha256(Path(path))
    inputs={p:sha256(p) for p in files.values()}
    for mode,kwargs in [('local',dict(exposure=science.name)),('shared',dict(calibration=standard.name))]:
        request=plan_rerun(current,step='flux',**kwargs)
        scope=selection(request,current)
        assert len(scope['reapply'])==(1 if mode=='local' else 2)
        plan=plan_reduction(dict(night=run['night'],flat_selection=scope,
                                 flux_calibration='same-night'),revision,frames)
        path=revision/(mode+'.json')
        path.write_text(json.dumps(plan))
        replay=reduce_daily(root,tmp_path/mode,night=run['night'],incremental_plan=path)
        assert replay['execution_status']=='complete',replay['errors']
        after=next(r for r in replay['results'] if r['role']=='science')
        assert after['sensitivity']['standard_raw']==str(standard)
        assert 'oxygen_review' in after
        if 'path' in after['oxygen_review']:
            assert Path(after['oxygen_review']['path']).is_relative_to(tmp_path/mode)

        with fits.open(result['product']) as a, fits.open(after['product']) as b:
            for name in (0,'VALID','CALIBRATION_FLAGS'):
                np.testing.assert_array_equal(a[name].data,b[name].data)
            assert a[0].header['CRVAL1']==b[0].header['CRVAL1']
        assert all(sha256(p)==digest for p,digest in inputs.items())
    Path(result['images']).write_bytes(b'changed')
    with pytest.raises(ValueError,match='native extraction'):
        selection(request,current)
    update = plan_reduction(state, revision.parent/'r2', frames)
    assert [r['raw'] for r in update['process']] == [str(science)]


def test_failed_standard_prevents_science_export_without_archive_fallback(
        synthetic_raw_night,tmp_path,monkeypatch):
    from efospec import daily_reduction
    root,science,standard=synthetic_raw_night
    attempted=[]
    def fail(frame,*args,**kwargs):
        attempted.append(frame['path'])
        raise ValueError('standard background geometry rejected')
    monkeypatch.setattr(daily_reduction,'prepare',fail)
    run=daily_reduction.reduce_daily(root,tmp_path/'failed',night='2024-11-14',targets=['SyntheticSN'])
    assert attempted==[str(standard), str(science)]
    assert not run['results'] and not run['standards']
    assert run['execution_status']=='failed'
    assert len(run['errors'])==2
    assert run['errors'][1]['stage']=='native_extraction'
    assert 'standard background geometry rejected' in run['errors'][1]['error']
    assert not list((tmp_path/'failed/products').iterdir())


def test_failed_science_wavelengths_retain_only_explicit_review_counts(synthetic_raw_night,tmp_path,monkeypatch):
    import numpy as np
    from astropy import units as u
    from astropy.io import fits
    from efospec import daily_reduction
    from efospec.native_sky import SkyValidationError
    original=daily_reduction.prepare
    def missing_check(frame,*args,**kwargs):
        if frame['role']=='science' and not kwargs.get('arc_only_review'):
            raise SkyValidationError('independent 6363 line absent',[])
        return original(frame,*args,**kwargs)
    monkeypatch.setattr(daily_reduction,'prepare',missing_check)
    wave=np.arange(3000.,11001.,2.)
    monkeypatch.setattr('efospec.standard_reference.standard_reference',lambda *args:
        dict(name='SyntheticStandard',cal_file='synthetic-truth',std_source='test_photons',
             wave=wave*u.AA,flux=np.full(wave.shape,1000.)*u.erg/u.s/u.cm**2/u.AA))
    root,science,standard=synthetic_raw_night
    run=daily_reduction.reduce_daily(root,tmp_path/'review',night='2024-11-14',targets=['SyntheticSN'])
    assert len(run['errors'])==1 and len(run['review_counts'])==1
    assert all(r['role']=='standard_candidate' for r in run['results'])
    counts=run['review_counts'][0]
    assert not counts['flux_calibrated'] and not counts['science_validated']
    assert 'trial' not in counts['oxygen_review']
    assert counts['sky_flexure']['shift_angstrom']==0.
    assert counts['sky_flexure']['held_out_6363_pass'] is False
    with fits.open(counts['product']) as hdus:
        assert hdus[0].header['FLUXCAL']=='NONE'
        assert hdus[0].header['BUNIT']=='electron'
    assert not run['review_counts_errors']
    # Explicit rescue preserves the failed parent and labels FITS/ASCII output.
    from efospec.rescue import rescue_daily
    from efospec.report import reduction_methods
    parent=tmp_path/'review';before=sha256(parent/'run.json')
    original_count=sha256(Path(counts['product']))
    for primary in ('optimal','boxcar'):
        rescued=rescue_daily(parent,tmp_path/('rescue-'+primary),night='2024-11-14',
            boxcar_targets=['SyntheticSN'] if primary=='boxcar' else [])
        assert not rescued['errors'],rescued['errors']
        result=rescued['results'][0]
        assert result['status']=='PROVISIONAL' and not result['wavelength_validated']
        assert result['primary_extraction']==primary
        assert result['sky_flexure']['shift_angstrom']==0
        assert not result['sky_flexure']['held_out_6363_pass']
        with fits.open(result['product'],checksum=True) as hdus:
            h=hdus[0].header;good=hdus['VALID'].data[0].astype(bool)
            assert h['EPSTATUS']=='PROVISIONAL' and h['WAVEVAL'] is False
            assert h['FLXVALID'] is False and h['WAVSHIFT']==0
            assert h['EXTRPRI']==primary.upper() and h['BANDID1']==primary+' flux'
            assert h['BANDID4']==primary+' flux uncertainty'
            assert np.median(hdus[0].data[0,0,good])/1.25e-16==pytest.approx(1.,rel=.08)
            assert np.all(np.isfinite(hdus[0].data[3,0,good]) & (hdus[0].data[3,0,good]>0))
            assert all(x.verify_checksum()==1 and x.verify_datasum()==1 for x in hdus)
        assert 'PROVISIONAL' in Path(result['product']).with_suffix('.asci').read_text().splitlines()[0]
        stages,summary,_=reduction_methods(rescued)
        assert 'PROVISIONAL' in summary
        assert 'no flexure correction' in next(d for s,_,d in stages if s=='Wavelength calibration')
        with np.load(counts['images']) as original_images, np.load(result['images']) as rescue_images:
            for plane in ('bad_pixels', 'ivar', 'rn2img', 'img_scale', 'base_var'):
                key = 'processed_' + plane
                np.testing.assert_array_equal(original_images[key], rescue_images[key])
    # Replay the rescued boxcar through the same recipe preflight as the desktop.
    from efospec.jobs import Workbench
    from efospec.__main__ import main
    import json
    source = tmp_path/'rescue-boxcar'
    product = Path(result['product']).name
    backend = Workbench(source)
    exposure = backend.exposure(product)
    recipe = backend.validate(product, exposure.default_recipe())['recipe']
    request = tmp_path/'recipe.json'
    request.write_text(json.dumps(recipe))
    child = tmp_path/'replayed'
    assert main(['reextract', str(source), '--product', product, '--recipe', str(request),
                 '--output', str(child), '--skip-report']) == 0
    replayed = json.loads((child/'run.json').read_text())
    assert replayed['input_sha256'] == backend.exposure(product).hashes == exposure.hashes
    row = replayed['results'][0]
    assert row['primary_extraction'] == 'boxcar'
    assert fits.getheader(row['product'])['EXTRPRI'] == 'BOXCAR'
    assert row['wavelength_warning'] == result['wavelength_warning']
    assert row['status'] == 'PROVISIONAL' and not row['wavelength_validated']
    with np.load(row['images']) as saved:
        for key, value in exposure.context.processed.items():
            np.testing.assert_array_equal(saved['processed_'+key], value)
    assert sha256(parent/'run.json')==before
    assert sha256(Path(counts['product']))==original_count
    Path(counts['ascii']).write_text('changed')
    rejected=rescue_daily(parent,tmp_path/'rescue-tampered',night='2024-11-14')
    assert not rejected['results'] and 'product changed' in rejected['errors'][0]['error']
