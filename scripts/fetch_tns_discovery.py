#!/usr/bin/env python3
"""Fetch TNS discovery dates and credited surveys for one observing night."""
import argparse
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'src'))
from efospec.tns_discovery import fetch_discovery

if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('night')
    parser.add_argument('--project-root', default=str(Path(__file__).resolve().parents[1]))
    args=parser.parse_args()
    fetch_discovery(args.night, args.project_root)
