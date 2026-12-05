"""Off-night backup cannot silently relax setup identity or same-night policy."""
from copy import deepcopy
import pytest
from efospec.backup_flux import check_transfer, verify_files
from efospec.inventory import sha256


def frames():
    science=dict(role='science',night='20261203',setup=dict(grism='Gr18',filter='Free',slit='slit1.0',binx=2,biny=2,readout='fastL'))
    standard=deepcopy(science);standard.update(role='standard_candidate',night='20261125')
    return science,standard


def test_exact_setup_offnight_is_explicit_backup_only():
    from efospec.daily_reduction import matches
    science,standard=frames()
    check_transfer(science,standard)
    assert not matches(science,standard)


@pytest.mark.parametrize('key,value',[('grism','Gr13'),('filter','GG495'),('slit','slit1.5'),('binx',1),('biny',1),('readout','slow')])
def test_backup_rejects_mismatched_response_setup(key,value):
    science,standard=frames();standard['setup'][key]=value
    with pytest.raises(ValueError,match='identical'):check_transfer(science,standard)


def test_same_night_uses_normal_route():
    science,standard=frames();standard['night']=science['night']
    with pytest.raises(ValueError,match='ordinary'):check_transfer(science,standard)


def test_changed_saved_input_is_rejected(tmp_path):
    path=tmp_path/'response.fits';path.write_bytes(b'original')
    manifest={str(path):sha256(path)};verify_files(manifest)
    path.write_bytes(b'replaced')
    with pytest.raises(ValueError,match='changed'):verify_files(manifest)


from test_epoch_report import epoch_page


def test_backup_comment_is_visible_without_claiming_wavelength_failure(epoch_page):
    import json
    import re
    from efospec.epoch_report import EpochPage
    _,root,_=epoch_page
    folder=root/'nightly/revision-1/reduction'
    run=json.loads((folder/'run.json').read_text())
    label='Provisional flux calibration - off-night standard L745a (2026-11-25)'
    run['results'][0].update(status='PROVISIONAL',flux_warning=label,
                             wavelength_validated=True,target={'association':'operator_selected'})
    html=EpochPage(root).spectra(folder,run)
    visible=re.sub(r'<details.*?</details>', '', html, flags=re.S)
    assert label in visible
    assert 'wavelength unvalidated' not in html
    run.update(method='backup_offnight_flux')
    run['results'][0]['flux_policy']='provisional_offnight_standard'
    page=EpochPage(root)
    cards=''.join(card for _,card in page.spectra(folder,run,id_prefix='backup-0-spectrum',entries=True))
    observing=page.observations(folder.parent,dict(results=[],errors=[],skipped=[]),manuals=[(folder,run)])
    assert 'id="backup-0-spectrum-0"' in cards
    assert 'href="#backup-0-spectrum-0"' in observing
    assert 'Provisional flux; off-night standard' in observing
    assert 'Manual flux recovery' not in observing


def test_standard_failed_shift_is_never_transferred():
    from efospec.backup_flux import standard_warning
    sky=dict(status='unvalidated',shift_angstrom=0.,applied_shift_angstrom=None,
             policy='raw_arc_only; standard sky check attempted and failed')
    assert 'unvalidated' in standard_warning(sky)
    for key in ('shift_angstrom','applied_shift_angstrom'):
        changed={**sky,key:2.}
        with pytest.raises(ValueError,match='unshifted'):standard_warning(changed)
