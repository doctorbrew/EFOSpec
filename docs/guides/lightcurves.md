# Public photometry in the nightly log

A full run attempts public photometry for each selected science target before
building the report. No account, API key, separate broker checkout or extra
Python environment is needed for this step.

```sh
efospec night 2026-12-03
```

Add `--skip-lightcurves` to skip photometry requests and local imports. This flag does
not disable acquisition catalogue queries or standard-reference lookups.
A repeat with zero new reductions, separate 01–03 commands and report-only
rebuilds use any saved photometry. A missing light curve never blocks extraction.

## What appears automatically

- EFOSpec checks the named target coordinates in the observing block against
  the raw hashes and transforms them to ICRS. Positions across exposures must
  agree within 1 arcsec. A telescope pointing cannot substitute for the target.
- For an AT or SN designation, EFOSpec sends the name to the public Fink TNS
  resolver. It requires the exact designation and a position within 2 arcsec
  of the observing-block position. Cone queries use the public position.
  Ambiguous survey matches are withheld. A unique positional candidate is
  labelled for review. A conflicting ZTF alias blocks the match.
- [Fink ZTF](https://doc.ztf.fink-broker.org/services/search/objectid/) supplies
  public survey alerts. The acquisition card gives the median ZTF position
  and separation from the named target when available. It never moves the trace.
- [Fink Rubin](https://doc.lsst.fink-broker.org/services/api/conesearch/) supplies
  detections and [forced photometry](https://doc.lsst.fink-broker.org/services/api/forced_photometry/).
  Measurements with a reported PSF failure are excluded. Rubin nJy become µJy
  and TAI epochs become MJD UTC. A failed request or empty result does not
  establish a lack of survey coverage.
- The anonymous ZTF object endpoint exposes detections. **ZTF forced
  photometry requires actual forced measurements.** An alert magnitude is
  never substituted. The log reports missing inputs.

## Optional public data

Place available exports under `data/2026-12-03/photometry/` before the run.
Use the actual observing date and identifiers. Keep this folder separate
from the FITS files. Only use data authorised for inclusion in the report.

| Example filename | Accepted input |
| --- | --- |
| `2026alet.atlas.txt` | [ATLAS forced photometry](#atlas-forced-photometry) from **difference images**. |
| `2026alet.atlas.direct.txt` | ATLAS forced photometry from **direct images**, shown separately. |
| `2026alet.json` | TNS object JSON with matching `objname` and `photometry` (also accepts wrapped `data.reply`). Submitted AB magnitudes and limits stay in a separate panel. |
| `ZTF26acjkpys.json` | A decoded [public ZTF alert packet](https://zwickytransientfacility.github.io/ztf-avro-alert/schema.html) matching the resolved object and coordinates. Uses `fp_hists` with `programid=1` and `procstatus=0`. |
| `2026alet.babamul.json` | An existing EFOSpec Babamul `raw.json` export with `surveys`, unique object IDs, positions and matching TNS identity. No connection to Babamul is made. Saved public ZTF forced points and TNS entries fill missing inputs. For the same Rubin ID, a saved series takes precedence per estimator to avoid duplicate measurements. |
| `tns_public_objects.csv.zip` | [TNS public catalogue](https://www.wis-tns.org/node/41146). The nightly run displays the discovery magnitude and filter separately because the magnitude system is unspecified. |

To request the TNS catalogue automatically on a full night, optionally set
`EFOSPEC_TNS_GUEST_NAME` to your full name. TNS requires that name in its guest
request header. This retrieves the complete public catalogue once per invocation
unless the local ZIP exists. Only matching discovery fields enter the log.
Leave the variable unset to avoid sending a name or retrieving the catalogue.
The catalogue contains discovery information, not a full photometric history.

## ATLAS forced photometry

Use a saved [ATLAS forced-photometry text export](https://fallingstar-data.com/forcedphot/resultdesc/).
EFOSpec reads it locally and never sends it to a broker. It does not submit
ATLAS jobs or require an ATLAS account. The usual public Fink lookups still
run independently.

For AT2026alet or SN2026alet, place the following files in
`data/2026-12-03/photometry/` before a new reduction. Either file is optional.

- Use `2026alet.atlas.txt` only for **difference images**.
- Use `2026alet.atlas.direct.txt` for **direct images**. These include the
  underlying source and may contain host flux. Check the original job mode
  before naming the file. The columns alone cannot distinguish the modes.
- For other simple identifiers use the exact science `OBJECT` in place of
  `2026alet`. Letters, digits, dot, underscore, plus and minus are supported.

Run `efospec night 2026-12-03` for individual measurements, or use the following
command to display nightly means.

```sh
efospec night 2026-12-03 --atlas-bin-nightly
```

If the spectra are already reduced, [refresh one target](#refresh-one-target)
instead. Add `--atlas-bin-nightly` to the **lightcurves** command for a binned
refresh. Rebuilding the report alone reads the previous snapshot.

**In the Light curves tab** look for diamonds labelled ATLAS c (cyan) and
ATLAS o (orange). Signed difference flux shares the ZTF/Rubin panel. Direct
flux has its own panel. TNS submissions stay in the AB magnitude panel.
Dashed lines mark the NTT spectra. When measurements span both inside and
outside 90 days before to 30 days after the first NTT exposure, the report also
shows that interval above the full history.

**Check the input and uncertainties.**

- Keep the original space-separated header (`###MJD` or `MJD`) and at least
  `MJD uJy duJy F err RA Dec Obs`. Use a regular text file. The importer
  expects exposure start times in MJD UTC and forced positions in degrees.
  A position beyond the match radius (default 2 arcsec), malformed structure
  or conflicting measurements for one `Obs` withhold that file.
- The importer keeps c/o measurements with zero fit error code, finite
  signed flux and positive finite uncertainty. It counts omitted rows and
  removes duplicate observations within each file. No signal-to-noise cut,
  clipping, baseline correction or conversion of negative flux to limits is
  applied. Inspect `chi/N` and large uncertainties before scientific use.
- Bins run from noon UTC to the next noon, separately by filter and image
  type. Flux and time use inverse-variance weights. The quoted uncertainty
  is the inverse square root of the weight sum and excludes shared reference
  noise and systematics.
- Download `atlas.csv` for accepted measurements and `atlas-nightly.csv` for
  optional means with member IDs. **Photometry details** records the source
  filenames, SHA-256 checksums, modes and rejection counts. Only share the
  log if the imported photometry may be redistributed.

## Refresh one target

Use verified transient coordinates and the exact science `OBJECT`. For a
settled night, update the snapshot and rebuild the report from saved spectra.

```sh
efospec lightcurves 2026-12-03 --target AT2026alet \
  --ra 48.7657022173133 --dec -2.5310669536005634 \
  --coordinate-source 'Observing-block target transformed from FK5 J2000 to ICRS'
efospec night 2026-12-03 --stage report
```

The single-target command uses the selected inventory and optional target JSON
files. Guest catalogue retrieval belongs to the full run. For historical
revision trees only, `--attach-to-report` preserves the old portable report
and inserts the new panel. No network request is made by the report renderer.

## Interpretation and provenance

- Open **Light curves** for available plots. Check **QC** for missing
  photometry. Each attempt saves a timestamped snapshot with a broker response,
  signed flux CSV, TNS data and checksums. The worker keeps earlier snapshots.
- ZTF forced difference counts and errors use their exposure zero point.
  The sign of a ZTF alert comes from `isdiffpos`. Forced and alert measurements
  on one image are correlated. Never average them as independent measurements.
- The discovery marker requires verified discovery metadata. Otherwise the plot
  uses the first NTT spectrum as its origin. TNS submissions may have different
  subtraction conventions. Preserve those distinctions when comparing flux.
- **Spectra** displays synthetic g/r AB magnitudes using complete, unflagged
  coverage of the [SVO](https://svo2.cab.inta-csic.es/theory/fps/) Palomar/ZTF.g
  and Palomar/ZTF.r photon responses. The packaged curves include the original
  XML hashes, source URLs and retrieval date. The comparison uses the nearest
  signed ZTF difference measurement per estimator within ±1 day of exposure
  midpoint. Slit losses and host light can affect the spectrum. No photometric
  rescaling, extinction correction or atmospheric correction is applied.
