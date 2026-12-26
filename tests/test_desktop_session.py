import json
from pathlib import Path

import pytest

from efospec.desktop_session import resolve_session


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value))


def test_dated_folder_resolves_current_reduction_and_matching_packets(tmp_path):
    night = tmp_path/'2026-10-28'
    revision = night/'nightly'/'processing-1'
    run = revision/'reduction'
    save(night/'nightly/current.json', {'night': night.name, 'revision': revision.name})
    save(revision/'night.json', {'night': night.name})
    save(run/'run.json', {'input_dir': '/data/2026-10-28', 'results': [], 'errors': []})
    packet = revision/'QC'/'exposure'/'review.json'
    save(packet, {'parent_run': str(run), 'raw_name': 'science.fits'})
    save(packet.parent/'recipes/review.json', {'parent_run': str(run)})
    save(revision/'QC'/'different-run'/'review.json', {'parent_run': str(tmp_path/'old'),'raw_name':'other.fits'})
    save(revision/'QC'/'incomplete'/'review.json', {'raw_name':'unfinished.fits'})
    for entry in (night, night/'nightly', revision, run, run/'run.json', packet):
        session = resolve_session(entry)
        assert session.selected == entry
        assert session.run == run
        assert session.night == night.name
        assert session.reviews == (packet,)
        assert len(session.warnings)==(0 if entry==packet else 1)


def test_current_pointer_cannot_escape_or_mislabel_the_night(tmp_path):
    save(tmp_path/'current.json', {'night': '2026-10-28', 'revision': '../outside'})
    with pytest.raises(ValueError, match='inside'):
        resolve_session(tmp_path)
    save(tmp_path/'current.json', {'night': '2026-10-28', 'revision': 'processing-1'})
    save(tmp_path/'processing-1/night.json', {'night': '2026-10-29'})
    with pytest.raises(ValueError, match='different observing night'):
        resolve_session(tmp_path)


def test_missing_or_non_reduction_record_is_rejected(tmp_path):
    with pytest.raises(FileNotFoundError):
        resolve_session(tmp_path)
    save(tmp_path/'run.json', {'calibrations': []})
    with pytest.raises(ValueError, match='reduction run'):
        resolve_session(tmp_path)


def test_date_container_prefers_new_efospec_namespace(tmp_path):
    night=tmp_path/'runs/2026-10-28'
    for folder in (night,night/'efosc',night/'efospec'):
        revision=folder/'nightly/revision'
        save(folder/'nightly/current.json',{'night':'2026-10-28','revision':'revision'})
        save(revision/'night.json',{'night':'2026-10-28'})
        save(revision/'reduction/run.json',{'input_dir':'/data/2026-10-28','results':[],'errors':[]})
    assert resolve_session(night).run==night/'efospec/nightly/revision/reduction'
    assert resolve_session(night/'efospec').run==resolve_session(night).run
    # Explicitly opening a historical run continues to work without migration.
    assert resolve_session(night/'nightly/revision/reduction').run==night/'nightly/revision/reduction'


def test_renamed_run_keeps_saved_review_associations(tmp_path):
    night = tmp_path/'runs/2026-10-28'
    old = night/'efosc'
    revision = old/'nightly/revision'
    run = revision/'reduction'
    save(old/'nightly/current.json', {'night': night.name, 'revision': 'revision'})
    save(revision/'night.json', {'night': night.name})
    save(run/'run.json', {'input_dir': '/data/2026-10-28', 'results': [], 'errors': []})
    packet = revision/'QC/science/review.json'
    save(packet, {'parent_run': str(run), 'raw_name': 'science.fits'})
    assert resolve_session(night).run == run
    old.rename(night/'efospec')
    old.symlink_to('efospec', target_is_directory=True)
    for selected in (night, old, night/'efospec', run, packet):
        session = resolve_session(selected)
        assert session.run == night/'efospec/nightly/revision/reduction'
        assert session.reviews == (packet.resolve(),)
        assert session.warnings == ()


def test_historical_report_uses_original_reductions_and_rechecks_products(tmp_path):
    from efospec.inventory import sha256
    from efospec.retained_reductions import save_report_products
    from types import SimpleNamespace
    root=tmp_path/'2026-12-07'/'efospec'
    revision=root/'nightly'/'current'
    save(root/'nightly/current.json',dict(night=root.parent.name,revision=revision.name))
    save(revision/'night.json',dict(night=root.parent.name))
    frames=[]
    groups=[]
    for name in ('current','earlier'):
        run=root/'nightly'/name/'reduction'
        raw=tmp_path/(name+'.fits')
        raw.write_bytes(name.encode())
        frames.append(dict(path=str(raw),sha256=sha256(raw)))
        product=run/'products'/(name+'_f.fits')
        product.parent.mkdir(parents=True)
        for path in (product,product.with_suffix('.asci')):path.write_bytes(b'flux')
        manifest=dict(input_dir=str(root.parent),errors=[],results=[
            dict(raw=str(raw),raw_sha256=sha256(raw),product=str(product))])
        save(run/'run.json',manifest)
        groups.append((run,manifest))
    save(revision/'observing-log.json',dict(frames=frames))
    save_report_products(SimpleNamespace(root=root),revision,groups)
    session=resolve_session(root)
    assert len(session.manifest['results'])==2
    assert session.source_run(raw)==run
    assert len(resolve_session(revision).manifest['results'])==1
    product.write_bytes(b'changed')
    with pytest.raises(ValueError,match='unverified'):
        session.check_generation()


@pytest.mark.parametrize('reverse',[False,True])
def test_backup_flux_and_parent_review_keep_separate_origins_and_metadata(tmp_path,reverse):
    from argparse import Namespace
    from types import SimpleNamespace
    from efospec.inventory import sha256
    from efospec.retained_reductions import save_report_products
    from efospec.typing_metadata import command, save as save_metadata, skeleton
    root=tmp_path/'2026-12-03'/'efospec'
    revision=root/'nightly'/'current'
    parent=revision/'reduction'
    backup=revision/'QC'/'backup'
    save(root/'nightly/current.json',dict(night=root.parent.name,revision=revision.name))
    save(revision/'night.json',dict(night=root.parent.name))
    raw=tmp_path/'SN.fits'
    raw.write_bytes(b'raw')
    frame=dict(path=str(raw),sha256=sha256(raw))
    save(revision/'observing-log.json',dict(frames=[frame]))
    groups=[]
    for run in (parent,backup):
        product=run/'products'/('SN_f.fits' if run==backup else 'SN_counts.fits')
        product.parent.mkdir(parents=True)
        for file in (product,product.with_suffix('.asci')):
            file.write_bytes(run.name.encode())
        row=dict(raw=str(raw),raw_sha256=frame['sha256'],product=str(product),role='science',object='SN')
        manifest=dict(night=root.parent.name,input_dir=str(root.parent),errors=[],results=[])
        if run==parent:
            manifest.update(review_counts=[row],errors=[dict(path=str(raw),object='SN')])
        else:
            manifest['results'].append(row)
        save(run/'run.json',manifest)
        groups.append((run,manifest))
    save_report_products(SimpleNamespace(root=root),revision,groups[::-1] if reverse else groups)
    session=resolve_session(root)
    assert session.source_run(raw)==backup and session.review_run(raw)==parent
    assert len(session.manifest['review_counts'])==len(session.manifest['errors'])==1
    doc=skeleton(backup)
    doc['spectra'][0]['host_name']='Galaxy'
    save_metadata(backup,doc,'Observer')
    view=command(Namespace(path=root,action='show'))
    assert len(view['spectra'])==1
    assert view['spectra'][0]['host_name']=='Galaxy'
    assert view['spectra'][0]['reduction_manifest_path']==str(backup/'run.json')
    from efospec.__main__ import main
    assert main(['typing-metadata','edit',str(root),'--reviewer','Observer',
                 '--spectrum','SN_f.asci','--set','host_name=Reviewed galaxy'])==0
    assert command(Namespace(path=root,action='show'))['spectra'][0]['host_name']=='Reviewed galaxy'
    assert not (parent/'typing-metadata.json').exists()
