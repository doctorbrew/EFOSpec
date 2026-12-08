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
