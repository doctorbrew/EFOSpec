# Nightly light curves through ARGUS

Delivered: `efospec lightcurves` searches the local ARGUS project's BOOM/Babamul
connection for ZTF and Rubin objects near an explicitly supplied target position.
It reads ARGUS credentials in its own environment; no server or new credential
copy is needed. It neither reduces spectra nor submits classifications.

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
- PDF and 300-dpi JPG use the project plot style; dashed lines mark the night's
  spectrum start times. No extinction correction, fit or inferred phase is applied.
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
- Direct Lasair retrieval, complete ATLAS forced-photometry jobs, and automatic
  night-wide target-coordinate resolution remain future extensions. The current
  command operates on one named target and one observing date at a time.
- ARGUS's internal Babamul adapter is currently an integration dependency; its
  source checksum is recorded. An incompatible upstream change fails explicitly.
