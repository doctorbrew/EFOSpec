"""Anonymous Fink requests, plus optional public TNS and ZTF packet exports."""

import hashlib
import json
import math
from pathlib import Path
import re
from statistics import median
import sys

import requests


def separation(ra, dec, other_ra, other_dec):
    a, b = map(math.radians, (dec, other_dec))
    dra = math.radians(other_ra - ra)
    h = math.sin((b - a) / 2) ** 2 + math.cos(a) * math.cos(b) * math.sin(dra / 2) ** 2
    return math.degrees(2 * math.asin(math.sqrt(min(1.0, max(0.0, h))))) * 3600


def query(session, survey, service, **params):
    url = f'https://api.{survey}.fink-portal.org/api/v1/{service}'
    with session.get(url, params=params, timeout=(5, 15), allow_redirects=False) as response:
        if response.status_code != 200:
            raise ValueError('Public service unavailable')
        rows = response.json()
        if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
            raise ValueError('Unexpected public response')
        json.dumps(rows, allow_nan=False)
        return rows


def position(ra, dec):
    ra, dec = float(ra), float(dec)
    if not (0 <= ra < 360 and -90 <= dec <= 90):
        raise ValueError('Invalid position')
    return ra, dec


def resolve(session, name, ra, dec, radius):
    # A classification may have changed the prefix since the OB was written.
    for prefix in ('SN ', 'AT '):
        rows = query(session, 'ztf', 'resolver', resolver='tns', name=prefix + name)
        exact = [r for r in rows if r.get('d:fullname') == prefix + name]
        if exact:
            coords = {position(r['d:ra'], r['d:declination']) for r in exact}
            if len(coords) == 1 and separation(ra, dec, *next(iter(coords))) <= radius:
                return exact, next(iter(coords))
            return exact, None
    return [], None


def read_public(path):
    raw = json.loads(path.read_text())
    json.dumps(raw, allow_nan=False)
    return raw


def tns_rows(path, name):
    """Read only photometry fields from a matching public TNS object export."""
    data = read_public(path)
    body = data.get('data', data)
    obj = body.get('reply', body)
    if obj.get('objname') != name:
        raise ValueError('Wrong TNS object')
    rows = []
    for p in obj['photometry']:
        if (p.get('flux_unit') or {}).get('name') != 'ABMag':
            continue
        band = (p.get('filters') or {}).get('name')
        if not band or not re.fullmatch(r'[A-Za-z0-9.+/-]{1,32}', band):
            continue
        rows.append(
            dict(
                jd=p.get('jd'),
                mag=p.get('flux'),
                mag_err=p.get('fluxerr'),
                lim_mag=p.get('limflux'),
                filter=band,
                unit='ABMag',
                instrument=(p.get('instrument') or {}).get('name'),
            )
        )
    return rows


def public_fp(packet, oid, coords, radius):
    candidate = packet['candidate']
    if (
        packet['objectId'] != oid
        or candidate['programid'] != 1
        or separation(*coords, *position(candidate['ra'], candidate['dec'])) > radius
    ):
        raise ValueError('Unverified public ZTF packet')
    fields = (
        'jd',
        'fid',
        'pid',
        'forcediffimflux',
        'forcediffimfluxunc',
        'magzpsci',
        'procstatus',
        'programid',
    )
    return [
        {k: row.get(k) for k in fields}
        for row in packet['fp_hists']
        if row.get('programid') == 1 and str(row.get('procstatus')) == '0'
    ]


def survey_record(session, survey, name, coords, radius, aliases, folder):
    ztf = survey == 'ztf'
    prefix, key = ('i:', 'objectId') if ztf else ('r:', 'diaObjectId')
    ra, dec = coords
    search = query(session, survey, 'conesearch', ra=ra, dec=dec, radius=radius)
    if len(search) >= 500:
        return dict(status='truncated_search')
    matches = {}
    for row in search:
        offset = separation(ra, dec, *position(row[prefix + 'ra'], row[prefix + 'dec']))
        if offset <= radius:
            matches[str(row[prefix + key])] = offset
    record = dict(matches_arcsec=matches, search_response=search)
    if len(matches) != 1:
        return dict(record, status='ambiguous' if matches else 'no_match')
    oid = next(iter(matches))
    if not re.fullmatch(r'ZTF[0-9]{2}[a-z]+' if ztf else r'[0-9]+', oid):
        raise ValueError('Invalid survey identifier')
    if ztf and aliases and oid not in aliases:
        return dict(record, status='conflicting_TNS_alias')
    record['association'] = dict(
        tns=name, method='TNS alias' if oid in aliases else 'unique positional candidate'
    )
    obj = dict(objectId=oid, prv_candidates=[], fp_hists=[])
    if ztf:
        columns = (
            'i:objectId,i:ra,i:dec,i:pid,i:jd,i:fid,i:magpsf,i:sigmapsf,i:isdiffpos,i:programid,i:candid'
        )
        rows = query(session, survey, 'objects', objectId=oid, columns=columns)
        for row in rows:
            if row['i:objectId'] != oid:
                raise ValueError('Wrong ZTF identity')
            if row['i:programid'] == 1:
                obj['prv_candidates'].append({k[2:]: v for k, v in row.items() if k.startswith('i:')})
        points = obj['prv_candidates']
        if points:
            # Wrap at the meridian before taking coordinate medians.
            center = [
                (ra + median((p['ra'] - ra + 180) % 360 - 180 for p in points)) % 360,
                median(p['dec'] for p in points),
            ]
            if separation(*coords, *center) > radius:
                return dict(record, status='centroid_conflict')
            record['median_icrs'] = center
        packet = folder / (oid + '.json')
        if packet.is_file() and not packet.is_symlink():
            try:
                obj['fp_hists'] = public_fp(read_public(packet), oid, coords, radius)
                record['packet_sha256'] = hashlib.sha256(packet.read_bytes()).hexdigest()
            except (OSError, ValueError, KeyError, TypeError):
                record['packet_status'] = 'rejected'
    else:
        for api, field in [('sources', 'prv_candidates'), ('fp', 'fp_hists')]:
            try:
                rows = query(
                    session,
                    survey,
                    api,
                    diaObjectId=oid,
                    columns='r:diaObjectId,r:midpointMjdTai,r:band,r:psfFlux,r:psfFluxErr,r:visit,r:psfFlux_flag',
                )
                if any(str(r['r:diaObjectId']) != oid for r in rows):
                    raise ValueError('Wrong Rubin identity')
                obj[field] = [
                    dict(
                        jd=float(r['r:midpointMjdTai']) + 2400000.5,
                        band=r['r:band'],
                        pid=r.get('r:visit'),
                        psfFlux=r['r:psfFlux'],
                        psfFluxErr=r['r:psfFluxErr'],
                    )
                    for r in rows
                    if not r.get('r:psfFlux_flag')
                ]
            except (requests.RequestException, KeyError, TypeError, ValueError):
                record[api + '_status'] = 'unavailable'
    return dict(record, status='retrieved', object_id=oid, response=obj)


def saved_babamul(path, name, coords, radius):
    """Project a supplied public Babamul export onto allowed science fields only."""
    saved = read_public(path)
    result = {}
    tns = []
    for survey in ('ztf', 'lsst'):
        record = saved['surveys'].get(survey, {})
        if record.get('status') != 'retrieved':
            continue
        obj = record['response'].get('data', record['response'])
        oid = str(obj['objectId'])
        candidate = obj['candidate']
        offset = separation(*coords, *position(candidate['ra'], candidate['dec']))
        names = {re.sub(r'^(AT|SN)\s*', '', x['name']) for x in obj['cross_matches']['TNS']}
        if (
            names != {name}
            or offset > radius
            or str(record['object_id']) != oid
            or set(record['matches_arcsec']) != {oid}
        ):
            raise ValueError('Ambiguous saved identity')
        data = dict(objectId=oid)
        if survey == 'ztf':
            data['fp_hists'] = public_fp(obj, oid, coords, radius)
        else:
            fields = ('jd', 'band', 'psfFlux', 'psfFluxErr', 'pid', 'candid')
            for field, rows in [
                ('prv_candidates', [candidate] + obj.get('prv_candidates', [])),
                ('fp_hists', obj.get('fp_hists', [])),
            ]:
                data[field] = [
                    {key: r.get(key) for key in fields} for r in rows if not r.get('psfFlux_flag')
                ]
        result[survey] = dict(
            status='retrieved',
            object_id=oid,
            matches_arcsec={oid: offset},
            association=dict(tns=name, method='Saved Babamul TNS match'),
            response=data,
        )
        phot = obj.get('tns_photometry') or {}
        if phot.get('name') == name and not tns:
            fields = ('jd', 'unit', 'mag', 'mag_err', 'lim_mag', 'filter', 'instrument')
            tns = [
                {key: r.get(key) for key in fields}
                for r in phot.get('photometry', [])
                if r.get('unit') == 'ABMag'
                and re.fullmatch(r'[A-Za-z0-9.+/-]{1,32}', r.get('filter') or '')
            ]
    return result, tns


def merge_export(out, path, name, coords, radius):
    if not path.is_file() or path.is_symlink():
        return
    try:
        archived, rows = saved_babamul(path, name, coords, radius)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        out['warnings'].append('Saved Babamul export failed identity or format checks.')
        return
    out['babamul_sha256'] = hashlib.sha256(path.read_bytes()).hexdigest()
    if rows and not out.get('tns', {}).get('photometry'):
        out['tns'] = dict(name=name, photometry=rows, source='Saved Babamul export')
    for survey, record in archived.items():
        live = out['surveys'].get(survey, {})
        if live.get('status') in (None, 'no_match', 'unavailable'):
            out['surveys'][survey] = record
        elif live.get('object_id') != record['object_id']:
            out['warnings'].append(
                f'{survey.upper()}: saved and public candidates conflict. Saved data withheld.'
            )
        elif survey == 'ztf' and not live['response']['fp_hists']:
            live['response']['fp_hists'] = record['response']['fp_hists']
        elif survey == 'lsst':
            # Select one provenance per estimator. Never count two broker copies.
            for field in ('prv_candidates', 'fp_hists'):
                if record['response'][field]:
                    live['response'][field] = record['response'][field]
                    live[field + '_provider'] = 'Saved Babamul'
    out['provider'] += ' · saved Babamul export'


def retrieve(target, ra, dec, radius, folder):
    out = dict(provider='Public Fink / TNS and ZTF exports', surveys={}, warnings=[])
    name = re.sub(r'^(AT|SN)\s*', '', target.strip(), flags=re.I)
    if not re.fullmatch(r'[12]\d{3}[a-z]+', name):
        out['warnings'].append('A TNS name is required for public matching.')
        return out
    tns = folder / (name + '.json')
    if tns.is_file() and not tns.is_symlink():
        try:
            out['tns'] = dict(
                name=name,
                photometry=tns_rows(tns, name),
                sha256=hashlib.sha256(tns.read_bytes()).hexdigest(),
            )
        except (OSError, ValueError, AttributeError, KeyError, TypeError):
            out['warnings'].append('Invalid or mismatched public TNS export.')
    with requests.Session() as session:
        session.trust_env = False
        try:
            rows, coords = resolve(session, name, ra, dec, radius)
        except (requests.RequestException, ValueError, KeyError, TypeError):
            rows, coords = [], None
        if not coords:
            out['warnings'].append('Public TNS position unavailable or inconsistent with the OB.')
            if not rows:
                merge_export(out, folder / (name + '.babamul.json'), name, (ra, dec), radius)
            else:
                out.pop('tns', None)
            return out
        out['resolver'] = rows
        aliases = {r['d:internalname'] for r in rows if str(r.get('d:internalname')).startswith('ZTF')}
        for survey in ('ztf', 'lsst'):
            try:
                record = survey_record(session, survey, name, coords, radius, aliases, folder)
            except (requests.RequestException, ValueError, TypeError, KeyError, OverflowError):
                record = dict(status='unavailable')
            out['surveys'][survey] = record
            for field in ('sources_status', 'fp_status', 'packet_status'):
                if field in record:
                    out['warnings'].append(f'{survey.upper()} {field}: {record[field]}')
    merge_export(out, folder / (name + '.babamul.json'), name, coords, radius)
    if not out['surveys']['ztf'].get('response', {}).get('fp_hists'):
        out['warnings'].append('ZTF forced photometry unavailable. Alerts are separate measurements.')
    if not out.get('tns', {}).get('photometry'):
        out['warnings'].append('No submitted TNS AB photometry available.')
    return out


if __name__ == '__main__':
    target, ra, dec, radius, directory = sys.argv[1:]
    print(
        json.dumps(retrieve(target, float(ra), float(dec), float(radius), Path(directory)), allow_nan=False)
    )
