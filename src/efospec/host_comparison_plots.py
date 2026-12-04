"""Saved-data plots for the optional 2D-triggered host comparison."""
import numpy as np
from .figure_style import house_style, save_qc, style


def mark_halpha_blend(ax, wavelengths):
    """Mark expected component centres, not three asserted detections."""
    labels = [r'[N II] 6548', r'H$\alpha$ 6563', r'[N II] 6584']
    for wavelength, label in zip(wavelengths, labels):
        ax.axvline(wavelength, color='.35', ls=':', lw=1.2)
        ax.text(wavelength, .98, label, transform=ax.get_xaxis_transform(),
                rotation=90, ha='right', va='top', fontsize=18,
                bbox=dict(facecolor='white', edgecolor='none', alpha=.8, pad=2))


@house_style
def plot_comparison(arrays, result, background, curves, directory):
    import matplotlib.pyplot as plt
    from astropy import units as u
    from pypeit.core.wave import vactoair
    z = result['settings']['redshift']
    centre = float(vactoair(6564.61*(1+z)*u.AA).value)
    w = np.median(arrays['waveair'], axis=1)
    x = np.arange(arrays['data'].shape[1])+int(arrays['raw_spatial_origin'])
    good = (arrays['mask']==0)&np.isfinite(arrays['data'])
    display = np.where(good, arrays['data']-background, np.nan)
    use = abs(w-centre)<180
    apertures = result['apertures_raw_half_open']; sky = result['sky_bands_raw_half_open']
    fig, ax = plt.subplots(1,2,figsize=(20,8),layout='constrained')
    vmax = max(1., float(np.nanpercentile(abs(display[use]),99)))
    mesh = ax[0].pcolormesh(w[use],x,display[use].T,cmap='RdBu_r',
        vmin=-vmax,vmax=vmax,rasterized=True,shading='auto')
    fig.colorbar(mesh,ax=ax[0],label='Electrons / pixel',fraction=.05,pad=.02)
    ax[0].plot(w[use],arrays['trace'][use]+x[0],color='black',ls='--',lw=3)
    colors = ['xkcd:dodger blue','xkcd:red']
    labels = ['Transient position + local host','Nearby host region']
    for (a,b),c in zip(apertures,colors):
        ax[0].axhspan(a-.5,b-.5,facecolor='none',edgecolor=c,lw=4.5)
    for a,b in sky:
        ax[0].axhspan(a-.5,b-.5,color='.5',alpha=.15)
    limits = (sky[0][0]-5,sky[1][1]+5)
    ax[0].set(xlabel='Observed air wavelength (Angstrom)',ylabel='Raw spatial pixel',
              ylim=limits,title=result['object']+' (2-D Trace)')
    for curve,c,label in zip(curves,colors,labels):
        ax[1].errorbar(curve['wave'],curve['flux'],yerr=curve['sigma'],fmt='none',ecolor=c,alpha=.4,elinewidth=.7)
        ax[1].plot(curve['wave'],curve['flux'],ls='none',marker='o',ms=5,mfc='white',mec=c,label=label)
        ax[1].plot(curve['wave'],curve['model'],color=c,lw=2)
    ax[1].set(xlim=(centre-130,centre+110),xlabel='Observed air wavelength (Angstrom)',
              ylabel='Aperture counts (electrons)',title=rf'H$\alpha$ + [N II] / z = {z:.5f}')
    low, high = ax[1].get_ylim()
    ax[1].set_ylim(low, high+.45*(high-low))
    # Redshift vacuum rest wavelengths first, then convert to the displayed air
    # convention. Labels use the conventional rounded rest-air names.
    centres = vactoair(np.array([6549.86,6564.61,6585.27])*(1+z)*u.AA).value
    for axis in (ax[0],ax[1]):
        mark_halpha_blend(axis, centres)
    style.styled_legend(ax[1],loc='upper center',bbox_to_anchor=(.5,-.2),ncol=2,markerscale=2)
    save_qc(fig,directory,'paired-trace',result['object'],preserve_legends=True)
    plt.close(fig)
