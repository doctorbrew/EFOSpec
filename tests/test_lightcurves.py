import json
from pathlib import Path

import pytest

from efospec.lightcurves import normalize, write_json, panel
from efospec.public_photometry import separation


def payload(rows=None, name='2026alet'):
    detection=dict(jd=2461374.7956134, fid=2, pid=123, candid=456,
                   magpsf=18.48246, sigmapsf=.07, isdiffpos=True)
    obj=dict(objectId='ZTF26acjkpys',candidate=detection,prv_candidates=[detection],
             fp_hists=rows or [],prv_nondetections=[],cross_matches={'TNS':[{'name':name}]})
    return {'surveys':{'ztf':dict(status='retrieved',object_id='ZTF26acjkpys',
        matches_arcsec={'ZTF26acjkpys':.1},response={'data':obj})}}


def test_signed_forced_and_duplicate_current_detection():
    data=normalize(payload([dict(jd=2461352.8,fid=2,pid=789,forcediffimflux=-123,
        forcediffimfluxunc=31,magzpsci=26.34,procstatus='0')]),'AT2026alet')
    assert len(data['points'])==2
    forced,det=data['points']
    assert forced['flux_ujy']<0 and forced['error_ujy']>0
    assert det['mjd_utc']==2461374.7956134-2400000.5
    assert det['flux_ujy']>0


def test_wrong_tns_identity_withholds_photometry():
    result=normalize(payload(name='2026other'),'AT2026alet')
    assert not result['points']
    assert not result['associations'][0]['tns_confirmed']


def test_failure_is_not_no_coverage():
    data=normalize({'surveys':{'lsst':{'status':'unavailable'}}},'AT2026alet')
    assert 'not a coverage statement' in data['warnings'][0]


def test_no_invented_band_error_or_sign():
    raw=payload();obj=raw['surveys']['ztf']['response']['data']
    obj['candidate'].pop('isdiffpos')
    obj['fp_hists']=[dict(jd=2461352.8,forcediffimflux=5,forcediffimfluxunc=1,magzpsci=25)]
    assert not normalize(raw,'AT2026alet')['points']


def test_tns_limits_and_unknown_conventions_remain_separate():
    raw=payload();obj=raw['surveys']['ztf']['response']['data']
    obj['tns_photometry']={'name':'2026alet','photometry':[
        dict(jd=2461374,unit='ABMag',filter='L-GOTO',mag=None,mag_err=None,lim_mag=20.2),
        dict(jd=2461375,unit='ABMag',filter='g-P1',mag=18.14,mag_err=.05,lim_mag=21)]}
    data=normalize(raw,'SN2026alet')
    assert data['tns'][0]['limit']==20.2
    assert data['tns'][1]['limit'] is None
    assert len(data['points'])==1


def test_spherical_match_handles_ra_wrap():
    assert separation(359.9999,0,.0001,0)<1
    assert separation(0,89.999,180,89.999)<8


def test_report_rejects_tampered_manifest(tmp_path):
    from efospec.epoch_report import EpochPage
    root=tmp_path/'2026-12-03'/'efospec';(root/'lightcurves').mkdir(parents=True)
    write_json(root/'lightcurves/current.json',{'night':'2026-12-03','targets':{'AT2026alet':{
        'path':'lightcurves/test.json','sha256':'wrong'}}})
    write_json(root/'lightcurves/test.json',{})
    html=panel(EpochPage(root),'AT2026alet')
    assert 'failed verification' in html
    assert 'href=' not in html


def test_insert_preserves_other_targets_and_is_idempotent():
    from efospec.lightcurves import insert_panel
    original='<article id="retained-1-spectrum-12"><h3>AT2026alet · Gr13</h3><p>original spectrum</p></article><article id="spectrum-2"><h3>SNother</h3><p>keep warning</p></article>'
    updated,n=insert_panel(original,'AT2026alet','<p>light curve</p>')
    assert n==1 and '<p>original spectrum</p>' in updated
    assert updated.endswith('<article id="spectrum-2"><h3>SNother</h3><p>keep warning</p></article>')
    again,n=insert_panel(updated,'AT2026alet','<p>light curve</p>')
    assert again==updated
    import re
    assert re.sub(r'<!--efospec-lightcurve-.*?<!--/efospec-lightcurve-.*?-->','',updated)==original


def test_rubin_signed_flux_and_tai_conversion():
    raw=payload();record=raw['surveys'].pop('ztf');raw['surveys']['lsst']=record
    obj=record['response']['data'];obj['candidate']=dict(jd=2461374.5,band='g',psfFlux=-2000,psfFluxErr=500)
    obj['prv_candidates']=[]
    row=normalize(raw,'AT2026alet')['points'][0]
    assert row['flux_ujy']==-2 and row['error_ujy']==.5
    assert abs(row['mjd_utc']-(61374-37/86400))<1e-8
    assert row['time_scale_original']=='tai'


def test_attach_replaces_panel_from_normal_renderer():
    from efospec.lightcurves import insert_panel
    html='<article id="spectrum-0"><h3>AT2026alet</h3><details class="lightcurve"><summary>old</summary></details></article>'
    result,n=insert_panel(html,'AT2026alet','<details class="lightcurve"><summary>new</summary></details>')
    assert result.count('class="lightcurve"')==1 and '<summary>old' not in result


@pytest.mark.parametrize('status,expected', [('available', 0), ('unavailable', 1)])
@pytest.mark.parametrize('binned', [False, True])
def test_pipeline_command_fetches_lightcurves_and_preserves_status(tmp_path, monkeypatch, status, expected, binned):
    from efospec import lightcurves
    from efospec.__main__ import main
    saved = tmp_path/'lightcurve.json'
    saved.write_text(json.dumps({'status': status}))
    calls = []
    def fetch(*args, **kwargs):
        calls.append((args, kwargs))
        return saved
    monkeypatch.setattr(lightcurves, 'fetch', fetch)
    code = main(['lightcurves', '2026-12-03', '--target', 'AT2026alet',
                 '--ra', '12.5', '--dec', '-31.2', '--coordinate-source', 'TNS',
                 '--project-root', str(tmp_path),
                 '--radius', '1.5'] + (['--atlas-bin-nightly'] if binned else []))
    assert code == expected
    assert calls == [(('2026-12-03', 'AT2026alet', 12.5, -31.2, 'TNS'),
                      {'project_root': str(tmp_path), 'radius': 1.5, 'atlas_bin_nightly': binned})]
