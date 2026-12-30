# CAL-AM particle-tracking and capture-zone uncertainty

## Project objective and handoff status

The end goal is to generate backward particle tracks for all applicable Cal-AM
production wells in the Main San Gabriel Basin (MSGB) and Raymond Basin (RB),
starting within their screened intervals, under an ensemble of steady-state
GFLOW realizations. The initially proposed uncertain properties are regional
horizontal hydraulic conductivity (HK or K), effective porosity, and eventually
the conductance of a selected line-sink string. The tracks and associated
travel times can be used to delineate potential source areas for PFAS screening.
Results are **conditional on the model, pumping representation, and assumed
input distributions**; they are not probabilities of PFAS contamination.

`scripts/gflow_capture_zone_uncertainty.py` is a working draft, not yet the
multi-well workflow described above. It was developed for Howland (MSGB
recordation number 1902424) with K-only and K-plus-porosity scenarios. It
generates a capture polygon from the traced points rather than retaining
individual particle histories. Previous ensembles were removed while the model
was being revised. The GFLOW GUI model remains the authoritative model; the
Python workflow should modify copies of its exported decks for individual
realizations, not the editable `.gfl` database.

**Immediate blocker:** the latest `GFLOW/regrid.dat` contains three trace well
commands (z = -400, -300, and -400 ft MSL), whereas `trace_deck()` currently
expects exactly one. It replaces the horizontal coordinates with the Howland
location, retains the source command's z and particle count, and fails if more
than one well command is found. The existing `trace_well()` also reads only the
first command. Do not simply remove the one-well check: the existing parser
pools XY points and would combine different wells into a single capture zone.
The next priority is to generate well-specific trace commands and retain
well-specific particle outputs.

## Relevant files

| File | Purpose |
| --- | --- |
| `GFLOW/cal_am_combined_basins.gfl` | Editable GFLOW GUI model. |
| `GFLOW/9426a08.dat` | Exported flow model deck, including aquifer properties, elements and model origin. |
| `GFLOW/regrid.dat` | Latest GUI-exported gridding and trace commands; useful as a template. |
| `executables/GFLOW/epa-gflow1/release/gflow2.exe` | Command-line solver used by the Python draft. |
| `gis/input/cal_am_well_locs/AllAreas_wells.shp` | Cal-AM well locations and available status, depth, screen intervals and location provenance. |
| `data/output/cal_am_well_location_matches.xlsx` | Generated crosswalk of all 31 shapefile wells to the pumping records, original coordinates, offsets, median pumping and inclusion in GFLOW imports. |
| `data/input/cal_am_well_map.xlsx` | Earlier draft screen-depth calculations, reference elevations and target-selection notes; review against the current model before use. |
| `data/input/cal_am_well_status.xlsx` | Earlier target status and pumping/capacity review. |
| `data/output/msgb_median_pumping_2011_12_2014_15.csv` and `rb_median_pumping_2011_2015.csv` (in the same directory) | Current matched pumping rates, identities and model-import coordinates for the two basins. |
| `scripts/build_pumping_inputs.py` | Regenerates pumping inputs and the well-location crosswalk; prioritizes shapefile locations for crosswalked Cal-AM wells. |
| `scripts/plot_gflow_heads.py` | Evaluates current baseline heads against observations. |

See the root `README.md` and `environment.yml` for project organization and
the `cal-am` micromamba environment.

## Provisional K model

- The current model deck uses **75 ft/day**. This is also the nominal median parameter of a bounded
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

The following stages describe the existing single-well draft. Adapt them rather
than adding a parallel legacy workflow. Set `SCENARIO` (`k_only` or `k_porosity`)
and `MODE` near the top of the script. Do not launch a full ensemble on the
current multi-well trace export until the trace generation and parsing have
been updated and checked.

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
5. `compare`: require both completed single-well full ensembles and create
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
polygon. Ensemble tables and polygons are written under `data/output/`, while
the current script writes figures under `figures/` in scenario-specific
directories. For the planned workflow, change the retention policy to keep
individual pathlines, including z and travel time, rather than discarding them.

## Recommended next steps

### 1. Reconcile the baseline model and target wells

- Coordinate with the modeler on the current `.gfl`, `.dat`, and trace export;
  ensure the latest pumping import has been loaded and the model solved.
- Review the baseline head fit, contours, groundwater budget, and line-sink
  fluxes. Confirm units, signs, simulation domain, and model origin before
  introducing parameter uncertainty. The existing workflow is steady state.
- Use the generated Cal-AM location crosswalk and both pumping tables to build
  a target list with a stable basin/owner/record/well identifier. Match each
  target to the actual GFLOW pumping element using its location and pumping
  rate, not an arbitrary `WL_` number from a prior model export. GFLOW uses
  local x/y coordinates; subtract the current `modelorigin` from EPSG:2229
  coordinates (US survey feet). Report unmatched, multiple, or discrepant
  matches rather than silently snapping to the nearest well.
- The current crosswalk has 31 shapefile wells, 20 matched pumping records
  (15 MSGB, 5 RB), and 15 positive-median-pumping wells. The earlier vertical
  review proposed 12 target wells. These lists are not interchangeable.
  Establish the final target list explicitly: include active or otherwise
  relevant pumping wells in the modeled basins, document excluded/destroyed,
  zero-pumping, out-of-domain or unmatched wells, and resolve wells with
  ambiguous identities (particularly Patton). If a currently inactive well is
  to be traced as a pumping well, define a separate pumping scenario rather
  than treating a zero-discharge point as a pumping sink. No new pumping
  assumptions have been selected for those wells.

### 2. Generate screen-based particle starting locations

The previous draft calculations are in `data/input/cal_am_well_map.xlsx`.
They use a length-weighted midpoint of the available screen intervals as a
representative starting depth. Where an interval extends below the modeled
aquifer base, the usable portion was used in the draft calculation (e.g., Del
Mar). Convert depth below ground surface to the elevation convention used by
the GFLOW trace command:

`z_ft_msl = ground_elevation_ft_msl - trace_depth_ft_bgs`

The existing draft values are provided here for reference, not as finalized
particle elevations or a replacement for the source workbook:

| Cal-AM well | Representative screen depth (ft bgs) | Draft trace z (ft MSL) |
| --- | ---: | ---: |
| Well 9 | 728 | -225 |
| Well 11 | 762 | -259 |
| Del Mar | 621 | 53 |
| Grand | 530 | -161 |
| Hall | 582 | -302 |
| Howland | 686 | -370 |
| Lombardy | 601 | 71 |
| Longden | 549 | -41 |
| Mariposa 3 | 605 | -255 |
| Mission View 2 | 684 | -299 |
| Patton 2 | 416 | 312.3 |
| Winston | 288 | 394.6 |

Recalculate or review these values using the latest shapefile coordinates,
screen intervals, ground/reference elevations, local aquifer base and
simulated head. Locations may have moved since the original review. In
particular, Howland's shapefile location is approximate, Well 11's ground
elevation was provisional, Patton's identity is provisional, and the RB
reference elevations may be proxies for land surface. Preserve these flags.

- Clearly distinguish depth below ground from elevation above/below mean sea
  level and validate the vertical convention against a GUI trace. Clip each
  screened interval to the modeled, saturated aquifer thickness using the
  local base and the relevant upper saturated limit; do not merely clamp a
  weighted midpoint to the base. If there is no usable overlap, flag the well
  for conceptual-model review rather than assigning an arbitrary z. Recheck
  saturation where ensemble head changes could affect the start elevation.
- First use one length-weighted representative depth per well, calculated
  from the usable screen intervals (weighted by screened length, not by
  assumed inflow). Then test multiple elevations along the usable screen
  intervals to see whether vertical release assumptions materially affect
  the tracks. If particle numbers are allocated by screen length, document
  that this assumes no measured vertical distribution of inflow. A screen-
  based release does not turn the single-layer GFLOW pumping element into a
  partially penetrating well or resolve actual multi-layer flow.
- Create an auditable generated table, e.g. `data/output/cal_am_trace_targets.csv`,
  containing well identity, inclusion status/reason, pumping rate, projected
  x/y, GFLOW-local x/y, source screen intervals, reference elevation, local
  aquifer limits, selected z(s), particle counts, and review notes. Keep the
  original well data and reviewed assumptions separate from generated output.

### 3. Build and verify multi-well particle tracing before adding uncertainty

- Replace the single `TARGET_WELL_ID`, `target_well_local()`, `trace_well()`
  and `trace_deck()` assumptions with the reviewed target table. Generate trace
  commands of the form `well x_local y_local z n_particles` explicitly;
  use the GFLOW export as a template for the remaining commands. Verify the
  exact command format, backward-tracking direction, time and step units,
  particle counts and z convention against a GUI-generated trace.
- Solve the baseline model once, then trace one well (or one well/depth group)
  at a time using the saved solution. This is a simple way to guarantee that
  each `.PTH` belongs to the correct well and starting depth even if GFLOW
  reuses its output filename. If batching trace commands later, verify how
  the pathline format identifies well, depth and particle. Never combine
  all wells' points into a single polygon.
- Update `parse_pathline()` to retain each particle's ordered x/y/z history,
  elapsed travel time and termination flag. Confirm field meanings and units
  with actual GFLOW outputs; check complete starts/ends, expected particle
  counts, time limits, finite coordinates and termination reasons. Retain
  diagnostic logs for unsuccessful or unexpected runs. Export/project x/y
  using the correct model origin only once; preserve the elevation in feet.
- Plot a small baseline subset, including wells in both basins, with
  well-specific colors and travel-time markers. Compare against GUI traces
  with the same start points and settings. Test particle density and step
  size to ensure that the capture geometries are sufficiently resolved. The
  existing 30-year horizon, 100-ft step and 100-particle count are draft
  numerical/screening choices; the latest GUI trace deck differs (10 years,
  approximately 129.8-ft step and 100 particles per command). Agree the
  common settings before producing final comparisons.
- Once a baseline works, test a few very different K and porosity realizations
  for a few wells. Check that the traces, travel times and end flags respond
  as expected before expanding to all targets.

### 4. Extend the parameter ensemble to line-sink conductance

Keep one common set of parameter realizations for all wells so the results
are comparable and basin-wide parameter effects can be evaluated. A given
realization can solve the flow model once, then trace every eligible well.
Retain the existing stratified sampling approach as a starting point, with a
fixed seed and an explicit manifest of sampled properties. Review the K and
porosity distributions against available field data and conceptual assumptions
before relying on the ensemble.

- **HK:** vary the regional `permeability` command. Check how the change is
  propagated to inhomogeneities and any independently specified transmissivity
  or permeability in the deck; do not assume they all scale automatically.
  Check simulated heads, discharge and flow gradients over the proposed range.
- **Effective porosity:** vary the `porosity` command for the applicable
  aquifer elements. Test an otherwise identical solution with different
  porosities to distinguish changes in travel time from changes in the trace
  geometry/distance at a fixed time horizon. If valid for the solver, avoid
  redundant flow solves for porosity-only changes, but verify the reuse of
  solutions before optimizing.
- **Line-sink conductance:** agree which string is to be varied in the GUI and
  map its identity to the corresponding `LS_...` segment prefix in the latest
  deck. At this handoff, the exported `LS_000004_*` block is the one with
  nonzero `resistance` = 0.05 and `width` = 50 ft, `depth` = 5 ft; this is
  a useful reference for locating the parameter, not confirmation that it is
  the intended string. Confirm the specific string, GFLOW resistance units,
  and the relation to effective conductance with the GFLOW documentation or
  a controlled GUI experiment. If conductance is inversely proportional to
  resistance for fixed geometry, implement a conductance multiplier as the
  inverse resistance multiplier (e.g., twice conductance implies half the
  resistance), not a direct multiplication of resistance. Do not assume a
  MODFLOW-style conductance can be inserted directly. Check that only the
  intended string changes and that the specified head, width, depth and
  unrelated line-sink strings stay unchanged. A zero-resistance boundary
  cannot be varied by multiplying zero; handle that case as a separately
  documented conceptual change.
- First do a one-at-a-time low/base/high conductance sensitivity test. Check
  head fit, line-sink exchange flux, water budget and capture trajectories.
  Establish defensible positive bounds/distribution before adding it to the
  joint K/porosity ensemble. Do not select a conductance range simply to
  obtain a large capture-zone spread. Record any assumed correlation among
  the parameters; independence is a provisional assumption, not an observed
  property of the aquifer.

### 5. Define durable outputs and uncertainty interpretation

- Retain a small pilot mode, then scale to the full set of parameter draws
  and targets. Use isolated temporary working directories per realization.
  Keep the model and trace-target inputs, parameter manifest, source/deck and
  executable hashes, release settings, scenario and software/code version.
  Extend the restart logic and file naming to distinguish realization, well
  and depth; only mark completed traces as complete after validation.
- Save compact, ordered particle-track tables (e.g. compressed CSV with
  run, well/depth, particle ID, sequence, x/y/z, elapsed time and end flag)
  under `data/output/`; retain representative raw `.PTH` files for QC.
  Export per-well GIS capture polygons, tracks and capture-frequency grids to
  `gis/output/` and plots to `figures/`. Keep large ensembles out of regular
  Git history; preserve the manifest, code, and concise diagnostics needed
  to reproduce them.
- Define a capture-zone geometry per well, realization and selected travel
  horizon; retain the actual tracks as the primary result. The convex hull
  plus buffer approximation in the draft can overstate capture. Test an
  alternative delineation or retain the approximation with explicit
  limitations rather than interpreting the hull as a precise boundary.
- Summarize per well: track completion/termination, travel times, capture
  area and spatial fraction of realizations including each location. For
  multiple depths, define how the paths are combined for a well within each
  realization before computing frequencies across realizations. Do not count
  particles, release depths, or wells as independent parameter realizations.
  Use a consistent spatial grid and denominator, report failed or excluded
  realizations, and do not silently treat missing runs as zero capture.
- Evaluate baseline and ensemble head fit/fluxes before interpreting the
  spread. Any screening or weighting by model-data agreement must be
  documented. A set of assumed parameters propagated through the model is
  not by itself calibrated or statistically validated uncertainty.

### Two-week handoff priorities

1. Reconcile the current GFLOW export and final Cal-AM target list with the
   screen data; produce the reviewed starting-coordinate table.
2. Demonstrate baseline, screen-based backward traces for multiple wells in
   both basins, with independently identified particles and preserved paths.
3. Run a small joint HK/porosity pilot and compare the results by well;
   identify model, parsing, release-depth or numerical issues and record
   unresolved ones. This is a useful milestone even if the full ensemble
   is not yet ready.
4. Confirm the intended line string with the modeler and perform an initial
   conductance sensitivity test. Incorporate it into the full ensemble only
   after the parameter basis and flux response are understood.

## Interpretation and limitations

The original single-well draft traces the verified well 1902424 location for **30 years**
with the particle count inherited from the input trace command (100 in the
current export) and a **100-foot** step. The 30-year horizon is a screening
choice that should be revised for a known PFAS release period. Each realization's
capture extent is approximated by the
convex hull of the traced points plus a 100-foot buffer. This hull is easy to
compare across runs but can bridge gaps and overstate capture in concave areas.
The grid evaluates polygon inclusion at **200-foot cell centers**. A cell value
of 0.50 means 60 of 120 modeled K realizations include that location. Zero
means none of the sampled polygons include it, not that contamination risk is
zero.

The draft workflow verifies that Howland has a Cal-AM shapefile location
in the current MSGB pumping table, and that it matches an actual well in the
exported GFLOW model. If it does not, update the pumping imports in the GFLOW GUI
and export the model again before running the ensemble. The script currently
inherits the z value from a single trace command; the screen-based elevations
have not yet been incorporated. Review the GFLOW
termination flags and travel-time summaries in `run_metrics.csv` before using
the map for risk decisions.

Porosity mainly changes groundwater travel time. It changes the finite 30-year
capture extent when some paths meet the time limit; it need not change an
unrestricted steady-state path's spatial endpoint.

For PFAS screening, overlay measured detections or credible source footprints
with the polygon ensemble or probability grid. Source presence, release
history, travel time, and transport/attenuation must be evaluated separately.
No PFAS source layer is supplied here, so the workflow does not assign source
specific probabilities.
