"""Default host analysis attempts independent workflows and exposes failures."""
import json
from pathlib import Path

import pytest
from efospec import nightly_host, acquisition_catalogues, redshift_run


@pytest.mark.parametrize('catalogue_failure,redshift_partial', [(False,False),(True,False),(False,True)])
def test_independent_attempts_and_complete_only_activation(tmp_path, monkeypatch, catalogue_failure, redshift_partial):
    revision = tmp_path/'runs/2026-11-25/efospec/nightly/revision'
    revision.mkdir(parents=True)
    (revision/'night.json').write_text(json.dumps({'night':'2026-11-25','targets':['ATtest']}))
    calls = []
    def catalogues(night, output, **kwargs):
        calls.append(('catalogues', output))
        assert night == '2026-11-25' and kwargs['targets'] == ['ATtest']
        assert kwargs['project_root'] == tmp_path
        if catalogue_failure: raise ValueError('No acquisition frames')
        return {'status':'complete'}
    def redshifts(night, output, **kwargs):
        calls.append(('redshifts', output))
        assert night == '2026-11-25' and kwargs['project_root'] == tmp_path
        return {'status':'partial' if redshift_partial else 'complete'}
    monkeypatch.setattr(acquisition_catalogues, 'check_acquisition_catalogues', catalogues)
    monkeypatch.setattr(redshift_run, 'measure_night', redshifts)
    monkeypatch.setattr(redshift_run, 'activate_measurements', lambda output, **kw: calls.append(('activate',output)))
    result = nightly_host.run_host_review(revision)
    assert [c[0] for c in calls] == ['catalogues','redshifts'] + ([] if redshift_partial else ['activate'])
    assert result['status'] == ('partial' if catalogue_failure or redshift_partial else 'complete')
    assert json.loads((revision/'host-review.json').read_text()) == result
    old_paths = [p for _,p in calls]
    calls.clear()
    nightly_host.run_host_review(revision)
    assert all(p not in old_paths for _,p in calls)
