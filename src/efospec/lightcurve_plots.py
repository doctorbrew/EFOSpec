"""Photometric context: signed difference flux and separate TNS magnitudes."""
from .figure_style import house_style, style


def filter_color(survey, band):
    """Use physical filter names, independent of which bands share a panel."""
    aliases = {'cyan-ATLAS': 'ATLAS-c', 'orange-ATLAS': 'ATLAS-o'}
    key = aliases.get(band, band)
    if band.endswith('-P1') and band[:-3] in ('g', 'r', 'i', 'z', 'y'):
        key = band[:-3]
    if survey.lower() == 'ztf':
        key = 'ZTF-' + band
    # Broad filters have no canonical single-band hue; keep stable distinct hues.
    if key in ('L-GOTO', 'w-P1'):
        return style.HIROSHIGE_R(.05 if key == 'L-GOTO' else .7)
    return style.band_color(key)


@house_style
def draw(data, folder):
    import matplotlib.pyplot as plt
    from matplotlib.ticker import MaxNLocator
    from matplotlib.lines import Line2D
    panels = [('points', 'Difference flux ($\\mu$Jy)'), ('tns', 'TNS-reported AB magnitude')]
    panels = [(key,label) for key,label in panels if data[key]]
    fig, axes = plt.subplots(len(panels), 1, figsize=(13, 6*len(panels)), squeeze=False)
    discovery = data.get('tns_discovery')
    t0 = discovery['mjd_utc'] if discovery else min(data['spectrum_mjd_utc'])
    origin = 'TNS discovery' if discovery else 'NTT spectrum'
    try:
        for ax, (key, ylabel) in zip(axes[:,0], panels):
            if key=='tns':ax.invert_yaxis()
            rows=data[key]
            groups=sorted({(p.get('survey','TNS'),p['band']) for p in rows})
            colors=[filter_color(survey, band) for survey, band in groups]
            handles=[]
            for (survey,band),color in zip(groups,colors):
                selected=[p for p in rows if (p.get('survey','TNS'),p['band'])==(survey,band)]
                label = band if key == 'tns' else survey.upper()+' '+band
                handles.append(Line2D([],[],marker='o',ls='none',color=color,mfc=color,mec=color,label=label))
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
                        ax.plot([x],[y],marker='s' if p.get('kind')=='forced' else 'o',ms=8,ls='none',
                            mfc=color,mec=color,mew=1.6,zorder=4)
            if key=='points':ax.axhline(0,color='.65',lw=.8)
            for mjd in data['spectrum_mjd_utc']:
                ax.axvline(mjd-t0,color='.4',ls='--',lw=1,label='NTT spectrum')
            ax.annotate('NTT spectrum', xy=(min(data['spectrum_mjd_utc'])-t0, .97),
                        xycoords=('data', 'axes fraction'), xytext=(-5, 0),
                        textcoords='offset points', rotation=90, va='top', ha='right',
                        fontsize=13, color='.4')
            if discovery:
                x = discovery['mjd_utc'] - t0
                ax.axvline(x, color='.2', ls=':', lw=1.8, label='TNS discovery')
                ax.annotate('TNS discovery / '+discovery['discovery_date'][:10]+' UTC',
                            xy=(x, .97), xycoords=('data', 'axes fraction'),
                            xytext=(5, 0), textcoords='offset points', rotation=90,
                            va='top', ha='left', fontsize=13, color='.2',
                            bbox=dict(facecolor='white', edgecolor='none', alpha=.8, pad=2))
            ax.set_xlabel(f'Days since {origin} (MJD UTC {t0:.5f})')
            ax.set_ylabel(ylabel)
            ax.set_title('Circles = alerts, squares = forced' if key=='points' else 'TNS Photometry')
            ax.relim();ax.autoscale_view()
            lo,hi=ax.get_xlim();ax.set_xlim(min(lo,-1),max(hi,1))
            ticks=MaxNLocator(6).tick_values(*ax.get_xlim());step=ticks[1]-ticks[0]
            style.set_plotparams(ax,xticks=(step,step/4),yticks=None,grid=False,fs=18)
            style.styled_legend(ax,handles=handles,loc='upper center',bbox_to_anchor=(.5,-.23),ncol=3,
                                labelcolor=colors)
        fig.subplots_adjust(hspace=.75, bottom=.18)
        fig.suptitle(data['target']+' / Light curve',fontsize=20,y=.98)
        style.savefig_light(fig,folder/'FitLightcurve',dpi_pdf=300,dpi_jpg=300)
    finally:plt.close(fig)
