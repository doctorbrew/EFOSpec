"""Presentation of saved near-trace line fits; no extraction or line fitting."""
from pathlib import Path
import numpy as np
from .figure_style import house_style, save_qc
from .inventory import sha256
import matplotlib.pyplot as plt
from matplotlib.colors import AsinhNorm

LABEL={'Hbeta':r'H$\beta$','OIII':'[O III] 4959, 5007',
       'Halpha_NII':r'H$\alpha$ + [N II]','Halpha':r'H$\alpha$ (conditional)', 'Hgamma':r'H$\gamma$ (weak)'}

def spatial_data(a,image,group):
    wave=a['wave_vacuum'];centres=np.array(group['observed_vacuum_angstrom'])
    # Use the strongest member for spatial comparison, rather than summing
    # unrelated continuum windows of adjacent components.
    strongest=int(np.argmax(group['component_snr']));centre=centres[strongest]
    fwhm=group['observed_fwhm_angstrom']
    distance=abs(wave-centre)
    on=distance<max(7.,fwhm*.6)
    inner=max(35.,fwhm*1.6);outer=max(90.,fwhm*2.7)
    off=((wave>centres.min()-outer)&(wave<centres.min()-inner))|((wave>centres.max()+inner)&(wave<centres.max()+outer))
    # Linear spectral continuum independently per spatial column.
    continuum=np.full_like(image,np.nan)
    X=np.column_stack([np.ones(off.sum()),(wave[off]-centre)/100.])
    for j in range(image.shape[1]):
        valid=np.isfinite(image[off,j]);
        if valid.sum()<6:continue
        beta=np.linalg.lstsq(X[valid],image[off,j][valid],rcond=None)[0]
        continuum[:,j]=beta[0]+beta[1]*(wave-centre)/100.
    residual=image-continuum
    profile=np.nanmean(residual[on],axis=0)
    variance=a['rectified_variance']
    count=np.isfinite(variance[on]).sum(axis=0)
    # Display noise includes both line and sampled continuum; correlated sky and
    # continuum fitting covariance remain uncalibrated, not a significance test.
    perr=np.sqrt(np.nansum(variance[on],axis=0)/np.maximum(count,1)**2+
                  np.nanmedian(variance[off],axis=0)/max(1,off.sum()))
    offset=np.arange(image.shape[1])-np.median(a['trace'][on])
    spatial_cont=np.nanmean(continuum[on],axis=0)
    return residual,profile,perr,offset,spatial_cont

@house_style
def plot_review(name,a,flux,error,image,groups,directory,z):
    fig=plt.figure(figsize=(23,15))
    outer=fig.add_gridspec(2,3,height_ratios=(2.1,1),hspace=.38,wspace=.28,top=.81)
    axes=np.empty((3,3),dtype=object)
    for col in range(3):
        pair=outer[0,col].subgridspec(2,1,hspace=.12)
        axes[0,col]=fig.add_subplot(pair[0])
        axes[1,col]=fig.add_subplot(pair[1],sharex=axes[0,col])
        axes[2,col]=fig.add_subplot(outer[1,col])
    fig.suptitle(name+rf' / Near-trace emission review / $z_{{\rm topo}}\simeq {z:.5f}$',fontsize=25,y=.99)
    spatial=[]
    for col,g in enumerate(groups):
        w=np.array(g['wave']);f=np.array(g['counts']);e=np.array(g['sigma'])
        # Keep masked wavelength gaps visible; never connect missing data bins.
        keep=(a['wave_vacuum']>=w.min())&(a['wave_vacuum']<=w.max())
        dw,df,de=a['wave_vacuum'][keep],flux[keep],error[keep]
        ax=axes[0,col];ax.step(dw,df,where='mid',color='xkcd:red',lw=1.4,label='Data')
        ax.fill_between(dw,df-de,df+de,color='xkcd:red',alpha=.15,step='mid')
        ax.plot(w,g['model'],color='xkcd:dodger blue',lw=2,label='Local fit')
        ax.set_xlim(w.min(),w.max());ax.tick_params(axis='x',which='both',labelbottom=False,labeltop=False)
        ax.set_ylabel('Counts (electrons)' if col==0 else '')
        flag=' / telluric overlap' if g['group']=='Halpha_NII' else ''
        ax.set_title('Extracted 1-D Spectrum')
        bounds=ax.get_position()
        fig.text((bounds.x0+bounds.x1)/2,.855,LABEL[g['group']]+flag,
                 ha='center',fontsize=20)
        for centre in g['observed_vacuum_angstrom']:ax.axvline(centre,color='.35',ls=':',lw=1)
        residual,p,pe,dx,cont=spatial_data(a,image,g)
        wave=a['wave_vacuum'];choose=(wave>=w.min())&(wave<=w.max())
        # Native rectified spatial columns; relabel by local trace location.
        cols=abs(dx)<=25;im=residual[choose][:,cols].T
        limit=np.nanpercentile(abs(im),98.5)
        ax=axes[1,col];ax.pcolormesh(wave[choose],dx[cols],im,shading='nearest',cmap='RdBu_r',
            norm=AsinhNorm(linear_width=max(limit/5,1.),vmin=-limit,vmax=limit),rasterized=True)
        ax.plot(wave[choose],a['trace'][choose]-np.median(a['trace'][abs(wave-g['observed_vacuum_angstrom'][np.argmax(g['component_snr'])])<max(7,g['observed_fwhm_angstrom']*.6)]),color='k',ls='--',lw=1.5)
        ax.set_xlim(w.min(),w.max());ax.set_ylim(-25,25);ax.set_xlabel(r'Vacuum wavelength ($\mathrm{\AA}$)')
        ax.set_ylabel('Pixels from SN trace' if col==0 else '');ax.set_title('Pre-Processed 2-D Spectrum',pad=4)
        ax=axes[2,col];ax.plot(dx,p,color='xkcd:red',lw=1.8,label='Line excess')
        ax.fill_between(dx,p-pe,p+pe,color='xkcd:red',alpha=.15)
        inside=abs(dx)<=8;scale=np.nanmax(p[inside])/np.nanmax(cont[inside])
        ax.plot(dx,cont*scale,color='xkcd:dodger blue',ls='--',lw=2,label='Scaled continuum')
        ax.axvline(0,color='.3',ls=':',lw=1);ax.axhline(0,color='.6',lw=.8)
        ax.set_xlim(-25,25);region=abs(dx)<=25
        low=np.nanmin((p-pe)[region]);high=np.nanmax((p+pe)[region]);span=high-low
        ax.set_ylim(low-.1*span,high+.35*span)
        ax.set_xlabel('Pixels from SN trace');ax.set_ylabel('Mean excess (electrons)' if col==0 else '')
        ax.set_title('Spatial profile of strongest component')
        spatial.append(dict(group=g['group'],offset_pixels=dx.tolist(),line_profile=np.nan_to_num(p).tolist(),
            profile_error_approx=np.nan_to_num(pe).tolist(),scaled_continuum=np.nan_to_num(cont*scale).tolist(),
            note='Display uncertainties omit spatial-background and continuum covariance.'))
    from matplotlib.lines import Line2D
    fig.legend(handles=[Line2D([],[],color='xkcd:red',label='Data / line excess'),
        Line2D([],[],color='xkcd:dodger blue',label='Fit / scaled continuum (dashed)')],
        loc='upper center',bbox_to_anchor=(.5,.95),ncol=2,fontsize=18,frameon=True,shadow=True,fancybox=True)
    stem=save_qc(fig,directory,'near_trace_lines',name,preserve_legends=True)
    plt.close(fig)
    return {str(stem.with_suffix(s)):sha256(stem.with_suffix(s)) for s in ['.pdf','.jpg']},spatial
