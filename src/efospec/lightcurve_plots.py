"""Photometric context: signed difference flux and separate TNS magnitudes."""
from .figure_style import house_style, style


@house_style
def draw(data, folder):
    import matplotlib.pyplot as plt
    from matplotlib.ticker import MaxNLocator
    from matplotlib.lines import Line2D
    panels = [('points', 'Difference flux ($\\mu$Jy)'), ('tns', 'TNS-reported AB magnitude')]
    panels = [(key,label) for key,label in panels if data[key]]
    fig, axes = plt.subplots(len(panels), 1, figsize=(13, 6*len(panels)), squeeze=False)
    t0 = min(data['spectrum_mjd_utc'])
    try:
        for ax, (key, ylabel) in zip(axes[:,0], panels):
            if key=='tns':ax.invert_yaxis()
            rows=data[key]
            groups=sorted({(p.get('survey','TNS'),p['band']) for p in rows})
            colors=['xkcd:dodger blue','xkcd:red'] if len(groups)==2 else [style.HIROSHIGE_R((.05,.25,.95)[i] if len(groups)==3 else (.05,.23,.7,.85,.98,.12)[i%6]) for i in range(len(groups))]
            handles=[]
            for (survey,band),color in zip(groups,colors):
                selected=[p for p in rows if (p.get('survey','TNS'),p['band'])==(survey,band)]
                handles.append(Line2D([],[],marker='o',ls='none',mfc='white',mec=color,label=survey.upper()+' '+band))
                for p in selected:
                    x=p['mjd_utc']-t0
                    is_limit = p.get('kind')=='limit' if key=='points' else p['magnitude'] is None
                    y=(p['limit_ujy'] if is_limit else p['flux_ujy']) if key=='points' else (p['limit'] if is_limit else p['magnitude'])
                    if is_limit:
                        # In flux this is an upper bound; in magnitude a lower bound.
                        ax.errorbar([x],[y],yerr=[max(abs(y)*.07,.2) if key=='points' else .2],
                            uplims=key=='points',lolims=key=='tns',fmt='none',ecolor=color,
                            alpha=.45,capsize=3)
                        ax.plot([x],[y],marker='v',mfc='white',mec=color,ls='none',alpha=.6,ms=7)
                    else:
                        err=p['error_ujy'] if key=='points' else p['error']
                        if err is not None and err>0:
                            ax.errorbar([x],[y],yerr=[err],fmt='none',ecolor=color,
                                elinewidth=.7,capsize=3,capthick=.5,alpha=.4,zorder=1)
                        ax.plot([x],[y],marker='s' if p.get('kind')=='forced' else 'o',ms=8,ls='none',
                            mfc='white',mec=color,mew=1.6,zorder=4)
            if key=='points':ax.axhline(0,color='.65',lw=.8)
            for mjd in data['spectrum_mjd_utc']:ax.axvline(mjd-t0,color='.4',ls='--',lw=1)
            ax.set_xlabel(f'Days from NTT spectrum (MJD UTC {t0:.5f})')
            ax.set_ylabel(ylabel)
            ax.set_title(' / '.join(sorted({p['survey'].upper() for p in rows}))+': circles = alerts, squares = forced' if key=='points' else 'Submitted TNS photometry; survey coverage is incomplete')
            ax.relim();ax.autoscale_view()
            lo,hi=ax.get_xlim();ax.set_xlim(min(lo,-1),max(hi,1))
            ticks=MaxNLocator(6).tick_values(*ax.get_xlim());step=ticks[1]-ticks[0]
            style.set_plotparams(ax,xticks=(step,step/4),yticks=None,grid=False,fs=18)
            style.styled_legend(ax,handles=handles,loc='upper center',bbox_to_anchor=(.5,-.23),ncol=3)
        fig.subplots_adjust(hspace=.75, bottom=.18)
        fig.suptitle(data['target']+' / Photometric context',fontsize=20,y=.98)
        style.savefig_light(fig,folder/'FitLightcurve',dpi_pdf=300,dpi_jpg=300)
    finally:plt.close(fig)
