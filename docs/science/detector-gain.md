# EFOSC detector gain and saved count units

Implemented: use `ESO DET OUT1 CONAD` for electrons per ADU. The inverse
`ESO DET OUT1 GAIN` is ADU per electron. For the 2026-12-03 inputs these are
1.10 and 0.91, respectively, as stated by the raw FITS card comments.

- Prefer CONAD; invert GAIN only when CONAD is absent. Reject nonpositive,
  nonfinite or mutually inconsistent values, allowing 2% for header rounding.
- Build bias, flat, arc, science and standard products with consistent units.
  A saved bias detector gain that disagrees with the current conversion stops
  fresh processing. Rebuild the calibration group from raw inputs in a new revision.
- Responses and extracted spectra must share the same numerical count conversion.
  A mismatched response is rejected before export; rebuild the standard response.
- Record `GAINEPAD` in response and spectrum FITS, and `gain_e_per_adu` in JSON.
  `GAINLEG=True` identifies explicit replay of the older erroneous count scale.
  Such replay retains saved detector metadata, sets provisional flux status,
  and does not relabel old arrays as correctly processed electrons.
- Failed-exposure verification may explicitly replay old processing to check
  saved arrays. That exception does not permit ordinary new extraction with
  old masters and a new gain convention.

The earlier implementation multiplied raw ADU by 0.91 instead of 1.10. Rebuilding
both the standard and science largely cancels this common factor in flux, but
changes the propagated noise and extraction weights. Do not repair statistical
errors by multiplying the final spectrum by a constant: rebuild from raw data.
Calibration systematics remain separate from the statistical error array.

For the isolated coverage command, pass `--rebuild-calibrations` when the source
run predates this correction. See [coverage commands](spectral-coverage.md) and
the [measured gain and standard audit](../history/standard-calibration-audit-2026-12-04.md).
