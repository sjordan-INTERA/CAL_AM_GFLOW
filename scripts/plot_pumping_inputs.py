"""Plot annual pumping at wells used in the steady-state GFLOW model."""

from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "output"
FIGURES = ROOT / "figures"
YEARS = [2012, 2013, 2014, 2015]


def plot_pumping(annual, model_rate, title, output_path, year_label):
    # -- Draw annual pumpage and the total steady-state rate assigned to model wells.
    fig, ax = plt.subplots()
    available_years = [year for year in YEARS if year in annual]
    ax.bar(available_years, [annual[year] for year in available_years],
           label="Annual pumpage")
    ax.axhline(model_rate, color="black", linestyle="--",
               label=f"Model median: {model_rate:,.1f} acre-ft/yr")
    ax.set(xlim=(2011.5, 2015.5), xticks=YEARS, xlabel=year_label,
           ylabel="Pumpage (acre-ft/yr)", title=title)
    ax.ticklabel_format(axis="y", style="plain")
    ax.legend(loc=3)
    fig.tight_layout()
    fig.savefig(output_path, dpi=200)
    plt.close(fig)


def main():
    # -- Read only wells with positive median pumpage, which are the GFLOW inputs.
    msgb = pd.read_csv(DATA / "msgb_median_pumping_2011_12_2014_15.csv")
    rb = pd.read_csv(DATA / "rb_median_pumping_2011_2015.csv")
    msgb = msgb.loc[msgb["median_afy"] > 0]
    rb = rb.loc[rb["median_afy"] > 0]

    # -- Align MSGB fiscal years by ending year with RB calendar years.
    msgb_annual = {}
    for year in YEARS:
        column = f"afy_{year - 1}_{str(year)[-2:]}"
        msgb_annual[year] = msgb[column].sum()
    rb_annual = {year: rb[f"afy_{year}"].sum() for year in YEARS}
    total_annual = {year: msgb_annual[year] + rb_annual[year] for year in YEARS}
    msgb_rate = msgb["median_afy"].sum()
    rb_rate = rb["median_afy"].sum()

    # -- Save three figures with the same year ticks and pumpage units.
    FIGURES.mkdir(exist_ok=True)
    plots = [
        (total_annual, msgb_rate + rb_rate, len(msgb) + len(rb), "Total pumping at GFLOW model wells",
         FIGURES / "gflow_pumping_timeseries_total.png", "Year (MSGB fiscal year ending; RB calendar year)"),
        (rb_annual, rb_rate, len(rb), "Raymond Basin pumping at GFLOW model wells",
         FIGURES / "gflow_pumping_timeseries_rb.png", "Calendar year"),
        (msgb_annual, msgb_rate, len(msgb), "Main San Gabriel Basin pumping at GFLOW model wells",
         FIGURES / "gflow_pumping_timeseries_msgb.png", "Fiscal year ending"),
    ]
    for annual, rate, well_count, title, path, year_label in plots:
        plot_pumping(annual, rate, title, path, year_label)
        print(f"{title}: {path}")
        print(f"  annual acre-ft: {annual}")
        print(f"  model wells: {well_count}; model input: {rate:,.1f} acre-ft/yr")


if __name__ == "__main__":
    main()
