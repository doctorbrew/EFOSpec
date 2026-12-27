"""Index only selected reductions and verified evidence for a flat observer view."""
import json
from pathlib import Path
import unicodedata

from .inventory import sha256
from .night_layout import FOLDERS, safe_path
from .retained_reductions import GROUPS, raw_key, saved_groups, product_paths


def read(path):
    return json.loads(path.read_text())


def verify(record, files):
    if set(files) != set(record['files']):
        raise ValueError('Inventory differs from staged products')
    seen = set()
    for name, path in files.items():
        key = unicodedata.normalize('NFC', name).casefold()
        if key in seen or str(Path(name).parent) not in FOLDERS or str(Path(name)) != name:
            raise ValueError(f'Unsafe or conflicting product name: {name}')
        seen.add(key)
        if not path.is_file() or sha256(path) != record['files'][name]:
            raise ValueError(f'Changed product: {name}')


def resolve_artifact(root, record, key):
    expected = record['files'][key]
    path = safe_path(root, key)
    if path.is_file() and sha256(path) == expected:
        return path
    for folder in sorted((root/'history').glob('*'), reverse=True):
        if folder.is_dir() and not folder.is_symlink():
            path = safe_path(folder, 'superseded/'+key)
            if path.is_file() and sha256(path) == expected:
                return path
    raise ValueError(f'Missing or changed artifact: {key}')


def collect(revision, generation, *, saved=None, reselect=False):
    from .epoch_report import EpochPage
    root = revision.parents[1]
    night = read(revision/'night.json')['night']
    frames = {f['path']: f for f in read(revision/'observing-log.json')['frames']}
    run = read(revision/'reduction/run.json')
    page = EpochPage(root)
    if (revision/'report-products.json').exists() and not reselect:
        groups = saved_groups(page, revision, run)
    else:
        from .retained_reductions import retained_reductions
        if reselect:
            from .manual_recovery_report import selected_manual_recoveries
            groups = [(p, m, {}) for p,m in reversed(selected_manual_recoveries(revision/'reduction'))]
            groups.append((revision/'reduction',run,{}))
        else:
            groups = saved_groups(page, revision, run)
        groups.extend((folder, selected, {}) for folder, selected in retained_reductions(page, revision, run))
    files, owners = {}, {}
    record = dict(schema=1, night=night, generation=generation, revision=revision.name,
                  parent=None, files={}, artifacts={}, outcomes={}, deliverable=[],
                  dependencies={}, cached_ned={}, raw={}, targets={}, warnings=[])
    graph = record['dependencies']

    def add(category, source, owner, prefix='', expected=None):
        path = Path(source).resolve()
        path.relative_to(root.resolve())
        name = f'{category}/{prefix}{path.name}'
        if name in files and (files[name] != path or owners[name] != owner):
            raise ValueError(f'Filename collision: {name}')
        if not path.is_file():
            raise ValueError(f'Missing product: {path.name}')
        digest = sha256(path)
        if expected and digest != expected:
            raise ValueError(f'Changed input: {path.name}')
        owners[name], files[name] = owner, path
        record['files'][name] = digest
        artifact = record['artifacts'].setdefault(owner, {'files': {}})
        artifact['files'][name] = digest
        return name

    def evidence(path, expected):
        path = Path(path).resolve()
        path.relative_to(root.resolve())
        if sha256(path) != expected:
            raise ValueError(f'Evidence changed: {path}')
        return read(path)

    seen = set()
    figures = []
    for folder, selected, hashes in groups:
        plots = {}
        for path in (folder/'style-preview').glob('FitSpectrum_*.json'):
            plot = read(path)
            plots[Path(plot['product']).name] = plot
        for group in GROUPS:
            for row in selected.get(group, []):
                raw = raw_key(row)
                if not raw or raw in seen:
                    continue
                seen.add(raw)
                frame = frames[raw]
                if saved and not Path(raw).exists() and saved['raw'].get(Path(raw).name) == dict(path=raw, sha256=frame['sha256']):
                    record['warnings'].append(f'{Path(raw).name}: raw unavailable, showing saved products')
                elif row.get('raw_sha256', frame['sha256']) != frame['sha256'] or sha256(Path(raw)) != frame['sha256']:
                    raise ValueError(f'Wrong raw exposure: {raw}')
                key = Path(raw).name
                if key in record['raw']:
                    raise ValueError(f'Ambiguous raw exposure: {key}')
                record['raw'][key] = dict(path=raw, sha256=frame['sha256'])
                record['targets'][key] = row.get('object', frame.get('metadata', {}).get('OBJECT'))
                job = 'extraction/'+key
                wave = 'wavelength/'+key
                graph[wave] = []
                for path,digest in (row.get('calibration') or {}).get('raw_inputs',{}).items():
                    frame_input = frames.get(path,{})
                    if frame_input.get('role') != 'arc':
                        continue
                    if frame_input['sha256'] != digest or (Path(path).exists() and sha256(Path(path)) != digest):
                        raise ValueError(f'Changed arc input: {path}')
                    if not Path(path).exists() and not saved:
                        raise ValueError(f'Missing arc input: {path}')
                    identifier = 'arc/'+Path(path).name
                    graph[identifier] = []
                    graph[wave].append(identifier)
                    record.setdefault('arcs',{})[identifier] = dict(path=path,sha256=digest)
                graph[job] = [wave]
                record['outcomes'][job] = dict(status=group, reason=row.get('error', row.get('reason')))
                role = frame.get('role')
                science = role == 'science' and row.get('role', role) == role
                record['artifacts'][job] = dict(files={}, source=str(folder), raw=key, role=role,
                    setup=frame.get('setup'), run_sha256=sha256(folder/'run.json'),
                    warnings=row.get('warnings', []), calibration=row.get('calibration'))
                exposure_dir = folder/'wavelength-review/exposures'/Path(raw).stem
                if not exposure_dir.is_dir():
                    exposure_dir = folder/'exposures'/Path(raw).stem
                for source in exposure_dir.rglob('*'):
                    if not source.is_file():
                        continue
                    dest = None
                    if (source.name.startswith(('WaveCalib_', 'Arc_', 'wavelength-map'))
                            or source.parent.name == 'wavelength-diagnostics' or source.name == 'sky-check.json'
                            or (source.parent.name == 'red-sky' and source.name in ('check.json','curves.npz'))):
                        dest = 'wavelength_calib'
                    elif source.name == 'response.json':
                        dest = 'flux_calib'
                    elif source.name in ('cosmic-mask.npz','cosmic-mask.json','pre-extraction.npz'):
                        dest = 'QC/pypeit'
                    elif source.name in ('extraction.json','calibration.json','window-attempts.json','background-retry.json','automatic-recovery.json'):
                        dest = 'QC/recipes'
                    elif source.parent.name == 'Calibrations':
                        dest = 'QC/calibrations'
                    elif source.suffix == '.log':
                        dest = 'QC/logs'
                    elif source.name in ('source-reselection.json','recipe.json'):
                        dest = 'QC/recipes'
                    elif source.parent.name == 'plots' and source.suffix in ('.pdf','.jpg'):
                        dest = 'QC/diagnostics'
                    elif source.suffix == '.png':
                        dest = 'QC/diagnostics'
                    if dest:
                        prefix = Path(raw).stem+'_'
                        for part in source.relative_to(exposure_dir).parts[:-1]:
                            if part.startswith('window-half-') or part in (
                                    'arc-only-review', 'automatic-background-retry', 'trace-padding-retry', 'red-sky'):
                                prefix += part+'_'
                        add(dest,source,wave if dest == 'wavelength_calib' else job,prefix)
                if group in ('errors','skipped'):
                    continue
                result = 'flux/'+key
                response = row.get('sensitivity') or row.get('selected_response') or {}
                graph[result] = [job]
                if science:
                    graph['classification/'+key] = [result]
                    graph['export/'+key] = [result]
                if response.get('standard_raw'):
                    standard = Path(response['standard_raw']).name
                    shared = 'response/'+standard
                    graph[shared] = ['extraction/'+standard]
                    digest = response.get('sha256')
                    version = 'sensitivity/'+standard+'@'+digest if digest else shared
                    if digest:
                        graph[version] = [shared]
                    graph[result].append(version)
                provisional = ('provisional' in str(row.get('status','')).lower()
                               or selected.get('status') == 'PROVISIONAL'
                               or row.get('wavelength_validated') is False
                               or 'rescue' in folder.relative_to(root).parts)
                product, ascii_file = product_paths(folder, row, group)
                from .wavelength_review import verified_files
                for path, digest in verified_files(row, product):
                    review = 'oxygen/'+key
                    graph[review] = [result]
                    add('wavelength_calib', path, review, Path(raw).stem+'_', digest)
                bulk = science and group == 'results' and not provisional
                if bulk:
                    from .delivery import inspect_product
                    try:
                        hdus,*_ = inspect_product(product,object_name=row.get('object'))
                        hdus.close()
                    except (ValueError,OSError,TypeError) as error:
                        record['warnings'].append(f'{key}: withheld from bulk selection ({error})')
                        bulk = False
                category = 'extraction' if bulk else 'QC/diagnostics'
                if bulk:
                    record['deliverable'].append(result)
                # Older counts exports used _1 for every exposure. Qualify those
                # diagnostics by raw ID, including their native PypeIt companions.
                prefix = Path(raw).stem+'_' if group == 'review_counts' else ''
                for path in (product, ascii_file):
                    if hashes and str(path) not in hashes:
                        raise ValueError(f'Unbound product: {path}')
                    add(category, path, result, prefix, hashes.get(str(path)))
                quality = row.get('calibration_coverage', {}).get('quality_ascii')
                if quality:
                    add(category, quality, result, prefix, hashes.get(str(quality)))
                plot = plots.get(product.name, {})
                for path, digest in plot.get('output_sha256', {}).items():
                    if Path(path).suffix.lower() in ('.pdf', '.jpg'):
                        figures.append(('extraction' if group == 'results' else category,
                                        Path(path), result, digest, Path(raw).stem))
                for name in ('native_spec1d','native_spec2d','images'):
                    if row.get(name):
                        expected = row.get(name+'_sha256') or hashes.get(row[name])
                        add('QC/pypeit', row[name], job, prefix, expected)
                if response.get('path') and Path(response['path']).is_relative_to(root):
                    src = Path(response.get('standard_raw', raw))
                    digest = response.get('sha256') or sha256(Path(response['path']))
                    owner = 'sensitivity/'+src.name+'@'+digest
                    prefix = src.stem+'_'+digest[:16]+'_'
                    name = 'flux_calib/'+prefix+Path(response['path']).name
                    if name in files and owners[name]==owner:
                        if sha256(Path(response['path'])) != digest:
                            raise ValueError('Changed response')
                    else:
                        add('flux_calib',response['path'],owner,prefix,digest)
    # A partial rerun may give a second slit the same plot basename as a
    # retained exposure. Reserve older names first and qualify only new clashes.
    for category, path, owner, digest, stem in reversed(figures):
        existing = owners.get(f'{category}/{path.name}')
        prefix = stem+'_' if existing is not None and existing != owner else ''
        add(category, path, owner, prefix, digest)
    for path in (revision/'logs').glob('*.log'):
        add('QC/logs', path, 'logs')
    for path in (revision/'observing-log.csv', revision/'reviewed-sources.json',
                 revision/'reduction/run.json', revision/'night.json', revision/'observing-log.json'):
        if path.is_file():
            add('QC/recipes' if path.name.startswith('reviewed') else 'QC/metadata', path, 'metadata')
    catalogue = root/'QC/catalogue-current.json'
    if catalogue.exists():
        for item in read(catalogue)['fields'].values():
            field = evidence(root/item['path'], item['sha256'])
            raw = Path(field['raw'])
            if saved and not raw.exists():
                record['warnings'].append(f'{raw.name}: acquisition unavailable')
            elif sha256(raw) != field['raw_sha256']:
                raise ValueError('Acquisition changed')
            owner = 'acquisition/'+raw.name
            graph[owner] = []
            add('acquisition_NEDCrossmatch', root/item['path'], owner, raw.stem+'_')
            for path, digest in field.get('figures_sha256', {}).items():
                add('acquisition_NEDCrossmatch', path, owner, raw.stem+'_', digest)
    pointer = root/'QC/redshift-current.json'
    if pointer.exists():
        from .redshift_report import load_redshifts, retained_redshifts
        from .manual_recovery_report import selected_manual_recoveries
        saved = load_redshifts(page, revision/'reduction',
                               manuals=[p for p,_ in selected_manual_recoveries(revision/'reduction')])
        earlier = [(p, m) for p,m,_ in groups if p != revision/'reduction']
        for item in retained_redshifts(page, earlier, saved).values():
            raw = Path(item['raw'])
            record['cached_ned'][raw.name] = item['ned']
            job = 'host/'+raw.name
            graph[job] = ['flux/'+raw.name] if item.get('product') else []
            add('host_search_2Dspec', item['record_path'], job, raw.stem+'_')
            if item.get('diagnostic_arrays'):
                add('host_search_2Dspec', item['diagnostic_arrays'], job, raw.stem+'_', item['diagnostic_arrays_sha256'])
            for path,digest in item.get('aperture_diagnostics', {}).items():
                add('host_search_2Dspec',path,job,raw.stem+'_',digest)
            for path, digest in item.get('figures', {}).items():
                add('host_search_2Dspec', path, job, raw.stem+'_', digest)
            review = item.get('_host_review')
            if review:
                evidence = item['host_review']
                add('host_search_2Dspec', evidence['path'], job, raw.stem+'_', evidence['sha256'])
                add('host_search_2Dspec', review['arrays'], job, raw.stem+'_', review['arrays_sha256'])
                for path, digest in review['figures'].items():
                    add('host_search_2Dspec', path, job, raw.stem+'_', digest)
    record['sources'] = {name:str(path.relative_to(root)) for name,path in files.items()}
    verify(record, files)
    return record, files


def selected_night(layout):
    """Only hand out a complete generation with its original reduction inputs."""
    from .night_publish import PENDING, _validated
    if layout.mode != 'flat' or safe_path(layout.date_root,PENDING).exists():
        raise ValueError('Expected a settled flat night')
    record = read(layout.current)
    _validated(layout.date_root,record)
    work = safe_path(layout.date_root.parent, 'development/engine-'+record['night'])
    if Path(record['worker']) != work:
        raise ValueError('Unexpected engine workspace')
    root = safe_path(work, 'runs/'+record['night']+'/efospec')
    pointer = read(safe_path(root,'nightly/current.json'))
    if pointer != dict(night=record['night'],revision=record['revision']):
        raise ValueError('Worker selection changed')
    for name,value in record['sources'].items():
        path = safe_path(root,value)
        if sha256(path) != record['files'][name]:
            raise ValueError(f'Changed selected file {name}')
    if record != read(layout.current) or (layout.date_root/PENDING).exists():
        raise ValueError('Night generation changed')
    return record


def worker_layout(run):
    """Recognize private work only when its originating night exists."""
    from .night_layout import resolve_night
    for parent in Path(run).resolve().parents:
        if parent.parent.name == 'development' and parent.name.startswith('engine-'):
            project = parent.parents[2]
            night = parent.name.removeprefix('engine-')
            if (project/'runs'/night/'QC/metadata/current.json').is_file():
                return resolve_night(project,night)
    return None
