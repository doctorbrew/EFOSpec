"""House-style arc IDs and residuals. Native wavelengths are vacuum; IRAF are air."""
from pathlib import Path
import sys
import numpy as np


def _style():
    import matplotlib
    matplotlib.use('Agg')
    root = Path(__file__).resolve().parents[2]
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    import plot_style
    plot_style.apply_style()
    return plot_style


def plot_native_arc(spectrum, fit, record, output):
    style = _style()
    import matplotlib.pyplot as plt
    spectrum = np.asarray(spectrum)
    fig, axes = plt.subplots(2, 1, figsize=(15, 10), layout='constrained', sharex=True,
                             gridspec_kw={'height_ratios':[2,1]})
    x = np.arange(len(spectrum))
    axes[0].plot(x, spectrum, color='.4', lw=1)
    label = 'Accepted arc identification' if fit is not None else 'FAILED arc identification'
    axes[0].set_title(f"{record['grism']}: {label} (vacuum wavelengths)")
    axes[0].set_ylabel('Arc counts')
    if fit is not None:
        used = np.asarray(fit.pypeitfit.gpm, bool)
        pixels, refs = np.asarray(fit.pixel_fit), np.asarray(fit.wave_fit)
        residual = fit.pypeitfit.eval(pixels/(len(spectrum)-1))-refs
        for mask, color, name in [(used,'xkcd:dodger blue','Used IDs'),
                                  (~used,'xkcd:red','Rejected IDs')]:
            if not mask.any(): continue
            axes[0].plot(pixels[mask],np.interp(pixels[mask],x,spectrum),'o',
                         mfc='white',mec=color,ms=7,label=name)
            axes[1].plot(pixels[mask],residual[mask],'o',mfc='white',mec=color,ms=7)
        for index, (pixel, ref) in enumerate(zip(pixels[used],refs[used])):
            axes[0].annotate(f'{ref:.1f}',(pixel,np.interp(pixel,x,spectrum)),
                             xytext=(0,12+18*(index%2)),textcoords='offset points',
                             rotation=90,ha='center',va='bottom',fontsize=12)
        axes[0].margins(y=.4)
        axes[0].legend(fontsize=18)
    else:
        axes[1].text(.5,.5,'No accepted wavelength solution; inspect identification.json',
                     ha='center',va='center',transform=axes[1].transAxes,fontsize=15)
    axes[1].axhline(0,color='.5',lw=1)
    axes[1].set_ylabel(r'Fit $-$ reference (\AA)')
    axes[1].set_xlabel('Spectral pixel (zero based)')
    for ax in axes:
        ax.set_xlim(0,max(1,len(spectrum)-1))
        style.set_plotparams(ax,xticks=(200,50),yticks=None)
    style.savefig(fig,Path(output)/'arc-identification')
    plt.close(fig)
    return ['arc-identification.pdf','arc-identification.jpg']


def plot_legacy_arc(packet, output):
    """Render saved trial/final records without importing PyRAF in the plot runtime."""
    import json
    packet = Path(packet)
    record = json.loads(packet.read_text())
    with np.load(packet.parent/'spectrum.npz') as data:
        spectrum, pixels = data['spectrum'], data['pixels']
    style = _style()
    import matplotlib.pyplot as plt
    attempts = record['attempts']
    fig, axes = plt.subplots(len(attempts),1,figsize=(15,5*len(attempts)),
                             layout='constrained',squeeze=False)
    for index, attempt in enumerate(attempts):
        ax = axes[index,0]
        ax.plot(pixels,np.where(spectrum>0,spectrum,np.nan),color='.4',lw=1)
        color = {'accepted':'xkcd:dodger blue','failed':'xkcd:red'}.get(attempt['status'],'.35')
        rows = attempt.get('records',[])
        if rows:
            features = [r for r in rows[0]['features'] if r['weight']>0]
            for i, row in enumerate(features):
                px, ref = row['pixel'],row['reference']
                ax.axvline(px,color=color,alpha=.7,lw=1)
                ax.text(px,.97-.13*(i%2),f'{ref:.1f}',rotation=90,
                        transform=ax.get_xaxis_transform(),ha='right',va='top',fontsize=12,color=color)
        ax.set_title(f"{record['grism']}: {attempt['method'].replace('_',' ')} ({attempt['status']})")
        ax.set_ylabel('Arc counts')
        ax.set_xlabel(r'Detector spectral pixel; labels: air wavelength (\AA)')
        ax.set_xlim(float(pixels[0]),float(pixels[-1]))
        ax.set_yscale('log')
        from matplotlib.ticker import MultipleLocator
        ax.xaxis.set_major_locator(MultipleLocator(200))
        ax.xaxis.set_minor_locator(MultipleLocator(50))
        style.set_plotparams_log(ax,axis='y')
    style.savefig(fig,Path(output)/'arc-identification')
    plt.close(fig)
    return ['arc-identification.pdf','arc-identification.jpg']
