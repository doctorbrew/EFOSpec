# EFOSpec command reference

For new dates, open `runs/DATE/NightlyLog_*.html`. See
[new night folders](epoch-workflow.md#new-night-folders) for
step reruns and history. Paths containing `efospec/` below refer to
historical reductions or explicit low-level commands.

- **Install:** [compact README](../../README.md).
- **Science:** [engine boundaries](../science/pipeline-stages.md).
- **Desktop GUI:** [PySide6 controls and usage](desktop.md).
- **Browser editor:** [experimental prototype and recipe replay](../development/gui.md); not the desktop app.
- **Webpage:** read-only nightly log, separate from extraction controls.
- **Collaborator ZIP:** `efospec share-spectrum FOLDER --night YYYY-MM-DD --target OBJECT`;
  [layout, preparation and checks](spectrum-downloads.md).
- **Scope:** experimental EFOSC2 archive/raw-only reduction; PypeIt 3.0.0.
- **Nearby galaxy light (opt-in):** `efospec nearby-light DATE --run RUN --target OBJECT --offset PIXELS`;
  [matched apertures, placement trials and replay](nearby-light.md). Never runs automatically.
- **Native calibration:** [raw inputs and remaining work](../science/native-calibration.md).

## Download raw data

```sh
# Export these locally in your shell or ~/.zshrc; use your actual values there.
export ESO_USERNAME='your-eso-username'
export ESO_PASSWORD='your-eso-password'

python -m efospec download 2026-10-29
# Preview a programme-specific selection, including its raw calibration associations:
python -m efospec download 2026-10-29 --programme 117.29T8.002 --with-calibrations --dry-run
# Remove --dry-run to download. Optionally adjust concurrent transfers and retries.
python -m efospec download 2026-10-29 --programme 117.29T8.002 --with-calibrations --workers 3 --retries 2
```

- Open a new terminal after changing `.zshrc`; the downloader reads exported variables only.
- `.zshrc` stores literal passwords as plain text; Keychain can supply `ESO_PASSWORD` for persistent use.
- Optional `ESO_TOKEN` takes precedence; it also enables searches for protected metadata.
- Username/password authentication applies to file downloads; metadata queries remain anonymous.
- Proprietary files require **Data Access** rights for their programme.
- `--workers 1` through `--workers 6` sets simultaneous file downloads (default 3).
  Each worker has its own ESO session. One coordinator saves the manifest
  after each completed file. Archive searches and calibration lookups stay serial.
- `--retries 0` through `--retries 5` sets additional file attempts (default 2).
  Transient network errors and HTTP 408, 429, 500, 502, 503 or 504 can be
  retried with backoff. HTTP 429 or a Retry-After header pauses new requests
  across all workers. Delays over 60 seconds or date-based delays leave the
  remaining files for a later invocation.
  Invalid FITS, certificate and access errors need review.
- After Ctrl-C, let active requests finish or time out before restarting.
  Repeat the same command to reuse verified files and restart incomplete files.
- The percentage counts files processed. MB and MB/s count completed downloads
  before decompression. ETA extrapolates elapsed time per file. The next update
  appears when a file succeeds or exhausts its retries.
- Default selection: all raw EFOSC2 exposures from noon UTC to the following noon.
- `--programme ID`: restrict the night query; no programme is hard-coded.
- `--spectra-only`: omit imaging/acquisition frames from that query.
- `--with-calibrations`: add associated raw exposures, possibly from other dates/programmes.
- Night frames: `data/YYYY-MM-DD/*.fits`; additional associations: `calibrations/*.fits`.
- Custom destination: `--output-root /path/to/data`; the date folder is added automatically.
- `--public-only`: ignore credentials; inaccessible files remain recorded as failed.
- ESO `.fits.Z` downloads require system `gzip`; `.fits.gz` and plain FITS also work.
- Downloads verify raw FITS identity, dates, completeness, available checksums, and SHA-256.
- `download-manifest.json` records each result; `--dry-run` writes `download-plan.json`.
- Refresh/resume by repeating the same command: every invocation re-queries ESO,
  refreshes requested calibration associations and downloads only missing files.
  Late uploads are included automatically; completed local files are verified and reused.
- Preview the difference with `efospec download 2026-12-07 --with-calibrations --dry-run`;
  remove `--dry-run` to fetch the missing files. The preview reads the real download
  manifest, checks local FITS/checksums and leaves that manifest and raw files unchanged.
- The terminal/JSON summary separates `new` archive IDs (not in the previous manifest),
  `missing` previously listed files, `to_download`, `downloaded`, `reused` and `blocked`.
  Exact ID lists are in the plan/manifest's `diff`; `to_download` is the pre-transfer count.
- Prior records outside the latest selection are `retained` and re-verified, including
  calibrations omitted by a failed ESO association lookup. They remain reduction inputs;
  a narrower filter does not remove them. Use a fresh `--output-root` for a separate subset.
  `selected` counts the fresh ESO selection; `complete` includes verified retained files.
  Missing retained files are blocked, not fetched outside the current selection.
- `association_errors` is separate from transfer failures: all selected files may be
  complete while ESO still reports incomplete calibration associations (exit 1).
- Changed existing files are preserved and reported; they are never overwritten.
- One writer per date folder. After a killed process, remove `.download.lock` only once that writer has stopped.
- Exit codes: **0** complete/planned; **1** empty/incomplete; **2** invalid inputs or query/local failures.
- Credentials never enter URLs, manifests, or logs; authentication errors do not expose server response bodies.
- The default `data/` destination is ignored by Git; download success is not scientific calibration approval.
- [ESO authentication](https://eso.org/cms/eso-data/programmatic-access/authentication-and-authorisation.html) · [Raw calibration associations](https://www.eso.org/cms/application_support/calselectorInfo.html).

## Reduce and review

Run `efospec night YYYY-MM-DD` for one observing night. Open the timestamped
HTML in `runs/YYYY-MM-DD/`. See the [epoch workflow](epoch-workflow.md)
for individual stages and selective reruns.

### Historical archive reduction

The following `reduce-rapid` examples use archived calibration files and a
separate output directory.

```sh
conda activate efospec
PYTHONPATH=src MPLBACKEND=Agg OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 \
  python -m efospec reduce-rapid ../pessto/2024-11-14 --output runs/2024-11-14/efospec
```

- Use a **fresh output directory**; existing runs are refused.
- One target: `--target SN2023xxj`; repeat the option for more targets.
- Automatic report: open `runs/2024-11-14/efospec/index.html`.
- Each exposure: spectrum, 2D trace, spatial profiles, PDF/JPG downloads.
- Repeated targets receive separate entries.
- Failures and skipped exposures remain recorded.
- Share/move the entire run directory; HTML links are relative and work offline.
- Plot regeneration reads products and native spectra from the selected run, including after a move.
- Historical manifest paths remain unchanged; raw inputs and external comparison spectra must still be available.
- Keep one reduction writer per run; raw inputs remain unchanged.

## Reviewed coaddition

For one settled night, replace both example filenames with distinct science raw
basenames from the log. Use the exact target. The following preview is read-only.

```sh
efospec coadd 2026-12-07 --target AT2026example \
  --exposure FIRST.fits --exposure SECOND.fits
```

1. Check both source identities against the acquisition, sky residuals, line
   positions, valid coverage and relative flux scales. Inputs must share
   grism, filter, slit, sampling, readout, extraction and calibration mode.
2. Default shifts are zero. If independent checks justify an offset, supply
   one additive air-wavelength shift per exposure in order, for example
   `--shift 0 --shift=-0.4` in Å. Preview again after any change.
3. Review the input checksums, standards, shared-bin count and synthetic magnitude ranges. A null band lacks a usable measurement for at least one member. Repeat the
   identical command with `--reviewed DIGEST` using the returned digest.
   A changed selection requires a new preview.

A successful trial creates `runs/2026-12-07/coadds/UTC_TIMESTAMP/`. Keep
`coadd.fits`, `coadd.asci` and `run.json` together. The original products,
nightly log and delivery selection stay unchanged. Bin-overlap resampling
propagates diagonal variances to the coarsest input grid. Only unflagged valid
samples enter the inverse-variance mean. A valid output needs at least two
contributors. Inspect `SIGMA`, `VALID`, `NCONTRIB` and per-member `WEIGHTS`.
No automatic registration, rescaling or outlier rejection is performed.
Shared calibration errors and resampling covariance are absent. All trials
are provisional and separate from WISeREP delivery.

## Environment and report options

- Default plotting Python: current interpreter.
- Recommended runtime: `conda env create -f environment.yml`, then `conda activate efospec`.
- The dedicated environment includes plotting dependencies; no second Python is needed.
- Override: `--plot-python /path/to/python` or `EFOSPEC_PLOT_PYTHON`.
- The former `EPESSTO_PLOT_PYTHON` variable remains a fallback.
- Use `unset EFOSPEC_PLOT_PYTHON EPESSTO_PLOT_PYTHON` to select the dedicated runtime.
- Plot packages: `pip install -e '.[plots]'` in the chosen environment.
- System dependencies: LaTeX, `dvipng`, `type1cm`/`cm-super`.
- Extraction alone: `--skip-report`.
- Plotting failure: spectra survive; CLI returns nonzero; inspect `report-generation.log`.

```sh
PYTHONPATH=src python -m efospec report runs/2024-11-14/efospec
PYTHONPATH=src python -m efospec report runs/2024-11-14/efospec --existing-plots
```

## Archive reduction outputs

| Path inside a run | Contents |
| --- | --- |
| `products/` | Legacy `_f.fits` and two-column `_f.asci` |
| `native/` | PypeIt spec1d counts; saved detector, sky, trace, and selection arrays |
| `qa/`, `source/`, `run.json` | Per-exposure checks, executed source, input hashes and settings |
| `style-preview/` | Spectrum, 2D trace, spatial profiles, combined spectrum/trace; PDF/JPG |
| `index.html`, `report.json` | Nightly report and completeness status |

- Flux FITS bands: **optimal, boxcar, sky, sigma** in physical cgs units.
- `VALID` extension: usable samples; invalid flux is NaN.
- Native wavelengths: vacuum; delivered wavelengths: air/topocentric.
- Resampling: bin-overlap flux conservation and diagonal variance propagation.
- No saved covariance; no flat/telluric corrections.
- Blue shading: global-sky input selection, before iterative rejection.
- Red shading: geometric boxcar aperture; not optimal-extraction weights.
- Spatial profiles omit two off-slit columns without sky models.

## Legacy comparisons and individual plots

```sh
python scripts/preview_spectrum_style.py --run runs/2024-11-14/efospec --target SN2023xxj
```

- Omit `--target` to render every exposure.
- Matching legacy spectra are detected automatically; `validation.json` is optional.
- `--legacy DIR`: explicit comparison directory; `--no-legacy`: omit comparisons.
- Styling: 22 pt ticks; pastel-red PypeIt, black IRAF; SNR inside the spectrum.
- Plotting changes neither extraction nor calibration.
- The older `qa` command remains a demonstration-specific comparison report.

```sh
PYTHONPATH=src python -m efospec qa runs/2024-11-14/efospec --legacy ../pessto/2024-11-14
```

- Standard checks: reduce separately with `--include-standards --target Feige110 --target L745a`.
- Add `--standards PATH` to `qa` for that standard-star run.
- Older runs without sky masks: recover once in the original PypeIt environment.

```sh
PYTHONPATH=src MPLBACKEND=Agg python -m efospec.sky_regions runs/2024-11-14/efospec
```

- Recovery must reproduce all recorded candidate positions before saving.
- It writes a sidecar; original spectra remain untouched.

## Inspect without reducing

```sh
PYTHONPATH=src python -m efospec inventory ../pessto/2024-11-14
PYTHONPATH=src python -m efospec native-readiness ../pessto/2024-11-14
PYTHONPATH=src python -m efospec plan ../pessto/2024-11-14
PYTHONPATH=src python -m efospec inspect-pypeit ../pessto/2024-11-14
PYTHONPATH=src python -m unittest discover -s tests -v
```

- `inventory`: read-only FITS headers, hashes, duplicates, conflicts, and missing inputs.
- Inspected detector geometry: 1030×1030; other geometries need review.
- Extension-only FITS readers remain future work.
- Inventory dependencies: Python 3.9+ and Astropy 6/7.
- `plan`: raw calibration associations; **does not build masters**.
- `inspect-pypeit`: metadata/raw-reader checks; **does not write a runnable .pypeit file**.
- Both accept `--profile rapid|full`, `--reference-root DIR`, and repeated `--arc FILE`.
- Off-night arcs require an explicit selection; processed masters cannot masquerade as raw arcs.
- Flat/bias/sensitivity overrides and persistent name reservations remain future work.
- Check `blockers`, `issues`, and readiness fields; planning success is not reduction readiness.
- Inventory exit codes: 0 completed, 1 unreadable files, 2 invalid input/setup.

## Scientific limits and repository layout

- Demonstrated: 13 science exposures on 2024-11-14, Gr11/Gr13, Free, 2×2.
- Raw standards exist; raw arcs/biases/flats are missing from this night.
- The archive bridge does not meet the requirement for IRAF-independent calibration.
- Eight historical aperture anchors; five nominal-position identities remain unverified.
- No full-calibration parity, native spec2d, resolution map, or Phase 3 certification.
- Red fringing, second-order contamination, and absolute flux need further validation.
- Legacy `trunk/` and existing NOT/PyRAF environments stay separate.
- Raw inputs in `data/` and generated products in `runs/` stay outside Git.
- See [repository layout](../repository-layout.md) for source and output locations.

## Typing metadata

Use `efospec typing-metadata show|init|edit|report runs/2026-10-28/efospec` for
revision-bound host/adopted-redshift annotations and saved-data HTML refresh.
The desktop **Host & redshift** tab uses the same validation and revision store.
See [host and redshift workflow](typing-metadata.md).
