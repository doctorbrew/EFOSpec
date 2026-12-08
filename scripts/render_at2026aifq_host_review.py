#!/usr/bin/env python3
"""Render saved AT2026aifq diagnostics; performs no extraction or fitting."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import shutil
import sys

import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
from PIL import Image

REPO=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(REPO))
from plot_style import set_plotparams, styled_legend, savefig_light, HIROSHIGE_R

BLUE='xkcd:dodger blue';RED='xkcd:red'
LINE_LABELS={'Hb':r'H$\beta$','OIII5007':'[O III] 5007','Ha':r'H$\alpha$ window (blended)'}
APERTURES=['matched_minus8','matched_center','matched_plus8','nominal_box','wide_box']
AP_LABELS=[r'$-8\pm3$',r'$0\pm3$',r'$+8\pm3$',r'$0\pm6.25$',r'$0\pm15$']


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(fig,out,name,checks):
    fig.canvas.draw()
    sizes=[]
    for ax in fig.axes:
        for axis in [ax.xaxis,ax.yaxis]:
            axis.get_offset_text().set_fontsize(23.4)
            sizes += [t.get_fontsize() for t in axis.get_majorticklabels() if t.get_visible()]
    assert sizes and all(abs(v-23.4)<1e-6 for v in sizes),sizes
    assert plt.rcParams['text.usetex']
    paths=savefig_light(fig,out/name)
    with Image.open(paths[1]) as im:dpi=im.info['dpi']
    assert all(abs(v-300)<1 for v in dpi)
    checks.append(dict(figure=name,latex=True,ticks_pt=23.4,jpg_dpi=dpi,
                       outputs=[str(p) for p in paths]))
    plt.close(fig)


def spans(mask):
    padded=np.r_[False,mask,False].astype(int)
    return zip(np.flatnonzero(np.diff(padded)==1),np.flatnonzero(np.diff(padded)==-1))


def spatial(out,checks):
    fig,axes=plt.subplots(2,3,figsize=(23,12),gridspec_kw={'height_ratios':[1.15,1.]})
    fig.subplots_adjust(left=.065,right=.985,bottom=.15,top=.89,wspace=.31,hspace=.37)
    for j,line in enumerate(LINE_LABELS):
        d=np.load(out/f'degree1_{line}_outer110_half16.npz')
        wave=d['wave_air'];x=d['offset']
        # Use the known line wavelength from the saved redshift provenance.
        prov=json.loads((out/'provenance.json').read_text())
        prior=Path(prov['previous_analysis']);z=json.loads((prior/'input_audit.json').read_text())['z_topocentric']
        center={'Hb':4861.33,'OIII5007':5006.84,'Ha':6562.80}[line]*(1+z)
        xx=np.broadcast_to(x[None,:],wave.shape)
        ax=axes[0,j];res=d['residual'];vmin,vmax=np.nanpercentile(res,[3,99])
        cmap=HIROSHIGE_R.with_extremes(bad='white')
        mesh=ax.pcolormesh(wave.T,xx.T,np.ma.masked_invalid(res.T),cmap=cmap,
                           vmin=vmin,vmax=vmax,shading='nearest',rasterized=True)
        # Grey bars mark actual accepted continuum samples at the central column.
        k=np.argmin(abs(x));ww=wave[:,k]
        for lo,hi in spans(d['sideband_mask'][:,k]):
            ax.axvspan(ww[lo]-2,ww[hi-1]+2,ymin=.94,ymax=1.,color='0.25',alpha=.8)
        for edge in [-16,16]:ax.axvline(center+edge,color=BLUE,ls=':',lw=1.5)
        ax.plot(ww,d['trace_offsets'],'--',color='0.2',lw=1.3)
        for edge in [-6.25,6.25]:ax.plot(ww,d['trace_offsets']+edge,':',color='0.25',lw=1.)
        ax.set(xlim=(center-112,center+112),ylim=(-25,25),title=LINE_LABELS[line],
               xlabel=r'Observed air wavelength [$\AA$]',ylabel='Offset along slit [pixel]')
        set_plotparams(ax,xticks=(50,10),yticks=(10,2))
        cb=fig.colorbar(mesh,ax=ax,orientation='horizontal',pad=.19,fraction=.055,aspect=35)
        cb.ax.tick_params(labelsize=23.4,direction='in');cb.set_label('Residual electrons / pixel',fontsize=18)
        ax=axes[1,j];profile=d['profile'];sigma=np.sqrt(d['profile_variance']);cont=d['continuum']
        for c in [-8,0,8]:ax.axvspan(c-3,c+3,color='0.7',alpha=.13)
        ax.plot(x,profile,color=BLUE,lw=2,label='Line-window sum')
        ax.fill_between(x,profile-sigma,profile+sigma,color=BLUE,alpha=.16)
        scale=np.nanmax(profile)/np.nanmax(cont)
        ax.plot(x,cont*scale,'--',color=RED,lw=2,label='Continuum (scaled)')
        ax.fill_between(x,(cont-np.sqrt(d['continuum_variance']))*scale,
                         (cont+np.sqrt(d['continuum_variance']))*scale,color=RED,alpha=.10)
        for k in np.flatnonzero(d['flags']!='OK'):
            ax.axvspan(x[k]-.5,x[k]+.5,facecolor='none',edgecolor='0.5',hatch='////',lw=0)
        ax.axhline(0,color='0.55',lw=.8);ax.axvline(0,color='0.4',ls='--',lw=1)
        for edge in [-6.25,6.25]:ax.axvline(edge,color='0.5',ls=':',lw=1)
        ax.set(xlim=(-25,25),ylim=(min(0,np.nanmin(profile-sigma))*1.15,np.nanmax(profile+sigma)*1.15),
               xlabel='Offset from selected trace [pixel]',ylabel='Window sum [electrons]')
        set_plotparams(ax,xticks=(10,2),yticks=None)
    handles=[Line2D([],[],color=BLUE,label=r'Line window: $\pm16$ $\AA$'),
             Line2D([],[],color=RED,ls='--',label='Continuum scaled to line peak'),
             Patch(facecolor='0.7',alpha=.3,label=r'Six-pixel apertures at $-8,0,+8$'),
             Patch(facecolor='white',edgecolor='0.5',hatch='////',label='Incomplete line window')]
    styled_legend(fig,handles=handles,loc='lower center',bbox_to_anchor=(.5,.015),ncol=2,fontsize=18,frameon=True)
    fig.suptitle('AT2026aifq / 2026-12-07: revised spatial diagnostic',fontsize=24,y=.98)
    fig.text(.5,.925,'Saved degree-1 sky; grey top bars = accepted continuum; white = masked pixels; colour scales differ',ha='center',fontsize=17)
    save(fig,out,'spatial_line_check_revised',checks)


def fit_panels(out,checks):
    names=['matched_minus8','matched_center','matched_plus8']
    titles=[r'Adjacent $-8\pm3$ pixel',r'Trace $0\pm3$ pixel',r'Adjacent $+8\pm3$ pixel']
    fig=plt.figure(figsize=(23,18));outer=fig.add_gridspec(3,3,hspace=.43,wspace=.29,
                                                      left=.06,right=.985,bottom=.10,top=.93)
    for i,(name,title) in enumerate(zip(names,titles)):
        d=np.load(out/f'degree1_{name}_fit_arrays.npz')
        for j,g in enumerate(['Hb','OIII','HaNII']):
            sub=outer[i,j].subgridspec(2,1,height_ratios=[3,1],hspace=.05)
            ax=fig.add_subplot(sub[0]);res=fig.add_subplot(sub[1],sharex=ax)
            x,y,e,model,cont=[d[g+'_'+k] for k in ['x','y','e','model','continuum']]
            ax.errorbar(x,y,yerr=e,fmt='none',ecolor='0.5',alpha=.4,capsize=2)
            ax.plot(x,y,'o',mfc='white',mec='0.25',ms=5,label='Saved aperture samples')
            ax.plot(x,model,color=BLUE,lw=2,label='Joint line fit');ax.plot(x,cont,'--',color=RED,lw=2,label='Continuum')
            pad=.12*np.ptp(y);ax.set(xlim=(x.min()-2,x.max()+2),ylim=(min(y-e)-pad,max(y+e)+pad),
                title=title+' / '+{'Hb':r'H$\beta$','OIII':'[O III]','HaNII':r'H$\alpha$ + [N II]'}[g],
                ylabel=r'$F_\lambda$ [$10^{-17}$ cgs/$\AA$]')
            set_plotparams(ax,xticks=(50,10),yticks=None);ax.tick_params(labelbottom=False)
            delta=(y-model)/e;res.plot(x,delta,'o',color='0.3',ms=4);res.axhline(0,color='0.4',lw=.8)
            res.axhspan(-1,1,color='0.7',alpha=.2);lim=max(3.2,1.1*max(abs(delta)))
            res.set(ylim=(-lim,lim),xlabel=r'Rest air wavelength [$\AA$]',ylabel=r'$\Delta/\sigma$')
            set_plotparams(res,xticks=(50,10),yticks=(2,1))
    fig.suptitle('AT2026aifq / 2026-12-07: representative aperture fits; conditional errors',fontsize=24,y=.98)
    styled_legend(fig,handles=[Line2D([],[],color='0.25',marker='o',mfc='white',ls='none',label='Data'),
                        Line2D([],[],color=BLUE,label='Joint line fit'),
                        Line2D([],[],color=RED,ls='--',label='Continuum')],
               loc='lower center',bbox_to_anchor=(.5,.015),ncol=3,fontsize=18,frameon=True)
    save(fig,out,'matched_aperture_line_fits',checks)


def comparison(out,diagnostics,checks):
    by={d['aperture']:d for d in diagnostics}
    fig,axes=plt.subplots(1,3,figsize=(23,7.5))
    fig.subplots_adjust(left=.055,right=.985,bottom=.27,top=.86,wspace=.27)
    for j,(key,label) in enumerate([('OIII_Hb',r'[O III] 5007 / H$\beta$'),
                                    ('Ha_Hb',r'H$\alpha$ / H$\beta$'),('nii',r'[N II] 6583 / H$\alpha$')]):
        ax=axes[j]
        for bg,col,dx in [('degree1',BLUE,-.10),('degree2',RED,.10)]:
            for i,name in enumerate(APERTURES):
                d=by[bg+'_'+name];values=d.get(key)
                if key=='nii' and values:
                    limit=values['ratio_upper']
                    ax.errorbar(i+dx,limit,yerr=.045,uplims=True,fmt='none',ecolor=col,capsize=4,lw=1.6)
                elif values:
                    lo,mid,hi=values;ax.errorbar(i+dx,mid,yerr=[[mid-lo],[hi-mid]],fmt='none',ecolor=col,alpha=.4,capsize=4)
                    ax.plot(i+dx,mid,'o',mfc='white',mec=col,mew=1.6,ms=9)
                else:
                    ax.text(i,.10,'masked',rotation=90,ha='center',va='bottom',transform=ax.get_xaxis_transform(),fontsize=15,color='0.45')
        ax.set(xlim=(-.5,4.5),ylabel=label,xlabel='Aperture centre $\pm$ radius [pixel]')
        if j==0:ax.set_ylim(0,6)
        elif j==1:ax.set_ylim(0,max(5.,max(d.get('Ha_Hb',[0,0,0])[2] for d in diagnostics)*1.15))
        else:ax.set_ylim(0,max(.4,max(by[bg+'_'+name].get('nii',{}).get('ratio_upper',0) or 0
                                    for bg in ['degree1','degree2'] for name in APERTURES)*1.2))
        set_plotparams(ax,xticks=(1,.5),yticks=None);ax.set_xticks(range(5),AP_LABELS,rotation=35,ha='right')
        if j==1:ax.axhline(2.86,color='0.5',ls=':',lw=1)
        if j==2:ax.text(.04,.94,'Conditional profile upper limits',transform=ax.transAxes,va='top',fontsize=16)
    handles=[Line2D([],[],color=BLUE,marker='o',mfc='white',ls='none',label='Saved degree-1 background'),
             Line2D([],[],color=RED,marker='o',mfc='white',ls='none',label='Saved degree-2 background')]
    styled_legend(fig,handles=handles,loc='lower center',bbox_to_anchor=(.5,.015),ncol=2,fontsize=18,frameon=True)
    fig.suptitle('AT2026aifq / 2026-12-07: aperture and background sensitivity',fontsize=24,y=.97)
    save(fig,out,'aperture_diagnostics',checks)


def bpt(out,diagnostics,checks):
    fig,axes=plt.subplots(2,3,figsize=(23,13))
    fig.subplots_adjust(left=.08,right=.985,bottom=.15,top=.91,wspace=.24,hspace=.32)
    by={d['aperture']:d for d in diagnostics}
    for row,panel in enumerate(['nii','oi']):
        for ax,name,title in zip(axes[row],['matched_minus8','matched_center','matched_plus8'],
                                ['Negative-offset region','Selected trace','Positive-offset region']):
            if panel=='nii':
                x=np.linspace(-2.8,-.12,500);ax.plot(x,.61/(x-.05)+1.3,'--',color='0.5',lw=1.3)
                x=np.linspace(-2.8,.22,500);ax.plot(x,.61/(x-.47)+1.19,color='0.35',lw=1.3)
                xlabel=r'$\log_{10}([$N II$]/{\rm H}\alpha)$';right=.25
            else:
                x=np.linspace(-2.8,-.64,500);ax.plot(x,.73/(x+.59)+1.33,color='0.35',lw=1.3)
                x=np.linspace(-2.8,-.25,500);ax.plot(x,1.18*x+1.30,'--',color='0.5',lw=1.3)
                xlabel=r'$\log_{10}([$O I$]/{\rm H}\alpha)$';right=-.25
            for bg,col in [('degree1',BLUE),('degree2',RED)]:
                d=by[bg+'_'+name];lo,mid,hi=d['log_OIII_Hb'];limit=np.log10(d[panel]['ratio_upper'])
                ax.fill_between([-2.8,limit],lo,hi,color=col,alpha=.10)
                ax.errorbar(limit,mid,yerr=[[mid-lo],[hi-mid]],fmt='none',ecolor=col,alpha=.7,capsize=4)
                ax.annotate('',xy=(limit-.5,mid),xytext=(limit,mid),arrowprops={'color':col,'arrowstyle':'->','lw':2})
            ax.set(xlim=(-2.8,right),ylim=(-.4,1.2),xlabel=xlabel,
                   ylabel=r'$\log_{10}([$O III$]/{\rm H}\beta)$',title=title if row==0 else '[O I]: conditional fixed-width limit')
            set_plotparams(ax,xticks=(.5,.1),yticks=(.4,.1))
    fig.suptitle('AT2026aifq / 2026-12-07: BPT allowed regions; [S II] unavailable (telluric)',fontsize=24,y=.98)
    fig.text(.5,.075,'Arrows extend towards allowed lower ratios; neither [N II] nor [O I] is detected. Blue: degree 1; red: degree 2.',ha='center',fontsize=18)
    fig.text(.5,.025,'N II boundaries: Kauffmann 2003 (dashed), Kewley 2001 (solid). O I: Kewley 2001 (solid), Kewley 2006 (dashed).',ha='center',fontsize=16)
    save(fig,out,'aperture_bpt_constraints',checks)


def report(out,diagnostics):
    prov=json.loads((out/'provenance.json').read_text());previous=Path(prov['previous_analysis'])
    spatial=json.loads((out/'spatial_diagnostics.json').read_text())
    def interval(values):
        return 'unavailable: masked [O III] core' if values is None else f'{values[1]:.2f} ({values[0]:.2f}–{values[2]:.2f})'
    lines=['# AT2026aifq: spatial and aperture review — 2026-12-07','',
      'Status: diagnostic follow-up to the saved experimental reduction. Original raw data, accepted products, prior analysis and nightly HTML are unchanged. This revision supersedes the earlier spatial diagnostic for interpretation; its separately fitted 1D measurements are retained as a distinct aperture result.','',
      '## Scientific assessment','',
      'Extended nebular emission remains supported by the cleaned Balmer profiles and the usable [O III] samples. The saved masks interrupt four [O III] spatial columns, so its integrated spatial fraction and the original −10-pixel/widest-aperture BPT comparison are withheld. Missing samples are not zero flux. A symmetric ±8-pixel comparison avoids these masked columns and retains complete line cores.','',
      'The selected trace and usable adjacent apertures show high excitation. Their fitted ratios differ, but these tests do not establish an intrinsic excitation or metallicity gradient: the apertures share calibration and sky systematics, and the weaker regions are sensitive to continuum and background choices. Nitrogen and [O I] remain undetected. H II-region-like emission is consistent with the results; a unique star-forming/AGN class is not secured.','',
      '| Background | Aperture (centre ± radius, pixels) | [O III]/Hβ, 16/50/84 interval | Hα/Hβ, 16/50/84 interval | Conditional [N II]/Hα upper endpoint |',
      '|---|---|---|---|---|']
    for d in diagnostics:
        n=d.get('nii',{}).get('ratio_upper')
        lines.append(f"| {d['background']} | {d['offset_pixels']:+g} ± {d['radius_pixels']:g} | {interval(d.get('OIII_Hb'))} | {interval(d.get('Ha_Hb'))} | {n:.3f} |" if n is not None else
                     f"| {d['background']} | {d['offset_pixels']:+g} ± {d['radius_pixels']:g} | {interval(d.get('OIII_Hb'))} | {interval(d.get('Ha_Hb'))} | unavailable |")
    lines += ['',
      'Intervals condition on diagonal native noise, empirical residual scaling and tested continuum families. Background versions and overlapping apertures are sensitivity cases, not independent observations. Some weak-aperture noise trials reach kinematic bounds; counts and failures are retained in the fit JSON and line-table flags. The negative-offset Balmer result is especially conditional.','',
      'No secure oxygen abundance, internal extinction, total SFR, stellar mass, galaxy morphology, electron density or intrinsic gas dispersion is measured. The saved M13 entries are H II-only calibration-envelope endpoints within the published index domain, with 0.16 dex (N2) and 0.18 dex (O3N2) intrinsic scatter kept separate. They are not galaxy-wide limits. The [S II] panel remains unavailable because of telluric absorption; [O II] is outside the validated response.','',
      '## What changed in the spatial diagnostic','',
      '- Neighbouring lines and their wings are excluded using 3.5 times the largest saved effective line sigma, plus the saved centroid offset and a stated 2 Å wavelength margin. Clean continuum must survive on both sides of the connected blend; mask arrays and support counts are saved.',
      '- Weighted linear continua are evaluated per native spatial column using its wavelength solution. The integral variance includes the full continuum coefficient covariance. Wider windows (90/110 Å) and line half-widths (12/16/20 Å) are tested against both saved background revisions.',
      '- Incomplete line windows are missing, with explicit flags and hatched regions. The old Gaussian-centre labels are removed. Hα is labelled as a blended window; the abundance/BPT calculations instead use simultaneous Hα+[N II] spectral fits.',
      '- The continuum curve is scaled only for comparing shape; it is neither an independent PSF nor a pure transient profile. Its uncertainty band omits uncertainty in the display normalization. Grey top bars show the accepted continuum samples at the central spatial column; complete per-column masks are downloadable.',
      '- Trace and ±6.25-pixel nominal boundaries are labelled. The nominal boxcar is not the weighting function of optimal extraction. The displayed colour scales differ; the images cannot be compared as line ratios.','',
      'For the ±16 Å Balmer windows with 110 Å continuum bands, the fractions of signed line-window counts between ±6.25 and ±15 pixels are:','']
    for r in spatial['checks']:
        if r['outer_A']==110 and r['half_A']==16 and r['line'] in ['Hb','Ha']:
            lines.append(f"- {r['background']} {r['line']}: {100*r['fraction_outside_nominal_within_15pix']:.1f}%. These are diagnostic spatial sums, not total-host flux fractions.")
    lines += ['','## Geometry and aperture definition','',
      'Two acquisition images have accepted saved astrometric solutions. The final acquisition projects the observing-block position to raw x≈549.1 pixels; the manual extraction anchor is raw x≈547.0. Their proximity is suggestive only: grism insertion, wavelength-dependent trace geometry, coordinate transformations and registration errors have not been calibrated. The earlier acquisition has a different pointing. Saved slit information is orientation-only, with no measured slit centre. No host nucleus or compass direction is assigned. See [geometry audit](geometry_audit.json).','',
      'The first matched diagnostic boxcars were centred at −10, 0 and +10 detector pixels from the wavelength-dependent saved trace, each with radius 3 pixels. The negative aperture intersects saved masked columns at offsets about −15 to −12 pixels. A symmetric pair at ±8 pixels, with the same radius, was therefore added to obtain complete cores; the original attempts remain in the tables. The figures highlight −8, 0 and +8. Additional centred radii 6.25 and 15 test aperture dependence. Adjacent apertures can share seeing and galaxy light even though their nominal intervals do not overlap. ±2-pixel centre changes from the original choices are sensitivity tests, with no added posterior weight.','',
      'Extraction uses the existing PypeIt boxcar backend and saved sky, masks, trace and response. No sky is refitted. Complete-aperture checks reject rows with any missing weighted pixel. No host light previously subtracted with the sky is restored. Calibration, slit losses and full shared background covariance remain unresolved.','',
      'Balmer absorption is not measured by a stellar fit. Each usable full-diagnostic aperture saves hypothetical equal absorption-EW scenarios of 0, 1, 2, 3 and 5 Å using its own fitted continua. The stellar fraction is unknown; these scenarios are not dust or absorption corrections.','',
      '## Figures and reproducibility','',
      '- [Revised spatial diagnostic](spatial_line_check_revised.pdf) · [JPG](spatial_line_check_revised.jpg)',
      '- [Matched-aperture fits and residuals](matched_aperture_line_fits.pdf) · [JPG](matched_aperture_line_fits.jpg)',
      '- [Aperture and background comparison](aperture_diagnostics.pdf) · [JPG](aperture_diagnostics.jpg)',
      '- [BPT allowed regions](aperture_bpt_constraints.pdf) · [JPG](aperture_bpt_constraints.jpg)',
      '- [Complete line table](line_measurements_complete.csv), [physical diagnostics](diagnostics.json), [spatial checks](spatial_diagnostics.json), [shift sensitivity](aperture_shift_sensitivity.json). Individual spectra, fits and joint resampling draws are saved as NPZ/JSON.',
      '- [Provenance](provenance.json), [verification](verification.json), [figure checks](figure_checks.json). All input and earlier analysis hashes were checked; the synthetic tests verify numerical recovery and noise propagation, not host identity.',
      f'- [Earlier assessment]({previous}/AT2026aifq_host_assessment.md) and its original files remain unchanged.','',
      'Rerun the explicit command recorded in provenance to create another fresh revision; the analysis driver depends on the named previous adapter and its recorded numerical backend. Rendering reads saved evidence and performs no fits.','',
      'Remaining evidence: a validated acquisition-to-spectral-detector transformation with a measured slit centre and uncertainty; a justified investigation of the masked [O III] pixels; and a host-dominated stellar spectrum for absorption. Galaxy-wide properties need suitable imaging/photometry or integrated host spectroscopy.','',
      'References: [PypeIt extraction](https://pypeit.readthedocs.io/en/stable/extraction.html), [PypeIt reduction tips](https://pypeit.readthedocs.io/en/stable/reduction_tips.html), [Marino et al. 2013](https://doi.org/10.1051/0004-6361/201321956), and the installed skill’s diagnostic definitions.','']
    (out/'AT2026aifq_revised_assessment.md').write_text('\n'.join(lines))


def export_lines(out):
    prov=json.loads((out/'provenance.json').read_text());previous=Path(prov['previous_analysis'])
    z=json.loads((previous/'input_audit.json').read_text())['z_topocentric']
    with (previous/'line_measurements.csv').open() as stream:
        rest={r['line']:float(r['rest_air_A']) for r in csv.DictReader(stream)}
    groups={'Hb':'Hb','Ha':'HaNII','NII6583':'HaNII','NII6548':'HaNII',
            'OIII5007':'OIII','OIII4959':'OIII','OI6300':'OI'}
    with (out/'line_measurements.csv').open() as stream:
        original=list(csv.DictReader(stream))
    rows=[]
    apertures=[d['aperture'] for d in json.loads((out/'diagnostics.json').read_text())]
    for aperture in apertures:
        fits_=json.loads((out/(aperture+'_fits.json')).read_text());draws=np.load(out/(aperture+'_draws.npz'))
        for line in ['Hb','OIII4959','OIII5007','NII6548','Ha','NII6583','OI6300','OII3726','OII3729','SII6717','SII6731']:
            row=next((dict(r) for r in original if r['aperture']==aperture and r['line']==line),None)
            if row is None:
                row={k:'' for k in original[0]};row.update(aperture=aperture,line=line,
                    status='TELLURIC_CONTAMINATED' if line.startswith('SII') else
                    ('OUTSIDE_VALID_RESPONSE' if line.startswith('OII') else fits_[groups[line]]['status']))
            row.update(rest_air_A=rest[line],observed_air_centroid_A='',effective_sigma_km_s='',
                       conditional_profile_upper_erg_s_cm2='',limit_definition='',q16_erg_s_cm2='',q50_erg_s_cm2='',q84_erg_s_cm2='')
            if line in draws:
                models=[m for m in fits_[groups[line]]['models'] if m['status']=='OK']
                if line!='OI6300':
                    velocity=np.median([m['velocity_km_s'] for m in models])
                    row['observed_air_centroid_A']=rest[line]*(1+z)*(1+velocity/299792.458)
                    row['effective_sigma_km_s']=np.median([m['effective_sigma_km_s'] for m in models])
                if line in ['NII6583','NII6548','OI6300']:
                    row['conditional_profile_upper_erg_s_cm2']=max(m['profile_flux_upper_3sigma_1e17'] for m in models)*1e-17/(3 if line=='NII6548' else 1)
                    row['limit_definition']='Maximum conditional Delta chi2=9 profile endpoint over continua; OI fixed kinematics'
                for key,val in zip(['q16_erg_s_cm2','q50_erg_s_cm2','q84_erg_s_cm2'],np.percentile(draws[line],[16,50,84])):row[key]=val*1e-17
                if line in ['NII6548','OIII4959']:row['status']='TIED_NOT_INDEPENDENT'
            rows.append(row)
    with (out/'line_measurements_complete.csv').open('w',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('revision',type=Path);args=parser.parse_args()
    out=args.revision.resolve();diagnostics=json.loads((out/'diagnostics.json').read_text());checks=[]
    if 'runs/2026-12-07/' not in str(out):raise ValueError('Expected the named observing night')
    spatial(out,checks);fit_panels(out,checks);comparison(out,diagnostics,checks);bpt(out,diagnostics,checks)
    export_lines(out);report(out,diagnostics)
    (out/'figure_checks.json').write_text(json.dumps(checks,indent=2)+'\n')
    shutil.copy2(__file__,out/'render_driver.py')
    print('Rendered four PDF/JPG pairs and assessment:',out,flush=True)


if __name__=='__main__':main()
