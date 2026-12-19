# EFOSpec nightly outputs and selective reruns

**Approved design · 2026-12-19**. See the [implementation plan](2026-12-19-nightly-output-plan.md).
The [current layout](../repository-layout.md)
and [epoch workflow](../guides/epoch-workflow.md) remain in effect until rollout.

An observer should be able to open one log, collect all current spectra with
one file pattern and find the checks for a questionable exposure. A reducer
should be able to repeat one step and recover the earlier version.

## Agreed layout

One observing date per invocation. Use the date directly under `runs/`.
Keep each science directory and each QC category flat, including nights with
many targets. The example uses the time the HTML was compiled.

```text
runs/2026-10-29/
├── NightlyLog_2026-12-19T13-46-56.html
├── extraction/
├── wavelength_calib/
├── flux_calib/
├── host_search_2Dspec/
├── acquisition_NEDCrossmatch/
├── QC/
│   ├── calibrations/
│   ├── diagnostics/
│   ├── pypeit/
│   ├── recipes/
│   ├── logs/
│   └── metadata/
└── history/
    ├── CHANGELOG.md
    └── 2026-12-19T13-46-56.000000Z/
```

| Location | What belongs there |
| --- | --- |
| `extraction/` | Current FITS and ASCII spectra, spectrum, trace and profile plots |
| `wavelength_calib/` | Wavelength solutions, line identifications, residuals and sky checks |
| `flux_calib/` | Standard reference data, fitted response curves and transfer checks |
| `host_search_2Dspec/` | Host-search spectra, spatial and line diagnostics, redshift measurements |
| `acquisition_NEDCrossmatch/` | Acquisition images, slit overlays, positions and catalogue matches |
| `QC/` | Master frames, masks, internal checks, native arrays, counts-only trials, settings and logs by category |
| `history/` | Immutable reports, superseded files and records of each attempt |

Preserve legacy science filenames and exposure identifiers. Include the
target, date, setup and exposure where applicable. Use the existing exposure
sequence for repeated setups. Qualify generic working names such as
`response.fits` by setup and exposure when collecting them into flat folders.
Record the original name and association. Detect collisions before publication.
Never replace a different exposure because it has the same target name.

**Proposed bulk selection.** Put current science and standard spectra that
pass the existing delivery checks in `extraction/`. Keep provisional and
counts-only files in `QC/diagnostics/` with their original filenames and
recorded status. Show adopted provisional flux spectra in the usual source
cards with red warnings and individual downloads. Selecting a recovery
alone never upgrades it. Apply the existing scientific review requirements
for [external delivery](../guides/wiserep-delivery.md).

## Approaches

- **Flat folders selected.** They support bulk opening and sharing. Per-target
  directories reduce filename length but make the observer traverse folders.
- **Visible QC selected.** Operators can inspect intermediate data in the
  same night. Hidden storage makes troubleshooting harder. A separate working
  tree complicates moving a night. Automatic deletion loses replay evidence.
- **Hybrid reruns selected.** Repeating every step wastes independent results.
  Manual refresh alone leaves related files out of date. Recompute affected
  automatic steps, preserve independent work and flag decisions for review.

## Proposed rules for hybrid reruns

Track the actual inputs to each result by exposure, selected recipe, shared
calibration, settings, versions and file checksums. Follow changed inputs
through all affected steps, including shared calibrations across targets.
The scope is one night. A new report timestamp alone changes no science.

### What starts a rerun

- Preserve the [incremental defaults](../guides/epoch-workflow.md). New
  exposures, improved standards or software changes alone leave previous
  verified successes attached to their original inputs. Retry missing and
  unsuccessful work under the current eligibility rules.
- A targeted rerun applies to the selected exposures. If it needs a new
  standard, keep the old response version for exposures outside the selection.
  An explicit shared calibration replacement instead lists every affected
  exposure before execution and refreshes the matching dependents below.
- Support explicit step selection from the CLI by exposure or shared
  calibration. Retain the desktop's existing extraction, selection and review
  actions using the same dependency rules. Additional calibration controls in
  the desktop app are outside this first release.

### What changes

| Change | Refresh automatically | Keep or flag |
| --- | --- | --- |
| Science aperture or background | Extract that exposure, propagate errors and masks, apply its valid response, update plots and files | Keep unchanged arc, standard and acquisition results. Recheck host inputs as below. |
| Wavelength solution | Update every linked wavelength grid, sky checks and dependent extractions, responses and line measurements | Keep other setups. Flag any reviewed choice that no longer applies. |
| Standard extraction or response | Rebuild affected response and recalibrate every exposure using it | Retain unchanged counts, trace fits and independent images. Never substitute another standard silently. |
| 2D host search | Refresh the requested line measurements, figures and dependent summaries | Keep independent spectra and catalogue data. Flag adopted redshifts if evidence changes. |
| Acquisition registration or NED match | Refresh the requested overlay, matches and any dependent automatic association checks | Preserve independent spectral fits. Flag changed host associations for review. |
| HTML refresh only | Rebuild the log from verified saved results | Preserve reduction times, raw data, recipes and science products. No new fits or queries. |

For example, changing the aperture of SN2026aadx leaves the acquisition image
and NED query intact. Reuse an independent host search only if its recorded
inputs still match. If it consumed the changed spectrum, pixel arrays or trace
position, repeat the dependent automatic analysis. Keep a reviewed host
choice in history and request review if its supporting evidence changed.

- Use the existing Python/PypeIt engine and [scientific policies](../science/pipeline-stages.md).
  Retain reviewed choices when valid. Never turn a diagnostic into a validated
  product, change calibration policy or launch external classification on a rerun.
- Reuse verified saved queries. New network queries require the relevant
  retrieval step. Flag unavailable inputs and uncertain dependencies. Preserve
  previous classifications, manual selections and exports as historical when
  their inputs change. Exclude stale results from current downloads and delivery.
- A new attempt supersedes the older result for the attempted step and exposure,
  even on failure. Show the failure in red. Withhold affected downstream products
  until resolved. Keep all unaffected products, plots, warnings and original
  revision information. An optional host failure leaves a valid spectrum available.
- A desktop trial stays separate until selected. Metadata edits alone never
  start reduction. Keep the nightly report read-only for reduction operations.

## Proposed publication and history

1. Capture the selected inputs and current revision for one date. Check raw
   identity, product checksums and associations before reuse. Record the attempt
   and stage changes separately. Prevent simultaneous writers for that night.
2. After an attempt settles, assemble one coherent view including partial
   successes and failures. Rebuild the [nightly log](../guides/epoch-workflow.md)
   once, retaining the observing log, plot filters, warnings and downloads.
3. Use a single self-contained HTML in the date folder so the same file opens
   offline and still works after archiving. Use UTC for all filenames. Append
   fractional seconds on collisions. Show reduction time separately from report
   generation time. Preserve original times for untouched exposures.
4. Keep an immutable `NightlyLog-YYYY-MM-DDTHH-MM-SS.ffffffZ.html` snapshot
   in the matching history revision. Store superseded files by category, with
   an exact inventory of unchanged files for reconstructing that version. A
   report-only refresh creates a new log snapshot without copying science data.
5. Append a short changelog entry with UTC time, step, exposure or shared setup,
   reason, affected targets, outcome and report link. Verify historical links
   and downloads against their original bytes. History provides inspection
   and retrieval. To use an old recipe again, replay it as a new checked
   revision. Publish current files and the
   report together. Keep the last complete publication recoverable if writing
   fails. Record interrupted attempts and surface them before resuming.

## Compatibility and scope

- **Proposed first release** — apply the layout and selective reruns to new
  nights. Existing `efospec/` nights retain today's workflow for reductions
  and report refreshes, their paths, immutable reports, saved selections and
  `index.html` entry points. Read both layouts. Never write through an old
  date-root `QC/` or `nightly/` shortcut. Any historical migration is a
  separate, explicitly requested operation with verification and rollback.
- For new nights, resolve the latest log from a record in `QC/metadata/`.
  Keep stable `index.html` links for publication and legacy consumers through
  a compatibility export. Update CLI, Qt, report tools, Spectypus integration
  and delivery readers together before changing the default path. Retain
  separate PyRAF work under `runs/DATE/pyraf/` when present.
- No cleanup of raw data, accepted products, existing histories, `trunk/`,
  source scripts or environments. Repository housekeeping is a separate task.
  Preserve existing scientific and export formats, including 2D attachments
  where required. No uploads or automatic publication.
- Builder choices include record format, transaction mechanism, temporary
  worker paths and storage deduplication. Keep working trees out of the
  observer's folders and all generated files under `runs/`.

## Acceptance checks

- Exercise a fresh night and a historical night separately. Confirm the
  expected flat paths, no filename collisions and one obvious current log.
- Change one aperture and one shared standard in separate trials. Verify the
  precise affected exposures and byte-identical independent products. Check
  that a targeted rerun never silently expands into a night-wide recalibration.
- Exercise failed extraction, unavailable catalogue, changed host inputs,
  manual review, interrupted writes and a report-only rebuild. Verify that
  no stale spectrum is offered as current and older reports still open offline.
- Verify downloads, plot filtering, desktop and mobile layouts, CLI and Qt
  selection, classification links and delivery against the same revision.
