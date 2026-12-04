#!/usr/bin/env python3
"""Explicit, diagnostic-only telluric or Halpha comparison recipe."""
from pathlib import Path
import os
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from efospec.progress import supervised
from efospec.spectrum_checks import main

if __name__=='__main__':
    if not os.environ.get('EFOSPEC_TRANSCRIPT_ACTIVE'):
        raise SystemExit(supervised([sys.executable,'-u',str(Path(__file__).resolve()),*sys.argv[1:]],
                                   sys.argv[1:],project_root=Path(__file__).resolve().parents[1]))
    main()
