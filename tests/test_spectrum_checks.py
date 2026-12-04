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
