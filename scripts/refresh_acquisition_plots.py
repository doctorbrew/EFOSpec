#!/usr/bin/env python3
"""Restyle one night's saved catalogue images; no queries, solving or reduction."""
import argparse
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import os

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'src'))
from efospec.inventory import sha256
from efospec.paths import efospec_root


def refresh(night, project_root):
    from astropy.io import fits
    from efospec.catalogue_plots import plot_catalogue_field
    from efospec.native_calibration import save_json
    root = efospec_root(project_root, night).resolve()
    pointer = root/'QC/catalogue-current.json'
    original = pointer.read_bytes()
    current = json.loads(original)
    if current['night'] != night:raise ValueError('catalogue night mismatch')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ')
    output = root/'QC'/('catalogue-display-'+stamp)
    output.mkdir(parents=True, exist_ok=False)
    (output/'previous-pointer.json').write_bytes(original)
    updated = deepcopy(current)
    protected = {str(pointer):sha256(pointer)}
    changed = []
    for raw, item in current['fields'].items():
        path = (root/item['path']).resolve();path.relative_to(root)
        if sha256(path) != item['sha256']:raise ValueError('saved field changed')
        protected[str(path)] = sha256(path)
        field = json.loads(path.read_text())
        if field['status']=='failed':continue
        parent = field
        visited = {path}
        while parent.get('display_parent_record'):
            provenance = parent['display_parent_record']
            ancestor = Path(provenance['path']).resolve();ancestor.relative_to(root)
            if ancestor in visited:raise ValueError('cyclic display provenance')
            visited.add(ancestor)
            if sha256(ancestor)!=provenance['sha256']:raise ValueError('display parent changed')
            protected[str(ancestor)] = provenance['sha256']
            parent = json.loads(ancestor.read_text())
        if parent.get('candidate_selection'):
            field['candidate_selection'] = deepcopy(parent['candidate_selection'])
        for filename, digest in [(field['raw'],field['raw_sha256']),
                                  *field['figures_sha256'].items(),
                                  (field['preview'],field['preview_sha256']),
                                  *((r['path'],r['sha256']) for r in field['science_raws'])]:
            if sha256(Path(filename))!=digest:raise ValueError('saved input changed: '+filename)
            protected[filename]=digest
        directory=output/Path(raw).stem;directory.mkdir()
        print(f'[{night}] Acquisition {field["object"]}: {Path(raw).name}',flush=True)
        field['display_parent_record']={'path':str(path),'sha256':item['sha256']}
        plot_catalogue_field(fits.getdata(field['raw']),field,directory)
        field['figures_sha256']={str(p):sha256(p) for p in directory.glob('FitQC_*') if p.suffix in ('.pdf','.jpg')}
        field['preview']=str(directory/'catalogues.png')
        field['preview_sha256']=sha256(Path(field['preview']))
        record=directory/'field.json';save_json(record,field)
        updated['fields'][raw]=dict(item,path=str(record.relative_to(root)),sha256=sha256(record))
        changed.append(str(record))
    if any(sha256(Path(p))!=digest for p,digest in protected.items()):
        raise ValueError('input or catalogue pointer changed during display refresh')
    save_json(output/'verification.json',dict(night=night,fields=changed,protected_sha256=protected,
        protected_inputs_unchanged=True,method='display_only_saved_acquisition_pixels',
        plot_source_sha256=sha256(Path(__file__).resolve().parents[1]/'src/efospec/catalogue_plots.py')))
    temporary=output/'new-pointer.json';save_json(temporary,updated)
    save_json(pointer,updated)
    print(f'[{night}] Saved {len(changed)} acquisition displays: {output}',flush=True)


if __name__=='__main__':
    if not os.environ.get('EFOSPEC_TRANSCRIPT_ACTIVE'):
        from efospec.progress import supervised
        raise SystemExit(supervised([sys.executable,'-u',str(Path(__file__).resolve()),*sys.argv[1:]],
                                   sys.argv[1:],project_root=Path(__file__).resolve().parents[1]))
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('night')
    parser.add_argument('--project-root',default=str(Path(__file__).resolve().parents[1]))
    args=parser.parse_args()
    refresh(args.night,args.project_root)
