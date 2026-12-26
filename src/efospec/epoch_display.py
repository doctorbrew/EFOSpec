"""Compact terminal view of an epoch; the supervisor retains every raw byte."""
import codecs
from collections import deque
import json
from pathlib import Path
import re
import sys
import time


class EpochDisplay:
    titles = {'log': 'Observing log', 'reduce': 'Reduction', 'report': 'QC and nightly report'}

    def __init__(self, night, stream=None):
        self.stream = stream or sys.stdout
        self.decoders = {fd: codecs.getincrementaldecoder('utf-8')(errors='replace') for fd in (1, 2)}
        self.buffers = {1: '', 2: ''}
        self.tail = deque(maxlen=8)
        self.warnings = set()
        self.warning_context = None
        self.repeated_warnings = 0
        self.steps = []
        self.stage = None
        self.status = None
        self.report = None
        self.last = time.monotonic()
        self.stage_started = self.last
        self.line(f'EFOSpec nightly reduction · {night or "date not supplied"}\n')

    def line(self, text=''):
        print(text, file=self.stream, flush=True)
        self.last = time.monotonic()

    def warning(self, message):
        key = (self.warning_context, message)
        if key in self.warnings:
            self.repeated_warnings += 1
            return
        self.warnings.add(key)
        self.line('  Warning: '+message)

    def feed(self, descriptor, data):
        self.buffers[descriptor] += self.decoders[descriptor].decode(data)
        lines = self.buffers[descriptor].split('\n')
        self.buffers[descriptor] = lines.pop()
        for line in lines:
            self.consume(line)

    def flush(self):
        for descriptor in self.buffers:
            final = self.buffers[descriptor] + self.decoders[descriptor].decode(b'', final=True)
            if final:
                self.consume(final)
            self.buffers[descriptor] = ''
            self.decoders[descriptor].reset()

    def as_stream(self):
        display = self

        class Stream:
            def write(self, text):
                display.feed(2, text.encode('utf-8'))
                return len(text)

            def flush(self):
                display.stream.flush()

        return Stream()

    def consume(self, line):
        line = re.sub(r'\x1b\[[0-9;]*m', '', line).strip()
        if not line:
            return
        if line.startswith('@EFOSPEC '):
            try:
                event = json.loads(line[len('@EFOSPEC '):])
                self.event(event)
                return
            except (ValueError, KeyError, TypeError):
                # Malformed presentation data must not prevent log capture.
                pass
        self.tail.append(line)
        # Native library diagnostics remain in the transcript. Surface warnings
        # and terminal exception messages without printing INFO/source locations.
        diagnostic = re.match(r'\[(WARNING|WARN|ERROR|CRITICAL|FATAL)\]\s*(?:-\s*)?(.*)', line)
        if diagnostic:
            message = re.sub(r'^\S+\.py:\S+:\d+\s*-\s*', '', diagnostic[2])
            if diagnostic[1] in {'WARNING', 'WARN'}:
                self.warning(message)
            else:
                self.line('  Error: '+message)
            return
        if re.match(r'(?:[\w.]*(?:Error|Exception|Warning):|.+:\d+: [\w.]*Warning:)', line):
            if 'Warning:' in line:
                self.warning(line)
            else:
                self.line('  Error: '+line)
            return
        # The script's preflight errors are date-prefixed, without a timestamp.
        if re.match(r'^\[\d{4}-\d{2}-\d{2}\] ', line):
            self.line('  Error: '+line.split('] ', 1)[1])
            return
        message = re.sub(r'^\[\d{4}-\d{2}-\d{2}T[^]]+\] ', '', line)
        if message.startswith('Calibration: '):
            action = message[len('Calibration: '):].split(';', 1)[0]
            if action.startswith('verify and reuse '):
                action = 'verify and reuse saved calibration'
            self.line('  Calibration: '+action)
        elif message.startswith(('Automatic background retry:', 'Reducing ',
                                 'Packaging finalized transcript', 'Finalized transcript packaged')):
            self.line('  '+message)
        elif re.match(r'^\[\d{4}-\d{2}-\d{2}\] Retaining ', message):
            self.line('  '+message.split('] ', 1)[1])

    def event(self, event):
        kind = event['kind']
        if kind == 'start':
            self.steps = event['steps']
            self.line('Targets:      '+(', '.join(event['targets']) if event['targets'] else 'All selected sources'))
            self.line('Calibration:  '+str(event['calibration']))
            self.line('Python:       '+event['python'])
            self.line('Revision:     '+event['output'])
        elif kind == 'stage_start':
            self.stage = event['stage']
            self.warning_context = self.stage
            self.stage_started = time.monotonic()
            index = self.steps.index(self.stage) + 1
            self.line(f'\n{index}/{len(self.steps)}  {self.titles[self.stage]}')
        elif kind == 'plan':
            self.line(f'  To process: {event["process"]} exposures')
            self.line(f'  Retained:   {event["retained"]} verified calculations')
        elif kind == 'exposure_start':
            self.warning_context = event['raw']
            self.line(f'\n  Exposure {event["index"]}/{event["total"]}: {event["object"]}')
            self.line('  File: '+Path(event['raw']).name)
        elif kind == 'exposure_end':
            self.line('  Status: '+event['status'].replace('_', ' '))
            for pending in event.get('pending', []):
                self.warning(pending)
        elif kind == 'exposure_step':
            detail = ' · '+event['detail'] if event.get('detail') else ''
            self.line(f'    {event["step"]}: done{detail}')
        elif kind == 'stage_end':
            result = event['result']
            self.line(f'  {self.titles[event["stage"]]}: {result["status"]} · {event["elapsed"]:.1f} s')
            for key, label in [('selected_exposures', 'Selected exposures'), ('spectra', 'Spectra written'),
                               ('review_counts', 'Counts needing review'), ('failed', 'Failed exposures'),
                               ('unsupported', 'Unsupported exposures')]:
                if key in result:
                    self.line(f'  {label}: {result[key]}')
            for reason in result.get('host_review',{}).get('errors',[]):
                self.line('  '+reason)
            if result.get('error'):
                self.line('  Error: '+result['error'])
        elif kind == 'warning':
            self.warning(event['message'])
        elif kind == 'note':
            self.line('  '+event['message'])
        elif kind == 'finish':
            self.status, self.report = event['status'], event['report']

    def heartbeat(self):
        if time.monotonic() - self.last >= 30:
            label = self.titles.get(self.stage, 'Preparing workflow')
            self.line(f'  {label}: still running · {time.monotonic()-self.stage_started:.0f} s')

    def finish(self, code):
        if self.status is None:
            self.line('\nRecent diagnostics:')
            for line in self.tail:
                self.line('  '+line)
        if code == 0:
            status = {'complete': 'Complete', 'prepared': 'Prepared (requested stage complete)'}.get(self.status)
        elif code == 1 and self.status:
            status = 'Partial — some steps need attention'
        else:
            status = 'Failed or interrupted'
        self.line('\nResult: '+(status or 'Process exited without a workflow result'))
        if self.repeated_warnings:
            self.line(f'Warnings: {self.repeated_warnings} repeated messages saved in the transcript')
        if self.report:
            self.line('Report:     '+self.report)
