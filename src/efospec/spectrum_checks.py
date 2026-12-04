"""Run explicit hash-bound diagnostic recipes without changing parent spectra."""
import argparse
from datetime import datetime, timezone, date
import json
from pathlib import Path
import uuid
import numpy as np
from .inventory import sha256
from .progress import progress


def run_check(recipe_path, project_root):
    recipe_path=Path(recipe_path).resolve();recipe=json.loads(recipe_path.read_text())
    night=date.fromisoformat(recipe['night']).isoformat()
    root=Path(project_root).resolve()/'runs'/night/'efospec'
    kind=recipe['kind']
    if kind not in ('telluric','halpha'):raise ValueError('unknown diagnostic kind')
    inputs={}
    def load(entry):
        path=Path(entry['path']).resolve()
        if sha256(path)!=entry['sha256']:raise ValueError('diagnostic input hash mismatch')
        inputs[str(path)]=entry['sha256']
        with np.load(path,allow_pickle=False) as arrays:return {k:arrays[k].copy() for k in arrays.files}
    if kind=='telluric':
        from .telluric_checks import check_offsets
        spectrum=load(recipe['spectrum']);template=load(recipe['template'])
        result=check_offsets(**{k:spectrum[k] for k in ('wave','flux','sigma','valid')},
            template_wave=template['wave'],transmission=template['transmission'],**recipe['settings'])
    else:
        from .halpha_compare import compare_profiles
        if not recipe.get('reviewer') or not recipe.get('aperture_evidence'):
            raise ValueError('paired extraction reviewer and aperture evidence are required')
        # Bind reviewed provenance too; do not silently infer the host region.
        evidence=recipe['aperture_evidence'];path=Path(evidence['path']).resolve()
        if sha256(path)!=evidence['sha256']:raise ValueError('aperture evidence changed')
        inputs[str(path)]=evidence['sha256']
        result,_=compare_profiles(*[{k:a[k] for k in ('wave','flux','sigma','valid')}
                                  for a in (load(recipe['transient']),load(recipe['host']))],**recipe['settings'])
    for path,digest in inputs.items():
        if sha256(Path(path))!=digest:raise ValueError('input changed during diagnostic')
    stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ')
    output=root/'diagnostics'/f'{kind}-{stamp}-{uuid.uuid4().hex[:6]}'
    output.mkdir(parents=True,exist_ok=False)
    result.update(night=night,object=recipe['object'],kind=kind,input_sha256=inputs,
                  recipe_sha256=sha256(recipe_path),parent_products_unchanged=True)
    (output/'recipe.json').write_bytes(recipe_path.read_bytes())
    (output/'result.json').write_text(json.dumps(result,indent=2,allow_nan=False)+'\n')
    progress(f'{night} {recipe["object"]} {kind}: {result["status"]}; {output}')
    return dict(result=str(output/'result.json'),status=result['status'])


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('recipe');p.add_argument('--project-root',default=str(Path(__file__).resolve().parents[2]))
    a=p.parse_args()
    print(json.dumps(run_check(a.recipe,a.project_root),indent=2))

if __name__=='__main__':main()
