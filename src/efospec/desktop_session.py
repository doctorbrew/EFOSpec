"""Resolve observer-facing night folders without changing saved reductions."""
from dataclasses import dataclass
import json
from pathlib import Path


@dataclass(frozen=True)
class DesktopSession:
    selected: Path
    run: Path
    night: str
    reviews: tuple
    manifest: dict
    warnings: tuple = ()
    generation: str | None = None
    origins: dict | None = None
    snapshot: str | None = None
    review_origins: dict | None = None

    def review_run(self, raw):
        """Review packets and failed attempts belong to their own parent reduction."""
        return (self.review_origins or {}).get(Path(raw).name, self.source_run(raw))

    def source_run(self,raw):
        return (self.origins or {}).get(Path(raw).name,self.run)

    def check_generation(self):
        if self.snapshot and resolve_session(self.selected).snapshot != self.snapshot:
            raise ValueError('Night selection changed. Reopen this date.')
        if self.generation:
            from .night_layout import resolve_night
            from .night_records import selected_night
            layout = resolve_night(self.selected.parents[1],self.night)
            if selected_night(layout)['generation'] != self.generation:
                raise ValueError('Night generation changed. Reopen this date.')


def resolve_session(path):
    """Accept a run, dated workflow folder, processing revision or review packet.

    Automatic discovery only includes QC packets bound to the resolved run.
    A current-revision pointer must stay inside its nightly directory.
    """
    selected = Path(path).expanduser().resolve()
    if (selected/'QC/metadata/current.json').is_file() and not (selected/'QC').is_symlink():
        from .night_layout import resolve_night
        from .night_records import selected_night
        from .paths import efospec_root
        from dataclasses import replace
        current = selected_night(resolve_night(selected.parents[1],selected.name))
        session = resolve_session(efospec_root(current['worker'],selected.name)/'nightly'/current['revision'])
        from .retained_reductions import GROUPS,raw_key
        from .inventory import sha256
        origins, runs, reviews = {}, {}, []
        manifest = dict(session.manifest,**{k:[] for k in GROUPS})
        for raw in current['raw']:
            entry = current['artifacts']['extraction/'+raw]
            source = Path(entry['source'])
            source.resolve().relative_to(efospec_root(current['worker'],selected.name))
            if source not in runs:
                if sha256(source/'run.json') != entry['run_sha256']:
                    raise ValueError('Selected reduction changed')
                runs[source] = resolve_session(source)
            origins[raw] = source
        for source,part in runs.items():
            for group in GROUPS:
                manifest[group].extend(row for row in part.manifest.get(group,[])
                    if origins.get(Path(raw_key(row)).name)==source)
            reviews.extend(p for p in part.reviews if origins.get(json.loads(p.read_text())['raw_name'])==source)
        return replace(session,selected=selected,generation=current['generation'],manifest=manifest,
                       reviews=tuple(reviews),origins=origins)
    revision = None
    packet = selected if selected.name == 'review.json' and selected.is_file() else None
    if packet:
        review = json.loads(packet.read_text())
        run = Path(review['parent_run']).resolve()
    else:
        root = selected.parent if selected.name == 'run.json' and selected.is_file() else selected
        if (root/'run.json').is_file():
            run = root
        elif (root/'reduction/run.json').is_file():
            run = root/'reduction'
        else:
            for name in ('efospec', 'efosc'):
                if (root/name/'nightly/current.json').is_file():
                    root = root/name
                    break
            nightly = root/'nightly' if (root/'nightly/current.json').is_file() else root
            pointer = json.loads((nightly/'current.json').read_text())
            revision = (nightly/pointer['revision']).resolve()
            if revision.parent != nightly.resolve():
                raise ValueError('The current revision must be inside this night folder.')
            record = json.loads((revision/'night.json').read_text())
            if record['night'] != pointer['night']:
                raise ValueError('The current revision belongs to a different observing night.')
            run = revision/'reduction'
    run = run.resolve()
    manifest = json.loads((run/'run.json').read_text())
    if not isinstance(manifest.get('results'), list) or not isinstance(manifest.get('errors'), list):
        raise ValueError('Select a reduction run or a dated workflow folder with a run.json record.')
    night = Path(manifest.get('input_dir', '')).name or run.name
    candidates = [packet] if packet else sorted({
        *list((run/'QC').glob('*/review.json')),
        *list((run.parent/'QC').glob('*/review.json')),
    })
    reviews = [];warnings = []
    for candidate in candidates:
        try:
            info = json.loads(candidate.read_text())
            if not isinstance(info.get('raw_name'),str):raise ValueError('missing raw exposure name')
            if Path(info['parent_run']).resolve() == run:reviews.append(candidate)
        except (OSError,ValueError,KeyError,TypeError,AttributeError) as exc:
            if packet:raise ValueError('Invalid source-review packet: '+str(exc)) from exc
            warnings.append(f'Skipped unreadable QC packet {candidate.parent.name}: {exc}')
    session = DesktopSession(selected, run, night, tuple(reviews), manifest,tuple(warnings))
    if revision and (revision/'report-products.json').is_file():
        return _report_session(session, revision)
    return session


def _report_session(session, revision):
    """Use exactly the historical report selection, keeping each original run."""
    from dataclasses import replace
    from .inventory import sha256
    from .retained_reductions import GROUPS, raw_key, saved_groups, product_paths
    from types import SimpleNamespace

    root = revision.parents[1]
    page = SimpleNamespace(root=root, read=lambda path: json.loads(path.read_text()))
    manifest = dict(session.manifest, **{key: [] for key in GROUPS})
    origins, review_origins, reviews = {}, {}, []
    parts = []
    frames = {f['path']: f for f in page.read(revision/'observing-log.json')['frames']}
    for folder, group, checks in saved_groups(page, revision, session.manifest):
        parts.append(resolve_session(folder))
        for key in GROUPS:
            for row in group[key]:
                raw = raw_key(row)
                name = Path(raw).name
                # An adopted flux backup can coexist with its parent's counts and
                # error. Only one origin per raw is safe within either workflow.
                mapping = origins if key == 'results' else review_origins
                if mapping.setdefault(name, folder) != folder:
                    raise ValueError(f'Conflicting {key} report entries for {name}')
                if key in ('results', 'review_counts'):
                    expected = frames.get(raw, {}).get('sha256')
                    if not expected or row.get('raw_sha256', expected) != expected or sha256(Path(raw)) != expected:
                        raise ValueError(f'Raw exposure differs from observing log: {name}')
                    for path in product_paths(folder, row, key):
                        path.resolve().relative_to(root)
                        if sha256(path) != checks.get(str(path)):
                            raise ValueError(f'Changed or unverified report product: {path.name}')
                manifest[key].append(row)
    # Prefer the displayed flux result regardless of report group order.
    origins = {**review_origins, **origins}
    for part in parts:
        for packet in part.reviews:
            name = page.read(packet)['raw_name']
            if review_origins.get(name, origins.get(name)) == part.run:
                reviews.append(packet)
    return replace(session, manifest=manifest, origins=origins, review_origins=review_origins, reviews=tuple(reviews),
                   snapshot=sha256(revision/'report-products.json'))
