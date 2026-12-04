"""Saved 1D fits and 2D evidence for automatic line-system candidates."""
from pathlib import Path
import numpy as np
import matplotlib.pyplot as plt
from .figure_style import house_style, save_qc
from .image_display import image_normalization
from .inventory import sha256

EVIDENCE_CMAP = 'RdBu_r'
COLORS = ('xkcd:red', 'xkcd:dodger blue')
LINE_LABELS = {'Halpha_NII': r'H$\alpha$ + [N II]', 'Hbeta': r'H$\beta$',
               'Hgamma': r'H$\gamma$', 'OIII': '[O III]', 'OII': '[O II]', 'SII': '[S II]'}


def profile_groups(spectral, extracted):
    """Keep the candidate fit and add explicitly diagnostic local fits.

    These panels cannot change the candidate redshift or its accepted groups.
    Contaminated fits use unmasked samples for display and never support the title.
    """
    if spectral.get('z') is None or not spectral.get('solutions'):
        return []
    solution = spectral['solutions'][0]
    saved = {g['group']: dict(g, display_origin='saved candidate fit') for g in solution['groups']}
    names = list(dict.fromkeys(['Halpha_NII', 'OIII', 'Hbeta', 'SII'] + list(solution['consistent_groups'])))
    fwhm = spectral.get('method_parameters', {}).get('nominal_fwhm_angstrom')
    from .host_redshift import GROUPS, TERRESTRIAL_WINDOWS, fit_group
    w, f, e = [np.asarray(extracted[k], float) for k in ('wave_vacuum', 'counts', 'sigma')]
    blocked = np.zeros(len(w), bool)
    for lo, hi in TERRESTRIAL_WINDOWS:
        blocked |= (w > lo) & (w < hi)
    groups = []
    for name in names:
        group = saved.get(name)
        centres = np.asarray(GROUPS[name][0]) * (1 + spectral['z'])
        contaminated = bool(fwhm and any(np.any((centres + fwhm/2 > lo) &
            (centres - fwhm/2 < hi)) for lo, hi in TERRESTRIAL_WINDOWS))
        if group is None and fwhm:
            group = fit_group(w, f if contaminated else np.where(blocked, np.nan, f),
                              e if contaminated else np.where(blocked, np.nan, e),
                              spectral['z'], name, fwhm)
            if group is not None:
                group = dict(group, display_origin='supplemental diagnostic fit')
        if group is None:
            continue
        for key in ('wave', 'counts', 'sigma', 'model'):
            if key in group:group[key]=np.asarray(group[key]).tolist()
        group['display_contaminated'] = contaminated
        group['display_identified'] = (name in solution['consistent_groups'] and
            group['snr'] > 5 and not contaminated)
        groups.append(group)
    return groups


def _evidence_norm(image):
    """Diverging arcsinh scale about the local background of this panel.

    These cut-outs keep the host continuum, which is positive across the whole
    field, so centring on zero would leave half the colour map unused. Centring
    on the clipped median instead makes the diverging map say what the panel is
    evidence for: line emission above the local background reads red, and
    absorption or over-subtraction reads blue. Display only.
    """
    finite = np.isfinite(image)
    if not finite.any():
        raise ValueError('no finite pixels in the redshift evidence image')
    return image_normalization(image, cmap=EVIDENCE_CMAP, samples=image[finite],
                               bright_percentile=99., symmetric=True)[0]


@house_style
def plot_redshift(record, extracted, directory):
    spectral=record['spectral']
    wave=extracted['wave_vacuum'];flux=extracted['counts'];error=extracted['sigma']
    groups=profile_groups(spectral, extracted)
    fig=plt.figure(figsize=(max(19, 6*len(groups)),17 if groups else 10))
    grid=fig.add_gridspec(3 if groups else 2,max(1,len(groups)),hspace=.6,wspace=.4)
    ax=fig.add_subplot(grid[0,:]);ax.plot(wave,flux,color=COLORS[0],lw=.8)
    ax.fill_between(wave,flux-error,flux+error,color=COLORS[0],alpha=.15)
    finite=flux[np.isfinite(flux)]
    if len(finite):
        low,high=np.percentile(finite,[1,99.7]);span=max(high-low,1.)
        ax.set_ylim(low-.1*span,high+.2*span)
    ax.set_xlim(wave.min(),wave.max());ax.set_ylabel('Counts (electrons)')
    ax.set_xlabel(r'Observed vacuum wavelength ($\mathrm{\AA}$)')
    z=spectral.get('z_heliocentric');z_error=spectral.get('z_heliocentric_error')
    detail={'no_host_lines':'No Host Lines Found',
            'no_reliable_line_system':'Insufficient matching lines',
            'insufficient_data':'Insufficient data',
            'spatially_inconsistent':'Spatial check failed',
            'ambiguous':'Ambiguous line system'}.get(spectral['status'],spectral['status'].replace('_',' '))
    if z is not None:
        detail=(f'Candidate heliocentric z = {z:.5f}'
                +(rf' $\pm$ {z_error:.5f}' if z_error is not None else ''))
        identified=[LINE_LABELS.get(g['group'],g['group']) for g in groups if g['display_identified']]
        if identified:detail+=' / '+' + '.join(identified)
    ax.set_title(record['object']+' / '+detail)
    x=extracted['spatial_pixel'];trace=extracted['trace']+x[0]
    ax=fig.add_subplot(grid[1,:]);columns=abs(x-np.median(trace))<=30
    image=extracted['rectified_sky_subtracted'][:,columns].T
    ax.pcolormesh(wave,x[columns],image,shading='nearest',cmap=EVIDENCE_CMAP,
                  norm=_evidence_norm(image),rasterized=True)
    ax.plot(wave,trace,color=COLORS[1],ls='--',lw=3)
    ax.set_xlim(wave.min(),wave.max())
    ax.set_xlabel(r'Observed vacuum wavelength ($\mathrm{\AA}$)');ax.set_ylabel('Spatial pixel (raw -99)')
    ax.set_title('2D Emission near the Extracted Trace')
    for i,group in enumerate(groups):
        from matplotlib.ticker import FixedLocator, MaxNLocator
        ax=fig.add_subplot(grid[2,:] if len(groups)==1 else grid[2,i]);w=np.array(group['wave']);f=np.array(group['counts']);e=np.array(group['sigma'])
        ax.plot(w,f,color=COLORS[0],lw=1.2);ax.fill_between(w,f-e,f+e,color=COLORS[0],alpha=.2)
        ax.plot(w,group['model'],color=COLORS[1],lw=2)
        title=LINE_LABELS.get(group['group'],group['group'])+f" - SNR {group['snr']:.1f}"
        if group['display_contaminated']:title+='\nSky/telluric overlap'
        elif not group['display_identified']:
            title+='\n'+('Below S/N 5' if group['snr']<=5 else 'Diagnostic only')
        if group.get('width_bound') or group.get('at_bound'):title+='; fit-bound constrained'
        ax.set_title(title)
        ax.set_xlim(w.min(),w.max());ax.set_ylabel('Counts (electrons)' if i==0 else '')
        ticks=MaxNLocator(nbins=3).tick_values(w.min(),w.max())
        ax.xaxis.set_major_locator(FixedLocator(ticks[(ticks>=w.min())&(ticks<=w.max())]))
        ax.set_xlabel(r'Vacuum wavelength ($\mathrm{\AA}$)')
        if group['group']=='Halpha_NII':
            from .host_comparison_plots import mark_halpha_blend
            low,high=ax.get_ylim();ax.set_ylim(low,high+.45*(high-low))
            mark_halpha_blend(ax,group['observed_vacuum_angstrom'])
    if groups:
        import json
        profile_record=dict(object=record['object'], z_topocentric=spectral['z'],
            z_heliocentric=spectral.get('z_heliocentric'), groups=groups,
            diagnostic_arrays_sha256=record.get('diagnostic_arrays_sha256'),
            scope='Display diagnostics only; candidate redshift and accepted line groups unchanged.')
        (Path(directory)/'redshift-profiles.json').write_text(json.dumps(profile_record,indent=2,allow_nan=False)+'\n')
    stem=save_qc(fig,directory,'redshift',record['object']);plt.close(fig)
    paths=[stem.with_suffix(s) for s in ('.pdf','.jpg')]+[Path(directory)/'redshift.png']
    if groups:paths.append(Path(directory)/'redshift-profiles.json')
    return {str(p):sha256(p) for p in paths}
