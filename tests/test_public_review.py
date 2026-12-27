"""Anonymous retrieval, scientific checks and immutable reviewed coadds."""

import io
import json
from pathlib import Path
from unittest.mock import MagicMock
from zipfile import ZipFile

from astropy.io import fits
import numpy as np
import pytest

from efospec import coadd, public_photometry as public
from efospec.download import download_night, TemporaryFailure, DownloadError
from efospec.inventory import sha256
from efospec.lightcurves import normalize
from efospec.spectral_review import synthetic_ab, diagnostics
from efospec.tns_public import selected_rows
from test_download import ID, raw, response, row


def test_parallel_retry_and_resume(tmp_path, monkeypatch):
    from threading import Barrier, Lock

    gate = Barrier(2, timeout=5)
    lock = Lock()
    ids = [ID, ID[:-1] + '8']
    client = MagicMock(auth_mode='anonymous')
    client.query.return_value = [row(i) for i in ids]
    calls = []

    def get(url, stream):
        key = url.split('/')[-1]
        with lock:
            calls.append(key)
            first = calls.count(key) == 1
        if first:
            gate.wait()
            if key == ID:
                raise TemporaryFailure('unavailable')
        return response(raw(key))

    client.get.side_effect = get
    result = download_night('2026-10-29', output_root=tmp_path, client=client, workers=2)
    assert result['downloaded'] == 2 and result['transferred_bytes'] == 2 * len(raw())
    assert len(calls) == 3
    saved = json.loads(Path(result['manifest']).read_text())
    assert [r['attempts'] for r in saved['files']] == [2, 1]
    result = download_night('2026-10-29', output_root=tmp_path, client=client, workers=2)
    assert result['reused'] == 2 and len(calls) == 3


def test_no_retry_permanent(tmp_path):
    client = MagicMock(auth_mode='anonymous')
    client.query.return_value = [row()]
    client.get.side_effect = DownloadError('denied')
    assert download_night('2026-10-29', output_root=tmp_path, client=client)['failed'] == 1
    assert client.get.call_count == 1


def test_public_mixed_photometry(tmp_path, monkeypatch):
    oid = 'ZTF26acjkpys'
    tns = dict(
        objname='2026alet',
        photometry=[
            dict(flux_unit={'name': 'ABMag'}, filters={'name': 'g'}, jd=2461374.5, flux=19.1, fluxerr=0.05)
        ],
    )
    (tmp_path / '2026alet.json').write_text(json.dumps(tns))
    fp = dict(
        jd=2461374.1, fid=1, forcediffimflux=-10.0, forcediffimfluxunc=1.0, magzpsci=25.0, procstatus='0'
    )
    (tmp_path / (oid + '.json')).write_text(
        json.dumps(
            dict(
                objectId=oid,
                candidate=dict(programid=1, ra=0.00001, dec=0),
                fp_hists=[dict(fp, programid=i, pid=i) for i in (1, 2)],
            )
        )
    )

    def service(session, survey, service, **params):
        assert not session.trust_env and not session.auth and 'Authorization' not in session.headers
        if service == 'resolver':
            return [{'d:fullname': 'SN 2026alet', 'd:ra': 0, 'd:declination': 0, 'd:internalname': oid}]
        if service == 'conesearch':
            if survey == 'ztf':
                return [{'i:objectId': oid, 'i:ra': 0.00001, 'i:dec': 0}]
            return [{'r:diaObjectId': 123, 'r:ra': 0.00001, 'r:dec': 0}]
        if service == 'objects':
            return [
                {
                    'i:objectId': oid,
                    'i:programid': 1,
                    'i:ra': 0.00001,
                    'i:dec': 0,
                    'i:fid': 2,
                    'i:jd': 2461374.3,
                    'i:magpsf': 19.0,
                    'i:sigmapsf': 0.1,
                    'i:isdiffpos': 't',
                }
            ]
        return [
            {
                'r:diaObjectId': 123,
                'r:midpointMjdTai': 61374.0,
                'r:psfFlux': -100.0,
                'r:psfFluxErr': 50.0,
                'r:band': 'r',
            }
        ]

    monkeypatch.setattr(public, 'query', service)
    raw_data = public.retrieve('AT2026alet', 359.99999, 0, 2, tmp_path)
    assert raw_data['surveys']['ztf']['median_icrs'][0] == pytest.approx(0.00001)
    data = normalize(raw_data, 'SN2026alet')
    assert len(data['points']) == 4 and len(data['tns']) == 1
    assert sum(p['kind'] == 'forced' for p in data['points']) == 2
    assert all(p['flux_ujy'] < 0 for p in data['points'] if p['kind'] == 'forced')
    assert not public.retrieve('SN2026alet', 3, 0, 2, tmp_path)['surveys']


@pytest.mark.parametrize('case', ['unavailable', 'ambiguous', 'no_match', 'conflicting_TNS_alias'])
def test_withhold_ambiguous_or_unavailable(monkeypatch, tmp_path, case):
    def service(session, survey, service, **params):
        if service == 'resolver':
            return [
                {'d:fullname': 'AT 2026abc', 'd:ra': 0, 'd:declination': 0, 'd:internalname': 'ZTFother'}
            ]
        if case == 'unavailable':
            raise ValueError('private body')
        if survey == 'lsst':
            return []
        return [
            {'i:objectId': 'ZTF26' + chr(97 + i), 'i:ra': 0, 'i:dec': 0}
            for i in range({'ambiguous': 2, 'no_match': 0, 'conflicting_TNS_alias': 1}[case])
        ]

    monkeypatch.setattr(public, 'query', service)
    result = public.retrieve('AT2026abc', 0, 0, 2, tmp_path)
    assert result['surveys']['ztf']['status'] == case
    assert not normalize(result, 'AT2026abc')['points'] and 'private body' not in json.dumps(result)


def test_tns_catalogue():
    f = io.BytesIO()
    with ZipFile(f, 'w') as archive:
        archive.writestr(
            'tns.csv',
            '2026-12-27\nname_prefix,name,discoverydate,discoverymag,filter\nAT,2026abc,2026-12-23,19.1,r\nSN,2026def,2026-12-22,18.3,g\n',
        )
    entry = selected_rows(f, {'2026abc'})
    assert list(entry) == ['2026abc'] and entry['2026abc']['magnitude'] == 19.1


@pytest.mark.parametrize('band', ['g', 'r'])
def test_synthetic_ab_and_mask(band):
    w = np.arange(3400.0, 9000.0, 2.0)
    f = 3.63078055e-20 * 2.99792458e18 / w**2
    good = np.ones(w.shape, bool)
    assert synthetic_ab(w, f, good, band) == pytest.approx(0, abs=1e-5)
    good[1100] = False
    assert synthetic_ab(w, f, good, band) is None
    assert synthetic_ab(w[:10], f[:10], good[:10], band) is None


def test_coadd_preview_masks_provenance_and_rejections(tmp_path, monkeypatch):
    from efospec.night_layout import NightLayout
    from efospec.epoch_report import EpochPage
    import hashlib

    night = '2026-12-07'
    root = tmp_path / 'runs' / night
    root.mkdir(parents=True)
    layout = NightLayout(root, 'flat', None)
    target = 'AT2026test'
    exposures = ['first.fits', 'second.fits']
    record = dict(artifacts={}, raw={}, dependencies={}, targets={}, generation='generation01')
    for i, raw_name in enumerate(exposures):
        primary = fits.PrimaryHDU(np.ones((4, 1, 1200)))
        primary.data[0] *= 1 + 2 * i
        primary.header.update(
            OBJECT=target,
            ARCFILE=raw_name,
            GRISM='Gr13',
            FILTER='Free',
            SLIT='slit1.0',
            EXTRPRI='OPTIMAL',
            FLUXCAL='NATIVE',
            SPECSYS='TOPOCENT',
            WAVEMED='air',
            CUNIT1='Angstrom',
            BUNIT='erg / (s cm2 Angstrom)',
            CTYPE1='LINEAR',
            CRPIX1=1.0,
            CDELT1=5.0,
            TELLURIC='NONE',
            CRVAL1=3400.0 + i,
            MJD=61382.0,
            FILETYPE=22208,
        )
        primary.header['MJD-OBS'] = 61382.0
        flags = np.zeros((4, 1200), dtype='u1')
        flags[0, i] = 4
        file = raw_name + '_f.fits'
        fits.HDUList(
            [
                primary,
                fits.ImageHDU(np.ones_like(flags), name='VALID'),
                fits.ImageHDU(flags, name='CALIBRATION_FLAGS'),
            ]
        ).writeto(root / file)
        record['artifacts']['flux/' + raw_name] = {'files': {file: sha256(root / file)}}
        record['artifacts']['extraction/' + raw_name] = {'setup': dict(binx=2, biny=2, readout='fast')}
        record['raw'][raw_name] = {'sha256': hashlib.sha256(raw_name.encode()).hexdigest()}
        record['targets'][raw_name] = target
        record['dependencies']['classification/' + raw_name] = []
    monkeypatch.setattr(coadd, 'resolve_night', lambda *a: layout)
    monkeypatch.setattr(coadd, 'selected_night', lambda *a: record)
    plan = coadd.coadd(tmp_path, night, target, exposures, [0, -1])
    assert not (root / 'coadds').exists() and plan['shared_bins'] == 1198
    with pytest.raises(ValueError, match='Preview changed'):
        coadd.coadd(tmp_path, night, target, exposures, [0, 0], plan['digest'])
    for _ in range(2):
        result = coadd.coadd(tmp_path, night, target, exposures, [0, -1], plan['digest'])
    assert len(list((root / 'coadds').iterdir())) == 2
    with fits.open(Path(result['directory']) / 'coadd.fits', checksum=True) as hdus:
        assert hdus[0].header['QUALITY'] == 'Provisional'
        assert np.allclose(hdus[0].data[2:], 2) and np.isnan(hdus[0].data[:2]).all()
        assert np.allclose(hdus['SIGMA'].data[2:], np.sqrt(0.5))
        assert not hdus['VALID'].data[:2].any() and np.allclose(hdus['WEIGHTS'].data[:, 2:], 0.5)
    review = diagnostics(EpochPage(root), target, root / file)
    assert 'H2O' in review and 'Synthetic ZTF' in review
    for args in [
        (target, exposures, [np.nan, 0]),
        ('SNother', exposures, None),
        (target, [exposures[0]] * 2, None),
    ]:
        with pytest.raises(ValueError):
            coadd.coadd(tmp_path, night, *args)
    detector = record['artifacts']['extraction/' + raw_name]['setup']
    detector['binx'] = 1
    with pytest.raises(ValueError, match='detector'):
        coadd.coadd(tmp_path, night, target, exposures)
    detector['binx'] = 2
    record['artifacts']['flux/' + raw_name]['files'][file] = 'changed'
    with pytest.raises(ValueError, match='Changed'):
        coadd.coadd(tmp_path, night, target, exposures)


def test_coadd_rejects_disjoint_coverage():
    wave = np.arange(100.0, 180.0)
    mask = np.ones(wave.shape, bool)
    with pytest.raises(ValueError, match='common'):
        coadd.combine([(wave, wave, wave, mask), (wave + 200, wave, wave, mask)])
    with pytest.raises(ValueError, match='shared'):
        coadd.combine([(wave, wave, wave, mask), (wave, wave, wave, ~mask)])


def test_saved_babamul_no_credentials_or_double_counting(tmp_path, monkeypatch):
    identifier = '12345'
    name = '2026abc'
    point = dict(ra=1.0, dec=2.0, jd=2461374.5, band='r', psfFlux=3000.0, psfFluxErr=500.0)
    obj = dict(
        objectId=identifier,
        candidate=point,
        cross_matches={'TNS': [{'name': name}]},
        fp_hists=[dict(point, psfFlux=-2000.0)],
        private_field='do-not-embed',
        tns_photometry=dict(
            name=name, photometry=[dict(jd=2461374.0, filter='g-P1', unit='ABMag', mag=18.0)]
        ),
    )
    record = dict(
        status='retrieved', object_id=identifier, matches_arcsec={identifier: 0.0}, response={'data': obj}
    )
    path = tmp_path / '2026abc.babamul.json'
    path.write_text(json.dumps({'surveys': {'lsst': record}}))

    def fail(*a, **k):
        raise ValueError('server text')

    monkeypatch.setattr(public, 'query', fail)
    raw_data = public.retrieve('AT2026abc', 1, 2, 2, tmp_path)
    assert 'do-not-embed' not in json.dumps(raw_data)
    data = normalize(raw_data, 'AT2026abc')
    assert [r['flux_ujy'] for r in data['points']] == [3.0, -2.0]
    assert data['tns'][0]['magnitude'] == 18.0
    assert not public.retrieve('SN2026abc', 4, 1, 2, tmp_path)['surveys']
    raw_data['surveys']['lsst']['response']['prv_candidates'] *= 2
    public.merge_export(raw_data, path, name, (1, 2), 2)
    assert len(raw_data['surveys']['lsst']['response']['prv_candidates']) == 1


def test_guest_download_uses_guest_marker_only(tmp_path, monkeypatch):
    from efospec.tns_public import catalogue

    (tmp_path / 'runs').mkdir()
    f = io.BytesIO()
    with ZipFile(f, 'w') as archive:
        archive.writestr(
            'tns.csv',
            '2026-12-27\nname_prefix,name,discoverydate,discoverymag,filter\nAT,2026abc,2026-12-23,19.1,r\n',
        )
    session = MagicMock()
    session.__enter__.return_value = session
    session.get.return_value = response(f.getvalue())
    monkeypatch.setattr('requests.Session', lambda: session)
    monkeypatch.setenv('EFOSPEC_TNS_GUEST_NAME', 'Guest Observer')
    assert catalogue(tmp_path, '2026-12-07', {'2026abc'})['2026abc']['magnitude'] == 19.1
    assert session.trust_env is False
    assert list(session.get.call_args.kwargs['headers']) == ['User-Agent']
    assert json.loads(session.get.call_args.kwargs['headers']['User-Agent'][10:])['type'] == 'guest'


def test_transport_does_not_follow_redirects_or_echo_errors():
    session = MagicMock()
    session.get.return_value = response(b'private message', 302)
    with pytest.raises(ValueError, match='unavailable'):
        public.query(session, 'ztf', 'resolver', name='SN 2026abc')
    assert session.get.call_args.kwargs['allow_redirects'] is False


def test_truncated_candidates_are_withheld(monkeypatch, tmp_path):
    monkeypatch.setattr(public, 'query', lambda *a, **k: [{}] * 500)
    result = public.survey_record(None, 'ztf', '2026abc', (1.0, 2.0), 2, set(), tmp_path)
    assert result['status'] == 'truncated_search'
