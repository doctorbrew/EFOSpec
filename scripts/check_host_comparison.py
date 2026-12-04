#!/usr/bin/env python3
"""Replay the host-feature check from one saved same-night redshift record."""
from pathlib import Path
import argparse
import json
import os
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))


def main():
    import numpy as np
    from efospec.paths import efospec_root
    from efospec.inventory import sha256
    from efospec.host_redshift import extract_2d_line_spectrum
    from efospec.host_comparison import run_comparison
    from efospec.redshift_report import evidence_inside_night
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('night')
    parser.add_argument('--record',required=True,type=Path)
    args=parser.parse_args()
    root=efospec_root(Path(__file__).resolve().parents[1],args.night)
    if not evidence_inside_night(args.record,root):
        raise ValueError('Record must be in the requested night QC revision')
    record=json.loads(args.record.read_text())
    for key in ('raw','product','images'):
        if sha256(Path(record[key]))!=record[key+'_sha256']:
            raise ValueError('Saved input changed: '+key)
    with np.load(record['images']) as packet:
        arrays={k:packet[k].copy() for k in packet.files}
    if record.get('evidence_kind')=='review_counts':
        arrays['spatial_origin']=int(arrays['raw_x_origin'])-99
    extracted=extract_2d_line_spectrum(arrays)
    fwhm=record['spectral']['method_parameters']['nominal_fwhm_angstrom']
    result=run_comparison(root,args.night,record,arrays,extracted,fwhm)
    print(json.dumps(result,indent=2))
    if result['status']=='failed':
        raise SystemExit(1)


if __name__=='__main__':
    if not os.environ.get('EFOSPEC_TRANSCRIPT_ACTIVE'):
        from efospec.progress import supervised
        raise SystemExit(supervised([sys.executable,'-u',str(Path(__file__).resolve()),*sys.argv[1:]],
            sys.argv[1:],project_root=Path(__file__).resolve().parents[1]))
    main()
