# Can I compare this forecast with a measurement?

A buoy can be near a forecast point and still measure something different. Screen an archived wave forecast against Hawaiʻi buoy records. Then work through a current forecast made up for this lesson, where we know exactly what the numbers represent.

This is an educational exercise. It cannot assess a cruise, establish forecast skill or guide navigation.

## Run locally

Unzip the lesson, open a terminal in the extracted folder and use Python 3.12. The program uses only the standard library. It makes no network requests and needs no account. On Windows, `py -3.12` can replace `python`. On macOS or Linux, use `python3` if needed.

```sh
python verify.py
python verify.py --json
python test_verification.py
```

The first command prints the decisions. The second shows every record, input digests and calculations. The last runs checks against independent expected results. Look for **Score withheld** for waves, **4 of 8** paired synthetic currents, a vector RMSE of **0.1140 m/s** and **OK** from the tests.

If a file is missing or the program reports an unreviewed CSV, extract a clean copy of the entire lesson. In the website source checkout the grid lives with the original figures. From that checkout’s root use `python examples/verification/verify.py --grid data/phase2/aloha-grid.csv` and `python -m unittest discover -s tests -p test_verification.py`.

## 1. Decide whether to compare wave heights

The [regional extract](https://fcarvalhopacheco.github.io/fcpacheco/downloads/aloha-grid.csv) comes from the [NOAA/NCEP GFS-Wave forecast](https://www.nco.ncep.noaa.gov/pmb/products/wave/) initialized on 9 December 2026 at 12 UTC. Its +114 h field was retrieved at 21:48:34 UTC that day, before the 14 December 06 UTC valid time. The retrieval timestamp comes from the archive record. The exact model version and separate issuance time are unavailable. Only the +114 h column enters this exercise.

1. Read `aloha-grid.csv`. It contains significant height of combined wind waves and swell at the surface, rounded to 0.01 m, on a 0.25° grid. Empty values mark masked cells. Find the nearest point **in this extract** to each nominal deployment position using spherical distance with a 6,371 km Earth radius. Keep a masked nearest cell visible. The illustrative 20 km radius is applied before rounding.
2. Read `region.csv`. Two adjacent spectral samples are shown per deployment. Times use UTC seconds since 1970. Add `waveTimeOffset` in seconds to **both** bounds. A missing offset (−99999) or significant height (−999.99 m) excludes a sample. Primary flags 1, 4 and 9 mean good, bad and missing. Secondary flags 0, 1 and 14 mean unspecified, sensor issues and a modified spectrum layout.
3. Compare each midpoint with forecast time. The nonmissing samples run from 05:30 to 05:56:40 and from 06:00 to 06:26:40 UTC. Their midpoints are **1,000 seconds early** and **800 seconds late**. The second record’s nominal start matches forecast time. Its midpoint does not.

Three deployments have a good primary flag and an unmasked point within the radius. Mōkapu Point is 11.9 km away. Pearl Harbor Entrance and Kalaeloa Barbers Point are 6.8 and 13.2 km away, both with secondary flag 14. Each deployment counts once. Waimea Bay’s nearest point is masked. Two deployments share its station number, so the program keeps their distinct labels.

**Withhold the score.** These provisional records leave temporal averaging, actual positions, water depth in the model and coastal exposure unresolved. A 0.25° interval spans roughly 26–28 km here. Island shelter and shallow water can matter within a cell. No time tolerance, interpolation, substitution of a different point or error calculation is applied to the wave data.

## 2. Calculate errors where the quantities agree

Everything in `currents.json` is invented, including the thresholds. Both sources describe 30-minute centered averages of total current including tides. Each vector gives true east and north components in metres per second. The model cell is 4 km wide. The illustrative 0.02 m/s instrument uncertainty is provided for context only.

- Compare one forecast cycle. Require availability and retrieval before **both** averaging windows begin. Keep every scheduled forecast in the denominator, including a missing value. Select one observation within five minutes and 2 km, including the boundaries. Reject ambiguous matches and overlapping accepted windows.
- Each observed bin gives `[top_m, bottom_m, east, north, quality]`. Average each component over 10–20 m below the sea surface, weighting by the thickness of overlap and assuming uniform velocity within each bin. A gap, overlap or flagged layer invalidates the comparison. At +1 h the eastward mean is (3 × 0.24 + 7 × 0.04) / 10 = 0.10 m/s.
- Subtract observed from forecast. For each component and for speed, compute the mean signed error, mean absolute error and square root of the mean squared error. Compute speed **after** averaging components. At +6 h the speeds agree yet the eastward components have opposite signs.
- For [vector RMSE](https://metplus.readthedocs.io/projects/met/en/v12.2.2/Users_Guide/appendixG.html), average the squared lengths of the error vectors and take the square root. Here the four lengths are 0.20, 0.10, 0.02 and 0.04 m/s, giving √0.013 m/s. No eligible pairs gives null metrics.
- Direction is the bearing **toward** which water moves, clockwise from true north. Wrap differences to [−180°, 180°). Omit direction only when either speed is below 0.05 m/s. Three direction comparisons survive.

One example per lead cannot establish a trend. Adjacent windows may be correlated. Evaluating skill would require representative, quality-controlled observations across independent cycles and a baseline using information available before each forecast.

**Try a change.** Save a copy of `currents.json` as `trial.json`. Replace the first bin’s `"good"` with `"suspect"` and run `python verify.py --case trial.json`. Coverage should fall to 3 of 8. The wave screening stays unchanged.

## Data sources and reuse

The forecast CSV is an educational subset derived from [NOAA Global Forecast System data](https://registry.opendata.aws/noaa-gfs-bdp-pds/), produced by the National Centers for Environmental Prediction. The archived +114 h input was `gfswave.t12z.global.0p25.f114.grib2` for 2026-12-09. The CSV is rounded and reformatted. NOAA has no role in the lesson or its conclusions.

Wave observations are courtesy of the [Coastal Data Information Program (CDIP)](https://cdip.ucsd.edu/), Integrative Oceanography Division, Scripps Institution of Oceanography, University of California San Diego. CDIP acknowledges support from the U.S. Army Corps of Engineers and California’s boating and waterways program. See [CDIP data use](https://cdip.ucsd.edu/a/documents/data_access.html) and [program citation](https://doi.org/10.18437/C7WC72).

CDIP distributed the [three-day buoy aggregate](https://thredds.cdip.ucsd.edu/thredds/dodsC/cdip/realtime/latest_3day.nc.html) as `CDIP_latest_realtime_20261212010000`, created on 15 December 2026 at 00:39:30 UTC and accessed that day. Its [source attributes](https://thredds.cdip.ucsd.edu/thredds/dodsC/cdip/realtime/latest_3day.nc.das) permit redistribution and reuse. This file rotates. The CSV preserves selected values for zero-based time indices 105–106 and station indices 12–21 of that snapshot. The two bounds columns split `waveTimeBounds`. Digits reflect the source encoding. The program checks SHA-256 digests of both CSVs using LF line endings.

The following Pacific Islands Ocean Observing System (PacIOOS) citations apply to the 14 December 2026 subset above. CDIP distributed all records. Years identify the station datasets.

| PacIOOS wave buoy | Year | Credit |
|---|---:|---|
| [098 · Mōkapu Point, Oʻahu](https://www.pacioos.hawaii.edu/metadata/cdip_098.html) | 2000 | CDIP, M. A. McManus, M. A. Merrifield and PacIOOS |
| [106 · Waimea Bay, Oʻahu](https://www.pacioos.hawaii.edu/metadata/cdip_106.html) | 2001 | CDIP, M. A. McManus, M. A. Merrifield and PacIOOS |
| [187 · Pauwela, Maui](https://www.pacioos.hawaii.edu/metadata/cdip_187.html) | 2011 | CDIP, M. A. McManus, M. A. Merrifield and PacIOOS |
| [198 · Kāneʻohe Bay, Oʻahu](https://www.pacioos.hawaii.edu/metadata/cdip_198.html) | 2012 | CDIP, M. A. McManus, M. A. Merrifield and PacIOOS |
| [202 · Hanalei, Kauaʻi](https://www.pacioos.hawaii.edu/metadata/cdip_202.html) | 2013 | CDIP, M. A. McManus, M. A. Merrifield and PacIOOS |
| [225 · Kāneʻohe Bay WETS, Oʻahu](https://www.pacioos.hawaii.edu/metadata/cdip_225.html) | 2016 | CDIP, M. A. McManus, M. A. Merrifield and PacIOOS |
| [233 · Pearl Harbor Entrance, Oʻahu](https://www.pacioos.hawaii.edu/metadata/cdip_233.html) | 2017 | CDIP, M. A. McManus, M. A. Merrifield and PacIOOS |
| [238 · Kalaeloa Barbers Point, Oʻahu](https://www.pacioos.hawaii.edu/metadata/cdip_238.html) | 2018 | CDIP, M. A. McManus and PacIOOS |
| [239 · Lānaʻi Southwest](https://www.pacioos.hawaii.edu/metadata/cdip_239.html) | 2018 | CDIP, M. A. McManus and PacIOOS |
