"""Refresh a registered local nightly handover after saved Spectypus work."""
import argparse
import json
from pathlib import Path
import sys

from .slack_report import connect_campaign, sharing_data, write_snapshot


def register_refresh(page, revision, groups, binding):
    path = page.root/'classifications/refresh.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    record = dict(schema='efospec-local-refresh/1', night=page.night,
                  generation=getattr(page,'generation',None),
                  python=sys.executable, revision=str(revision.resolve()), binding=binding,
                  groups=[str(folder.resolve()) for folder, _ in groups])
    path.write_text(json.dumps(record, indent=2)+'\n')


def refresh(root, campaign):
    from .epoch_report import EpochPage
    root = Path(root).resolve()
    from .night_layout import resolve_night
    from .night_records import selected_night, worker_layout
    from .paths import efospec_root
    layout = (resolve_night(root.parents[1],root.name)
              if (root/'QC/metadata/current.json').is_file() else worker_layout(root))
    if layout:
        selected = selected_night(layout)
        root = efospec_root(selected['worker'],selected['night'])
    page = EpochPage(root)
    record = json.loads((root/'classifications/refresh.json').read_text())
    if record.get('schema') != 'efospec-local-refresh/1' or record.get('night') != page.night:
        raise ValueError('invalid local refresh registration')
    if layout:
        if record.get('generation') != selected['generation']:
            raise ValueError('Classification generation changed')
        page.generation = selected['generation']
        page.science_selection = selected.get('science_selection',page.generation)
    revision = Path(record['revision']).resolve()
    revision.relative_to(root)
    pointer = json.loads((root/'nightly/current.json').read_text())
    if revision != (root/'nightly'/pointer['revision']).resolve():
        raise ValueError('selected reduction changed; rebuild the nightly log first')
    groups = []
    for value in record['groups']:
        folder = Path(value).resolve()
        folder.relative_to(root)
        groups.append((folder, json.loads((folder/'run.json').read_text())))
    # Check the displayed reduction before registering any new classification.
    data = sharing_data(page, revision, groups)
    if data['binding'] != record['binding']:
        raise ValueError('displayed spectra changed; rebuild the nightly log first')
    connect_campaign(root, page.night, campaign)
    data = sharing_data(page, revision, groups, output_dir=root)
    write_snapshot(root, data)
    if layout:
        from .night_workflow import run_flat
        run_flat(layout.date_root.parents[1], page.night, stage='report',options={})
    return dict(night=page.night, status='updated', warnings=data['warnings'],
                snapshot=str(root/'spectypus-refresh.json'))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True, type=Path)
    parser.add_argument('--campaign', required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(refresh(args.root, args.campaign)))


if __name__ == '__main__':
    main()
