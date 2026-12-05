"""Reduce one night with guarded IRAF arc alignment, preserving the legacy baseline.

Run with the dedicated PESSTO Python. Figures use --plot-python from EFOSpec.
Creates a fresh runs/DATE/pyraf/arc-recovery-* revision; never edits raw files.
"""
import argparse
from datetime import date, datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))


def digest(path):
    value = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024*1024),b''):
            value.update(block)
    return value.hexdigest()


def worker(work):
    os.chdir(work)
    sys.path.insert(0,str(ROOT/'trunk/src'))
    import ntt
    if Path(ntt.__file__).resolve()!=ROOT/'trunk/src/ntt/__init__.py':
        raise RuntimeError('Recovery must use the preserved repository baseline')
    from pyraf import iraf
    for package in ('noao','imred','ccdred','twodspec','longslit','specred','onedspec'):
        getattr(iraf,package)(_doprint=0,Stdout=0)
    from efospec.legacy_wavelength import recovery_tasks
    with recovery_tasks(ntt,iraf,Path('wavelength-diagnostics')):
        sys.argv=[str(ROOT/'trunk/bin/PESSTOEFOSC2dSPEC'),'inputs.list']
        runpy.run_path(sys.argv[0],run_name='__main__')


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('night',nargs='?')
    parser.add_argument('--source',type=Path,help='Raw directory (default: data/DATE)')
    parser.add_argument('--inputs',type=Path,help='Optional list of basenames in the raw directory')
    parser.add_argument('--plot-python',help='EFOSpec Python with house plotting dependencies')
    parser.add_argument('--worker',type=Path,help=argparse.SUPPRESS)
    args=parser.parse_args(argv)
    if args.worker:
        worker(args.worker.resolve())
        return 0
    try:
        if date.fromisoformat(args.night).isoformat()!=args.night: raise ValueError
    except (ValueError,TypeError): parser.error('Specify one observing date, YYYY-MM-DD')
    if not args.plot_python: parser.error('--plot-python is required for saved calibration figures')
    from astropy.io import fits
    source=(args.source or ROOT/'data'/args.night).resolve()
    if args.inputs:
        names=[line.strip() for line in args.inputs.read_text().splitlines() if line.strip()]
        if any(Path(name).name!=name for name in names):
            parser.error('--inputs must contain basenames only')
        frames=[source/name for name in names]
    else:
        frames=[]
        for path in sorted(source.glob('EFOSC*.fits')):
            h=fits.getheader(path)
            if ((h.get('NAXIS1'),h.get('NAXIS2'))==(1030,1030)
                    and (h.get('ESO DPR TECH')=='SPECTRUM' or h.get('EXPTIME')==0)):
                frames.append(path)
    if not frames or len({p.name for p in frames})!=len(frames):
        parser.error('Need unique raw inputs')
    if any(not p.is_file() or p.resolve().parent!=source for p in frames):
        parser.error('Every input must exist inside the selected raw directory')
    stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ')
    work=ROOT/'runs'/args.night/'pyraf'/f'arc-recovery-{stamp}'
    work.mkdir(parents=True,exist_ok=False)
    manifest=dict(observing_date=args.night,status='running',scientific_status='EXPERIMENTAL',
        independent_science_validation=False,python=sys.executable,
        inputs={str(p):digest(p) for p in frames},products={},plot_errors=[])
    sources=[Path(__file__),ROOT/'src/efospec/legacy_wavelength.py',ROOT/'src/efospec/arc_diagnostics.py']
    baseline=list((ROOT/'trunk/src/ntt').glob('*.py'))+[ROOT/'trunk/bin/PESSTOEFOSC2dSPEC']
    manifest['baseline_sha256']={str(p):digest(p) for p in baseline}
    (work/'source').mkdir()
    for path in sources: shutil.copy2(path,work/'source'/path.name)
    manifest['adapter_sha256']={str(p):digest(p) for p in sources}
    def save():
        (work/'recovery.json').write_text(json.dumps(manifest,indent=2,allow_nan=False)+'\n')
    save()
    for path in frames: shutil.copy2(path,work/path.name)
    (work/'inputs.list').write_text('\n'.join(p.name for p in frames)+'\n')
    env=dict(os.environ,PYRAF_NO_DISPLAY='1',PYRAF_CLCACHE_PATH=str(work/'clcache'),
             MPLBACKEND='Agg',PYTHONUNBUFFERED='1')
    env.setdefault('iraf','/usr/local/lib/iraf/')
    print(f'Reduction and diagnostics: {work}',flush=True)
    with (work/'reduction.log').open('w') as log:
        result=subprocess.run([sys.executable,str(Path(__file__).resolve()),'--worker',str(work)],
                              cwd=work,env=env,stdout=log,stderr=subprocess.STDOUT)
    manifest['returncode']=result.returncode
    from efospec.inventory import sha256
    for packet in sorted((work/'wavelength-diagnostics').glob('*/identification.json')):
        command=[args.plot_python,'-c',
            'import sys; sys.path.insert(0,sys.argv[1]); from efospec.arc_diagnostics import plot_legacy_arc; '
            'plot_legacy_arc(sys.argv[2],sys.argv[3])',str(ROOT/'src'),str(packet),str(packet.parent)]
        with (packet.parent/'plot.log').open('w') as log:
            plotted=subprocess.run(command,env=env,stdout=log,stderr=subprocess.STDOUT)
        if plotted.returncode:
            manifest['plot_errors'].append(str(packet.parent/'plot.log'))
    import numpy as np
    invalid=[]
    for path in sorted(work.glob('t*.fits')):
        data,h=fits.getdata(path,header=True)
        # Only transformed science/standard products, not intermediate sky/arc files.
        if 'SPEC_RES' not in h: continue
        good=bool(np.isfinite(h['SPEC_RES']) and h['SPEC_RES']>0 and np.isfinite(data).all())
        manifest['products'][path.name]=dict(sha256=sha256(path),resolving_power=float(h['SPEC_RES']),finite=good)
        if not good: invalid.append(path.name)
    manifest['changed_inputs']=[p for p,h in manifest['inputs'].items() if digest(p)!=h]
    manifest['changed_baseline']=[p for p,h in manifest['baseline_sha256'].items() if digest(p)!=h]
    manifest['changed_adapter']=[p for p,h in manifest['adapter_sha256'].items() if digest(p)!=h]
    manifest['status']='complete' if (result.returncode==0 and manifest['products'] and not invalid
        and not manifest['changed_inputs'] and not manifest['changed_baseline']
        and not manifest['changed_adapter'] and not manifest['plot_errors']) else 'failed'
    save()
    print(f"{manifest['status']}: {len(manifest['products'])} 2D products; see {work/'recovery.json'}")
    return int(manifest['status']!='complete')


if __name__=='__main__':
    raise SystemExit(main())
