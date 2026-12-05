#!/usr/bin/env python3
"""Data-inspected AT2026alet paired-aperture trial, 2026-12-03 only."""
from pathlib import Path
import sys,json
from datetime import datetime,timezone
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
import numpy as np
from efospec.inventory import sha256
from efospec.paired_apertures import extract_pair
from efospec.halpha_compare import fit_profile
from efospec.figure_style import house_style,save_qc
from efospec.progress import progress

@house_style
def main():
    import matplotlib.pyplot as plt
    root=Path(__file__).resolve().parents[1]/'runs/2026-12-03/efospec'
    evidence=root/'nightly/20261204T074619Z-0fc764/QC/redshifts-20261204T074619Z-0fc764-c2fc3ba32e39/EFOSC.2026-12-04T03:58:27.466/redshift.json'
    record=json.loads(evidence.read_text());source=Path(record['images'])
    for key in ('raw','product','images'):
        assert sha256(Path(record[key]))==record[key+'_sha256']
    with np.load(source) as a:arrays={k:a[k].copy() for k in a.files}
    arrays['raw_spatial_origin']=int(arrays['spatial_origin'])+99
    out=root/'diagnostics'/('alet-trace-comparison-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ'))
    out.mkdir(parents=True)
    apertures=[[547,555],[558,566]];sky=[[499,529],[589,619]]
    settings=dict(redshift=.027576,medium='air',lsf_fwhm=19.5)
    progress(f'AT2026alet trace trial: apertures {apertures}; sky {sky}')
    specs,cross,bg=extract_pair(arrays,apertures,sky)
    fits=[];curves=[]
    for label,spec in zip(('transient','nearby_host'),specs):
        np.savez(out/(label+'.npz'),**spec)
        r,c=fit_profile(**spec,**settings);fits.append(r);curves.append(c)
    np.savez(out/'shared-background.npz',cross_covariance=cross,background=bg)
    # Correlated row noise includes the fitted common sky term. Do not treat
    # the two spectra as independent when estimating their width difference.
    rng=np.random.default_rng(42);differences=[]
    for _ in range(150):
        q1,q2=rng.normal(size=(2,len(cross)));v1=specs[0]['sigma']**2;v2=specs[1]['sigma']**2
        n1=np.sqrt(v1)*q1
        n2=cross/np.sqrt(v1)*q1+np.sqrt(np.maximum(0,v2-cross**2/v1))*q2
        try:
            trial=[fit_profile(**dict(s,flux=s['flux']+n),**settings)[0] for s,n in zip(specs,(n1,n2))]
            differences.append(trial[0]['observed_fwhm_kms']-trial[1]['observed_fwhm_kms'])
        except ValueError:pass
    sensitivity=[]
    for delta in (-2,2):
        ap=[[a+delta,b+delta] for a,b in apertures]
        sp,_,_=extract_pair(arrays,ap,sky)
        try:
            ff=[fit_profile(**s,**settings)[0] for s in sp]
            sensitivity.append(dict(apertures=ap,widths_kms=[f['observed_fwhm_kms'] for f in ff]))
        except ValueError as exc:sensitivity.append(dict(apertures=ap,error=str(exc)))
    result=dict(object='AT2026alet',night='2026-12-03',status='exploratory_trace_comparison',
        selection='Assistant inspected saved 2D trace and spatial line emission at user request; not user-reviewed',
        raw=record['raw'],raw_sha256=record['raw_sha256'],images=str(source),images_sha256=sha256(source),
        apertures_raw_half_open=apertures,sky_bands_raw_half_open=sky,background_degree=1,background_engine='bounded PypeIt B-spline x Legendre',
        covariance_scope='Row-local linear approximation; B-spline inter-row covariance and background systematics not included',
        redshift_assumption='Nearby catalogue galaxy z=0.027576; host/line identification unconfirmed',
        settings=settings,fits=fits,width_difference_kms=fits[0]['observed_fwhm_kms']-fits[1]['observed_fwhm_kms'],
        correlated_noise_trials=len(differences),width_difference_noise_interval_kms=np.percentile(differences,[16,50,84]).tolist(),
        aperture_sensitivity=sensitivity,
        limitations=['Common-width Halpha/[N II] model, not broad-component detection',
                    'LSF, spatial illumination and full B-spline background covariance not included','Selection and line identity remain provisional'])
    (out/'result.json').write_text(json.dumps(result,indent=2,allow_nan=False)+'\n')
    w=np.median(arrays['waveair'],axis=1);x=np.arange(arrays['data'].shape[1])+int(arrays['raw_spatial_origin'])
    use=(w>6590)&(w<6890);image=arrays['data']-bg
    fig,ax=plt.subplots(1,3,figsize=(23,7),layout='constrained')
    display=np.where(arrays['mask']==0,image,np.nan)
    vmax=np.nanpercentile(abs(display[use]),99)
    ax[0].pcolormesh(w[use],x,display[use].T,cmap='RdBu_r',vmin=-vmax,vmax=vmax,rasterized=True,shading='auto')
    ax[0].plot(w[use],arrays['trace'][use]+x[0],color='black',ls='--',lw=1)
    colors=['xkcd:dodger blue','xkcd:red'];labels=['Transient position + local host','Nearby host region']
    for (a,b),c in zip(apertures,colors):ax[0].axhspan(a-.5,b-.5,facecolor='none',edgecolor=c,lw=1.5)
    for a,b in sky:ax[0].axhspan(a-.5,b-.5,color='.5',alpha=.15)
    ax[0].set(xlabel='Observed air wavelength (Angstrom)',ylabel='Raw spatial pixel',ylim=(494,624),title='AT2026alet / selected regions')
    on=(w>6730)&(w<6758);off=((w>6650)&(w<6690))|((w>6790)&(w<6830))
    continuum=np.nanmedian(display[off],axis=0);line=np.nanmean(display[on],axis=0)-continuum
    ax[1].plot(x,continuum,color=colors[0],label='Continuum');ax[1].plot(x,line,color=colors[1],label='Line excess')
    for a,b in apertures:ax[1].axvspan(a-.5,b-.5,color='.5',alpha=.15)
    ax[1].set(xlim=(494,624),xlabel='Raw spatial pixel',ylabel='Electrons / pixel',title='Profile around the trace')
    for spec,curve,c,label in zip(specs,curves,colors,labels):
        w1=curve['wave'];model=curve['model'];f=curve['flux'];s=curve['sigma']
        ax[2].errorbar(w1,f,yerr=s,fmt='.',color=c,alpha=.7,label=label)
        ax[2].plot(w1,model,color=c,lw=2)
    ax[2].set(xlim=(6620,6850),xlabel='Observed air wavelength (Angstrom)',ylabel='Aperture counts (electrons)',title='Conditional Halpha + [N II] fits')
    save_qc(fig,out,'paired-trace','AT2026alet');plt.close(fig)
    for key in ('raw','product','images'):assert sha256(Path(record[key]))==record[key+'_sha256']
    print(json.dumps(dict(output=str(out),result=result),indent=2))

if __name__=='__main__':
    import os
    if not os.environ.get('EFOSPEC_TRANSCRIPT_ACTIVE'):
        from efospec.progress import supervised
        raise SystemExit(supervised([sys.executable,'-u',str(Path(__file__).resolve())],['2026-12-03'],project_root=Path(__file__).resolve().parents[1]))
    main()
