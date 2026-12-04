import numpy as np
import pytest
from efospec.telluric_checks import check_offsets

@pytest.mark.parametrize('delta',[-2.25,0.,1.75])
def test_shift_sign_and_subpixel_offsets(delta):
    w=np.arange(6700.,7900.,2.);tw=np.arange(6600.,8000.,.1)
    t=np.ones_like(tw)
    for c in [6860.,6885.,6910.,7600.,7640.,7680.]:t*=1-.3*np.exp(-.5*((tw-c)/4.)**2)
    f=np.interp(w+delta,tw,t)
    r=check_offsets(w,f,np.full_like(w,.003),np.ones_like(w,bool),tw,t,
        medium='air',template_medium='air',frame='topocentric',template_frame='topocentric',
        absorption_corrected=False,resolution_matched=True)
    assert r['status']=='bands_agree_review_required'
    for b in r['bands']:assert b['delta_angstrom']==pytest.approx(delta,abs=.02)
    assert r['applied_shift_angstrom']==0


def test_featureless_and_frame_mismatch_cannot_pass():
    w=np.arange(6700.,7900.,2.);tw=np.arange(6600.,8000.,.1)
    args=dict(medium='air',template_medium='air',frame='topocentric',template_frame='topocentric',
              absorption_corrected=False,resolution_matched=True)
    r=check_offsets(w,np.ones_like(w),np.full_like(w,.01),np.ones_like(w,bool),tw,np.ones_like(tw),**args)
    assert r['status']=='unavailable'
    with pytest.raises(ValueError,match='topocentric'):
        check_offsets(w,w,w,w>0,tw,np.ones_like(tw),**dict(args,frame='barycentric'))
