#%%
"""
Capture-zone uncertainty for well 1902424 using the existing GFLOW decks.

Set SCENARIO to "k_only" or "k_porosity", then choose MODE below. The default
only prepares the K ensemble and its preview; it does not launch GFLOW.
"""

from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import csv
import hashlib
import json
import re
import subprocess
import tempfile

import matplotlib.pyplot as plt
import numpy as np
from scipy.special import ndtr, ndtri
from shapely import contains_xy
from shapely.affinity import translate
from shapely.geometry import MultiPoint, mapping, shape


#%% User settings

PROJECT_DIR = Path(__file__).resolve().parents[1]
GFLOW_DIR = PROJECT_DIR / "GFLOW"
MODEL_DAT = GFLOW_DIR / "9426a08.dat"
TRACE_DAT = GFLOW_DIR / "regrid.dat"
WELL_TABLE = PROJECT_DIR / "data/output/msgb_median_pumping_2011_12_2014_15.csv"
TARGET_WELL_ID = "1902424"
GFLOW_EXE = PROJECT_DIR / "executables/GFLOW/epa-gflow1/release/gflow2.exe"
OUT_DIR = PROJECT_DIR / "data/output/gflow_capture_zone_1902424_k"

SCENARIO = "k_only"  # "k_only" or "k_porosity"
MODE = "prepare"  # "prepare", "pilot", "run", "summarize", or "compare"
N_REALIZATIONS = 120
RANDOM_SEED = 20261029
K_MEDIAN_FT_DAY = 75.0
K_LOG_SIGMA = 0.9
K_MIN_FT_DAY = 10.0
K_MAX_FT_DAY = 500.0
POROSITY_BASE = 0.20
POROSITY_MIN = 0.10
POROSITY_MODE = 0.20
POROSITY_MAX = 0.35
TRACE_YEARS = 30
TRACE_STEP_FT = 100.0
MAX_WORKERS = 4
GFLOW_TIMEOUT_SECONDS = 300
PATH_BUFFER_FT = 100.0
GRID_CELL_FT = 200.0
PLOT_PADDING_FT = 2000.0
CRS = "EPSG:2229"

if SCENARIO not in ("k_only", "k_porosity"):
    raise ValueError("SCENARIO must be 'k_only' or 'k_porosity'")
VARY_POROSITY = SCENARIO == "k_porosity"
if VARY_POROSITY:
    OUT_DIR = PROJECT_DIR / "data/output/gflow_capture_zone_1902424_k_porosity"
if MODE == "pilot":
    name = "gflow_capture_zone_1902424_k_porosity_pilot" if VARY_POROSITY else "gflow_capture_zone_1902424_k_pilot"
    OUT_DIR = PROJECT_DIR / "data/output" / name
    N_REALIZATIONS = 6
    MAX_WORKERS = 2

FIGURES = PROJECT_DIR / "figures" / OUT_DIR.name


def read_required(path):
    if not path.is_file():
        raise FileNotFoundError(f"Required file is missing: {path}")
    return path.read_text(encoding="utf-8", errors="replace")


def deck_value(text, command):
    match = re.search(rf"^\s*{command}\s+(\S+)", text, re.MULTILINE | re.IGNORECASE)
    if not match:
        raise ValueError(f"Missing {command} in GFLOW deck")
    return match.group(1)


def model_origin(text):
    match = re.search(r"^\s*modelorigin\s+([-+\d.Ee]+)\s+([-+\d.Ee]+)", text, re.MULTILINE)
    if not match:
        raise ValueError("Missing modelorigin in model deck")
    return float(match.group(1)), float(match.group(2))


def trace_well(text):
    match = re.search(
        r"^\s*well\s+([-+\d.Ee]+)\s+([-+\d.Ee]+)\s+([-+\d.Ee]+)\s+(\d+)",
        text, re.MULTILINE,
    )
    if not match:
        raise ValueError("Missing traced well in trace deck")
    return float(match.group(1)), float(match.group(2)), int(match.group(4))


def target_well_local(model_text):
    # -- Locate well 1902424 from the shapefile-derived pumping table and verify the GFLOW deck.
    if not WELL_TABLE.is_file():
        raise FileNotFoundError(f"Required well-location table is missing: {WELL_TABLE}")
    with WELL_TABLE.open(newline="", encoding="utf-8") as file:
        matches = [row for row in csv.DictReader(file) if row["record"] == TARGET_WELL_ID]
    if len(matches) != 1:
        raise ValueError(f"Expected one location for well {TARGET_WELL_ID} in {WELL_TABLE}")
    origin_x, origin_y = model_origin(model_text)
    if matches[0]["location_source"] != "cal_am_shp":
        raise ValueError(f"Well {TARGET_WELL_ID} must have a Cal-AM shapefile location in the pumping input table")
    local_x = float(matches[0]["x_ft"]) - origin_x
    local_y = float(matches[0]["y_ft"]) - origin_y
    found = False
    for line in model_text.splitlines():
        parts = line.split()
        if len(parts) >= 5:
            try:
                x, y = float(parts[0]), float(parts[1])
            except ValueError:
                continue
            if abs(x - local_x) < 1 and abs(y - local_y) < 1 and parts[-1].startswith("WL_"):
                found = True
                break
    if not found:
        raise ValueError(f"Well {TARGET_WELL_ID} Cal-AM shapefile location does not match a model well. Import the updated pumping inputs in GFLOW and export the model deck before running uncertainty analysis.")
    return local_x, local_y


def input_signature():
    # -- Record the exact decks and assumptions used to generate the ensemble.
    model_text = read_required(MODEL_DAT)
    trace_text = read_required(TRACE_DAT)
    if not GFLOW_EXE.is_file():
        raise FileNotFoundError(f"Required GFLOW executable is missing: {GFLOW_EXE}")
    signature = {
        "model_sha256": hashlib.sha256(MODEL_DAT.read_bytes()).hexdigest(),
        "trace_sha256": hashlib.sha256(TRACE_DAT.read_bytes()).hexdigest(),
        "well_table_sha256": hashlib.sha256(WELL_TABLE.read_bytes()).hexdigest(),
        "gflow_exe_sha256": hashlib.sha256(GFLOW_EXE.read_bytes()).hexdigest(),
        "base_name": deck_value(model_text, "bfname"),
        "origin_ft": list(model_origin(model_text)),
        "trace_well": [*target_well_local(model_text), trace_well(trace_text)[2]],
        "target_well_id": TARGET_WELL_ID,
        "trace_years": TRACE_YEARS,
        "trace_step_ft": TRACE_STEP_FT,
        "n_realizations": N_REALIZATIONS,
        "random_seed": RANDOM_SEED,
        "k_median_ft_day": K_MEDIAN_FT_DAY,
        "k_log_sigma": K_LOG_SIGMA,
        "k_min_ft_day": K_MIN_FT_DAY,
        "k_max_ft_day": K_MAX_FT_DAY,
        "path_buffer_ft": PATH_BUFFER_FT,
        "grid_cell_ft": GRID_CELL_FT,
        "crs": CRS,
    }
    if VARY_POROSITY:
        signature.update({"porosity_base": POROSITY_BASE,
                          "porosity_min": POROSITY_MIN,
                          "porosity_mode": POROSITY_MODE,
                          "porosity_max": POROSITY_MAX,
                          "porosity_distribution": "triangular",
                          "k_porosity_pairing": "independent stratified draws"})
    return signature


def sample_k():
    # -- Stratify the bounded lognormal CDF for even coverage of its tails.
    if not (0 < K_MIN_FT_DAY < K_MEDIAN_FT_DAY < K_MAX_FT_DAY and K_LOG_SIGMA > 0):
        raise ValueError("K distribution settings must have positive ordered bounds and sigma")
    rng = np.random.default_rng(RANDOM_SEED)
    low = ndtr(np.log(K_MIN_FT_DAY / K_MEDIAN_FT_DAY) / K_LOG_SIGMA)
    high = ndtr(np.log(K_MAX_FT_DAY / K_MEDIAN_FT_DAY) / K_LOG_SIGMA)
    quantiles = (np.arange(N_REALIZATIONS) + rng.random(N_REALIZATIONS)) / N_REALIZATIONS
    rng.shuffle(quantiles)
    return K_MEDIAN_FT_DAY * np.exp(K_LOG_SIGMA * ndtri(low + quantiles * (high - low)))


def distribution_pdf(k):
    # -- Evaluate the normalized, bounded lognormal density for the preview.
    low = ndtr(np.log(K_MIN_FT_DAY / K_MEDIAN_FT_DAY) / K_LOG_SIGMA)
    high = ndtr(np.log(K_MAX_FT_DAY / K_MEDIAN_FT_DAY) / K_LOG_SIGMA)
    z = np.log(k / K_MEDIAN_FT_DAY) / K_LOG_SIGMA
    return np.exp(-z * z / 2) / (k * K_LOG_SIGMA * np.sqrt(2 * np.pi) * (high - low))


def sample_porosity():
    # -- Stratify a triangular effective-porosity distribution independently of K.
    if not (0 < POROSITY_MIN < POROSITY_MODE < POROSITY_MAX < 1):
        raise ValueError("Porosity bounds and mode must be ordered within (0, 1)")
    rng = np.random.default_rng(RANDOM_SEED + 1)
    q = (np.arange(N_REALIZATIONS) + rng.random(N_REALIZATIONS)) / N_REALIZATIONS
    rng.shuffle(q)
    width = POROSITY_MAX - POROSITY_MIN
    mode_fraction = (POROSITY_MODE - POROSITY_MIN) / width
    return np.where(q < mode_fraction,
                    POROSITY_MIN + np.sqrt(q * width * (POROSITY_MODE - POROSITY_MIN)),
                    POROSITY_MAX - np.sqrt((1 - q) * width * (POROSITY_MAX - POROSITY_MODE)))


def porosity_pdf(porosity):
    # -- Evaluate the triangular density used in the porosity preview.
    width = POROSITY_MAX - POROSITY_MIN
    return np.where(porosity <= POROSITY_MODE,
                    2 * (porosity - POROSITY_MIN) / (width * (POROSITY_MODE - POROSITY_MIN)),
                    2 * (POROSITY_MAX - porosity) / (width * (POROSITY_MAX - POROSITY_MODE)))


def plot_k_distribution(k_values):
    # -- Show the assumed density and actual sampled values on a logarithmic K axis.
    x = np.geomspace(K_MIN_FT_DAY, K_MAX_FT_DAY, 400)
    fig, ax = plt.subplots(figsize=(8, 4.5), layout="constrained")
    bins = np.geomspace(K_MIN_FT_DAY, K_MAX_FT_DAY, 18)
    ax.hist(k_values, bins=bins, density=True, color="#a9c9dc", edgecolor="white", label="Stratified sample")
    ax.plot(x, distribution_pdf(x), color="#153a57", lw=2.3, label="Assumed K density")
    ax.axvline(K_MEDIAN_FT_DAY, color="#b65c3a", ls="--", lw=1.5,
               label=f"Model K: {K_MEDIAN_FT_DAY:g} ft/day")
    ax.set_xscale("log")
    ax.set_xlabel("Hydraulic conductivity, K (ft/day)")
    ax.set_ylabel("Probability density (day/ft)")
    ax.set_title("Provisional hydraulic conductivity ensemble")
    ax.legend(frameon=False)
    ax.text(0.99, 0.97,
            f"n = {len(k_values)}  |  bounds: {K_MIN_FT_DAY:g}–{K_MAX_FT_DAY:g} ft/day",
            transform=ax.transAxes, ha="right", va="top", fontsize=9)
    FIGURES.mkdir(parents=True, exist_ok=True)
    fig.savefig(FIGURES / "k_distribution.png", dpi=220)
    plt.close(fig)


def plot_porosity_distribution(porosity_values):
    # -- Show the assumed effective porosity range and the selected values.
    x = np.linspace(POROSITY_MIN, POROSITY_MAX, 400)
    fig, ax = plt.subplots(figsize=(8, 4.5), layout="constrained")
    ax.hist(porosity_values, bins=np.linspace(POROSITY_MIN, POROSITY_MAX, 17),
            density=True, color="#bad7ce", edgecolor="white", label="Stratified sample")
    ax.plot(x, porosity_pdf(x), color="#20594f", lw=2.3, label="Assumed density")
    ax.axvline(POROSITY_BASE, color="#b65c3a", ls="--", lw=1.5,
               label=f"Model porosity: {POROSITY_BASE:g}")
    ax.set_xlabel("Effective porosity (fraction)")
    ax.set_ylabel("Probability density")
    ax.set_title("Provisional effective porosity ensemble")
    ax.legend(frameon=False)
    FIGURES.mkdir(parents=True, exist_ok=True)
    fig.savefig(FIGURES / "porosity_distribution.png", dpi=220)
    plt.close(fig)


def prepare():
    # -- Freeze model hashes, assumptions, and sampled inputs before any GFLOW run.
    signature = input_signature()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    config_path = OUT_DIR / "ensemble.json"
    manifest_path = OUT_DIR / "realizations.csv"
    if config_path.exists() or manifest_path.exists():
        if not (config_path.exists() and manifest_path.exists()):
            raise RuntimeError("Ensemble metadata is incomplete; inspect the output directory")
        if json.loads(config_path.read_text(encoding="utf-8")) != signature:
            raise RuntimeError("Existing ensemble has different inputs/settings; use a new OUT_DIR")
        print(f"Existing ensemble is ready: {manifest_path}")
        return
    k_values = sample_k()
    porosity_values = sample_porosity() if VARY_POROSITY else np.full(N_REALIZATIONS, POROSITY_BASE)
    with manifest_path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(["run_id", "k_ft_day", "porosity"] if VARY_POROSITY else ["run_id", "k_ft_day"])
        for i, (k, porosity) in enumerate(zip(k_values, porosity_values), 1):
            row = [f"run_{i:04d}", f"{k:.10f}"]
            if VARY_POROSITY:
                row.append(f"{porosity:.10f}")
            writer.writerow(row)
    config_path.write_text(json.dumps(signature, indent=2) + "\n", encoding="utf-8")
    plot_k_distribution(k_values)
    if VARY_POROSITY:
        plot_porosity_distribution(porosity_values)
    print(f"Prepared {len(k_values)} realizations in {manifest_path}; GFLOW was not run")


def load_ensemble():
    # -- Refuse to resume if the source decks, executable, or assumptions changed.
    config_path = OUT_DIR / "ensemble.json"
    manifest_path = OUT_DIR / "realizations.csv"
    if not config_path.exists() or not manifest_path.exists():
        raise FileNotFoundError("Run MODE = 'prepare' first")
    if json.loads(config_path.read_text(encoding="utf-8")) != input_signature():
        raise RuntimeError("Model inputs or ensemble settings changed; use a new OUT_DIR")
    with manifest_path.open(newline="", encoding="utf-8") as file:
        rows = [(row["run_id"], float(row["k_ft_day"]),
                 float(row["porosity"]) if VARY_POROSITY else POROSITY_BASE)
                for row in csv.DictReader(file)]
    if len(rows) != N_REALIZATIONS:
        raise ValueError("Realization count does not match ensemble metadata")
    return rows


def solve_deck(model_text, k, porosity=POROSITY_BASE):
    # -- Change regional K and, for joint runs, aquifer porosity.
    pattern = re.compile(r"(^\s*permeability\s+)([-+\d.Ee]+)(\s*$)", re.MULTILINE)
    altered, count = pattern.subn(lambda match: f"{match[1]}{k:.9E}{match[3]}", model_text, count=1)
    if count != 1:
        raise ValueError("Expected one aquifer permeability command")
    if VARY_POROSITY:
        pattern = re.compile(r"(^\s*porosity\s+)([-+\d.Ee]+)(\s*$)", re.MULTILINE)
        altered, count = pattern.subn(lambda match: f"{match[1]}{porosity:.9E}{match[3]}",
                                      altered, count=1)
        if count != 1:
            raise ValueError("Expected one aquifer porosity command")

    # -- Remove nonessential test-point extraction before solving.
    source_lines = altered.splitlines()
    extract_at = next((i for i, line in enumerate(source_lines)
                       if line.strip().lower() == "extract"), None)
    grid_at = next((i for i, line in enumerate(source_lines)
                    if line.strip().lower() == "grid" and extract_at is not None and i > extract_at), None)
    if extract_at is None or grid_at is None:
        raise ValueError("Expected extract followed by grid in model deck")
    source_lines = source_lines[:extract_at] + source_lines[grid_at:]

    # -- Stop after the first saved solution; no gridding export or tracing.
    lines = []
    waiting_for_answer = False
    for line in source_lines:
        lines.append(line)
        if re.match(r"^\s*save\s+\S+\s*$", line, re.IGNORECASE):
            waiting_for_answer = True
        elif waiting_for_answer and line.strip().lower() == "y":
            return "\n".join(lines + ["stop", ""])
    raise ValueError("Could not find first save confirmation in model deck")


def trace_deck(trace_text, model_text):
    # -- Trace the verified target well for the configured travel-time horizon.
    lines = trace_text.splitlines()
    start = next((i for i, line in enumerate(lines) if line.strip().lower() == "trace"), None)
    if start is None:
        raise ValueError("No trace command in trace deck")
    prefix = lines[:next(i for i, line in enumerate(lines) if line.strip().lower().startswith("load ")) + 1]
    deck = "\n".join(prefix + lines[start:]) + "\n"
    x, y = target_well_local(model_text)
    well_pattern = re.compile(r"(^\s*well\s+)[-+\d.Ee]+\s+[-+\d.Ee]+(\s+[-+\d.Ee]+\s+\d+\s*$)", re.MULTILINE)
    deck, n_well = well_pattern.subn(lambda match: f"{match[1]}{x:.6E} {y:.6E}{match[2]}", deck)
    time_pattern = re.compile(r"(^\s*time\s+)[-+\d.Ee]+(\s*$)", re.MULTILINE)
    deck, n_time = time_pattern.subn(lambda match: f"{match[1]}{TRACE_YEARS * 365:.0f}{match[2]}", deck)
    step_pattern = re.compile(r"(^\s*step\s+)[-+\d.Ee]+(\s*$)", re.MULTILINE)
    deck, n_step = step_pattern.subn(lambda match: f"{match[1]}{TRACE_STEP_FT:g}{match[2]}", deck)
    if (n_well, n_time, n_step) != (1, 1, 1):
        raise ValueError("Expected one well, time, and step command in trace deck")
    return deck


def run_gflow(run_dir, deck_name):
    # -- Execute one isolated GFLOW command deck and retain logs only on failure.
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    result = subprocess.run([str(GFLOW_EXE), deck_name], cwd=run_dir, text=True,
                            capture_output=True, timeout=GFLOW_TIMEOUT_SECONDS,
                            creationflags=flags)
    if result.returncode:
        raise RuntimeError(f"{deck_name}: exit {result.returncode}\n{result.stdout[-2000:]}\n{result.stderr[-2000:]}")


def parse_pathline(path):
    # -- Read XY and particle termination summaries; discard full histories afterward.
    if not path.is_file():
        raise FileNotFoundError(f"GFLOW did not create {path.name}")
    points = []
    end_times = []
    end_flags = []
    with path.open(encoding="utf-8", errors="replace") as file:
        for line in file:
            parts = line.split()
            if not parts:
                continue
            if parts[0] in ("START", "END"):
                points.append((float(parts[1]), float(parts[2])))
                if parts[0] == "END":
                    end_times.append(float(parts[4]))
                    end_flags.append(int(parts[-3]))
            elif re.match(r"^[-+\d.]", parts[0]):
                points.append((float(parts[0]), float(parts[1])))
    if len(points) < 3 or not end_times:
        raise ValueError(f"Too few completed pathlines in {path}")
    return points, np.array(end_times), end_flags


def run_one(run_id, k, porosity, model_text, trace_text, base_name, origin):
    # -- Use a private temporary work directory so concurrent GFLOW processes cannot collide.
    result_path = OUT_DIR / "polygons" / f"{run_id}.geojson"
    if result_path.exists():
        return run_id, "already complete"
    try:
        with tempfile.TemporaryDirectory(prefix=f"{run_id}_", dir=OUT_DIR) as scratch:
            run_dir = Path(scratch)
            (run_dir / "solve.dat").write_text(solve_deck(model_text, k, porosity), encoding="utf-8")
            (run_dir / "trace.dat").write_text(trace_deck(trace_text, model_text), encoding="utf-8")
            run_gflow(run_dir, "solve.dat")
            solution = run_dir / f"{base_name.upper()}.SOL"
            if not solution.exists():
                raise FileNotFoundError(f"GFLOW did not create {solution.name}")
            run_gflow(run_dir, "trace.dat")
            points, end_times, end_flags = parse_pathline(run_dir / f"{base_name.upper()}.PTH")
            polygon = MultiPoint(points).convex_hull.buffer(PATH_BUFFER_FT)
            if polygon.is_empty or polygon.area <= 0:
                raise ValueError("Empty capture-zone polygon")
            polygon = translate(polygon, xoff=origin[0], yoff=origin[1])
            properties = {"run_id": run_id, "k_ft_day": k,
                          "n_path_points": len(points), "area_sq_ft": polygon.area,
                          "n_particles": len(end_times),
                          "end_time_min_days": float(end_times.min()),
                          "end_time_median_days": float(np.median(end_times)),
                          "end_time_max_days": float(end_times.max()),
                          "n_time_limited": end_flags.count(0),
                          "n_aquifer_top": end_flags.count(5),
                          "other_end_flags": sorted(set(end_flags) - {0, 5})}
            if VARY_POROSITY:
                properties["porosity"] = porosity
            feature = {"type": "Feature", "geometry": mapping(polygon),
                       "properties": properties}
            temporary = result_path.with_suffix(".tmp")
            temporary.write_text(json.dumps(feature), encoding="utf-8")
            temporary.replace(result_path)
        return run_id, "complete"
    except Exception as error:
        error_path = OUT_DIR / "failures" / f"{run_id}.txt"
        error_path.parent.mkdir(exist_ok=True)
        error_path.write_text(f"K = {k:.10f} ft/day; porosity = {porosity:.10f}\n"
                              f"{type(error).__name__}: {error}\n", encoding="utf-8")
        return run_id, f"FAILED: {error}"


def run_ensemble():
    # -- Run only missing realizations and keep compact polygon outputs.
    rows = load_ensemble()
    (OUT_DIR / "polygons").mkdir(exist_ok=True)
    model_text = read_required(MODEL_DAT)
    trace_text = read_required(TRACE_DAT)
    base_name = deck_value(model_text, "bfname")
    origin = model_origin(model_text)
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        futures = [pool.submit(run_one, run_id, k, porosity, model_text, trace_text,
                               base_name, origin)
                   for run_id, k, porosity in rows]
        for future in as_completed(futures):
            run_id, status = future.result()
            print(f"{run_id}: {status}", flush=True)
    completed = len(list((OUT_DIR / "polygons").glob("run_*.geojson")))
    print(f"Capture polygons: {completed}/{len(rows)}")


def summarize():
    # -- Count polygon membership at grid-cell centers; denominator is all planned runs.
    rows = load_ensemble()
    polygons = []
    metrics = []
    for run_id, k, porosity in rows:
        path = OUT_DIR / "polygons" / f"{run_id}.geojson"
        if not path.exists():
            raise FileNotFoundError(f"Missing {run_id} polygon; finish MODE = 'run' first")
        feature = json.loads(path.read_text(encoding="utf-8"))
        properties = feature["properties"]
        if (properties["run_id"] != run_id or
            not np.isclose(properties["k_ft_day"], k) or
            (VARY_POROSITY and not np.isclose(properties["porosity"], porosity))):
            raise ValueError(f"Polygon metadata disagrees with manifest: {path}")
        metrics.append({"run_id": run_id, "k_ft_day": k, "porosity": porosity,
                        "area_sq_ft": properties["area_sq_ft"],
                        "n_particles": properties["n_particles"],
                        "end_time_min_days": properties["end_time_min_days"],
                        "end_time_median_days": properties["end_time_median_days"],
                        "end_time_max_days": properties["end_time_max_days"],
                        "n_time_limited": properties["n_time_limited"],
                        "n_aquifer_top": properties["n_aquifer_top"],
                        "other_end_flags": properties["other_end_flags"]})
        polygons.append(shape(feature["geometry"]))
    with (OUT_DIR / "run_metrics.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=list(metrics[0]))
        writer.writeheader()
        writer.writerows(metrics)
    bounds = np.array([polygon.bounds for polygon in polygons])
    xmin, ymin = np.floor((bounds[:, :2].min(axis=0) - PLOT_PADDING_FT) / GRID_CELL_FT) * GRID_CELL_FT
    xmax, ymax = np.ceil((bounds[:, 2:].max(axis=0) + PLOT_PADDING_FT) / GRID_CELL_FT) * GRID_CELL_FT
    x = np.arange(xmin + GRID_CELL_FT / 2, xmax, GRID_CELL_FT)
    y = np.arange(ymin + GRID_CELL_FT / 2, ymax, GRID_CELL_FT)
    xx, yy = np.meshgrid(x, y)
    counts = np.zeros(xx.shape, dtype=np.uint16)
    for polygon in polygons:
        counts += contains_xy(polygon, xx, yy)
    probability = counts.astype(np.float32) / len(polygons)
    np.savez_compressed(OUT_DIR / "capture_probability.npz", x_ft=x, y_ft=y,
                        count=counts, probability=probability, n_realizations=len(polygons), crs=CRS)

    # -- Plot capture frequency with the distributions used in this ensemble.
    if VARY_POROSITY:
        fig, (ax, k_ax, p_ax) = plt.subplots(1, 3, figsize=(15, 6),
                                            gridspec_kw={"width_ratios": [1.6, 1, 1]},
                                            layout="constrained")
    else:
        fig, (ax, k_ax) = plt.subplots(1, 2, figsize=(12, 6),
                                      gridspec_kw={"width_ratios": [1.5, 1]},
                                      layout="constrained")
    levels = [0, .05, .2, .5, .8, 1.00001]
    colors = ["#e8eff4", "#b9d5e5", "#78b0ce", "#347caa", "#16496d"]
    masked = np.ma.masked_where(counts == 0, probability)
    ax.contourf(xx, yy, masked, levels=levels, colors=colors)
    model_text = read_required(MODEL_DAT)
    well_x, well_y = target_well_local(model_text)
    origin_x, origin_y = model_origin(model_text)
    ax.scatter(well_x + origin_x, well_y + origin_y, c="#c13e31", s=55,
               edgecolors="white", zorder=5)
    ax.set_aspect("equal")
    ax.ticklabel_format(style="plain", useOffset=False)
    ax.set_xlabel("State Plane easting (ft)")
    ax.set_ylabel("State Plane northing (ft)")
    ax.set_title("Capture frequency across realizations")
    ax.annotate("Well 1902424", (well_x + origin_x, well_y + origin_y),
                xytext=(7, 7), textcoords="offset points", fontsize=9)
    from matplotlib.patches import Patch
    handles = [Patch(facecolor=color, label=label) for color, label in zip(
        colors, ["0–5%", "5–20%", "20–50%", "50–80%", "80–100%"]) ]
    ax.legend(handles=handles, title="Fraction of runs", frameon=True, loc="lower left")
    k_values = np.array([k for _, k, _ in rows])
    k_ax.hist(k_values, bins=np.geomspace(K_MIN_FT_DAY, K_MAX_FT_DAY, 18), density=True,
              color="#a9c9dc", edgecolor="white")
    k_grid = np.geomspace(K_MIN_FT_DAY, K_MAX_FT_DAY, 400)
    k_ax.plot(k_grid, distribution_pdf(k_grid), color="#153a57", lw=2)
    k_ax.axvline(K_MEDIAN_FT_DAY, color="#b65c3a", ls="--")
    k_ax.set_xscale("log")
    k_ax.set_xlabel("K (ft/day)")
    k_ax.set_ylabel("Probability density (day/ft)")
    k_ax.set_title("Assumed hydraulic conductivity")
    if VARY_POROSITY:
        porosity_values = np.array([porosity for _, _, porosity in rows])
        p_ax.hist(porosity_values, bins=np.linspace(POROSITY_MIN, POROSITY_MAX, 17),
                  density=True, color="#bad7ce", edgecolor="white")
        p_grid = np.linspace(POROSITY_MIN, POROSITY_MAX, 400)
        p_ax.plot(p_grid, porosity_pdf(p_grid), color="#20594f", lw=2)
        p_ax.axvline(POROSITY_BASE, color="#b65c3a", ls="--")
        p_ax.set_xlabel("Effective porosity")
        p_ax.set_ylabel("Probability density")
        p_ax.set_title("Assumed effective porosity")
    uncertainty = "K + porosity" if VARY_POROSITY else "K-only"
    fig.suptitle(f"Well {TARGET_WELL_ID} | {TRACE_YEARS}-year {uncertainty} capture zone | n = {len(polygons)}")
    FIGURES.mkdir(parents=True, exist_ok=True)
    fig.savefig(FIGURES / "capture_zone_summary.png", dpi=240)
    plt.close(fig)
    print(f"Wrote summary to {OUT_DIR}")


def compare_scenarios():
    # -- Compare the paired K-only and K-plus-porosity results on their shared grid.
    base_dir = PROJECT_DIR / "data/output/gflow_capture_zone_1902424_k"
    joint_dir = PROJECT_DIR / "data/output/gflow_capture_zone_1902424_k_porosity"
    base_grid = base_dir / "capture_probability.npz"
    joint_grid = joint_dir / "capture_probability.npz"
    if not base_grid.is_file() or not joint_grid.is_file():
        raise FileNotFoundError("Both corrected 1902424 scenario grids are required for comparison")
    base = np.load(base_grid)
    joint = np.load(joint_grid)
    x, y = base["x_ft"], base["y_ft"]
    if not np.array_equal(x, joint["x_ft"]) or not np.array_equal(y, joint["y_ft"]):
        raise ValueError("Scenario grids differ; compare them on a common grid")
    with (base_dir / "run_metrics.csv").open(newline="", encoding="utf-8") as file:
        base_rows = list(csv.DictReader(file))
    with (joint_dir / "run_metrics.csv").open(newline="", encoding="utf-8") as file:
        joint_rows = list(csv.DictReader(file))
    if len(base_rows) != len(joint_rows) or any(
        a["run_id"] != b["run_id"] or a["k_ft_day"] != b["k_ft_day"]
        for a, b in zip(base_rows, joint_rows)
    ):
        raise ValueError("The K values are not paired across scenarios")
    comparison = []
    for a, b in zip(base_rows, joint_rows):
        comparison.append({"run_id": a["run_id"], "k_ft_day": a["k_ft_day"],
                           "porosity": b["porosity"],
                           "base_area_sq_ft": a["area_sq_ft"],
                           "joint_area_sq_ft": b["area_sq_ft"],
                           "area_change_percent": 100 * (float(b["area_sq_ft"]) /
                                                         float(a["area_sq_ft"]) - 1),
                           "joint_time_limited_particles": b["n_time_limited"]})
    with (joint_dir / "paired_comparison.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=list(comparison[0]))
        writer.writeheader()
        writer.writerows(comparison)

    # -- Plot capture frequency in each scenario and the added porosity effect.
    difference = joint["probability"] - base["probability"]
    fig, axes = plt.subplots(2, 2, figsize=(12, 10), layout="constrained")
    extent = [x[0] - GRID_CELL_FT / 2, x[-1] + GRID_CELL_FT / 2,
              y[0] - GRID_CELL_FT / 2, y[-1] + GRID_CELL_FT / 2]
    positive_rows, positive_cols = np.where((base["count"] + joint["count"]) > 0)
    xlim = (x[positive_cols.min()] - 500, x[positive_cols.max()] + 500)
    ylim = (y[positive_rows.min()] - 500, y[positive_rows.max()] + 500)
    delta_limit = max(0.05, np.ceil(np.max(np.abs(difference)) * 20) / 20)
    well_x, well_y = target_well_local(read_required(MODEL_DAT))
    origin_x, origin_y = model_origin(read_required(MODEL_DAT))
    for ax, values, title in zip(axes.flat[:3],
                                 (base["probability"], joint["probability"], difference),
                                 ("K only", "K + porosity", "Joint minus K-only")):
        if title == "Joint minus K-only":
            image = ax.imshow(values, origin="lower", extent=extent, cmap="RdBu_r",
                              vmin=-delta_limit, vmax=delta_limit)
        else:
            image = ax.imshow(np.ma.masked_where(values == 0, values), origin="lower",
                              extent=extent, cmap="Blues", vmin=0, vmax=1)
        ax.scatter(well_x + origin_x, well_y + origin_y, c="#c13e31", s=35,
                   edgecolors="white", zorder=5)
        ax.set_aspect("equal")
        ax.set_xlim(xlim)
        ax.set_ylim(ylim)
        from matplotlib.ticker import FuncFormatter
        ax.xaxis.set_major_formatter(FuncFormatter(lambda value, _: f"{value / 1000:.1f}"))
        ax.yaxis.set_major_formatter(FuncFormatter(lambda value, _: f"{value / 1000:.1f}"))
        ax.set_title(title)
        ax.set_xlabel("Easting (1,000 ft)")
        ax.set_ylabel("Northing (1,000 ft)")
        fig.colorbar(image, ax=ax, shrink=0.8, label="Capture fraction" if title != "Joint minus K-only" else "Fraction change")
    p = np.array([float(row["porosity"]) for row in comparison])
    area_change = np.array([float(row["area_change_percent"]) for row in comparison])
    axes[1, 1].scatter(p, area_change, s=20, alpha=0.7, color="#20594f")
    axes[1, 1].axhline(0, color="0.5", lw=1)
    axes[1, 1].axvline(POROSITY_BASE, color="#b65c3a", ls="--", lw=1)
    axes[1, 1].set_xlabel("Effective porosity")
    axes[1, 1].set_ylabel("Paired capture-area change (%)")
    axes[1, 1].set_title("Effect on individual extents")
    fig.suptitle(f"Well {TARGET_WELL_ID} | {TRACE_YEARS}-year paired scenario comparison | n = {len(comparison)}")
    figure_dir = PROJECT_DIR / "figures" / joint_dir.name
    figure_dir.mkdir(parents=True, exist_ok=True)
    fig.savefig(figure_dir / "paired_comparison.png", dpi=220)
    plt.close(fig)
    print(f"Wrote paired comparison to {joint_dir}")


if __name__ == "__main__":
    if MODE == "prepare":
        prepare()
    elif MODE == "pilot":
        prepare()
        run_ensemble()
        summarize()
    elif MODE == "run":
        run_ensemble()
    elif MODE == "summarize":
        summarize()
    elif MODE == "compare":
        compare_scenarios()
    else:
        raise ValueError("MODE must be 'prepare', 'pilot', 'run', 'summarize', or 'compare'")
