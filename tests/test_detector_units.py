import json
import numpy as np
import pytest
from astropy.io import fits
from efospec.detector_units import gain_e_per_adu, require_matching_response_gain


def test_inverse_cards_have_explicit_units_and_rounding():
    assert gain_e_per_adu({'ESO DET OUT1 GAIN':.91,'ESO DET OUT1 CONAD':1.10})==1.10
    assert gain_e_per_adu({'ESO DET OUT1 GAIN':.91})==pytest.approx(1/.91)
    for value in [0,-1,float('nan')]:
        with pytest.raises(ValueError):gain_e_per_adu({'ESO DET OUT1 GAIN':.91,'ESO DET OUT1 CONAD':value})
    with pytest.raises(ValueError,match='inconsistent'):
        gain_e_per_adu({'ESO DET OUT1 GAIN':.91,'ESO DET OUT1 CONAD':.91})


def test_mixed_response_units_rejected_but_legacy_replay_retained(tmp_path):
    raw=tmp_path/'raw.fits';response=tmp_path/'response.fits'
    fits.PrimaryHDU(header=fits.Header({'ESO DET OUT1 GAIN':.91,'ESO DET OUT1 CONAD':1.1})).writeto(raw)
    fits.PrimaryHDU().writeto(response)
    response.with_suffix('.json').write_text(json.dumps({'standard_raw':str(raw)}))
    require_matching_response_gain(response,.91)
    with pytest.raises(ValueError,match='different detector gain conventions'):
        require_matching_response_gain(response,1.1)
    with fits.open(response,mode='update') as hdus:hdus[0].header['GAINEPAD']=1.1
    require_matching_response_gain(response,1.1)
    with pytest.raises(ValueError):require_matching_response_gain(response,.91)
