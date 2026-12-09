# Confirmed redshifts from nightly HTML — 9 December 2026

- Added a numerical **Redshift z** column, source/reference fields, reviewer and
  confirmation to **Spectypus fitting choices**. Host kinds require the host
  name and explicit association confirmation. Measurement details retain optional
  uncertainty, method and reference frame without inferred conversions.
- Schema-2 selections bind each reviewed value to the displayed ASCII and
  reduction-manifest hashes. A new reduction leaves the old value as an
  unconfirmed draft. Fit/skip choices remain persistent across reductions.
- Spectypus honors confirmed values in new plans. `--mode auto` runs fixed-z
  only for known z; blank HTML z retains separately supplied accepted metadata
  or remains unknown. Conflicting inputs stop for reconciliation. Old fit/skip
  files remain readable, and completed fits retain their original inputs.
- Validation: 106 focused EFOSpec tests passed; Spectypus passed 369 tests with
  10 optional skips. A real browser-generated JSON file passed both readers and
  produced fixed-z plans for both engines at exactly the entered value, using
  synthetic spectra and mocked native fingerprints. No real classifier ran.
- Browser checks cover old-file loading, z=0, host confirmation, precision,
  clearing z, reconfirmation after edits, changed-source drafts, desktop/mobile
  layout and folder hash checks. Folder OS permissions were simulated; JSON
  downloads used actual offline Chromium.
- Refreshed only `runs/2026-12-08/efospec/index.html`, preserving timestamped
  reports: nine redshift controls, none confirmed. All 324 protected spectra
  and manifests and the current-revision pointer were unchanged. No real
  selection file was created. Unrelated ongoing EFOSpec work was preserved.
- Evidence: `runs/development/spectypus-redshift-20261209/contract/receipt.json`
  and `runs/development/spectypus-redshift-20261209/real-2026-12-08/`.

Current instructions: [fitting choices and redshifts](../guides/typing-metadata.md).

## 2026-12-09 — allow z-only nightly fit inputs

Removed the mandatory source/reference/reviewer/confirmation gate after user feedback.
Entering a finite nonnegative z is sufficient. Source and measurement notes remain
optional, with `kind: user_input` distinguishing a chosen parameter from confirmed
measurement evidence. Choices override other supplied redshifts, recording prior
values in the plan, and survive new reductions of the same object/night. Existing
reviewed measurement records remain readable with their original checks; resaving
through the updated HTML converts them to chosen inputs and retains prior evidence.
The desktop acceptance contract and immutable completed attempts are unchanged.

Reproduced z-only rejection in both browser and receiver before fixing it. The
complete Spectypus suite passed: 370 tests, 10 optional skips. EFOSpec's 12 fitting
control tests passed, including actual offline JSON downloads with no provenance,
optional details, clearing z, and folder saves after spectrum changes. Native OS
folder-picker permissions and real classifier searches were not exercised.

The requested 2026-12-08 report was rebuilt with nine z inputs and no confirmation
controls. All 333 protected science/manifests, the current reduction pointer and
any selection file remained unchanged. The open browser panel was updated while
preserving its inputs. EFOSpec fitting-control and epoch-report checks: 48 passed.
The additional Spectypus persistence/override regression passed after changing
both the synthetic spectrum and reduction manifest. Evidence: EFOSpec
`runs/development/spectypus-manual-z-20261209/real-2026-12-08/receipt.json`.
