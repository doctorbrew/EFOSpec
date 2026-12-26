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


@pytest.mark.parametrize('outcome', ['errors', 'review_counts'])
def test_failed_science_rerun_uses_only_current_matching_standard(tmp_path, monkeypatch, outcome):
    import json
    from efospec.inventory import sha256
    from efospec.rerun_steps import selection
    setup = dict(grism='Gr11', filter='Free', slit='slit1.0', binx=2, biny=2, readout='fastL')
    paths = {name: tmp_path/name for name in ('science', 'standard', 'response', 'extinction', 'counts')}
    for name, path in paths.items():
        path.write_text(name)
    def frame(name, mjd):
        return dict(path=str(paths[name]), sha256=sha256(paths[name]), night='20261207',
                    role=name, setup=setup, metadata={'MJD-OBS':mjd})
    target, standard = frame('science', 61382.1), frame('standard', 61382.2)
    monkeypatch.setattr('efospec.inventory.inspect_file', lambda path: target)
    response = dict(path=str(paths['response']), sha256=sha256(paths['response']),
                    standard_raw=standard['path'], standard_sha256=standard['sha256'],
                    extinction=dict(path=str(paths['extinction']), sha256=sha256(paths['extinction'])))
    saved = dict(frame=standard, fit=dict(status='response_built_unvalidated', response=response),
                 calibration=dict(raw_inputs={}), counts=dict(product_sha256={str(paths['counts']):sha256(paths['counts'])}))
    manifest = tmp_path/'run.json'
    manifest.write_text(json.dumps(dict(results=[], standards=[saved])))
    entry = dict(source=str(tmp_path), run_sha256=sha256(manifest), setup=setup)
    current = dict(raw={'s':standard, 't':target}, dependencies={'response/s':['extraction/s']},
                   artifacts={'extraction/s':dict(entry), 'extraction/t':entry},
                   outcomes={'extraction/s':dict(status='results'), 'extraction/t':dict(status=outcome)})
    plan = dict(affected=['t'], jobs=['extraction/t'], step='extraction')
    assert selection(plan, current)['responses'] == {target['path']:saved}
    current['outcomes']['extraction/s']['status'] = 'failed'
    assert not selection(plan, current)['responses']
    current['outcomes']['extraction/s']['status'] = 'results'
    current['artifacts']['extraction/s']['setup'] = dict(setup, slit='slit1.5')
    assert not selection(plan, current)['responses']
    current['artifacts']['extraction/s']['setup'] = setup
    if outcome == 'review_counts':
        other_raw = tmp_path/'other'
        other_raw.write_text('other standard')
        other = dict(standard, path=str(other_raw), sha256=sha256(other_raw), metadata={'MJD-OBS':61382.0})
        alternate = dict(response, standard_raw=other['path'], standard_sha256=other['sha256'])
        second = dict(saved, frame=other, fit=dict(saved['fit'], response=alternate))

        def bind(selected):
            manifest.write_text(json.dumps(dict(results=[], standards=[saved, second],
                review_counts=[dict(raw=target['path'], selected_response=selected)])))
            for source in current['artifacts'].values():
                source['run_sha256'] = sha256(manifest)

        # A first association cannot break a tie, but a recorded match can.
        current['dependencies']['response/other'] = ['extraction/other']
        current['raw']['other'] = other
        current['artifacts']['extraction/other'] = entry
        current['outcomes']['extraction/other'] = dict(status='results')
        bind(None)
        with pytest.raises(ValueError, match='tied'):
            selection(plan, current)
        bind(dict(response, sha256='wrong'))
        with pytest.raises(ValueError, match='Selected response changed'):
            selection(plan, current)
        setup.update(grism='Gr16', filter='OG530')
        bind(response)
        with pytest.raises(ValueError, match='no successful same-night'):
            selection(plan, current)
        setup.update(grism='Gr11', filter='Free')
        bind(response)
        assert selection(plan, current)['responses'] == {target['path']:saved}
    paths['counts'].write_text('changed')
    with pytest.raises(ValueError, match='dependency changed'):
        selection(plan, current)
