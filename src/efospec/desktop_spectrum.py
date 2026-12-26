"""Read-only display of exported EFOSpec flux spectra, including provisional ones."""
import json
from pathlib import Path

import numpy as np
from astropy.io import fits
from PySide6 import QtCore, QtGui, QtWidgets as Q
from matplotlib.figure import Figure
from matplotlib.backends.backend_qtagg import NavigationToolbar2QT

from .desktop_canvas import ScientificCanvas
from .desktop_ui import label, show_notice
from .figure_style import house_style, style, plain_tex, save_qc


def wavelength_summary(header, sky=None):
    parts = ['wavelength checked' if header.get('WAVEVAL') else 'wavelength unvalidated']
    if header.get('COVPOL') == 'detector-review':
        parts.append('full detector coverage with provisional wavelengths')
    if sky:
        from .native_sky import wavelength_accepted
        if sky.get('status') != 'unvalidated' and wavelength_accepted(sky):
            parts.append('sky check passed')
        elif sky.get('validation_error') or sky.get('validation_passed') is False:
            parts.append('sky check failed')
        else:
            parts.append('sky unvalidated')
    else:
        parts.append('sky evidence unavailable')
    return '  ·  '.join(parts)


def flux_summary(header):
    return ('flux validated' if header.get('FLXVALID') else
            'flux unvalidated' if 'FLXVALID' in header else 'flux validation unknown')


def quality_summary(header, sky=None, flagged=None):
    status = header.get('EPSTATUS') or header.get('QUALITY') or 'Unknown status'
    parts = [status, wavelength_summary(header, sky), flux_summary(header)]
    if flagged is not None:
        parts.append(f'{flagged} valid bins flagged')
    if header.get('TRCWARN'):
        parts.append('Trace deviation' + (f" {header['TRCDEV']:.3f} px" if 'TRCDEV' in header else ' warning'))
    warning = (str(status).upper() == 'PROVISIONAL' or not header.get('WAVEVAL')
               or not header.get('FLXVALID') or header.get('TRCWARN') or flagged)
    return '  ·  '.join(parts), bool(warning)


def read_flux_spectrum(path):
    with fits.open(path) as hdus:
        h=hdus[0].header.copy()
        if h.get('FLUXCAL','NONE') not in ('NATIVE','ARCHIVE'):
            raise ValueError('This product contains counts, not calibrated flux.')
        data=np.asarray(hdus[0].data,dtype=float)
        if data.ndim!=3 or data.shape[:2]!=(4,1):
            raise ValueError('Unsupported exported spectrum shape.')
        flux=data[0,0].copy();sigma=data[3,0].copy()
        valid=np.asarray(hdus['VALID'].data[0],dtype=bool).reshape(-1).copy()
        flags = None
        if 'CALIBRATION_FLAGS' in hdus:
            planes = hdus['CALIBRATION_FLAGS'].data
            if planes.shape != (4, len(flux)) or planes.dtype.kind not in 'iu':
                raise ValueError('Calibration flags do not match the saved spectrum.')
            flags = planes[0].copy()
    wave=h['CRVAL1']+(np.arange(len(flux))+1-h.get('CRPIX1',1))*(h['CDELT1'] if 'CDELT1' in h else h['CD1_1'])
    valid &= np.isfinite(wave)&np.isfinite(flux)&np.isfinite(sigma)&(sigma>=0)
    if not valid.any():raise ValueError('No supported flux bins in this product.')
    flagged = valid & (flags != 0) if flags is not None else np.zeros_like(valid)
    return dict(wave=wave,flux=flux,sigma=sigma,valid=valid,header=h,flags=flags,
                flagged=flagged,flag_count=int(flagged.sum()) if flags is not None else None)


def mark_flagged(ax, spectrum, *, parent=False):
    """Keep valid flux visible, shading contiguous flagged pixel intervals to their edges."""
    wave = spectrum['wave']
    half = abs(float(wave[1]-wave[0]))/2 if len(wave)>1 else .5
    edges = np.flatnonzero(np.diff(np.r_[False, spectrum['flagged'], False]))
    for i, (start, end) in enumerate(edges.reshape(-1, 2)):
        a, b = sorted((wave[start], wave[end-1]))
        label = 'Parent calibration flags' if parent else 'Calibration flags'
        ax.axvspan(a-half, b+half, facecolor='0.5', edgecolor='0.35', alpha=.25,
                   hatch='////' if parent else None, label=label if i==0 else None)


def latest_flux_revision(exposure, raw_name):
    return next(flux_revisions(exposure, raw_name), None)


def flux_revisions(exposure, raw_name):
    """Only recover completed products bound to this parent and raw input."""
    paths=list((exposure.run/'manual-revisions').glob('*/run.json'))
    paths+=list((exposure.run.parent/'QC').rglob('run.json'))
    for path in sorted(paths,key=lambda p:p.stat().st_mtime,reverse=True):
        try:
            manifest=json.loads(path.read_text())
            if (manifest.get('execution_status')!='complete'
                    or Path(manifest.get('parent_run','')).resolve()!=exposure.run.resolve()
                    or manifest.get('parent_sha256')!=exposure.hashes['manifest']):continue
            for record in manifest.get('results',[]):
                if (Path(record.get('raw','')).name!=raw_name
                        or record.get('raw_sha256')!=exposure.hashes['raw']):continue
                product=Path(record['product']).resolve()
                if not product.is_relative_to(path.parent.resolve()):continue
                read_flux_spectrum(product)
                yield path.parent,manifest,record
        except (OSError,ValueError,KeyError,TypeError):continue
    return None


class SpectrumView(Q.QWidget):
    def __init__(self,parent=None):
        super().__init__(parent);self.product=None;self.spectrum=None
        layout=Q.QVBoxLayout(self)
        self.status=label('No final spectrum yet. Extract with flux calibration first.','notice',True)
        layout.addWidget(self.status)
        self.file_label=label('','muted');self.file_label.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.file_label)
        actions=Q.QHBoxLayout();layout.addLayout(actions)
        self.folder=Q.QPushButton('Open output folder');self.folder.setEnabled(False)
        self.folder.clicked.connect(lambda:QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(self.product.parent))))
        actions.addWidget(self.folder)
        self.export=Q.QPushButton('Save plot PDF + JPG');self.export.setEnabled(False)
        self.export.clicked.connect(self.export_plot);actions.addWidget(self.export);actions.addStretch()
        self.figure=Figure(figsize=(14,8),dpi=100);self.canvas=ScientificCanvas(self.figure)
        self.toolbar=NavigationToolbar2QT(self.canvas,self)
        self.toolbar.setIconSize(QtCore.QSize(16,16))
        self.toolbar.setStyleSheet('QToolButton { padding: 3px; border-radius: 3px; }')
        layout.addWidget(self.toolbar)
        layout.addWidget(self.canvas,1)

    @house_style
    def load_product(self,path, *, parent_product=None, sky=None, parent_sky=None):
        spectrum=read_flux_spectrum(path)
        self.product=Path(path);self.spectrum=spectrum;h=spectrum['header']
        validated=bool(h.get('WAVEVAL',False))
        summary,warning=quality_summary(h, sky, spectrum['flag_count'])
        show_notice(self.status,summary,warning)
        directory=self.product.parent.parent
        revision=directory.parent.name if directory.name=='result' else directory.name
        self.file_label.setText(self.product.name+' · '+revision)
        self.file_label.setToolTip(str(self.product))
        self.folder.setEnabled(True);self.export.setEnabled(True)
        self.toolbar.update()
        self.figure.clear();ax=self.figure.subplots()
        wave=spectrum['wave'];good=spectrum['valid']
        flux=np.where(good,spectrum['flux'],np.nan);sigma=np.where(good,spectrum['sigma'],np.nan)
        ax.plot(wave,flux,color='xkcd:dodger blue',lw=1,label='Extracted flux')
        ax.fill_between(wave,flux-sigma,flux+sigma,color='xkcd:dodger blue',alpha=.18)
        mark_flagged(ax, spectrum)
        if parent_product:
            original=read_flux_spectrum(parent_product)
            if original['header'].get('WAVEMED')!=h.get('WAVEMED') or original['header'].get('BUNIT')!=h.get('BUNIT'):
                raise ValueError('Cannot overlay spectra with different wavelength media or flux units.')
            ax.plot(original['wave'],np.where(original['valid'],original['flux'],np.nan),
                    color='xkcd:red',lw=.9,alpha=.8,label='Parent')
            mark_flagged(ax, original, parent=True)
            parent_summary,parent_warning=quality_summary(original['header'], parent_sky, original['flag_count'])
            show_notice(self.status,'Revision  ·  '+summary+'\nParent  ·  '+parent_summary,warning or parent_warning)
        if parent_product or spectrum['flag_count']:
            style.styled_legend(ax,loc='best',fontsize=18)
        ax.set_xlabel(plain_tex('Wavelength (Å, '+h.get('WAVEMED','unknown')+')'))
        ax.set_ylabel(r'Flux (erg s$^{-1}$ cm$^{-2}$ $\mathrm{\AA}^{-1}$)')
        ax.set_title(plain_tex(str(h.get('OBJECT','Spectrum'))+(' — provisional' if not validated or h.get('EPSTATUS')=='PROVISIONAL' else '')))
        ax.set_xlim(float(wave[good].min()),float(wave[good].max()))
        step=max(float(np.ptp(wave[good]))/6,1.)
        style.set_plotparams(ax,xticks=(step,step/4),yticks=None,grid=False,fs=18)
        ax.xaxis.label.set_fontsize(17);ax.yaxis.label.set_fontsize(17);ax.title.set_fontsize(16)
        ax.yaxis.get_offset_text().set_fontsize(style.tick_label_size(18))
        self.figure.subplots_adjust(left=.13,right=.97,bottom=.15,top=.90)
        self.canvas.draw_idle()
        return spectrum

    def export_plot(self):
        path=Q.QFileDialog.getExistingDirectory(self,'Save spectrum plot',str(self.product.parent))
        if not path:return
        from datetime import datetime
        save_qc(self.figure,Path(path),'final-spectrum-'+datetime.now().strftime('%Y%m%dT%H%M%S%f'),
                self.spectrum['header'].get('OBJECT','Spectrum'),tick_fontsize=18,
                legend_fontsize=18,title_fontsize=16,label_fontsize=17,preserve_legends=True)
