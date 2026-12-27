"""Revisioned, read-only photometric context retrieved from anonymous public services."""
import csv
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import re
import subprocess
import sys

from .inventory import sha256
from .paths import efospec_root


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, allow_nan=False)+'\n')


def finite(value):
    if value is None or isinstance(value, bool): return None
    try: number = float(value)
    except (ValueError, TypeError): return None
    return number if math.isfinite(number) else None


def canonical(name):
    return re.sub(r'^(AT|SN)\s*', '', name, flags=re.I).strip().lower()


def normalize(raw, target):
    """Keep signed difference flux; TNS magnitudes remain a separate data product."""
    points, tns, warnings = [], [], []
    seen, seen_tns = set(), set()
    associations = []
    submissions = [raw.get("tns", {})]
    warnings.extend(raw.get("warnings", []))
    for survey, record in raw.get('surveys', {}).items():
        if record.get('status') != 'retrieved':
            warnings.append(f'{survey.upper()}: {record.get("status", "unavailable")} (not a coverage statement).')
            continue
        obj = record['response'].get('data', record['response'])
        if str(obj.get('objectId')) != record['object_id']:
            raise ValueError('Broker object identity changed')
        names = [x.get('name', '') for x in obj.get('cross_matches', {}).get('TNS', [])]
        evidence = record.get('association', {})
        if evidence:
            names = [evidence.get('tns', '')]
        matched = canonical(target) in {canonical(x) for x in names}
        positional = evidence.get('method') == 'unique positional candidate'
        if positional:
            warnings.append(f'{survey.upper()}: unique positional candidate near the TNS coordinates. Verify identity before use.')
        associations.append({'survey': survey, 'object_id': record['object_id'],
            'tns_names': names, 'tns_confirmed': matched and not positional,
            'method':evidence.get('method','broker TNS match'),
            'separation_arcsec': record['matches_arcsec'][record['object_id']]})
        if not matched:
            warnings.append(f'{survey.upper()}: positional candidate lacks matching TNS identity; photometry withheld.')
            continue
        rows = [('detection', obj['candidate'])] if obj.get('candidate') else []
        rows += [('detection', x) for x in obj.get('prv_candidates', [])]
        rows += [('forced', x) for x in obj.get('fp_hists', [])]
        rows += [('limit', x) for x in obj.get('prv_nondetections', [])]
        rejected = 0
        for kind, row in rows:
            jd = finite(row.get('jd'))
            band = row.get('band') or {1:'g',2:'r',3:'i'}.get(row.get('fid'))
            if band in ('zg','zr','zi'): band = band[1:]
            if jd is None or not band or band not in ('u','g','r','i','z','y'):
                rejected += 1; continue
            # Use observation IDs when present; exact timestamp + band otherwise.
            obs = str(row.get('pid') or row.get('candid') or jd)
            key = (survey, obs, band, kind)
            if key in seen: continue
            flux = err = limit = None
            if kind == 'limit':
                mag = finite(row.get('diffmaglim'))
                if mag is not None: limit = 10**((23.9-mag)/2.5)
            elif survey == 'ztf':
                if kind == 'forced':
                    value, unc, zp = (finite(row.get(k)) for k in ('forcediffimflux','forcediffimfluxunc','magzpsci'))
                    if value is not None and unc is not None and unc > 0 and zp is not None:
                        scale = 10**((23.9-zp)/2.5)
                        flux, err = value*scale, unc*scale
                else:
                    mag, unc = finite(row.get('magpsf')), finite(row.get('sigmapsf'))
                    sign = row.get('isdiffpos')
                    if mag is not None and unc is not None and unc > 0 and sign in (True,False,'t','f','1','0',1,0):
                        flux = 10**((23.9-mag)/2.5) * (1 if sign in (True,'t','1',1) else -1)
                        err = abs(flux)*math.log(10)/2.5*unc
            elif survey == 'lsst':
                value, unc = finite(row.get('psfFlux')), finite(row.get('psfFluxErr'))
                if value is not None and unc is not None and unc > 0:
                    flux, err = value/1000, unc/1000
            if (flux is None or err is None) and limit is None:
                rejected += 1; continue
            from astropy.time import Time
            # Rubin alert times use TAI; ZTF JD is UTC.
            time_scale = 'tai' if survey == 'lsst' else 'utc'
            mjd = float(Time(jd, format='jd', scale=time_scale).utc.mjd)
            seen.add(key)
            points.append(dict(survey=survey, object_id=record['object_id'], observation_id=obs,
                band=band, kind=kind, jd_original=jd, time_scale_original=time_scale,
                mjd_utc=mjd, flux_ujy=flux, error_ujy=err, limit_ujy=limit,
                quality=str(row.get('procstatus', 'not supplied'))))
        if rejected: warnings.append(f'{survey.upper()}: {rejected} unsupported/incomplete records retained in raw JSON, omitted from plot.')
        submissions.append(obj.get('tns_photometry') or {})
    for phot in submissions:
        if canonical(phot.get('name','')) != canonical(target): continue
        for row in phot.get('photometry', []):
            key = json.dumps(row, sort_keys=True)
            if key in seen_tns: continue
            seen_tns.add(key)
            if row.get('unit') != 'ABMag' or finite(row.get('jd')) is None: continue
            mag, err, lim = (finite(row.get(k)) for k in ('mag','mag_err','lim_mag'))
            if mag is None and lim is None: continue
            tns.append(dict(mjd_utc=float(row['jd'])-2400000.5, band=row.get('filter','unknown'),
                instrument=row.get('instrument'), magnitude=mag, error=err, limit=lim if mag is None else None))
    warnings.extend(['Broker photometry is contextual and has not been independently quality-validated.',
        'Forced and alert measurements from the same exposure are distinct estimators; do not combine them as independent data.',
        'TNS contains submitted measurements only, not complete survey light curves; subtraction conventions are not supplied.'])
    return dict(points=sorted(points,key=lambda x:x['mjd_utc']), tns=sorted(tns,key=lambda x:x['mjd_utc']),
                associations=associations, warnings=warnings)


def discovery_context(root, night, target):
    """Snapshot verified TNS metadata; never infer discovery from photometry."""
    from astropy.time import Time
    from .tns_discovery import load_discovery
    record = load_discovery(root, night).get(canonical(target))
    if not record or not record['discovery_date']:
        return None
    stamp = datetime.fromisoformat(record['discovery_date'])
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return dict(record, mjd_utc=float(Time(stamp).utc.mjd))


def fetch(night, target, ra, dec, coordinate_source, *, project_root='.', radius=2., discovery=None,
          atlas_bin_nightly=False):
    root = efospec_root(project_root, night)
    if not (0 <= ra < 360 and -90 <= dec <= 90 and 0 < radius <= 10):
        raise ValueError('Invalid coordinates or match radius (maximum 10 arcsec)')
    pointer = json.loads((root/'nightly/current.json').read_text())
    revision = (root/'nightly'/pointer['revision']).resolve()
    if pointer['night'] != night or revision.parent != root/'nightly': raise ValueError('Invalid night pointer')
    inventory = revision/'observing-log.json'
    frames = [f for f in json.loads(inventory.read_text())['frames']
              if f.get('role') == 'science' and f.get('metadata',{}).get('OBJECT') == target]
    if not frames: raise ValueError('Target not present among this night’s science observations')
    stamps = [float(f['metadata']['MJD-OBS']) for f in frames]
    exports = Path(project_root).resolve()/'data'/night/'photometry'
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ')
    folder = revision/'lightcurves'/stamp; folder.mkdir(parents=True, exist_ok=False)
    worker = Path(__file__).with_name('public_photometry.py')
    try:
        proc = subprocess.run([sys.executable, str(worker), target, str(ra), str(dec), str(radius), str(exports)],
            capture_output=True, text=True, timeout=240)
        raw = json.loads(proc.stdout)
        if proc.returncode: raw = {'surveys': {}, 'error_type': raw.get('error_type','WorkerFailure')}
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        raw = {'surveys': {}, 'error_type': type(exc).__name__}
    if discovery and discovery.get('name') == canonical(target):
        raw['tns_catalogue'] = discovery
    write_json(folder/'raw.json', raw)
    try:
        data = normalize(raw, target)
    except (ValueError, KeyError, TypeError, OverflowError) as exc:
        data = dict(points=[], tns=[], associations=[], warnings=['Unsupported broker response: '+type(exc).__name__])
    if raw.get('error_type'): data['warnings'].append('Public retrieval unavailable: '+raw['error_type'])
    from .atlas_photometry import import_atlas
    import_atlas(data, exports, folder, target, (ra, dec), radius, atlas_bin_nightly)
    has_atlas = bool(data.get('atlas', {}).get('points'))
    data.update(night=night, target=target, generated_utc=stamp, spectrum_mjd_utc=stamps,
        coordinate_source=coordinate_source, ra_deg=ra, dec_deg=dec, radius_arcsec=radius,
        inventory_sha256=sha256(inventory), inventory_path=str(inventory),
        provider=raw.get('provider', 'Public photometry'), tns_catalogue=raw.get('tns_catalogue'),
        median_icrs=raw.get('surveys', {}).get('ztf', {}).get('median_icrs'),
        worker_sha256=sha256(worker), normalizer_sha256=sha256(Path(__file__)),
        status='available' if data['points'] or data['tns'] or has_atlas else 'unavailable')
    if has_atlas:
        data['provider'] += ' · local ATLAS export'
    with (folder/'photometry.csv').open('w',newline='') as stream:
        fields=['survey','object_id','observation_id','band','kind','jd_original','time_scale_original',
                'mjd_utc','flux_ujy','error_ujy','limit_ujy','quality']
        writer=csv.DictWriter(stream, fieldnames=fields);writer.writeheader();writer.writerows(data['points'])
    write_json(folder/'tns-photometry.json', data['tns'])
    try:
        data['tns_discovery'] = discovery_context(root, night, target)
    except (OSError, ValueError, KeyError, TypeError):
        data['tns_discovery'] = None
        data['warnings'].append('TNS discovery marker omitted: saved metadata could not be verified.')
    if data['status']=='available':
        from .lightcurve_plots import draw
        try: draw(data, folder)
        except Exception as exc:
            data['warnings'].append('Figure unavailable: '+type(exc).__name__)
    data['files']={p.name:sha256(p) for p in folder.iterdir() if p.is_file()}
    return save_snapshot(root, folder, data)


def save_snapshot(root, folder, data):
    """Select a new immutable success or failure without discarding other targets."""
    night, target = data['night'], data['target']
    write_json(folder/'lightcurve.json', data)
    index_path = root/'lightcurves/current.json'
    index = json.loads(index_path.read_text()) if index_path.exists() else {'night':night,'targets':{}}
    if index['night'] != night: raise ValueError('Light-curve index belongs to another date')
    index['targets'][target]={'path':str((folder/'lightcurve.json').relative_to(root)),
                              'sha256':sha256(folder/'lightcurve.json')}
    index_path.parent.mkdir(exist_ok=True)
    temporary=index_path.with_suffix('.tmp');write_json(temporary,index);temporary.replace(index_path)
    return folder/'lightcurve.json'


def snapshot(page, target):
    index_path = page.root/'lightcurves/current.json'
    if not index_path.exists():
        return None
    index=json.loads(index_path.read_text())
    if index['night'] != page.night: raise ValueError('wrong night')
    entry=index['targets'].get(target)
    if not entry: return None
    path=(page.root/entry['path']).resolve();path.relative_to(page.root)
    if sha256(path)!=entry['sha256']: raise ValueError('manifest checksum mismatch')
    data=json.loads(path.read_text());folder=path.parent
    if data['target']!=target or data['night']!=page.night: raise ValueError('identity mismatch')
    inv=Path(data['inventory_path']).resolve();inv.relative_to(page.root)
    if sha256(inv)!=data['inventory_sha256']: raise ValueError('observing log changed')
    for name,digest in data['files'].items():
        file=(folder/name).resolve();file.relative_to(folder)
        if sha256(file)!=digest: raise ValueError('photometry asset checksum mismatch')
    return data, folder


def panel(page, target):
    from html import escape
    try:
        saved = snapshot(page, target)
        if not saved:
            return ''
        data, folder = saved
        links=' · '.join(page.download(folder/name,label) for name,label in
            [('raw.json','Broker response'),('photometry.csv','ZTF/Rubin flux CSV'),
             ('atlas.csv','ATLAS individual flux CSV'),('atlas-nightly.csv','ATLAS nightly flux CSV'),
             ('tns-photometry.json','TNS photometry'),('lightcurve.json','Photometry details'),
             ('FitLightcurve.pdf','PDF')] if (name == 'lightcurve.json' or name in data['files']) and (folder/name).is_file())
        notes = ''.join('<li>'+escape(w)+'</li>' for w in dict.fromkeys(data['warnings']))
        image=page.figure(folder/'FitLightcurve.jpg',target+' / Light curve') if (folder/'FitLightcurve.jpg').exists() else ''
        discovery = data.get('tns_catalogue')
        note = ''
        if discovery:
            note = ('<p class="tns-discovery">TNS discovery · '+escape(str(discovery['date']))+' · '
                    +str(float(discovery['magnitude']))+' mag '+escape(str(discovery['band']))
                    +' (reported system, excluded from the AB plot)</p>')
        atlas = data.get('atlas', {})
        if atlas.get('points'):
            modes = ', '.join(f"{s['accepted']} {s['mode']}" for s in atlas['sources'] if s['accepted'])
            display = ('Inverse-variance nightly means per filter and image type, noon to noon UTC. '
                       'Errors assume independent measurements.' if atlas.get('bin_nightly')
                       else 'Individual forced measurements.')
            note += ('<p class="caption">ATLAS · '+escape(modes)+' exposures. '+display+
                     ' Image type follows the filename. Direct flux may include the host.</p>')
        return ('<details class="lightcurve"><summary>Light curve — '+escape(data['status'])+'</summary>'
            '<p class="caption">'+escape(data.get('provider', 'Saved photometry'))+' · Retrieved '+escape(data['generated_utc'])+'</p>'
            + ('<ul class="qc-status-bad">'+notes+'</ul>' if notes else '') + note + image+'<p>'+links+'</p></details>')
    except (OSError,ValueError,KeyError,TypeError):
        return '<p class="qc-status-bad">Light curve unavailable — saved files failed verification.</p>'


def add_arguments(parser):
    parser.add_argument('night');parser.add_argument('--target', required=True)
    parser.add_argument('--ra',type=float,required=True);parser.add_argument('--dec',type=float,required=True)
    parser.add_argument('--coordinate-source',required=True)
    from .atlas_photometry import add_bin_argument
    add_bin_argument(parser)
    parser.add_argument('--radius',type=float,default=2.)
    parser.add_argument('--project-root',default='.')
    parser.add_argument('--attach-to-report',action='store_true',help='Append saved context while preserving existing nightly HTML')


def execute(args):
    from .night_layout import resolve_night
    from .night_records import selected_night
    layout = resolve_night(Path(args.project_root), args.night)
    if layout.mode == 'flat':
        if args.attach_to_report:
            raise ValueError('For a published night, refresh the report with efospec night DATE --stage report')
        from .night_publish import night_writer
        with night_writer(layout) as work:
            selected_night(layout)
            path = fetch(args.night, args.target, args.ra, args.dec, args.coordinate_source,
                         project_root=work, radius=args.radius, atlas_bin_nightly=args.atlas_bin_nightly)
        print(path)
        return 0 if json.loads(path.read_text())['status']=='available' else 1
    path=fetch(args.night,args.target,args.ra,args.dec,args.coordinate_source,
        project_root=args.project_root,radius=args.radius,atlas_bin_nightly=args.atlas_bin_nightly)
    print(path)
    if args.attach_to_report:
        print(json.dumps(attach(args.night,args.target,args.project_root)))
    return 0 if json.loads(path.read_text())['status']=='available' else 1


def insert_panel(html, target, content):
    """Change only the selected source's spectrum cards, retaining other HTML verbatim."""
    from html import unescape
    import hashlib
    marker='efospec-lightcurve-'+hashlib.sha256(target.encode()).hexdigest()[:16]
    start,end='<!--'+marker+'-->','<!--/'+marker+'-->'
    wrapped=start+content+end
    count=0
    def update(match):
        nonlocal count
        opening,body,closing=match.groups()
        if not re.search(r'\bid="[^"]*spectrum[^"]*"',opening): return match.group(0)
        heading=re.search(r'<h3\b[^>]*>(.*?)</h3>',body,re.S)
        if not heading: return match.group(0)
        title=unescape(re.sub('<[^>]+>','',heading[1])).split(' · ')[0].strip()
        if title!=target:return match.group(0)
        body=re.sub(re.escape(start)+'.*?'+re.escape(end),'',body,flags=re.S)
        # A normal EpochPage rebuild may already have emitted an unmarked panel.
        body=re.sub(r'<details class="lightcurve">.*?</details>','',body,flags=re.S)
        count+=1
        return opening+body+wrapped+closing
    updated=re.sub(r'(<article\b[^>]*>)(.*?)(</article>)',update,html,flags=re.S)
    if not count: raise ValueError('No matching spectrum card in saved nightly report')
    return updated,count


def attach(night, target, project_root='.'):
    """Use the existing page renderer and bundle writer without rebuilding spectroscopy."""
    from .epoch_report import EpochPage
    from .report_assets import write_report_bundle, write_timestamped_report
    root=efospec_root(project_root,night)
    original=(root/'index-portable.html').read_text()
    if night not in original: raise ValueError('Saved report has no observing date')
    content=panel(EpochPage(root),target)
    if not content or 'failed verification' in content: raise ValueError('No verified light-curve snapshot')
    updated,count=insert_panel(original,target,content)
    # Preserve the exact prior portable page, including additions from other branches.
    backup=write_timestamped_report(root/'index-portable.html',original)
    result=write_report_bundle(root/'index.html',updated)
    result.update(source_cards=count,previous_portable=str(backup))
    return result
