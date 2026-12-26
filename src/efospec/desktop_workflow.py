"""Navigation and preview pages for the completed-exposure editor."""
from pathlib import Path
import json

from PySide6 import QtWidgets as Q
import numpy as np

from .desktop_calibration import CalibrationView, associated_arc
from .desktop_spectrum import SpectrumView
from .desktop_ui import WorkflowSteps, preview_summary


class ExposureWorkflow:
    def build_workflow(self, layout, panel_layout, figure_card):
        self.steps = WorkflowSteps()
        layout.insertWidget(0, self.steps)
        self.steps.changed.connect(self.goto_step)
        self.steps.setEnabled(False)
        self.steps.select(2)
        self.pages = Q.QStackedWidget()
        panel_layout.addWidget(self.pages, 1)
        self.pages.addWidget(figure_card)
        self.pages.currentChanged.connect(self.update_page_controls)
        self.observations = Q.QTableWidget(0, 5)
        self.observations.setHorizontalHeaderLabels(['Target', 'Start UTC', 'Grism', 'Duration (s)', 'Product'])
        self.observations.horizontalHeader().setSectionResizeMode(Q.QHeaderView.ResizeMode.Stretch)
        self.observations.setEditTriggers(Q.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.observations.setSelectionBehavior(Q.QAbstractItemView.SelectionBehavior.SelectRows)
        self.observations.setSelectionMode(Q.QAbstractItemView.SelectionMode.SingleSelection)
        self.observations.setAlternatingRowColors(True)
        self.observations.verticalHeader().hide()
        self.observations.setShowGrid(False)
        self.observations.setStyleSheet('QTableWidget { background: white; alternate-background-color: #f4f7fb; border: 0; selection-background-color: #dceaff; selection-color: #16315f; } QHeaderView::section { border: 0; background: #e4ecf7; padding: 8px; }')
        self.observations.cellActivated.connect(self.open_row)
        self.observations.cellClicked.connect(self.open_row)
        self.pages.addWidget(self.observations)
        self.wave_view = CalibrationView('wavelength', '')
        self.flux_view = CalibrationView('flux', '')
        self.final_view = SpectrumView()
        for page in (self.wave_view, self.flux_view, self.final_view):
            self.pages.addWidget(page)
        self.preview_result = None
        self.comparison = None
        self.plot_limits = None

    def update_page_controls(self):
        page = self.pages.currentWidget()
        self.quality.setVisible(page not in (self.observations, self.final_view))
        if page == self.final_view and self.comparison:
            self.details_button.setChecked(True)

    def fill_observations(self):
        from .review_handoff import failures
        results = self.session.manifest['results']
        review = {Path(row['path']).name: row for row in failures(self.session.manifest) if row.get('path')}
        self.observations.setRowCount(self.exposures.count())
        self.steps.setEnabled(True)
        for i in range(self.exposures.count()):
            if i < len(results):
                row = results[i]
                entry = self.backend.exposures[i]
                values = [entry['object'], row.get('date_obs',''), entry['grism'],
                          f"{entry['exptime']:g}", row.get('status') or 'Spectrum']
            else:
                raw = self.exposures.itemData(i)['raw']
                stamp = raw.removeprefix('EFOSC.').removesuffix('.fits')
                row = review.get(raw, {})
                setup = row.get('setup')
                grism = setup.get('grism', '') if isinstance(setup, dict) else ''
                values = [row.get('object') or raw, stamp, grism, row.get('exptime_s', ''),
                          'Counts' if row.get('counts_review') else 'Review']
            for column, value in enumerate(values):
                item = Q.QTableWidgetItem(str(value))
                item.setToolTip(str(value))
                self.observations.setItem(i, column, item)

    def open_row(self, row, column):
        if self.is_running():
            return
        if row == self.exposures.currentIndex():
            if not self.exposure:
                self.change_exposure()
        else:
            self.exposures.setCurrentIndex(row)
        if self.exposure:
            self.goto_step(1)

    def goto_step(self, index):
        self.steps.select(index)
        if index == 0:
            self.pages.setCurrentWidget(self.observations)
            self.observations.selectRow(self.exposures.currentIndex())
            return
        if not self.exposure:
            self.steps.select(0)
            self.pages.setCurrentWidget(self.observations)
            return
        result = self.exposure.result
        if index in (1, 5):
            view = self.wave_view if index == 1 else self.flux_view
            view.object_name = result['object']
            self.pages.setCurrentWidget(view)
            if index == 1:
                try:
                    group = associated_arc(result, self.exposure.frame['setup'])
                    view.load(group, result.get('sky_flexure'))
                except (KeyError, ValueError, OSError) as exc:
                    view.load(None)
                    view.caption.setText(str(exc))
            else:
                view.load(result.get('sensitivity'))
            return
        if index == 6:
            try:
                parent = result['product']
                sky = result.get('sky_flexure')
                revision_sky = None
                if self.comparison:
                    run = json.loads((self.comparison.parent.parent/'run.json').read_text())
                    revision_sky = next((r.get('sky_flexure') for r in run['results']
                                         if Path(r['product']).name == self.comparison.name), None)
                self.final_view.load_product(self.comparison or parent,
                                             sky=revision_sky if self.comparison else sky,
                                             parent_sky=sky, parent_product=parent if self.comparison else None)
                self.pages.setCurrentWidget(self.final_view)
            except (OSError, ValueError, KeyError) as exc:
                self.pages.setCurrentWidget(self.editor_page)
                self.error(exc)
            return
        self.pages.setCurrentWidget(self.editor_page)
        self.details_button.setChecked(index == 7)
        if index in (2, 3, 4):
            self.steps.select(index)
            card = self.control_cards[index-2]
            self.control_scroll.verticalScrollBar().setValue(card.y())
            if index == 4 and self.preview_button.isEnabled():
                self.preview_counts()
                self.control_scroll.verticalScrollBar().setValue(self.control_scroll.verticalScrollBar().maximum())

    def preview_counts(self):
        from .polynomial_background import preview_local_counts
        try:
            result = preview_local_counts(self.exposure, self.checked_recipe())
            if not np.any(result['valid']):
                raise ValueError('No valid rows in boxcar preview. Review the sky bands.')
            self.preview_result = result
            self.redraw()
            self.notice.setText(preview_summary(result) + '\nPypeIt will refit the trace.')
        except (ValueError, KeyError, OSError) as exc:
            self.error(exc)

    def revision_product(self, directory):
        """Match a completed revision to the actual parent and input exposure."""
        if not directory or not self.exposure:
            return None
        folder = Path(directory)
        try:
            manifest = json.loads((folder/'run.json').read_text())
            if (Path(manifest['parent_run']).resolve() != self.exposure.run
                    or manifest['parent_product'] != self.exposures.currentData()
                    or manifest.get('input_sha256', self.exposure.hashes) != self.exposure.hashes):
                return None
            record = next(row for row in manifest['results']
                          if row.get('object_id', 'primary') == 'primary'
                          and row['raw_sha256'] == self.exposure.hashes['raw'])
            product = folder/'products'/Path(record['product']).name
            if product.is_file() and product.resolve().is_relative_to(folder):
                return product
        except (KeyError, OSError, StopIteration, TypeError, ValueError):
            pass
        return None

    def select_comparison(self, *_):
        self.comparison = self.revision_product(self.history.currentData())
        available = self.comparison is not None and not self.is_running()
        self.open_revision.setEnabled(available)
        self.compare_button.setEnabled(available)
        if self.exposure and self.pages.currentWidget() == self.final_view:
            self.goto_step(6)
        if self.history.currentData() and not self.comparison:
            self.error('Revision unavailable for this exposure. Reopen the night to refresh the list.')
