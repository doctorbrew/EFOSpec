import json
from pathlib import Path
import numpy as np
import pytest
from efospec.inventory import sha256
from efospec.spectrum_checks import run_check


def test_hash_bound_driver_preserves_inputs_and_revisions(tmp_path):
    w=np.arange(6700.,7900.,2.);tw=np.arange(6600.,8000.,.1)
    source=tmp_path/'source.npz';template=tmp_path/'template.npz'
    np.savez(source,wave=w,flux=np.ones_like(w),sigma=np.ones_like(w)*.01,valid=np.ones_like(w,bool))
    np.savez(template,wave=tw,transmission=np.ones_like(tw))
    entry=lambda p:dict(path=str(p),sha256=sha256(p))
    recipe=dict(kind='telluric',night='2026-12-03',object='AT2026alet',spectrum=entry(source),template=entry(template),
        settings=dict(medium='air',template_medium='air',frame='topocentric',template_frame='topocentric',
                      absorption_corrected=False,resolution_matched=True))
    path=tmp_path/'recipe.json';path.write_text(json.dumps(recipe))
    first=run_check(path,tmp_path);second=run_check(path,tmp_path)
    assert first['result']!=second['result'] and Path(first['result']).is_file()
    assert sha256(source)==recipe['spectrum']['sha256']
    source.write_bytes(b'changed')
    with pytest.raises(ValueError,match='hash mismatch'):run_check(path,tmp_path)


def test_fits_recipe_checks_metadata_and_preserves_input(tmp_path):
    from astropy.io import fits
    w=np.arange(6700.,7900.,2.)
    path=tmp_path/'spectrum.fits'
    h=fits.Header(dict(CRVAL1=w[0],CD1_1=2.,CRPIX1=1.,WAVEMED='air',SPECSYS='TOPOCENT',
                       TELLURIC='NONE',OBJECT='AT2026alet',**{'DATE-OBS':'2026-12-04T03:00:00'}))
    bands=np.array([np.ones_like(w),np.ones_like(w),np.zeros_like(w),np.full_like(w,.01)])[:,None,:]
    fits.HDUList([fits.PrimaryHDU(bands,h),fits.ImageHDU(np.ones((4,len(w)),dtype='uint8'),name='VALID')]).writeto(path)
    t=tmp_path/'template.npz';np.savez(t,wave=np.arange(6600.,8000.),transmission=np.ones(1400))
    entry=lambda p:dict(path=str(p),sha256=sha256(p))
    recipe=dict(kind='telluric',night='2026-12-03',object='AT2026alet',spectrum=dict(entry(path),format='efospec-fits'),template=entry(t),
        settings=dict(medium='air',template_medium='air',frame='topocentric',template_frame='topocentric',absorption_corrected=False,resolution_matched=True))
    p=tmp_path/'recipe.json';p.write_text(json.dumps(recipe))
    result=run_check(p,tmp_path)
    assert result['status']=='unavailable' and sha256(path)==recipe['spectrum']['sha256']
    recipe['settings']['medium']='vacuum';p.write_text(json.dumps(recipe))
    with pytest.raises(ValueError,match='metadata'):run_check(p,tmp_path)


def test_recipe_cli_is_available(tmp_path):
    from efospec.__main__ import main
    with pytest.raises(SystemExit) as exc:
        main(['check-spectrum','--help'])
    assert exc.value.code == 0


def test_saved_recipe_replays_relative_inputs(tmp_path):
    w=np.arange(6700.,7900.,2.)
    np.savez(tmp_path/'s.npz',wave=w,flux=np.ones_like(w),sigma=np.ones_like(w)*.01,valid=np.ones_like(w,bool))
    np.savez(tmp_path/'t.npz',wave=w,transmission=np.ones_like(w))
    recipe=dict(kind='telluric',night='2026-12-03',object='SNtest',
        spectrum=dict(path='s.npz',sha256=sha256(tmp_path/'s.npz')),
        template=dict(path='t.npz',sha256=sha256(tmp_path/'t.npz')),
        settings=dict(medium='air',template_medium='air',frame='topocentric',template_frame='topocentric',
                      absorption_corrected=False,resolution_matched=True))
    path=tmp_path/'input.json';path.write_text(json.dumps(recipe))
    first=run_check(path,tmp_path)
    saved=Path(first['result']).with_name('recipe.json')
    second=run_check(saved,tmp_path)
    assert second['status']==first['status'] and first['result']!=second['result']
    assert saved.with_name('source-recipe.json').read_bytes()==path.read_bytes()
