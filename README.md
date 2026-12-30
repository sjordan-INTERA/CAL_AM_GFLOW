# CAL-AM GFLOW workflow

Steady-state analytic-element model of the Main San Gabriel Basin (MSGB) and Raymond Basin (RB).

## Python environment

Create the `cal-am` micromamba environment from `environment.yml`:

```sh
micromamba create -f environment.yml
```

The environment uses conda-forge only; default Conda channels are excluded with `nodefaults`.

## Folder organization

- `data/input/`: source spreadsheets, report-extracted observation locations, and hydrograph page images. `reference/` holds historical QC and original GFLOW reference data.
- `data/output/`: generated tables, matching diagnostics, and uncertainty ensemble data.
- `data/gflow_input/`: generated GFLOW `.wl` (pumping) and `.tp` (test point) import files.
- `gis/input/`: source GIS data, georeferenced figures, and manually digitized RB observations.
- `gis/output/`: generated pumping and observed-head layers, model residuals, and existing derived GIS layers.
- `scripts/`: preprocessing, post-processing, and uncertainty analysis scripts.
- `docs/`: source reports and methodology notes; `reference/` contains previous model documentation.
- `GFLOW/`: editable GFLOW model and its numerical exports. `executables/` contains the GFLOW solver.
- `figures/`: script-generated figures.

## 1. Generate inputs

- `scripts/build_pumping_inputs.py`: extracts annual pumping from the report PDFs and combines it with well locations. For uniquely crosswalked Cal-AM wells in either basin, the Cal-AM well shapefile takes precedence. Otherwise MSGB uses the workbook/reviewed coordinates with report fallback, and RB uses the well characteristics workbook. Outputs include GFLOW well lists, CSVs, shapefiles, and the Cal-AM well-location comparison workbook. See `docs/median_pumping_README.md`.
- `scripts/build_observation_inputs.py`: digitizes MSGB hydrographs and converts the manually digitized RB layer. Uses a saved report-derived location lookup in the original GFLOW CRS to preserve the approved observation coordinates.

The two scripts need not be run in a particular order.

## 2. Set up and run GFLOW in the GUI

Import `data/gflow_input/combined_median_pumping.wl` (or the two individual basin lists, not both), and both `.tp` files, into the GFLOW model. Replace the previous imported elements rather than adding duplicates. Save the model, solve, and export the updated `.dat`, `.GRD`, and `.XTR` files to `GFLOW/`. Export the particle-tracing deck `regrid.dat` for uncertainty analysis. The Python preprocessing does not modify the editable GFLOW model.

## 3. Review model inputs and results

- `scripts/plot_pumping_inputs.py`: pumping input time series.
- `scripts/plot_gflow_heads.py`: head fit, residual maps, head contours, and matched observation GIS layer.
- `scripts/plot_gflow_results.py`: model features and simulated head map.

Post-processing must use the same test-point lists that were imported into the saved GFLOW run.

## 4. Draft uncertainty analysis

`scripts/gflow_capture_zone_uncertainty.py`: set the scenario and run mode at the top of the script. The default `prepare` mode does not run the solver. See `docs/gflow_capture_zone_uncertainty.md`. The target well is taken from the current pumping output and must match its Cal-AM shapefile location in the exported GFLOW deck. Old ensembles were removed because the model is still being developed.
