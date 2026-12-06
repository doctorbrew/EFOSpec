# Acquisition catalogue QC

`efospec acquisition-catalogues` adds catalogue positions to acquisition images,
independently of spectral extraction. It does not choose a transient trace,
identify a host, or subtract a galaxy.

```sh
efospec acquisition-catalogues 2026-10-29 \
  --target SN2026aadx \
  --output runs/2026-10-29/efospec/QC/catalogues-NEW_REVISION
python scripts/build_epoch_fieldnotes.py 2026-10-29
```

Omit `--target` to process all AT/SN acquisition fields in that night's current
observing log. Repeat `--target` for a selection. The next observing date is a
separate invocation. Outputs must use a fresh directory within that date's QC
folder. Raw acquisitions are associated through their observing-block ID, not
their generic `OTHER` object name. The selected science and acquisition hashes
are retained and checked; spectral extraction and accepted products are unchanged.

## Astrometry

- Requires local Astrometry.net `solve-field` and installed reference indexes.
  `--solver` selects the executable. No images are uploaded to a solving service.
- Current support: two-dimensional, 2x2-binned EFOSC2 acquisitions. Pointing is
  only a search hint (0.3-degree radius); it is never substituted for a WCS.
- Solve each acquisition separately and retain the solver log, WCS and star
  correspondences. Raw FITS headers remain unchanged.
- Acceptance requires at least eight matches with weight above 0.9, RMS residual
  at most 2 pixels, maximum residual at most 5 pixels, scale between 0.20 and
  0.30 arcsec/pixel, and a finite WCS round-trip within 0.01 pixel.
- Residuals are internal solver consistency, **not held-out astrometric
  validation**. No acquisition-to-spectral-detector registration is performed.
- An unsolved or rejected frame gets an explicit failed status and no overlay.

## Catalogues and matching

- **NED:** the current ConeSearchByPosition API; explicitly specified degree
  longitude, equatorial J2000 coordinates transformed from FK5 to ICRS. Mark
  physical type `G` as a galaxy candidate and retain redshifts and their flags.
- **SDSS:** excluded from nightly host matching and candidate displays.
- **AllWISE:** IRSA's `allwise_p3as_psd` catalogue. Retain infrared positions, W1/W2 measurements, extension and contamination
  flags as counterpart information; do not draw separate infrared markers. An AllWISE source
  or an extension flag alone is not a galaxy classification.
- Search the solved image's enclosing cone, then retain projected positions
  inside the detector. Preserve image orientation and FITS/pixel conventions.
- The report summary counts all catalogue rows within 30 arcsec of the registered
  target, rather than all rows in that enclosing cone. Its NED match is the nearest
  classified galaxy; its AllWISE match is the nearest infrared counterpart,
  without requiring a galaxy flag or borrowing a NED redshift. AllWISE rows in
  this query do not supply redshifts.
- Rank NED galaxy candidates by angular separation from the registered OB target;
  retain at most 10 for matching displays, legends and tables. Keep full query
  responses for provenance. Proximity does not establish host identity.
- Record **all** other-catalogue neighbours within 2 arcsec. These are provisional
  positional associations; ambiguous matches are not forced into one identity.
  Extended galaxies can have different catalogue centroids outside that radius.
- Each request, retrieval time, raw response and SHA-256 digest is saved. Existing
  identical cached queries replay offline, including failures. A new revision
  retries the services. Queries have bounded timeouts and a 2,000-row cap; reaching
  the cap is explicitly marked truncated. Service errors are `unavailable`, not
  `no_matches`; neither an empty search nor a failed service establishes that the
  image contains no galaxies.
- `--catalogue NED --catalogue AllWISE` selects services; default is all three.
  `--timeout` sets the per-service read timeout (default 20 seconds).

## Reports and saved data

Acquisition plots mark the named observing-block target with a blue cross-hair.
A compact symbol legend identifies the SN/transient and red galaxy circles;
no source name is written beside the transient. Source RA/Dec remains in the
nightly HTML and saved coordinate record. Coordinates come from `ESO TEL TARG
ALPHA/DELTA`, with the target name, mean-coordinate flag and equinox checked;
the offset telescope-pointing `RA/DEC` is never substituted. FK5 coordinates are
transformed to ICRS before projection through the accepted image solution.
This is an OB coordinate annotation, not an independent catalogue identification.
Without accepted astrometry, coordinates can be printed but no pixel position
is invented. The slit-direction key remains confined to the candidate detail view.

Both catalogue and source-review plots retain coordinate and astrometry provenance.
Source-review plots reuse hash-verified solutions from `QC/catalogue-current.json`
or additional accepted solutions recorded in `QC/target-astrometry-current.json`.
Plotting makes no solver or network calls and does not alter the raw FITS header.

`QC/catalogue-current.json` selects records for the nightly Source QC section.
Refreshing selected targets preserves the other targets' pointers and all earlier
revisions. Report building makes no network requests. It verifies input, record,
WCS and figure hashes, then embeds the full-field and galaxy-candidate views, galaxy table,
query statuses, positional neighbours and PDF/JPG downloads. The existing
house plot style is used, including 300-dpi JPGs.

Each revision contains `catalogues.json`; each acquisition contains `field.json`,
`astrometry/`, `catalogues/`, and its PDF/JPG/PNG overlays. The full response keeps
unclassified sources even though only galaxy candidates are plotted. Images use
compact `1`, `2`, … tags, numbered identically across both panels and
the report table. One shared legend below the panels, titled **NED galaxy candidates**
for these NED-only results, shows
`Galaxy 1: <catalogue name> [z=..., <original redshift code>]`, preserving the
NED flag exactly as saved (including case and uncertainty markers). Missing
names, redshifts or codes are stated explicitly. Positional neighbours do not
supply a redshift to another source. The nightly table retains its spec/phot
summary. Acquisition
images use `gray_r` with a shared arcsinh scale around the clipped background
median and an upper limit covering the 99th pixel percentile. A counts colourbar
is labelled in raw ADU. The acquisition EXPTIME appears beside Acquisition in
the plot and report figure heading. Numerical pixel values remain unchanged.
The second panel shows a 200 × 200 detector-pixel square centred on the registered
OB target, shifted inside detector edges (smaller only for smaller images).
Its exact bounds are outlined on the full acquisition image. Without a registered
target, it explicitly labels a galaxy-centred or image-centred fallback.
The SN marker has four separate N/S/E/W arms with an open centre so the point
source stays visible; the crosshair is blue only, without an outline.
The symbol legend uses the same marker. Single solid 1-point mid-X and mid-Y lines mark the
zoom midpoint; these are coordinate references, not a measured slit centre.

Markers use `xkcd:dodger blue` for the SN and `xkcd:red` for galaxy candidates.
Galaxy number labels use the galaxy colour. Labels have rounded, borderless
white boxes with `alpha=0.8`; the text stays
opaque, and the open galaxy markers retain no halo. The shared boxed legend uses
two columns and matching galaxy symbols. Numbered labels and marker shapes preserve catalogue identity.
Tags and their boxes
are placed fully to the left or right of their markers. Placement reserves space
around every label and catalogue marker, keeps text inside the image, and tries
the nearest offsets first. Every galaxy tag has a connector to its own marker,
so crowded full-frame labels remain unambiguous beside the zoom. It refuses an
overlapping placement when no clear position is available. All ticks use the mandatory 30% enlargement (18 → 23.4 pt).
If another catalogue supplies galaxies, the shared legend names those catalogues too.
The galaxy-only presentation revisions are retained under
`runs/DATE/efospec/QC/host-galaxies-20261107-v9/`; earlier overlays remain on disk.

## First observed-data run, 6 November 2026

- **28 October:** 17 acquisition images checked; 10 passed astrometric acceptance
  and have overlays. Seven failed to solve or exceeded the residual gates.
  Results: `runs/2026-10-28/efospec/QC/catalogues-20261106-transients/`.
- **29 October:** 14 checked; 11 have overlays and three failed astrometric
  acceptance. Results: `runs/2026-10-29/efospec/QC/catalogues-20261106-SN2026aadx/` and
  `runs/2026-10-29/efospec/QC/catalogues-20261106-other-transients/`.
- NED returned sources for all 21 accepted fields. AllWISE returned sources
  for 18; three AllWISE queries failed. SDSS was unavailable for all 21 queries.
  The SDSS adapter has parser/fixture coverage but is **not verified against a
  successful live SDSS response in this run**.
- NED's NGC 1418 position lands on the visible galaxy in both SN2026aadx
  acquisitions. This is a field association, not an automatic host assignment.
- `runs/2026-10-28/efospec/index.html` and `runs/2026-10-29/efospec/index.html` show the current
  records, including failed frames and unavailable services. Existing reductions,
  reviewed C2/C3 choices and original QC figures remain unchanged.

References: [Astrometry.net](https://astrometry.net/doc/readme.html),
[NED API specification](https://ned.ipac.caltech.edu/Docs::API/),
[SDSS access tools](https://www.sdss4.org/dr17/data_access/tools/),
[IRSA AllWISE queries](https://irsa.ipac.caltech.edu/docs/program_interface/astropy_TAP.html),
[AllWISE column definitions](https://irsa.ipac.caltech.edu/data/WISE/docs/release/AllWISE/expsup/sec2_1a.html).

To refresh saved acquisition plots without querying catalogues or reducing spectra:

```sh
python scripts/refresh_acquisition_plots.py 2026-12-03
python scripts/build_epoch_fieldnotes.py 2026-12-03
```

A new `QC/catalogue-display-UTC/` revision retains the previous pointer and
records input hashes; earlier figures and catalogue evidence remain unchanged.
