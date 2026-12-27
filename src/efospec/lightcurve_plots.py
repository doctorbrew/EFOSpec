"""Photometric context: signed difference flux and separate TNS magnitudes."""
import math

from .figure_style import house_style, style


def filter_color(survey, band):
    """Use physical filter names, independent of which bands share a panel."""
    aliases = {'cyan-ATLAS': 'ATLAS-c', 'orange-ATLAS': 'ATLAS-o'}
    key = aliases.get(band, band)
    if band.endswith('-P1') and band[:-3] in ('g', 'r', 'i', 'z', 'y'):
        key = band[:-3]
    if survey.lower() == 'atlas':
        key = 'ATLAS-' + band
    if survey.lower() == 'ztf':
        key = 'ZTF-' + band
    # Broad filters have no canonical single-band hue; keep stable distinct hues.
    if key in ('L-GOTO', 'w-P1'):
        return style.HIROSHIGE_R(.05 if key == 'L-GOTO' else .7)
    return style.band_color(key)


def _marker(survey, band):
    if survey.lower() == 'tns':
        survey = band.rsplit('-', 1)[-1]
    return {'ztf': 'o', 'lsst': 's', 'rubin': 's', 'atlas': 'D',
            'p1': '^', 'goto': 'p'}.get(survey.lower(), 'h')


def _palette(rows):
    # Share a hue across surveys and TNS aliases for the same filter.
    groups = {(p.get('survey', 'TNS'), p['band']) for p in rows}
    keys = {group: filter_color(*group) for group in groups}
    order = {band: i for i, band in enumerate('ugrizy')}
    ordered = sorted(groups, key=lambda g: (order.get(g[1].split('-')[0], 6), g))
    # Keep cyan on the blue end and orange on the red end in mixed plots.
    if {('atlas', 'c'), ('atlas', 'o')} <= groups:
        ordered = [('atlas', 'c'), ('atlas', 'o')] + ordered
    hues = list(dict.fromkeys(keys[group] for group in ordered))
    if len(hues) == 1:
        return keys
    if len(hues) == 2:
        colors = ['xkcd:dodger blue', 'xkcd:red']
    else:
        # Keep the near-white centre of Hiroshige off the white plot background.
        positions = [.02, 1., .75, .27, .14, .88, .35, .65]
        colors = [style.HIROSHIGE_R(pos) for pos in positions]
        if len(hues) > len(colors):
            colors = [style.HIROSHIGE_R(i/(len(hues)-1)) for i in range(len(hues))]
    palette = dict(zip(hues, colors))
    return {group: palette[key] for group, key in keys.items()}


def _magnitude_axis(ax):
    """Place AB labels at their positive microJy positions on a signed linear axis."""
    from matplotlib.ticker import NullLocator
    low, high = ax.get_ylim()
    if high <= 0:
        return
    # Match the 23.9 microJy zero point used by lightcurves.normalize.
    # Near zero, magnitude intervals compress. Skip labels that would overlap.
    brightest = math.ceil(2*(23.9 - 2.5*math.log10(high))) / 2
    ticks, labels = [], []
    for i in range(10):
        mag = brightest + .5*i
        flux = 10**((23.9-mag)/2.5)
        if flux <= max(low, .025*(high-low)):
            break
        if not ticks or ticks[-1]-flux >= .1*(high-low):
            ticks.append(flux)
            labels.append(f'{mag:g}')
    if ticks:
        ax.tick_params(axis='y', which='both', right=False)
        right = ax.secondary_yaxis('right')
        right.set_yticks(ticks, labels)
        right.yaxis.set_minor_locator(NullLocator())
        right.set_ylabel('AB magnitude (difference flux)')
        right.tick_params(direction='in', length=9, width=1.6, labelsize=style.tick_label_size())


@house_style
def draw(data, folder):
    import matplotlib.pyplot as plt
    from matplotlib.ticker import MaxNLocator
    from matplotlib.lines import Line2D
    atlas = data.get('atlas', {})
    series = atlas.get('bins', atlas.get('points', []))
    first = min(data['spectrum_mjd_utc'])
    window = (first - 90, first + 30)
    panels = []
    for key, label, rows in [
        ('points', 'Difference flux ($\\mu$Jy)', data['points'] + [p for p in series if p['mode'] == 'difference']),
        ('direct', 'ATLAS direct flux ($\\mu$Jy)', [p for p in series if p['mode'] == 'direct']),
        ('tns', 'TNS-reported AB magnitude', data['tns']),
    ]:
        if not rows:
            continue
        if any(p.get('survey') == 'atlas' for p in rows):
            nearby = [p for p in rows if window[0] <= p['mjd_utc'] <= window[1]]
            if nearby and len(nearby) < len(rows):
                panels.append((key, label, nearby, True))
        panels.append((key, label, rows, False))
    fig, axes = plt.subplots(len(panels), 1, figsize=(13, 6*len(panels)), squeeze=False)
    palette = _palette(data['points'] + data['tns'] + series)
    discovery = data.get('tns_discovery')
    t0 = discovery['mjd_utc'] if discovery else min(data['spectrum_mjd_utc'])
    origin = 'TNS discovery' if discovery else 'NTT spectrum'
    try:
        for ax, (key, ylabel, rows, zoom) in zip(axes[:,0], panels):
            if key=='tns':ax.invert_yaxis()
            groups = sorted({(p.get('survey','TNS'),p['band']) for p in rows},
                            key=lambda group: (group[0], 'ugrizy'.find(group[1]), group[1]))
            colors=[palette[group] for group in groups]
            handles=[]
            for (survey,band),color in zip(groups,colors):
                selected=[p for p in rows if (p.get('survey','TNS'),p['band'])==(survey,band)]
                label = band if key == 'tns' else survey.upper()+' '+band
                if survey == 'atlas' and atlas.get('bins'):
                    label += ' nightly'
                marker = _marker(survey, band)
                handles.append(Line2D([], [], marker=marker, ls='none', color=color, label=label))
                if survey == 'atlas':
                    x = [p['mjd_utc'] - t0 for p in selected]
                    y = [p['flux_ujy'] for p in selected]
                    ax.errorbar(x, y, yerr=[p['error_ujy'] for p in selected], fmt='none',
                                ecolor=color, elinewidth=.7, capsize=3, capthick=.5, alpha=.4, zorder=1)
                    ax.plot(x, y, marker=marker, ls='none', ms=9, mfc='white', mec=color, mew=1.6, zorder=4)
                    continue
                for p in selected:
                    x=p['mjd_utc']-t0
                    is_limit = p.get('kind')=='limit' if key=='points' else p['magnitude'] is None
                    y=(p['limit_ujy'] if is_limit else p['flux_ujy']) if key=='points' else (p['limit'] if is_limit else p['magnitude'])
                    if is_limit:
                        # In flux this is an upper bound; in magnitude a lower bound.
                        ax.errorbar([x],[y],yerr=[max(abs(y)*.07,.2) if key=='points' else .2],
                            uplims=key=='points',lolims=key=='tns',fmt='none',color=color,ecolor=color,
                            alpha=.45,capsize=3)
                        ax.plot([x],[y],marker='v',mfc=color,mec=color,ls='none',alpha=.6,ms=7)
                    else:
                        err=p['error_ujy'] if key=='points' else p['error']
                        if err is not None and err>0:
                            ax.errorbar([x],[y],yerr=[err],fmt='none',color=color,ecolor=color,
                                elinewidth=.7,capsize=3,capthick=.5,alpha=.4,zorder=1)
                        forced = p.get('kind') == 'forced'
                        ax.plot([x], [y], marker=marker, ls='none', ms=11 if forced else 8,
                                mfc='none' if forced else color, mec=color if forced else 'xkcd:dark',
                                mew=2 if forced else .1, zorder=4 if forced else 5)
            if key!='tns':ax.axhline(0,color='.65',lw=.8)
            for mjd in data['spectrum_mjd_utc']:
                ax.axvline(mjd-t0,color='.4',ls='--',lw=1,label='NTT spectrum')
            ax.annotate('NTT spectrum', xy=(min(data['spectrum_mjd_utc'])-t0, .97),
                        xycoords=('data', 'axes fraction'), xytext=(-5, 0),
                        textcoords='offset points', rotation=90, va='top', ha='right',
                        fontsize=13, color='.4')
            if discovery and (not zoom or window[0] <= t0 <= window[1]):
                x = discovery['mjd_utc'] - t0
                ax.axvline(x, color='.2', ls=':', lw=1.8, label='TNS discovery')
                ax.annotate('TNS discovery / '+discovery['discovery_date'][:10]+' UTC',
                            xy=(x, .97), xycoords=('data', 'axes fraction'),
                            xytext=(5, 0), textcoords='offset points', rotation=90,
                            va='top', ha='left', fontsize=13, color='.2',
                            bbox=dict(facecolor='white', edgecolor='none', alpha=.8, pad=2))
            ax.set_xlabel(f'Days since {origin} (MJD UTC {t0:.5f})')
            ax.set_ylabel(ylabel)
            ax.autoscale_view()
            if zoom:
                ax.set_xlim(window[0] - t0, window[1] - t0)
                ax.set_title('Around the first NTT spectrum', fontsize=17)
            else:
                lo, hi = ax.get_xlim()
                ax.set_xlim(min(lo, -1), max(hi, 1))
            ticks=MaxNLocator(6).tick_values(*ax.get_xlim());step=ticks[1]-ticks[0]
            style.set_plotparams(ax,xticks=(step,step/4),yticks=None,grid=False,fs=18)
            if key != 'tns':
                if key == 'points' and any((p['limit_ujy'] if p['kind']=='limit' else p['flux_ujy']) > 0 for p in rows):
                    _magnitude_axis(ax)
                kinds = {p['kind'] for p in rows}
                symbols = {_marker(*group) for group in groups}
                sample = symbols.pop() if len(symbols) == 1 else 'o'
                for kind, label, symbol in [('forced', 'Forced', sample), ('detection', 'Alert', sample),
                                            ('limit', 'Upper limit', 'v')]:
                    if kind in kinds:
                        handles.append(Line2D([], [], marker=symbol, ls='none', color='xkcd:dark',
                                              mfc='none' if kind=='forced' else 'xkcd:dark',
                                              mew=2 if kind=='forced' else .1, label=label))
                        colors.append('xkcd:dark')
            else:
                ax.yaxis.tick_right()
                ax.yaxis.set_label_position('right')
            style.styled_legend(ax, handles=handles, loc='upper center', bbox_to_anchor=(.5,-.23),
                                ncol=min(4 if series else 6, len(handles)), labelcolor=colors, columnspacing=.7,
                                handlelength=1.2, handletextpad=.3)
        fig.subplots_adjust(hspace=.85 if series else .75, bottom=.18)
        fig.suptitle(data['target']+' / Light curve',fontsize=20,y=.98)
        style.savefig_light(fig,folder/'FitLightcurve',dpi_pdf=300,dpi_jpg=300)
    finally:plt.close(fig)
