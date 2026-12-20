# Repository layout

**`runs/` is the only generated-output root.** Raw inputs remain in `data/`;
source code, documentation and environments are separate from generated results.
The code repository's default branch is `master`.

| Location | Purpose | Git |
| --- | --- | --- |
| `src/efospec/` | Active engine, desktop app and report code | Tracked |
| `src/epessto_plus/` | Compatibility imports for the former package name | Tracked |
| `scripts/` | Observing and reduction commands | Tracked |
| `scripts/validation/` | Checks for saved spectra, reports, desktop and IRAF workflows | Tracked |
| `scripts/case_studies/` | Target-specific analysis and figure scripts | Tracked |
| `configs/`, `tests/` | Configuration and automated tests | Tracked |
| `plot_style.py` | Shared plotting helper for the package and scripts | Tracked |
| `.github/` | Automated builds, tests and badge updates | Tracked |
| `.gitignore` | Excludes local data, products, caches and credentials | Tracked |
| `docs/` | Project documentation; explicit local exclusions apply | Mostly tracked |
| `docs/manual/` | Maintained manual content and figures | Tracked |
| `manual_pessto.html` | Standalone generated manual, an intentional published/package artifact | Tracked |
| `docs/references/pessto/` | External PDF manuals and retained supporting materials | Ignored |
| `trunk/` | Preserved PESSTO engine and reference calibrations | Tracked baseline |
| `data/DATE/` | Original observing inputs and downloaded calibrations | Ignored |
| `data/reference-deliveries/` | Supplied public/private delivery-format examples | Ignored |
| `runs/DATE/` | New nightly log, extraction, calibration, host and acquisition results, QC and history | Ignored |
| `runs/DATE/efospec/` | Historical reductions, revisions, spectra, plots, classifications and HTML | Ignored |
| `runs/DATE/pyraf/` | IRAF working copies, products and logs | Ignored |
| `runs/development/` | Native replay workspaces, build staging and verification evidence | Ignored |
| `runs/publication/` | Temporary publishing clones | Ignored |
| `runs/archive/` | Retained cleanup evidence and deployment receipts | Ignored |

## What to keep

**Keep `runs/development/engine-DATE/` together with its night.** It contains
the native reductions needed for report refreshes and reruns. Keep the
observing inputs, selected products and `history/` snapshots at their recorded
paths. Only remove staging copies after checking for unique files and live
references.

## Rules for new output

- Night-specific results go under the observing date, including delivery packages.
  Preserve revisions and the nightly report contract in the [epoch workflow](guides/epoch-workflow.md).
- Build deliverables go in `runs/development/build/`. CI test reports and metrics
  go in `runs/development/test-results/` and `runs/development/badge-data/`.
- Keep publication copies in `runs/publication/`; pushing code does not publish
  a local night. Published snapshots use `gh-pages`, as described in the
  [published index](../OUTPUTS_PIPELINE.md).
- Do not recreate top-level `outputs/`, `manuals_pessto/` or `wiserep_tns_upload/`.
  Their ignore rules remain as protection against accidental legacy writes.
- Software environments are not output: use the dedicated external EFOSpec
  environment or `.venv/` for development. Disposable tool caches and packaging
  intermediates can use their tool-standard ignored locations.

## Preserved dependencies and older records

`trunk` is an inherited folder name, not another Git branch or duplicate of the
active engine. CLI defaults, nightly setup, revision helpers and desktop
installation still use `trunk/src/ntt`. Keep this legacy baseline intact.

See the [November migration record](history/repository-layout-2026-11-27.md)
for earlier locations, retained evidence and verification receipts.

## Night folders and compatibility shortcuts

New nights use the [flat layout](guides/epoch-workflow.md#new-night-folders).
The following paths describe existing historical dates.

- `efospec/nightly/` contains processing revisions and `current.json`, which
  selects the revision used by the nightly log.
- `efospec/QC/` contains quality-control diagnostics and reviewed experiments.
  Revision-specific diagnostics can also live inside a nightly revision.
- `pyraf/` contains IRAF/PyRAF working copies and products. New `prepare_iraf.py`
  invocations use this name; the independent PESSTO checkout/environment and
  original product names are unchanged.

Old `efosc`, root `QC`/`nightly`, and `pessto` entries are **compatibility
shortcuts**, not additional copies. Saved manifests, aperture databases and
reports still reference those paths. Keep these aliases until their consumers
have an explicit migration; new work must use the canonical directories.
