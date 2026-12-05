"""Use credited discovery metadata with identity and checksum validation."""
import json
from pathlib import Path
import pytest
from efospec.tns_discovery import discovery_metadata, load_discovery
from efospec.inventory import sha256


def response(name='2026test'):
    return dict(id_code=200, data=dict(objname=name, discoverydate='2026-11-25 00:06:02.880',
        discovery_data_source={'group_name':'GOTO'}, reporting_group={'group_name':'Other reporter'},
        internal_names='ATLAS26test,ZTF26test,GOTO26test'))


def test_discovering_survey_is_not_reporting_group_or_first_alias():
    r=discovery_metadata(response(),'AT2026test')
    assert r['survey']=='GOTO'
    assert r['discovery_date']=='2026-11-25 00:06:02.880'
    r=response();del r['data']['discovery_data_source']
    assert discovery_metadata(r,'SN2026test')['survey']==''
    with pytest.raises(ValueError,match='another object'):
        discovery_metadata(response(),'AT2026wrong')


def test_saved_tns_data_rejects_tampering_and_cross_night(tmp_path):
    folder=tmp_path/'classifications/discovery/revision';folder.mkdir(parents=True)
    record=folder/'2026test.json'
    record.write_text(json.dumps(dict(status='available',fetched_at='2026-12-04',response=response())))
    pointer=tmp_path/'classifications/discovery-current.json'
    pointer.write_text(json.dumps(dict(night='2026-12-03',objects={'2026test':dict(
        path=str(record.relative_to(tmp_path)),sha256=sha256(record))})))
    assert load_discovery(tmp_path,'2026-12-03')['2026test']['survey']=='GOTO'
    with pytest.raises(ValueError,match='another night'):load_discovery(tmp_path,'2026-12-02')
    record.write_text('{}')
    with pytest.raises(ValueError,match='evidence changed'):load_discovery(tmp_path,'2026-12-03')
