"""Read saved Spectypus evidence for offline nightly Slack handovers."""
import base64
from datetime import datetime, timezone
import hashlib
from html import escape
import json
import math
from pathlib import Path
import re
import shutil

from .inventory import sha256
from .naming import source_order
from .retained_reductions import attempted, product_paths, raw_key


ENGINES = {'snid': 'snid', 'snid_sage': 'snid', 'ngsf': 'ngsf'}


def connect_campaign(root, night, campaign):
    """Register an explicit read-only source; never run Spectypus or alter its evidence."""
    campaign = Path(campaign).resolve()
    summary = _read(campaign/'summary.json')
    evidence = _read(_verified(campaign/'classification-report-evidence.json',
                              summary['report']['evidence_sha256']))
    if not evidence.get('records') or any(r['source'].get('batch') != night for r in evidence['records']):
        raise ValueError('Spectypus campaign must contain only the requested observing night')
    config = root/'classifications/sources.json'
    saved = _read(config) if config.exists() else {'campaigns': []}
    paths = sorted(set(saved['campaigns']) | {str(campaign)})
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(json.dumps({'campaigns': paths}, indent=2)+'\n')


def _source(record):
    """Accept the published Spectypus schema and earlier flat EFOSpec exports."""
    source = dict(record)
    for key, legacy in [('source_sha256', source.get('staging', {}).get('source_sha256')),
                        ('reduction_manifest_sha256', source.get('efosc_manifest_sha256'))]:
        if source.get(key) and legacy and source[key] != legacy:
            raise ValueError('conflicting source provenance')
        source[key] = source.get(key) or legacy
    if not source.get('reduction_warning') and source.get('reduction_status'):
        source['reduction_warning'] = 'Reduction status: '+source['reduction_status']+'.'
    return source


def _read(path):
    value = json.loads(path.read_text())
    if not isinstance(value, dict):
        raise ValueError(f'{path.name} must contain a JSON object')
    return value


def _within(path, root):
    path = Path(path).resolve()
    path.relative_to(root.resolve())
    return path


def _verified(path, digest):
    if not digest or sha256(path) != digest:
        raise ValueError(f'{path.name} changed or has no checksum')
    return path


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _match_text(match, run):
    phase = match.get('phase_days')
    phase_text = f'{phase:+g}d' if _number(phase) else 'phase ?'
    redshift = match.get('redshift')
    z_text = f'{redshift:.5g}' if _number(redshift) else '?'
    kind = str(match.get('class_label') or match.get('native_class') or '?')
    state = 'candidate' if match.get('qualified') is True and run['status'] == 'completed' else 'below threshold'
    # A fixed fit is not necessarily a host measurement. Do not invent "(host)".
    origin = 'fixed' if run.get('mode') == 'fixed' else 'fit'
    return f'{kind} ({phase_text}) z={z_text} ({origin}) [{state}]'


def _image(campaign, run, images):
    figure = run.get('figure') or {}
    if figure.get('status') != 'ready':
        return None
    identity = figure.get('identity', '')
    if not re.fullmatch('[a-f0-9]{64}', identity):
        raise ValueError('invalid saved figure identity')
    master = _within(campaign/'figures'/identity/figure['jpg'], campaign)
    digest = figure['product_hashes']['jpg']
    _verified(master, digest)
    mapping = figure.get('browser_export', {})
    if (mapping.get('schema') != 'spectypus-panel-map/1' or mapping.get('status') != 'ready'
            or mapping.get('dpi') != 300 or mapping.get('jpg_sha256') != digest):
        raise ValueError('saved figure has no verified single-match export layout')
    key = digest
    # Base64 without a data: prefix prevents the report compactor from replacing
    # these original pixels with a reduced-resolution web preview.
    images[key] = dict(base64=base64.b64encode(master.read_bytes()).decode('ascii'),
                       sha256=digest, width=mapping['width'], height=mapping['height'])
    return key, mapping['panels']


def _current_run(campaign, run, source):
    execution = run['execution_id']
    if not re.fullmatch('[a-f0-9]{64}', execution):
        raise ValueError('invalid execution identity')
    parent = _within(campaign/'attempts'/execution, campaign)
    trial = _within(parent/_read(parent/'current.json')['trial'], parent)
    if trial.parent != parent:
        raise ValueError('invalid attempt pointer')
    native = _read(_verified(trial/'record.json', run.get('record_sha256')))
    if native.get('status') != run['status'] or native.get('execution_id') != execution:
        raise ValueError('fit status changed')
    for key in ('engine', 'execution_id', 'object_id', 'spectrum_id', 'mode'):
        if native['run'].get(key) != run.get(key):
            raise ValueError('fit identity changed')
    if native.get('staging', {}).get('source_sha256') != source['source_sha256']:
        raise ValueError('fit belongs to a different source spectrum')
    for name, digest in run.get('artifacts_sha256', {}).items():
        _verified(_within(trial/name, trial), digest)
    if any(match not in native.get('candidates', []) for match in run.get('matches', [])):
        raise ValueError('candidate evidence changed')


def sharing_data(page, revision, groups, *, output_dir=None):
    """Use only current report products; configuration alternatives stay explicit."""
    frames = page.read(revision/'observing-log.json').get('frames', [])
    science = {f['path']: f for f in frames if f.get('role') == 'science'}
    rows = {}
    for frame in sorted(science.values(), key=source_order):
        name = frame.get('metadata', {}).get('OBJECT', 'Unknown')
        rows.setdefault(name, dict(object=name, owner='', lcphase='', warning='',
                                   engines={'snid': [], 'ngsf': []}))
    allowed, seen = {}, set()
    for folder, manifest in groups:
        for result in manifest.get('results', []):
            raw = raw_key(result)
            if raw in seen or raw not in science:
                continue
            name = result.get('object')
            if name not in rows:
                continue
            paths = product_paths(folder, result, 'results')
            ascii_path = _within(paths[1], page.root)
            if ascii_path.is_file():
                allowed[str(ascii_path)] = dict(object=name, sha256=sha256(ascii_path),
                    parent_sha256=sha256(folder/'run.json'))
        seen.update(attempted(manifest))
    images, warnings, reports = {}, [], []
    campaigns = {p.parent.resolve() for p in (page.root/'classifications').glob('*/summary.json')
                 if p.parent.resolve().is_relative_to((page.root/'classifications').resolve())}
    combined = page.root/'classifications'
    if (combined/'summary.json').is_file():
        # A combined nightly campaign supersedes the earlier split campaigns.
        campaigns = {combined.resolve()}
    config = page.root/'classifications/sources.json'
    if config.exists() and not (combined/'summary.json').is_file():
        try:
            campaigns.update(Path(p).resolve() for p in _read(config)['campaigns'])
        except (OSError, ValueError, KeyError, TypeError) as exc:
            warnings.append(f'Spectypus connections: {exc}')
    for campaign in sorted(campaigns):
        try:
            summary = _read(campaign/'summary.json')
            evidence_path = _verified(campaign/'classification-report-evidence.json',
                                      summary['report'].get('evidence_sha256'))
            evidence = _read(evidence_path)
            if (evidence.get('schema') != 'spectypus-match-report/1'
                    or evidence.get('report_identity') != summary['report'].get('identity')
                    or evidence.get('plan_id') != summary.get('plan_id')):
                raise ValueError('classification report identity changed')
            if (campaign/'plan.json').exists() and _read(campaign/'plan.json').get('plan_id') != evidence['plan_id']:
                raise ValueError('classification plan changed; refresh its report')
            if any(r['source'].get('batch') != page.night for r in evidence.get('records', [])):
                raise ValueError('classification campaign belongs to a different observing night')
        except (OSError, ValueError, KeyError, TypeError) as exc:
            warnings.append(f'{campaign.name}: {exc}')
            continue
        accepted_campaign = bool(evidence.get('records'))
        for record in evidence.get('records', []):
            try:
                source = _source(record['source'])
                path = Path(source['path']).resolve()
                expected = allowed.get(str(path))
                if not expected and getattr(page,'generation',None):
                    from .night_records import worker_layout
                    layout = worker_layout(page.root)
                    staging = layout.date_root.parent/'publication' if layout else None
                    if staging and path.is_relative_to(staging):
                        package = next((p for p in path.parents if p.is_relative_to(staging)
                                        and (p/'selection.json').is_file()),None)
                        if package:
                            selection = _read(package/'selection.json')
                            if (selection.get('science_selection',selection['generation']) != page.science_selection
                                    or selection['night'] != page.night):
                                raise ValueError('stale classification generation')
                            expected = allowed.get(str(page.root/path.relative_to(package)))
                            if expected and sha256(path) != expected['sha256']:
                                raise ValueError('staged spectrum changed')
                if (not expected or source['object_id'] != expected['object']
                        or source.get('batch') != page.night
                        or source.get('source_sha256') != expected['sha256']
                        or source.get('reduction_manifest_sha256') != expected['parent_sha256']
                        or source.get('identity_conflict') or source.get('blocked_reason')):
                    raise ValueError(f"{source.get('object_id', 'Spectrum')}: classification does not match the displayed spectrum")
                row = rows[source['object_id']]
                warning = source.get('reduction_warning', '')
                if source.get('wavelength_validated') is False and not warning:
                    warning = 'Wavelength unvalidated; matches are exploratory.'
                if warning and warning not in row['warning']:
                    row['warning'] = ' '.join(filter(None, (row['warning'], warning)))
            except (OSError, ValueError, KeyError, TypeError) as exc:
                accepted_campaign = False
                warnings.append(f'{campaign.name}: {exc}')
                continue
            for run in record.get('runs', []):
                if run.get('engine') not in ENGINES:
                    continue
                engine = ENGINES[run['engine']]
                try:
                    _current_run(campaign, run, source)
                except (OSError, ValueError, KeyError, TypeError) as exc:
                    warnings.append(f"{source['object_id']} / {run['engine']} / {campaign.name}: {exc}")
                    continue
                image = None
                try:
                    image = _image(campaign, run, images)
                except (OSError, ValueError, KeyError, TypeError) as exc:
                    warnings.append(f"{source['object_id']} / {run['engine']}: {exc}; image withheld")
                context = f"{source['spectrum_id']} · {campaign.name} · {run['engine']} {run['mode']}"
                options = []
                if run['status'] != 'completed' or not run.get('matches'):
                    state = 'no acceptable match' if run['status'] == 'no_good_match' else run['status'].replace('_', ' ')
                    options.append(dict(text=state, label=f'{state} · {context}', rank=None, image=None))
                for match in run.get('matches', []):
                    if type(match.get('rank')) is not int or match['rank'] < 1:
                        continue
                    text = _match_text(match, run)
                    panel = next((p for p in image[1] if p['rank'] == match['rank']), None) if image else None
                    options.append(dict(text=text, label=f"R{match['rank']} {text} · {context}",
                        rank=match['rank'], image=image[0] if panel else None, panel=panel))
                for option in options:
                    option.update(run=f'{campaign.name}:{run["execution_id"]}', engine=run['engine'],
                                  mode=run['mode'], spectrum=source['spectrum_id'],
                                  template=next((m.get('template', '') for m in run.get('matches', [])
                                                 if m['rank'] == option['rank']), ''))
                    row['engines'][engine].append(option)
        if accepted_campaign and output_dir is not None and summary['report'].get('sha256'):
            try:
                report = _verified(campaign/'index.html', summary['report']['sha256'])
                digest = sha256(report)
                target = output_dir/'spectypus-reports'/(digest+'.html')
                target.parent.mkdir(parents=True, exist_ok=True)
                if not target.exists():
                    shutil.copyfile(report, target)
                _verified(target, digest)
                href = 'spectypus-reports/'+target.name
                if getattr(page,'generation',None):
                    href = 'data:text/html;base64,'+base64.b64encode(target.read_bytes()).decode()
                reports.append(dict(href=href,
                                    label=f'Spectypus log — {page.night} ({len(evidence.get("records", []))} spectra)'))
            except (OSError, ValueError, KeyError, TypeError) as exc:
                warnings.append(f'{campaign.name}: full report unavailable: {exc}')
    binding = hashlib.sha256(json.dumps(dict(night=page.night, products=allowed,
                                            objects=list(rows)), sort_keys=True).encode()).hexdigest()
    from .tns_discovery import load_discovery, tns_name
    try:
        discovery = load_discovery(page.root, page.night)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        discovery = {}
        warnings.append('TNS discovery metadata unavailable: '+type(exc).__name__)
    for row in rows.values():
        try:
            row.update(discovery.get(tns_name(row['object']), {}))
        except ValueError:
            pass
    reviewed = page.root/'classifications/slack-summary.json'
    if reviewed.exists():
        saved = _read(reviewed)
        if saved.get('night') == page.night and saved.get('binding') == binding:
            for name, values in saved.get('objects', {}).items():
                if name in rows:
                    rows[name].update({k: values[k] for k in
                        ('summary_type', 'summary_z', 'lcphase', 'include', 'summary_order') if k in values})
        else:
            warnings.append('Saved Slack summary belongs to another spectrum selection; review the summary fields again.')
    return dict(schema='efospec-spectypus-refresh/1', night=page.night, binding=binding,
                generated_at=datetime.now(timezone.utc).isoformat(), reports=reports,
                rows=list(rows.values()), images=images, warnings=warnings)


def write_snapshot(output_dir, data):
    payload = json.dumps(data, ensure_ascii=True, allow_nan=False).replace('<', '\\u003c')
    for name, content in [('spectypus-refresh.json', payload),
                          ('spectypus-refresh.js', 'window.efospecSpectypusRefresh = '+payload+';\n')]:
        target = output_dir/name
        temporary = target.with_suffix(target.suffix+'.tmp')
        temporary.write_text(content)
        temporary.replace(target)


def render_slack(page, revision, groups, *, output_dir=None):
    output_dir = output_dir or page.root
    data = sharing_data(page, revision, groups, output_dir=output_dir)
    assets = Path(__file__).parent/'web'
    warnings = ('<details><summary>Unavailable classification evidence</summary><ul>' +
                ''.join('<li>'+escape(w)+'</li>' for w in data['warnings'])+'</ul></details>') if data['warnings'] else ''
    payload = json.dumps(data, ensure_ascii=True, allow_nan=False).replace('<', '\\u003c')
    write_snapshot(output_dir, data)
    if output_dir.resolve() == page.root.resolve():
        from .spectypus_sync import register_refresh
        register_refresh(page, revision, groups, data['binding'])
    links = ''.join('<li><a target="_blank" rel="noopener" href="'+escape(r['href'])+'">'
                    +escape(r['label'])+'</a></li>' for r in data['reports'])
    return (
        '<style>'+(assets/'slack.css').read_text()+'</style><div id="slack-handover">'
        '<h3 id="spectypus">Spectypus classification logs</h3>'
        '<ul id="spectypus-reports">'+links+'</ul>'
        '<button type="button" id="spectypus-refresh">Refresh Spectypus results</button> '
        '<label class="spectypus-import">Import saved refresh file '
        '<input type="file" id="spectypus-import" accept=".json,application/json"></label>'
        '<p id="spectypus-status" role="status" aria-live="polite">Updated · '+escape(data['generated_at'])+'</p>'
        '<h3>Slack handover</h3>'
        '<ul class="caption"><li>Review classifications before copying. Attachments do not set the type.</li>'
        '<li>Copy before reloading. Nothing is sent to Slack.</li></ul>'
        '<label for="slack-intro">Slack introduction</label>'
        '<textarea id="slack-intro" rows="2">ePESSTO+ '+escape(page.night)+
        ' Summary!</textarea>'
        '<div id="slack-objects"></div>'
        '<label for="slack-text">Slack summary text</label>'
        '<textarea id="slack-text" rows="12" readonly></textarea>'
        '<button type="button" id="slack-copy" hidden>Copy Slack summary</button>'
        '<p id="slack-status" role="status" aria-live="polite"></p><div id="spectypus-warnings">'+warnings+'</div>'+
        '<noscript>Enable JavaScript to choose saved matches and prepare the Slack summary.</noscript>'
        '</div><script type="application/json" id="slack-data">'+payload+'</script><script>'
        +(assets/'slack.js').read_text()+'</script>'
    )
