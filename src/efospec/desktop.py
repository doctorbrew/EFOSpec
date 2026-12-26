"""Native Qt desktop extraction frontend; science runs in shared Python workers."""
import json
import os
from pathlib import Path
import sys
os.environ['QT_API']='pyside6'
from PySide6 import QtCore, QtGui, QtWidgets as Q
from matplotlib.backends.backend_qtagg import NavigationToolbar2QT
from .desktop_canvas import ScientificCanvas as FigureCanvasQTAgg
from matplotlib.figure import Figure
from matplotlib.widgets import SpanSelector
from .desktop_workflow import ExposureWorkflow
from .desktop_spectrum import quality_summary, read_flux_spectrum, mark_flagged
from matplotlib.colors import ListedColormap
import numpy as np
from .jobs import Workbench
from .recipes import sky_mask
from .desktop_ui import STYLE, SourceEditor, card, label, show_notice
from .desktop_session import resolve_session
from .review_handoff import failures, failure_log, parse_review_url
from .figure_style import house_style,style,plain_tex,COLORS

RED='xkcd:red';BLUE='xkcd:dodger blue';NAVY='#24384b'


def bands(text):
    if not text.strip():return []
    try:
        result=[[float(v) for v in piece.strip().split(':')] for piece in text.split(',')]
        if any(len(pair)!=2 for pair in result):raise ValueError
        return result
    except ValueError:
        raise ValueError('Background bands use lower:upper, separated by commas') from None


def band_text(values):
    return ', '.join(f'{lo}:{hi}' for lo,hi in values)


class ExtractionWindow(ExposureWorkflow, Q.QMainWindow):
    def __init__(self, run=None, reference_root=None, *, settings=None):
        super().__init__()
        self.backend=None;self.exposure=None;self.reference_root=reference_root;self.settings=settings
        self.session=None;self.review_editor=None;self.host_editors={}
        self.loading=False;self.last_completed=None;self.selector=None;self.saved_bands=[]
        app=Q.QApplication.instance();app.setStyle('Fusion')
        app.styleHints().setColorScheme(QtCore.Qt.ColorScheme.Light)
        palette=app.style().standardPalette();palette.setColor(QtGui.QPalette.ColorRole.WindowText,QtGui.QColor(NAVY))
        app.setPalette(palette)
        families=QtGui.QFontDatabase.families()
        self.font_family=next((f for f in ('Inter','Avenir Next','Segoe UI','DejaVu Sans') if f in families),'sans-serif')
        self.setFont(QtGui.QFont(self.font_family,11));self.setStyleSheet(STYLE)
        self.setWindowTitle('EFOSpec');self.resize(1480,960)
        central=Q.QWidget();central.setObjectName('workspace');self.setCentralWidget(central)
        layout=Q.QVBoxLayout(central);layout.setContentsMargins(0,0,0,0);layout.setSpacing(0)
        logo_path=Path(__file__).parent/'assets/efospec-mark.png'
        self.setWindowIcon(QtGui.QIcon(str(logo_path)))
        self.path_label=label('No night loaded','brandDetail');self.path_label.setParent(central);self.path_label.hide()
        self.open_button=Q.QPushButton('Open night…');self.open_button.clicked.connect(self.choose_run)
        self.tabs=Q.QTabWidget();layout.addWidget(self.tabs,1)
        self.tabs.setCornerWidget(self.open_button)
        body=Q.QWidget();body_layout=Q.QHBoxLayout(body);body_layout.setContentsMargins(0,4,0,2);body_layout.setSpacing(10)
        self.spectra_stack=Q.QStackedWidget()
        workspace=Q.QWidget()
        workspace_layout=Q.QVBoxLayout(workspace)
        workspace_layout.setContentsMargins(10,4,10,0)
        workspace_layout.addWidget(body,1)
        self.spectra_stack.addWidget(workspace)
        self.tabs.addTab(self.spectra_stack,'Spectra')
        sidebar=Q.QWidget();sidebar.setFixedWidth(342);side=Q.QVBoxLayout(sidebar);side.setContentsMargins(0,0,0,0);side.setSpacing(12)
        body_layout.addWidget(sidebar)
        self.exposures=Q.QComboBox();self.exposures.setAccessibleName('Exposure');self.exposures.currentIndexChanged.connect(self.change_exposure)
        self.night_label=label('OBSERVATIONS','eyebrow')
        side.addWidget(self.night_label);side.addWidget(self.exposures)
        scroll=Q.QScrollArea();scroll.setWidgetResizable(True);side.addWidget(scroll,1)
        controls=Q.QWidget();controls.setObjectName('inspector');self.editor=controls;scroll.setWidget(controls);self.control_scroll=scroll
        form=Q.QVBoxLayout(controls);form.setContentsMargins(0,0,6,0);form.setSpacing(12)
        source,source_layout=card('Source & aperture');form.addWidget(source)
        self.sources=SourceEditor();source_layout.addWidget(self.sources);self.sources.changed.connect(self.edited)
        source_layout.addWidget(label('Click the 2D frame to move the selected anchor. Coordinates are raw, binned pixels.',wrap=True))
        row=Q.QHBoxLayout();self.add=Q.QPushButton('+ Joint companion');self.remove=Q.QPushButton('Remove')
        row.addWidget(self.add);row.addWidget(self.remove);source_layout.addLayout(row)
        source_layout.addWidget(label('Bounded PypeIt uses one source. A companion requires experimental joint profiles.',wrap=True))
        self.add.clicked.connect(self.add_source);self.remove.clicked.connect(self.remove_source)
        sky,sky_layout=card('Background');form.addWidget(sky)
        self.sky_auto=Q.QCheckBox('Nearest clean bands on both sides');self.sky_auto.setChecked(True);sky_layout.addWidget(self.sky_auto)
        self.sky_width=Q.QSpinBox();self.sky_width.setRange(15,50);self.sky_width.setValue(30)
        sky_layout.addWidget(label('Preferred width per side · pixels (minimum 15)'));sky_layout.addWidget(self.sky_width)
        self.sky_degree=Q.QSpinBox();self.sky_degree.setRange(1,3);self.sky_degree.setValue(2)
        sky_layout.addWidget(label('Spatial degree · 1 slope, 2 curved, 3 cubic'));sky_layout.addWidget(self.sky_degree)
        self.minimum_width=Q.QSpinBox();self.minimum_width.setRange(15,50);self.minimum_width.setValue(15)
        self.sigma=Q.QDoubleSpinBox();self.sigma.setLocale(QtCore.QLocale.c());self.sigma.setRange(3,8);self.sigma.setDecimals(4);self.sigma.setValue(4)
        self.fixed_width=Q.QCheckBox('Require full width')
        sky_layout.addWidget(label('Minimum width per side · pixels'));sky_layout.addWidget(self.minimum_width)
        sky_layout.addWidget(self.fixed_width)
        sky_layout.addWidget(label('Rejection threshold · sigma'));sky_layout.addWidget(self.sigma)
        self.minimum_width.valueChanged.connect(self.edited)
        self.fixed_width.toggled.connect(self.edited);self.sigma.valueChanged.connect(self.edited)
        self.sky_width.valueChanged.connect(self.edited);self.sky_degree.valueChanged.connect(self.edited)
        self.include=Q.QLineEdit();self.exclude=Q.QLineEdit()
        self.include.setAccessibleName('Included background bands');self.exclude.setAccessibleName('Excluded background bands')
        sky_layout.addWidget(label('Include · lower:upper'));sky_layout.addWidget(self.include)
        sky_layout.addWidget(label('Exclude · optional'));sky_layout.addWidget(self.exclude);self.exclude.setPlaceholderText('No excluded bands')
        self.background_hint=label('',wrap=True);sky_layout.addWidget(self.background_hint)
        self.sky_auto.toggled.connect(self.background_changed)
        self.include.textChanged.connect(self.edited);self.exclude.textChanged.connect(self.edited)
        engine,engine_layout=card('Extraction');form.addWidget(engine)
        self.engine=Q.QComboBox();self.engine.addItems(['PypeIt · bounded background','Joint profiles · experimental','Legacy PypeIt · recipe replay']);engine_layout.addWidget(self.engine)
        self.manual=Q.QCheckBox('Use selected source anchors');self.manual.setChecked(True);engine_layout.addWidget(self.manual)
        self.degree=Q.QComboBox();self.degree.addItems(['Select from held-out sky','Constant','Linear','Quadratic']);engine_layout.addWidget(self.degree);self.degree.setVisible(False)
        self.manual.toggled.connect(self.source_mode_changed);self.engine.currentIndexChanged.connect(self.engine_changed);self.degree.currentIndexChanged.connect(self.edited)
        self.preview_button=Q.QPushButton('Preview boxcar counts')
        self.preview_button.clicked.connect(self.preview_counts)
        engine_layout.addWidget(self.preview_button)
        self.control_cards=(source,sky,engine)
        recipebar=Q.QHBoxLayout();self.save=Q.QPushButton('Save recipe');self.load=Q.QPushButton('Load recipe')
        recipebar.addWidget(self.save);recipebar.addWidget(self.load);form.addLayout(recipebar);form.addStretch()
        self.save.clicked.connect(self.save_recipe_dialog);self.load.clicked.connect(self.load_recipe_dialog)
        self.notice=label('Open a completed night to begin.','notice',True);side.addWidget(self.notice)
        jobbar=Q.QHBoxLayout();self.run_button=Q.QPushButton('Extract new revision');self.run_button.setObjectName('primary');self.cancel_button=Q.QPushButton('Cancel');self.cancel_button.setVisible(False)
        jobbar.addWidget(self.run_button,1);jobbar.addWidget(self.cancel_button);side.addLayout(jobbar)
        self.run_button.clicked.connect(self.start_job);self.cancel_button.clicked.connect(self.cancel_job)
        self.progress=Q.QProgressBar();self.progress.setTextVisible(False);self.progress.setRange(0,1);self.progress.setValue(0);self.progress.hide();side.addWidget(self.progress)
        panel=Q.QWidget();panel_layout=Q.QVBoxLayout(panel);panel_layout.setContentsMargins(0,0,0,0);panel_layout.setSpacing(5);body_layout.addWidget(panel,1)
        heading=Q.QHBoxLayout();titles=Q.QHBoxLayout()
        self.target_title=label('EFOSpec','targetTitle');self.context_label=label('Open a night to inspect and refine its extraction.','muted',True)
        titles.addWidget(self.target_title);titles.addWidget(self.context_label,1);heading.addLayout(titles,1)
        self.snr_label=label('—','chip');heading.addWidget(self.snr_label);panel_layout.addLayout(heading)
        self.quality=label('','notice',True);self.quality.setStyleSheet('padding: 5px 10px; font-size: 12px');panel_layout.addWidget(self.quality)
        self.quality.hide()
        figure_card=Q.QFrame();figure_card.setObjectName('card')
        figure_layout=Q.QVBoxLayout(figure_card)
        figure_layout.setContentsMargins(6,5,6,5)
        self.editor_page=figure_card
        self.build_workflow(workspace_layout,panel_layout,figure_card)
        tools=Q.QHBoxLayout();self.view_buttons={}
        for name in ('Inspect','Pan','Zoom'):
            button=Q.QToolButton();button.setText(name);button.setCheckable(True)
            button.clicked.connect(lambda checked,n=name:self.set_view_mode(n));tools.addWidget(button);self.view_buttons[name]=button
        self.view_buttons['Inspect'].setChecked(True)
        reset=Q.QPushButton('Reset view');reset.clicked.connect(self.reset_view);tools.addWidget(reset);tools.addStretch()
        export=Q.QPushButton('Save PDF + JPG');export.clicked.connect(self.export_plot);tools.addWidget(export)
        self.profile_mode=Q.QComboBox();self.profile_mode.addItems(['Summed profiles','Excess scatter']);self.profile_mode.currentIndexChanged.connect(self.redraw);tools.addWidget(self.profile_mode)
        figure_layout.addLayout(tools)
        self.figure=Figure(figsize=(11,8),dpi=100,layout='constrained',facecolor='white')
        self.canvas=FigureCanvasQTAgg(self.figure)
        self.canvas.setMinimumSize(780,400)
        plot_scroll=Q.QScrollArea();plot_scroll.setWidgetResizable(True)
        plot_scroll.setWidget(self.canvas);figure_layout.addWidget(plot_scroll,1)
        self.toolbar=NavigationToolbar2QT(self.canvas,self);self.toolbar.hide()
        grid=self.figure.add_gridspec(2,2,width_ratios=[.85,1.45])
        self.image_ax=self.figure.add_subplot(grid[:,0])
        self.profile_ax=self.figure.add_subplot(grid[0,1],sharex=self.image_ax)
        self.spectrum_ax=self.figure.add_subplot(grid[1,1])
        self.canvas.mpl_connect('button_press_event',self.pick_source)
        self.legend=Q.QLabel()
        self.legend.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        figure_layout.addWidget(self.legend)
        self.details_button=Q.QToolButton();self.details_button.setText('Revisions && activity');self.details_button.setCheckable(True)
        self.details_button.setToolButtonStyle(QtCore.Qt.ToolButtonStyle.ToolButtonTextBesideIcon);self.details_button.setArrowType(QtCore.Qt.ArrowType.RightArrow)
        side.insertWidget(3,self.details_button)
        self.details,details_layout=card('Extraction activity');self.details.hide();side.insertWidget(3,self.details,1)
        historybar=Q.QVBoxLayout();self.history=Q.QComboBox();historybar.addWidget(self.history,1)
        self.history.setPlaceholderText('No completed revisions for this exposure')
        self.history.setAccessibleName('Completed extraction revisions')
        self.open_revision=Q.QPushButton('Open revision');historybar.addWidget(self.open_revision);self.open_revision.clicked.connect(self.show_revision);details_layout.addLayout(historybar)
        self.log=Q.QPlainTextEdit();self.log.setReadOnly(True);details_layout.addWidget(self.log,1)
        self.log.setPlaceholderText('Worker messages will appear here during extraction.')
        self.history.currentIndexChanged.connect(self.select_comparison)
        self.history.currentIndexChanged.connect(self.show_saved_log)
        self.compare_button=Q.QPushButton('Compare with parent')
        self.compare_button.clicked.connect(lambda:self.goto_step(6))
        historybar.addWidget(self.compare_button)
        self.compare_button.setEnabled(False)
        self.details_button.setEnabled(False)
        self.details_button.toggled.connect(self.toggle_details)
        self.review_page=Q.QWidget();self.review_layout=Q.QVBoxLayout(self.review_page)
        self.review_layout.setContentsMargins(20,20,20,10)
        review_bar=Q.QHBoxLayout();self.reviews=Q.QComboBox();self.reviews.setAccessibleName('Source-review exposure')
        self.reviews.addItem('Open a night or a source-review packet',None)
        self.reviews.currentIndexChanged.connect(self.change_review);review_bar.addWidget(self.reviews,1)
        self.review_open=Q.QPushButton('Open review packet…');self.review_open.clicked.connect(self.choose_review);review_bar.addWidget(self.review_open)
        self.edit_failure=Q.QPushButton('Review extraction in Spectra')
        self.edit_failure.clicked.connect(lambda:self.select_raw(self.reviews.currentData()['raw']))
        self.edit_failure.hide()
        review_bar.addWidget(self.edit_failure)
        self.review_layout.addLayout(review_bar)
        self.review_notice=label('Select a failed-exposure QC packet to choose its source and local background.','notice',True)
        self.review_layout.addWidget(self.review_notice)
        self.failure_details=Q.QPlainTextEdit();self.failure_details.setReadOnly(True)
        self.failure_details.setAccessibleName('Reduction error log');self.failure_details.setMaximumHeight(240)
        self.failure_details.hide();self.review_layout.addWidget(self.failure_details)
        self.failure_figures=Q.QTabWidget();self.failure_figures.hide()
        self.review_layout.addWidget(self.failure_figures,1)
        self.review_placeholder=label('Source identity is selected by the observer. Original raw files and products are preserved.',wrap=True)
        self.review_layout.addWidget(self.review_placeholder,1)
        self.tabs.addTab(self.review_page,'Source review')
        from .typing_editor import TypingEditor
        self.typing_editor=TypingEditor();self.host_stack=Q.QStackedWidget()
        self.host_stack.addWidget(self.typing_editor)
        self.host_empty=label('Select a science spectrum for metadata review.','notice',True)
        self.host_stack.addWidget(self.host_empty)
        self.tabs.addTab(self.host_stack,'Host && redshift')
        self.tabs.setTabEnabled(2,False)
        self.timer=QtCore.QTimer(self);self.timer.setInterval(350);self.timer.timeout.connect(self.poll_job);self.timer.start()
        self.cancel_button.setEnabled(False);self.run_button.setEnabled(False);self.open_revision.setEnabled(False);self.editor.setEnabled(False)
        for combo in self.findChildren(Q.QComboBox):
            combo.setSizeAdjustPolicy(Q.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(12)
        self.statusBar().showMessage('Ready · original products are preserved')
        if run:self.open_run(run)

    def toggle_details(self,visible):
        self.details.setVisible(visible)
        self.control_scroll.setVisible(not visible)
        if visible and self.pages.currentWidget()==self.editor_page:
            self.steps.select(7)
        elif not visible and self.steps.group.checkedId()==7:
            self.steps.select(2)
        self.details_button.setArrowType(QtCore.Qt.ArrowType.DownArrow if visible else QtCore.Qt.ArrowType.RightArrow)

    def reset_view(self):
        self.plot_limits=None
        self.toolbar.update()
        self.redraw()

    def set_view_mode(self,name):
        current=str(self.toolbar.mode)
        if current:self.toolbar.pan() if 'pan' in current else self.toolbar.zoom()
        if name=='Pan':self.toolbar.pan()
        elif name=='Zoom':self.toolbar.zoom()
        for key,button in self.view_buttons.items():button.setChecked(key==name)
        if self.selector:self.selector.set_active(name=='Inspect')

    @house_style
    def export_plot(self):
        if not self.exposure:return
        from .figure_style import save_qc
        from datetime import datetime
        import uuid
        folder=Q.QFileDialog.getExistingDirectory(self,'Save PDF and 300-dpi JPG',str(self.session.run))
        if not folder:return
        legend=title=None
        try:
            legend=self.figure.legend(*self.profile_ax.get_legend_handles_labels(),loc='outside lower center',ncols=3,fontsize=14)
            title=self.figure.suptitle(plain_tex(self.exposure.result['object']+' -- '+self.quality.text().replace('·',' / ')),fontsize=14)
            title.set_visible(True)
            stem=save_qc(self.figure,folder,'gui-'+datetime.now().strftime('%Y%m%dT%H%M%S')+'-'+uuid.uuid4().hex[:6],self.exposure.result['object'],tick_fontsize=18,legend_fontsize=18,title_fontsize=16,label_fontsize=17,preserve_legends=True)
            self.statusBar().showMessage('Saved PDF and 300-dpi JPG: '+str(stem))
        except (OSError,ValueError) as exc:self.error(exc)
        finally:
            if legend:legend.remove()
            if title:title.set_visible(False)
            self.redraw()

    def background_changed(self,*_):
        automatic=self.sky_auto.isChecked()
        self.include.setReadOnly(automatic)
        self.exclude.setReadOnly(automatic and self.engine.currentIndex()!=0)
        if automatic:
            self.include.setText(band_text(self.saved_bands) if self.engine.currentIndex()==2 else '')
        elif self.engine.currentIndex()==0 and self.exposure and not self.include.text().strip() and self.manual.isChecked():
            from .local_sky import exposure_sky_inputs
            try:
                proposed=self.exposure.default_recipe()
                proposed.update(source_mode='manual',objects=self.source_values())
                proposed['sky']=dict(mode='pypeit_local',include=[],exclude=[],degree=self.sky_degree.value(),
                    sigma_clip=self.sigma.value(),width_pixels=self.sky_width.value(),minimum_width_pixels=self.minimum_width.value())
                mask,_,_=exposure_sky_inputs(self.exposure,proposed)
                self.include.setText(band_text(common_sky_bands(mask,self.exposure.window.origin[1])))
            except (ValueError,IndexError):pass
        self.background_hint.setText('Nearest clean bands; may narrow to 15 pixels. Both sides are required. Inspect the overlay.' if automatic
                                    else 'Drag the spatial profile or edit bands. Source wings are excluded.')
        self.edited()

    def error(self,exc):
        self.notice.setText(str(exc));self.notice.setProperty('invalid',True);self.notice.style().unpolish(self.notice);self.notice.style().polish(self.notice)
        self.statusBar().showMessage(str(exc),8000)

    def choose_run(self):
        path=Q.QFileDialog.getExistingDirectory(self,'Open an observing night or reduction folder')
        if path:self.open_run(path)

    def open_run(self,path):
        try:
            raw = None
            if str(path).startswith('efospec:'):
                path, raw = parse_review_url(str(path))
            if self.is_running() or (self.review_editor and self.review_editor.is_running()):
                raise ValueError('Finish or cancel the extraction before changing nights.')
            session=resolve_session(path)
            new = None
            if session.manifest['results']:
                options = {'session':session} if session.origins else {}
                new = Workbench(session.run,self.reference_root,**options)
            if self.backend:self.backend.close()
            self.backend=new;self.session=session;self.exposure=None
            self.clear_review()
            self.clear_exposure()
            self.details_button.setChecked(False)
            self.log.clear();self.statusBar().clearMessage()
            self.last_completed=None
            self.setWindowTitle(f'EFOSpec  ·  {session.night}')
            self.path_label.setText(session.night);self.path_label.setToolTip(str(session.run))
            previous=(self.settings.value('last_product','') if self.settings and self.settings.value('last_run')==str(session.selected) else '')
            self.exposures.blockSignals(True);self.exposures.clear()
            for i,entry in enumerate(new.exposures if new else []):
                r=session.manifest['results'][i]
                stamp=r.get('date_obs') or Path(r.get('raw','')).name
                self.exposures.addItem(f'{entry["object"]} · {entry["grism"]} · {stamp.split("T")[-1]}',entry['id'])
                self.exposures.setItemData(i,str(r.get('raw','')),QtCore.Qt.ItemDataRole.ToolTipRole)
            index=self.exposures.findData(previous)
            if index>=0:self.exposures.setCurrentIndex(index)
            for item in failures(session.manifest):
                name=Path(item.get('path','')).name
                if name and self.exposures.findData({'raw':name})<0:self.exposures.addItem(f'{item.get("object",name)} · review · {name.split("T")[-1].removesuffix(".fits")}',{'raw':name})
            self.spectra_stack.setCurrentIndex(0)
            self.exposures.blockSignals(False)
            self.fill_observations()
            scope = 'Night' if session.origins is not None else 'Revision'
            self.night_label.setText(f'{session.night}   ·   {scope}   ·   Spectra {len(session.manifest["results"])}   ·   Total {self.exposures.count()}')
            self.night_label.setToolTip(str(session.selected))
            self.reviews.blockSignals(True);self.reviews.clear();self.reviews.addItem('Select a source-review exposure…',None)
            for packet in session.reviews:
                info=json.loads(packet.read_text())
                self.reviews.addItem(f'{info.get("object", "Unverified source")} · {info["raw_name"]}',str(packet))
            reviewed = {json.loads(p.read_text())['raw_name'] for p in session.reviews}
            for item in failures(session.manifest):
                name=Path(item.get('path', '')).name
                if name and name not in reviewed:
                    self.reviews.addItem(f'{item.get("object", "Unknown")} · {name}', {'raw':name})
                    reviewed.add(name)
            self.reviews.blockSignals(False)
            self.tabs.setTabText(1,f'Source review ({self.reviews.count()-1})')
            self.review_notice.setText('Choose the source explicitly; polynomial background extraction remains experimental.' if session.reviews
                                      else 'Choose an exposure to inspect its completed stages and pending checks. Manual extraction requires a compatible review packet.')
            if session.warnings:self.review_notice.setText(self.review_notice.text()+'\n'+'\n'.join(session.warnings))
            self.goto_step(0)
            self.tabs.setCurrentIndex(0 if new else 1)
            if new and not raw:self.change_exposure()
            self.refresh_history()
            if not new:
                self.editor.setEnabled(False);self.run_button.setEnabled(False)
                self.target_title.setText('No flux-calibrated spectra');self.context_label.setText('Inspect saved counts and remaining checks in the Source review tab.')
                self.snr_label.setText('—')
                for ax in (self.spectrum_ax,self.image_ax,self.profile_ax):ax.clear()
                self.canvas.draw_idle()
            if session.reviews and session.selected.name=='review.json' and not raw:
                packet=json.loads(session.reviews[0].read_text())
                self.select_raw(packet['raw_name'])
            elif raw:self.select_raw(raw)
            elif not new and self.reviews.count()>1:
                entry=self.reviews.itemData(1)
                self.select_raw(entry['raw'] if isinstance(entry,dict) else json.loads(Path(entry).read_text())['raw_name'])
            if self.settings:self.settings.setValue('last_run',str(session.selected));self.settings.sync()
        except (OSError,ValueError,KeyError,ImportError) as exc:self.error(exc)

    def select_raw(self, raw):
        if not self.session:raise ValueError('Open a reduction run before selecting an exposure.')
        for index in range(1, self.reviews.count()):
            data=self.reviews.itemData(index)
            name=data['raw'] if isinstance(data,dict) else json.loads(Path(data).read_text())['raw_name']
            if name==raw:
                self.exposures.blockSignals(True)
                self.exposures.setCurrentIndex(self.exposures.findData({'raw':raw}))
                self.exposures.blockSignals(False)
                with QtCore.QSignalBlocker(self.reviews):
                    self.reviews.setCurrentIndex(index)
                self.open_failed_spectrum(data,raw)
                return
        raise ValueError('No failed exposure with this filename in the selected run: '+raw)

    def open_failed_spectrum(self, data, raw):
        from .background_gui import BackgroundEditor
        if self.is_running() or (self.review_editor and self.review_editor.is_running()):
            raise ValueError('Finish or cancel extraction before changing exposure.')
        self.clear_review()
        self.clear_exposure()
        self.goto_step(0)
        self.details_button.setChecked(False)
        for i in range(1,self.reviews.count()):
            packet=self.reviews.itemData(i)
            name=packet['raw'] if isinstance(packet,dict) else json.loads(Path(packet).read_text())['raw_name']
            if name==raw:
                with QtCore.QSignalBlocker(self.reviews):
                    self.reviews.setCurrentIndex(i)
                data=packet
                break
        if isinstance(data,dict):
            item=next(e for e in failures(self.session.manifest) if Path(e['path']).name==raw)
            if not any(Path(e.get('path','')).name==raw for e in self.session.manifest['errors']):
                self.change_review()
                self.tabs.setCurrentIndex(1)
                return
            data=dict(parent_run=str(self.session.review_run(raw)),raw_name=raw,object=item.get('object',raw))
        try:
            panel=BackgroundEditor(data,self.reference_root,parent=self.spectra_stack)
        except (OSError,ValueError,KeyError,ImportError) as exc:
            # Missing calibration/windows remain inspectable; never erase the original error log.
            self.change_review()
            self.edit_failure.hide()
            self.review_placeholder.setText('The original diagnostics remain available for inspection.')
            self.review_notice.setText('Extraction unavailable: '+str(exc))
            self.tabs.setCurrentIndex(1);self.run_button.setEnabled(False)
            return
        page=Q.QWidget();layout=Q.QVBoxLayout(page);layout.setContentsMargins(6,0,6,0)
        back=Q.QPushButton('Exposures');back.setToolTip('Back to exposure list')
        panel.header_layout.insertWidget(0,back);layout.addWidget(panel,1)
        def return_to_list():
            self.clear_review()
            self.goto_step(0)
        back.clicked.connect(return_to_list)
        if hasattr(panel,'steps'):
            panel.steps.changed.connect(lambda index:return_to_list() if index==0 and not panel.is_running() else None)
        panel.runningChanged.connect(lambda running:back.setEnabled(not running))
        self.review_editor=panel;panel.runningChanged.connect(self.poll_job)
        item=next((e for e in failures(self.session.manifest) if Path(e.get('path','')).name==raw),None)
        if item:
            self.failure_details.setPlainText(failure_log(self.session.review_run(raw),item))
            self.failure_details.show()
        self.review_notice.setText('Edit this exposure in Spectra. Select a different file here to review it.')
        self.review_placeholder.hide()
        while self.spectra_stack.count()>1:
            old=self.spectra_stack.widget(1);self.spectra_stack.removeWidget(old);old.deleteLater()
        self.spectra_stack.addWidget(page);self.spectra_stack.setCurrentWidget(page)
        self.tabs.setCurrentIndex(0)

    def choose_review(self):
        path,_=Q.QFileDialog.getOpenFileName(self,'Open source-review packet','','Review packet (review.json)')
        if path:self.open_run(path)

    def clear_review(self):
        if self.review_editor:
            if self.spectra_stack.isAncestorOf(self.review_editor):
                self.spectra_stack.setCurrentIndex(0)
            self.review_editor.close();self.review_layout.removeWidget(self.review_editor);self.review_editor.deleteLater()
            self.review_editor=None
        self.edit_failure.hide()
        self.review_placeholder.setText('Select a review entry by raw filename.')
        self.review_placeholder.show()
        self.review_notice.show()
        self.failure_details.clear();self.failure_details.hide()
        while self.failure_figures.count():
            widget=self.failure_figures.widget(0);self.failure_figures.removeTab(0);widget.deleteLater()
        self.failure_figures.hide()

    def change_review(self,*_):
        path=self.reviews.currentData()
        self.clear_review()
        if not path:
            self.review_notice.setText('Choose an exposure for review.')
            return
        raw=path['raw'] if isinstance(path,dict) else json.loads(Path(path).read_text())['raw_name']
        self.clear_exposure()
        self.goto_step(0)
        with QtCore.QSignalBlocker(self.exposures):
            self.exposures.setCurrentIndex(self.exposures.findData({'raw':raw}))
        item=next((e for e in failures(self.session.manifest) if Path(e.get('path','')).name==raw), None)
        if item:
            self.failure_details.setPlainText(failure_log(self.session.review_run(raw),item));self.failure_details.show()
        if isinstance(path,dict):
            self.review_notice.setText(f'{item.get("object",raw)} · {item.get("code","Review required")}')
            self.show_review_figures(raw)
            recoverable=any(Path(e.get('path','')).name==raw for e in self.session.manifest['errors'])
            self.edit_failure.setVisible(recoverable)
            self.review_placeholder.setText('Open the extraction editor to check for a usable detector window.'
                if recoverable else 'Inspect the saved diagnostics and pending checks. This entry has no failed extraction to refit.')
            return
        try:
            from .background_gui import BackgroundEditor
            panel=BackgroundEditor(path,self.reference_root,parent=self.review_page)
            self.review_editor=panel;self.review_placeholder.hide()
            if hasattr(panel,'steps'):
                panel.steps.changed.connect(lambda index:self.tabs.setCurrentIndex(0) if index==0 else None)
            self.review_layout.addWidget(panel,1);panel.runningChanged.connect(self.poll_job)
            self.review_notice.setVisible(bool(self.session and self.session.warnings))
        except (OSError,ValueError,KeyError,ImportError) as exc:self.review_notice.setText(str(exc))

    def show_review_figures(self, raw):
        """Reuse saved, house-styled previews; never generate a replacement spectrum."""
        from .inventory import sha256
        for record in self.session.manifest.get('review_counts', []):
            if Path(record['raw']).name!=raw:continue
            try:
                for name,digest in record['product_sha256'].items():
                    path=Path(name);path.resolve().relative_to(self.session.review_run(raw))
                    if sha256(path)!=digest:raise ValueError('Review counts changed since reduction.')
                folder=Path(record['product']).parent.parent/'plots'
                folder.resolve().relative_to(self.session.review_run(raw))
                for name in ('counts','traces','profiles'):
                    path=folder/(name+'.png')
                    if not path.is_file():continue
                    view=Q.QLabel();view.setPixmap(QtGui.QPixmap(str(path)).scaledToWidth(
                        1000,QtCore.Qt.TransformationMode.SmoothTransformation))
                    view.setAccessibleName('Saved review '+name)
                    scroll=Q.QScrollArea();scroll.setWidget(view)
                    self.failure_figures.addTab(scroll,name.title())
                self.failure_figures.setVisible(self.failure_figures.count()>0)
            except (OSError,ValueError) as exc:
                self.failure_details.appendPlainText('Saved figures unavailable: '+str(exc))

    def clear_exposure(self):
        self.exposure=None
        self.legacy_recipe=None
        self.plot_limits=None
        self.preview_result=None
        self.local_selection=None
        self.comparison=None
        self.statusBar().clearMessage()
        self.log.clear()
        self.target_title.setText('Select an observation')
        self.context_label.clear();self.snr_label.clear();self.quality.clear()
        self.details_button.setChecked(False)
        show_notice(self.notice,'Select a spectrum to edit its extraction.')
        self.editor.setEnabled(False);self.run_button.setEnabled(False)
        self.sources.set_objects([])
        self.sources.name.clear()
        for field in self.sources.fields.values():field.clear()
        self.include.clear();self.exclude.clear()
        self.details_button.setEnabled(False)
        self.host_stack.setCurrentWidget(self.host_empty)
        self.tabs.setTabEnabled(2,False)
        self.refresh_history()
        self.legend.clear()
        for ax in self.figure.axes:ax.clear()
        self.canvas.draw_idle()

    def sync_metadata(self):
        e=self.exposure
        if not e or e.result.get('role')!='science':return
        if e.run not in self.host_editors:
            from .typing_editor import TypingEditor
            editor=TypingEditor() if self.host_editors else self.typing_editor
            if self.host_stack.indexOf(editor)<0:self.host_stack.addWidget(editor)
            editor.spectra.setEnabled(False)
            editor.spectra.setToolTip('Choose the exposure in Spectra.')
            editor.spectra.setSizeAdjustPolicy(Q.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            editor.open_run(e.run)
            self.host_editors[e.run]=editor
        editor=self.host_editors[e.run]
        expected=Path(e.result['product']).with_suffix('.asci').resolve()
        for i,row in enumerate((editor.document or {}).get('spectra',[])):
            if (e.run/row['path']).resolve()==expected:
                self.typing_editor=editor
                editor.spectra.setCurrentIndex(i)
                self.host_stack.setCurrentWidget(editor)
                self.tabs.setTabEnabled(2,True)
                return

    def change_exposure(self,*_):
        from pypeit.pkg.exceptions import PypeItError
        data=self.exposures.currentData()
        if isinstance(data,dict):
            try:self.open_failed_spectrum(data,data['raw'])
            except (OSError,ValueError,KeyError) as exc:self.error(exc)
            return
        if not self.backend or not data:return
        self.clear_review()
        self.review_notice.setText('Choose an exposure by its raw filename. Review counts and failure details here.')
        with QtCore.QSignalBlocker(self.reviews):self.reviews.setCurrentIndex(0)
        self.clear_exposure()
        self.details_button.setChecked(False)
        self.goto_step(0)
        try:
            self.exposure=self.backend.exposure(self.exposures.currentData(),inspect_backup=True)
            mode='raw-only' if self.exposure.context.calibration else 'archived references'
            association=self.exposure.result.get('target',{}).get('association','unverified')
            r=self.exposure.result
            self.target_title.setText(r['object'])
            self.sync_metadata()
            self.refresh_history()
            self.details_button.setEnabled(True)
            self.goto_step(2)
            self.saved_spectrum=read_flux_spectrum(r['product'])
            summary,warning=quality_summary(self.saved_spectrum['header'], r.get('sky_flexure'),
                                            self.saved_spectrum['flag_count'])
            show_notice(self.quality,summary,warning)
            self.quality.setToolTip(str(r.get('flux_warning') or '')+'  '+str(self.exposure.run))
            self.context_label.setText(f'{r["grism"]}  /  {r["slit"]}  ·  {r["exptime_s"]:g} s  ·  {mode}\n{Path(r["raw"]).name}  ·  {association.replace("_"," ")}')
            self.snr_label.setText(f'S/N  {r["median_native_snr_4000_8500"]:.1f} / pixel')
            if self.settings:
                self.settings.setValue('last_run',str(self.session.selected));self.settings.setValue('last_product',self.exposures.currentData())
                self.settings.sync()
            try:
                self.exposure.require_replay_inputs()
            except ValueError:
                self.editor.setEnabled(False)
                self.profile_mode.setCurrentIndex(0)
                self.profile_mode.setEnabled(False)
            else:
                self.editor.setEnabled(True)
                self.profile_mode.setEnabled(True)
            self.loading=True
            self.engine.setCurrentIndex(0)
            self.sigma.setValue(4);self.minimum_width.setValue(15);self.sky_width.setValue(30)
            self.fixed_width.setChecked(False);self.sky_degree.setValue(2)
            self.set_view_mode('Inspect')
            self.toolbar.update()
            self.set_sources([self.exposure.primary_object()]);self.manual.setChecked(True)
            self.saved_bands=common_sky_bands(self.exposure.images.get('sky_input_mask'),self.exposure.window.origin[1])
            self.sky_auto.setChecked(True);self.background_changed()
            self.loading=False;self.edited()
        except (OSError,ValueError,KeyError,PypeItError) as exc:
            self.loading=False;self.clear_exposure();self.goto_step(0);self.error(exc);self.editor.setEnabled(False);self.run_button.setEnabled(False)
            for ax in (self.spectrum_ax,self.image_ax,self.profile_ax):ax.clear()
            self.canvas.draw_idle()

    def set_sources(self,objects):
        self.sources.set_objects(objects)
        self.remove.setEnabled(self.manual.isChecked() and len(objects)>1);self.add.setEnabled(self.manual.isChecked() and len(objects)<2)

    def source_mode_changed(self,*_):
        manual=self.manual.isChecked();self.sources.setEnabled(manual)
        if not manual and self.engine.currentIndex()==0:self.sky_auto.setChecked(True)
        self.add.setEnabled(manual and len(self.source_values())<2)
        self.remove.setEnabled(manual and len(self.source_values())>1)
        self.edited()

    def source_values(self):
        return self.sources.objects()

    def add_source(self):
        if not self.exposure:return
        objects=self.source_values()
        if len(objects)>=2:return
        obj=dict(objects[0],id='host',label='host',kind='galaxy',spat=objects[0]['spat']+15.)
        self.engine.setCurrentIndex(1)
        self.set_sources(objects+[obj]);self.sources.selector.setCurrentIndex(1);self.edited()

    def remove_source(self):
        self.set_sources(self.source_values()[:1]);self.edited()

    def engine_changed(self,*_):
        joint=self.engine.currentIndex()==1;self.degree.setEnabled(joint);self.degree.setVisible(joint)
        self.sky_width.setVisible(self.engine.currentIndex()==0);self.sky_degree.setVisible(self.engine.currentIndex()==0)
        if joint:
            self.manual.setChecked(True);self.sky_auto.setChecked(False)
            if self.exposure and not self.include.text().strip():
                self.background_hint.setText('Select nearby background on both sides of the sources.')
        self.manual.setEnabled(not joint);self.sky_auto.setEnabled(not joint);self.edited()

    def recipe(self):
        if not self.exposure:raise ValueError('Open a completed exposure first')
        r=self.exposure.default_recipe()
        r['source_mode']='manual' if self.manual.isChecked() else 'automatic'
        r['objects']=self.source_values() if self.manual.isChecked() else []
        r['sky']={'mode':'automatic' if self.sky_auto.isChecked() else 'regions',
                  'include':[] if self.sky_auto.isChecked() else bands(self.include.text()),
                  'exclude':[] if self.sky_auto.isChecked() else bands(self.exclude.text())}
        if self.engine.currentIndex()==1:
            r.update(schema_version=2,engine_version='efospec-joint-1',background_degree=['auto',0,1,2][self.degree.currentIndex()])
        elif self.engine.currentIndex()==0:
            if r['source_mode']=='automatic':
                if not self.sky_auto.isChecked():raise ValueError('Select a source anchor to edit background bands')
                r['sky']={'mode':'bounded','include':[],'exclude':[]}
            else:
                r['sky'].update(mode='pypeit_local',degree=self.sky_degree.value(),
                                sigma_clip=self.sigma.value(),exclude=bands(self.exclude.text()))
                if self.sky_auto.isChecked():
                    r['sky']['width_pixels']=self.sky_width.value()
                    if not self.fixed_width.isChecked():
                        r['sky']['minimum_width_pixels']=self.minimum_width.value()
        return r

    def checked_recipe(self):
        self.exposure.require_replay_inputs(joint=self.engine.currentIndex()==1)
        recipe=self.recipe()
        if self.engine.currentIndex()==0 and len(recipe['objects'])>1:
            raise ValueError('Remove the companion or select experimental joint profiles.')
        if self.engine.currentIndex()==2:
            if recipe!=getattr(self,'legacy_recipe',None):
                raise ValueError('Legacy replay requires an unchanged imported recipe.')
        elif self.manual.isChecked() and not self.sky_auto.isChecked():
            from .recipes import check_new_bands
            check_new_bands(recipe['sky']['include'],recipe['objects'])
        return recipe

    def edited(self,*_):
        if self.loading or not self.exposure:return
        self.preview_result=None
        local=self.manual.isChecked() and self.engine.currentIndex()==0
        auto=self.sky_auto.isChecked()
        self.exclude.setReadOnly(auto and not local)
        self.sky_auto.setEnabled(self.engine.currentIndex()!=1 and self.manual.isChecked())
        if not self.manual.isChecked() and self.engine.currentIndex()==0:
            self.background_hint.setText('Automatic source detection also selects the two sky bands and degree.')
        elif local and auto:
            self.background_hint.setText('Inspect both blue bands. Drag on the profile to start a manual pair.')
        self.sky_width.setEnabled(local and auto)
        self.minimum_width.setEnabled(local and auto and not self.fixed_width.isChecked())
        self.fixed_width.setEnabled(local and auto)
        self.sigma.setEnabled(local)
        self.sky_degree.setEnabled(local)
        self.preview_button.setEnabled(False)
        self.local_selection=None
        try:
            recipe=self.checked_recipe()
            # Field edits use the verified in-memory exposure. Save and launch
            # independently reload and recheck all input hashes in Workbench.
            from .recipes import validate_recipe
            from .joint_revisions import validate_joint_recipe
            validate=validate_joint_recipe if recipe['schema_version']==2 else validate_recipe
            validate(recipe,self.exposure.window,self.exposure.hashes)
            if local:
                from .local_sky import exposure_sky_inputs
                self.local_selection=exposure_sky_inputs(self.exposure,recipe)
            self.statusBar().clearMessage()
            self.notice.setProperty('invalid',False);self.notice.style().unpolish(self.notice);self.notice.style().polish(self.notice)
            self.notice.setText('Fixed profiles · conditional errors. Inspect residuals and background alternatives.'
                if self.engine.currentIndex()==1 else 'Ready to extract · saves a new revision.')
            self.run_button.setEnabled(not self.is_running())
            self.preview_button.setEnabled(local and self.run_button.isEnabled())
        except (ValueError,TypeError,AttributeError) as exc:self.error(exc);self.run_button.setEnabled(False)
        self.redraw()

    def is_running(self):
        job=self.backend.job_status() if self.backend else None
        return bool(job and job['status']=='running')

    @house_style
    def redraw(self,*_):
        if self.loading or not self.exposure:return
        e=self.exposure;images=e.images
        axes=(self.image_ax,self.profile_ax,self.spectrum_ax)
        previous=self.plot_limits
        zoom=[(ax.get_xlim(),ax.get_ylim()) for ax in axes] if previous else None
        for ax in (self.spectrum_ax,self.image_ax,self.profile_ax):ax.clear()
        ax=self.spectrum_ax
        provisional='PROVISIONAL' in self.quality.text().upper() or 'wavelength unvalidated' in self.quality.text()
        if self.preview_result is None:
            spectrum=self.saved_spectrum
            wave=spectrum['wave']
            flux=np.where(spectrum['valid'],spectrum['flux'],np.nan)/1e-16
            sigma=spectrum['sigma']/1e-16
            ax.plot(wave,flux,color=BLUE,lw=1)
            ax.fill_between(wave,flux-sigma,flux+sigma,color=BLUE,alpha=.16)
            mark_flagged(ax, spectrum)
            if spectrum['flag_count']:
                style.styled_legend(ax,loc='best',fontsize=18)
            ax.set(xlabel='Air wavelength [Å]',ylabel=r'$F_\lambda$ [$10^{-16}$ cgs / Å]',
                   title='Saved flux' + (' (provisional)' if provisional else '') + r' $\pm 1\sigma$')
        else:
            preview=self.preview_result
            counts=np.where(preview['valid'],preview['counts'],np.nan)
            sigma=np.sqrt(preview['variance'])
            rows=np.arange(len(counts))+e.window.origin[0]
            ax.plot(rows,counts,color=RED,lw=1)
            ax.fill_between(rows,counts-sigma,counts+sigma,color=RED,alpha=.14)
            ax.set(xlabel='Raw spectral row',ylabel='Electrons',title='Boxcar preview (uncalibrated)')
        onslit=images.get('onslit',np.ones(images['data'].shape,dtype=bool)).astype(bool).copy()
        onslit[:,[0,-1]]=False
        residual=np.where(onslit,images['data']-images['sky'],np.nan);finite=residual[np.isfinite(residual)]
        low,high=np.percentile(finite,[5,99.5]);ny,nx=residual.shape;y0,x0=e.window.origin
        self.image_ax.imshow(residual,origin='lower',aspect='auto',cmap='gray_r',vmin=low,vmax=high,
            extent=[x0-.5,x0+nx-.5,y0-.5,y0+ny-.5],interpolation='nearest')
        self.image_ax.set(xlabel='Spatial pixel',ylabel='Raw spectral row',title='Sky-subtracted detector')
        spatial=np.arange(nx)+x0;edges=np.linspace(np.nanmin(images['waveair']),np.nanmax(images['waveair']),4)
        profiles=[]
        for i,(lo,hi) in enumerate(zip(edges[:-1],edges[1:])):
            selected=(images['waveair']>=lo)&(images['waveair']<hi)&np.isfinite(residual)
            if self.profile_mode.currentIndex()==0:
                profile=np.where(selected,residual,0).sum(axis=0)
            else:
                variance=(np.maximum(images['data'],0)+e.frame['metadata']['ESO DET OUT1 RON']**2 if not e.context.processed
                    else np.divide(1,e.context.processed['ivar'],out=np.full(residual.shape,np.nan),where=e.context.processed['ivar']>0))
                profile=np.sqrt(np.maximum(0,np.nanvar(np.where(selected,residual,np.nan),axis=0)-np.nanmean(np.where(selected,variance,np.nan),axis=0)))
            profiles.append(profile)
            self.profile_ax.plot(spatial,profile,lw=1.3,label=f'{lo:.0f}--{hi:.0f} Å',color=COLORS[i])
        self.profile_ax.set(xlabel='Spatial detector pixel',ylabel='Summed electrons' if self.profile_mode.currentIndex()==0 else 'Excess scatter [electrons]',title='Spatial profiles')
        from matplotlib.colors import to_hex
        keys='   '.join(f'<span style="color:{to_hex(COLORS[i])}">●</span> {a:.0f}–{b:.0f} Å'
                        for i,(a,b) in enumerate(zip(edges[:-1],edges[1:])))
        self.legend.setText('<b style="color:#c51c20">Trace and aperture</b>  ·  '
                            '<b style="color:#1261a3">Sky bands</b>  &nbsp; | &nbsp; Profiles  '+keys)
        self.image_ax.set_xlim(x0-.5,x0+nx-.5)
        protected=np.zeros(nx,bool)
        for trace in images.get('found_traces',[images['trace']]):
            protected|=(spatial>=np.min(trace)+x0-3)&(spatial<=np.max(trace)+x0+3)
        try:
            recipe=self.recipe();mask=sky_mask(recipe,e.window)
            local_trace=None
            if recipe['sky']['mode']=='pypeit_local':
                if self.local_selection is not None:
                    mask,local_trace,_=self.local_selection
            elif mask is None and self.engine.currentIndex()!=0:mask=images.get('sky_input_mask')
            if mask is not None:
                self.image_ax.imshow(np.where(mask,1.,np.nan),origin='lower',aspect='auto',
                    cmap=ListedColormap([BLUE]),alpha=.2,vmin=0,vmax=1,
                    extent=[x0-.5,x0+nx-.5,y0-.5,y0+ny-.5],interpolation='nearest')
                self.profile_ax.fill_between(spatial,0,mask.mean(axis=0),
                    transform=self.profile_ax.get_xaxis_transform(),color=BLUE,alpha=.2)
            for i,obj in enumerate(recipe['objects']):
                trace=(local_trace if local_trace is not None else images['trace'])+x0;anchor=obj['spec']-y0
                trace=trace+obj['spat']-np.interp(anchor,np.arange(ny),trace)
                color=RED if i==0 else '#7c85ba'
                self.image_ax.plot(trace,np.arange(ny)+y0,color=color,lw=1)
                self.image_ax.fill_betweenx(np.arange(ny)+y0,trace-obj['radius'],trace+obj['radius'],color=color,alpha=.2)
                self.profile_ax.axvline(obj['spat'],color=color,lw=1)
                self.profile_ax.axvspan(obj['spat']-obj['radius'],obj['spat']+obj['radius'],color=color,alpha=.16)
                protected|=(spatial>=np.min(trace)-obj['radius'])&(spatial<=np.max(trace)+obj['radius'])
        except (ValueError,TypeError,KeyError,AttributeError):pass  # Invalid edits remain visible in the controls.
        from .profile_limits import _profile_limit_samples,_profile_limits
        limits=_profile_limits([_profile_limit_samples(p,protected,edge_margin=3)[0] for p in profiles],background_subtracted=True)
        if limits:self.profile_ax.set_ylim(*limits)
        from matplotlib.ticker import MaxNLocator
        from matplotlib.text import Text
        self.plot_limits=[(ax.get_xlim(),ax.get_ylim()) for ax in axes]
        for i,axis in enumerate(axes):
            if previous and (i<2 or self.plot_preview==(self.preview_result is not None)):
                for dim,setter in enumerate((axis.set_xlim,axis.set_ylim)):
                    if not np.allclose(zoom[i][dim],previous[i][dim]):
                        setter(zoom[i][dim])
            ticks=MaxNLocator(nbins=3 if i==0 else 4).tick_values(*axis.get_xlim())
            step=ticks[1]-ticks[0]
            style.set_plotparams(axis,xticks=(step,step/4),yticks=None,fs=18)
            axis.yaxis.set_major_locator(MaxNLocator(nbins=6 if i==0 else 3))
            if i==1:axis.ticklabel_format(axis='y',style='sci',scilimits=(-3,4))
            axis.xaxis.label.set_fontsize(17);axis.yaxis.label.set_fontsize(17)
            axis.set_title(axis.get_title(),fontsize=16)
        self.plot_preview=self.preview_result is not None
        for text in self.figure.findobj(Text):
            text.set_fontfamily('serif');text.set_usetex(True)
            if text.get_text():text.set_text(plain_tex(text.get_text()))
        if self.selector:self.selector.disconnect_events()
        self.selector=SpanSelector(self.profile_ax,self.select_background,'horizontal',useblit=True,
                                   props={'facecolor':BLUE,'alpha':.3},button=1,minspan=.5)
        self.selector.set_active(not bool(self.toolbar.mode))
        self.canvas.draw_idle()

    def pick_source(self,event):
        if event.inaxes is not self.image_ax or event.button!=1 or self.toolbar.mode or not self.manual.isChecked():return
        if self.exposure and not self.is_running():
            self.sources.place(round(event.ydata),event.xdata)

    def select_background(self,lo,hi):
        if self.toolbar.mode or not self.exposure or self.is_running():return
        try:
            self.manual.setChecked(True)
            if self.sky_auto.isChecked():
                self.loading=True;self.sky_auto.setChecked(False);self.include.clear();self.loading=False
            self.include.setText(band_text(bands(self.include.text())+[[round(lo,2),round(hi,2)]]))
        except ValueError as exc:self.error(exc)

    def save_recipe(self,path):
        recipe=self.backend.validate(self.exposures.currentData(),self.checked_recipe())['recipe']
        with Path(path).open('x') as stream:
            json.dump(recipe,stream,indent=2)

    def load_recipe(self,path):
        recipe=json.loads(Path(path).read_text())
        if not isinstance(recipe,dict):raise ValueError('Expected an extraction recipe object.')
        recipe=self.backend.validate(self.exposures.currentData(),recipe)['recipe']
        sky=recipe['sky']
        if sky['mode']=='polynomial' or 'spatial_padding_pixels' in recipe:
            raise ValueError('This recipe needs the original recovery or CLI replay workflow.')
        if sky.get('width_pixels',30)<15 or round(sky.get('sigma_clip',4.),4)!=sky.get('sigma_clip',4.):
            raise ValueError('Cannot represent this width or sigma exactly. Use CLI replay.')
        self.legacy_recipe=recipe if recipe['schema_version']==1 and sky['mode'] in ('automatic','regions') else None
        self.loading=True
        self.sigma.setValue(sky.get('sigma_clip',4.))
        self.minimum_width.setValue(sky.get('minimum_width_pixels',15))
        self.fixed_width.setChecked('width_pixels' in sky and 'minimum_width_pixels' not in sky)
        self.engine.setCurrentIndex(1 if recipe['schema_version']==2 else (0 if recipe['sky']['mode'] in ('pypeit_local','bounded') else 2))
        self.manual.setChecked(recipe['source_mode']=='manual');self.set_sources(recipe['objects'] or [self.exposure.primary_object()])
        self.sky_auto.setChecked(recipe['sky']['mode'] in ('automatic','bounded') or (recipe['sky']['mode']=='pypeit_local' and not recipe['sky']['include']))
        self.sky_width.setValue(recipe['sky'].get('width_pixels',30));self.sky_degree.setValue(recipe['sky'].get('degree',2))
        self.include.setText(band_text(recipe['sky']['include']));self.exclude.setText(band_text(recipe['sky']['exclude']))
        self.degree.setCurrentIndex(['auto',0,1,2].index(recipe.get('background_degree','auto')))
        self.loading=False;self.background_changed()

    def save_recipe_dialog(self):
        path,_=Q.QFileDialog.getSaveFileName(self,'Save extraction recipe','','JSON (*.json)')
        if path:
            try:self.save_recipe(path)
            except (OSError,ValueError) as exc:self.error(exc)

    def load_recipe_dialog(self):
        path,_=Q.QFileDialog.getOpenFileName(self,'Load extraction recipe','','JSON (*.json)')
        if path:
            try:self.load_recipe(path)
            except (OSError,ValueError,KeyError) as exc:self.error(exc)

    def start_job(self):
        try:
            self.backend.start(self.exposures.currentData(),self.checked_recipe())
            self.goto_step(7)
            self.poll_job()
        except (OSError,ValueError) as exc:self.error(exc)

    def cancel_job(self):
        if self.backend:self.backend.cancel();self.poll_job()

    def poll_job(self,*_):
        review_running=bool(self.review_editor and self.review_editor.is_running())
        running=self.is_running()
        in_spectra=review_running and self.spectra_stack.isAncestorOf(self.review_editor)
        self.tabs.setTabEnabled(0,not review_running or in_spectra)
        self.tabs.setTabEnabled(1,not (running or in_spectra))
        self.open_button.setEnabled(not (running or review_running))
        self.review_open.setEnabled(not (running or review_running))
        self.reviews.setEnabled(not (running or review_running))
        if not self.backend:return
        status=self.backend.job_status()
        if not status:return
        running=status['status']=='running'
        if not running and self.last_completed==status['id']:return
        self.cancel_button.setEnabled(running);self.cancel_button.setVisible(running);self.progress.setVisible(running)
        self.steps.setEnabled(not running)
        self.run_button.setEnabled(False)
        self.exposures.setEnabled(not running)
        self.editor.setEnabled(not running and self.exposure is not None)
        self.history.setEnabled(not running)
        self.open_revision.setEnabled(not running and bool(self.history.count()))
        self.compare_button.setEnabled(not running and bool(self.comparison))
        self.progress.setRange(0,0 if running else 1);self.progress.setValue(0 if running else 1)
        self.log.setPlainText(status.get('log',''))
        self.log.moveCursor(QtGui.QTextCursor.MoveOperation.End)
        self.statusBar().showMessage(f'Revision {status["id"]} · {status["status"]}')
        if running:
            show_notice(self.notice,'Extracting a new revision…')
            return
        self.last_completed=status['id']
        self.refresh_history(status['id'])
        self.edited()
        self.statusBar().showMessage(f'Revision {status["id"]} · {status["status"]}')
        if status['status']=='failed':
            reason=next((line for line in reversed(status['log'].splitlines())
                         if line.startswith('reextract:')), 'See the worker log for details.')
            self.error('Extraction failed. '+reason.removeprefix('reextract: ').replace('; review bands.', '. Adjust both bands under Aperture & sky.'))
        elif status['status']=='cancelled':
            show_notice(self.notice,'Cancelled. Earlier products are unchanged.')
        else:
            show_notice(self.notice,'Revision saved. Review the final spectrum and its calibration flags.')
            if self.comparison:self.goto_step(6)

    def refresh_history(self, preferred=None):
        with QtCore.QSignalBlocker(self.history):
            self.history.clear()
            if self.backend and self.exposure:
                for record in reversed(self.backend.history()):
                    if record.get('product') != self.exposures.currentData():
                        continue
                    directory = self.backend.job_directory(record['id'])/'result'
                    if record.get('directory') != str(directory) or not self.revision_product(directory):
                        continue
                    self.history.addItem(record['id'], str(directory))
                    self.history.setItemData(self.history.count()-1, record['product'], QtCore.Qt.ItemDataRole.ToolTipRole)
            if self.history.count():
                self.history.setCurrentIndex(max(0, self.history.findText(preferred or '')))
        self.select_comparison()
        # A failed or cancelled attempt keeps its own log until the user picks a saved job.
        if preferred is None:
            self.show_saved_log()

    def show_saved_log(self):
        if self.comparison and not self.is_running():
            try:
                self.log.setPlainText(self.backend.worker_log(self.history.currentText()))
                self.log.moveCursor(QtGui.QTextCursor.MoveOperation.End)
            except (OSError, ValueError):
                self.log.setPlainText('No saved worker log for this revision.')

    def show_revision(self):
        if self.is_running():
            return
        self.select_comparison()
        if self.comparison:
            self.open_run(self.history.currentData())

    def closeEvent(self,event):
        if self.backend:self.backend.close()
        if self.review_editor:self.review_editor.close()
        self.timer.stop();event.accept()


class ReviewOpenEvents(QtCore.QObject):
    def __init__(self,window=None):
        super().__init__(window);self.window=window;self.received=False;self.pending=[];self.opening=False

    def attach(self,window):
        self.window=window;self.setParent(window)
        QtCore.QTimer.singleShot(0,self.deliver)

    def deliver(self):
        if self.window is None or self.opening:return
        self.opening=True
        try:
            while self.pending:
                self.window.open_run(self.pending.pop(0))
                self.window.show();self.window.raise_();self.window.activateWindow()
        finally:self.opening=False

    def eventFilter(self,watched,event):
        if event.type()==QtCore.QEvent.Type.FileOpen and event.url().scheme()=='efospec':
            self.received=True
            self.pending.append(event.url().toString())
            QtCore.QTimer.singleShot(0,self.deliver)
            return True
        return False


def launch(run=None,reference_root=None,*,smoke_test=False,raw=None):
    app=Q.QApplication.instance() or Q.QApplication(sys.argv[:1]);app.setApplicationName('EFOSpec')
    settings=None if smoke_test else QtCore.QSettings('EFOSpec','Desktop')
    if not smoke_test:run=initial_run(run,settings)
    if raw and run:
        from .review_handoff import review_url
        run=review_url(resolve_session(run).review_run(raw),raw)
    # Install the URL receiver before loading remembered products. Loading can
    # process native events, and an incompatible old product must not lose the URL.
    handler=ReviewOpenEvents();app.installEventFilter(handler)
    window=ExtractionWindow(None,reference_root,settings=settings)
    window.show()
    def open_initial():
        if not handler.received and run:window.open_run(run)
        handler.attach(window)
    QtCore.QTimer.singleShot(0,open_initial)
    # Dispose Qt children while its event dispatcher is still alive. Python
    # callback cycles can otherwise keep them past QApplication destruction.
    app.aboutToQuit.connect(window.close)
    app.aboutToQuit.connect(window.deleteLater)
    if smoke_test:
        def finish():
            ready=run is None or (window.session is not None and (
                window.exposure is not None or window.review_editor is not None or window.reviews.currentData() is not None))
            print(json.dumps({'application':'EFOSpec','qt_platform':app.platformName(),
                'tabs':window.tabs.count(),'ready':ready,
                'review_selection':window.reviews.currentData(),
                'run':str(window.session.run) if window.session else None}),flush=True)
            window.close();app.exit(0 if ready else 1)
        QtCore.QTimer.singleShot(600,finish)
    elif run is None:QtCore.QTimer.singleShot(300,lambda:window.choose_run() if window.session is None else None)
    return app.exec()


def initial_run(explicit, settings):
    """Remember a local night without shipping anyone's data paths in the package."""
    if explicit is not None:return explicit
    saved=settings.value('last_run','')
    if saved:
        try:resolve_session(saved);return saved
        except (OSError,ValueError,KeyError):pass
    return None


def common_sky_bands(mask, origin):
    """Display the intersection of saved sky selections, without changing the mask."""
    if mask is None:return []
    keep=np.asarray(mask,dtype=bool).all(axis=0)
    edges=np.flatnonzero(np.diff(np.r_[False,keep,False]))+origin
    return edges.reshape(-1,2).tolist()
