"""Persist the existing native PypeIt CR decision before finding sources."""
import json
from pathlib import Path
import numpy as np
from .inventory import sha256
from .progress import progress


def save_cosmic_evidence(image, frame, parameters, directory):
    import pypeit
    directory=Path(directory);directory.mkdir(parents=True,exist_ok=True)
    if not parameters['mask_cr']:
        raise ValueError('native science processing requires cosmic-ray masking before tracing')
    mask=np.asarray(image.fullmask.flagged(flag='CR'),dtype=bool)
    bad=np.asarray(image.fullmask.flagged(),dtype=bool)
    if mask.shape!=image.image.shape or np.any(mask & ~bad):
        raise ValueError('cosmic-ray mask was not propagated to the extraction bad-pixel mask')
    raw=Path(frame['path'])
    if sha256(raw)!=frame['sha256']:raise ValueError('raw exposure changed before CR evidence save')
    path=directory/'cosmic-mask.npz'
    with path.open('xb') as stream:
        np.savez_compressed(stream,cosmic_mask=mask,bad_pixels=bad,
                            calibrated_image=image.image,ivar=image.ivar)
    settings={k:parameters[k] for k in ('mask_cr','lamaxiter','grow','rmcompact','sigclip','sigfrac','objlim')}
    record=dict(schema='efospec-cosmic-mask/1',raw=str(raw),raw_sha256=frame['sha256'],
        algorithm='PypeIt native image processing',pypeit_version=pypeit.__version__,
        parameters=settings,stage='before_source_finding',flagged_pixels=int(mask.sum()),
        total_pixels=int(mask.size),mask_file=str(path),mask_sha256=sha256(path),
        extraction_policy='Exclude flagged pixels; calibrated image not interpolated by EFOSpec',
        validation='mask_propagation_checked; real-data scientific acceptance pending')
    with (directory/'cosmic-mask.json').open('x') as stream:
        json.dump(record,stream,indent=2,allow_nan=False)
    progress(f"Cosmic-ray mask: {mask.sum()}/{mask.size} pixels before tracing; {path}")
    return record
