"""Immutable per-exposure redshift refinements of unchanged displayed spectra."""
from pathlib import Path
import json
from datetime import datetime,timezone
from .inventory import sha256


def apply_refinements(page, records):
    pointer=page.root/'QC/redshift-refinements.json'
    if not pointer.exists():return records
    saved=json.loads(pointer.read_text())
    if saved['night']!=page.night:raise ValueError('Refinement night mismatch')
    result=dict(records)
    for raw,entry in saved['records'].items():
        previous=result.get(raw)
        if not previous:continue
        # A newer reduction or redshift attempt takes precedence.
        if sha256(Path(previous['record_path']))!=entry['parent_sha256']:continue
        path=(page.root/entry['path']).resolve()
        if not path.is_relative_to(page.root/'QC/redshift-refinements') or sha256(path)!=entry['sha256']:
            raise ValueError('Refinement record changed')
        record=json.loads(path.read_text())
        for key in ('raw','product','images','diagnostic_arrays'):
            if record[key]!=previous[key] or record[key+'_sha256']!=previous[key+'_sha256'] or sha256(Path(record[key]))!=record[key+'_sha256']:
                raise ValueError('Refinement input mismatch: '+key)
        for p,digest in record['figures'].items():
            if sha256(Path(p))!=digest:raise ValueError('Refinement figure changed')
        record['record_path']=str(path)
        if 'retained_from' in previous:record['retained_from']=previous['retained_from']
        result[raw]=record
    return result


def refine_record(root,night,path):
    import numpy as np
    from astropy.io import fits
    from .halpha_redshift import add_complex_candidate
    from .redshift_run import heliocentric
    from .redshift_plots import plot_redshift
    from .redshift_report import evidence_inside_night
    from .progress import progress
    root=Path(root).resolve();path=Path(path).resolve()
    if root.parent.name!=night or not evidence_inside_night(path,root):
        raise ValueError('Refinement must belong to requested observing date')
    record=json.loads(path.read_text())
    for key in ('raw','product','images','diagnostic_arrays'):
        if sha256(Path(record[key]))!=record[key+'_sha256']:raise ValueError('Changed input: '+key)
    directory=root/'QC/redshift-refinements'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ')
    directory.mkdir(parents=True,exist_ok=False)
    with np.load(record['diagnostic_arrays']) as a:extracted=dict(a)
    spectral=record['spectral'];fwhm=spectral['method_parameters']['nominal_fwhm_angstrom']
    progress(record['object']+': fitting Halpha+[N II] redshift with 3:1 ratio and 2D evidence gate')
    spectral=add_complex_candidate(spectral,extracted,fwhm)
    if spectral.get('method')=='halpha_nii_complex':
        spectral.update(heliocentric(spectral['z'],fits.getheader(record['raw']),spectral['solutions'][0]['z_error']))
        spectral['status']='candidate' if spectral['wavelength_validated'] else 'provisional_wavelength'
    record['spectral']=spectral
    record['refinement_parent']=dict(path=str(path),sha256=sha256(path))
    record['refinement_code_sha256']={str(Path(__file__).with_name(p)):sha256(Path(__file__).with_name(p))
        for p in ('halpha_redshift.py','host_comparison.py','host_redshift.py','redshift_refinement.py',
                  'redshift_run.py','redshift_plots.py','host_comparison_plots.py')}
    record['figures']=plot_redshift(record,extracted,directory)
    for key in ('raw','product','images','diagnostic_arrays'):
        if sha256(Path(record[key]))!=record[key+'_sha256']:raise ValueError('Input changed during fit: '+key)
    output=directory/'redshift.json';output.write_text(json.dumps(record,indent=2,allow_nan=False)+'\n')
    pointer=root/'QC/redshift-refinements.json'
    saved=json.loads(pointer.read_text()) if pointer.exists() else dict(night=night,records={})
    if saved['night']!=night:raise ValueError('Refinement pointer night mismatch')
    saved['records'][Path(record['raw']).name]=dict(path=str(output.relative_to(root)),sha256=sha256(output),parent_sha256=sha256(path))
    temporary=directory/'pointer.json';temporary.write_text(json.dumps(saved,indent=2)+'\n');temporary.replace(pointer)
    progress(record['object']+': '+spectral['status']+'; heliocentric z='+str(spectral.get('z_heliocentric'))+'; saved '+str(output))
    return output
