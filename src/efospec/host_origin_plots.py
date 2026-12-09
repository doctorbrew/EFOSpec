"""House-style native spatial profiles; continuum scaling is for shape only."""
import numpy as np
from .figure_style import house_style, plain_tex, style
import matplotlib.pyplot as plt
from .inventory import sha256


@house_style
def plot_origin(name, result, packets, directory):
    figures = {}
    lines = [g for g in result['lines'] if g['trials']]
    for start in range(0, len(lines), 3):
        chunk = lines[start:start+3]
        fig, axes = plt.subplots(2, len(chunk), figsize=(7*len(chunk), 10), squeeze=False)
        for j, line in enumerate(chunk):
            for i, mode in enumerate(('before_sky', 'saved_sky')):
                ax = axes[i, j]
                packet = packets[f'{line["group"]}_{mode}_0_1']
                x = packet['offset']; p = packet['profile']; err = np.sqrt(packet['profile_variance'])
                near = (abs(x) <= 20) & np.isfinite(p)
                norm = float(np.max(p[near])) if near.any() else 0.
                if norm > 0:
                    ax.plot(x, p/norm, color='xkcd:red', lw=1.6, label='Line-window excess')
                    ax.fill_between(x, (p-err)/norm, (p+err)/norm, color='xkcd:red', alpha=.15)
                    cont = packet['continuum']; core = (abs(x) <= 10) & np.isfinite(cont)
                    if core.any() and np.max(cont[core]) > 0:
                        ax.plot(x, cont/np.max(cont[core]), color='xkcd:dodger blue', ls='--', label='Scaled continuum')
                    visible = (abs(x) <= 25) & np.isfinite(p+err)
                    low = min(-.05, float(np.min((p-err)[visible]/norm)))
                    high = max(1.3, float(np.max((p+err)[visible]/norm))+.1)
                    ax.set_ylim(low-.03, high)
                else:
                    ax.text(.5, .5, 'Insufficient supported line pixels', ha='center', transform=ax.transAxes)
                    ax.set_ylim(-.1, 1.3)
                ax.axhline(0, color='.6', lw=.8); ax.axvline(0, color='.4', ls=':', lw=1)
                ax.set_xlim(-25, 25); style.set_plotparams(ax, xticks=(10, 2), yticks=None)
                ax.set_title(line['group'].replace('_', ' + ')+' / '+line['status'])
                if j == 0:ax.set_ylabel(('Before saved sky' if i == 0 else 'After saved sky')+'\nScaled signal')
                if i == 1:ax.set_xlabel('Offset from selected trace [pixels]')
        handles = {}
        for ax in axes.flat:
            h, l = ax.get_legend_handles_labels()
            handles.update(zip(l, h))
        if handles:fig.legend(handles.values(), handles.keys(), ncol=2, loc='upper center', bbox_to_anchor=(.5, .955), fontsize=18, frameon=True)
        fig.suptitle(plain_tex(name)+' / narrow-line spatial origin check', fontsize=22, y=.995)
        fig.text(.5, .015, 'Continuum: shape reference, not a measured PSF. Gaps retain invalid pixels. Physical origin unconfirmed.', ha='center', fontsize=14)
        fig.subplots_adjust(left=.085, right=.985, top=.85, bottom=.11, hspace=.35, wspace=.25)
        stem = directory/f'FitHostOrigin_{start//3+1}'
        style.savefig_light(fig, stem); plt.close(fig)
        for suffix in ('.pdf', '.jpg'):
            p = stem.with_suffix(suffix); figures[str(p)] = sha256(p)
    return figures
