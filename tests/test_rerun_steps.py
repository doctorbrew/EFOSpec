import pytest
from efospec.rerun_steps import merge_attempt, execute_plan
from efospec.rerun_plan import plan_rerun


@pytest.fixture
def previous():
    return dict(generation='g1', files={}, outcomes={}, artifacts={'flux/B':{'files':{}}},
                deliverable=['flux/A','flux/B'], dependencies={
                    'extraction/A':[], 'flux/A':['extraction/A'], 'host/A':['flux/A'],
                    'flux/B':[]})


def test_new_failure_blocks_delivery(previous):
    view = merge_attempt(previous, dict(job='extraction/A', status='failed'))
    assert view['outcomes']['extraction/A']['status'] == 'failed'
    assert 'flux/A' not in view['deliverable']
    assert view['artifacts']['flux/B'] == previous['artifacts']['flux/B']
    assert view['outcomes']['host/A']['status'] == 'blocked'
    assert 'flux/A' in previous['deliverable']


def test_host_failure_preserves_spectrum(previous):
    view = merge_attempt(previous, dict(job='host/A', status='failed'))
    assert view['deliverable'] == previous['deliverable']


def test_recheck_before_work(previous, tmp_path):
    plan = plan_rerun(previous, step='extraction', exposure='A')
    previous['generation'] = 'g2'
    with pytest.raises(ValueError, match='changed'):
        execute_plan(plan, previous, tmp_path)


def test_reextracted_standard_must_replace_its_original_response():
    from efospec.rerun_steps import response_for_replay
    original = dict(frame=dict(path='s'),fit='old')
    replacement = dict(frame=dict(path='s'),fit='new')
    scope = dict(raws=['a','s'],responses={'a':original})
    assert response_for_replay('a',scope,[replacement]) is replacement
    with pytest.raises(ValueError,match='standard'):
        response_for_replay('a',scope,[])
    scope['raws']=['a']
    assert response_for_replay('a',scope,[]) is original
