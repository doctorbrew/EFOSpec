#!/usr/bin/env python3
"""Additive 2026-12-07 AT2026aifq spatial/aperture review.

Uses the explicitly supplied previous analysis adapter and EFOSpec's native
boxcar backend. No reduction, new sky fit, report rebuild or accepted-product write.
Run with the dedicated EFOSpec Python. Every invocation creates a new revision.
"""
import argparse
from datetime import datetime, timezone
import importlib.util
import json
from pathlib import Path
import shutil
import sys

import numpy as np
from astropy.io import fits

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO/'src'), str(REPO)]
from efospec.host_spatial import line_profile
from efospec.nearby_light import extract_aperture
from efospec.native_flux import response_factor


def spatial(a, arrays, models, out, tag):
    data = arrays['data']-arrays['sky']; wave = arrays['waveair']
    good = ((arrays['mask']==0) & ~arrays['processed_bad_pixels']
            & arrays['sky_valid_rows'][:, None])
    var = np.divide(1., arrays['ivar'], out=np.full_like(data, np.nan), where=arrays['ivar']>0)
    trace = arrays['trace']; cols = np.arange(data.shape[1])
    rowwave = np.array([np.interp(t, cols, w) for t,w in zip(trace,wave)])
    exclusions = []
    for group in ['Hb','OIII','HaNII']:
        sigma = max(m['effective_sigma_km_s'] for m in models[group])
        velocity = max(abs(m['velocity_km_s']) for m in models[group])
        for line in a.CONFIG[group]['lines']:
            center = a.REST[line]*(1+a.Z)
            exclusions.append((center, center*(3.5*sigma+velocity)/a.sm.C+2.))
    summaries = []; plots = {}
    for line in ['Hb','OIII5007','Ha']:
        center = a.REST[line]*(1+a.Z)
        rows = np.flatnonzero(abs(rowwave-center)<116)
        origin = np.median(trace[abs(rowwave-center)<20])
        cc = np.arange(int(origin)-27, int(origin)+28)
        ix = np.ix_(rows,cc); x = cc-origin
        for outer in [90.,110.]:
            for half in [12.,16.,20.]:
                result = line_profile(data[ix], wave[ix], var[ix], good[ix], center=center,
                                      sideband_inner=25., sideband_outer=outer,
                                      line_halfwidth=half, exclusions=exclusions)
                key = f'{tag}_{line}_outer{outer:g}_half{half:g}'
                np.savez_compressed(out/(key+'.npz'), **result, wave_air=wave[ix],
                                    offset=x, trace_offsets=trace[rows]-origin)
                local = abs(x)<15; outside = local & (abs(x)>6.25)
                complete = np.all(result['flags'][local]=='OK')
                fraction = (result['profile'][outside].sum()/result['profile'][local].sum()
                            if complete and result['profile'][local].sum()>0 else None)
                summaries.append(dict(background=tag,line=line,outer_A=outer,half_A=half,
                    complete_within_15pix=bool(complete),
                    fraction_outside_nominal_within_15pix=fraction,
                    side_samples_min=result['side_samples'].min(axis=0),
                    flags={s:int(np.sum(result['flags']==s)) for s in np.unique(result['flags'])},
                    trace_drift_pix=np.ptp(trace[rows]), arrays=key+'.npz'))
                if outer==110 and half==16:
                    plots[line]=dict(result=result,x=x,wave=wave[ix],center=center,
                                     trace=trace[rows]-origin, exclusions=exclusions)
    return summaries, plots


def aperture_spectrum(a, arrays, rec, offset, radius):
    s = extract_aperture(arrays, offset, radius)
    factor, valid = response_factor(s['wave_air'], Path(rec['sensitivity']['path']),
                                   rec['exptime_s'], rec['processing']['airmass'])
    limits = np.array([min(rec['arc']['reference_lines']), max(rec['arc']['reference_lines'])])
    limits += rec['sky_flexure']['shift_angstrom']
    valid &= s['valid_counts'] & (s['wave_air']>=limits[0]) & (s['wave_air']<=limits[1])
    s.update(flux=np.where(valid,s['counts']*factor,np.nan),
             sigma=np.where(valid,s['counts_sigma']*factor,np.nan), valid_flux=valid)
    sp = a.sm.Spectrum(Path(rec['images']),s['wave_air'],s['flux']/a.FACTOR,s['sigma']/a.FACTOR,
          'EFOSC2 Gr11','2026-12-08',61382.12173015,a.FACTOR,
          'Diagnostic matched boxcar; saved sky and response; uncorrected dust and slit loss',a.Z,np.nan,np.nan)
    return sp,s


def core_coverage(a,sp,group):
    coverage={}
    for line in a.CONFIG[group]['lines']:
        core=abs(sp.rest_wave-a.REST[line])<10
        ok=core & np.isfinite(sp.flux) & np.isfinite(sp.err) & (sp.err>0)
        coverage[line]=dict(total=int(core.sum()),valid=int(ok.sum()))
    complete=all(c['valid']>=3 and c['valid']==c['total'] for c in coverage.values())
    return coverage,complete


def fit_aperture(a, sp, out, name, n, seed):
    rng = np.random.default_rng(seed); summaries={}; draws={}; rows=[]; continuum={}
    representative={}
    for group in ['Hb','OIII','HaNII','OI']:
        coverage,complete=core_coverage(a,sp,group)
        if not complete:
            summaries[group]={'status':'INCOMPLETE_CORE','coverage':coverage};continue
        fits_=[]; samples=[]; info=[]; cont=[]
        variants=[(v,False) for v in a.CONFIG[group]['variants']]
        if group=='HaNII':variants.append(((1,6450,6665),True))
        for i,(variant,broad) in enumerate(variants):
            try:
                d=a.setup(sp,group,variant,fixed=(0.,300.) if group=='OI' else None,broad=broad)
            except ValueError as exc:
                info.append(dict(status='REJECTED',variant=variant,reason=str(exc)))
                continue
            # a.setup masks all components when initializing the continuum;
            # require actual data on both outside edges as an additional gate.
            centers=[a.REST[l] for l in a.CONFIG[group]['lines']]
            side=[np.sum(d['x']<min(centers)-22),np.sum(d['x']>max(centers)+22)]
            if min(side)<4 or not d['sol'].success or np.any(d['sol'].active_mask):
                info.append(dict(status='REJECTED',side_samples=side,fit=a.fitted_summary(d,group)));continue
            ss,meta=a.sample_fit(d,group,int(np.ceil(n/len(variants))),rng)
            entry=a.fitted_summary(d,group);entry['status']='OK';entry['side_samples']=side
            entry['resampling']={k:v for k,v in meta.items() if k!='parameters'}
            if group in ['HaNII','OI']:
                idx=1 if group=='HaNII' else 0
                entry['profile_flux_upper_3sigma_1e17']=a.profile_upper(d,idx)
                if group=='HaNII':entry['profile_NII_Ha_upper_3sigma']=a.profile_upper(d,idx,True)
            if group in ['HaNII','Hb']:
                line='Ha' if group=='HaNII' else 'Hb'
                xn=(a.REST[line]-np.mean(d['window']))/100
                p=meta['parameters'][:,d['nf']+d['nv']:d['nf']+d['nv']+d['degree']+1]
                cont.append(np.array([np.polynomial.polynomial.polyval(xn,c) for c in p]))
            fits_.append(d);samples.append(ss);info.append(entry)
        summaries[group]={'status':'OK' if fits_ else 'NO_VALID_MODEL','coverage':coverage,'models':info}
        if not fits_:continue
        size=sum(len(s[a.CONFIG[group]['lines'][0]]) for s in samples)
        # Equal samples per retained continuum model; failed models remain explicit.
        take=rng.permutation(size)
        for line in a.CONFIG[group]['lines']:
            draws[line]=np.concatenate([s[line] for s in samples])[take]
            vals=np.array([a.areas(group,d['sol'].x)[line] for d in fits_])
            total=np.std(draws[line],ddof=1)
            idx=1 if line in ['NII6583','NII6548'] else 0
            factor=1/3 if line=='NII6548' else (1/2.98 if line=='OIII4959' else 1)
            stat=np.sqrt(np.mean([d['cov'][idx,idx] for d in fits_]))*factor
            snr=np.median(vals)/max(total,stat)
            flags=[]
            if any(m.get('resampling',{}).get('bound_draws',0) for m in info):flags.append('BOUND_RESAMPLES')
            if group=='OI':flags.append('FIXED_KINEMATICS_LIMIT_ONLY')
            if line in ['NII6548','OIII4959']:flags.append('ATOMIC_RATIO_TIED')
            rows.append(dict(aperture=name,line=line,flux_erg_s_cm2=np.median(vals)*a.FACTOR,
                statistical_sigma_erg_s_cm2=stat*a.FACTOR,continuum_sigma_erg_s_cm2=np.std(vals)*a.FACTOR,
                resampled_sigma_erg_s_cm2=total*a.FACTOR,snr=snr,
                status='DETECTED' if snr>=3 and not flags else ('NOT_DETECTED' if snr<3 else 'FLAGGED'),
                flags=';'.join(flags),uncertainty='Conditional on fixed sky/trace/response; absorption not corrected'))
        if cont:continuum[line if group=='Hb' else 'Ha']=np.concatenate(cont)[take]
        d=fits_[min(1,len(fits_)-1)]
        representative[group]={k:d[k] for k in ['x','y','e']}
        representative[group].update(model=d['model'](d['sol'].x),
                                    continuum=d['model'](d['sol'].x)-sum(d['comps'](d['sol'].x).values()))
    # Groups are independently fitted; draws share continuum family within a group.
    length=min(map(len,draws.values())) if draws else 0
    draws={k:v[:length] for k,v in draws.items()};continuum={k:v[:length] for k,v in continuum.items()}
    diag={'aperture':name,'scope':'Local detector aperture; no galaxy-integrated/nuclear assignment',
          'SII':'unavailable: uncorrected observed telluric band 6860--6960 A',
          'OII':'unavailable: outside validated response',
          'abundance':'No secure abundance; assess nitrogen quality, HII assumption and absorption first',
          'fit_status':{g:v['status'] for g,v in summaries.items()}}
    # Preserve valid partial diagnostics even if [O III] cannot be measured.
    if all(k in draws for k in ['Hb','Ha']):
        valid=(draws['Hb']>0)&(draws['Ha']>0)
        diag['Ha_Hb_valid_fraction']=float(valid.mean())
        if valid.any():diag['Ha_Hb']=a.q(draws['Ha'][valid]/draws['Hb'][valid])
    for group,line,panel in [('HaNII','NII6583','nii'),('OI','OI6300','oi')]:
        if line not in draws or 'Ha' not in draws:continue
        models=[m for m in summaries[group]['models'] if m['status']=='OK']
        if panel=='nii':lim=max(m['profile_NII_Ha_upper_3sigma'] for m in models)
        else:
            denom=np.percentile(draws['Ha'],.135)
            lim=max(m['profile_flux_upper_3sigma_1e17'] for m in models)/denom if denom>0 else None
        row=next(r for r in rows if r['line']==line)
        diag[panel]={'line_status':row['status'],'ratio_upper':lim,
                    'classification':'unavailable unless OIII and Hb are usable',
                    'limit_definition':'Conditional Delta chi2=9 profile maximum across continua; OI fixed kinematics, divided by lower 0.135-percentile Ha'}
    if all(k in draws for k in ['Hb','Ha','OIII5007']):
        keep=(draws['Hb']>0)&(draws['Ha']>0)&(draws['OIII5007']>0)
        diag['ratio_valid_fraction']=float(keep.mean())
        if keep.any():
            y=np.log10(draws['OIII5007'][keep]/draws['Hb'][keep])
            diag.update(OIII_Hb=a.q(10**y),Ha_Hb=a.q(draws['Ha'][keep]/draws['Hb'][keep]),log_OIII_Hb=a.q(y))
            for group,line,panel in [('HaNII','NII6583','nii'),('OI','OI6300','oi')]:
                if line not in draws:continue
                models=[m for m in summaries[group]['models'] if m['status']=='OK']
                if panel=='nii':lim=max(m['profile_NII_Ha_upper_3sigma'] for m in models)
                else:
                    denom=np.percentile(draws['Ha'][keep],.135)
                    lim=max(m['profile_flux_upper_3sigma_1e17'] for m in models)/denom if denom>0 else None
                row=next(r for r in rows if r['line']==line)
                diag[panel]={'line_status':row['status'],'ratio_upper':lim,
                            'limit_definition':'Maximum conditional Delta chi2=9 profile endpoint across continua; OI fixed kinematics, divided by lower 0.135-percentile Ha'}
                if row['status']=='DETECTED' and panel=='nii':
                    valid=keep & (draws[line]>0)
                    pairs=list(zip(np.log10(draws[line][valid]/draws['Ha'][valid]),
                                   np.log10(draws['OIII5007'][valid]/draws['Hb'][valid])))
                    diag[panel]['measured_coordinate_fractions']=a.summarize(panel,pairs)
                    diag[panel]['valid_fraction']=float(valid.mean())
                elif lim is not None:
                    states=set()
                    for yy in np.percentile(y,[16,50,84]):
                        states.update(a.classify(panel,float(xx),float(yy)) for xx in np.linspace(-12,np.log10(lim),500))
                    diag[panel]['allowed_classes_y16_to84_grid']=sorted(states)
                    diag[panel]['interpretation']='Allowed region under a weak-line limit; endpoint is not a detection'
            if 'nii' in diag and diag['nii']['ratio_upper']:
                n2=np.log10(diag['nii']['ratio_upper']);o3n2=np.percentile(y,.135)-n2
                diag['conditional_M13_endpoints']={
                    'N2':8.743+.462*n2 if -1.6<=n2<=-.2 else None,
                    'O3N2':8.533-.214*o3n2 if -1.1<=o3n2<=1.7 else None,
                    'N2_index_upper':n2,'O3N2_index_lower':o3n2,
                    'scatter_dex':{'N2':.16,'O3N2':.18},
                    'status':'HII-only conditional calibration-envelope endpoints, not measured metallicities; no extrapolation'}
            if all(k in continuum for k in ['Ha','Hb']):
                scenarios=[]
                for ew in [0.,1.,2.,3.,5.]:
                    ha=draws['Ha']+ew*(1+a.Z)*continuum['Ha'];hb=draws['Hb']+ew*(1+a.Z)*continuum['Hb']
                    ok=keep & (ha>0)&(hb>0)&(continuum['Ha']>0)&(continuum['Hb']>0)
                    scenarios.append(dict(assumed_rest_absorption_EW_A=ew,valid_fraction=float(ok.mean()),
                        OIII_Hb=a.q(draws['OIII5007'][ok]/hb[ok]) if ok.any() else None,
                        Ha_Hb=a.q(ha[ok]/hb[ok]) if ok.any() else None))
                diag['absorption_sensitivity']={'status':'Hypothetical EW applied to all fitted continuum; stellar fraction unknown, not a correction','scenarios':scenarios}
    a.dump(out/(name+'_fits.json'),summaries);a.dump(out/(name+'_diagnostics.json'),diag)
    np.savez_compressed(out/(name+'_draws.npz'),**draws,**{'continuum_'+k:v for k,v in continuum.items()})
    np.savez_compressed(out/(name+'_fit_arrays.npz'),**{g+'_'+k:v for g,d in representative.items() for k,v in d.items()})
    return rows,diag


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('night',choices=['2026-12-07'])
    parser.add_argument('--previous',type=Path,required=True,help='Existing AT2026aifq analysis directory with analyze.py')
    parser.add_argument('--mc',type=int,default=1000)
    args=parser.parse_args()
    if args.mc<100:parser.error('--mc must be at least 100')
    previous=args.previous.resolve()
    spec=importlib.util.spec_from_file_location('previous_host_analysis',previous/'analyze.py')
    a=importlib.util.module_from_spec(spec);spec.loader.exec_module(a)
    if a.REPO.resolve()!=REPO or f'runs/{args.night}/' not in str(a.BASE):raise ValueError('Wrong project or night')
    stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ')
    out=a.REV/'QC'/('host-spatial-revision-'+stamp)/'AT2026aifq';out.mkdir(parents=True,exist_ok=False)
    shutil.copy2(__file__,out/'review_driver.py')
    print('OUTPUT',out,flush=True)
    protected={str(p):a.sha(p) for p in previous.iterdir() if p.is_file()}
    inputs={};records={};images={}
    for label,base in [('degree1',a.BASE),('degree2',a.ALT)]:
        _,r,paths=a.load(base)
        if r['object']!='AT2026aifq':raise ValueError('Wrong target')
        for p in [*paths.values(),Path(r['raw']),Path(r['native_spec2d'])]:inputs[str(p)]=a.sha(p)
        assert inputs[r['raw']]==r['raw_sha256'] and inputs[r['images']]==r['images_sha256']
        with np.load(paths['images']) as im:images[label]={k:im[k] for k in im.files}
        records[label]=r
    geometry=[]
    for path in sorted((REPO/'runs'/args.night/'efospec/QC').glob('catalogues*/**/field.json')):
        d=json.loads(path.read_text())
        if d.get('object')!='AT2026aifq':continue
        for pp,hh in [(d['raw'],d['raw_sha256']),(d['astrometry']['wcs'],d['astrometry']['wcs_sha256'])]:
            assert a.sha(pp)==hh;inputs[pp]=hh
        inputs[str(path)]=a.sha(path)
        geometry.append({k:d[k] for k in ['raw','observing_block','target_position','slit_orientation']})
    a.dump(out/'geometry_audit.json',{'acquisitions':geometry,'registration_status':'UNRESOLVED',
        'reason':'Saved acquisition WCS has no acquisition-to-spectral-detector transformation or measured slit centre.',
        'header_ADA_POSANG_deg':fits.getheader(records['degree1']['raw'])['ESO ADA POSANG'],
        'identity_status':'Selected manual continuum trace, not independently confirmed host/transient astrometry.',
        'required_next_evidence':'Validated acquisition-to-spectral-detector registration, slit centre and uncertainty; host image or host-dominated spectroscopy for galaxy-wide properties.'})
    models=json.loads((previous/'fit_models.json').read_text());spatial_rows=[]
    for label in images:
        ss,_=spatial(a,images[label],models,out,label);spatial_rows.extend(ss)
    a.dump(out/'spatial_diagnostics.json',dict(checks=spatial_rows,
        mask_policy='Per-line halfwidth = 3.5*maximum saved effective sigma + maximum saved centroid offset + 2 A wavelength margin; both continuum sides must lie outside the line-group envelope.',
        variance='Independent pixel variance plus full continuum coefficient covariance; fixed sky, no full sky/response covariance',
        interpretation='Ha window is blended; spatial profiles are not deblended line fluxes. No Gaussian centre or physical width is inferred.'))
    configurations=[('matched_minus10',-10.,3.),('matched_center',0.,3.),('matched_plus10',10.,3.),
                    ('nominal_box',0.,6.25),('wide_box',0.,15.),
                    ('matched_minus8',-8.,3.),('matched_plus8',8.,3.)]
    table=[];diagnostics=[];counter=0
    for label in images:
        for name,offset,radius in configurations:
            key=label+'_'+name
            sp,s=aperture_spectrum(a,images[label],records[label],offset,radius)
            np.savez_compressed(out/(key+'_spectrum.npz'),**s)
            rows,diag=fit_aperture(a,sp,out,key,args.mc,20261208+counter);counter+=1
            diag.update(offset_pixels=offset,radius_pixels=radius,background=label)
            table.extend(rows);diagnostics.append(diag)
            print('Fitted',key,diag.get('OIII_Hb'),flush=True)
    # Position sensitivity uses the same fixed sky and quadratic continua, with
    # no extra posterior weight for these overlapping versions of the same pixels.
    shifts=[]
    for offset in [-12.,-8.,-2.,2.,8.,12.]:
        sp,_=aperture_spectrum(a,images['degree1'],records['degree1'],offset,3.)
        ff={};meta={}
        for g in ['Hb','OIII','HaNII']:
            coverage,complete=core_coverage(a,sp,g)
            if not complete:
                meta[g]={'status':'INCOMPLETE_CORE','coverage':coverage};continue
            try:
                d=a.setup(sp,g,a.CONFIG[g]['variants'][1])
            except ValueError as exc:
                meta[g]={'status':'REJECTED','reason':str(exc)};continue
            meta[g]=a.fitted_summary(d,g)
            if d['sol'].success and not np.any(d['sol'].active_mask):ff.update(a.areas(g,d['sol'].x))
        shifts.append(dict(offset_pixels=offset,radius_pixels=3.,
            OIII_Hb=ff['OIII5007']/ff['Hb'] if all(ff.get(k,0)>0 for k in ['OIII5007','Hb']) else None,
            Ha_Hb=ff['Ha']/ff['Hb'] if all(ff.get(k,0)>0 for k in ['Ha','Hb']) else None,fits=meta))
    a.dump(out/'aperture_shift_sensitivity.json',shifts)
    a.dump(out/'diagnostics.json',diagnostics);a.sm.write_csv(out/'line_measurements.csv',table)
    a.dump(out/'provenance.json',{'observing_night':args.night,'target':'AT2026aifq','previous_analysis':str(previous),
        'command':[sys.executable,*sys.argv],'mc_per_aperture_group_requested':args.mc,
        'seeds':list(range(20261208,20261208+counter)),
        'input_sha256':inputs,'preserved_analysis_sha256':protected,
        'code_sha256':{str(p):a.sha(p) for p in [Path(__file__),REPO/'src/efospec/host_spatial.py',
            REPO/'src/efospec/nearby_light.py',REPO/'src/efospec/native_flux.py',previous/'analyze.py',
            a.LIB/'spectral_measurements.py',a.SKILL/'scripts/bpt_classify.py']},
        'software_versions':{pkg:__import__('importlib.metadata',fromlist=['version']).version(pkg)
                             for pkg in ['numpy','scipy','astropy','pypeit']},
        'limitations':['Diagnostic fixed-sky apertures, not independent observations or SN/host deblending.',
            'No measured stellar Balmer absorption, full sky/response covariance, slit-loss or dust correction.',
            'All original experimental calibration and identity warnings remain.',
            'Wide aperture can include sky-subtracted extended light; it is not an integrated galaxy spectrum.']})
    assert all(a.sha(p)==h for p,h in {**inputs,**protected}.items())
    a.dump(out/'verification.json',{'inputs_and_previous_analysis_unchanged':True,'spatial_regression':'tests/test_host_spatial.py',
                                  'new_sky_fit':False,'new_reduction':False,'nightly_report_changed':False})
    print('COMPLETE',out,flush=True)


if __name__=='__main__':
    main()
