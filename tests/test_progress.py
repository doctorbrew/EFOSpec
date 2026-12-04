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
    assert captured.out=='one\n' and captured.err=='two\n'
    assert (tmp_path/'nested.log').read_text()=='one\ntwo\n'


def test_supervisor_keeps_json_and_native_child_output(tmp_path):
    worker="import os,subprocess,sys; print('{\"ok\":true}'); os.write(2,b'native'); subprocess.run([sys.executable,'-c',\"import os;os.write(2,b'child')\"]); raise SystemExit(3)"
    code=("from efospec.progress import supervised; import sys; "
          f"raise SystemExit(supervised([sys.executable,'-c',{worker!r}],['2026-12-03'],project_root=sys.argv[1]))")
    r=subprocess.run([sys.executable,'-c',code,str(tmp_path)],capture_output=True,text=True)
    assert r.returncode==3,r.stderr
    assert json.loads(r.stdout)=={'ok':True}
    logs=list(tmp_path.glob('runs/2026-12-03/efospec/logs/*.log'))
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
