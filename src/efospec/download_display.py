"""Human-readable download output, with one updating line on terminals."""
import os
import sys


class DownloadDisplay:
    def __init__(self, night, *, with_calibrations=False, dry_run=False):
        self.stream = sys.stdout
        self.interactive = (os.environ.get('EFOSPEC_DOWNLOAD_TTY') == '1'
                            or self.stream.isatty())
        self.dry_run = dry_run
        self.active = False
        self.failed = 0
        self._bar_width = 0
        self.line(f'EFOSpec download · {night}\n')
        self.line('Archive:      ESO')
        self.line('Calibrations: '+('Included' if with_calibrations else 'Not requested'))
        if dry_run:
            self.line('Mode:         Dry run (no transfers)')
        self.line('Query:        Connecting to ESO Archive…')

    def line(self, text=''):
        print(text, file=self.stream, flush=True)

    def fields(self, rows):
        width = max(len(label) for label, _ in rows) + 1
        value_width = max(len(str(value)) for _, value in rows)
        for label, value in rows:
            self.line(f'  {label+":":<{width}} {str(value):>{value_width}}')

    def close(self):
        if self.active:
            self.line()
            self.active = False

    def bar(self, index, total, stats=""):
        suffix = f' · {self.failed} failed' if self.failed else ''
        if self.interactive:
            width = 24
            filled = width * index // total
            text = f'  [{"=" * filled}{" " * (width-filled)}] {index * 100 // total:3d}%{suffix}  {index}/{total}{stats}'
            self.stream.write('\r'+text.ljust(self._bar_width))
            self._bar_width = len(text)
            self.stream.flush()
            self.active = True
            if index == total:
                self.close()
        elif index == 0 or index % 10 == 0 or index == total:
            self.line(f'  Files processed: {index}/{total}{suffix}{stats}')

    def event(self, kind, **data):
        if kind == 'queried':
            self.line(f'Exposures:    {data["count"]}')
        elif kind == 'checking':
            self.line('\nLocal check')
            self.line(f'  Checking identities and checksums: {data["count"]} files')
        elif kind == 'blocked':
            self.line(f'  Blocked: {data["identifier"]} — {data["error"]}')
        elif kind == 'planned':
            diff = data['diff']
            self.fields([(label, len(diff[key])) for label, key in (
                ('Verified', 'reused'), ('New files', 'new'), ('Missing', 'missing'),
                ('Blocked', 'blocked'), ('Retained outside selection', 'retained'),
                ('To download', 'to_download'))])
            total = len(diff['to_download'])
            if not self.dry_run:
                self.line('\nDownloading')
                if total:
                    if 'workers' in data:
                        self.line(f"  Concurrent transfers: up to {data['workers']}")
                    self.bar(0, total)
                else:
                    self.line('  No files to download.')
        elif kind == 'transferred':
            entry = data['entry']
            if entry['status'] == 'failed':
                self.close()
                self.failed += 1
                self.line(f'  Failed: {entry["dp_id"]} — {entry["error"]}')
            elapsed = data.get('elapsed')
            stats = ''
            if elapsed:
                mb = data['transferred_bytes'] / 1e6
                eta = elapsed * (data['total'] - data['index']) / data['index']
                stats = f' · {mb:.1f} MB · {mb/elapsed:.2f} MB/s · ETA ~{eta:.0f}s'
            self.bar(data['index'], data['total'], stats)

    def summary(self, result):
        self.close()
        failed, warnings = result['failed'], result['association_errors']
        if result['status'] == 'empty':
            status = 'No exposures selected'
        elif self.dry_run:
            status = 'Dry run; no files downloaded'
            if failed or warnings:
                status += '; checks incomplete'
        elif failed:
            status = 'Files incomplete'
            if warnings:
                status += '; calibration checks incomplete'
        elif warnings:
            status = 'Files complete; calibration checks incomplete'
        else:
            status = 'Files complete'
        self.line('\nResult: '+status)
        # Retained files are verified too, but are outside this query's selection.
        total = result['selected'] + result['retained']
        self.fields([
            ('Files available', f'{result["complete"]} / {total}'),
            ('Downloaded', result['downloaded']), ('Reused', result['reused']),
            ('Failed transfers', failed - result['blocked']),
            ('Blocked files', result['blocked']), ('Association warnings', warnings)])
        if warnings:
            self.line('\nESO calibration warnings are recorded in the manifest.')
            self.line('Rerun to refresh the association checks.')
        self.line(f'\nData:       {result["output_dir"]}')
        self.line(f'Manifest:   {result["manifest"]}')
