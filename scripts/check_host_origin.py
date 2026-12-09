#!/usr/bin/env python3
"""Check line/continuum spatial coincidence for one saved exposure; no reduction."""
import argparse
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'src'))


def main():
    from efospec.host_origin_run import check_record
    from efospec.paths import efospec_root
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('night')
    parser.add_argument('--record', type=Path, required=True)
    parser.add_argument('--update-report', action='store_true', help='Select this new diagnostic and rebuild the same-night report')
    args = parser.parse_args()
    entry = check_record(efospec_root(ROOT, args.night), args.night, args.record, update_report=args.update_report)
    print(json.dumps(entry, indent=2), flush=True)
    if args.update_report:
        from efospec.epoch_report import build_epoch_page
        build_epoch_page(args.night, project_root=ROOT)
    return 1 if entry['status'] == 'failed' else 0


if __name__ == '__main__':
    if not os.environ.get('EFOSPEC_TRANSCRIPT_ACTIVE'):
        from efospec.progress import supervised
        raise SystemExit(supervised([sys.executable, '-u', str(Path(__file__).resolve()), *sys.argv[1:]], sys.argv[1:], project_root=ROOT))
    raise SystemExit(main())
