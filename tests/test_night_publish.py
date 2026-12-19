from datetime import datetime, timezone
import json
import pytest

from efospec.night_layout import resolve_night, latest_log
from efospec.night_records import collect, resolve_artifact
from efospec import night_publish as pub
from test_night_records import revision


@pytest.fixture
def sample(revision):
    layout = resolve_night(revision.parents[1], '2026-10-29')
    record, files = collect(revision, 'g1')
    record.update(generated_utc=datetime.now(timezone.utc).isoformat())
    return layout, record, files


def test_history_and_lock(sample):
    layout, record, files = sample
    with pub.night_writer(layout):
        with pytest.raises(ValueError):
            with pub.night_writer(layout):
                pass
        old = pub.publish(layout, record, files, b'first')
    layout = resolve_night(layout.date_root.parents[1], record['night'])
    original = json.loads(layout.current.read_text())
    record = dict(record, generation='g2')
    with pytest.raises(ValueError, match='parent'):
        pub.publish(layout, record, files, b'second')
    record['parent'] = 'g1'
    key = next(iter(files))
    record['files'].pop(key)
    files.pop(key)
    new = pub.publish(layout, record, files, b'second')
    assert latest_log(layout) == new and not old.exists()
    from efospec.inventory import sha256
    assert sha256(resolve_artifact(layout.date_root, original, key)) == original['files'][key]
    assert len(list(layout.date_root.glob('NightlyLog_*.html'))) == 1
    assert (layout.date_root/original['snapshot']).read_bytes() == b'first'
    assert (layout.date_root/'history/CHANGELOG.md').read_text().count('](') == 2


@pytest.mark.parametrize('after', [True,False])
def test_interrupt(sample, monkeypatch, after):
    layout, record, files = sample
    old = pub.publish(layout, record, files, b'first')
    layout = resolve_night(layout.date_root.parents[1], record['night'])
    swap = pub.os.replace
    def interrupt(src, dst):
        if dst == layout.current:
            if after:
                swap(src,dst)
            raise OSError('stopped')
        return swap(src,dst)
    with monkeypatch.context() as m:
        m.setattr(pub.os, 'replace', interrupt)
        with pytest.raises(OSError):
            pub.publish(layout, dict(record, generation='g2',parent='g1'), files,b'second')
    with pytest.raises(ValueError):
        latest_log(layout)
    assert pub.recover(layout) == ('completed' if after else 'rolled_back')
    assert pub.recover(layout) == 'clean'
    assert latest_log(layout).read_bytes() == (b'second' if after else b'first')
    assert old.exists() != after


def test_damage_and_space(sample,monkeypatch):
    layout, record, files = sample
    with monkeypatch.context() as m:
        m.setattr(pub.shutil, 'disk_usage', lambda _: type('Disk',(),dict(free=0)))
        with pytest.raises(OSError):
            pub.publish(layout,record,files,b'first')
    pub.publish(layout,record,files,b'first')
    (layout.date_root/'history/g1/inventory.json').write_text('{}')
    with pytest.raises(ValueError):
        pub.publish(layout,dict(record,generation='g2',parent='g1'),files,b'second')
