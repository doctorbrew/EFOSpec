"""House-style views of saved-sky matched apertures; no extraction here."""
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

from .figure_style import house_style, save_qc
from .image_display import image_normalization
from .spectrum_display import spectrum_limits
from .nearby_light_metrics import LINES

COLORS = ['xkcd:dodger blue', 'xkcd:red']


def binned(s, width=30.):
    """Display-only inverse-variance bins; files keep native samples."""
    wave = s['wave_air']
    edges = np.arange(np.floor(wave[0]/width)*width, wave[-1]+width, width)
    xx, yy, ee = [], [], []
    for lo, hi in zip(edges[:-1], edges[1:]):
        k = (wave >= lo) & (wave < hi) & s['valid_flux'] & (s['flux_sigma'] > 0)
        if k.sum() < 3:
            xx.append((lo+hi)/2); yy.append(np.nan); ee.append(np.nan)
            continue
        weight = 1/s['flux_sigma'][k]**2
        xx.append(np.average(wave[k], weights=weight))
        yy.append(np.average(s['flux'][k], weights=weight))
        ee.append(1/np.sqrt(weight.sum()))
    return np.array(xx), np.array(yy), np.array(ee)


@house_style
def plot_comparison(output, target, arrays, spectra, config, metrics):
    selected = [spectra['main'], spectra['nearby']]
    labels = [f"Main trace, radius {config['radius']:g} pixels", f"Nearby region, offset {config['offset']:+g} pixels"]
    scales = [metrics[name]['continuum_mean_flux'] for name in ('main', 'nearby')]
    normalized = all(v is not None and v > 0 for v in scales)
    fig, axes = plt.subplots(2 if normalized else 1, 1, figsize=(17, 12 if normalized else 7), squeeze=False)
    axes = axes[:, 0]
    fig.subplots_adjust(hspace=.55, bottom=.16)
    for s, color, label in zip(selected, COLORS, labels):
        axes[0].plot(s['wave_air'], s['flux']/1e-16, color=color, lw=1, label=label)
        axes[0].fill_between(s['wave_air'], (s['flux']-s['flux_sigma'])/1e-16,
                             (s['flux']+s['flux_sigma'])/1e-16, color=color, alpha=.12)
    axes[0].set_ylabel(r'$F_\lambda$ ($10^{-16}$ erg s$^{-1}$ cm$^{-2}$ $\mathrm{\AA}^{-1}$)')
    axes[0].set_title(f'{target} / Matched-aperture spectra, saved PypeIt sky')
    axes[0].set_ylim(*spectrum_limits(np.concatenate([s['flux'] for s in selected])/1e-16))
    if normalized:
        values = []
        for s, scale, color, label in zip(selected, scales, COLORS, labels):
            w, y, e = binned(s)
            values.append(y/scale)
            axes[1].plot(w, y/scale, color=color, lw=1.5, label=label)
            axes[1].fill_between(w, (y-e)/scale, (y+e)/scale, color=color, alpha=.13)
        axes[1].set_ylim(*spectrum_limits(np.concatenate(values)))
        axes[1].set_ylabel('Continuum-normalized flux')
        axes[1].set_title('Shape comparison / 30-Angstrom bins')
    for ax in axes:
        ax.set_xlim(selected[0]['wave_air'][0], selected[0]['wave_air'][-1])
        ax.set_xlabel(r'Observed air wavelength ($\mathrm{\AA}$)')
    save_qc(fig, output, 'spectra_comparison', target)
    plt.close(fig)

    a = arrays
    wave = np.median(a['waveair'], axis=1)
    x = np.arange(a['data'].shape[1])
    valid = (a['mask'] == 0) & ~a['processed_bad_pixels'].astype(bool) & np.isfinite(a['data']) & (a['ivar'] > 0)
    image = np.where(valid, a['data']-a['sky'], np.nan)
    fig, axes = plt.subplots(2, 1, figsize=(17, 12))
    fig.subplots_adjust(hspace=.5, bottom=.16)
    norm, _ = image_normalization(image.T, cmap='gray_r', bright_percentile=99.)
    axes[0].pcolormesh(wave, x, image.T, cmap='gray_r', norm=norm, shading='nearest', rasterized=True)
    for s, color, label in zip(selected, COLORS, labels):
        axes[0].plot(wave, s['trace_window'], color=color, ls='--', lw=1.3, label=label)
        axes[0].plot(wave, s['trace_window']-config['radius'], color=color, lw=.7)
        axes[0].plot(wave, s['trace_window']+config['radius'], color=color, lw=.7)
    for name, s in spectra.items():
        if name.startswith('trial_'):
            axes[0].plot(wave, s['trace_window'], color='.5', ls=':', lw=.7)
    low = min(s['trace_window'].min() for s in spectra.values())-config['radius']-12
    high = max(s['trace_window'].max() for s in spectra.values())+config['radius']+12
    axes[0].set(xlim=(wave[0], wave[-1]), ylim=(max(-.5, low), min(len(x)-.5, high)),
        xlabel=r'Air wavelength ($\mathrm{\AA}$)', ylabel='Window spatial pixel',
        title=f'{target} / Apertures on the saved sky-subtracted 2D spectrum')
    offsets = np.arange(np.floor(min(0., *config['trial_offsets'], config['offset'])-config['radius']-12),
                        np.ceil(max(0., *config['trial_offsets'], config['offset'])+config['radius']+13))
    rows = (wave > config['continuum'][0]) & (wave < config['continuum'][1]) & a['sky_valid_rows'].astype(bool)
    for lo, hi in config['exclude']:
        rows &= ~((wave > lo) & (wave < hi))
    # Retain masked spatial pixels as gaps instead of interpolating through them.
    aligned = [np.interp(a['trace'][row]+offsets, x, image[row], left=np.nan, right=np.nan) for row in np.where(rows)[0]]
    if aligned:
        with np.errstate(invalid='ignore'):
            import warnings
            with warnings.catch_warnings():
                warnings.simplefilter('ignore', RuntimeWarning)
                profile = np.nanmedian(aligned, axis=0)
        axes[1].plot(offsets, profile, color='.25', lw=2, label='Median continuum profile')
    else:
        axes[1].text(.5, .5, 'No valid rows in the selected continuum band', transform=axes[1].transAxes, ha='center')
    for centre, color, label in zip([0., config['offset']], COLORS, labels):
        axes[1].axvspan(centre-config['radius'], centre+config['radius'], color=color, alpha=.2, label=label)
        axes[1].axvline(centre, color=color, ls='--', lw=1.2)
    axes[1].set(xlim=(offsets[0], offsets[-1]), xlabel='Spatial offset from saved main trace (pixels)',
                ylabel='Electrons / spatial pixel', title='Spatial profile and matched apertures')
    save_qc(fig, output, 'aperture_geometry', target)
    plt.close(fig)

    if config['redshift'] is None:
        return
    available = [(name, d) for name, d in LINES.items() if any(
        metrics[key]['lines'][name]['status'] != 'unavailable' for key in ('main', 'nearby'))]
    if not available:
        return
    fig, axes = plt.subplots(1, len(available), figsize=(9*len(available), 7), squeeze=False)
    fig.subplots_adjust(wspace=.35, bottom=.25)
    for ax, (name, (rest, half, _)) in zip(axes[0], available):
        centre = rest*(1+config['redshift'])
        lo, hi = centre-2*half, centre+2*half
        for s, scale, color, label in zip(selected, scales, COLORS, labels):
            scale = scale if normalized else 1e-16
            k = (s['wave_vacuum'] >= lo) & (s['wave_vacuum'] <= hi)
            ax.step(s['wave_vacuum'][k], s['flux'][k]/scale, where='mid', color=color, lw=1.5, label=label)
            ax.fill_between(s['wave_vacuum'][k], (s['flux'][k]-s['flux_sigma'][k])/scale,
                            (s['flux'][k]+s['flux_sigma'][k])/scale, color=color, alpha=.15, step='mid')
        ax.axvline(centre, color='.4', ls=':', lw=1)
        ax.set(xlim=(lo, hi), xlabel=r'Vacuum wavelength ($\mathrm{\AA}$)',
               ylabel='Continuum-normalized flux' if normalized else r'$F_\lambda$ ($10^{-16}$ cgs / $\mathrm{\AA}$)',
               title=name.replace('_', ' + ')+' / fixed redshift')
    handles, legend_labels = axes[0, 0].get_legend_handles_labels()
    fig.legend(handles, legend_labels, loc='lower center', ncol=2, fontsize=18,
               frameon=True, fancybox=True, shadow=True, framealpha=.9)
    save_qc(fig, output, 'line_comparison', target, preserve_legends=True)
    plt.close(fig)
