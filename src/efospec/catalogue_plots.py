"""House-style catalogue positions on the unchanged acquisition pixels."""
from pathlib import Path
import numpy as np

from .figure_style import house_style, save_qc, style
from .field_catalogues import galaxy_labels, galaxy_legend_label
from .acquisition_display import candidate_bounds, ANNOTATION_COLORS, TEXT_COLORS, LABEL_BOX

GALAXY_COLOR = ANNOTATION_COLORS['galaxy']


def place_labels(fig):
    """Place tags beside markers, with clear space around all text and dots."""
    from matplotlib.collections import PathCollection
    from matplotlib.text import Annotation, Text
    from matplotlib.transforms import Bbox
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    point = fig.dpi / 72
    for ax in fig.axes:
        # Reserve space for the transient before crowded catalogue labels.
        labels = sorted((label for label in ax.texts if isinstance(label, Annotation)),
                        key=lambda label: label.get_gid() == 'catalogue-galaxy-label')
        markers = []
        for collection in ax.collections:
            if not isinstance(collection, PathCollection):
                continue
            radius = max(8., np.sqrt(max(collection.get_sizes(), default=0))/2 + 3.)
            for xy in collection.get_offsets():
                x, y = ax.transData.transform(xy)
                if ax.bbox.contains(x, y):
                    markers.append(Bbox.from_extents(x-radius*point, y-radius*point,
                                                     x+radius*point, y+radius*point))
        placed = [artist.get_window_extent(renderer).padded(3*point)
                  for artist in ax.artists if artist.get_gid() in
                  ('efosc2-slit-orientation', 'acquisition-target-coordinates')]
        if ax.get_legend() is not None:
            placed.append(ax.get_legend().get_window_extent(renderer).padded(3*point))
        for label in labels:
            preferred = -1 if label.get_position()[0] < 0 else 1
            line_step = label.get_fontsize() * 1.6
            steps = int(ax.bbox.height / (line_step*point)) + 1
            offsets = [0] + [sign*i*line_step for i in range(1, steps+1) for sign in (1,-1)]
            found = False
            # Search nearest placements first. Exhausting every vertical offset
            # at dx=16 can put a tag beside an entirely different galaxy.
            positions = sorted(((side*distance, dy) for distance in
                         [16] + list(range(32, int(ax.bbox.width/point)+1, 16))
                         for dy in offsets for side in (preferred, -preferred)),
                         key=lambda pos: pos[0]**2 + pos[1]**2)
            for dx, dy in positions:
                label.set_position((dx, dy))
                side = -1 if dx < 0 else 1
                label.set_ha('right' if side < 0 else 'left')
                label.set_va('center')
                label.update_positions(renderer)
                label.update_bbox_position_size(renderer)
                patch = label.get_bbox_patch()
                box = (patch.get_window_extent(renderer) if patch is not None else
                       Text.get_window_extent(label, renderer)).padded(2*point)
                inside = ax.bbox.contains(box.x0,box.y0) and ax.bbox.contains(box.x1,box.y1)
                if inside and not any(box.overlaps(other) for other in markers+placed):
                    placed.append(box)
                    found = True
                    break
            if not found:
                raise ValueError('No non-overlapping side placement for '+label.get_text())
            if label.get_gid() == 'catalogue-galaxy-label' or abs(dx)>16 or abs(dy)>line_step:
                # Axes coordinates keep the connector aligned at PDF/JPG DPI.
                from matplotlib.lines import Line2D
                x, y = ax.transData.transform(label.xy)
                end = (min(max(x, box.x0), box.x1), min(max(y, box.y0), box.y1))
                points = ax.transAxes.inverted().transform([(x, y), end])
                ax.add_artist(Line2D(points[:,0], points[:,1], transform=ax.transAxes,
                                    color=label.get_color(), linewidth=1, alpha=.9, zorder=2,
                                    gid='catalogue-label-connector'))



@house_style
def plot_catalogue_field(data, field, output):
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    from .recovery_qc import _image
    from .acquisition_slit import draw_slit_orientation
    from .acquisition_target import target_position, draw_target_position
    from .field_catalogues import select_host_candidates, MAX_HOST_GALAXIES
    from astropy.io import fits
    from .acquisition_display import acquisition_title, acquisition_legend
    from .image_display import image_normalization, mark_zoom_region
    header = fits.getheader(field['raw'])
    ny, nx = data.shape
    field['target_position'] = target_position(field['raw'], field['object'], field['astrometry'])
    if 'icrs_deg' not in field['target_position']:
        raise ValueError('Registered target coordinates are required to rank host galaxies')
    available = sum(s['galaxy_candidate'] and s['catalogue'] != 'SDSS' for s in field['sources'])
    # A display refresh receives the already limited set; preserve the saved
    # total from the original query rather than reporting ten out of ten.
    available = field.get('candidate_selection', {}).get('available', available)
    field['sources'] = select_host_candidates(field['sources'], field['target_position']['icrs_deg'])
    field['candidate_selection'] = dict(limit=MAX_HOST_GALAXIES, available=available,
        selected=sum(s['galaxy_candidate'] for s in field['sources']),
        policy='Nearest NED galaxies to the registered target by angular separation; SDSS excluded.')
    galaxies = [s for s in field['sources'] if s['galaxy_candidate']]
    labels = galaxy_labels(field['sources'])
    ncol = 2
    legend_rows = (len(galaxies) + ncol - 1) // ncol
    legend_height = 2.0 + .42 * legend_rows
    height = 9 + legend_height
    fig, axes = plt.subplots(1, 2, figsize=(20, height))
    fig.subplots_adjust(left=.075, right=.90, bottom=legend_height/height,
                        top=1-1.1/height, wspace=.28)
    detail,title=candidate_bounds(data.shape,galaxies,field['target_position'])
    bounds = [(-.5,nx-.5,-.5,ny-.5), detail]
    field['display_geometry']={'panels':['Acquisition field',title],'bounds_xy':bounds,
                               'framing':'200 by 200 detector pixels centred on the registered target; shifted inside detector edges, or limited by image size'}
    field['display_geometry']['galaxy_labels'] = labels
    field['annotation_contrast']={'policy':'single-colour blue target crosshair; nearby galaxy tags with explicit connectors',
                                  'colors':ANNOTATION_COLORS,'text_colors':TEXT_COLORS,'label_box':LABEL_BOX,'target_halo':False}
    normalization = image_normalization(data, cmap='gray_r', bright_percentile=99.)
    field['image_display'] = normalization[1]
    field['acquisition_exptime_seconds'] = header.get('EXPTIME')
    for ax, limits, title in zip(axes, bounds, [acquisition_title(header), title]):
        image = _image(ax, data, normalization=normalization, cmap='gray_r')
        ax.set(xlim=limits[:2], ylim=limits[2:], xlabel='Acquisition x pixel', ylabel='Acquisition y pixel', title=title)
        for catalogue, marker in [('NED','o')]:
            rows = [r for r in field['sources'] if r['catalogue']==catalogue
                    and r['galaxy_candidate']]
            for r in rows:
                ax.scatter([r['x']], [r['y']], s=400,
                    marker=marker, facecolors='none', edgecolors=[GALAXY_COLOR], linewidths=1.8)
            for row in rows:
                if row['galaxy_candidate'] and limits[0]<row['x']<limits[1] and limits[2]<row['y']<limits[3]:
                    near_right = row['x'] > (limits[0]+limits[1])/2
                    label = labels[row['id']].replace('Galaxy ', '')
                    ax.annotate(label, (row['x'],row['y']), xytext=(-12 if near_right else 12,0), textcoords='offset points',
                        ha='right' if near_right else 'left',
                        va='center',
                        color=TEXT_COLORS['galaxy'], fontsize=15, clip_on=True, bbox=LABEL_BOX,
                        gid='catalogue-galaxy-label')
    field['display_geometry']['zoom_raw_bounds_xy'] = mark_zoom_region(axes[0], axes[1], label=None)
    mid_x=np.mean(axes[1].get_xlim());mid_y=np.mean(axes[1].get_ylim())
    midpoint_style=dict(color='.25',ls='-',lw=1,zorder=3)
    axes[1].axvline(mid_x,gid='zoom-mid-x',**midpoint_style)
    axes[1].axhline(mid_y,gid='zoom-mid-y',**midpoint_style)
    field['display_geometry']['zoom_midpoint_xy']=[float(mid_x),float(mid_y)]
    field['display_geometry']['midpoint_lines']='Zoom mid-X and mid-Y references, not a measured slit centre'
    field['slit_orientation'] = draw_slit_orientation(axes[1])
    draw_target_position(axes, field['target_position'], compact=True)
    acquisition_legend(axes[0], field['target_position'])
    style.styled_legend(axes[1],handles=[Line2D([],[],color='.25',ls='-',lw=1,label='Zoom mid-X / mid-Y')],
                        loc='lower left',shadow=False)
    color_ax = fig.add_axes([.93, legend_height/height, .018, 1-1.1/height-legend_height/height], label='<colorbar>')
    colorbar = fig.colorbar(image, cax=color_ax, extend='both')
    colorbar.set_label('Counts (ADU)', fontsize=22)
    field['image_display'].update(units='ADU', colorbar=True, shared_between_panels=True,
                                  target_marker='gapped cross-hair', galaxy_marker='circle')
    catalogues = list(dict.fromkeys(s['catalogue'] for s in galaxies))
    legend_title = ' / '.join(catalogues or ['NED']) + ' galaxy candidates'
    handles = [Line2D([], [], linestyle='none', marker='o' if s['catalogue']=='NED' else 's',
                      markerfacecolor='none', markeredgecolor=GALAXY_COLOR,
                      markeredgewidth=1.8, markersize=20,
                      label=galaxy_legend_label(s, labels[s['id']])) for s in galaxies]
    if handles:
        style.styled_legend(fig, handles=handles, title=legend_title, title_fontsize=20,
                            ncol=ncol, frameon=True, fancybox=True, loc='lower center', bbox_to_anchor=(.5,.5/height),
                            columnspacing=1.3)
    astrometry = field['astrometry']
    fig.suptitle(field['object']+' / Potential host galaxies\n'+Path(field['raw']).name, fontsize=20)
    fig.text(.5,.015,f"Astrometry: {astrometry['matched_stars']} matched stars; RMS {astrometry['rms_pixel']:.2f} pixels.", ha='center',fontsize=14)
    place_labels(fig)
    save_qc(fig, output, 'catalogues', field['object'])
    plt.close(fig)
