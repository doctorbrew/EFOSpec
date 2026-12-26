# WISeREP delivery packages

**Implemented:** the nightly log's **Science Products (for TNS uploads)** section and
`scripts/package_wiserep.py` create separate public/private
PESSTOWISE `.tgz` tarballs from explicitly reviewed EFOSpec flux products. It runs
offline and never uploads, sends mail, changes source data or assigns access from
target names.

## Export from the observing log

Open `runs/YYYY-MM-DD/efospec/index.html` or the standalone
`runs/YYYY-MM-DD/NightlyLog_*.html` for a flat night. Newly generated
reports include **Science Products (for TNS uploads)** immediately below the observing log.
Always generate a fresh report for the reviewed selection. Older standalone logs
retain the exporter and validation rules embedded when they were written.

1. Select **Public** or **Private** for each reviewed target. **Do not export** is
   the default; targets without an eligible flux product are disabled. Every
   eligible setup listed for a target goes into its chosen archive. Check the
   **Object / Host** spectrum type, especially for host-galaxy extractions.
2. In **Observer / reducer names and delivery details**, confirm or edit the
   prefilled observers **Yang Hu, Claudia Skoglund** and reducers **Avinash Singh,
   Konstantinos Tsalapatas, Jesper Sollerman, Anjasha Gangopadhyay**. Enter the
   actual UTC reduction date (`YYYY-MM-DD`). Source group
   and private associated groups are prefilled with **ePESSTO+**, and remain
   editable for another collaboration. For private selections, enter a future
   UTC embargo end. FITS header text uses ASCII; spell accented names in ASCII.
3. Confirm the review, then click **Prepare public / private tarballs**. Download
   the separate public/private links. Only populated classes produce a file.

Names and reduction date are written into `OBSERVER`, `REDUCER`, `DATE-RED` and
the matching upload-table columns. Spectrum type, source group, access and private
embargo/group information are recorded in FITS. Source quality and scientific
arrays are preserved; checksums are recalculated. The defaults are embedded in the
HTML; edits and access choices are not persisted or sent to a server. Changing a choice or
field removes old download links until the archives are prepared again.
Reloading or **Reset delivery defaults** restores the supplied names and both
**ePESSTO+** groups, clearing selections, dates and review confirmation.
Prefilled private groups are ignored for public exports.

The report builder uses the same Python science validation and primary-FITS
conversion as the CLI. The browser assembles the archives offline from those saved
payloads. It includes eligible science spectra only, excludes standard stars,
count-only and failed calibration products, and adds no plots or calibrated 2D
attachments automatically. Use the CLI below for reviewed attachments, per-spectrum
attribution, optional classification/redshift metadata and a persistent audit record.
The browser uses the same table preamble, flat tar layout and valid-pixel ASCII
convention as the CLI; it uses gzip stored blocks for compatibility without an
external compression library. Keep the original full masked FITS for science.

**Private describes the requested archive access.** It does not restrict access
to the HTML log or encrypt downloaded files. A public GitHub Pages report already
exposes its included science products; keep reports containing unpublished spectra
local or on access-controlled hosting. The ingest team applies server permissions.

## Prepare one observing night

Activate the installed `efospec` environment and run from the repository root.
Select individual reviewed science `_f.fits` files from `runs/DATE/extraction/`.
This folder can be empty. Fresh detector-wide reductions are provisional and
appear under `QC/diagnostics/`. Keep their flags and coverage intact.
For historical nights only, select the exact
`runs/DATE/efospec/nightly/REVISION/reduction/products/` file.
Stage manifests, attachments and packages under `runs/publication/DATE/`.
Only the latest-log shortcut belongs under `efospec/` in a flat night.

```sh
python scripts/package_wiserep.py init 2026-11-10 \
  runs/2026-11-10/extraction/SELECTED_f.fits \
  --output runs/publication/2026-11-10/delivery-review.json

# Edit delivery-review.json and complete the review below, then:
python scripts/package_wiserep.py build \
  runs/publication/2026-11-10/delivery-review.json \
  runs/publication/2026-11-10/delivery/review-001
```

Both commands also work as `python -m efospec.wiserep init …` / `build …`.
Initialization records exact paths, SHA-256 hashes, object names and source
quality. It leaves visibility unset and all review/release flags false. Neither
command overwrites an existing manifest or delivery directory. The night is the
start date of the observing night. The exposure must start at or after 12:00 UTC
on that date and before 12:00 UTC the next day. Each invocation handles one night.

For flat nights the CLI verifies the selected generation, observing-log science
role, raw identity and original reduction manifest, including retained exposures.
A changed science selection requires a new review. Detached FITS files lack this
generation check. Verify their science role and provenance before selecting them.

New manifests prefill the same observer/reducer names and `source_group: "ePESSTO+"`, and include
`private_defaults: {"associated_groups": ["ePESSTO+"]}`. A private spectrum with
an empty or missing `associated_groups` inherits that manifest default; a nonempty
per-spectrum list overrides it. Public spectra never inherit private groups.
Older manifests without `private_defaults` still require an explicit private
group list. No embargo date is inferred.

## Colleague-style PESSTO profile

**Implemented in the CLI:** `--profile pessto` reproduces the supplied colleague
archive conventions while retaining EFOSpec's actual calibration and extraction.
The default `standard` profile and existing offline HTML exports retain their
previous naming. The new profile does not change raw data or source products.

```sh
python scripts/package_wiserep.py init 2026-12-08 \
  runs/2026-12-08/extraction/SELECTED_f.fits \
  --profile pessto --run-mjd 61383 \
  --output runs/publication/2026-12-08/pessto-review.json

# Run make-2d as shown below, review each attachment and complete the manifest.
python scripts/package_wiserep.py build \
  runs/publication/2026-12-08/pessto-review.json \
  runs/publication/2026-12-08/delivery/pessto-001
```

Verify the result with
`python scripts/package_wiserep.py validate --strict runs/publication/2026-12-08/delivery/pessto-001/*.tgz`.

The manifest persists `export_profile: "pessto"` and the explicit `run_mjd`.
`61383` is the legacy **processing-run MJD** in the supplied examples; it happens
to equal their exposure-day MJD. Choose the intended run tag explicitly, rather
than deriving it silently from today's date. Build also accepts `--profile` and
`--run-mjd` overrides for an existing manifest.

| Item | PESSTO profile behavior |
| --- | --- |
| Archives | `priv_pessto_TIMESTAMP_QUALITY_upload.tgz`, `pub_pessto_TIMESTAMP_QUALITY_upload.tgz` |
| Primary files | `tOBJECT_NIGHT_GRISM_FILTER_SLIT_RUNMJD_COUNTER_f.fits` and `.asci` |
| Related 2D | Same stem ending `_2df.fits`; `Related-file2`, `ASSON1`, `ASSOC1` agree |
| Observational headers | Restore original ESO telemetry, telescope/program/OB metadata and original filename from a hash-bound, exposure-matched raw FITS |
| Derived headers | Actual grid-edge `WAVELMIN/MAX`, `SPEC_BW/VAL/BIN` in nm; `XMIN/MAX` in Angstrom; `TITLE`, `PRODCATG`, truthful `PROCSOFT` |
| WCS/data | Preserve the complete saved 1D grid, float precision and four bands; add legacy reader WCS cards as before |
| Provenance/quality | Keep PypeIt extraction labels, calibration provenance, quality and review gates; do not manufacture IRAF processing flags or accuracy estimates |
| Audit | `coverage.json` outside the upload archives records grid bounds, valid ASCII bounds, sampling, invalid samples and contiguous valid segments |

`init` locates `raw` and `raw_sha256` through the selected product's own `run.json`.
For externally arranged products, fill those two fields explicitly. Build checks
the raw hash and exact ARCFILE, DATE-OBS, EXPTIME, RA and DEC against the selected
spectrum before restoring observational cards. Raw detector WCS, quality,
OBSERVER and reduction/calibration cards never replace calibrated source values.

### Wavelength coverage

The packager preserves saved coverage; it cannot recover cropped or uncalibrated
wavelengths. It does not impose a 3900-A cutoff, adopt the colleague's pixel grid,
interpolate over masked samples or extrapolate a response. The FITS keeps the full
saved primary array; ASCII includes valid samples only. Header range cards describe
the **grid edges**, not a guarantee of valid/calibrated data at every wavelength.

To require a particular valid wavelength span, use e.g.
`build MANIFEST DESTINATION --require-coverage 4000 9000`, or set
`required_wavelength_range: [4000, 9000]` in the manifest. A per-spectrum field of
the same name overrides the global requirement, allowing separate Gr11/13/16
ranges. The requirement checks valid ASCII endpoint coverage; internal gaps are
listed in `coverage.json`. Insufficient coverage fails before a delivery is exposed.
To extend an older cropped spectrum, produce and validate a new detector-coverage
reduction first; changing packaging metadata cannot do that. Provisional products
remain blocked, and flagged calibration samples cannot enter the new profile.

### Calibrated 2D attachments

To create a reviewable calibrated image from a selected native reduction:

```sh
python scripts/package_wiserep.py make-2d \
  runs/2026-12-08/extraction/SELECTED_f.fits \
  runs/publication/2026-12-08/delivery/attachments-001/SELECTED_2df.fits
```

For a flat product, this follows the verified selection back to its original
worker revision. Keep `runs/development/engine-DATE/` intact. The native
`spec2d` diagnostic in a report ZIP cannot replace this attachment.

This verifies the saved raw image, extraction-image bundle, response and extinction
file hashes; applies the same native response to the saved electron image; and
rectifies each spatial column onto the selected 1D air wavelength grid using the
shared bin-overlap flux-density routine. The saved wavelength image already contains
the science flexure correction; no second shift is applied. Sky is retained, bad or
unsupported pixels become NaN, and the saved **spatial extraction window** is
preserved. It does not regenerate a full-detector slit image or re-extract the source.
The output is a primary-only, physical-flux FITS with FILETYPE=22209 and dispersion
along axis 2, plus a local JSON provenance file. No slit-loss correction, response
uncertainty or resampling covariance is added; successful export is not an
independent scientific validation. This route currently supports native responses.

After reviewing it, copy the JSON's `related_file` entry into that spectrum's
`related_files` list. The `pessto` profile **always requires one calibrated 2D
attachment per spectrum**, matching the supplied colleague archives. Missing
attachments stop the build; `require_2d: false` cannot disable this profile rule.
For the default `standard` profile, attachments remain optional unless
`--require-2d` (or `require_2d: true`) is supplied.
Native electron-valued `spec2d` files cannot be attached directly.
Strict archive validation also checks that the required 2D member and FITS
association agree, that its source identity and exposure match the 1D spectrum,
and that its wavelength frame, flux units, calibration status and checksums are
valid. Empty or entirely nonfinite images are rejected.
Explicitly scaled physical-flux attachments, e.g. `1e-20 erg / (s cm2 Angstrom)`,
are converted to unscaled physical flux in the delivery copy. Ambiguous positive
power-of-ten units are rejected rather than copied from the colleague examples.
The upload profile keeps float64 precision; matching the format does not require
rounding the data to the colleague's float32 storage.

Both `make-2d` and build require new destinations. Initialization leaves all review
flags false; neither command authorizes release or uploads anything.

## Review manifest fields

Complete each spectrum's manifest entry:

| Field | Required value |
| --- | --- |
| `object` | Exact original FITS `OBJECT`; keep this bound to the source hash. |
| `delivery_object`, `identity_evidence` | Optional corrected full name and required evidence for a correction (TNS/Marshall record or checked OB typo). Packaging changes delivery copies only. Preserve full survey/TNS punctuation. |
| `observers`, `reducers` | Supplied run-team defaults, comma separated; confirm or edit for the selected spectra. |
| `reviewer`, `review_notes` | Who checked the product and the remaining limitations. These notes travel with the spectrum. |
| `reduction_date` | Actual UTC reduction time, `YYYY-MM-DDTHH:MM:SS`; not the packaging time. |
| `source_group` | Defaults to `ePESSTO+`; editable for another collaboration. |
| `spectrum_type` | `Object`, `Host`, `Sky` or `Arcs`; the initialization default `Object` must be checked. The exporter itself accepts only the supported calibrated EFOSpec product format. |
| `quality` | `Rapid`, `Final`, `Low`, `Med` or `High`, consistent with source `QUALITY`. Packaging does not promote rapid/experimental data to final quality. |
| `identity_reviewed`, `wavelength_reviewed`, `flux_reviewed`, `release_authorized` | Set each to `true` only after reviewing this exact hashed product and its intended recipients. |
| `visibility` | Explicit `public` or `private`. Public classification versus private follow-up is a review decision, never inferred from SN/AT or an OB name. |
| `associated_groups`, `proprietary_until` | Private: group-name list (or inherit the manifest's private default) and future UTC end time. Public: `[]` and `null`. |
| `iau_name`, `object_type_id`, `redshift`, `host` | Optional reviewed information. If supplied, `iau_name` must equal the final delivery name. Leave `null` when unknown; do not infer classification or redshift from a candidate fit. Type IDs refer to the legacy PESSTOWISE vocabulary, not a verified current API enumeration. |
| `publish`, `contrib` | Optional publication/contribution text, if established. |

`related_files` optionally contains up to two explicitly reviewed attachments,
matching the legacy table's two related-file columns (one plot and one 2D image).
Use `role: "2d"` for an associated calibrated 2D FITS product or `role: "plot"`
for PNG/JPG/PDF/PS plots:

```json
{"path": "relative/to/manifest/target_2df.fits", "role": "2d", "sha256": "EXACT_SHA256"}
```

Calculate an attachment hash with `shasum -a 256 PATH`. Confirm its exposure,
revision and access class yourself; no filename-based attachment discovery is
performed. Attachments are copied byte-for-byte. Do not attach a whole nightly
report containing other targets to an individual public spectrum.

## Output and headers

This section describes the default `standard` profile. The `pessto` profile's
additional headers, archive naming and attachment conversion are described above.

Both public and private export copies write the full names to `OBSERVER` and
`REDUCER`, and the entered reduction date to `DATE-RED`, with matching upload-table
values. Long names use FITS `CONTINUE` cards rather than truncation. The four
preserved reference tarballs have `OBSERVER=UNKNOWN` and no `REDUCER` or `DATE-RED`
in their sampled spectrum headers; these omissions are not copied as defaults.
Original observation, instrument and science headers remain intact. Source FITS
files are unchanged; only delivery copies receive attribution and new checksums.

The default output is two gzip-compressed tar archives, for the populated classes:

```text
pessto_YYYYMMDD_HH_MM_Rapid_upload_public.tgz
pessto_YYYYMMDD_HH_MM_Rapid_upload_private.tgz
```

The timestamp is UTC **packaging time**, as in the reference filenames, not the
observing-night date. Each spectrum retains its actual `DATE-OBS`. `Rapid` is the
reviewed quality; each access class must have one quality, otherwise use separate
manifests. `--timestamp 2026-11-18T14:03:00` optionally fixes the filename stamp.
An unused access class is omitted. There is no automatic public/private inference.

The upload archives contain **only** these flat, referenced files:

- `pessto_YYYYMMDD_HH_MM_Rapid_upload.txt`: exact 28-column header (including the
  old trailing space in the Quality label), the exact **21-field defaults line**,
  then 28 tab-separated fields per spectrum. Do not pad or delete that defaults
  line: all four supplied examples use it. Missing optional fields use `NULL`;
  unknown object type uses the legacy code `0`.
- Canonical `tOBJECT_NIGHT_GRISM_FILTER_SLIT_COUNTER_f.fits` basenames (existing
  full-run MJD/counters retained): **one primary HDU**, four bands shaped `(4, 1, N)`.
  Science values, binning, extraction labels, flux units and air/topocentric
  wavelengths are retained. Delivery copies add observer/reducer attribution,
  reduction time and access instructions, plus legacy `CD1_1`, `WCSDIM` and
  `WAT*` wavelength descriptors. The legacy `BUNIT` spelling is
  `erg/cm2/s/Angstrom`. No IRAF aperture coordinates or extraction claims are
  fabricated; `BANDID*` continues to describe the actual PypeIt extraction.
- Header-free, **tab-separated** two-column `.asci` spectra: air Angstrom and
  erg s⁻¹ cm⁻² Å⁻¹, coefficient **1**, topocentric observed frame. Invalid
  primary flux/error samples are omitted, with no interpolation or rescaling.
  Negative valid flux remains. The wavelength grid and sample count need not
  equal the older IRAF examples; their numerical values are preserved.
- Explicit optional attachments: plot in `Related-file1`, calibrated 2D image in
  `Related-file2`, or `NULL`. A native PypeIt multi-extension `spec2d` is not a
  legacy flux-calibrated `_2df.fits` and is rejected for that slot.

For exact compatibility, the table's historically labelled **Grating** column
contains the **filter** (`Free`, `OG530`, etc.), as in the supplied archives.
Exposure time in that table uses legacy integer seconds; FITS retains the full
precision. Observation UT uses milliseconds, and reduction date is a UTC date;
full reduction time stays in FITS/local JSON. No object classification or redshift
is inferred. These conventions are specific to the collaborators' legacy format.

The local `public/` and `private/` audit folders retain full FITS copies including
`VALID` masks, error sidecars, per-spectrum JSON, access instructions and hashes.
Both native `(4, N)` and singleton-aperture `(4, 1, N)` mask layouts are supported.
The primary-only FITS copies **inside the TGZ** omit the mask extension for legacy
reader compatibility; always retain the audit/source products for further science.
JSON, error text, README and checksum files do not go inside the upload TGZ, so
there is exactly one `.txt` metadata file. macOS `._*` files are not generated.

## Validate and share

```sh
python scripts/package_wiserep.py validate --strict \
  runs/publication/2026-11-10/delivery/review-001/*.tgz

# Optional: verify the supplied reference examples locally
python scripts/package_wiserep.py validate data/reference-deliveries/*.tgz
```

`build` runs the same validator before exposing the output directory. It checks
the metadata preamble, column count, unique flat members, all referenced files,
primary FITS structure/units/checksums, and ASCII wavelength/flux agreement with
the FITS primary spectrum. The validator reads without extracting. For the
original examples it ignores AppleDouble `._*` files. A failure leaves no delivery
directory, and source hashes are checked again before completion.

The scientific review checks also reject failed calibration flags, provisional
or count-only products, inconsistent date/MJD, invalid coordinates/units, changed
inputs and ambiguous access. Weak but valid reviewed spectra can retain `Low` or
`Rapid` quality. Packaging does not upgrade their scientific status.

Send each tarball to its intended collaborators for their existing PESSTOWISE
server-ingestion workflow. If inspecting both archives, extract them into separate
directories: the public/private tarballs can contain the same metadata filename.
CLI private archives have restrictive local permissions but are not encrypted. Access
cards in FITS are instructions; the ingest team still applies archive permissions.
Generated delivery archives and the supplied reference tarballs are not published
by GitHub Pages. Published observing logs include their selected science products.

**Verified locally:** all four supplied TGZs (15 spectra) and conversion of the
current 2026-11-10 PypeIt-derived flux products. This establishes file-format and
numerical compatibility, not a completed remote-server upload or science release.
These tarballs are not a TNS classification API request or a WISeREP v2 JSON
payload. No upload is performed by this script.

The earlier collaborator ZIP layout remains available with `build … --format zip`.
It keeps full masked FITS and audit sidecars inside ZIPs, with its earlier
single-header TSV. Use the default TGZ mode for the supplied server-ingest format.

## Sources checked

- **Group defaults:** the supplied handbook identifies the programme as
  **ePESSTO+** on p. 1. Its ingest instructions on pp. 35–36 prescribe separate
  public/private tarballs but do not state WISeREP group-field values or an
  embargo duration; neither do the four example tarballs. The exact spelling
  **ePESSTO+** is corroborated by WISeREP's
  [source-group record](https://www.wiserep.org/form-edit/spectrum/62438) and
  [EFOSC2 spectrum with source and associated group ePESSTO+](https://www.wiserep.org/object/28770).
  Checked 2026-11-18. We use that collaboration as the editable default for this
  workflow; this is not a statement about the uploader account's permissions.
- Supplied **PESSTO Handbook v1.39**, printed pp. 35–36, “Preparing quick
  reductions for ingest to WISEREP”: separate public classifications and private
  follow-up batches; include metadata and associated 2D/plot products; retain
  exact names and leave uncertain classifications/redshifts unknown.
- Supplied **ePESSTO NTT pipeline user manual draft**, “Preparing data for
  WISEREP”: `PESSTOWISE`, reviewed names/coordinates and observer/reducer names.
  Source PDF hashes are in [manual provenance](../manual/source-hashes.json).
- Four local `data/reference-deliveries/pessto_20261028_*.tgz` and
  `pessto_20261029_*.tgz` examples: archive membership, exact two-line metadata
  preamble, column conventions, FITS structure and numerical ASCII agreement.
  They remain local/Git-ignored; only the non-scientific header/defaults fixture
  is tracked for regression checks.
- Preserved [PESSTOWISE](../../trunk/bin/PESSTOWISE): column order and EFOSC ID.
  TGZ deliberately reproduces its integer exposure seconds and legacy
  filter-in-Grating convention; physical metadata remains explicit in FITS.
- [WISeREP getting started](https://www.wiserep.org/content/wiserep-getting-started):
  Report form, bulk templates and group/proprietary controls. Checked
  2026-11-18 via the indexed official documentation; direct page access returned
  HTTP 403, so the current downloadable bulk template was not validated.

This is EFOSpec delivery packaging, not ESO Phase 3 certification or a port of
the IRAF-only input format. Legacy products without EFOSpec's masks still use
their preserved legacy workflow.

## Identity corrections and pre-send checks (25 November 2026)

The supplied Handbook v1.39, pp. 35–36, already specifies reduced `_f.fits`
inputs, SN/AT/survey naming, separate access classes, and the need to tell the
ingest team about a corrected TXT outside the tarball. The pipeline draft's
“Preparing data for WISEREP” recommends `PESSTOWISE listspectra -c listcandidates`.
Neither describes an immutable, synchronized rename of all delivery products.
This was missing from our local checklist; it is now implemented for PypeIt CLI
delivery copies. Legacy interactive table-only corrections remain a separate issue.

Example manifest correction (keep the other review fields and original hash):

```json
{
  "object": "AT2026advo",
  "delivery_object": "AT2025advo",
  "identity_evidence": "Checked OB typo against the target record; record URL/reference here",
  "identity_reviewed": true
}
```

For a reviewed classification update, use e.g. `delivery_object: "SN2026afqt"`.
The examples illustrate corrections, not verified classifications of these objects.
Use the current reviewed designation; never derive its year from the observing
night. TNS identifies the object independently of its AT/SN prefix; the prefix
can change with classification. Preserve non-SN and survey designations as
recorded, rather than inventing a supernova name. The official
[TNS naming guidance](https://www.wis-tns.org/node/20752) and
[newsfeed](https://www.wis-tns.org/content/tns-newsfeed) were checked through their
indexed official text on 25 November 2026. Direct WISeREP documentation access
returned HTTP 403; no claim is made that a new server API/template was verified.

`build` now automatically:

- Validates calibrated four-band FITS and masks, physical flux units,
  air/topocentric Angstrom WCS, finite valid samples and positive uncertainty.
  Rejects raw `EFOSC.*`, non-`_f.fits` inputs, count units, explicit failed/absent
  calibration, and implausible EFOSC wavelength grids outside 1000–30000 Å.
  This broad sanity range catches pixel axes; it is not a wavelength-accuracy test.
- Rebuilds ASCII from validated FITS wavelengths/flux; ignores any stale input
  ASCII. It does not calibrate counts simply by renaming them.
- Applies the reviewed identity to delivery `OBJECT`, existing `TARGET` and
  `ESO OBS TARG NAME`; retains `ORIGOBJ`, previous identity, reviewer and evidence.
  Updates FITS/ASCII filenames, table and access/audit records together. Filename
  punctuation is sanitized; the full survey designation remains in OBJECT/table.
- Preserves arrays, masks, status and original products; recalculates checksums.
  Matching calibrated 2D attachment copies receive the correction too. For an
  identity change, omit plot attachments and regenerate/review their visible
  labels separately: a filename change cannot repair text drawn in an image.
- Refuses filename collisions and atomically validates each generated TGZ with
  strict identity, naming and calibration checks before exposing the delivery.

Before sending, run `validate --strict` on the **actual tarball**. Inspect source
association, arc/sky residuals, response coverage and the spectrum itself. Raw
frames, `_ex.fits` counts and native PypeIt `spec1d/spec2d` are not substitute
upload products. Negative valid flux and low S/N are not automatic rejection
criteria. Public/private status is an explicit decision, never inferred from SN/AT.
Make corrections by rebuilding into a new delivery revision; do not fix only an
external TXT and leave a stale table inside the archive.

`validate` without `--strict` retains historical-format compatibility for supplied
legacy tarballs and **does not certify consistent identities**. Strict mode is for
the EFOSpec delivery contract, not certification of arbitrary legacy FITS.
Newly built nightly logs share calibrated-input and canonical-filename checks;
identity corrections use the CLI manifest. Older standalone HTML logs retain
their embedded code and must be rebuilt to receive new checks.
