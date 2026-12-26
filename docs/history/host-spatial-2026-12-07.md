# AT2026aifq spatial and aperture review — 2026-12-07

- Delivered: revised neighbouring-line masks, two-sided continuum checks,
  native-pixel spatial sums with continuum covariance, and explicit missing-data
  flags. The misleading Gaussian-centre labels are removed.
- Delivered: 14 aperture/background cases with joint line fits and a requested
  1000 noise refits per line group (rejected models are recorded), continuum and broad-base alternatives,
  profile limits, aperture-position trials and hypothetical Balmer-absorption
  sensitivity. The nominal boxcar exactly reproduces the saved native counts and
  errors on all 838 complete shared rows for both background revisions.
- Complete matched apertures: offsets −8, 0, +8 pixels, radius 3. The initially
  chosen −10-pixel and widest apertures have masked [O III] cores; those failed
  comparisons remain explicit. They were not filled or silently unmasked.
- Supported: extended nebular emission. H II-like excitation is consistent with
  the data, but nitrogen remains undetected and BPT allowed regions cross class
  boundaries. No secure abundance or galaxy-wide property is inferred.
- Unresolved: acquisition-to-spectral registration, measured stellar Balmer
  absorption, complete shared background/response covariance and host identity.
  The saved acquisition WCS is useful evidence, not proof of spectral registration.
- Preserved: raw data, original extraction/calibration products, earlier analysis
  and nightly report. This follow-up does not promote experimental validation status.

The following links refer to local, ignored run artifacts; these science products
are not included in the GitHub repository:

Assessment and figure links (local evidence `runs/2026-12-07/efospec/nightly/20261208T090555Z-18d4af/QC/host-spatial-revision-20261208T160314.949647Z/AT2026aifq/AT2026aifq_revised_assessment.md`),
complete line table (local evidence `runs/2026-12-07/efospec/nightly/20261208T090555Z-18d4af/QC/host-spatial-revision-20261208T160314.949647Z/AT2026aifq/line_measurements_complete.csv`),
verification (local evidence `runs/2026-12-07/efospec/nightly/20261208T090555Z-18d4af/QC/host-spatial-revision-20261208T160314.949647Z/AT2026aifq/verification.json`),
provenance (local evidence `runs/2026-12-07/efospec/nightly/20261208T090555Z-18d4af/QC/host-spatial-revision-20261208T160314.949647Z/AT2026aifq/provenance.json`).

The retained implementation is `src/efospec/host_spatial.py`; the target-specific
analysis and rendering commands are in the [host emission guide](../guides/host-emission-checks.md#spatial-continuum-and-aperture-audit).
The installed `host-galaxy-lines` skill was updated outside this checkout with
spatial/aperture guidance and an independent synthetic backend check. No skill
bundle or definition was copied into EFOSpec.
