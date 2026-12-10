"""Saved host figures for ZIPs, with earlier reductions explicitly identified."""
from pathlib import Path

from .inventory import sha256
from .retained_reductions import revision_order


def saved_host_figures(page, revision, groups):
    from .redshift_report import _read_redshift_records, evidence_inside_night
    from .redshift_refinement import apply_refinements
    from .report_display import display_figures
    from .host_origin_report import load_origin
    from .near_trace_report import load_review as near_trace_review

    selected = {}
    for folder, run in groups:
        for row in run.get('results', []):
            if row.get('raw'):
                selected.setdefault(row['raw'], (folder, row))
    records = {r['raw']: r for r in getattr(page, 'redshift_records', {}).values()
               if r['raw'] in selected}
    blocked = set(records)
    candidates = []
    pointer = page.read(page.root/'QC/redshift-current.json')
    if pointer:
        path = (page.root/pointer['path']).resolve()
        if (pointer.get('night') != page.night or not evidence_inside_night(path, page.root)
                or sha256(path) != pointer['sha256']):
            raise ValueError('Host download redshift pointer changed or belongs to another night')
        # A historical report must never acquire evidence from a later revision.
        owner = page.root/'nightly'/path.relative_to(page.root/'nightly').parts[0] if path.is_relative_to(page.root/'nightly') else None
        if owner is None or revision_order(owner) <= revision_order(revision):
            candidates.append(path)
    for previous in sorted((page.root/'nightly').glob('*'), key=revision_order, reverse=True):
        if previous.is_dir() and revision_order(previous) <= revision_order(revision):
            candidates.extend(sorted((previous/'QC').glob('redshifts-*/redshifts.json'),
                                     key=lambda p: p.stat().st_mtime_ns, reverse=True))
    for path in dict.fromkeys(candidates):
        manifest = page.read(path)
        wanted = {r['raw'] for r in manifest.get('results', [])
                  if r.get('raw') in selected and r['raw'] not in blocked}
        blocked.update(wanted)  # A newer failed/missing record must not resurrect an older fit.
        for error in manifest.get('errors', []):
            blocked.add(error.get('raw', error.get('path')))
        if not wanted:
            continue
        try:
            if manifest.get('night') != page.night or manifest.get('status') != 'complete':
                raise ValueError('host analysis is incomplete')
            parents = manifest.get('parent_run_sha256', {})
            if not parents or any(not Path(p).resolve().is_relative_to(page.root) or sha256(Path(p)) != h
                                  for p, h in parents.items()):
                raise ValueError('host analysis parent changed')
            loaded = _read_redshift_records(page, path, manifest, wanted)
            records.update({r['raw']: r for r in loaded.values()})
        except (OSError, ValueError, KeyError) as error:
            page.warnings.append('Host ZIP diagnostics unavailable: '+str(path.parent.name)+': '+str(error))
    refined = apply_refinements(page, {Path(raw).name: r for raw, r in records.items()})
    output = []
    for record in refined.values():
        folder, row = selected[record['raw']]
        if record['object'] != row['object'] or (row.get('raw_sha256') and
                record['raw_sha256'] != row['raw_sha256']):
            raise ValueError('Host download exposure identity mismatch')
        product = folder/'products'/Path(row['product']).name
        earlier = (record.get('product_sha256') != sha256(product) or
                   record.get('images_sha256') != row.get('images_sha256'))
        figures = dict(display_figures(page, 'redshift', record['record_path'], record['figures']))
        figures.update((record.get('_host_review') or {}).get('figures', {}))
        origin = load_origin(page, record)
        if origin:
            figures.update(origin['figures'])
        try:
            near = near_trace_review(page, record)
            if near:
                figures.update(display_figures(page, 'near_trace', near[0], near[1]['figures']))
        except (OSError, ValueError, KeyError) as error:
            page.warnings.append('Near-trace ZIP diagnostics unavailable: '+str(error))
        paths = []
        for name, expected in figures.items():
            if not name.endswith('.jpg'):
                continue
            path = Path(name).resolve()
            if not evidence_inside_night(path, page.root) or sha256(path) != expected:
                raise ValueError('Host ZIP figure changed or outside observing night')
            paths.append(path)
        if paths:
            output.append(dict(object=record['object'], raw=record['raw'], earlier=earlier, paths=paths,
                status=record['spectral']['status'].replace('_', ' ')))
    return output
