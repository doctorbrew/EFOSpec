"""Coverage experiments must fail closed without modifying accepted reductions."""
from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from efospec import coverage_review
from efospec.inventory import sha256
from test_daily_reduction import frame


@pytest.fixture
def saved_review(tmp_path, monkeypatch):
    root = tmp_path/'runs/2026-10-29/efospec'
    source = root/'nightly/r1/reduction'
    source.mkdir(parents=True)
    frames = {}
    for name, role in [('Target','science'),('Standard','standard_candidate')]:
        path = tmp_path/(name+'.fits');path.write_bytes(name.encode())
        f = frame();f.update(path=str(path),role=role,sha256=sha256(path))
        f['metadata']['OBJECT'] = name
        frames[str(path)] = f
    science, standard = frames.values()
    product = source/'accepted.fits';product.write_bytes(b'accepted spectrum')
    counts = dict(raw=science['path'],calibration_directory=str(source/'calibration'),
                  product_sha256={str(product):sha256(product)})
    result = dict(raw=science['path'],raw_sha256=science['sha256'],object='Target',role='science',
                  product=str(product),sensitivity={'standard_raw':standard['path']})
    manifest = dict(night='2026-10-29',results=[result],counts=[counts],
                    standards=[dict(frame=deepcopy(standard),counts=dict(counts,raw=standard['path']))])
    path = source/'run.json';path.write_text(json.dumps(manifest))
    (root/'index.html').write_text('accepted nightly report')
    (root/'nightly/current.json').write_text('{"revision":"r1"}')
    monkeypatch.setattr(coverage_review,'__file__',str(tmp_path/'src/efospec/coverage_review.py'))
    monkeypatch.setattr(coverage_review,'inspect_file',lambda p: deepcopy(frames[str(p)]))
    from efospec import native_calibrations, native_reduction
    monkeypatch.setattr(native_calibrations,'load_calibrations',lambda p:
        {'directory':Path(p),'record':{'associations':{},'raw_inputs':{f['path']:f['sha256'] for f in frames.values()}}})
    monkeypatch.setattr(native_calibrations,'validate_associations',lambda *a: None)
    calls=[]
    def fail(frame,*args,**kwargs):
        calls.append(frame['path'])
        raise ValueError('fixture extraction failure')
    monkeypatch.setattr(native_reduction,'prepare',fail)
    return SimpleNamespace(root=root,source=source,output=root/'coverage/trial',manifest=manifest,
                           path=path,frames=frames,product=product,calls=calls)


def run_review(e, **kwargs):
    return coverage_review.review_coverage(e.source,e.output,night='2026-10-29',target='Target',render=False,**kwargs)


def test_failed_extractions_leave_original_products_and_selection_unchanged(saved_review):
    e = saved_review
    protected = {p:p.read_bytes() for p in (e.path,e.product,e.root/'index.html',e.root/'nightly/current.json')}
    result = run_review(e)
    assert result['status']=='partial' and not result['review_products']
    assert len(result['errors'])==2 and len(e.calls)==2
    assert result['preserved_inputs_unchanged'] and result['accepted_science_delivery'] is False
    assert json.loads((e.output/'run.json').read_text())['status']=='partial'
    assert len(list((e.output/'extractions').glob('*/error.log')))==2
    for path,before in protected.items():assert path.read_bytes()==before


@pytest.mark.parametrize('fault,match', [
    ('duplicate_target','exactly one'),('unsupported_setup','supports optical'),
    ('wrong_raw_hash','raw identity changed'),('missing_review','does not exist'),
    ('missing_counts','association is ambiguous'),('changed_product','extraction product changed'),
    ('changed_standard','standard raw identity'),('existing_output','fresh revision'),
    ('outside_output','new directory within'),('nested_output','separate from its original')])
def test_invalid_review_inputs_do_not_start_extraction(saved_review, fault, match):
    e=saved_review;kwargs={}
    science,standard=e.frames.values()
    if fault=='duplicate_target':e.manifest['results']*=2
    elif fault=='unsupported_setup':
        science['setup']['grism']='Gr16'
        e.manifest['standards'][0]['frame']['setup']['grism']='Gr16'
    elif fault=='wrong_raw_hash':e.manifest['results'][0]['raw_sha256']='wrong'
    elif fault=='missing_review':kwargs['reviewed_sources']=e.root/'missing.json'
    elif fault=='missing_counts':e.manifest['counts']=[]
    elif fault=='changed_product':e.product.write_bytes(b'changed')
    elif fault=='changed_standard':standard['sha256']='wrong'
    elif fault=='existing_output':e.output.mkdir(parents=True)
    elif fault=='outside_output':e.output=e.root.parent/'outside'
    elif fault=='nested_output':e.output=e.source/'nested'
    e.path.write_text(json.dumps(e.manifest))
    before=e.product.read_bytes()
    with pytest.raises((ValueError,FileExistsError),match=match):run_review(e,**kwargs)
    assert not e.calls and e.product.read_bytes()==before


def test_transfer_bins_preserve_masks_and_empty_intervals():
    from efospec.coverage_diagnostics import transfer_bins
    result=transfer_bins(dict(waveair=np.array([4010.,4020.,4210.,4410.]),
        ratio=np.array([1.,100.,2.,3.]),continuum=np.array([True,False,False,True])),width=200.)
    assert [r['samples'] for r in result]==[1,0,1]
    assert [r['median_ratio'] for r in result]==[1.,None,3.]
