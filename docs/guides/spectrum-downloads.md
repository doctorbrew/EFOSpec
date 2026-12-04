# Download spectra from a nightly log

Delivered: open **Download spectra** in a newly generated nightly HTML, select
one or several targets, then click **Download selected ZIP**. It works offline
and does not send files, run extraction, or change source names or scientific status.

- One target: original FITS, ASCII and spectrum JPGs at the ZIP root.
- `_extraction/`: available trace/profile JPGs and checksum-verified native 2D FITS.
- `_hostemission/`: available acquisition, cross-match and redshift-evidence JPGs.
- Several targets: one folder per target containing that same layout.
- Only FITS, ASCII and JPG files; no PDF, PNG, JSON, manifest or text-note files.
- ZIP names use the target (or `EFOSpec-spectra`), observing date and creation time.

The export uses downloads displayed in the current report, including retained
reductions. Missing products are not replaced with older successes. A 2D FITS
is attached only when its saved reduction matches the displayed spectrum and
its recorded checksum passes. Missing attachments and scientific warnings remain
visible in the log; review them before sharing. Packaging does not validate a
spectrum or establish a host association. Native 2D FITS are processing products,
not an assertion of flux-calibrated 2D data.

Existing logs gain the tab on a report-only rebuild, for example:

```sh
python -m efospec.epoch_report 2026-12-03
```

This updates `runs/2026-12-03/efospec/index.html` and retains an immutable
UTC-timestamped HTML copy. No scientific plots or spectra are regenerated.
