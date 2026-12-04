"""Isolated ARGUS transport, run with ARGUS's own Python; no EFOSpec imports."""
import asyncio
import importlib
import json
import logging
import math
from pathlib import Path
import sys


def separation(ra, dec, other_ra, other_dec):
    a, b = map(math.radians, (dec, other_dec))
    dra = math.radians(other_ra-ra)
    h = math.sin((b-a)/2)**2 + math.cos(a)*math.cos(b)*math.sin(dra/2)**2
    return math.degrees(2*math.asin(math.sqrt(min(1., max(0., h)))))*3600


async def retrieve(repo, ra, dec, radius):
    sys.path.insert(0, str(repo/'backend'))
    from dotenv import load_dotenv
    load_dotenv(repo/'.env', override=False)
    import httpx
    from schema import FilterParams
    b = importlib.import_module('adapters.babamul_adapter')
    width = radius/3600/max(math.cos(math.radians(dec)), .001)
    f = FilterParams(ra_min=(ra-width)%360, ra_max=(ra+width)%360,
        dec_min=max(-90., dec-radius/3600), dec_max=min(90., dec+radius/3600),
        mag_min=-30, mag_max=99, ndet_min=1, score_min=0)
    out = {'provider': 'ARGUS/Babamul', 'surveys': {}}
    async with httpx.AsyncClient(timeout=45) as client:
        for survey in ('ztf', 'lsst'):
            record = {}; out['surveys'][survey] = record
            try:
                rows = await b._fetch_survey(client, survey, f)
                record['search_response'] = rows
                if len(rows) >= 500:
                    record['status'] = 'truncated_search'
                    continue
                matches = {}
                for row in rows:
                    c = row.get('candidate') or {}
                    if c.get('ra') is None or c.get('dec') is None: continue
                    distance = separation(ra, dec, float(c['ra']), float(c['dec']))
                    if distance <= radius:
                        matches[str(row['objectId'])] = distance
                record['matches_arcsec'] = matches
                if len(matches) != 1:
                    record['status'] = 'ambiguous' if matches else 'no_match'
                    continue
                oid = next(iter(matches))
                from urllib.parse import quote
                url = f'{b.BABAMUL_BASE}/surveys/{survey}/objects/{quote(oid, safe="")}'
                response = await client.get(url, headers=b._auth_headers())
                response.raise_for_status()
                record.update(status='retrieved', object_id=oid, url=url, response=response.json())
            except Exception as exc:
                # Never echo HTTP bodies, headers, URLs with credentials or exception strings.
                record.update(status='unavailable', error_type=type(exc).__name__)
    return out


if __name__ == '__main__':
    logging.disable(logging.CRITICAL)
    try:
        repo, ra, dec, radius = sys.argv[1:]
        print(json.dumps(asyncio.run(retrieve(Path(repo), float(ra), float(dec), float(radius))), allow_nan=False))
    except Exception as exc:
        print(json.dumps({'error_type': type(exc).__name__}))
        sys.exit(1)
