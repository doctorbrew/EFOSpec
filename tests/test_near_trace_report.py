"""A diagnostic cannot follow a changed spectrum or silently promote a redshift."""
import copy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from efospec.inventory import sha256
from efospec.near_trace_report import load_review, near_trace_card


def fixture(tmp_path):
    folder = tmp_path/'QC/review'; folder.mkdir(parents=True)
    source = dict(object='SN2026example', spectral={'status':'no_reliable_line_system', 'z':None})
    for key in ('raw', 'product', 'images', 'diagnostic_arrays'):
        path = tmp_path/key; path.write_text(key)
        source.update({key:str(path), key+'_sha256':sha256(path)})
    parent = tmp_path/'parent.json'; parent.write_text(json.dumps(source))
    source['record_path'] = str(parent)
    artifacts = {}
    for name in ('figure.jpg', 'figure.pdf', 'spectrum.npz', 'background.npz'):
        path = folder/name; path.write_text(name); artifacts[name] = str(path)
    review = dict(source, night='2026-12-05', parent_record=str(parent), parent_record_sha256=sha256(parent),
        figures={artifacts[n]:sha256(Path(artifacts[n])) for n in ('figure.jpg','figure.pdf')},
        spectrum=artifacts['spectrum.npz'], spectrum_sha256=sha256(Path(artifacts['spectrum.npz'])),
        background_file=artifacts['background.npz'], background_sha256=sha256(Path(artifacts['background.npz'])),
        interpretation='Host and transient emission are not separated.',groups=[],
        z_heliocentric=.1,z_heliocentric_error=.001,z_topocentric=.1001,z_trial_range=[.099,.101])
    record = folder/'measurements.json';record.write_text(json.dumps(review))
    (tmp_path/'QC/near-trace-lines-current.json').write_text(json.dumps(dict(night='2026-12-05',records={
        source['raw']:dict(path=str(record.relative_to(tmp_path)),sha256=sha256(record))})))
    page = SimpleNamespace(root=tmp_path,night='2026-12-05',
        figure=lambda *a,**kw:'<figure/>',download=lambda path,label:label)
    return page,source,record


def test_supplement_does_not_promote_automatic_result(tmp_path):
    page,source,_ = fixture(tmp_path);before=copy.deepcopy(source)
    html=near_trace_card(page,source)
    assert 'automatic acceptance and adopted host redshift are unchanged' in html
    assert 'Host and transient emission are not separated' in html
    assert '0.10000' in html and '<figure/>' in html
    assert source == before


@pytest.mark.parametrize('which',['raw','product','images','diagnostic_arrays','record_path'])
def test_changed_input_withholds_review(tmp_path,which):
    page,source,_=fixture(tmp_path)
    Path(source[which]).write_text('changed')
    with pytest.raises(ValueError):load_review(page,source)
    assert 'review unavailable' in near_trace_card(page,source)
    assert '<figure/>' not in near_trace_card(page,source)


def test_changed_figure_withholds_review(tmp_path):
    page,source,record=fixture(tmp_path)
    figure=next(iter(json.loads(record.read_text())['figures']))
    Path(figure).write_text('changed')
    assert 'artifact changed' in near_trace_card(page,source)
    assert '<figure/>' not in near_trace_card(page,source)


def test_other_exposure_has_no_review(tmp_path):
    page,source,_=fixture(tmp_path)
    source['raw']='another-exposure'
    assert near_trace_card(page,source)==''


def test_masked_line_core_is_not_presented_as_a_measured_centroid(tmp_path):
    page,source,record=fixture(tmp_path)
    review=json.loads(record.read_text())
    review['primary_groups']=[]
    review['groups']=[dict(group='Hbeta',observed_vacuum_angstrom=[5107.8],
        observed_centroid_stat_error_angstrom=[.5],component_snr=[10.],
        component_core_coverage=[.5],width_at_bound=False,centroid_at_bound=False,
        observed_fwhm_angstrom=15.)]
    record.write_text(json.dumps(review))
    pointer=page.root/'QC/near-trace-lines-current.json'
    index=json.loads(pointer.read_text());index['records'][source['raw']]['sha256']=sha256(record)
    pointer.write_text(json.dumps(index))
    html=near_trace_card(page,source)
    assert 'masked line core' in html and '5107.8' not in html
