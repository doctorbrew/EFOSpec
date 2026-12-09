# Persistent Spectypus fitting choices — 9 December 2026

- Delivered Fit checkboxes and optional skip reasons in **Spectypus fitting
  choices**, under the nightly observing log. Saving affects a separate selection
  document, not reduction products, redshift acceptance or job execution.
- Exact object names remain selected/skipped across later reductions of the same
  observing night. After a selection exists, unlisted/new names start unchecked.
- Offline folder saves validate the nightly context, reject stale-page edits,
  and preserve snapshots. JSON download/load is the fallback; downloaded files
  must be placed at the nightly root before Spectypus can apply them.
- Spectypus consumes the selection before numerical staging, TNS lookups and
  fitting, including direct revision inputs and provenance-bearing manifests.
  All-skipped is a successful zero-attempt run. Historical fits remain intact.
- Validation: 66 focused EFOSpec tests passed; Spectypus's suite passed 351 tests
  with 10 optional skips. Actual Chromium download/load and synthetic report
  regeneration were tested. Folder API tests simulated OS permissions; native
  picker interaction is not claimed. A browser-generated document passed both
  projects' readers.
- Refreshed only `runs/2026-12-08/efospec/index.html`, preserving its timestamped
  report copies. Eight object controls; no real selection saved; 207 protected
  spectra/manifests unchanged; no report warnings. The actual controls excerpt
  passed 1440/390-px checks without console errors or page overflow. No real
  reductions, classifiers, new science plots or catalogue queries ran.
- Evidence: `runs/development/spectypus-selection-20261209/`, especially
  `real-2026-12-08/receipt.json` and `browser-checks.json`.

Current instructions: [typing metadata and fitting choices](../guides/typing-metadata.md).
