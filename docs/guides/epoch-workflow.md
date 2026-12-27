# One observing epoch at a time

Use one observing date at a time, from noon UTC up to the next noon. Start
with the [installation and input checks](../../README.md#install-from-a-checkout).
For hands-on extraction and calibration see the [cookbook](reduction-cookbook.md).

From the checkout, run one of these equivalent commands.

```sh
efospec night 2024-11-14 --skip-lightcurves
# Alternatively
python scripts/reduce_epoch.py 2024-11-14 --skip-lightcurves
```

For a staged run, use [01, 02 and 03](#separate-stages) instead. Check
`observing-log.csv` in the revision printed by 01. Inspect object names and setups
before 02. Finish with 03 after exit 0 or 1 from 02. A partial report can also
return 1, for example when the acquisition checks have no matching images.
An exit code of 2 requires investigation. Read the transcript before proceeding.

## New night folders

- Run `efospec night DATE` for one night. The default retries missing or unsuccessful work. Use `--target OBJECT` to narrow the selection or `--rerun-all` to process every selected exposure again.
- Open `runs/DATE/NightlyLog_*.html`. New publications also maintain a relative link in `runs/DATE/efospec/index.html`. Keep that directory free of other files. Only the standalone log works independently. It can contain private data and downloads. The filename gives the UTC build time. The header also gives the reduction time. A partial run keeps its warnings and returns exit code 1. Check failed stages and logs on exit code 2.
- Look in `extraction/` for spectrum, trace and profile plots and eligible spectra. Provisional and counts-only files stay in `QC/diagnostics/` with individual downloads in the report. An empty FITS selection can be expected when all spectra are provisional. Review [delivery requirements](wiserep-delivery.md) separately.
- Use `wavelength_calib/` for arcs and sky checks, `flux_calib/` for responses, `host_search_2Dspec/` for host evidence and `acquisition_NEDCrossmatch/` for field and catalogue matches.
- `QC/` also holds calibrations, PypeIt arrays, recipes, logs and metadata. Keep the private `runs/development/engine-DATE/` workspace. The native engine needs its original paths for replay and report updates.
- Open `history/CHANGELOG.md` for earlier standalone logs. Each UTC folder includes an inventory. Superseded files move into the replacing generation's `superseded/` directory. Resolve saved inventory entries by checksum with `efospec.night_records.resolve_artifact`.
- After separate log and reduce stages, finish with the report stage. While `QC/metadata/pending.json` exists the selection is unsettled. Keep interrupted work for review. Legacy cleanup refuses flat nights.

### Recover an interrupted night

Correct a rejected target or inventory, then restart with 01 or the full
command. Evidence from a failed preflight stays in the private engine. If a
stage is pending and its inputs are unchanged, continue with 02 after 01 or
03 after 02. To inspect an interruption, stop the worker and run

```sh
efospec recover-night 2024-11-14
```

Read the date, revision, action and affected raw paths. If they match your
intent, replace `DIGEST` with the exact returned digest.

```sh
efospec recover-night 2024-11-14 --apply DIGEST
```

- `abandon-preflight` releases an unstarted selection. Start again with 01.
- `resume-report` prepares a completed reduction for 03. Run the printed command.
- `publish` finishes the saved report. Check its status and warnings.
- `record-failure` preserves an interrupted manifest and records the planned
  attempts as failed. Expect exit 2. Inspect the new log, then retry the night.
  This prevents an older success from replacing a newer failed attempt.

Keep `pending.json`, the worker and its logs intact. A live worker, changed
parent or inconsistent evidence blocks recovery. If publication stopped during
a file swap, the writer first reconciles the journal against the saved hashes.
If it reports no unfinished stage, inspect the current log before retrying.
Historical reductions use [their own layout](#output-layout).

### Repeat one step

Use the raw basename including the extension. Read the affected exposures and
review flags before applying the returned digest. A changed parent invalidates it.

```sh
efospec rerun DATE --step extraction --exposure RAW_BASENAME
efospec rerun DATE --step extraction --exposure RAW_BASENAME --apply DIGEST
efospec rerun DATE --step flux --calibration STANDARD_RAW_BASENAME
efospec night DATE --stage report
```

Other steps are `wavelength`, `flux`, `host`, `acquisition` and `report`.
A report refresh uses saved data. For an isolated compatibility copy with
`index.html`, use `efospec.report_assets.export_compat(layout, destination)`
with `layout = efospec.night_layout.resolve_night(project, night)` and a new
directory under `runs/publication/`. No upload is performed.

Historical dates with `efospec/nightly/current.json` use the original layout.
Examples below containing that tree or `efospec/QC/` refer to historical dates.
Never create those paths inside a new night.

### Daily spectrum collage

Every full nightly report rebuild also composes one dated spectrum collage from
its selected source cards, including unchanged retained exposures, review counts
and explicit placeholders for missing spectra. Superseded attempts shown only in
archive details are excluded. The **Spectra** section provides a preview and
single-page PDF plus 300-dpi JPG downloads.

The collage reuses saved raster spectrum panels, keeping their axes, flux scales
and red warning notices; it does not re-extract, normalize or recalibrate data.
Files live inside the selected revision at
`runs/DATE/efospec/nightly/REVISION/collages/CONTENT_HASH/SpectraCollage_DATE.*`.
A changed selection creates a new content folder; unchanged selections reuse the
existing pair. Individual plots and earlier collages remain available.
Rendering uses the revision's `plot_python` environment when configured, otherwise
the current Python. A rendering failure appears in the report warnings and leaves
the individual source cards available.

Rebuild from saved results without running reduction:

```sh
python -m efospec.epoch_report 2026-12-08
```

### Separate stages

To inspect each stage separately:

```sh
python scripts/01_log_epoch.py 2026-10-28
python scripts/02_reduce_epoch.py 2026-10-28
python scripts/03_report_epoch.py 2026-10-28
```

- CLI equivalents: `efospec night DATE --stage log`, `reduce`, or `report`.
- Numbered scripts use the checkout as project root; the CLI uses the current directory.
- `--project-root PATH` selects another project containing `data/` and `runs/`.
- The engine and reference files always come from the code checkout.
- Downloads remain explicit: `efospec download DATE --with-calibrations`.
- Full nightly runs fetch [light curves through ARGUS](lightcurves.md) for selected
  science targets before the final report. Use `--skip-lightcurves` to skip this;
  report-only rebuilds reuse saved photometry. Retrieval failures do not block spectra.
- New reductions use the corrected [detector gain](../science/detector-gain.md);
  old masters/responses must be rebuilt before mixing with newly processed counts.
  Every fresh native reduction retains usable detector coverage for science
  and standards across supported setups, with wavelength-extrapolation flags
  and no response extension. This is automatic on every fresh script invocation.
  `--wavelength-coverage arc-bracket` requests the older strict crop. Separate comparisons and explicit response
  extension use `efospec coverage-review`. See the
  [coverage workflow](reduction-cookbook.md#review-wider-spectral-coverage).
- Downloads print the archive URL before querying and show timeout details and
  per-file failures in the terminal. Connection/TLS and read-inactivity limits
  default to 45 and 90 seconds respectively. For a slow connection, use
  `efospec download 2026-12-03 --with-calibrations --connect-timeout 60 --read-timeout 120`.
  These limits apply per request, not to the total download. Rerunning refreshes
  the archive selection, verifies completed files and downloads only missing files.
- Telluric correction is **off by default** and is not a nightly stage. Experimental
  fits and corrected copies require the separate [telluric command](../science/telluric-correction.md).
  `efospec telluric-off RUN` returns an attached report to its original spectra,
  preserving the correction trials for later development.

### Check for late archive uploads

```sh
# Preview the archive/local difference for the same observing night.
efospec download 2026-12-07 --with-calibrations --dry-run
# Download only missing files, including newly uploaded exposures/calibrations.
efospec download 2026-12-07 --with-calibrations
```

- No update flag is needed. Each invocation queries ESO again, including the
  calibration associations when requested. The observing night spans noon UTC
  on 7 December to noon UTC on 8 December.
- The summary separates new archive IDs, verified/reused local files, missing
  previously listed files, planned/actual downloads and blocked files. Exact IDs
  are in `diff` in `data/2026-12-07/download-plan.json` (preview) or
  `download-manifest.json` (download). Preview preserves the download manifest.
- Terminal output uses compact sections and a single updating download bar,
  ending in `x/total` files processed (failed attempts still advance the bar).
  Redirected output uses plain progress lines; transcripts retain completed
  lines without redraws. Use `--json` for the machine-readable result on stdout.
- Existing raw files are never overwritten. Changed/invalid files are blocked;
  interrupted or missing files in the current selection can be downloaded again.
- Previously recorded files outside the new selection remain in the manifest
  and are re-verified, including calibrations omitted by a failed association query.
  Filters do not prune these inputs; use a different output root for a separate subset.
- `association_errors` can keep the status `incomplete` even when every file
  transfer succeeds. These are ESO calibration-association warnings, with details
  in `associations` and `errors`; repeating the command refreshes them too.
- Downloading does not rerun reduction or regenerate the nightly log. After an
  update, start a new dated log/reduction invocation; an existing revision still
  requires its original input-manifest checksum.

### Reduce newly downloaded exposures

```sh
# Default: new exposures and retries; retain verified successful spectra.
python scripts/reduce_epoch.py 2026-12-08
# Equivalent explicit mode (also available on efospec night).
efospec night 2026-12-08 --run-missing
# Deliberately reprocess the whole selection into a new revision.
python scripts/reduce_epoch.py 2026-12-08 --rerun-all
```

- **Delivered:** nightly reduction is incremental by default. Selection is by
  raw exposure identity and checksum, not target name. A late exposure of an
  already reduced target is still processed.
- Successful FITS and ASCII products must have verified recorded checksums.
  A completed same-night detector-wide calculation can be reused after checks
  on the raw inputs, setup, response, sky policy, images, spectra and quality
  sidecar. It stays **provisional** and excluded from delivery. Missing,
  counts-only, rescue and failed calculations require a retry. Damaged evidence
  may block a run. A newer failure always takes precedence over an older success.
- Matching saved same-night standard responses are reused only after checking
  their response, extinction, raw/calibration and saved-count dependencies.
  Missing or unusable standard responses are rebuilt. New standards still run.
  Held-out checks on fresh standard counts may use retained responses; previous
  checks remain with their original revision and are not claimed as new tests.
- New calibrations apply to new/retried work. Existing successful spectra retain
  their original calibration provenance. Use `--rerun-all` to apply new
  calibrations or changed processing to those spectra too.
- `--target OBJECT` limits the incremental selection, with matching standard
  dependencies. To deliberately redo a successful target, combine it with
  `--rerun-all`. Explicit `--reviewed-sources` entries are reprocessed; inherited
  reviews alone do not force successful exposures to run again.
- Each reduction saves `incremental-plan.json` in its new dated revision and
  prints the numbers to process and retain. Workers recheck its dependencies.
  If nothing needs extraction, the nightly HTML retains saved products/plots
  without running extraction, plotting or light-curve/host workers again.
- `--rerun-all` never overwrites raw data or earlier products. Set the mode at
  the `log` step when using separate stages; changing it requires a new revision.
  Existing revisions without a recorded mode preserve their original behavior.

## Stages

| Stage | Work |
| --- | --- |
| Observing log | Inventory `data/DATE/`; record FITS roles, dates and hashes in CSV/JSON |
| Reduction | Verify unchanged inputs; build native raw calibrations and same-night standard responses |
| Final report | Build plots and candidate QC, attempt acquisition catalogues and independent host redshifts by default, then build the nightly log; retain partial results |

- Observing date spans noon UTC to noon the next day.
- Science/standard exposures from another night stop the workflow.
- In the same-night route, an off-night standard explicitly downloaded as an
  associated calibration is retained as reference only when its manifest path,
  archive identity and raw checksum match. Both log and reduction stages exclude
  it from extraction and response selection; its actual date and exclusion reason
  remain recorded. This exception does not admit off-night science, unverified
  standards or an off-night flux response, and does not apply to archive replay.
- Calibration/acquisition frames retain their actual dates and roles.
- With `download-manifest.json`, log and daily reduction use its completed file
  paths and verify every downloaded checksum. Unlisted IRAF products in the same
  directory are not reduction inputs; changed/missing downloads or a changed
  saved manifest still stop the workflow. Without a manifest, the full directory
  inventory remains the conservative input baseline.
- Complete worker output goes into dated logs.
- Optical nightly reductions default to full-spectrum sky cross-correlation on
  the actual wavelength coverage, for science and standards. The correction
  must pass globally and in the same two of three disjoint sky regions before
  and after application. Isolated regional/line disagreements warn; broader
  disagreement retains review counts. Explicit reviewed policies still replay.
  Weak standard sky retains the arc grid and a warning, never a science shift.

## Dated outputs

Open **`runs/2026-10-28/efospec/index.html`**.

**Reduction Overview** opens with the observing log and groups saved plots by
target. Use **Jump to target** or follow an exposure or redshift link in the log.
The top bar filters the same cards across the night.

- **Extraction** shows each spectrum or count product with its trace and spatial profile.
- **2D host search** shows the independent line search and saved follow-up checks.
- **Acquisition** shows the field images. Expand the details for coordinates and catalogues.
- **QC** shows traces, profiles, masks and available source checks.
- **Light curves** shows one saved plot per target when available.

Return to **Reduction Overview** for the issues, calibrations, archive and export
tools. Warnings stay beside the relevant products. Expand **Reduction Log** for
the full notes. Without JavaScript the original sections remain readable.

Use this main nightly HTML for status and issues. Do not generate separate
diagnostic HTML pages unless explicitly requested. Show diagnostic plots directly
in the conversation for aperture/background review; retain their data and
provenance in dated QC folders. Later retry notes must be hash-bound to the
selected parent reduction and raw exposure before appearing in the main report.

The opening page embeds lightweight figure previews, so figures also work
in HTML viewers without access to neighbouring files. Full-resolution figures
and scientific products remain unchanged. Each **Save figure** button includes
the original image bytes and works without sibling files, including in the
enlarged-image view. Other downloads use the sibling
`report-assets/` folder: open the report in Chrome or Safari with that folder
alongside to download files. For a single-file offline copy including downloads,
use `index-portable.html`, also linked from the footer. It can exceed 100 MB;
open it in a browser rather than a chat file preview.
Both versions are written by the same renderer without re-extracting spectra.

For links opened inside T3, use the returned `viewer_path` (`NightlyLog-YYYY-MM-DDTHH-MM-SS.ffffffZ.html`).
Each regeneration creates a fresh UTC timestamped copy, even if its content is
unchanged. `index.html` remains the latest entry point. Earlier timestamped and
historical hash-named copies remain untouched. The timestamp is generation time;
the parent date remains the observing night.
This identical copy stays beside `report-assets/` and is never overwritten.
Rebuilding `index.html` can invalidate T3's cached file-identity URL; a new report
gets a new viewer filename, while existing viewer links keep working.

Spatial-profile figures show only the data before subtraction and the saved
PypeIt sky model in three vertically stacked wavelength bins. Successful and
failed-review profiles share their renderer, colours, fonts and layout. Failed
reviews show only validated candidates or an explicitly selected aperture.
Every failed or unsupported exposure retains three diagnostic slots: extracted
spectrum, paired before/after detector views, and spatial profile. Unavailable
spectra and sky subtraction are explicitly empty. If calibration fails before
a wavelength map exists, profiles use three detector-row intervals in raw ADU,
with raw-pixel coordinates and no invented trace or sky model. Retained counts
appear once with their failure notice, rather than as a second empty exposure.
Visible apertures are numbered consecutively from left to right: a single
retained aperture is always C1. The original candidate identifiers, selection
and evidence remain unchanged in provenance, with an explicit display-label map.
An absent sky fit is explicitly labelled and
never replaced with a zero-valued model curve. The curves use identical native
pixels, with linear electron units. The spatial degree comes from the saved
fit; no new polynomial is fitted to the sums. Model curves stop at the common
background-band envelope rather than displaying unsupported extrapolation. The
figures carry no explanatory paragraphs or per-panel scale annotations: the
summation rule, display limits and excluded columns stay in the saved
diagnostics and the report caption.
The y-axis follows each panel's local profile range, with 15% headroom above
the retained peak. Positive backgrounds keep a positive lower limit; a
background median within three robust scatter estimates of zero gets negative
space. Real negative values remain visible. Legends use `Observed Data` and
`Background Sampling`; the panel heading is `Before Subtraction: Observed data
and fitted background` when a saved model is available.
Use `scripts/preview_spectrum_style.py --run RUN --profiles-only` to refresh
profiles without recomputing spectra. For a separate comparison plot directory,
add `--plot-directory DIRECTORY` and `--target NAME` as needed. Previous profile
figures and their record are archived; refreshed figure hashes remain verifiable.

The per-source 2D card shows both sky-subtraction stages on one wavelength axis,
above and below, so the fitted sky can be judged against its residual.

Recovery-QC spatial profiles exclude the outermost three unprotected columns on
each side from the limit estimate. Slit-boundary columns have no fitted
background and run an order of magnitude above the sources, and the spike rule
deliberately never masks a run touching the array end. Those samples remain
plotted; only the viewport changes. Protected candidate and aperture columns are
never dropped, and `profile-display.json` records the margin.

Acquisition image displays use `RdBu_r` with an ADU colourbar; spectral 2D and raw spectral detector
images use grayscale (`gray_r`). Redshift-evidence cut-outs use `RdBu_r` about
the clipped median of each panel, so line emission above the local background
reads red and absorption or over-subtraction reads blue. All retain the arcsinh
stretch. The 2D spectral panels take their noise width from the sky-sampling
bands as before, but their upper limit from the 99.5th data percentile: a
sky-subtracted trace sits hundreds of background sigma above zero, and the
earlier five-sigma limit saturated it so only noise texture stayed visible. Three-sigma
clipping (median/MAD, up to five iterations) estimates the
colour scale only: all finite image samples remain in the display and numerical
products are untouched. Residual scales are symmetric about zero; raw/acquisition
scales about the clipped median, with limits at five robust sigma and a one-sigma
arcsinh width. Acquisition full/zoom views share one normalization. A thin black
outline on each full image marks the exact displayed bounds of the right-hand zoom.
Implementation references: [Astropy sigma clipping](https://docs.astropy.org/en/stable/api/astropy.stats.sigma_clip.html)
and [Matplotlib invertible colour normalization](https://matplotlib.org/stable/api/_as_gen/matplotlib.colors.FuncNorm.html).
Per-date `report-assets/sky-model-arcsinh-verification.json` records unchanged
inputs; prior plots are retained under each run's `archive/before-sky-model-arcsinh/`.

```text
runs/2026-10-28/efospec/nightly/<processing-UTC>-<unique-id>/
  observing-log.csv
  observing-log.json
  night.json
  index.html
  logs/2026-10-28-workflow.log
  logs/2026-10-28-reduction.log
  logs/2026-10-28-report.log
  reduction/                 # run.json, spectra, plots, nightly report
  QC/<raw-exposure>/         # candidate images and recipes
```

- Every log/all-stages invocation creates a new processing revision.
- `current.json` selects the revision used by separate reduction/report steps.
- Repeating extraction in an existing revision is rejected; start with `log` again.
- The report can be regenerated without re-extraction.
- Every new nightly HTML retains unchanged earlier spectra from the same observing night in the main observing log and Spectra section, with FITS/ASCII downloads, saved plots, original warnings and revision provenance. Target-only runs replace only attempted exposures; a newer failure is not hidden by an older success. Reuse checks raw identity and product checksums without modifying the saved products. `report-products.json` records the displayed selection, including adopted manual/provisional products, for subsequent reports.
- Display flux-calibrated products in the regular source cards, sorted AT, SN, then other sources, including those stored under `rescue/`. Keep wavelength/provisional warnings in red beside each spectrum; do not create a separate “Provisional rescue spectra” section. Earlier counts and failed attempts remain available as superseded evidence.
- Raw files and accepted products remain unchanged.
- Spectrum notes appear as deduplicated bullets in a collapsed **Reduction Log**.
  Only short issue/warning notices remain open beside the spectrum. Retained
  products keep their provenance in saved records without a per-card revision caption.

The enlarged figure viewer offers **Save figure**, downloading the original saved image.
The browser controls the destination (normally Downloads). The science-download
section is labelled **Science Products (for TNS uploads)** and appears at the
bottom of the nightly log, after **Reduction Archive**.

- The **Target** column offers an AT/SN name selector for recognised transient
  designations. Choose the prefix after reviewing the classification; the numeric
  year and letter designation stay unchanged. No TNS registration is performed.
- Changed delivery names require a **Name reviewer** and **Classification reference
  or review note** when preparing tarballs. FITS/ASCII filenames, FITS target
  headers and upload-table names use the selection. Exported FITS retain the
  original name and review provenance; saved reduction products and plot labels
  remain unchanged.
- Name choices and review notes persist in browser storage for that observing
  night. Storage failure is reported visibly; then choices last only for the open
  page. **Reset delivery defaults** restores the original names. Public/private
  selections and the review checkbox are not restored automatically.

### Copy a Slack handover and match images

The **Science Products → Slack handover** panel prepares `ePESSTO+ DATE Summary!`
and an aligned `Name / Type / z / Phase / Survey` table inside a Slack code block.
Edit the reviewed type, redshift (including its source), phase and survey; select
the targets to include, then click **Copy Slack summary**. Column widths follow
the entered text. Template details and reduction notes are not appended.

- Fetch the TNS discovery date and credited discovering survey explicitly with
  `python scripts/fetch_tns_discovery.py 2026-12-03`, using the existing
  `TNS_API_KEY`, `TNS_BOT_ID` and `TNS_BOT_NAME` environment variables. Rebuild
  the report afterward. Immutable responses live under that night's
  `classifications/discovery/`; the renderer reads the checksum-verified
  `discovery-current.json` selection offline. Survey uses `discovery_data_source`,
  not the reporting group, alias order or a later follow-up survey. Discovery
  dates appear beside the editing fields; they do not supply a light-curve phase.
- Optional reviewed defaults in `classifications/slack-summary.json` are bound
  to the displayed spectrum selection. A changed selection withholds those
  defaults for renewed review. Selecting a saved template attachment never
  changes the reviewed Type, z or Phase fields.

- Results come from saved Spectypus reports below the same night's
  `efospec/classifications/` or explicitly connected external campaigns. A combined
  campaign directly in `classifications/` supersedes earlier split campaigns in
  the log; their files remain preserved. Use
  `spectypus night runs/2026-12-03/efospec --output runs/2026-12-03/efospec/classifications`
  for the whole displayed selection.
  Source and reduction hashes must match the spectra
  currently displayed; current-attempt records and saved image hashes are checked.
  Missing, stale or changed evidence remains unavailable with a visible reason.
- Connect an existing campaign while rebuilding one night's report:
  `python -m efospec.epoch_report 2026-10-28 --spectypus-campaign /path/to/saved/2026-10-28`.
  The connection is recorded in that night's `classifications/sources.json`;
  later report-only builds reread it without fitting or modifying Spectypus files.
  Both the published nested `staging.source_sha256` / `efosc_manifest_sha256`
  fields and the older flat provenance fields are checked; conflicting values fail.
- **Spectypus classification logs** links checksum-verified copies of the full
  saved logs in `spectypus-reports/`. These may contain earlier spectra; only
  current, verified fits enter the handover. Keep that folder beside downloaded
  nightly HTML to use its full-log links offline.
- Initial nightly report generation registers a local refresh endpoint in
  `classifications/refresh.json`, including the EFOSpec interpreter and displayed
  reduction identity. After `spectypus night`, `run`, or `summarize` finishes,
  Spectypus follows its EFOSpec input provenance and updates that endpoint.
  No manual campaign connection or HTML rebuild is needed for subsequent fits.
  Flat-folder inputs without EFOSpec provenance are not automatically connected.
- **Refresh Spectypus results** in a local nightly HTML reads the sibling
  `spectypus-refresh.js`, even from `file://`. Keep the HTML in its nightly folder.
  Detached copies can use **Import saved refresh file** with `spectypus-refresh.json`.
  A different night, changed spectra or changed selected reduction is rejected;
  rebuild the nightly log when the reduction itself changes.
- Refresh preserves the Slack introduction, Type, z, Phase, Survey, target inclusion and available match
  selections. A newly available single configuration defaults to its first saved
  result; multiple configurations still require a choice. Removed selections clear.
- Automatic synchronization is **local only** and never runs fits, regenerates
  scientific plots, rebuilds the HTML, commits or pushes. Hosted logs continue
  to fetch `spectypus-refresh.json` and change only through explicit publication.
  Spectypus reports an unavailable refresh separately from classification success.
- A single configuration starts with its top saved candidate or no-match status.
  Multiple spectra/configurations require an explicit choice. Candidate and
  below-threshold labels are retained; selecting a match does not adopt its class.
  Missing survey metadata and LC phase are not guessed. Fitted template phase, fitted redshift and
  fixed redshift remain distinct from LC phase and measured host redshift.
- **Copy image** pastes one selected plot as a PNG attachment. **Download PNG**
  is the fallback when the browser blocks image clipboard access. The saved
  full-resolution plot pixels, labels and axes are reused using Spectypus's
  recorded single-panel export layout; no fit or scientific plot is rerun.
- Copy the text first, then paste each desired image into Slack. Copying an image
  replaces the clipboard's text. For an unclassified object's spectrum, use
  **Save figure** in the existing Spectra section.
- Works offline; no Slack connection or automatic posting. Copy edits before
  closing or reloading. Existing reports gain these controls on a report-only
  rebuild of one explicitly named date.

## Independent redshift candidates

The nightly report stage attempts both catalogue and spectral-redshift workflows
by default, in fresh evidence directories. Missing acquisition frames, catalogue
services or astrometry do not skip the independent spectral attempt. Incomplete
analysis marks the report partial and appears in red, with details in
`host-review.json` and the dated host-review log. Only complete, provenance-checked
redshift runs are activated; these remain candidates, not confirmed host identities.
Standalone report rebuilding only renders saved evidence.

After reducing one night, run the automated 2D emission-line search and recorded
NED cross-match into a fresh QC revision:

```sh
python scripts/measure_host_redshifts.py 2026-10-28 \
  --output runs/2026-10-28/efospec/nightly/REVISION/QC/redshifts-NEW --update-report
```

The current accepted and rescue products are selected and hash-checked. The
observing table keeps NED and spectral redshifts separate, with catalogue methods,
candidate associations and provisional wavelength flags. No NED prior enters
the spectral fit. Missing or ambiguous line systems remain without an estimate;
this emission-line workflow does not cover absorption-only hosts. Measurements,
plots and input hashes remain in the revision; `QC/redshift-current.json` selects
the current results. An incompatible parent revision prevents activation.
See [the delivered method and validation record](../history/rescue-2026-11-09.md).

- Measures every selected science exposure once, including adopted manual recoveries; saves line fits, spatial checks and PDF/JPG evidence in the main nightly report.
- “No Host Lines Found” means the maximum unmasked, continuum-subtracted template S/N is below 3. Insufficient coverage, unidentified lines and ambiguous systems retain separate statuses.
- Candidate redshifts still require at least three consistent line groups at S/N ≥5 and spatial validation. Formal errors exclude calibration, background and resampling systematics; a line system does not confirm a host association.
- Plot titles omit wavelength-status subtitles; the saved measurement records retain wavelength checks and warnings. Original spectra are unchanged.

## Portable nightly log

- The date's `index.html` contains observations, spectra, issues, source QC,
  host/redshift evidence, background QC, calibrations and archive summaries.
- **Potential Host and Redshift** combines source QC, acquisition catalogue evidence and the exposure-matched 2D host-line plots. Catalogue summaries include a best-match redshift column and an independent 2D host-line row. Galaxy labels and markers use `xkcd:red`; SN labels and markers use `xkcd:dodger blue`. Spectral redshifts are quoted as `z ± error`, where the error is
  the larger of the inverse-variance fit error and the standard error of the
  group-to-group scatter over every consistent narrow emission-line group. It
  excludes wavelength, background and resampling systematics.
- The final section is **Reduction Archive**: retained reductions, folder locations,
  then **Download logs** (log files only). There is no separate Run record section
  or archive-calibration/status/revision caption beneath the date. Manifests and
  provenance remain saved on disk.
- `index.html` embeds its figure previews; downloads load from `report-assets/` offline.
  `index-portable.html` embeds them all and can be copied as one self-contained file.
- Figure enlargement and navigation stay within the page; existing PDF/JPG exports are preserved.
- `nightly/index.html` remains an entry to revision-specific records.
- Rebuild from saved results without re-extraction or new plots:

```sh
python -m efospec.epoch_report 2026-10-28
```

For explicitly selected targets, [bounded PypeIt background trials](../science/local-pypeit-background.md)
save their geometry checks, candidate recipes and new extraction revisions inside
the date's `QC/` folder. These trials do not replace `nightly/current.json`.

[Acquisition catalogue QC](../science/acquisition-catalogues.md) runs by default in the nightly report stage and solves acquisition
images locally and adds NED/AllWISE overlays to Source QC. SDSS matching is disabled;
galaxy markers and tables contain at most the 10 NED candidates nearest the
registered target by angular separation. Full query responses remain saved.
Its dated command
is separate from reduction; rebuilding the report uses only saved results.

## Retained results

- Target-only reruns retain saved 2D host-line diagnostics for unchanged earlier
  spectra. Parent reduction, input, diagnostic and figure hashes are verified;
  the current target's evidence takes precedence. An unsuccessful line search
  still displays its 2D diagnostic without claiming a redshift.

Latest-only cleanup, 16 November 2026:

- Keep the selected reduction for each observed date and its required replay,
  calibration and selected QC dependencies. Older paths cited below are historical.
- Dependency-only revision remnants carry `retained-dependency.json` and are
  omitted from Reduction Archive. Future completed revisions can appear there.
- Cleanup inventory and before/after verification:
  `runs/archive/repository-maintenance-20261127/development-evidence/archive/pre-consolidation-20261127/housekeeping-20261116/{cleanup,verification}.json`.

| Folder under `runs/DATE/efospec/` | Contents |
| --- | --- |
| `nightly/` | Current workflow and processing revisions |
| `QC/` | Retained manual source/background experiments |
| `calibrations/` | Retained masters and group selections |
| `archive/` | Earlier reductions, diagnostics, inventories and logs |
| `report-assets/` | Byte-identical figure/download payloads for the small opening page |

- Use the date's `index.html`/`README.md` when available, or `nightly/index.html`.
- Write new results inside dated revisions.
- Older compatibility links are read-only destinations for existing recipes/records.

## QC cleanup after the PypeIt 3 reruns

On 11 November 2026, the authorized cleanup removed 45 superseded generated QC
folders (4,994,157,498 bytes) across the two October nights. This includes early
daily-reduction trials, obsolete sky/background probes, redundant report backups
and the old single-engine overview plots. It does not remove pipeline validation
code or weaken rejection thresholds.

| Observing date | Removed folders | Removed files | Bytes removed | Retained files hash-verified |
| --- | ---: | ---: | ---: | ---: |
| 2026-10-28 | 28 | 1,517 | 984,363,405 | 3,652 |
| 2026-10-29 | 17 | 1,634 | 4,009,794,093 | 2,202 |

Each date has `archive/qc-cleanup-20261111/manifest.json`, containing the exact
removed-file inventory, sizes, historical documentation references, retained
dependencies and protected SHA-256 values. The scripts and original comparison
baseline hashes accompany it. Historical debugging notes retain their original
paths as provenance; a removed diagnostic is no longer an available output.

All nightly and rescue revisions, selected-source recipes, active catalogue and
redshift dependencies, current filtered/red count diagnostics, the PypeIt migration
benchmark and final `QC/pypeit3-overlay-20261110-v1/` comparisons remain. In
particular, catalogue parent records and backgrounds referenced by retained rescue
products are dependencies, even when their folder names look old. The current
reports, spectra, comparison baselines and retained QC files passed before/after
hash checks. Raw data and the preserved legacy checkout were outside deletion scope.

## Status and limits

- [Integrated reduction checks](../science/reduction-checks.md) now save sky-line fits,
  PypeIt correlation comparisons, calibration readiness and native 2D diagnostics.
  `--native-calibrations RUN` adds contemporary raw-master checks to the same
  dated invocation, with their own status and report section.

| Exit | Meaning |
| --- | --- |
| `0` | Requested stage complete; all three stages complete for a successful full run |
| `1` | Partial reduction or report/QC failures |
| `2` | Operational/input error |

- Reporting continues after partial reduction. For separate steps, run `report` even after exit `1`.
- `night.json` records stage outcomes; missing/incomplete workers cannot become successes.
- A per-date lock prevents concurrent operations. Inspect its PID before removing a stale `.running` lock.
- New revisions default to `--flux-calibration same-night`: native raw bias/flat/arc processing and contemporary responses. `--flux-calibration archive` explicitly replays the archived bridge. Existing revisions without a recorded policy retain archive replay. Policy changes require a new revision.
- Candidate QC prepares inspection materials; it does not identify or extract a target automatically.
- Recovery recipes remain bound to exposure/input hashes. A previous source's bands are never global defaults.

## GUI revisions and nightly publication

- **Save recipe** and **Extract new revision** create separate inspection products;
  neither replaces `nightly/current.json` nor automatically updates the daily log.
- `nightly/current.json` selects a workflow revision, not an individual GUI spectrum.
  Do not point it at a GUI extraction folder or copy a product over a nightly export.
- To use reviewed geometry in a new nightly reduction, prepare a `--reviewed-sources`
  JSON record using the contract in `src/efospec/reviewed_sources.py`: raw basename,
  raw SHA-256, exact OBJECT, absolute parent-run/recipe paths, recipe SHA-256 and
  explicit operator identification/background-review evidence. The native route
  currently accepts one manually selected source with a `pypeit_local` recipe in
  unchanged raw detector coordinates; arbitrary GUI recipes are not promotable.
- Run `efospec night DATE --reviewed-sources /absolute/path/reviewed-sources.json`.
  This creates and selects a new workflow revision, re-extracts on native calibrated
  pixels and regenerates the report. Review its failures and scientific status;
  selection is not scientific acceptance. Earlier revisions remain available.
- For a report refresh of the **already selected** revision, run
  `python -m efospec.epoch_report DATE`. This reads saved products and does not
  re-extract, change selection, or import standalone GUI revisions.

## Optional IRAF comparison

- `efospec night DATE --iraf-comparison` enables a read-only comparison after
  reduction. Add `--stage report` to compare an existing selected reduction.
- Search is recursive within `runs/DATE/pyraf/` and, for historical comparisons, `data/DATE/`. Only header-identified PESSTO/IRAF
  flux-calibrated FITS multispectra (`FILETYPE=22208`) are considered. Counts,
  2D images, ASCII files and ZIP archives are not treated as flux spectra.
- Match a unique raw exposure using provenance plus OBJECT, setup, exposure time
  and observation time. Without raw identifiers, all metadata must still identify
  one exposure. Byte-identical files are deduplicated with aliases retained;
  distinct reductions are compared separately. Combined or ambiguous exposures
  require review and are not silently paired.
- Preserve delivered linear wavelength grids, physical flux units and native
  validity masks. No shift, normalization, interpolation or science acceptance
  decision is made. IRAF wavelength medium/frame omissions remain explicit.
- Results, input hashes and PDF/JPG overlays live in new revision-local
  `iraf-comparison/<processing-id>/` folders. Its `current.json` selects the
  comparison for that workflow revision; the report rejects stale parent hashes.
- The existing renderer adds an **IRAF comparison** tab and a separate linked
  `iraf-comparison.html` (with `iraf-comparison-portable.html` for single-file export).
  The main nightly spectrum panels show PypeIt only. Comparison y-limits include
  both spectra; explicitly requested legacy spectrum panels also include the
  native uncertainty band. Missing native products
  and unsupported comparisons stay visible. A failed comparison makes the report
  stage partial without changing reduction products or its scientific checks.

## Reviewed targets and targeted reruns

- `--target SN2026ayt` selects that exact FITS `OBJECT`; the same-night route also includes matching standard exposures needed for calibration. Successful exposures are retained by default; add `--rerun-all` to deliberately redo this selection.
  The nightly log states this scope; other exposures remain visible as outside
  the selection. Earlier full-night reductions remain in the archive.
- `--reviewed-sources FILE.json` records explicit visual identifications and
  exposure-specific bounded PypeIt recipes. The selection file is copied and
  hashed inside the revision. Each entry identifies the raw basename/hash,
  object, parent run, recipe path/hash, candidate number and operator evidence.
- The recipe's original input hashes are verified. Fresh raw electrons, detector
  window and wavelength map must match the reviewed parent exactly before the
  source geometry can be reused. The sky fit and extraction are recomputed.
  A mismatch fails explicitly; identification is never transferred by name alone.
- Successful reviewed targets retain their original candidate IDs in Source QC,
  with new residual images and summed background-subtracted profiles. Visual
  identification remains distinct from automatic astrometric identification.
- Confirmed choices take precedence: SN2026ayt C2 and SN2026aadx C3. Otherwise
  choose the strongest positive PypeIt peak with detection S/N >=5 inside the
  existing +/-15-pixel central window; ties or missing detections remain explicit
  failures. This geometry rule alone does not confirm target identity.
  The nightly spectrum card flags an automatic trace more than five spatial
  pixels from the expected centre when another validated positive peak lies
  within five pixels. The warning uses each exposure's trimmed coordinates.
  Inspect the acquisition and both traces before adopting a different source.
- An `operator_background` review permits an exposure-specific bounded recipe
  without promoting its nominal source identity to visually confirmed status.
  Local fits allow up to 100 rejection iterations while retaining the same
  clipping, convergence and two-sided support gates.
- AT/SN targets appear first in observation tables and spectrum/QC sections,
  grouped by target and time. Sorting never changes header-based frame roles.

## Recorded verification

- Night **2026-10-28**: observing log/report complete; reduction explicitly partial.
- Candidate QC generated for that date; the next epoch was not started.
- All **193** raw hashes unchanged; report links and 300-dpi PDF/JPG pairs checked.
- Original workflow validation: **174 tests passed, 90.69% coverage**; wheel build passed.
- Evidence: the dated `nightly/current.json`, its revision's `verification.json`, and `runs/epoch-workflow-full-tests.log`.
- [Current desktop validation](../history/validation-desktop-2026-11.md) · [Desktop guide](desktop.md).

## Contemporary daily standards

- Implementation and limits: [daily response calibration](../science/daily-standard-calibration.md).
- Same observing night and identical grism/filter/slit/binning/readout are required.
  Among successful fits, choose the nearest observation in MJD; ties fail explicitly.
- Standards and science use the same native raw processing and bounded extraction.
  By default, science requires both sky anchors and the independent 6363 Å check.
  An explicitly requested native manual replay can use `background-extract
  --native-flux --sky-validation two-anchor`: 5577/6300 must retain their quality,
  agreement (3 Å), and shift (20 Å) gates; 6363 remains a measured diagnostic.
  The policy is recorded in new manifests/FITS/ASCII and respected by report,
  telluric and redshift validation. Earlier products are never relabelled. Short standards
  remain labelled arc-only; their wavelength status accompanies the applied response.
- Missing/failed standards never trigger an archived-response fallback. Counts from
  a successfully extracted standard survive a response-fit failure.
- New nightly reductions include Gr11/Gr13 Free/GG495 and Gr16/OG530 native
  routes. Counts survive response failures; Gr16 retains counts and response
  diagnostics pending independent red-wavelength/flexure validation. Remaining
  checks appear per exposure in the CLI, Qt Source review and nightly log.
  No filtered response substitutes for Free. See [integration details](../science/daily-standard-calibration.md#nightly-integration-12-november-2026).
- Archive-grid reviewed recipes fail explicitly in the native route: they require
  new native geometry review, including previously identified C2/C3 sources.
- The Calibration section shows actual standard exposures, response downloads and
  the number of held-out transfers. Absolute flux accuracy remains unvalidated.

## Output layout

On historical nights EFOSpec results and HTML live below `runs/DATE/efospec/`; IRAF attempts live
below `runs/DATE/pyraf/iraf-full-NN/`. Raw archives remain in `data/DATE/`.
The EFOSpec current pointer is `runs/DATE/efospec/nightly/current.json`, and the
main report is `runs/DATE/efospec/index.html`. The former `efosc/` output folders were renamed to
`efospec/`; read-only compatibility links at `efosc/` preserve saved absolute
paths and historical links. Product files,
manifests and aperture databases are unchanged. Keep those compatibility
links while saved revisions reference them; do not move individual products.

IRAF preparation now writes to `pyraf/`, with `pessto/` retained only as a
compatibility shortcut where older records require it. `nightly` means saved
processing revisions; `QC` means quality-control diagnostics. Both belong under
their pipeline directory. See the [folder map](../repository-layout.md#night-folders-and-compatibility-shortcuts)
for the migrated October dependencies and preserved November pointer.


## Clean restart after a corrupt reduction

From the EFOSpec project directory, close desktop reduction workers and stop any
running pipeline jobs. Preview one date, then archive its PypeIt outputs:

```bash
conda activate efospec
# Show which PypeIt outputs would be moved, without changing any files.
python scripts/cleanup_epoch.py 2024-11-14
# Move all PypeIt outputs for this date into a recovery folder, preserving raw data and IRAF reductions.
python scripts/cleanup_epoch.py 2024-11-14 --apply
# Start a fresh reduction for this date using the original raw data.
python scripts/reduce_epoch.py 2024-11-14
```

- Equivalent command: `efospec cleanup-night 2024-11-14 [--apply]`.
- Scope: **all** of `runs/DATE/efospec/`, including revisions, calibrations,
  QC, reports and delivery copies. Raw `data/DATE/`, IRAF `pessto/`, earlier
  archives and other dates remain unchanged. Historical outputs outside
  `efospec/` are not included.
- Default is a read-only preview. `--apply` moves the folder to the printed
  `runs/DATE/archive/cleanup-TIMESTAMP-ID/efospec/` path; it does not delete it
  or reclaim disk space. `cleanup.json` records the original and recovery paths.
- An existing nightly lock blocks cleanup. After a crashed job, add
  `--clear-stale-lock` only when its recorded PID no longer exists. Malformed
  locks require manual inspection; live processes are never overridden.
- Recovery copies retain their original absolute-path references. To restore,
  stop workers, archive any replacement run with this command, then move the
  saved `efospec/` folder back to the original location printed in `cleanup.json`.
  Do not open archived manifests against a replacement run at the old location.
- Use `--project-root /path/to/EFOSpec` when invoking cleanup from elsewhere.

See [Pipeline progress and spectral diagnostics](pipeline-diagnostics.md) for saved terminal logs, atmospheric wavelength checks, cosmic-ray evidence and manual downloads.
