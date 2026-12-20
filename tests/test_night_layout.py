import pytest
from efospec.night_layout import resolve_night, latest_log

NIGHT = "2026-10-29"


def test_new_is_read_only(tmp_path):
    layout = resolve_night(tmp_path, NIGHT)
    assert layout.mode == 'new' and not layout.date_root.exists()
    with pytest.raises(ValueError):
        resolve_night(tmp_path, '../2026-10-29')
    root = layout.date_root
    (root/'pyraf').mkdir(parents=True)
    assert resolve_night(tmp_path, NIGHT).mode == 'new'
    (root/'QC').symlink_to(tmp_path/'missing')
    with pytest.raises(ValueError):
        resolve_night(tmp_path, NIGHT)


def test_layout_preserves_legacy(tmp_path):
    root = tmp_path/'runs'/NIGHT
    (root/'efospec/nightly').mkdir(parents=True)
    (root/'QC').symlink_to('efospec/QC')
    layout = resolve_night(tmp_path, NIGHT)
    assert layout.mode == 'legacy'
    assert latest_log(layout) == root/'efospec/index.html'
    (root/'extraction').mkdir()
    with pytest.raises(ValueError):
        resolve_night(tmp_path, NIGHT)


def test_escape(tmp_path):
    root = tmp_path/'runs'/NIGHT
    meta = root/'QC/metadata'
    meta.mkdir(parents=True)
    (meta/'current.json').write_text('{"night":"2026-10-29","report":"../log.html"}')
    with pytest.raises(ValueError):
        latest_log(resolve_night(tmp_path, NIGHT))


@pytest.mark.parametrize('name',['efospec/nightly','efospec/logs','development/logs'])
def test_nested_shortcuts(tmp_path,name):
    from efospec.progress import supervised
    import sys
    outside=tmp_path/'outside'
    outside.mkdir()
    root=tmp_path/'runs'
    path=(root if name.startswith('development') else root/NIGHT)/name
    path.parent.mkdir(parents=True)
    path.symlink_to(outside,target_is_directory=True)
    with pytest.raises(ValueError,match='shortcut'):
        supervised([sys.executable,'-c','pass'],[NIGHT],project_root=tmp_path)
    assert not list(outside.iterdir())
