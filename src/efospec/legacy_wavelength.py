"""Opt-in IRAF arc recovery adapter; preserved ntt source is never edited.

The automatic alignment is enabled only for the two demonstrated setups.
Line-support and grism-grid checks are necessary, not scientific approval.
"""
from contextlib import contextmanager
import json
from pathlib import Path
import re
import numpy as np

RECOVERY_SETUPS = {('Gr11','Free','slit1.5'), ('Gr16','OG530','slit1.5')}


def parse_identifications(text):
    records = []
    for block in re.split(r'^begin\s+', text, flags=re.MULTILINE)[1:]:
        lines = block.splitlines()
        match = re.search(r'^\s*features\s+(\d+)\s*$', block, re.MULTILINE)
        order = re.search(r'^\s*order\s+(\d+)\s*$', block, re.MULTILINE)
        if not match or not order:
            raise ValueError('Malformed IRAF identification record')
        rows = block[match.end():].strip().splitlines()[:int(match[1])]
        features = []
        for row in rows:
            tokens = row.split()
            if 'INDEF' in tokens[:6]: continue
            if len(tokens)<6: raise ValueError('Malformed IRAF feature row')
            values = [float(t) for t in tokens[:6]]
            if not np.isfinite(values).all(): continue
            features.append(dict(pixel=values[0], fitted=values[1], reference=values[2],weight=values[5]))
        records.append(dict(section=lines[0],order=int(order[1]),features=features))
    if not records: raise ValueError('No IRAF identification records')
    # IRAF appends replacement records instead of rewriting its database.
    # Match IRAF's latest-record semantics, retaining the old attempt in its
    # separate diagnostic snapshot rather than treating it as an active fit.
    return list({record['section']:record for record in records}.values())


def check_support(records, length):
    checks = []
    for record in records:
        pixels = [r['pixel'] for r in record['features'] if r['weight']>0]
        span = float(np.ptp(pixels)/(length-1)) if pixels and length>1 else 0.
        check = dict(section=record['section'],lines=len(pixels),order=record['order'],
                     pixel_span_fraction=span)
        checks.append(check)
        if len(pixels)<record['order']+2 or span<.70:
            raise ValueError('Insufficient arc support before fitcoords: '+str(check))
    if not checks: raise ValueError('No arc support records')
    return checks


def check_grid(header, grism, *, filter_name='Free'):
    bounds = {'Gr11':(3380.,7520.,4.08), 'Gr13':(3685.,9315.,5.54), 'Gr16':(6015.,10320.,4.24)}
    if grism not in bounds: raise ValueError('Unsupported IRAF wavelength grid grism')
    low, _, nominal = bounds[grism]
    if filter_name == 'GG495':
        low = max(low,4950.)
    try:
        step = float(header['CD2_2'])
        first = float(header['CRVAL2'])+(1-float(header.get('CRPIX2',1)))*step
        last = first+(int(header['NAXIS2'])-1)*step
        # IRAF trims Gr16 to fewer rows than the native 1024-pixel detector.
        # Compare with that sampled length, not the untrimmed red endpoint.
        expected_last = low+(int(header['NAXIS2'])-1)*nominal
    except (KeyError, ValueError, TypeError) as exc:
        raise ValueError('Missing/invalid transformed arc wavelength grid') from exc
    if (not np.isfinite([first,last,step]).all() or not .7*nominal<step<1.3*nominal
            or abs(first-low)>150 or abs(last-expected_last)>150):
        raise ValueError(f'Invalid transformed arc wavelength grid: {first}, {last}, {step}')
    return dict(first_air_angstrom=first,last_air_angstrom=last,dispersion_angstrom=step)


def reidentify_parameters(parameters, setup):
    parameters = dict(parameters)
    if parameters['referenc'] == parameters['images']:
        parameters.update(shift=0.,search=0.,trace='no')
    elif tuple(setup) in RECOVERY_SETUPS:
        parameters.update(shift='INDEF',search='INDEF')
    else:
        parameters.update(shift=0.,search=0.)
    return parameters


@contextmanager
def recovery_tasks(ntt, iraf, directory):
    """Adapt task calls in one isolated process; restore all hooks on exit."""
    import os
    from astropy.io import fits
    from .inventory import sha256
    directory = Path(directory)
    directory.mkdir(exist_ok=False)
    packets = {}
    hooks = []
    def hook(task, function):
        old = task.__dict__.get('run')
        hooks.append((task,old))
        task.__dict__['run'] = function
    def setup_for(arc):
        h = fits.getheader(arc)
        return tuple(ntt.util.readkey3(h,k) for k in ('grism','filter','slit'))
    def database(arc):
        return Path('database')/('id'+Path(arc).stem)
    def save(arc):
        packet = packets[arc]
        path = directory/Path(arc).stem/'identification.json'
        path.write_text(json.dumps(packet,indent=2,allow_nan=False)+'\n')
    def record_attempt(arc, method, result):
        try:
            records = parse_identifications(database(arc).read_text())
        except (ValueError, FileNotFoundError) as exc:
            attempt = dict(method=method,status='failed',records=[],error=str(exc),iraf_output=result)
            packets[arc]['attempts'].append(attempt)
            save(arc)
            return attempt
        attempt = dict(method=method,status='recorded',records=records,iraf_output=result)
        if setup_for(arc) in RECOVERY_SETUPS:
            try:
                attempt['checks'] = check_support(records,fits.getheader(arc)['NAXIS2'])
                attempt['status'] = 'accepted'
            except ValueError as exc:
                attempt.update(status='failed',error=str(exc))
        packets[arc]['attempts'].append(attempt)
        save(arc)
        return attempt
    original_reidentify = iraf.longslit.reidentify.run
    def reidentify(*args, **kwargs):
        arc = kwargs['images']
        setup = setup_for(arc)
        if kwargs['referenc']==arc:
            return original_reidentify(*args, **reidentify_parameters(kwargs,setup))
        out = directory/Path(arc).stem
        out.mkdir(exist_ok=False)
        data,h = fits.getdata(arc,header=True)
        np.savez_compressed(out/'spectrum.npz',spectrum=np.mean(data[:,7:12],axis=1),
                            pixels=np.arange(data.shape[0])+1-float(h.get('LTV2',0)))
        packets[arc] = dict(schema_version=1,arc=arc,grism=setup[0],setup=list(setup),
            arc_sha256=sha256(Path(arc)),reference=kwargs['referenc'],
            reference_sha256=sha256(Path(kwargs['referenc'])),medium='air',unit='Angstrom',
            independent_science_validation=False,attempts=[])
        # Preserve the default attempt as a before/after diagnostic. Retry only
        # where line support fails, and only for the demonstrated optical setups.
        baseline = dict(kwargs,shift=0.,search=0.)
        result = original_reidentify(*args, **baseline)
        attempt = record_attempt(arc,'default_reference_match',result)
        if attempt['status']=='failed':
            if setup not in RECOVERY_SETUPS:
                raise ValueError(f'No supported recovery for {setup}; inspect {out}/identification.json')
            result = original_reidentify(*args, **reidentify_parameters(kwargs,setup))
            attempt = record_attempt(arc,'aligned_reference_match',result)
            if attempt['status']!='accepted':
                raise ValueError(f'Arc recovery failed: inspect {out}/identification.json')
        return result
    original_fitcoords = iraf.longslit.fitcoords.run
    def fitcoords(*args, **kwargs):
        arc = kwargs['images']+'.fits'
        if arc not in packets:
            raise ValueError('Recovery requires an archived reference; no arc identification record for '+arc)
        if setup_for(arc) in RECOVERY_SETUPS:
            records = parse_identifications(database(arc).read_text())
            try:
                packets[arc]['spatial_checks'] = check_support(records,fits.getheader(arc)['NAXIS2'])
            except ValueError as exc:
                packets[arc]['error'] = str(exc)
                raise
            finally: save(arc)
        return original_fitcoords(*args, **kwargs)
    original_resolution = ntt.util.spectraresolution2
    def resolution(arc, *args, **kwargs):
        try:
            setup = setup_for(arc)
            grid = check_grid(fits.getheader('t'+arc),setup[0],filter_name=setup[1])
            result = original_resolution(arc,*args,**kwargs)
            if not np.isfinite(result) or result<=0:
                raise ValueError('Invalid spectral resolution; inspect arc identification before continuing')
            packets[arc].update(grid=grid,resolving_power=float(result),status='complete')
            return result
        except Exception as exc:
            if arc in packets: packets[arc].update(status='failed',error=str(exc))
            raise
        finally:
            if arc in packets: save(arc)
    original_bplot = iraf.noao.onedspec.bplot.run
    def bplot(*args,**kwargs):
        return original_bplot(*args,**dict(kwargs,StdoutG=os.devnull))
    display = ntt.util.display_image
    try:
        hook(iraf.longslit.reidentify,reidentify)
        hook(iraf.longslit.fitcoords,fitcoords)
        hook(iraf.noao.onedspec.bplot,bplot)
        ntt.util.spectraresolution2 = resolution
        ntt.util.display_image = lambda *a, **k: None
        yield
    finally:
        ntt.util.spectraresolution2 = original_resolution
        ntt.util.display_image = display
        for task,old in reversed(hooks):
            if old is None: task.__dict__.pop('run',None)
            else: task.__dict__['run'] = old
