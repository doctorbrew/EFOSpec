import numpy as np
import pytest
from efospec.paired_apertures import extract_pair


def test_two_signals_are_excluded_from_bounded_sky_and_inputs_preserved():
    rng=np.random.default_rng(5);y,x=np.indices((100,140));background=100+.05*x
    data=background+rng.normal(0,1,x.shape)
    data[:,60:68]+=20;data[:,75:83]+=30
    arrays=dict(data=data,waveair=6500+y*5.+x*.001,ivar=np.ones_like(data),
                mask=np.zeros_like(data,int),raw_spatial_origin=0)
    before=data.copy()
    specs,cross,sky=extract_pair(arrays,[[60,68],[75,83]],[[20,50],[95,125]])
    assert np.median(specs[0]['flux'][specs[0]['valid']])==pytest.approx(160,abs=3)
    assert np.median(specs[1]['flux'][specs[1]['valid']])==pytest.approx(240,abs=3)
    assert np.all(cross>=0)
    np.testing.assert_array_equal(data,before)
    with pytest.raises(ValueError,match='flank BOTH'):
        extract_pair(arrays,[[60,68],[75,83]],[[20,50],[75,105]])
