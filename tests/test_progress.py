import json
import os
from pathlib import Path
import subprocess
import sys

from efospec.progress import streaming_run, supervised, diagnostic_tee


def test_stream_native_and_unterminated_output_and_preserve_exit(tmp_path, capsys):
    p=tmp_path/'stage.log'
    with p.open('w') as log:
        result=streaming_run([sys.executable,'-c',
            "import os;os.write(1,b'out');os.write(2,b'err');raise SystemExit(7)"],stdout=log)
    assert result.returncode==7 and p.read_text()=='outerr'
    captured=capsys.readouterr()
    assert not captured.out and 'outerr' in captured.err


def test_nested_tee_once(tmp_path,capsys):
    with (tmp_path/'nested.log').open('w') as log, diagnostic_tee(log):
        print('one');print('two',file=sys.stderr)
    captured=capsys.readouterr()
    assert captured.out=='' and captured.err=='one\ntwo\n'
    assert (tmp_path/'nested.log').read_text()=='one\ntwo\n'


def test_supervisor_keeps_json_and_native_child_output(tmp_path):
    worker="import os,subprocess,sys; print('{\"ok\":true}'); os.write(2,b'native'); subprocess.run([sys.executable,'-c',\"import os;os.write(2,b'child')\"]); raise SystemExit(3)"
    code=("from efospec.progress import supervised; import sys; "
          f"raise SystemExit(supervised([sys.executable,'-c',{worker!r}],['2026-12-03'],project_root=sys.argv[1]))")
    r=subprocess.run([sys.executable,'-c',code,str(tmp_path)],capture_output=True,text=True)
    assert r.returncode==3,r.stderr
    assert json.loads(r.stdout)=={'ok':True}
    logs=list(tmp_path.glob('runs/development/logs/*.log'))
    assert len(logs)==1
    text=logs[0].read_text()
    assert 'native' in text and 'child' in text and 'Exit 3' in text


def test_streaming_cancellation_stops_worker(tmp_path):
    import signal
    import time
    worker=tmp_path/'worker.py'
    worker.write_text('import os,time,sys\nfrom pathlib import Path\nPath(sys.argv[1]).write_text(str(os.getpid()))\ntime.sleep(60)\n')
    pidfile=tmp_path/'pid'
    parent=tmp_path/'parent.py'
    parent.write_text('from efospec.progress import streaming_run\nimport sys\nwith open(sys.argv[3],"w") as log:\n streaming_run([sys.executable,sys.argv[1],sys.argv[2]],stdout=log)\n')
    process=subprocess.Popen([sys.executable,str(parent),str(worker),str(pidfile),str(tmp_path/'log')],
                             stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    try:
        until=time.monotonic()+10
        while not pidfile.exists() and time.monotonic()<until:time.sleep(.02)
        assert pidfile.exists()
        worker_pid=int(pidfile.read_text())
        process.send_signal(signal.SIGINT)
        process.communicate(timeout=10)
        assert process.returncode!=0
        with __import__('pytest').raises(ProcessLookupError):os.kill(worker_pid,0)
    finally:
        if process.poll() is None:process.kill();process.communicate()


def test_cli_transcript_preserves_json_and_failed_exit(tmp_path):
    from astropy.io import fits
    import numpy as np
    fits.writeto(tmp_path/'input.fits', np.zeros((2, 2)))
    result = subprocess.run([sys.executable, '-m', 'efospec', 'inventory', str(tmp_path)],
                            cwd=tmp_path, env=dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1]/'src')), capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert 'frames' in json.loads(result.stdout)
    logs = list((tmp_path/'runs/development/logs').glob('*.log'))
    assert len(logs) == 1 and result.stdout in logs[0].read_text()
    failed = subprocess.run([sys.executable, '-m', 'efospec', 'invalid-command'],
                            cwd=tmp_path, env=dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1]/'src')), capture_output=True, text=True)
    assert failed.returncode == 2
    logs = list((tmp_path/'runs/development/logs').glob('*.log'))
    assert len(logs) == 2 and any('invalid choice' in p.read_text() and 'Exit 2' in p.read_text() for p in logs)


def test_unique_stage_logs_retain_previous_attempt(tmp_path):
    from efospec.progress import unique_log
    for value in ('first', 'second'):
        with unique_log(tmp_path, 'stage.log') as log:
            log.write(value)
    assert sorted(p.read_text() for p in tmp_path.glob('stage*.log')) == ['first', 'second']


def test_diagnostic_output_does_not_pollute_machine_stdout(tmp_path):
    code = ("import json; from efospec.progress import diagnostic_tee; "
            "exec(\"with open('detail.log','w') as log, diagnostic_tee(log):\\n print('working on exposure')\"); "
            "print(json.dumps({'complete': True}))")
    result=subprocess.run([sys.executable,'-c',code],cwd=tmp_path,env=dict(os.environ,PYTHONPATH=str(Path(__file__).resolve().parents[1]/'src')),capture_output=True,text=True)
    assert result.returncode==0,result.stderr
    assert json.loads(result.stdout)=={'complete':True}
    assert 'working on exposure' in result.stderr
    assert (tmp_path/'detail.log').read_text()=='working on exposure\n'


def test_failed_command_does_not_package_current_report(tmp_path, monkeypatch):
    root=tmp_path/'runs/2026-12-03/efospec'
    revision=root/'nightly/current';(revision/'logs').mkdir(parents=True)
    (revision/'reduction').mkdir();(revision/'reduction/run.json').write_text('{}')
    (root/'nightly/current.json').write_text(json.dumps(dict(night='2026-12-03',revision='current')))
    def forbidden(*args,**kwargs):raise AssertionError('failed command repackaged the report')
    monkeypatch.setattr('efospec.epoch_report.build_epoch_page',forbidden)
    assert supervised([sys.executable,'-c','raise SystemExit(7)'],['night','2026-12-03'],project_root=tmp_path)==7


def test_explicit_revision_never_repackages_current_report(tmp_path, monkeypatch):
    root=tmp_path/'runs/2026-12-03/efospec'
    current=root/'nightly/current';(current/'logs').mkdir(parents=True)
    (current/'reduction').mkdir();(current/'reduction/run.json').write_text('{}')
    previous=root/'nightly/previous';(previous/'logs').mkdir(parents=True)
    (previous/'reduction').mkdir();(previous/'reduction/run.json').write_text('{}')
    (root/'nightly/current.json').write_text(json.dumps(dict(night='2026-12-03',revision='current')))
    calls=[]
    monkeypatch.setattr('efospec.epoch_report.build_epoch_page',lambda *a,**kw:calls.append(kw))
    script=tmp_path/'build_epoch_fieldnotes.py';script.write_text('pass')
    args=['2026-12-03','--revision',str(previous)]
    assert supervised([sys.executable,'-u',str(script),*args],args,project_root=tmp_path)==0
    assert all(c.get('revision_dir')==previous for c in calls)
    assert not list((current/'logs').glob('*terminal*'))


def test_supervisor_honours_equals_project_root(tmp_path):
    wanted=tmp_path/'wanted';fallback=tmp_path/'fallback'
    assert supervised([sys.executable,'-c','pass'],['--project-root='+str(wanted)],project_root=fallback)==0
    assert len(list((wanted/'runs/development/logs').glob('*.log')))==1
    assert not fallback.exists()


def test_supervisor_preserves_graceful_interrupt_exit_and_final_output(tmp_path):
    import signal
    worker=tmp_path/'worker.py'
    worker.write_text("import signal,time,sys\ndef stop(*args):\n print('final shutdown',file=sys.stderr,flush=True)\n raise SystemExit(0)\nsignal.signal(signal.SIGINT,stop)\nprint('ready',flush=True)\nwhile True:time.sleep(.1)\n")
    parent=tmp_path/'supervisor.py'
    parent.write_text("from efospec.progress import supervised\nimport sys\nraise SystemExit(supervised([sys.executable,sys.argv[1]],[],project_root=sys.argv[2]))\n")
    env=dict(os.environ,PYTHONPATH=str(Path(__file__).resolve().parents[1]/'src'))
    process=subprocess.Popen([sys.executable,str(parent),str(worker),str(tmp_path)],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,env=env)
    try:
        assert process.stdout.readline()=='ready\n'
        process.send_signal(signal.SIGINT)
        _,stderr=process.communicate(timeout=12)
        assert process.returncode==0,stderr
        assert 'final shutdown' in stderr
        logs=list(tmp_path.glob('runs/development/logs/*.log'))
        assert len(logs)==1 and 'final shutdown' in logs[0].read_text() and 'Exit 0' in logs[0].read_text()
    finally:
        if process.poll() is None:process.kill();process.communicate()


def test_updating_lines_are_coalesced_across_arbitrary_pipe_chunks():
    import io
    from efospec.progress import UpdatingLineLog
    payload = b'Downloading\n\r[   ] 0/2\r[=  ] 1/2\r[===] 2/2\nResult: complete\n'
    for size in (1, 3, 10, len(payload)):
        output = io.BytesIO()
        log = UpdatingLineLog(output)
        for offset in range(0, len(payload), size):
            log.write(payload[offset:offset+size])
        log.flush()
        assert output.getvalue() == b'Downloading\n[===] 2/2\nResult: complete\n'


def test_download_json_supervisor_does_not_append_human_footer(tmp_path):
    for option in ('--json', '--j'):
        worker = "print('{\"status\":\"incomplete\"}'); raise SystemExit(1)"
        code = ("from efospec.progress import supervised; import sys; "
                f"raise SystemExit(supervised([sys.executable,'-c',{worker!r}],"
                f"['download','2026-12-08',{option!r}], project_root=sys.argv[1]))")
        result = subprocess.run([sys.executable, '-c', code, str(tmp_path)],
                                capture_output=True, text=True)
        assert result.returncode == 1
        assert json.loads(result.stdout) == {'status': 'incomplete'}
        assert 'Transcript' in result.stderr and 'Exit 1' in result.stderr


def test_download_bar_through_supervisor_terminal_and_clean_transcript(tmp_path):
    import errno
    import pty
    import select
    import time
    worker = """
from efospec.download_display import DownloadDisplay
d = DownloadDisplay('2026-12-08', with_calibrations=True)
d.event('planned', diff=dict(new=['a', 'b'], missing=[], blocked=[], reused=[], retained=[], to_download=['a', 'b']))
d.event('transferred', index=1, total=2, entry=dict(status='complete'))
d.event('transferred', index=2, total=2, entry=dict(status='failed', dp_id='b', error='Unavailable'))
raise SystemExit(1)
"""
    code = ("from efospec.progress import supervised; import sys; "
            f"raise SystemExit(supervised([sys.executable,'-c',{worker!r}],"
            "['download','2026-12-08'], project_root=sys.argv[1]))")
    master, slave = pty.openpty()
    process = subprocess.Popen([sys.executable, '-c', code, str(tmp_path)], stdout=slave, stderr=slave)
    os.close(slave)
    output = bytearray()
    try:
        until = time.monotonic() + 10
        while time.monotonic() < until:
            if not select.select([master], [], [], .1)[0]:
                continue
            try:
                chunk = os.read(master, 65536)
            except OSError as exc:
                if exc.errno == errno.EIO:
                    break
                raise
            if not chunk:
                break
            output.extend(chunk)
        assert process.wait(timeout=2) == 1
    finally:
        os.close(master)
        if process.poll() is None:
            process.kill(); process.wait()
    screen = output.decode()
    assert '\r  [' in screen and '0/2' in screen and '1/2' in screen and '2/2' in screen
    assert 'Failed: b — Unavailable' in screen
    assert 'Exit code:  1' in screen and 'Transcript:' in screen
    assert '; command [' not in screen
    log = next(tmp_path.glob('runs/development/logs/*.log')).read_bytes()
    assert b'\r' not in log and b'0/2' not in log
    assert b'2/2' in log and b'Unavailable' in log
    assert b'; command [' in log and b'Exit 1' in log


def test_nested_project_keeps_transcript_out_of_previous_night(tmp_path):
    night = '2026-12-07'
    previous = tmp_path/'runs'/night/'efospec'
    previous.mkdir(parents=True)
    project = tmp_path/'runs/development/example'
    folder = project/'runs'/night
    folder.mkdir(parents=True)
    assert supervised([sys.executable,'-c','pass'], ['gui',str(folder)]) == 0
    assert len(list((project/'runs/development/logs').glob('*.log'))) == 1
    assert not list(previous.iterdir())


def test_download_supervisor_forwards_terminal_interrupt_once(tmp_path):
    import signal
    worker = """
import signal, time
def shutdown(*args):
    print('interrupt received', flush=True)
    time.sleep(.2)
    print('cleanup complete', flush=True)
    raise SystemExit(0)
signal.signal(signal.SIGINT, shutdown)
print('ready', flush=True)
while True:
    time.sleep(.1)
"""
    supervisor = ("import sys; from efospec.progress import supervised; "
                  f"raise SystemExit(supervised([sys.executable,'-c',{worker!r}],"
                  "['download','2026-10-29'], project_root=sys.argv[1]))")
    process = subprocess.Popen([sys.executable, '-c', supervisor, str(tmp_path)],
                               start_new_session=True, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, text=True)
    try:
        assert process.stdout.readline().strip() == 'ready'
        os.killpg(process.pid, signal.SIGINT)
        stdout, stderr = process.communicate(timeout=10)
        assert process.returncode == 0, stderr
        assert stdout.splitlines().count('interrupt received') == 1
        assert 'cleanup complete' in stdout.splitlines()
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()
