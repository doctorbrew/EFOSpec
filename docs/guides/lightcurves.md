# Nightly light curves through ARGUS

Delivered: a full `python scripts/reduce_epoch.py DATE` or `efospec night DATE`
run fetches light curves through ARGUS before building the final nightly report.
Each distinct selected science target is attempted once; standards and targets
excluded by `--target` are not queried. Available ZTF/Rubin photometry and submitted
TNS measurements appear in the existing source cards.

- Named observing-block coordinates are transformed to ICRS after checking raw
  hashes, target names and coordinate frames. Positions across exposures must
  agree within 1 arcsec. Missing/conflicting coordinates are reported as
  unavailable; telescope-pointing RA/DEC is never substituted.
- ARGUS defaults to `~/Work/PyCharm/ARGUS`; set `--argus-repo` or
  `EFOSPEC_ARGUS_REPO` for another checkout. Its Python defaults to `.venv/bin/python`;
  override with `--argus-python` or `EFOSPEC_ARGUS_PYTHON`. Plotting uses
  `--plot-python` when supplied, otherwise the running EFOSpec Python.
- `--skip-lightcurves` disables retrieval in a full run. Separate log/reduction/report
  stages do not query ARGUS; report-only rebuilds display saved snapshots. Use the
  explicit command below to fetch or refresh a target independently.
- Retrieval failures do not change the spectral reduction's exit status or prevent
  reporting. Per-target outcomes go in `nightly/REVISION/lightcurves.json` and the
  source cards; worker failures appear under Issues. Earlier snapshots are retained.
- Credentials stay in ARGUS's environment; no server or credential copy is needed.
  Each target's ARGUS worker has a 240-second timeout. Retrieval is sequential.

The explicit single-target command remains available:

```bash
conda activate efospec
python -m efospec lightcurves 2026-12-03 \
  --target AT2026alet --ra 48.7657022173133 --dec -2.5310669536005634 \
  --coordinate-source 'Observing-block target transformed from FK5 J2000 to ICRS' \
  --argus-repo /Users/avinash/Work/PyCharm/ARGUS --attach-to-report
```

- Use the exact science target name in that date's saved observing log. Supply
  transient coordinates, not an offset telescope pointing or host centroid.
- ARGUS defaults to its `.venv/bin/python`; override with `--argus-python`.
  The existing ARGUS `.env` supplies `BABAMUL_API_TOKEN`. Values and subprocess
  error bodies are never printed or copied into the report.
- Matching uses a spherical 2-arcsec radius (`--radius`, maximum 10). Multiple
  distinct object IDs in one survey require review; no nearest-source guess.
  Photometry is withheld unless the retrieved object's TNS association names
  the requested transient. Search limits or failures are explicit states.
- Results go into a new `nightly/REVISION/lightcurves/UTC_TIMESTAMP/` directory.
  `runs/DATE/efospec/lightcurves/current.json` selects the latest attempt for each
  target. Failures replace the selected attempt; previous snapshots remain.
- The raw response, original times, survey, band, observation IDs, measurement
  type, quality fields and flux CSV are retained. The wrapper deliberately
  bypasses ARGUS's lossy `fetch_lc` display conversion, using its connection and
  search adapter plus the raw object endpoint.
- ZTF alert magnitudes retain their difference-flux sign. ZTF forced counts and
  errors use their per-exposure zero point to produce signed microJy. Rubin
  `psfFlux`/`psfFluxErr` are converted from nJy; JD TAI is converted to MJD UTC.
  Duplicate current/history alert entries are removed by observation ID.
  Forced and alert estimators are kept separately, never averaged together.
- TNS-submitted AB photometry is shown in a separate panel because its
  subtraction convention is not supplied. These points are not full ATLAS,
  GOTO or Pan-STARRS histories. Original records remain in the broker response.
- Circles show ZTF and squares show Rubin/LSST. Open markers show forced
  photometry, filled markers show alerts and downward triangles show limits.
  The right axis gives the AB magnitude equivalent of positive difference flux.
  Zero and negative measurements remain visible on the signed flux axis.
- PDF and 300-dpi JPG use the project plot style and matching legend text.
  The origin is the verified saved TNS discovery date
  when available, otherwise the first NTT spectrum. Dotted lines mark discovery;
  dashed lines mark spectrum start times. Discovery metadata is read from the
  saved TNS archive, not inferred from the earliest photometry. No extinction
  correction, fit or inferred phase is applied.
- `--attach-to-report` inserts the existing `EpochPage` light-curve panel into
  matching spectrum cards in the saved portable log, preserving all other HTML.
  The normal report renderer also includes selected snapshots. Both paths use
  the existing timestamped bundle writer. Downloads are embedded in the portable
  report; data and figure checksums are verified before inclusion.

## Validation and limits

- Live test: AT2026alet, observing night 2026-12-03, matched to ZTF26acjkpys
  through BOOM's TNS association. Retrieved 1 alert, 29 forced measurements,
  41 non-detections and 6 TNS photometry entries. No Rubin match was returned;
  that does not establish a lack of Rubin coverage.
- Focused tests cover signed flux, duplicate alerts, identity mismatch, missing
  metadata, TNS limits, spherical matching, integrity checks and HTML preservation.
- Rubin conversion has synthetic tests; this target does not validate live Rubin
  photometry. Broker quality flags are retained, not an independent validation.
- Direct Lasair retrieval and complete ATLAS forced-photometry jobs remain future
  extensions. Automatic retrieval uses named observing-block coordinates; there
  is no automatic name resolver when those coordinates are missing. Every
  invocation remains restricted to one observing date.
- ARGUS's internal Babamul adapter is currently an integration dependency; its
  source checksum is recorded. An incompatible upstream change fails explicitly.
