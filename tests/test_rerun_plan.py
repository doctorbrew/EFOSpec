import pytest
from efospec.rerun_plan import plan_rerun


@pytest.fixture
def linked():
    return dict(generation='g1', files={}, dependencies={
        'extraction/S': [], 'response/S':['extraction/S'],
        'extraction/A':[], 'flux/A':['extraction/A','response/S'],
        'extraction/B':[], 'flux/B':['extraction/B','response/S'],
        'host/A':['flux/A'], 'host/B':[], 'acquisition/A':[],
        'classification/A':['flux/A']})


def test_shared_response_scope(linked):
    local = plan_rerun(linked, step='extraction', exposure='A')
    assert local['affected'] == ['A']
    assert 'host/A' in local['jobs'] and 'acquisition/A' in local['retain']
    shared = plan_rerun(linked, step='flux', calibration='S')
    assert set(shared['affected']) == {'A','B','S'}
    assert 'host/B' in shared['retain'] and 'classification/A' in shared['review']
    assert plan_rerun(linked, step='report')['jobs'] == []


def test_cycle_and_changed_plan(linked):
    old = plan_rerun(linked, step='flux', exposure='A')
    linked['files']['raw'] = 'changed'
    assert old['digest'] != plan_rerun(linked, step='flux', exposure='A')['digest']
    linked['dependencies']['extraction/A'] = ['flux/A']
    with pytest.raises(ValueError):
        plan_rerun(linked, step='flux', exposure='A')
