# Repository migration · 27 November 2026

Unique development and deployment records are retained in
`runs/archive/repository-maintenance-20261127/`. The obsolete test environment,
rebuildable packages and two clean publication clones were removed. Both clone
heads matched their remote `gh-pages` branches; hosted reports are unchanged.

- October 28's formerly loose `QC/` and `nightly/` contents now live under
  `efospec/`. Its former `pessto/` directory is now `pyraf/`.
- November 10's older report bundle, assets and `nightly/` are retained under
  `efospec/archive/legacy-root/`. Its old pointer selects a different revision;
  it does not replace the current EFOSpec pointer.
- The 2024-11-14 and 2026-10-29 report/product trees now reside under `efospec/`.
  Their former paths remain compatibility shortcuts.
- November 26 already follows this layout. Its saved log attempt failed before
  reduction; that status and diagnostic evidence are retained.

File hashes and selected reports/pointers were preserved. The migration receipt
is `runs/archive/repository-maintenance-20261127/development-evidence/housekeeping/docs-layout-20261127/run-verification.json`.

Historical classifications under `data/` remain at their recorded paths. No
spectra were re-extracted during this cleanup. Per-night checksum receipts are
in `runs/archive/repository-maintenance-20261127/DATE/verification.json`.
