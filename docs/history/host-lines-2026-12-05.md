# Near-trace emission review: 2026-12-05

- Parent reduction: `20261206T085856Z-62e75f`; all three science exposures use
  unchanged saved raw files, accepted spectra and diagnostic 2D arrays.
- Delivered follow-up: `runs/2026-12-05/efospec/QC/host-lines-near-trace-20261206/`.
  `measure.py` reproduces the measurements, aperture/background trials, tables
  and PDF plus 300-dpi JPG figures; `explore.py` supplies the count apertures.
- Rectified pre-background data are reconstructed from the saved diagnostic
  arrays. Bounded PypeIt B-spline background fits use 30 pixels on each side,
  spatial degree 1, with inner edges 30 pixels from the saved trace. Trials use
  inner edges 25/30/35 pixels and aperture radii 3/5/8/12 pixels. Incomplete
  apertures are masked rather than summed as though fully sampled.
- Local pixel-integrated Gaussian profiles plus linear spectral continua fit
  vacuum wavelengths. Main apertures: ±8 pixels for AT2026alij/SN2026afqt,
  ±5 for AT2026afdh. No catalogue/classifier redshift enters these fits.
- AT2026alij: [O III] doublet supports topocentric z≈0.05080; Hα is visible
  near the trace but overlaps the terrestrial B band and is excluded from z.
  Hβ has a partially masked line core. The automatic search lacked three accepted
  independent groups; that is not absence of visible emission.
- SN2026afqt: Hβ/[O III] support topocentric z≈0.05616. The original spatial
  test selected an [O III] peak about 18 pixels below the trace, inconsistent
  with its Hβ/[S II] peak cluster. Close-up panels retain both the near-trace
  signal and the extended structure. Hα/[N II] overlaps the B band; excluded
  from the diagnostic redshift average.
- AT2026afdh: Hβ/Hα support conditional topocentric z≈0.18678, with observed
  FWHM≈41/50 Å. Hγ is weak. Emission follows the transient continuum; a
  separate narrow host component is not established. Do not equate this
  Balmer-system redshift with a confirmed host measurement or infer an
  intrinsic velocity width from these observations alone.
- Formal uncertainties and aperture sensitivity are saved separately. Full
  wavelength, slit-illumination, B-spline and rectification covariance are not
  calibrated. No flux-calibrated host-line luminosities or deblending are claimed.
- Original automatic redshift decisions remain unchanged. Supplemental cards
  are hash-bound and retained on report-only rebuilds.

## AT2026alij overview discrepancy and display revision

- The host-search overview and main Spectrum card share the same raw exposure,
  saved 2D arrays and parent product. The overview is a separate ±20-pixel
  count sum with spatial-median sky; the primary is an optimal, flux-calibrated
  PypeIt extraction. Vacuum versus air wavelengths also differ.
- The archived host sum includes 151 incomplete apertures among 940 valid
  samples, with as little as half the expected aperture. This can produce
  artificial absorption. The pipeline now rejects partial apertures in new
  searches; historical counts, fits and acceptance decisions remain intact.
- In 8000–9000 Å vacuum, the minimum is −1649 electrons for the host search,
  −437 for a controlled replay substituting only the saved PypeIt sky, and
  −229 for the native optimal extraction. The corresponding 95th percentiles
  of absolute 21-sample high-pass residuals are 1272, 774 and 466 electrons.
  These are diagnostic scatter measures, not calibrated noise errors. The sky
  substitution reduces extreme negative residuals but does not improve every
  scatter measure or wavelength interval; no replacement extraction is adopted.
- All 13 main spectra and three host overviews use P5–P95 display limits with
  8% padding. Samples and close-up line fits are unchanged. The report explains
  the two extraction methods and flags the archived partial sums.
- Local evidence and reproducibility scripts:
  `runs/2026-12-05/efospec/QC/spectrum-display-audit-20261206/`
  (`audit.py`, `audit.json`, `comparison.npz`, `refresh.py`, figure metadata
  and original-file checksums). The comparison plot retains the full amplitude
  range within 7000–9000 Å rather than hiding sky residuals with percentile limits.
