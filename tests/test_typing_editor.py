"""Native Qt acceptance controls for typing annotations."""
import pytest
pytest.importorskip("PySide6.QtWidgets")
pytest.importorskip("pytestqt")
from efospec import typing_metadata as tm
from test_typing_metadata import typing_run

def test_native_editor_acceptance_and_revision(typing_run, qtbot):
    from efospec.typing_editor import TypingEditor
    from PySide6.QtCore import Qt, QPoint
    widget=TypingEditor(); qtbot.addWidget(widget);widget.open_run(typing_run);widget.show()
    widget.reviewer.setText('Qt observer')
    for key,value in dict(host_name='Galaxy',host_source='NED reference',host_redshift='0.03',
                          adopted_redshift='0.03',adopted_redshift_source='NED reference').items():
        widget.fields[key].setText(value)
    widget.fields['adopted_redshift_kind'].setCurrentText('host_catalogue')
    qtbot.mouseClick(widget.save_button, Qt.MouseButton.LeftButton)
    assert 'not saved' in widget.notice.text()
    assert not (typing_run/'typing-metadata.json').exists()
    qtbot.mouseClick(widget.accept_host, Qt.MouseButton.LeftButton, pos=QPoint(8, 8))
    qtbot.mouseClick(widget.accept_redshift, Qt.MouseButton.LeftButton, pos=QPoint(8, 8))
    qtbot.mouseClick(widget.save_button, Qt.MouseButton.LeftButton)
    assert 'Saved metadata revision' in widget.notice.text()
    r=tm.load(typing_run)['spectra'][0]
    assert r['host_status']=='accepted' and r['redshift_review']['reviewer']=='Qt observer'
    assert not widget.accept_host.isChecked()


def test_choose_line_evidence_requires_acceptance_and_keeps_host_unresolved(typing_run, qtbot):
    from efospec.typing_editor import TypingEditor
    from PySide6.QtCore import Qt
    doc = tm.skeleton(typing_run)
    doc['spectra'][0]['redshift_evidence'] = [dict(redshift=.02756, kind='narrow_lines',
        source='Saved line measurement', uncertainty=.00004, reference_frame='heliocentric', method='Halpha+[N II]')]
    tm.save(typing_run, doc, 'Observer')
    widget = TypingEditor(); qtbot.addWidget(widget); widget.open_run(typing_run); widget.show()
    widget.reviewer.setText('Reviewer')
    widget.redshift_choices.setCurrentIndex(1)
    qtbot.mouseClick(widget.use_redshift_button, Qt.MouseButton.LeftButton)
    assert widget.fields['adopted_redshift'].text() == '0.02756'
    assert widget.fields['adopted_redshift_uncertainty'].text() == '4e-05'
    assert widget.fields['adopted_redshift_reference_frame'].text() == 'heliocentric'
    assert not widget.accept_redshift.isChecked()
    qtbot.mouseClick(widget.save_button, Qt.MouseButton.LeftButton)
    assert 'not saved' in widget.notice.text()
    assert 'adopted_redshift' not in tm.load(typing_run)['spectra'][0]
    widget.accept_redshift.setChecked(True)
    qtbot.mouseClick(widget.save_button, Qt.MouseButton.LeftButton)
    saved = tm.load(typing_run)['spectra'][0]
    assert saved['adopted_redshift'] == .02756 and saved['host_status'] == 'unreviewed'
    assert saved['redshift_evidence'] == doc['spectra'][0]['redshift_evidence']


def test_reload_keeps_exact_ascii_product_when_order_changes(typing_run, qtbot, monkeypatch):
    from copy import deepcopy
    from efospec.typing_editor import TypingEditor
    doc = tm.skeleton(typing_run)
    record = doc['spectra'][0]
    doc['spectra'].append(dict(record, path='products/second.asci'))
    monkeypatch.setattr(tm, 'load', lambda run: deepcopy(doc))
    widget = TypingEditor()
    qtbot.addWidget(widget)
    widget.open_run(typing_run)
    widget.spectra.setCurrentIndex(1)
    doc['spectra'].reverse()
    widget.reload_button.click()
    assert widget.index == 0
    assert 'second.asci' in widget.spectra.currentText()
