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
    from hashlib import sha256 as hash_bytes
    recipe_path=Path(recipe_path).resolve();payload=recipe_path.read_bytes();recipe=json.loads(payload)
    night=date.fromisoformat(recipe['night']).isoformat()
    root=Path(project_root).resolve()/'runs'/night/'efospec'
    kind=recipe['kind']
    if kind not in ('telluric','halpha'):raise ValueError('unknown diagnostic kind')
    inputs={}
    def checked_path(entry):
        path=Path(entry['path'])
        path=(recipe_path.parent/path).resolve() if not path.is_absolute() else path.resolve()
        if sha256(path)!=entry['sha256']:raise ValueError('diagnostic input hash mismatch')
        inputs[str(path)]=entry['sha256']
        return path
    def load(entry):
        path=checked_path(entry)
        with np.load(path,allow_pickle=False) as arrays:return {k:arrays[k].copy() for k in arrays.files}
    if kind=='telluric':
        from .telluric_checks import check_offsets
        if recipe['spectrum'].get('format')=='efospec-fits':
            from astropy.io import fits
            from .qa import read_flux
            from datetime import timedelta
            path=checked_path(recipe['spectrum'])
            wave,bands,header=read_flux(path)
            settings=recipe['settings']
            observed=datetime.fromisoformat(header['DATE-OBS'].replace('Z','+00:00'))
            observing_night=(observed-timedelta(hours=12)).date().isoformat()
            if (header.get('WAVEMED')!=settings['medium'] or header.get('SPECSYS')!='TOPOCENT'
                    or settings['frame']!='topocentric' or header.get('TELLURIC')!='NONE'
                    or header.get('OBJECT')!=recipe['object'] or observing_night!=night):
                raise ValueError('spectrum metadata differs from diagnostic recipe')
            with fits.open(path) as hdus:
                valid=hdus['VALID'].data[0].astype(bool)
            spectrum=dict(wave=wave,flux=bands[0],sigma=bands[3],valid=valid)
        else:
            spectrum=load(recipe['spectrum'])
        template=load(recipe['template'])
        result=check_offsets(**{k:spectrum[k] for k in ('wave','flux','sigma','valid')},
            template_wave=template['wave'],transmission=template['transmission'],**recipe['settings'])
    else:
        from .halpha_compare import compare_profiles
        if not recipe.get('reviewer') or not recipe.get('aperture_evidence'):
            raise ValueError('paired extraction reviewer and aperture evidence are required')
        # Bind reviewed provenance too; do not silently infer the host region.
        checked_path(recipe['aperture_evidence'])
        result,_=compare_profiles(*[{k:a[k] for k in ('wave','flux','sigma','valid')}
                                  for a in (load(recipe['transient']),load(recipe['host']))],**recipe['settings'])
    for path,digest in inputs.items():
        if sha256(Path(path))!=digest:raise ValueError('input changed during diagnostic')
    stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ')
    output=root/'diagnostics'/f'{kind}-{stamp}-{uuid.uuid4().hex[:6]}'
    output.mkdir(parents=True,exist_ok=False)
    from copy import deepcopy
    replay=deepcopy(recipe)
    for key in ('spectrum','template','transient','host','aperture_evidence'):
        if key in replay:
            replay[key]['path']=str(checked_path(recipe[key]))
    replay_payload=(json.dumps(replay,indent=2,allow_nan=False)+'\n').encode()
    result.update(night=night,object=recipe['object'],kind=kind,input_sha256=inputs,
                  recipe_sha256=hash_bytes(replay_payload).hexdigest(),
                  source_recipe_sha256=hash_bytes(payload).hexdigest(),parent_products_unchanged=True)
    (output/'source-recipe.json').write_bytes(payload)
    (output/'recipe.json').write_bytes(replay_payload)
    (output/'result.json').write_text(json.dumps(result,indent=2,allow_nan=False)+'\n')
    (output/'result.sha256').write_text(sha256(output/'result.json')+'\n')
    progress(f'{night} {recipe["object"]} {kind}: {result["status"]}; {output}')
    return dict(result=str(output/'result.json'),status=result['status'])


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('recipe');p.add_argument('--project-root',default=str(Path(__file__).resolve().parents[2]))
    a=p.parse_args()
    print(json.dumps(run_check(a.recipe,a.project_root),indent=2))

if __name__=='__main__':main()
