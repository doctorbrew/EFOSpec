from types import SimpleNamespace
import json
import numpy as np
import pytest
from efospec.cosmic_evidence import save_cosmic_evidence
from efospec.inventory import sha256


def test_mask_saved_before_tracing_without_changing_samples(tmp_path):
    raw=tmp_path/'raw';raw.write_bytes(b'unchanged')
    mask=np.zeros((20,30),bool);mask[5,9]=True
    image=SimpleNamespace(image=np.arange(600).reshape(20,30),ivar=np.ones((20,30)),
        fullmask=SimpleNamespace(flagged=lambda flag=None:mask.copy()))
    settings=dict(mask_cr=True,lamaxiter=4,grow=1.5,rmcompact=True,sigclip=5.,sigfrac=.3,objlim=5.)
    before=image.image.copy()
    r=save_cosmic_evidence(image,dict(path=str(raw),sha256=sha256(raw)),settings,tmp_path/'native')
    assert r['flagged_pixels']==1 and r['stage']=='before_source_finding'
    with np.load(r['mask_file']) as a:np.testing.assert_array_equal(a['cosmic_mask'],mask)
    np.testing.assert_array_equal(image.image,before)
    assert raw.read_bytes()==b'unchanged'
    with pytest.raises(FileExistsError):
        save_cosmic_evidence(image,dict(path=str(raw),sha256=sha256(raw)),settings,tmp_path/'native')


def test_pypeit_rejection_protects_synthetic_trace_and_sky_line():
    from pypeit.core.procimg import lacosmic
    rng=np.random.default_rng(16);y,x=np.indices((160,120))
    signal=100+200*np.exp(-.5*((x-60)/3.)**2)+80*np.exp(-.5*((y-80)/2.)**2)
    image=signal+rng.normal(0,np.sqrt(signal));truth=np.zeros_like(image,bool)
    for i,j in [(20,20),(40,75),(110,50),(140,100)]:image[i,j]+=10000;truth[i,j]=True
    before=image.copy()
    from efospec.native_calibrations import native_parameters
    from efospec.pypeit_adapter import EFOSpecEFOSC2Spectrograph
    par=native_parameters(EFOSpecEFOSC2Spectrograph())['scienceframe']['process']
    mask=lacosmic(image,varframe=signal,maxiter=par['lamaxiter'],grow=par['grow'],
                  sigclip=par['sigclip'],sigfrac=par['sigfrac'],objlim=par['objlim'],
                  remove_compact_obj=par['rmcompact'])
    assert (mask&truth).sum()==4
    assert (mask&~truth).sum()/(~truth).sum()<.005
    assert mask[:,57:64].mean()<.005 and mask[78:83,:].mean()<.005
    np.testing.assert_array_equal(image,before)


@pytest.mark.parametrize('bad_kind', ['disabled', 'unpropagated', 'changed_raw'])
def test_invalid_mask_evidence_is_rejected(tmp_path,bad_kind):
    raw=tmp_path/'raw';raw.write_bytes(b'unchanged')
    frame=dict(path=str(raw),sha256=sha256(raw))
    mask=np.ones((2,2),bool)
    image=SimpleNamespace(image=np.ones((2,2)),ivar=np.ones((2,2)),
        fullmask=SimpleNamespace(flagged=lambda flag=None: mask if flag or bad_kind!='unpropagated' else ~mask))
    settings=dict(mask_cr=bad_kind!='disabled',lamaxiter=4,grow=1.5,rmcompact=True,sigclip=5.,sigfrac=.3,objlim=5.)
    if bad_kind=='changed_raw':raw.write_bytes(b'changed')
    with pytest.raises(ValueError):save_cosmic_evidence(image,frame,settings,tmp_path/'native')
