# Share spectra with collaborators

## From a nightly log

Delivered: open **Download spectra** in a newly generated nightly HTML, select
one or several targets, then click **Download selected ZIP**. It works offline
and does not send files, run extraction, or change source names or scientific status.

- One target: original FITS, ASCII and spectrum JPGs at the ZIP root.
- Coverage-review spectra also retain their `.quality.asci` sidecars at the root.
- `_extraction/`: available trace/profile JPGs and checksum-verified native 2D FITS.
- **Include host-emission and redshift plots** is checked by default. Uncheck it
  for spectra and extraction diagnostics only; target selection is independent.
- `_hostemission/`: available 2D host-line diagnostics, line-profile/redshift fits,
  spatial checks, acquisition and cross-match JPGs.
  The sharing copy of `FitQC_TARGET_catalogues.jpg` is named
  `FitQC_TARGET_acquisition.jpg`; the original file and figure content are unchanged.
- Several targets: one folder per target containing that same layout.
- Only FITS, ASCII and JPG files; no PDF, PNG, JSON, manifest or text-note files.
- ZIP names use the target (or `EFOSpec-spectra`), observing date and creation time.

The export uses downloads displayed in the current report, including retained
reductions. Missing products are not replaced with older successes. A 2D FITS
is attached only when its saved reduction matches the displayed spectrum and
its recorded checksum passes. Missing attachments and scientific warnings remain
visible in the log; review them before sharing. When current host diagnostics are
unavailable, the latest saved host evidence for the same raw exposure may be
included after its parent, raw data, products and figure checksums pass. Diagnostics
from an earlier reduction carry `previous-reduction_` in their filenames and a
warning beside the download options. These are not refitted to the downloaded
spectrum; no reliable line system remains a non-detection, not a measured redshift.
Changed or incomplete evidence is withheld, without falling back to an older fit.
Packaging does not validate a
spectrum or establish a host association. Native 2D FITS are processing products,
not an assertion of flux-calibrated 2D data.

Existing logs gain the tab on a report-only rebuild, for example:

```sh
python -m efospec.epoch_report 2026-12-03
```

This updates `runs/2026-12-03/efospec/index.html` and retains an immutable
UTC-timestamped HTML copy. No scientific plots or spectra are regenerated.
Previously downloaded or archived HTML retains its original export code until rebuilt.

## From a prepared single-target folder

Delivered: `efospec share-spectrum` packages a deliberately prepared folder using
the same layout. This is useful for a provisional coverage review that has not
been promoted into the nightly report. It packages saved files only; it does not
choose a sensitivity standard, reduce spectra, generate plots or rerun host analysis.

Prepare one target with one chosen calibration per exposure. Copy its unchanged
`*_f.fits`, matching `*_f.asci`, any `*_f.quality.asci`, and `FitSpectrum_*.jpg`
into the folder root. Put the matching trace/profile/spectrum-trace JPGs and
`spec2d_*.fits` in `_extraction/`, and selected `FitQC_*.jpg` context in
`_hostemission/`. Check that extraction diagnostics belong to the selected
reduction. Earlier host/acquisition context can be retained deliberately; packaging
does not independently establish its association or make it a new measurement.

```sh
efospec share-spectrum runs/2026-12-03/efospec/sharing/AT2026akcg \
  --night 2026-12-03 --target AT2026akcg
```

The prepared folder above must already exist. Run from the checkout, or supply
`--project-root /path/to/EFOSpec`. `python -m efospec share-spectrum` is equivalent.
The command returns the ZIP path and external verification record as JSON.

- Output: `runs/publication/DATE/TARGET-DATE[-PROVISIONAL]-TIMESTAMP.zip`.
  `--output` may select another new ZIP within that night's publication directory.
- Files sit directly at the ZIP root with the two diagnostic subfolders, without
  an extra enclosing target directory. Only the allowed FITS/ASCII/JPG files enter
  the ZIP; PDFs, JSON, Finder metadata and other files are excluded.
- Verify exact FITS `OBJECT`, exposure within noon-to-noon UTC for the observing
  night, flux-density units, four-band structure, available FITS checksums,
  ASCII/FITS agreement, and coverage-sidecar/FITS flag agreement before writing.
- Missing paired ASCII or declared/FITS coverage flags, mismatched data and
  filename collisions are errors. Diagnostics are optional; absent diagnostics
  are not fabricated or recovered from other revisions.
- Preserve every included source file byte-for-byte, including masks, NaNs,
  units and provisional status. No absolute calibration or wavelength validation
  is implied. A provisional input gives the default ZIP a `PROVISIONAL` label.
- Reopen and verify the completed ZIP, compare source bytes again, and write
  `*.verification.json` beside it with member hashes, sources, status and exclusions.
  No verification JSON, README or comparison reductions are added to the ZIP.
- Refuse existing ZIP/verification paths; keep earlier packages and source files.
  Nothing is uploaded or sent. This is distinct from the reviewed public/private
  [WISeREP ingestion workflow](wiserep-delivery.md).

The CLI checks consistency of caller-selected files. The nightly exporter instead
selects the downloads actually displayed by the report and binds its additional
2D FITS to the saved reduction checksum. Neither path promotes scientific status.
