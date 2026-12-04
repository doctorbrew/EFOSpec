import numpy as np
import pytest
from efospec.halpha_compare import compare_profiles

def spectrum(width):
    w=np.arange(6300.,6850.,1.5)
    f=np.ones_like(w)*10
    for c,a in [(6549.86,15),(6564.61,80),(6585.27,45)]:f+=a*np.exp(-.5*((w-c)/width)**2)
    return dict(wave=w,flux=f,sigma=np.ones_like(w),valid=np.ones_like(w,bool))

def test_equal_width_null_and_broader_profile_are_review_only():
    s=spectrum(4.)
    r,_=compare_profiles(s,s,redshift=0.,medium='vacuum',lsf_fwhm=3.,independent_errors=True)
    assert abs(r['observed_width_difference_kms'])<1e-5
    r,_=compare_profiles(spectrum(8.),s,redshift=0.,medium='vacuum',lsf_fwhm=3.,independent_errors=True)
    assert r['observed_width_difference_kms']>300
    assert r['status']=='inconclusive_review_required'
    with pytest.raises(ValueError,match='covariance'):
        compare_profiles(s,s,redshift=0.,medium='vacuum',lsf_fwhm=3.,independent_errors=False)
