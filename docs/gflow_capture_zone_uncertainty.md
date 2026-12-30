# Well 1902424 capture-zone uncertainty

The workflow in `scripts/gflow_capture_zone_uncertainty.py` varies regional
hydraulic conductivity (K), optionally varies effective porosity, and maps the
fraction of realizations whose 30-year capture polygon includes each grid cell.
It is intended to screen potential PFAS source areas for follow-up. The map is
**conditional on the model and assumed input distributions**;
it is not a probability of PFAS contamination at the well.

## Provisional K model

- The current model deck uses **75 ft/day**. This is the median of a bounded
  lognormal distribution, with log-space standard deviation **0.9** and bounds
  **10–500 ft/day**. These are screening assumptions, not calibrated aquifer
  statistics or confidence limits.
- The script takes **120 stratified draws** across the bounded distribution.
  This covers the tails more evenly than simple random sampling while keeping
  each realization equally weighted. The random seed is fixed.
- The source decks, GFLOW executable, seed, distribution, and geometry settings
  are recorded in `ensemble.json`. The script stops if they change after
  preparation; choose a new output directory for a revised scenario.

Before using the map for a risk decision, revise the K distribution using
site-specific tests, calibration results, or a documented literature basis.
Varying uniform regional K and porosity leaves recharge, pumping, boundary
conditions, spatial variation, and PFAS transport uncertain.

## Provisional porosity model

The model aquifer porosity is **0.20**. The joint scenario uses a triangular
effective-porosity distribution bounded **0.10–0.35**, with mode **0.20**.
This is a screening judgment, not a site-specific calibration. A [Los Angeles
area case study](https://www.waterboards.ca.gov/lahontan/water_issues/projects/pge/cao/docs/refs/44_pt_response.pdf)
uses effective porosity 0.30. [USGS distinguishes](https://pubs.usgs.gov/circ/2002/circ1224/html/understanding.html)
effective from total porosity; a [USGS alluvial aquifer report](https://pubs.usgs.gov/wri/1996/4250/report.pdf)
lists typical **total** porosity of 0.25–0.50 for sand and 0.25–0.40 for gravel.
These sources support the scale of the range but do not establish the exact
distribution for this well. The joint scenario pairs the same K draws as the
K-only scenario with independently stratified porosity draws.

## Run stages

Use the `jea` micromamba environment. Set `SCENARIO` (`k_only` or `k_porosity`)
and `MODE` near the top of the script,
then run:

```powershell
micromamba run -n jea python scripts/gflow_capture_zone_uncertainty.py
```

1. `prepare` (default): check required inputs, freeze settings, write
   `realizations.csv`, and create `k_distribution.png`. **No GFLOW runs occur.**
2. `pilot`: prepare, run, and summarize six realizations with two workers in a
   separate output directory. This is a workflow check, not
   a stable uncertainty estimate.
3. `run`: launch at most `MAX_WORKERS` isolated GFLOW runs at a time. Successful
   runs write one GeoJSON polygon each in `polygons/`. Existing polygons are
   skipped on restart. Failed runs are listed in `failures/` and can be retried.
4. `summarize`: require all planned polygons, then create `run_metrics.csv`,
   `capture_probability.npz`, and `capture_zone_summary.png`.
5. `compare`: require both corrected full ensembles and create
   `paired_comparison.csv` and `paired_comparison.png` in the joint directory.

Each GFLOW process uses a temporary directory containing only the necessary
decks. Its solution, raw pathlines, grids, and logs are
removed after polygon extraction. The durable inputs are the CSV and JSON
metadata; the durable model results are the GeoJSON polygons and compressed
probability array. This keeps the ensemble compact and makes failed runs easy
to identify. The probability array stores projected cell-center coordinates
(`x_ft`, `y_ft`), counts, probabilities, the number of realizations, and CRS
(`EPSG:2229`). GeoJSON coordinates are in the same projected feet system.
The solve deck omits the model's extraction block, and the trace deck omits
test-point extraction and gridding because neither contributes to the capture
polygon.

## Interpretation and limitations

The corrected workflow traces the verified well 1902424 location for **30 years**
with 100 particles and a **100-foot** step. The 30-year horizon is a screening
choice that should be revised for a known PFAS release period. Each realization's
capture extent is approximated by the
convex hull of the traced points plus a 100-foot buffer. This hull is easy to
compare across runs but can bridge gaps and overstate capture in concave areas.
The grid evaluates polygon inclusion at **200-foot cell centers**. A cell value
of 0.50 means 60 of 120 modeled K realizations include that location. Zero
means none of the sampled polygons include it, not that contamination risk is
zero.

The draft workflow verifies that the target well has a Cal-AM shapefile location
in the current MSGB pumping table, and that it matches an actual well in the
exported GFLOW model. If it does not, update the pumping imports in the GFLOW GUI
and export the model again before running the ensemble. The trace starts at the
source deck's `z = 0`; no screened interval is supplied. Review the GFLOW
termination flags and travel-time summaries in `run_metrics.csv` before using
the map for risk decisions. Earlier ensembles were removed while the model is
being revised.

Porosity mainly changes groundwater travel time. It changes the finite 30-year
capture extent when some paths meet the time limit; it need not change an
unrestricted steady-state path's spatial endpoint.

For PFAS screening, overlay measured detections or credible source footprints
with the polygon ensemble or probability grid. Source presence, release
history, travel time, and transport/attenuation must be evaluated separately.
No PFAS source layer is supplied here, so the workflow does not assign source
specific probabilities.
