"""Spatial coincidences remain evidence, never automatic host/SN identities."""
from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from astropy import units as u
from pypeit.core.wave import airtovac

from efospec.host_origin import analyze_origin, save_origin_check, spectral_signature
from efospec.inventory import sha256


def scene(offset=0., common=False):
    wave=np.broadcast_to(np.arange(4200.,7100.,3.)[:,None],(967,81)).copy()
    x=np.arange(81); trace=np.full(len(wave),40.)
    continuum=20+60*np.exp(-.5*((x-40)/2.5)**2)
    data=np.broadcast_to(continuum,wave.shape).copy()
    groups=[]
    for name,center in [('Hgamma',4340.47),('Hbeta',4861.33),('Halpha_NII',6562.80)]:
        spatial=np.ones(81) if common else np.exp(-.5*((x-40-offset)/2.5)**2)
        data+=100*np.exp(-.5*((wave-center)/7.)**2)*spatial
        groups.append(dict(group=name,detected=True,width_bound=False,fwhm_angstrom=16.5,
                           observed_vacuum_angstrom=airtovac(np.array([center])*u.AA).value.tolist(),component_snr=[50.],chi2_reduced=1.))
    record=dict(object='SNtest',spectral=dict(status='candidate',z=0.,wavelength_validated=True,
                solutions=[dict(groups=groups,consistent_groups=[g['group'] for g in groups])]))
    arrays=dict(data=data,waveair=wave,sky=np.zeros_like(data),ivar=np.ones_like(data),
                mask=np.zeros_like(data,int),trace=trace)
    return record,arrays


@pytest.mark.parametrize('offset,status',[(0.,'trace_coincident'),(9.,'offset_emission')])
def test_spatial_recovery_and_sensitivity_without_physical_promotion(offset,status):
    record,arrays=scene(offset);original=deepcopy(arrays);spectral=deepcopy(record['spectral'])
    result,packets=analyze_origin(record,arrays)
    assert result['status']==status and result['physical_origin']=='unconfirmed'
    assert result['accepted_redshift'] is None and len(packets)==24
    assert all(g['status']=='stable' and g['peak_offset_pixels']==offset for g in result['lines'])
    assert record['spectral']==spectral
    for k in arrays:np.testing.assert_array_equal(arrays[k],original[k])


def test_spatially_uniform_line_is_not_localized_host_emission():
    record,arrays=scene(common=True)
    result,_=analyze_origin(record,arrays)
    assert result['status']=='insufficient_evidence'
    assert not any(t['supported'] for g in result['lines'] for t in g['trials'])


def test_masked_line_and_missing_side_are_not_zero_flux_or_no_host():
    record,arrays=scene()
    arrays['mask'][abs(arrays['waveair']-4861.33)<5]=1
    arrays['mask'][arrays['waveair']<4340]=1
    result,packets=analyze_origin(record,arrays)
    assert result['status']=='insufficient_evidence'
    assert result['lines'][0]['status']==result['lines'][1]['status']=='unavailable'
    assert any(np.isnan(p['profile']).any() for p in packets.values())


def test_sky_dependent_peak_cannot_be_called_coincident():
    record,arrays=scene();_,other=scene(9.)
    arrays['sky']=arrays['data']-other['data']
    result,_=analyze_origin(record,arrays)
    assert result['status']=='sensitive_geometry'


def test_mixed_groups_and_one_group_are_explicit():
    record,arrays=scene();_,other=scene(9.)
    band=abs(arrays['waveair']-6562.8)<100
    arrays['data'][band]=other['data'][band]
    result,_=analyze_origin(record,arrays)
    assert result['status']=='mixed_spatial_structure'
    record['spectral']['solutions'][0]['consistent_groups']=['Hbeta']
    assert analyze_origin(record,arrays)[0]['status']=='insufficient_evidence'


def test_conditional_halpha_complex_is_one_group_not_host_confirmation():
    record,arrays=scene();solution=record['spectral']['solutions'][0]
    group=solution['groups'][-1]
    group.pop('detected');group.pop('component_snr')
    group.update(passed=True,at_bound=False,halpha_snr=50.,nii6584_snr=6.)
    group['observed_vacuum_angstrom']=airtovac(np.array([6548.04,6562.80,6583.41])*u.AA).value.tolist()
    solution.update(groups=[group],consistent_groups=['Halpha_NII'])
    result,packets=analyze_origin(record,arrays)
    assert result['status']=='insufficient_evidence' and len(result['lines'])==1
    assert len(packets)==8 and result['physical_origin']=='unconfirmed'


@pytest.mark.parametrize('status',['unsupported_setup','no_lines','ambiguous','spatially_inconsistent'])
def test_missing_or_ambiguous_line_system_does_not_invent_windows(status):
    record,_=scene();record['spectral']['status']=status
    result,packets=analyze_origin(record,{})
    assert result['status']=='not_measured' and not packets


@pytest.fixture
def saved(tmp_path,monkeypatch):
    record,arrays=scene()
    root=tmp_path/'runs/2026-12-08/efospec';directory=root/'nightly/rev/QC/lines/exposure'
    directory.mkdir(parents=True)
    for k in ('raw','product','images'):
        p=directory/k
        if k=='images':
            with p.open('wb') as f:np.savez(f,**arrays)
        else:p.write_bytes(k.encode())
        record[k]=str(p);record[k+'_sha256']=sha256(p)
    def plot(name,result,packets,directory):
        p=directory/'plot.pdf';p.write_bytes(b'figure');return {str(p):sha256(p)}
    monkeypatch.setattr('efospec.host_origin_plots.plot_origin',plot)
    record['host_origin']=save_origin_check(record,arrays,directory)
    parent=directory/'redshift.json';parent.write_text(json.dumps(record))
    record['record_path']=str(parent)
    page=SimpleNamespace(root=root,night='2026-12-08',read=lambda p:json.loads(p.read_text()),
        download=lambda p,label:label,figure=lambda *a,**k:'<figure/>')
    return page,record,arrays,directory


def test_report_reuses_only_hash_bound_evidence_and_never_computes(saved,monkeypatch):
    from efospec.host_origin_report import origin_section,load_origin
    page,record,_,_=saved
    monkeypatch.setattr('efospec.host_origin.analyze_origin',lambda *a:pytest.fail('report recomputed science'))
    html=origin_section(page,record)
    assert 'Physical origin remains unconfirmed' in html and 'trace_coincident' not in html
    review=load_origin(page,record)
    p=Path(next(iter(review['artifacts'])));p.write_bytes(b'changed')
    with pytest.raises(ValueError,match='artifact changed'):load_origin(page,record)


def test_refined_redshift_withholds_old_windows(saved):
    from efospec.host_origin_report import load_origin
    page,record,_,_=saved;record['spectral']['z']=.3
    assert load_origin(page,record) is None


def test_bad_scientific_contract_or_input_is_rejected(saved):
    from efospec.host_origin_report import load_origin
    page,record,_,_=saved;p=Path(record['host_origin']['path']);review=json.loads(p.read_text())
    review['physical_origin']='host';p.write_text(json.dumps(review));record['host_origin']['sha256']=sha256(p)
    with pytest.raises(ValueError,match='contract'):load_origin(page,record)
    review['physical_origin']='unconfirmed';p.write_text(json.dumps(review));record['host_origin']['sha256']=sha256(p)
    Path(record['product']).write_bytes(b'changed')
    with pytest.raises(ValueError,match='input changed'):load_origin(page,record)


def test_failed_attempt_supersedes_success_and_stale_parent_is_ignored(saved,monkeypatch):
    from efospec.host_origin_run import check_record
    from efospec.host_origin_report import load_origin
    page,record,_,directory=saved
    (page.root/'nightly/current.json').write_text(json.dumps(dict(night=page.night,revision='rev')))
    monkeypatch.setattr('efospec.host_origin.analyze_origin',lambda *a:(_ for _ in ()).throw(ValueError('bad geometry')))
    entry=check_record(page.root,page.night,record['record_path'],update_report=True)
    assert entry['status']=='failed' and load_origin(page,record)['status']=='failed'
    Path(record['record_path']).write_text('new parent')
    assert load_origin(page,record)['status']=='trace_coincident'
    # The automatic record is only a fallback for its own hash-bound inputs.
    del record['host_origin']
    assert load_origin(page,record) is None


def test_invalid_geometry_failure_is_saved_without_changing_inputs(saved):
    page,record,arrays,directory=saved
    arrays=dict(arrays,trace=np.zeros(2))
    entry=save_origin_check(record,arrays,directory/'new')
    assert entry['status']=='failed'
    assert (Path(entry['path']).parent/'error.log').exists()
    with pytest.raises(FileExistsError):save_origin_check(record,arrays,directory/'new')
    Path(record['images']).write_bytes(b'changed')
    with pytest.raises(ValueError,match='input changed'):save_origin_check(record,arrays,directory/'changed')
