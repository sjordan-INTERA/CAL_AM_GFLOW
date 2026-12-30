## Scripting
Prefer linear solutions that easy to follow when possible, write like a scientific programmer not a software developer. 
Add comments describing big workflow steps within functions.
Don't keep old workflow steps around - replace and delete when necessary to keep things light. 
No argparse
No type definitions

## Plotting
Keep plots in simple default matplotlib format, nothing special unless requested by user
For GIS plots, use Geopandas when it makes sense over matplotlib
Plotting functions should be very linear, scientific python style
all spreadsheets should use simple styling, raw pandas.to_excel() is prefered over custom formatting

## Verbage
MSGB = Main San Gabriel Basin (or main basin for short)
RB = Raymond Basin

## Workflow Organization
The goal is to create inputs for a steady-state GFLOW model that will then be wrapped into a Python based uncertainty analysis
Keep raw tabular inputs in ./data/input and generated tables in ./data/output.
Keep GIS input/output in ./gis/input and ./gis/output. Export GFLOW import lists to ./data/gflow_input.
Use the two standalone preprocessing scripts documented in README.md. GFLOW model changes are made in the GUI; do not modify the model during preprocessing.
Pumping data:
	- For both basins, prioritize geometry from ./gis/input/cal_am_well_locs/AllAreas_wells.shp for uniquely crosswalked Cal-AM wells (including East Pasadena). Otherwise, for the main basin use the well locations in ./data/input/Main Basin WELL DATA.xlsx, including reviewed corrections. If a well is missing from this spreadsheet, fall back to the PDF's listed location.
	- For the main basin, scrape the pumping rates from "./docs/MSGB Groundwater Model Development Report w Appendices (Stetson 2017).pdf" Appendix C
	- For the Raymond Basin, get the well locations from "./data/input/Raymond Well Characteristics.xlsx"
	- For the Raymond Basin, scrape pumping rates from "./docs/Raymond Report.pdf" Table 3-2A
