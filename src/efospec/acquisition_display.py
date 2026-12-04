"""Display-only framing and styling for acquisition annotations."""
import numpy as np

ANNOTATION_COLORS = {'target': 'xkcd:dodger blue', 'galaxy': 'xkcd:red'}
TEXT_COLORS = dict(ANNOTATION_COLORS)
LABEL_BOX = {'boxstyle': 'round,pad=0.15', 'facecolor': 'white',
             'edgecolor': 'none', 'alpha': 0.8}


def acquisition_title(header):
    """Use acquisition EXPTIME, never the associated spectrum's exposure."""
    try:
        seconds = float(header['EXPTIME'])
        if not np.isfinite(seconds) or seconds < 0:raise ValueError('invalid exposure')
    except (KeyError, TypeError, ValueError):
        return 'Acquisition / exposure unavailable'
    return f'Acquisition / {seconds:g} s'


def crosshair_marker():
    """Four separate arms with an open centre, in display rather than data units."""
    from matplotlib.path import Path
    return Path([(-1, 0), (-.4, 0), (.4, 0), (1, 0),
                 (0, -1), (0, -.4), (0, .4), (0, 1)],
                [Path.MOVETO, Path.LINETO] * 4)


def acquisition_legend(ax, target):
    from matplotlib.lines import Line2D
    from .figure_style import style
    label = ('SN / transient' if target.get('status')=='projected'
             else 'SN / transient (position unavailable)')
    handles = [Line2D([], [], linestyle='none', marker=crosshair_marker(), markersize=16,
                      markeredgewidth=2.8, color=ANNOTATION_COLORS['target'], label=label),
               Line2D([], [], linestyle='none', marker='o', markersize=10,
                      markeredgewidth=1.8, markerfacecolor='none',
                      markeredgecolor=ANNOTATION_COLORS['galaxy'], label='Galaxy cross-matches')]
    legend = style.styled_legend(ax, handles=handles, loc='upper left', shadow=False)
    legend.set_gid('acquisition-symbol-legend')
    return legend


def saved_candidates(raw):
    """Read existing hash-verified catalogue evidence; never query while plotting."""
    import json
    from pathlib import Path
    from .inventory import sha256
    raw=Path(raw).resolve()
    if raw.parent.parent.name!='data':return []
    root=raw.parent.parent.parent/'runs'/raw.parent.name/'efospec'
    pointer=root/'QC/catalogue-current.json'
    if not pointer.exists():return []
    current=json.loads(pointer.read_text())
    if current['night']!=raw.parent.name:raise ValueError('catalogue night mismatch')
    item=current['fields'].get(str(raw))
    if not item:return []
    path=(root/item['path']).resolve();path.relative_to(root)
    if sha256(path)!=item['sha256']:raise ValueError('saved catalogue changed')
    field=json.loads(path.read_text())
    if sha256(raw)!=field['raw_sha256']:raise ValueError('acquisition changed')
    return [s for s in field.get('sources',[]) if s['galaxy_candidate']]


def candidate_bounds(shape, galaxies, target=None):
    """Show a 200-pixel square centred on the registered target, clipped at edges."""
    ny,nx=shape
    points=[(s['x'],s['y']) for s in galaxies
            if np.isfinite([s['x'],s['y']]).all() and -.5<=s['x']<nx-.5 and -.5<=s['y']<ny-.5]
    if target and target.get('status')=='projected':
        cx,cy=target['pixel_xy'];title='Target vicinity'
    elif points:
        points=np.asarray(points);cx,cy=(points.min(axis=0)+points.max(axis=0))/2
        title='Galaxy vicinity / target unregistered'
    else:
        cx,cy=(nx-1)/2,(ny-1)/2
        title='Image centre / target unregistered'
    def interval(center,span,size):
        span=min(span,size);lo=np.clip(center-span/2,-.5,size-.5-span)
        return float(lo),float(lo+span)
    return (*interval(cx,200.,nx),*interval(cy,200.,ny)),title
