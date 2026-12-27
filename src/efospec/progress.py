"""Live worker output and local diagnostic tees; stdout stays machine readable."""
from contextvars import ContextVar
from contextlib import contextmanager, redirect_stdout, redirect_stderr
from datetime import datetime, timezone
import os
from pathlib import Path
import selectors
import signal
import subprocess
import sys
import time


writer_fd = ContextVar('night_writer_fd', default=None)


def progress(message):
    print(f'[{datetime.now(timezone.utc).isoformat()}] {message}', file=sys.stderr, flush=True)


def workflow_event(kind, **details):
    """Send presentation-only lifecycle events through the existing log stream."""
    if os.environ.get('EFOSPEC_COMPACT_EPOCH') == '1':
        import json
        print('@EFOSPEC '+json.dumps(dict(kind=kind, **details)), file=sys.stderr, flush=True)


class Tee:
    def __init__(self, terminal, log):
        self.terminal, self.log = terminal, log
    def write(self, text):
        self.log.write(text); self.log.flush()
        return self.terminal.write(text)
    def flush(self):
        self.log.flush(); self.terminal.flush()
    def __getattr__(self, name):
        return getattr(self.terminal, name)


@contextmanager
def diagnostic_tee(log, *, terminal=None):
    """Keep Python diagnostics in their original files and forward them upstream."""
    terminal = sys.stderr if terminal is None else terminal
    with redirect_stdout(Tee(terminal, log)), redirect_stderr(Tee(terminal, log)):
        yield


def streaming_run(command, *, stdout, stderr=None, env=None, check=False, heartbeat=30.):
    """Drain native and Python child output promptly, retaining the stage log.

    Internal worker messages go to stderr, preserving top-level JSON stdout.
    Both descriptors are merged by the OS, including unterminated writes.
    """
    environment=dict(os.environ if env is None else env, PYTHONUNBUFFERED='1', EFOSPEC_TRANSCRIPT_ACTIVE='1')
    start=time.monotonic(); last=start
    progress('Starting '+ ' '.join(map(str, command)))
    process=subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             env=environment, start_new_session=True,
                             pass_fds=() if writer_fd.get() is None else (writer_fd.get(),))
    import codecs
    decoder=codecs.getincrementaldecoder('utf-8')(errors='replace')
    def forward(data, final=False):
        text=decoder.decode(data, final=final)
        stdout.write(text); stdout.flush()
        sys.stderr.write(text); sys.stderr.flush()
    try:
        with selectors.DefaultSelector() as selector:
            selector.register(process.stdout, selectors.EVENT_READ)
            while selector.get_map():
                for key,_ in selector.select(timeout=min(heartbeat,1.)):
                    data=os.read(key.fd,65536)
                    if data:forward(data)
                    else:selector.unregister(key.fileobj)
                now=time.monotonic()
                if now-last>=heartbeat:
                    progress(f'Worker still running ({now-start:.0f} s): {command[-1]}');last=now
        forward(b'',final=True)
        code=process.wait()
    except BaseException:
        os.killpg(process.pid, signal.SIGINT)
        try:process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL);process.wait()
        raise
    finally:
        process.stdout.close()
    progress(f'Worker exit {code}; elapsed {time.monotonic()-start:.1f} s')
    result=subprocess.CompletedProcess(command,code)
    if check:result.check_returncode()
    return result


def unique_log(directory, name):
    """Never overwrite a prior stage transcript."""
    import uuid
    path=Path(directory)/name
    if path.exists():
        stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ')
        path=path.with_name(f'{path.stem}-{stamp}-{uuid.uuid4().hex[:6]}{path.suffix}')
    return path.open('x')


class UpdatingLineLog:
    """Keep the last version of a carriage-return line, across pipe chunks."""
    def __init__(self, log):
        self.log = log
        self.pending = b''

    def write(self, data):
        lines = (self.pending + data).split(b'\n')
        for line in lines[:-1]:
            self.log.write(line.rsplit(b'\r', 1)[-1] + b'\n')
        self.pending = lines[-1].rsplit(b'\r', 1)[-1]

    def flush(self):
        if self.pending:
            self.log.write(self.pending + b'\n')
            self.pending = b''


def supervised(command, arguments, *, project_root=None, epoch=False):
    """CLI supervisor: capture both file descriptors, including native children."""
    import re
    import json
    import uuid
    from datetime import date
    args=list(arguments)
    # Match argparse's accepted abbreviations too, keeping JSON stdout clean.
    json_download = any(arg in {'--json', '--jso', '--js', '--j'} for arg in args)
    download = bool(args and args[0] == 'download')
    human_download = download and not json_download
    verbose = any(arg.startswith('--') and '--verbose'.startswith(arg) for arg in args)
    help_requested = any(arg == '-h' or (arg.startswith('--') and '--help'.startswith(arg)) for arg in args)
    compact_epoch = epoch and not verbose and not help_requested
    human_output = human_download or compact_epoch
    project=Path(project_root or '.').resolve()
    explicit_project=next((v.split('=',1)[1] for v in args if v.startswith('--project-root=')),None)
    if '--project-root' in args:explicit_project=args[args.index('--project-root')+1]
    if explicit_project is not None:project=Path(explicit_project).resolve()
    if explicit_project is None and project_root is None:
        # A separate observing project can itself live under runs/development.
        # Resolve the closest enclosing data/ or runs/ directory, so even a
        # smoke test never appends transcripts to an unrelated historical night.
        for arg in args:
            path_arg = Path(arg)
            if path_arg.is_absolute():
                enclosing = next((p for p in path_arg.parents if p.name in ('data','runs')), None)
                if enclosing is not None:
                    project = enclosing.parent
                    break
    night=None
    for arg in args:
        match=re.search(r'(?<!\d)(\d{4}-\d{2}-\d{2})(?!\d)',arg)
        if match:
            try:night=date.fromisoformat(match[1]).isoformat()
            except ValueError:pass
            break
    flat = False
    if night:
        from .night_layout import resolve_night
        flat = resolve_night(project, night).mode != 'legacy'
    directory=project/'runs'/night/'efospec/logs' if night and not flat else project/'runs/development/logs'
    from .night_layout import safe_path
    safe_path(project,directory.relative_to(project))
    directory.mkdir(parents=True,exist_ok=True)
    stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ')
    path=directory/f'{night or "development"}-terminal-{stamp}-{uuid.uuid4().hex[:6]}.log'
    env=dict(os.environ,PYTHONUNBUFFERED='1',EFOSPEC_TRANSCRIPT_ACTIVE='1')
    if flat and epoch:
        receipt = path.with_suffix('.receipt')
        env['EFOSPEC_FLAT_RECEIPT'] = str(receipt)
    if human_download:
        env['EFOSPEC_DOWNLOAD_TTY'] = '1' if os.isatty(1) else '0'
    if compact_epoch:
        env['EFOSPEC_COMPACT_EPOCH'] = '1'
    else:
        env.pop('EFOSPEC_COMPACT_EPOCH', None)
    env['PYTHONPATH']=str(Path(__file__).resolve().parents[1])+os.pathsep+env.get('PYTHONPATH','')
    with path.open('xb',buffering=0) as log:
        updating_log = UpdatingLineLog(log) if human_download else None
        display = None
        if compact_epoch:
            from .epoch_display import EpochDisplay
            display = EpochDisplay(night)
        def message(value):
            value=(f'[{datetime.now(timezone.utc).isoformat()}] {value}\n').encode()
            log.write(value)
            if not human_output:
                os.write(2,value)
        def forward(descriptor, data):
            if updating_log and descriptor == 1:
                updating_log.write(data)
            else:
                log.write(data)
            if display:
                display.feed(descriptor, data)
            else:
                view=memoryview(data)
                while view:
                    n=os.write(descriptor,view);view=view[n:]
        message(f'Transcript {path}; command {json.dumps(command)}')
        start=time.monotonic()
        # Forward Ctrl-C exactly once. A second signal can interrupt the download
        # coordinator while it is joining workers and releasing the night lock.
        process=subprocess.Popen(command,stdout=subprocess.PIPE,stderr=subprocess.PIPE,env=env,
                                 start_new_session=download)
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(process.stdout,selectors.EVENT_READ,1)
                selector.register(process.stderr,selectors.EVENT_READ,2)
                last=start
                while selector.get_map():
                    for key,_ in selector.select(timeout=1):
                        data=os.read(key.fd,65536)
                        if not data:selector.unregister(key.fileobj);continue
                        forward(key.data, data)
                    if not human_output and time.monotonic()-last>=30:
                        message(f'Invocation still running; elapsed {time.monotonic()-start:.0f} s')
                        last=time.monotonic()
                    if display:
                        display.heartbeat()
            code=process.wait()
        except KeyboardInterrupt:
            # Interactive commands may handle SIGINT and shut down successfully.
            # Drain their final output and preserve their exit status.
            process.send_signal(signal.SIGINT)
            try:
                # In-flight network reads may need their configured timeout to unwind.
                remaining=process.communicate(timeout=None if download else 10)
            except subprocess.TimeoutExpired:
                process.kill();remaining=process.communicate()
            for descriptor,data in zip((1,2),remaining):
                if data:
                    forward(descriptor, data)
            code=process.returncode
            message('Interrupt forwarded to worker')
        except BaseException:
            process.send_signal(signal.SIGINT)
            try:process.wait(timeout=10)
            except subprocess.TimeoutExpired:process.kill();process.wait()
            message('Invocation interrupted or capture failed')
            raise
        finally:
            process.stdout.close();process.stderr.close()
            if updating_log:
                updating_log.flush()
            if display:
                display.flush()
        message(f'Exit {code}; elapsed {time.monotonic()-start:.1f} s')
        if human_output:
            footer = (f'Transcript: {path}\nElapsed:    {time.monotonic()-start:.1f} s\n'
                      f'Exit code:  {code}\n').encode()
            log.write(footer)
            if not display:
                os.write(1, footer)
    if flat and epoch and receipt.exists():
        from .night_workflow import finalize_transcript
        try:
            state = finalize_transcript(project,night,receipt,path)
        except (OSError,ValueError) as error:
            progress(f'Publication failed: {error}. Inspect with efospec recover-night {night}')
            return 2
        progress('Nightly log '+state['daily_log'])
    if night and not flat and code == 0:
        pointer=directory.parent/'nightly/current.json'
        if pointer.exists():
            current=json.loads(pointer.read_text())
            revision=(pointer.parent/current['revision']).resolve()
            explicit_revision=next((v.split('=',1)[1] for v in args if v.startswith('--revision=')),None)
            if '--revision' in args:
                explicit_revision=args[args.index('--revision')+1]
            if explicit_revision is not None:
                revision=Path(explicit_revision).resolve()
            revision.relative_to(pointer.parent.resolve())
            if current.get('night')==night and (revision/'logs').is_dir():
                os.link(path,revision/'logs'/path.name)
                nightly_command=('night' in args or Path(command[2]).name in
                    {'reduce_epoch.py','03_report_epoch.py','build_epoch_fieldnotes.py'}) if len(command)>2 else False
                if nightly_command and (revision/'reduction/run.json').is_file():
                    # Package only after the scientific invocation transcript is final.
                    # Report assembly has its own live log, not an incomplete download.
                    assembly=revision/'logs'/(path.stem+'-report-assembly.txt')
                    with assembly.open('x') as stream, diagnostic_tee(stream, terminal=display.as_stream() if display else None):
                        from .epoch_report import build_epoch_page
                        progress('Packaging finalized transcript into nightly report')
                        build_epoch_page(night,project,**({'revision_dir':revision} if explicit_revision is not None else {}))
                        progress('Finalized transcript packaged')
                    if display:
                        display.flush()
    if display:
        display.finish(code)
        os.write(1, footer)
    return code
