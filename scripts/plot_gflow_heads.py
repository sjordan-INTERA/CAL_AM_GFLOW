"""Plot simulated heads and observed-head residuals from the latest GFLOW run."""

from pathlib import Path

import geopandas as gpd
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
GFLOW = ROOT / "GFLOW"
FIGURES = ROOT / "figures"
DATA = ROOT / "data/output"
GIS = ROOT / "gis/output"
GFLOW_INPUT = ROOT / "data/gflow_input"
MISSING_HEAD = -9999.0
CONTOUR_INTERVAL = 100


def latest_run():
    # -- Find the newest complete set of GFLOW text exports.
    runs = []
    for dat_file in GFLOW.glob("*.dat"):
        if dat_file.name.lower() == "regrid.dat" or dat_file.name.startswith("_"):
            continue
        grid_file = next((p for p in GFLOW.glob("*.GRD") if p.stem.lower() == dat_file.stem.lower()), None)
        extract_file = next((p for p in GFLOW.glob("*.XTR") if p.stem.lower() == dat_file.stem.lower()), None)
        if grid_file and extract_file:
            runs.append((grid_file.stat().st_mtime, dat_file, grid_file, extract_file))
    if not runs:
        raise FileNotFoundError("No GFLOW run has matching .dat, .GRD, and .XTR files")
    return max(runs)


def read_grid(grid_file):
    # -- Read the Surfer ASCII grid and place it in State Plane coordinates.
    with grid_file.open() as file:
        if file.readline().strip() != "DSAA":
            raise ValueError(f"Expected a Surfer ASCII grid: {grid_file}")
        nx, ny = map(int, file.readline().split())
        xmin, xmax = map(float, file.readline().split())
        ymin, ymax = map(float, file.readline().split())
        file.readline()
        heads = np.fromstring(file.read(), sep=" ")
    if heads.size != nx * ny:
        raise ValueError(f"Expected {nx * ny} head values; found {heads.size}")
    heads = heads.reshape(ny, nx)
    heads[heads <= MISSING_HEAD + 1] = np.nan
    x = np.linspace(xmin, xmax, nx)
    y = np.linspace(ymin, ymax, ny)
    return x, y, heads


def read_origin(dat_file):
    # -- Recover the model-local to State Plane coordinate offset.
    for line in dat_file.read_text(errors="ignore").splitlines():
        if line.strip().lower().startswith("modelorigin"):
            return np.array([float(value) for value in line.split()[1:3]])
    raise ValueError(f"No modelorigin found in {dat_file}")


def read_simulated_heads(extract_file, origin):
    # -- Keep the calculated heads at GFLOW test points.
    rows = []
    for line in extract_file.read_text(errors="ignore").splitlines():
        if not line.startswith("@"):
            continue
        fields = [field.strip() for field in line[1:].split(",")]
        if len(fields) < 15 or not fields[-1].startswith("TP_"):
            continue
        rows.append((float(fields[0]) + origin[0], float(fields[1]) + origin[1], float(fields[8])))
    if not rows:
        raise ValueError(f"No extracted test-point heads found in {extract_file}")
    return pd.DataFrame(rows, columns=["x", "y", "simulated_head_ft"])


def read_observed_heads():
    # -- Read the two observation lists loaded into the GFLOW model.
    rows = []
    sources = [
        ("MSGB", GFLOW_INPUT / "figure_5_11_observed_heads_2015.tp"),
        ("RB", GFLOW_INPUT / "raymond_basin_observed_water_levels.tp"),
    ]
    for basin, tp_file in sources:
        for line in tp_file.read_text(errors="ignore").splitlines():
            fields = [field.strip() for field in line.split(",")]
            if len(fields) < 6:
                continue
            rows.append((basin, fields[-1], float(fields[0]), float(fields[1]), float(fields[2])))
    return pd.DataFrame(rows, columns=["basin", "name", "x", "y", "observed_head_ft"])


def match_heads(observed, simulated):
    # -- Pair observations to GFLOW results by location, allowing export rounding.
    observed_xy = observed[["x", "y"]].to_numpy()
    simulated_xy = simulated[["x", "y"]].to_numpy()
    distances = np.linalg.norm(observed_xy[:, None, :] - simulated_xy[None, :, :], axis=2)
    nearest = distances.argmin(axis=1)
    paired = observed.copy()
    paired["match_distance_ft"] = distances[np.arange(len(observed)), nearest]
    paired["simulated_head_ft"] = simulated["simulated_head_ft"].to_numpy()[nearest]
    matched = paired.loc[paired["match_distance_ft"] <= 2].copy()
    unmatched = paired.loc[paired["match_distance_ft"] > 2].drop(columns="simulated_head_ft").copy()
    if matched.empty:
        raise ValueError("No observations matched extracted test-point coordinates within 2 ft")
    if len(set(nearest[distances[np.arange(len(observed)), nearest] <= 2])) != len(simulated):
        raise ValueError("Some extracted test points have no matching observation")
    matched["residual_ft"] = matched["simulated_head_ft"] - matched["observed_head_ft"]
    return matched, unmatched


def make_figures(x, y, heads, origin, matched, run_name):
    # -- Draw the model head contours on the valid GFLOW grid.
    xx, yy = np.meshgrid(x + origin[0], y + origin[1])
    levels = np.arange(
        np.floor(np.nanmin(heads) / CONTOUR_INTERVAL) * CONTOUR_INTERVAL,
        np.ceil(np.nanmax(heads) / CONTOUR_INTERVAL) * CONTOUR_INTERVAL + CONTOUR_INTERVAL,
        CONTOUR_INTERVAL,
    )
    fig, ax = plt.subplots(figsize=(10, 6))
    grid = ax.pcolormesh(xx, yy, heads, cmap="viridis", shading="auto")
    contour = ax.contour(xx, yy, heads, levels=levels, colors="black", linewidths=0.7)
    fig.colorbar(grid, ax=ax, label="Simulated head (ft)")
    for basin, marker in [("MSGB", "o"), ("RB", "s")]:
        points = matched.loc[matched["basin"] == basin]
        ax.scatter(points["x"], points["y"], s=16, marker=marker, label=f"{basin} observations")
    ax.set(xlabel="State Plane x (ft)", ylabel="State Plane y (ft)", title=f"GFLOW simulated head (ft) — {run_name}")
    ax.set_aspect("equal")
    ax.legend()
    fig.tight_layout()
    contour_path = FIGURES / "gflow_head_contours.png"
    fig.savefig(contour_path, dpi=200)
    plt.close(fig)

    # -- Map simulated minus observed head at each matched observation.
    fig, ax = plt.subplots(figsize=(10, 6))
    limit = np.ceil(np.abs(matched["residual_ft"]).max() / 25) * 25
    for basin, marker in [("MSGB", "o"), ("RB", "s")]:
        points = matched.loc[matched["basin"] == basin]
        scatter = ax.scatter(
            points["x"], points["y"], c=points["residual_ft"], s=45,
            marker=marker, cmap="RdBu_r", vmin=-limit, vmax=limit,
            edgecolors="black", linewidths=0.4, label=f"{basin} (n={len(points)})",
        )
    fig.colorbar(scatter, ax=ax, label="Simulated − observed head (ft)")
    ax.set(xlabel="State Plane x (ft)", ylabel="State Plane y (ft)", title=f"GFLOW head residuals — {run_name}")
    ax.set_aspect("equal")
    ax.legend()
    fig.tight_layout()
    residual_path = FIGURES / "gflow_head_residuals_map.png"
    fig.savefig(residual_path, dpi=200)
    plt.close(fig)

    # -- Compare heads with a one-to-one line and show the residual distribution.
    fig, (ax, hist_ax) = plt.subplots(1, 2, figsize=(11, 5), gridspec_kw={"width_ratios": [1.2, 1]})
    for basin, marker in [("MSGB", "o"), ("RB", "s")]:
        points = matched.loc[matched["basin"] == basin]
        ax.scatter(points["observed_head_ft"], points["simulated_head_ft"], marker=marker, label=basin)
    low = min(matched["observed_head_ft"].min(), matched["simulated_head_ft"].min())
    high = max(matched["observed_head_ft"].max(), matched["simulated_head_ft"].max())
    margin = (high - low) * 0.03
    ax.plot([low - margin, high + margin], [low - margin, high + margin], color="black", linewidth=1)
    ax.set(
        xlim=(low - margin, high + margin), ylim=(low - margin, high + margin),
        xlabel="Observed head (ft)", ylabel="Simulated head (ft)", title="Observed vs. simulated",
    )
    ax.set_aspect("equal", adjustable="box")
    ax.legend()
    bins = np.arange(
        np.floor(matched["residual_ft"].min() / 20) * 20,
        np.ceil(matched["residual_ft"].max() / 20) * 20 + 20,
        20,
    )
    for basin in ["MSGB", "RB"]:
        points = matched.loc[matched["basin"] == basin]
        hist_ax.hist(points["residual_ft"], bins=bins, alpha=0.6, label=basin)
    hist_ax.axvline(0, color="black", linewidth=1)
    hist_ax.set(xlabel="Simulated − observed head (ft)", ylabel="Count", title="Head residuals")
    hist_ax.legend()
    fig.suptitle(f"GFLOW head comparison — {run_name}")
    fig.tight_layout()
    comparison_path = FIGURES / "gflow_head_observed_vs_simulated.png"
    fig.savefig(comparison_path, dpi=200)
    plt.close(fig)
    return contour_path, residual_path, comparison_path


def make_basin_residual_maps(x, y, heads, origin, matched, run_name):
    # -- Show each basin at its own scale and label the largest distinct residuals.
    xx, yy = np.meshgrid(x + origin[0], y + origin[1])
    limit = np.ceil(matched["residual_ft"].abs().max() / 10) * 10
    paths = []
    for basin in ["MSGB", "RB"]:
        fig, ax = plt.subplots(figsize=(9, 7))
        points = matched.loc[matched["basin"] == basin]
        scatter = ax.scatter(
            points["x"], points["y"], c=points["residual_ft"],
            cmap="RdBu_r", vmin=-limit, vmax=limit, s=65, edgecolors="black",
        )
        labels = points.assign(abs_residual=points["residual_ft"].abs())
        labels = labels.sort_values("abs_residual", ascending=False).drop_duplicates(["x", "y"]).head(8)
        for i, point in enumerate(labels.itertuples()):
            ax.annotate(point.name, (point.x, point.y), xytext=(5, 5 + 12 * (i % 3)), textcoords="offset points", fontsize=8)
        margin = 0.08 * max(points["x"].max() - points["x"].min(), points["y"].max() - points["y"].min())
        ax.set_xlim(points["x"].min() - margin, points["x"].max() + margin)
        ax.set_ylim(points["y"].min() - margin, points["y"].max() + margin)
        low = np.floor(points["simulated_head_ft"].min() / 100) * 100
        high = np.ceil(points["simulated_head_ft"].max() / 100) * 100
        ax.contour(xx, yy, heads, levels=np.arange(low, high + 100, 100), colors="0.65", linewidths=0.7)
        ax.set_aspect("equal")
        ax.set(xlabel="State Plane x (ft)", ylabel="State Plane y (ft)", title=f"{basin} residuals (ft)")
        fig.colorbar(scatter, ax=ax, label="Simulated − observed head (ft)")
        fig.suptitle(f"GFLOW head residuals — {run_name}")
        path = FIGURES / f"gflow_head_residuals_{basin.lower()}.png"
        fig.savefig(path, dpi=200, bbox_inches="tight")
        plt.close(fig)
        paths.append(path)
    return paths


def plot_head_fit(points, title, output_path):
    # -- Plot the matched heads and the one-to-one reference line.
    observed = points["observed_head_ft"].to_numpy()
    simulated = points["simulated_head_ft"].to_numpy()
    errors = simulated - observed
    me = errors.mean()
    rmse = np.sqrt(np.mean(errors ** 2))
    r2 = 1 - np.sum(errors ** 2) / np.sum((observed - observed.mean()) ** 2)

    fig, ax = plt.subplots()
    for basin, color in [("MSGB", "#1b9e77"), ("RB", "#d95f02")]:
        basin_points = points.loc[points["basin"] == basin]
        if not basin_points.empty:
            ax.scatter(basin_points["observed_head_ft"], basin_points["simulated_head_ft"],
                       marker="o", color=color, label=f"{basin} (n={len(basin_points)})")

    low = min(points["observed_head_ft"].min(), points["simulated_head_ft"].min())
    high = max(points["observed_head_ft"].max(), points["simulated_head_ft"].max())
    margin = 0.05 * (high - low)
    limits = (low - margin, high + margin)
    ax.plot(limits, limits, color="black", linestyle="--", linewidth=1)
    ax.set(xlim=limits, ylim=limits, xlabel="Observed head (ft)",
           ylabel="Simulated head (ft)", title=title)
    ax.set_aspect("equal", adjustable="box")
    ax.grid(True)
    ax.text(0.05, 0.95, f"R² = {r2:.3f}\nME = {me:.1f} ft\nRMSE = {rmse:.1f} ft",
            transform=ax.transAxes, va="top",
            bbox={"facecolor": "white", "edgecolor": "black", "alpha": 0.8, "linewidth": 1})
    legend = ax.legend(frameon=True, framealpha=0.8, facecolor="white", edgecolor="black")
    legend.get_frame().set_linewidth(1)
    fig.tight_layout()
    fig.savefig(output_path, dpi=200)
    plt.close(fig)




def main():
    # -- Read the latest complete GFLOW run and pair its results with observations.
    _, dat_file, grid_file, extract_file = latest_run()
    origin = read_origin(dat_file)
    x, y, heads = read_grid(grid_file)
    observed = read_observed_heads()
    simulated = read_simulated_heads(extract_file, origin)
    matched, unmatched = match_heads(observed, simulated)

    # -- Save plots and the paired values used to calculate residuals.
    FIGURES.mkdir(exist_ok=True)
    figure_paths = make_figures(x, y, heads, origin, matched, dat_file.stem)
    basin_map_paths = make_basin_residual_maps(x, y, heads, origin, matched, dat_file.stem)
    DATA.mkdir(exist_ok=True, parents=True)
    GIS.mkdir(exist_ok=True, parents=True)
    table_path = DATA / "gflow_head_residuals.csv"
    matched.to_csv(table_path, index=False)
    unmatched_path = DATA / "gflow_head_unmatched_observations.csv"
    unmatched.to_csv(unmatched_path, index=False)
    # -- Export the head-fit figures and the matched observation GIS layer.
    plot_head_fit(matched, "Model-wide head fit", FIGURES / "gflow_head_fit_all.png")
    nearby = matched.loc[matched["observed_head_ft"] < 500]
    if not nearby.empty:
        plot_head_fit(nearby, "Observations near Cal-AM well service area (<500 ft)", FIGURES / "gflow_head_fit_below_500ft.png")
    table = matched[["basin", "name", "observed_head_ft", "simulated_head_ft", "residual_ft"]].copy()
    table.columns = ["basin", "name", "obs_ft", "sim_ft", "resid_ft"]
    gpd.GeoDataFrame(table, geometry=gpd.points_from_xy(matched["x"], matched["y"]),
                     crs="EPSG:2229").to_file(GIS / "gflow_observed_heads.shp", driver="ESRI Shapefile", encoding="UTF-8")
    print(f"Run: {dat_file.stem}; matched {len(matched)} of {len(observed)} observations at {len(simulated)} test points")
    for basin, points in matched.groupby("basin"):
        residual = points["residual_ft"].to_numpy()
        print(f"{basin}: n={len(points)}, mean={residual.mean():.1f} ft, RMSE={np.sqrt(np.mean(residual ** 2)):.1f} ft")
    for path in (*figure_paths, *basin_map_paths, table_path, unmatched_path):
        print(path)


if __name__ == "__main__":
    main()
