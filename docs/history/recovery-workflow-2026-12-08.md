# Native recovery workflow validation — 2026-12-08

Observing night: **2026-12-07**. Parent reduction: `runs/2026-12-07/efospec/nightly/20261208T090555Z-18d4af/reduction`.

- `recover-exposure` replayed AT2026alfk's explicit nearby bands with spatial degrees 1 and 2 in a new revision. Both produced eligible flux spectra; linear/quadratic common-held-out scores were 1.974103 and 2.030634. Trial 001 (linear) was recommended, not automatically selected.
- The quadratic spectrum differed from the recommended linear spectrum by a median 1.21% in the command's common 100 Å bins. The earlier dated diagnostic used a narrower 4000–8500 Å comparison interval; its reported 1.12% used different support. Neither statistic includes background-model covariance or establishes host subtraction accuracy.
- `recover-calibration` rebuilt the failed Gr11/Free/slit1.5 group using the verified 2026-12-03 native template. The current arc supplied 15 reference lines, with fit RMS 0.117571 pixel, held-out RMS 0.158928 pixel and maximum held-out residual 0.334160 pixel. No acceptance gate was changed.
- `check-standard-transfer` reproduced Feige110 and L745a continuum scale ratios of 1.772451 and 0.565088 using the other standard. These disagree substantially in absolute flux. The check did not rescale products or promote their validation status.
- Native template recovery still creates the existing labelled arc diagnostic in PDF and 300-dpi JPG. Background trials reuse the established extraction engine and plotting workflow.

Evidence directories, all under the selected revision's `QC/`:

- `recovery-command-validation-20261208/`
- `arc-template-command-validation-20261208/`
- `standard-transfer-command-validation-20261208/`
- `standard-transfer-command-validation-20261208-v2/` (final same-night and input-hash checks)

The existing nightly selection was not replaced by these validation runs. Automated regression checks cover bounded trial grids, failed-extraction retention, recommendation eligibility, common-support flux comparisons, changed-product rejection, preservation of earlier selections, template setup/provenance checks, and refusal to count self-calibration as cross-standard validation. See [usage](../guides/recovery-workflow.md) for the delivered interface.

## Automatic fallback and descriptive command names

The initial commands above were manual tools. The pipeline now also retries eligible background failures during normal nightly reduction. Canonical names are `compare-background-extractions`, `use-extraction-in-report`, `refit-arc-from-template`, and `check-standard-flux-scale`; the original names remain aliases.

- A failed final automatic background selector triggers a nearest-band linear/quadratic comparison with the same source aperture and neighbour exclusions. Unsupported two-sided geometry still fails; it is not repaired by removing guards.
- If nightly source/background extraction remains unsuccessful, a previously selected recipe for that exact raw exposure and setup can be replayed once. This requires unchanged selected files and fresh positive-source evidence. Current wavelength and same-night response checks remain in force.
- A fresh `reduce_daily` invocation for **2026-12-07**, targeting AT2026alfk and AT2026aifq, included four matching standards. The standards completed without background retries. Both targets exhausted their default geometry/window attempts, automatically found their selected reviewed recipes, and completed flux export. Final status: `complete`, six flux products, no unresolved errors. The original background failures remain in per-exposure `automatic-recovery.json` and `background-retry.json` records.
- Validation output: `runs/2026-12-07/efospec/nightly/automatic-background-20261208T155851Z/reduction`. Driver and execution transcript: `runs/2026-12-07/efospec/diagnostics/automatic-background-20261208/`. No nightly current pointer, published report, old selected product or raw input was replaced. This validation directory has no nightly publication state.
- Regression checks include unchanged successful defaults, background retries with common holdouts, retained neighbour guards, recipe conflicts and tampering, rejected fresh source evidence, wavelength failures, explicit recipe precedence, command aliases, and visible report warnings. Photon-level daily tests retain their flux-scale checks. Recovery remains experimental; it does not establish source identity, host deblending or absolute flux accuracy.
