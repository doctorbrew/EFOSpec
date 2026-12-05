#!/usr/bin/env python3
"""Rebuild a date's self-contained report without rerunning reduction or plots."""
from pathlib import Path
import sys
import os

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'src'))
from efospec.epoch_report import main

if __name__ == '__main__':
    if not os.environ.get('EFOSPEC_TRANSCRIPT_ACTIVE'):
        from efospec.progress import supervised
        raise SystemExit(supervised([sys.executable, '-u', str(Path(__file__).resolve()), *sys.argv[1:]],
                                   sys.argv[1:], project_root=Path(__file__).resolve().parents[1]))
    main()
