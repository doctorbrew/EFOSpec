"""Read-only evidence plots for weak lines, including unsearched setups."""
from pathlib import Path
import numpy as np
import matplotlib.pyplot as plt
from scipy.ndimage import median_filter
from .figure_style import house_style, save_qc, style
from .inventory import sha256
from .host_redshift import TERRESTRIAL_WINDOWS


@house_style
def plot_review(record, review, a, directory):
    w,f,e=[a[k] for k in ('wave_vacuum','counts','sigma')]
    fig,axes=plt.subplots(2,1,figsize=(18,11),layout='constrained')
    ax=axes[0];ax.plot(w,f,color='xkcd:red',lw=.8)
    ax.fill_between(w,f-e,f+e,color='xkcd:red',alpha=.15)
    for lo,hi in TERRESTRIAL_WINDOWS:ax.axvspan(lo,hi,color='0.5',alpha=.15)
    ax.set(xlim=(w.min(),w.max()),ylabel='Counts (electrons)',title='Exploratory trace aperture: +/-10 pixels / review only')
    x=a['spatial_pixel'];keep=abs(x-np.median(a['trace'])-x[0])<=35
    im=a['rectified_sky_subtracted'][:,keep]
    residual=im-median_filter(np.where(np.isfinite(im),im,0),size=(61,1))
    finite=abs(residual[np.isfinite(residual)]);lim=max(float(np.percentile(finite,98.5)),1e-12) if len(finite) else 1.
    ax=axes[1];ax.pcolormesh(w,x[keep],residual.T,cmap=style.HIROSHIGE_R,vmin=-lim,vmax=lim,shading='nearest',rasterized=True)
    ax.plot(w,a['trace']+x[0],color='xkcd:dodger blue',ls='--',lw=1)
    ax.set(xlim=(w.min(),w.max()),xlabel=r'Observed vacuum wavelength ($\mathrm{\AA}$)',ylabel='Spatial pixel (raw -99)',title='Continuum-subtracted 2D / percentile display limits')
    stem=save_qc(fig,directory,'host-review',record['object']);plt.close(fig)
    paths=[stem.with_suffix(s) for s in ('.pdf','.jpg')]+[Path(directory)/'host-review.png']
    panels = []
    if review['hypotheses']:
        panels.append(('weak-line-hypothesis', 0, review['hypotheses'][0]))
    systems = [(s['offset_pixels'], h) for s in review.get('offset_review', {}).get('strips', [])
               for h in s['hypotheses']]
    if systems:
        # Choose one illustration only. All hypotheses stay in the review record.
        offset, system = max(systems, key=lambda pair: (len(pair[1]['groups']),
                                                        min(pair[1]['spatial_snr'])))
        panels.append(('offset-line-hypothesis', offset, system))
    for kind, offset, hypothesis in panels:
        groups=hypothesis['groups']
        fig,axes=plt.subplots(2,len(groups),squeeze=False,figsize=(6*len(groups),10),layout='constrained')
        for j,g in enumerate(groups):
            ax=axes[0,j];wave=np.array(g['wave']);flux=np.array(g['counts']);sigma=np.array(g['sigma'])
            ax.plot(wave,flux,color='xkcd:red',lw=1);ax.fill_between(wave,flux-sigma,flux+sigma,color='xkcd:red',alpha=.15)
            ax.plot(wave,g['model'],color='xkcd:dodger blue',lw=1.5)
            ax.set(xlim=(wave.min(),wave.max()),title=g['group']+f" / local SNR {g['snr']:.1f}"+(' / poor fit' if g['chi2_reduced']>3 else ''),ylabel='Counts' if j==0 else '')
            ax=axes[1,j];on=(w>=wave.min())&(w<=wave.max());cut=im[on]
            cut=cut-np.nanmedian(cut,axis=0);vals=abs(cut[np.isfinite(cut)])
            limit=max(float(np.percentile(vals,98)),1e-12) if len(vals) else 1.
            ax.pcolormesh(w[on],x[keep],cut.T,cmap=style.HIROSHIGE_R,vmin=-limit,vmax=limit,shading='nearest',rasterized=True)
            ax.plot(w[on],a['trace'][on]+x[0],color='xkcd:dodger blue',ls='--',lw=1)
            if offset:
                ax.plot(w[on], a['trace'][on]+x[0]+offset, color='xkcd:red', ls=':', lw=1.5)
            ax.set(xlim=(wave.min(),wave.max()),xlabel=r'Vacuum wavelength ($\mathrm{\AA}$)',ylabel='Spatial pixel (raw -99)' if j==0 else '',title='2D excess / display limits')
        label = f' / strip {offset:+d} px (dotted)' if offset else ''
        fig.suptitle(record['object']+label+f" / tentative z = {hypothesis['z_hypothesis']:.4f} / review only",fontsize=24)
        stem=save_qc(fig,directory,kind,record['object']);plt.close(fig)
        paths += [stem.with_suffix(s) for s in ('.pdf','.jpg')]+[Path(directory)/(kind+'.png')]
    return {str(p):sha256(p) for p in paths}
