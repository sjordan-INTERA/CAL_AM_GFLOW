"""Build steady-state GFLOW well lists from the two pumping report tables."""

from pathlib import Path
import csv
import math
import re
import shutil
import statistics
import sys

import geopandas as gpd
import pandas as pd
from pyproj import Transformer

try:
    import pdfplumber
except ImportError:
    pdfinfo = shutil.which("pdfinfo")
    if pdfinfo:
        sys.path.append(str(Path(pdfinfo).parents[4] / "python" / "Lib" / "site-packages"))
    import pdfplumber



ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "output"
GIS = ROOT / "gis" / "output"
GFLOW = ROOT / "data" / "gflow_input"
MAIN_YEARS = ["2011-12", "2012-13", "2013-14", "2014-15"]
RB_YEARS = ["2011", "2012", "2013", "2014", "2015"]
AFY_TO_CFD = 43560 / 365


def clean(value):
    return re.sub(r"\s+", " ", (value or "").replace("\n", " ")).strip()


def record_variants(record):
    record = clean(record)
    variants = {record}
    changed = True
    while changed:
        changed = False
        for item in list(variants):
            candidates = []
            if len(item) > 7 and item[0].isdigit() and (
                item[1:].startswith("19") or item[1:].startswith("80")
            ):
                candidates.append(item[1:])
            if len(item) > 7 and item[-1].isdigit():
                base = item[:-1]
                if base.startswith(("19", "80", "X", "A")):
                    candidates.append(base)
            for candidate in candidates:
                if candidate not in variants:
                    variants.add(candidate)
                    changed = True
    return variants


def to_number(value):
    value = clean(value).replace(",", "")
    if value in ("", "--", "NA", "N/A"):
        return None
    try:
        return float(value)
    except ValueError:
        return None


def read_locations():
    # -- Extract the well-location tables from the report appendices.
    locations = []
    with pdfplumber.open(ROOT / "docs/MSGB Groundwater Model Development Report w Appendices (Stetson 2017).pdf") as pdf:
        for page_number in range(216, 226):
            for table in pdf.pages[page_number - 1].extract_tables() or []:
                for row in table[1:]:
                    if not row or len(row) < 8:
                        continue
                    record = clean(row[0])
                    x = to_number(row[3])
                    y = to_number(row[4])
                    ground_surface = to_number(row[5])
                    if (
                        not record
                        or record.upper().startswith("TABLE")
                        or x is None
                        or y is None
                    ):
                        continue
                    locations.append(
                        {
                            "record": record,
                            "well_id": clean(row[1]),
                            "owner": clean(row[2]),
                            "x": x,
                            "y": y,
                            "ground_surface_ft": ground_surface,
                            "source_page": page_number,
                        }
                    )
    return locations




def label(value):
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", str(value)).strip("_")


def key(value):
    if isinstance(value, (int, float)) and float(value).is_integer():
        value = str(int(value))
    return re.sub(r"[^a-z0-9]", "", str(value).lower())


def number(value):
    value = str(value or "").replace(",", "").strip()
    return float(value) if re.fullmatch(r"\d+(?:\.\d+)?", value) else None


def main_locations():
    # -- Read authoritative workbook coordinates and apply reviewed corrections.
    wells = pd.read_excel(ROOT / "data/input/Main Basin WELL DATA.xlsx", header=0, skiprows=[1])
    wells.columns = wells.columns.str.strip()
    wells["Producer Name"] = wells["Producer Name"].ffill()
    corrected = pd.read_excel(ROOT / "data/input/wells_location_differences (rev).xlsx", sheet_name="Wells over 500 ft (Rev)")
    overrides = {key(r["Well ID"]): r for _, r in corrected.iterrows() if pd.notna(r["Well ID"])}
    locations = {}
    for _, row in wells.iterrows():
        record = key(row["Recordation"])
        if not record or pd.isna(row["Latitude"]) or pd.isna(row["Longitude"]):
            continue
        revision = overrides.get(record)
        lat = float(revision["Lat (rev)"]) if revision is not None and pd.notna(revision["Lat (rev)"]) else float(row["Latitude"])
        lon = float(revision["Lon (Rev)"]) if revision is not None and pd.notna(revision["Lon (Rev)"]) else float(row["Longitude"])
        locations[record] = {"lat": lat, "lon": lon, "location_source": "revised" if revision is not None else "workbook", "location_record": record, "well_id": str(row["Producers Well Name"]), "owner": str(row["Producer Name"])}
    # -- Index the report location table as a fallback for absent workbook wells.
    report = {}
    to_geographic = Transformer.from_crs(26799, 4326, always_xy=True)
    for row in read_locations():
        if not isinstance(row["source_page"], int):
            continue
        lon, lat = to_geographic.transform(row["x"], row["y"])
        location = {"lat": lat, "lon": lon, "location_source": "report", "location_page": row["source_page"], "well_id": row["well_id"], "owner": row["owner"], "record": row["record"]}
        report.setdefault(key(row["record"]), []).append(location)
    return {"workbook": locations, "report": report}


def main_production():
    # -- Read Appendix C annual pumping for the four fiscal years.
    path = ROOT / "docs/MSGB Groundwater Model Development Report w Appendices (Stetson 2017).pdf"
    rows = []
    with pdfplumber.open(path) as pdf:
        for page_no in range(336, 350):
            for table in pdf.pages[page_no - 1].extract_tables():
                for row in table[1:]:
                    if not row or not re.fullmatch(r"[A-Z]*\d+", str(row[0] or "").strip()):
                        continue
                    values = [number(v) for v in row[2:6]]
                    if len(values) != 4 or any(v is None for v in values):
                        continue
                    rows.append({"record": str(row[0]).strip(), "report_well": str(row[1] or "").strip(), "values": values, "page": page_no})
    return rows


def rb_locations():
    # -- Read the Raymond well characteristic locations, retaining owner for disambiguation.
    frame = pd.read_excel(ROOT / "data/input/Raymond Well Characteristics.xlsx", header=3)
    frame = frame.dropna(subset=["Well ID", "Latitude", "Longitude"])
    return [{"well_id": str(r["Well ID"]).strip(), "owner": str(r["Owner"]).strip(), "lat": float(r["Latitude"]), "lon": float(r["Longitude"])} for _, r in frame.iterrows()]


def rb_production():
    # -- Extract the 2003-2022 part of Table 3-2A and select 2011-2015.
    path = ROOT / "docs/Raymond Report.pdf"
    rows = []
    with pdfplumber.open(path) as pdf:
        for page_no in range(73, 76):
            for table in pdf.pages[page_no - 1].extract_tables():
                header = table[0]
                years = [header.index(year) for year in RB_YEARS]
                for row in table[1:]:
                    if len(row) <= max(years) or not row[0] or not row[1]:
                        continue
                    values = [number(row[i]) for i in years]
                    if any(v is None for v in values):
                        continue
                    rows.append({"record": str(row[0]).strip(), "subarea": str(row[1]).strip(), "owner": str(row[2] or "").strip(), "values": values, "page": page_no})
    return rows


def match_main(record, locations):
    # -- Use workbook/revised locations first and the report as a fallback.
    workbook = locations["workbook"]
    workbook_match = workbook.get(key(record))
    if workbook_match is None:
        candidates = [v for k, v in workbook.items() if k.endswith(key(record)) or key(record).endswith(k)]
        if len(candidates) == 1:
            workbook_match = candidates[0]
    report = locations["report"]
    exact = report.get(key(record), [])
    if len(exact) == 1:
        report_match = exact[0]
    else:
        candidates = []
        for variant in record_variants(record):
            candidates.extend(report.get(key(variant), []))
        candidates = list({(v["record"], v["lon"], v["lat"]): v for v in candidates}.values())
        report_match = candidates[0] if len(candidates) == 1 else None

    return workbook_match or report_match


RB_OWNERS = {
    "Alhambra": "Alhambra, City of", "Arcadia": "Arcadia, City of", "CAWC": "California American Water Company",
    "EPWC": "East Pasadena Water Company", "Huntington": "Huntington Library", "KID": "Kinneloa Irrigation District",
    "LCID": "La Canada Irrigation District", "LFWC": "Las Flores Water Company", "LAWC": "Lincoln Avenue Water Company",
    "Pas, c": "Pasadena Cemetery", "Pasadena": "Pasadena, City of", "RCLWA": "Rubio Canon Land & Water Association",
    "SGCWD": "San Gabriel County Water District", "Sierra Madre": "Sierra Madre, City of", "SSWC": "Sunny Slope Water Company",
    "VWC": "Valley Water Company",
}
RB_ALIASES = {"orangegrove5": "orangegrove5a", "k3": "no3", "copelin": "copelin3", "towmbly": "towmbly58", "wadsworth": "wadsworth59", "sheldon01": "sheldon1", "atalanta": "atlanta", "patton": "patton1923", "winston": "winston1924", "awcno3": "no3", "awcno5": "no5", "newchapman": "chapman"}


def match_rb(row, locations):
    # -- Match by owner and normalized well ID; allow only explicit name aliases.
    owner = RB_OWNERS.get(row["owner"])
    well = key(row["record"])
    well = RB_ALIASES.get(well, well)
    if well.startswith("wellno"):
        well = "no" + str(int(well[6:]))
    matches = [loc for loc in locations if owner == loc["owner"] and key(loc["well_id"]) == well]
    return matches[0] if len(matches) == 1 else None


# -- Explicit identities from cal_am_well_map.xlsx; no nearest-well matching.
#    Patton is assigned to the active Patton 2, as in the reviewed crosswalk.
CAL_AM_MSGB = {
    "11901508": "Well 9", "8000217": "Well 11", "1903059": "Del Mar",
    "1900926": "Grand", "8000175": "Hall", "1902424": "Howland",
    "1900935": "Longden", "1903019": "Mariposa 3", "1900920": "Mission View 2",
    "1902787": "Blue Ribbon 2", "1901441": "Blue Ribbon 1", "1900918": "Guess",
    "1900921": "Richardson 1", "1900934": "Roanoke", "1900927": "Rosemead",
}
CAL_AM_RB = {
    ("CAWC", "lombardy"): "Lombardy", ("CAWC", "patton"): "Patton 2",
    ("CAWC", "winston"): "Winston", ("EPWC", "no7"): "Well 7",
    ("EPWC", "no8"): "Well 8",
}


def cal_am_locations():
    # -- Use the shapefile geometry itself as the highest-priority location source.
    points = gpd.read_file(ROOT / "gis/input/cal_am_well_locs/AllAreas_wells.shp")
    if points.crs is None or not points.geometry.geom_type.eq("Point").all():
        raise ValueError("Expected a Cal-AM point shapefile with a defined CRS")
    points = points.to_crs(4326)
    required = set(CAL_AM_MSGB.values()) | set(CAL_AM_RB.values())
    if points["WELL"].duplicated().any() or points.geometry.is_empty.any() or points.geometry.isna().any():
        raise ValueError("Expected unique Cal-AM well names and valid point geometries")
    if not required.issubset(set(points["WELL"])):
        raise ValueError(f"Missing crosswalked Cal-AM wells: {required - set(points['WELL'])}")

    # -- Retain every shapefile point, including wells without a pumping-record match.
    transformer = Transformer.from_crs(4326, 2229, always_xy=True)
    locations = {}
    for _, point in points.iterrows():
        x, y = transformer.transform(point.geometry.x, point.geometry.y)
        locations[point["WELL"]] = {"shapefile_well": point["WELL"], "site": point["SITE"],
            "well_status": point["STATUS"], "source_detail": point["LOC_SRC"],
            "location_note": point["LOC_NOTE"], "state_well_id": point["STATEWELL"],
            "depth_ft_bgs": point["DEPTH_FT"], "capacity_gpm": point["CAPAC_GPM"],
            "lon": point.geometry.x, "lat": point.geometry.y, "shapefile_x_ft": x,
            "shapefile_y_ft": y, "match_status": "Unmatched", "gflow_imported": "No", "match_note": ""}
    locations["Patton 1"]["match_note"] = "Historical Patton record assigned to Patton 2; not used twice."
    return locations


def build_rows(source_rows, locations, basin, cal_am):
    # -- Keep one feature per located source well, including zero median wells for GIS.
    transformer = Transformer.from_crs(4326, 2229, always_xy=True)
    results, review = [], []
    combined = {}
    for row in source_rows:
        if basin == "RB" and row["subarea"] == "Main Basin":
            continue
        source_key = (row["record"], row.get("owner", "")) if basin == "RB" else row["record"]
        if source_key in combined:
            previous = combined[source_key]
            previous["values"] = [a + b for a, b in zip(previous["values"], row["values"])]
        else:
            combined[source_key] = row.copy()
    for row in combined.values():
        loc = match_main(row["record"], locations) if basin == "MSGB" else match_rb(row, locations)
        if loc is None:
            review.append({"basin": basin, "record": row["record"], "owner": row.get("owner", ""), "page": row["page"], "total_af": sum(row["values"]), "reason": "location not matched"})
            continue
        # -- Replace locations for uniquely crosswalked Cal-AM wells without changing pumping.
        cal_am_name = CAL_AM_MSGB.get(row["record"]) if basin == "MSGB" else CAL_AM_RB.get((row["owner"], key(row["record"])))
        if cal_am_name is not None:
            shape_loc = cal_am[cal_am_name]
            # -- Record the pre-override location so the distance is not calculated against itself.
            original_x, original_y = transformer.transform(loc["lon"], loc["lat"])
            shape_loc.update({"match_status": "Matched", "basin": basin,
                "pumping_record": row["record"], "matched_well_name": loc["well_id"],
                "pumping_report_name": row.get("report_well", row["record"]),
                "matched_owner": loc["owner"], "original_location_source": loc.get("location_source", "workbook"),
                "original_location_record": loc.get("location_record", loc.get("record", "")),
                "original_x_ft": original_x, "original_y_ft": original_y,
                "distance_ft": math.hypot(shape_loc["shapefile_x_ft"] - original_x,
                                          shape_loc["shapefile_y_ft"] - original_y),
                "median_pumping_afy": statistics.median(row["values"]),
                "min_pumping_afy": min(row["values"]), "max_pumping_afy": max(row["values"]),
                "gflow_imported": "Yes" if statistics.median(row["values"]) > 0 else "No",
                "pumping_pdf_page": row["page"]})
            if cal_am_name == "Patton 2":
                shape_loc["match_note"] = "Provisional identity: historical pumping record is Patton (1923)."
            loc = {**loc, "lat": shape_loc["lat"], "lon": shape_loc["lon"],
                   "location_source": "cal_am_shp", "location_record": cal_am_name,
                   "location_page": "", "location_detail": shape_loc["source_detail"]}
        x, y = transformer.transform(loc["lon"], loc["lat"])
        values = row["values"]
        results.append({"basin": basin, "record": row["record"], "well_id": loc["well_id"], "owner": loc["owner"], "subarea": row.get("subarea", ""), "latitude": loc["lat"], "longitude": loc["lon"], "x_ft": x, "y_ft": y, "location_source": loc.get("location_source", "workbook"), "location_record": loc.get("location_record", loc.get("record", "")), "location_page": loc.get("location_page", ""), "source_page": row["page"], "n_years": len(values), "median_afy": statistics.median(values), "min_afy": min(values), "max_afy": max(values), "annual_afy": values})
        results[-1]["location_detail"] = loc.get("location_detail", "")
    return results, review


def write_cal_am_crosswalk(cal_am):
    # -- Export one row per source shapefile well; unmatched comparisons remain blank.
    fields = ["shapefile_well", "site", "well_status", "match_status", "basin",
        "pumping_record", "matched_well_name", "pumping_report_name", "matched_owner",
        "distance_ft", "original_location_source", "original_location_record",
        "shapefile_x_ft", "shapefile_y_ft", "original_x_ft", "original_y_ft",
        "median_pumping_afy", "min_pumping_afy", "max_pumping_afy", "gflow_imported",
        "source_detail", "location_note", "state_well_id", "depth_ft_bgs", "capacity_gpm",
        "pumping_pdf_page", "match_note"]
    frame = pd.DataFrame(cal_am.values()).reindex(columns=fields)
    path = OUT / "cal_am_well_location_matches.xlsx"
    frame.to_excel(path, index=False, sheet_name="Well matches")
    print(path)


def write_outputs(rows, basin, years):
    # -- Write auditable well data, GFLOW import list, and EPSG:2229 point shapefile.
    stem = f"{basin.lower()}_median_pumping_{years[0].replace('-', '_')}_{years[-1].replace('-', '_')}"
    csv_path, wl_path, shp_path = OUT / f"{stem}.csv", GFLOW / f"{stem}.wl", GIS / f"{stem}.shp"
    fields = ["basin", "record", "well_id", "owner", "subarea", "latitude", "longitude", "x_ft", "y_ft", "location_source", "location_record", "location_detail", "location_page", "source_page", "n_years", "median_afy", "min_afy", "max_afy"] + [f"afy_{year.replace('-', '_')}" for year in years]
    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({**{name: row.get(name, "") for name in fields}, **{f"afy_{year.replace('-', '_')}": value for year, value in zip(years, row["annual_afy"])}})
    with wl_path.open("w", newline="", encoding="utf-8") as handle:
        for row in rows:
            if row["median_afy"] > 0:
                short_owner = key(row["owner"])[:8]
                well_label = f"MSGB_{label(row['record'])}" if basin == "MSGB" else f"RB_{short_owner}_{label(row['record'])}"
                handle.write(f"{row['x_ft']:.3f},{row['y_ft']:.3f},{row['median_afy'] * AFY_TO_CFD:.6f},1.00,{well_label}\r\n")
    gdf = gpd.GeoDataFrame([{**{k: v for k, v in row.items() if k != "annual_afy"}, "med_afy": row["median_afy"], "min_afy": row["min_afy"], "max_afy": row["max_afy"], "med_cfd": row["median_afy"] * AFY_TO_CFD, "n_years": row["n_years"]} for row in rows], geometry=gpd.points_from_xy([r["x_ft"] for r in rows], [r["y_ft"] for r in rows]), crs="EPSG:2229")
    gdf = gdf.rename(columns={"location_source": "loc_src", "location_record": "loc_rec", "location_detail": "loc_detail", "location_page": "loc_page", "source_page": "src_page"})
    gdf = gdf[["basin", "record", "well_id", "owner", "subarea", "loc_src", "loc_rec", "loc_detail", "loc_page", "src_page", "n_years", "med_afy", "min_afy", "max_afy", "med_cfd", "geometry"]]
    gdf.to_file(shp_path, driver="ESRI Shapefile", encoding="UTF-8")
    return csv_path, wl_path, shp_path


def main():
    # -- Build both basins and retain unmatched positive-rate records for review.
    for path in (OUT, GIS, GFLOW):
        path.mkdir(parents=True, exist_ok=True)
    all_review = []
    cal_am = cal_am_locations()
    for basin, source, locations, years in [("MSGB", main_production(), main_locations(), MAIN_YEARS), ("RB", rb_production(), rb_locations(), RB_YEARS)]:
        rows, review = build_rows(source, locations, basin, cal_am)
        all_review.extend(r for r in review if r["total_af"] > 0)
        paths = write_outputs(rows, basin, years)
        print(basin, "source", len(source), "matched", len(rows), "positive median", sum(r["median_afy"] > 0 for r in rows), "median total AFY", sum(r["median_afy"] for r in rows), "unmatched positive", sum(r["total_af"] > 0 for r in review))
        print(*paths, sep="\n")
        print("Cal-AM shapefile locations:", sum(r["location_source"] == "cal_am_shp" for r in rows))
    write_cal_am_crosswalk(cal_am)
    review_path = OUT / "median_pumping_unmatched_positive.csv"
    with review_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["basin", "record", "owner", "page", "total_af", "reason"])
        writer.writeheader()
        writer.writerows(all_review)
    combined_path = GFLOW / "combined_median_pumping.wl"
    with combined_path.open("w", newline="", encoding="utf-8") as handle:
        for name in ["msgb_median_pumping_2011_12_2014_15.wl", "rb_median_pumping_2011_2015.wl"]:
            for line in (GFLOW / name).read_text(encoding="utf-8").splitlines():
                handle.write(line + "\r\n")
    print(review_path)
    print(combined_path)


if __name__ == "__main__":
    main()
