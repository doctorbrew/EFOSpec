#!/usr/bin/env python3
"""Apply the Halpha+[N II] alternative to one unchanged saved exposure."""
from pathlib import Path
import sys,os,argparse
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))

def main():
    from efospec.paths import efospec_root
    from efospec.redshift_refinement import refine_record
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('night');p.add_argument('--record',required=True,type=Path)
    a=p.parse_args();root=efospec_root(Path(__file__).resolve().parents[1],a.night)
    print(refine_record(root,a.night,a.record))

if __name__=='__main__':
    if not os.environ.get('EFOSPEC_TRANSCRIPT_ACTIVE'):
        from efospec.progress import supervised
        raise SystemExit(supervised([sys.executable,'-u',str(Path(__file__).resolve()),*sys.argv[1:]],sys.argv[1:],project_root=Path(__file__).resolve().parents[1]))
    main()
