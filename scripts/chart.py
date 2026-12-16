#!/usr/bin/env python3
"""Generate visible dashboard charts from published canonical datasets."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import subprocess
from datetime import date
from pathlib import Path
from typing import Iterable, Mapping, Sequence

import matplotlib

matplotlib.use("Agg")

import matplotlib.colors as mcolors
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
import numpy as np
import pandas as pd
import exhibits
from exhibits import fit_text as fit_text
import yaml
from PIL import Image

from metrics import (
    add_month_period,
    add_quarter_period,
    domestic_airport_matrix,
    domestic_demand_series,
    international_gateway_matrix,
    international_gateway_throughput,
)

ROOT = Path(__file__).resolve().parent.parent
PROCESSED_DIR = ROOT / "data" / "processed"
CHARTS_DIR = ROOT / "charts"
DOMESTIC_MONTHLY_PATH = PROCESSED_DIR / "airport_monthly.csv"
INTERNATIONAL_QUARTERLY_PATH = PROCESSED_DIR / "airport_international_quarterly.csv"
CARRIER_MONTHLY_PATH = PROCESSED_DIR / "carrier_monthly.csv"
METADATA_PATH = PROCESSED_DIR / "metadata.json"
DASHBOARD_SUMMARY_PATH = PROCESSED_DIR / "dashboard_summary.json"
MANIFEST_PATH = CHARTS_DIR / "manifest.json"

DPI = 150
FIGSIZE_WIDE = (14, 8)
FIGSIZE_TALL = (14, 10)
FIGSIZE_HEATMAP = (14, 12)

# Light "manager" theme. Categorical slots are CVD-validated as an ordered
# set (adjacent-pair ΔE gates); assign in order, never cycle past the list.
BG = "#fcfcfb"
PANEL_BG = "#fcfcfb"
TEXT = "#0b0b0b"
TITLE = "#0b0b0b"
SUBTLE = "#52514e"
MUTED = "#898781"
GRID = "#e1e0d9"
BASELINE = "#c3c2b7"

# Diverging pair (gain/decline): warm/cool poles, never green/red.
POSITIVE = "#2a78d6"
NEGATIVE = "#e34948"
ACCENT = "#2a78d6"
PRIMARY = "#2a78d6"
NEUTRAL_MID = "#f0efec"
DEEMPH = "#a9a7a0"

FALLBACK_COLORS = [
    "#2a78d6",
    "#eb6834",
    "#1baf7a",
    "#eda100",
    "#e87ba4",
    "#008300",
    "#4a3aa7",
    "#e34948",
]

MONTH_ABBR = {
    1: "Jan",
    2: "Feb",
    3: "Mar",
    4: "Apr",
    5: "May",
    6: "Jun",
    7: "Jul",
    8: "Aug",
    9: "Sep",
    10: "Oct",
    11: "Nov",
    12: "Dec",
}

CHART_IDS = [
    "india_domestic_demand_pulse",
    "top_airport_traffic_trends",
    "newcomer_airport_rampup_24m",
    "domestic_market_share_gainers",
    "international_gateway_share_gainers",
    "airport_seasonality_fingerprint",
]

RAMP_MONTHS = 24
LEFT_CENSOR_BUFFER_MONTHS = 12
RAMP_MIN_CUMULATIVE_AVAILABLE = 100_000
RAMP_MIN_PEAK_MONTH = 20_000
RAMP_MIN_OBSERVED_MONTHS = 3
RAMP_MAX_LABELS = 12

DOMESTIC_SHARE_WINDOW_MONTHS = 12
DOMESTIC_SHARE_MIN_TRAFFIC = 100_000
DOMESTIC_SHARE_TOP_N = 10

INTERNATIONAL_SHARE_WINDOW_QUARTERS = 4
INTERNATIONAL_SHARE_MIN_TRAFFIC = 50_000
INTERNATIONAL_SHARE_TOP_N = 8

SEASONALITY_EXCLUDED_YEARS = (2020, 2021)
SEASONALITY_MIN_COMPLETE_YEARS = 3
SEASONALITY_MIN_LATEST_T12 = 100_000
SEASONALITY_MAX_AIRPORTS = 60
SEASONALITY_VMIN = 60
SEASONALITY_VCENTER = 100
SEASONALITY_VMAX = 140

PASSENGER_RACE_FRAME_MS = 300
PASSENGER_RACE_LAST_FRAME_MS = 3000

plt.rcParams.update(
    {
        "font.family": ["DejaVu Sans"],
        "figure.dpi": DPI,
        "savefig.dpi": DPI,
        "axes.unicode_minus": False,
    }
)


def load_metadata() -> dict:
    if METADATA_PATH.exists():
        return json.loads(METADATA_PATH.read_text(encoding="utf-8"))
    return {}


def load_mappings() -> dict:
    path = ROOT / "mappings.yaml"
    if not path.exists():
        return {}
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


MAPPINGS = load_mappings()
ENTITIES = MAPPINGS["airports"] | MAPPINGS["airport_systems"]
AIRPORT_COLORS = {
    key: MAPPINGS["airport_colors"][info["id"]]
    for key, info in ENTITIES.items()
    if info["id"] in MAPPINGS["airport_colors"]
}
NATIONAL_PATH = PROCESSED_DIR / "domestic_national_monthly.csv"
STATUS_PATH = PROCESSED_DIR / "reporting_status.csv"


def display_code(key):
    info = ENTITIES.get(key, {})
    if key in MAPPINGS["airport_systems"]:
        return info["city"] + " (both airports)"
    return (
        info.get("iata") if info.get("iata") and not info.get("iata_valid_to") else info.get("name", key)
    )


def load_national():
    result = pd.read_csv(NATIONAL_PATH)
    status = pd.read_csv(STATUS_PATH)
    flags = status[(status.dataset == NATIONAL_PATH.stem) & (status.status != "complete")]
    result.attrs["incomplete_periods"] = dict(zip(flags.period, flags.reason))
    return result


def eligible_rows(frame, dataset):
    status = pd.read_csv(STATUS_PATH)
    blocked = status[(status.dataset == dataset) & (status.status != "complete")].period
    return frame[~add_month_period(frame).period.astype(str).isin(blocked)].copy()


def repo_url() -> str:
    repo = os.environ.get("GITHUB_REPOSITORY")
    if repo:
        return f"github.com/{repo}"

    try:
        result = subprocess.run(
            ["git", "remote", "get-url", "origin"],
            cwd=ROOT,
            capture_output=True,
            check=False,
            text=True,
        )
    except OSError:
        return "github.com/mkubicek/india-aviation-stats"

    if result.returncode != 0:
        return "github.com/mkubicek/india-aviation-stats"

    url = result.stdout.strip().removesuffix(".git")
    if url.startswith("https://"):
        return url.removeprefix("https://")
    if url.startswith("git@github.com:"):
        return "github.com/" + url.removeprefix("git@github.com:")
    return url or "github.com/mkubicek/india-aviation-stats"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def input_fingerprint(paths: list[Path]) -> str:
    digest = hashlib.sha256()
    for path in sorted(paths, key=lambda p: str(p.relative_to(ROOT))):
        digest.update(str(path.relative_to(ROOT)).encode("utf-8"))
        digest.update(b"\0")
        digest.update(sha256_file(path).encode("ascii"))
        digest.update(b"\0")
    return f"sha256:{digest.hexdigest()}"


def load_domestic_monthly() -> pd.DataFrame:
    return eligible_rows(pd.read_csv(DOMESTIC_MONTHLY_PATH), "airport_monthly")


def load_international_quarterly() -> pd.DataFrame:
    return pd.read_csv(INTERNATIONAL_QUARTERLY_PATH)


def load_carrier_monthly() -> pd.DataFrame:
    return pd.read_csv(CARRIER_MONTHLY_PATH)


def domestic_coverage(monthly: pd.DataFrame) -> str:
    m = add_month_period(monthly)
    periods = m["period"].sort_values()
    return f"{periods.iloc[0]}..{periods.iloc[-1]}"


def international_coverage(quarterly: pd.DataFrame) -> str:
    q = add_quarter_period(quarterly)
    periods = q["period"].sort_values()
    return f"{periods.iloc[0]}..{periods.iloc[-1]}"


def carrier_domestic_coverage(carrier: pd.DataFrame) -> str:
    national = domestic_demand_series(carrier).national
    end = national.last_valid_index()
    return f"{national.index.min()}..{end}"


def add_footer(
    fig: plt.Figure,
    *,
    coverage: str,
    fingerprint: str,
    caveat: str = "",
) -> None:
    meta = load_metadata()
    data_str = "Data: DGCA"
    if meta.get("data_date"):
        data_str += f" (as of {meta['data_date']})"
    footer = f"{repo_url()} | {data_str} | Generated {date.today()} | Coverage: {coverage}"
    if caveat:
        fig.text(0.015, 0.045, caveat, ha="left", va="bottom", fontsize=8.5, color=SUBTLE)
    fig.text(0.985, 0.018, footer, ha="right", va="bottom", fontsize=8, color=MUTED)


def style_axis(ax, title: str, subtitle: str = "", ylabel: str = "") -> None:
    # Takeaway convention: the title states the computed finding, left-aligned;
    # the subtitle carries definition, selection, and comparison windows.
    ax.set_facecolor(BG)
    ax.set_title(
        title,
        fontsize=16,
        fontweight="bold",
        color=TITLE,
        loc="left",
        pad=26 if subtitle else 16,
    )
    if subtitle:
        ax.text(
            0.0,
            1.012,
            subtitle,
            transform=ax.transAxes,
            ha="left",
            va="bottom",
            fontsize=9.5,
            color=SUBTLE,
        )
    if ylabel:
        ax.set_ylabel(ylabel, fontsize=11, color=SUBTLE)
    ax.tick_params(colors=SUBTLE, labelsize=9, length=0)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_visible(False)
    ax.spines["bottom"].set_color(BASELINE)
    ax.grid(axis="y", color=GRID, linewidth=0.6)
    ax.set_axisbelow(True)


def fmt_millions(x, pos=None) -> str:
    return f"{x / 1_000_000:.0f}M"


def fmt_thousands(x, pos=None) -> str:
    return f"{x / 1_000:.0f}K"


def fmt_percent(x, pos=None) -> str:
    return f"{x:.0f}%"


def fmt_pp(x: float) -> str:
    return f"{x:+.2f} pp"


def fmt_axis_pp(x, pos=None) -> str:
    if abs(x) < 1e-9:
        return "0.0 pp"
    return f"{x:+.1f} pp"


def fmt_optional_pct(value: float | None) -> str:
    if value is None or pd.isna(value) or not np.isfinite(value):
        return "n/a"
    return f"{value:+.1f}%"


def fmt_optional_millions(value: float | None) -> str:
    if value is None or pd.isna(value) or not np.isfinite(value):
        return "n/a"
    return f"{value / 1_000_000:.1f}M"


def fmt_signed_millions(value: float) -> str:
    millions = value / 1_000_000
    if 0 < abs(millions) < 0.1:
        return f"{millions:+.2f}M"
    return f"{millions:+.1f}M"


def fmt_context_millions(value: float) -> str:
    return f"{value / 1_000_000:.1f}M"


def stable_color(key: str) -> str:
    explicit = AIRPORT_COLORS.get(key)
    if explicit:
        return explicit
    digest = hashlib.sha256(ENTITIES.get(key, {}).get("id", key).encode("utf-8")).hexdigest()
    return FALLBACK_COLORS[int(digest[:8], 16) % len(FALLBACK_COLORS)]


def airport_label(iata: str) -> str:
    info = MAPPINGS.get("airports", {}).get(iata, {}) or {}
    city = info.get("city")
    if not info.get("iata") or info.get("iata_valid_to"):
        return display_code(iata)
    return f"{display_code(iata)} ({city})" if city else display_code(iata)


def save_chart(fig: plt.Figure, chart_id: str, table) -> Path:
    CHARTS_DIR.mkdir(parents=True, exist_ok=True)
    path = CHARTS_DIR / f"{chart_id}.png"
    exhibits.export(fig, path, table)
    fig.savefig(
        path,
        dpi=DPI,
        facecolor=BG,
        edgecolor=BG,
        metadata={
            "Title": chart_id,
            "Author": "india-aviation-stats",
            "Source": "DGCA public aviation statistics",
        },
    )
    plt.close(fig)
    return path


def clean_upper_bound(value: float) -> float:
    if not np.isfinite(value) or value <= 0:
        return 1.0
    magnitude = 10 ** np.floor(np.log10(value))
    for step in (1, 1.25, 1.5, 2, 2.5, 5, 7.5, 10):
        candidate = step * magnitude
        if value <= candidate:
            return float(candidate)
    return float(10 * magnitude)


def spread_label_positions(
    points: Sequence[tuple[str, float]],
    *,
    lower: float,
    upper: float,
    min_gap: float,
) -> dict[str, float]:
    if not points:
        return {}
    if len(points) == 1:
        return {points[0][0]: min(max(points[0][1], lower), upper)}

    available = max(upper - lower, 0.0)
    min_gap = min(min_gap, available / (len(points) - 1) * 0.95)
    ordered = sorted(points, key=lambda item: (item[1], item[0]))
    adjusted: list[tuple[str, float]] = []
    for key, value in ordered:
        y = min(max(value, lower), upper)
        if adjusted:
            y = max(y, adjusted[-1][1] + min_gap)
        adjusted.append((key, y))

    overflow = adjusted[-1][1] - upper
    if overflow > 0:
        adjusted = [(key, y - overflow) for key, y in adjusted]

    underflow = lower - adjusted[0][1]
    if underflow > 0:
        adjusted = [(key, y + underflow) for key, y in adjusted]

    return {key: y for key, y in adjusted}


def period_month_distance(later: pd.Period, earlier: pd.Period) -> int:
    return later.ordinal - earlier.ordinal


def period_timestamp(period: pd.Period) -> pd.Timestamp:
    return period.to_timestamp()


# Airport-level endpoint-throughput matrices live in metrics.py (the single home
# for passenger metric semantics); these names are the airport-chart entry points.
domestic_airport_month_matrix = domestic_airport_matrix
international_airport_quarter_matrix = international_gateway_matrix


def complete_rolling_sum(pivot: pd.DataFrame, window: int) -> pd.DataFrame:
    available = set(pivot.index)
    complete_periods = [
        p for p in pivot.index if all((p - offset) in available for offset in range(window))
    ]
    if not complete_periods:
        return pd.DataFrame()
    return pivot.rolling(window, min_periods=window).sum().loc[complete_periods]


def _domestic_trailing_airport_passengers(
    monthly: pd.DataFrame,
    window: int = 12,
) -> pd.DataFrame:
    return complete_rolling_sum(domestic_airport_month_matrix(monthly), window)


def complete_share_window_periods(
    periods: Iterable[pd.Period],
    *,
    window: int,
) -> tuple[list[pd.Period], list[pd.Period]]:
    period_index = pd.PeriodIndex(sorted(periods))
    if period_index.empty:
        raise ValueError("Cannot build share windows from an empty period index")

    available = set(period_index)
    latest_end = period_index.max()
    latest_periods = [latest_end - i for i in range(window - 1, -1, -1)]
    previous_periods = [latest_end - i for i in range((window * 2) - 1, window - 1, -1)]
    missing = [p for p in previous_periods + latest_periods if p not in available]
    if missing:
        missing_text = ", ".join(str(p) for p in missing)
        raise ValueError(f"Share windows are incomplete; missing periods: {missing_text}")
    return latest_periods, previous_periods


def comparison_series(pivot):
    """Keep a transferred market comparable on either side of a site change."""
    pivot = pivot.copy()
    for key, system in MAPPINGS["airport_systems"].items():
        if not system.get("comparison_series"):
            continue
        cols = [k for k in [key, *system["members"]] if k in pivot]
        if cols:
            combined = pivot[cols].sum(axis=1, min_count=len(cols))
            pivot = pivot.drop(columns=cols)
            pivot[key] = combined
    return pivot


def market_share_movers(
    pivot: pd.DataFrame,
    *,
    window: int,
    min_traffic: int,
    top_n: int,
) -> pd.DataFrame:
    latest_periods, previous_periods = complete_share_window_periods(
        pivot.index,
        window=window,
    )
    latest_airport = pivot.loc[latest_periods].sum(axis=0, min_count=window)
    previous_airport = pivot.loc[previous_periods].sum(axis=0, min_count=window)
    latest_share = latest_airport / pivot.loc[latest_periods].sum().sum()
    previous_share = previous_airport / pivot.loc[previous_periods].sum().sum()
    delta_pp = (latest_share - previous_share) * 100

    df = pd.DataFrame(
        {
            "airport": delta_pp.index,
            "delta_pp": delta_pp.values,
            "latest_passengers": latest_airport.reindex(delta_pp.index).values,
            "previous_passengers": previous_airport.reindex(delta_pp.index).values,
        }
    )
    eligible = (df["latest_passengers"] >= min_traffic) | (
        df["previous_passengers"] >= min_traffic
    )
    eligible_df = df[eligible & df.delta_pp.notna()].copy()
    gainers = eligible_df.sort_values(
        ["delta_pp", "airport"],
        ascending=[False, True],
    ).head(top_n)
    losers = eligible_df.sort_values(
        ["delta_pp", "airport"],
        ascending=[True, True],
    ).head(top_n)
    selected = pd.concat([losers, gainers], ignore_index=True).drop_duplicates(
        subset=["airport"],
        keep="first",
    )
    return selected.sort_values(["delta_pp", "airport"], ascending=[True, True]).reset_index(
        drop=True
    )


def format_month_period(period: pd.Period) -> str:
    return f"{MONTH_ABBR[int(period.month)]} {int(period.year)}"


def format_quarter_period(period: pd.Period) -> str:
    return f"{period.year}Q{period.quarter}"


def active_entity_count(pivot: pd.DataFrame, periods: Sequence[pd.Period]) -> int:
    """Airports/gateways carrying any traffic across the comparison windows."""
    window = pivot.loc[list(periods)]
    return int((window.sum(axis=0) > 0).sum())


def share_movers_subtitle(
    movers: pd.DataFrame,
    *,
    latest_periods: Sequence[pd.Period],
    previous_periods: Sequence[pd.Period],
    active: int,
    noun: str,
    scope: str,
    fmt,
) -> str:
    """Disclose the top-N-of-total selection, the metric scope, and the windows.

    ``scope`` names the metric population (e.g. "Share of domestic airport
    throughput") so the bars are never read as airline passengers carried.
    """
    n_gainers = int((movers["delta_pp"] > 0).sum())
    n_losers = int((movers["delta_pp"] < 0).sum())
    latest_label = f"{fmt(latest_periods[0])}–{fmt(latest_periods[-1])}"
    previous_label = f"{fmt(previous_periods[0])}–{fmt(previous_periods[-1])}"
    return (
        f"Top {n_gainers} gainers & {n_losers} decliners of {active} {noun}  ·  "
        f"{scope}  ·  {latest_label} vs {previous_label}"
    )


def newcomer_airport_ramps(
    monthly: pd.DataFrame,
    *,
    ramp_months: int = RAMP_MONTHS,
    left_censor_buffer_months: int = LEFT_CENSOR_BUFFER_MONTHS,
    min_cumulative_available: int = RAMP_MIN_CUMULATIVE_AVAILABLE,
    min_peak_month: int = RAMP_MIN_PEAK_MONTH,
    min_observed_months: int = RAMP_MIN_OBSERVED_MONTHS,
) -> pd.DataFrame:
    m = add_month_period(monthly)
    first_seen = m.groupby("airport")["period"].min()
    dataset_start = m["period"].min()
    records: list[dict] = []

    for airport in sorted(first_seen.index):
        if airport in MAPPINGS["airport_systems"]:
            continue
        first = first_seen.loc[airport]
        if first < dataset_start + left_censor_buffer_months:
            continue

        series = (
            m[m["airport"] == airport]
            .groupby("period")["passengers"]
            .sum()
            .sort_index()
        )
        ramp = series[(series.index >= first) & (series.index <= first + (ramp_months - 1))]
        observed_months = int(len(ramp))
        cumulative_available = int(ramp.sum())
        peak_month = int(ramp.max()) if observed_months else 0
        if observed_months < min_observed_months:
            continue
        if cumulative_available < min_cumulative_available and peak_month < min_peak_month:
            continue

        for period, passengers in ramp.items():
            records.append(
                {
                    "airport": airport,
                    "period": period,
                    "month_index": period_month_distance(period, first),
                    "passengers": int(passengers),
                    "first_period": first,
                    "observed_months": observed_months,
                    "cumulative_available": cumulative_available,
                    "peak_month": peak_month,
                }
            )

    if not records:
        return pd.DataFrame(
            columns=[
                "airport",
                "period",
                "month_index",
                "passengers",
                "first_period",
                "observed_months",
                "cumulative_available",
                "peak_month",
            ]
        )
    return pd.DataFrame(records).sort_values(
        ["cumulative_available", "airport", "month_index"],
        ascending=[False, True, True],
    )


def complete_calendar_years(monthly: pd.DataFrame) -> list[int]:
    months_per_year = monthly.groupby("year")["month"].nunique()
    return sorted(int(year) for year in months_per_year[months_per_year == 12].index)


def seasonality_fingerprint_matrix(
    monthly: pd.DataFrame,
    *,
    min_complete_years: int = SEASONALITY_MIN_COMPLETE_YEARS,
    min_latest_t12: int = SEASONALITY_MIN_LATEST_T12,
    max_airports: int = SEASONALITY_MAX_AIRPORTS,
    excluded_years=SEASONALITY_EXCLUDED_YEARS,
) -> pd.DataFrame:
    by_year = monthly.groupby(["airport", "year"])
    complete = monthly[
        (by_year.month.transform("nunique") == 12)
        & (by_year.passengers.transform("sum") > 0)
        & ~monthly.year.isin(excluded_years)
    ].copy()
    if complete.empty:
        return pd.DataFrame(columns=range(1, 13))
    complete_year_count = complete.groupby("airport")["year"].nunique()
    t12 = complete_rolling_sum(domestic_airport_month_matrix(monthly), 12)
    if t12.empty:
        latest_t12 = pd.Series(0, index=complete_year_count.index, dtype=float)
    else:
        latest_t12 = t12.iloc[-1].reindex(complete_year_count.index).fillna(0)

    candidates = pd.DataFrame(
        {
            "airport": complete_year_count.index,
            "complete_years": complete_year_count.values,
            "latest_t12": latest_t12.reindex(complete_year_count.index).values,
        }
    )
    eligible = candidates[
        (candidates["complete_years"] >= min_complete_years)
        & (candidates["latest_t12"] >= min_latest_t12)
    ].copy()
    if eligible.empty:
        return pd.DataFrame(columns=range(1, 13))

    selected = eligible.sort_values(
        ["latest_t12", "airport"],
        ascending=[False, True],
    )["airport"].head(max_airports)

    annual = (
        complete.groupby(["airport", "year"], as_index=False)["passengers"]
        .sum()
        .rename(columns={"passengers": "annual_passengers"})
    )
    monthly_airport_year = complete.groupby(
        ["airport", "year", "month"],
        as_index=False,
    )["passengers"].sum()
    indexed = monthly_airport_year.merge(annual, on=["airport", "year"], how="left")
    indexed = indexed[indexed["annual_passengers"] > 0].copy()
    indexed["seasonality_index"] = (
        indexed["passengers"] / (indexed["annual_passengers"] / 12) * 100
    )
    fingerprint = (
        indexed.groupby(["airport", "month"])["seasonality_index"]
        .mean()
        .unstack("month")
    )
    result = fingerprint.reindex(index=selected, columns=range(1, 13))
    result.attrs.update(eligible=len(eligible), first=complete.year.min(), last=complete.year.max())
    return result


def chart_india_domestic_demand_pulse(
    carrier: pd.DataFrame,
    *,
    coverage: str,
    fingerprint: str,
) -> Path:
    # National domestic demand is passengers carried (counted once per journey),
    # sourced from DGCA Total Domestic. See metrics.py.
    national, t12, monthly_yoy, t12_yoy = domestic_demand_series(carrier)

    latest_period = national.last_valid_index()
    if latest_period is None:
        raise ValueError("No complete national reporting months")
    latest_month_carried = national.loc[latest_period]
    latest_month_yoy = monthly_yoy.loc[latest_period]
    end = t12.last_valid_index()
    if end is None:
        raise ValueError("No complete 12-month national window")
    latest_t12, latest_t12_yoy = t12.loc[end], t12_yoy.loc[end]
    excluded = [p for p in carrier.attrs.get("incomplete_periods", {}) if p > str(end)]
    notice = f" · incomplete {', '.join(excluded)} excluded" if excluded else ""
    fig, ax = plt.subplots(figsize=FIGSIZE_WIDE, facecolor=BG)
    t12_clean = t12.loc[t12.first_valid_index() : end]
    tx = t12_clean.index.to_timestamp()
    ax.plot(
        tx,
        t12_clean.values,
        color=ACCENT,
        linewidth=2.2,
        solid_capstyle="round",
        solid_joinstyle="round",
    )
    ax.fill_between(tx, t12_clean.values, color=ACCENT, alpha=0.10, linewidth=0)
    ax.plot(
        [tx[-1]],
        [float(t12_clean.iloc[-1])],
        marker="o",
        markersize=5.5,
        color=ACCENT,
        markeredgewidth=1.2,
        markeredgecolor=BG,
        linestyle="none",
    )

    style_axis(
        ax,
        "India domestic demand: "
        f"{fmt_optional_millions(latest_t12)} passengers carried in 12 months "
        f"({fmt_change_pct(latest_t12_yoy)} year-on-year)",
        "Scheduled domestic passengers carried, trailing 12-month total"
        f" · {end - 11}–{end} versus {end - 23}–{end - 12}{notice}",
        "Trailing 12-month passengers carried",
    )
    ax.yaxis.set_major_formatter(mticker.FuncFormatter(fmt_millions))
    ax.xaxis.set_major_locator(mdates.YearLocator())
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
    ax.set_xlim(tx.min(), tx.max())
    ax.set_ylim(0, clean_upper_bound(float(t12_clean.max()) * 1.08))

    kpi = (
        f"{latest_period}: {fmt_optional_millions(latest_month_carried)}"
        f" carried ({fmt_change_pct(latest_month_yoy)} YoY)\n"
        f"Trailing 12 months: {fmt_optional_millions(latest_t12)}"
        f" carried ({fmt_change_pct(latest_t12_yoy)} YoY)"
    )
    ax.text(
        0.985,
        0.06,
        kpi,
        transform=ax.transAxes,
        ha="right",
        va="bottom",
        fontsize=10,
        color=TEXT,
        linespacing=1.5,
        bbox={
            "boxstyle": "round,pad=0.45",
            "facecolor": PANEL_BG,
            "edgecolor": GRID,
            "alpha": 0.92,
        },
    )

    add_footer(
        fig,
        coverage=coverage,
        fingerprint=fingerprint,
        caveat="Monthly passengers carried is reported in the KPI panel; the plotted line is the trailing 12-month total.",
    )
    fig.subplots_adjust(left=0.08, right=0.96, top=0.84, bottom=0.14)
    return save_chart(
        fig,
        "india_domestic_demand_pulse",
        pd.DataFrame({"carried": national, "trailing_12m": t12})
        .loc[:latest_period]
        .rename_axis("period")
        .reset_index(),
    )


def chart_top_airport_traffic_trends(
    monthly: pd.DataFrame,
    *,
    coverage: str,
    fingerprint: str,
) -> Path:
    pivot = domestic_airport_month_matrix(monthly)
    t12 = complete_rolling_sum(pivot, window=12)
    if t12.empty:
        raise ValueError("No complete domestic trailing 12-month windows available")

    t12 = t12.reindex(pd.period_range(t12.index.min(), t12.index.max(), freq="M"))
    latest = t12.iloc[-1].dropna()
    latest_top = set(
        latest.sort_values(ascending=False).head(10).index
    )
    if len(t12) >= 13:
        previous = t12.iloc[-13].reindex(latest.index).dropna()
        previous_top = set(previous.sort_values(ascending=False).head(10).index)
    else:
        previous_top = set()
    selected = sorted(latest_top | previous_top, key=lambda a: (-latest.get(a, 0), a))[:12]

    fig, ax = plt.subplots(figsize=FIGSIZE_WIDE, facecolor=BG)
    x = t12.index.to_timestamp()
    max_value = 0.0
    endpoints: list[tuple[str, float]] = []
    # Emphasis form: airports with a fixed entity hue keep it; the rest are
    # de-emphasis gray context (identity carried by the ink end-label), so hues
    # are never cycled past the validated set.
    for airport in selected:
        values = t12[airport]
        max_value = max(max_value, float(values.max()))
        explicit = AIRPORT_COLORS.get(airport)
        ax.plot(
            x,
            values.values,
            color=explicit or DEEMPH,
            linewidth=2.2 if explicit else 1.4,
            alpha=0.95 if explicit else 0.7,
        )
        endpoints.append((airport, float(values.iloc[-1])))

    leader = max(endpoints, key=lambda item: item[1])
    active = int((t12.iloc[-1] > 0).sum())
    style_axis(
        ax,
        f"{airport_label(leader[0])} leads India's airports at "
        f"{fmt_context_millions(leader[1])} passengers a year",
        "Trailing 12-month domestic airport passenger movements (arrivals + departures)"
        f" · {len(selected)} of {active} active · top 10 in {t12.index[-1] - 11}–{t12.index[-1]} or {t12.index[-1] - 23}–{t12.index[-1] - 12}",
        "Domestic airport passenger movements",
    )
    ax.yaxis.set_major_formatter(mticker.FuncFormatter(fmt_millions))
    ax.xaxis.set_major_locator(mdates.YearLocator())
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
    y_upper = clean_upper_bound(max_value * 1.08)
    ax.set_ylim(0, y_upper)
    label_x = x[-1] + pd.DateOffset(months=1)
    adjusted = spread_label_positions(
        endpoints,
        lower=y_upper * 0.03,
        upper=y_upper * 0.96,
        min_gap=y_upper * 0.035,
    )
    for airport, value in endpoints:
        color = AIRPORT_COLORS.get(airport) or DEEMPH
        label_y = adjusted[airport]
        ax.plot(
            [x[-1], label_x],
            [value, label_y],
            color=color,
            alpha=0.45,
            linewidth=0.9,
        )
        ax.text(
            label_x,
            label_y,
            display_code(airport),
            va="center",
            ha="left",
            fontsize=9,
            fontweight="bold",
            color=TEXT,
            clip_on=False,
        )
    ax.set_xlim(x.min(), x.max() + pd.DateOffset(months=5))
    ax.set_xticks([t for t in ax.get_xticks() if t <= mdates.date2num(x.max())])
    add_footer(
        fig,
        coverage=coverage,
        fingerprint=fingerprint,
        caveat="Each journey counts at both airports. Gaps indicate a missing or incomplete month in the 12-month window.",
    )
    fig.subplots_adjust(left=0.08, right=0.88, top=0.84, bottom=0.14)
    return save_chart(
        fig, "top_airport_traffic_trends", t12[selected].rename_axis("period").reset_index()
    )


def chart_newcomer_airport_rampup(
    monthly: pd.DataFrame,
    *,
    coverage: str,
    fingerprint: str,
) -> Path:
    ramps = newcomer_airport_ramps(monthly)
    fig, ax = plt.subplots(figsize=FIGSIZE_WIDE, facecolor=BG)

    if ramps.empty:
        max_value = 1
        ax.text(
            0.5,
            0.5,
            "No qualifying newcomer airports in the published data",
            transform=ax.transAxes,
            ha="center",
            va="center",
            fontsize=12,
            color=SUBTLE,
        )
    else:
        airport_order = (
            ramps[["airport", "cumulative_available"]]
            .drop_duplicates()
            .sort_values(["cumulative_available", "airport"], ascending=[False, True])
        )
        label_airports = set(airport_order.head(RAMP_MAX_LABELS)["airport"])
        max_value = float(ramps["passengers"].max())
        # Fixed entity hues first (mappings.yaml), then unused validated slots
        # by cumulative rank; the slots are never cycled and airports past the
        # palette fold to de-emphasis gray.
        explicit = {
            a: AIRPORT_COLORS[a]
            for a in airport_order["airport"]
            if a in label_airports and a in AIRPORT_COLORS
        }
        pool = [s for s in FALLBACK_COLORS if s not in set(explicit.values())]
        ramp_colors: dict[str, str] = {}
        for airport in airport_order["airport"]:
            if airport in explicit:
                ramp_colors[airport] = explicit[airport]
            elif airport in label_airports and pool:
                ramp_colors[airport] = pool.pop(0)
            else:
                ramp_colors[airport] = DEEMPH
        endpoints: list[tuple[str, float]] = []
        endpoint_rows: dict[str, pd.Series] = {}
        for airport in airport_order["airport"]:
            series = ramps[ramps["airport"] == airport].sort_values("month_index")
            color = ramp_colors[airport]
            should_label = airport in label_airports
            # Reindex to the full month range so unpublished months break the
            # line instead of being silently interpolated across.
            gapped = (
                series.set_index("month_index")["passengers"]
                .reindex(range(int(series["month_index"].max()) + 1))
            )
            ax.plot(
                gapped.index,
                gapped.values,
                color=color,
                linewidth=2.2 if should_label else 1.3,
                alpha=0.9 if should_label else 0.35,
                marker="o" if should_label else None,
                markersize=3,
            )
            if should_label:
                endpoint = series.iloc[-1]
                endpoints.append((airport, float(endpoint["passengers"])))
                endpoint_rows[airport] = endpoint

    if ramps.empty:
        ramp_title = "Newcomer airport ramp-ups"
    else:
        lead = ramps.sort_values(
            ["cumulative_available", "airport"], ascending=[False, True]
        ).iloc[0]
        ramp_title = (
            f"Newcomer ramp-ups: {airport_label(str(lead['airport']))} reached "
            f"{fmt_context_millions(float(lead['cumulative_available']))} passengers "
            "in its first 24 months"
        )
    style_axis(
        ax,
        ramp_title,
        "Monthly domestic airport passenger movements during each airport's "
        f"first 24 months · {ramps.airport.nunique()} airports, {min(RAMP_MAX_LABELS, ramps.airport.nunique())} labelled",
        "Airport passenger movements",
    )
    ax.set_xlabel("Months since first DGCA-observed month", color=SUBTLE, fontsize=11)
    ax.yaxis.set_major_formatter(mticker.FuncFormatter(fmt_thousands))
    ax.set_xlim(-0.5, RAMP_MONTHS + 2.2)
    ax.set_xticks(range(0, RAMP_MONTHS, 3))
    y_upper = clean_upper_bound(max_value * 1.15)
    ax.set_ylim(0, y_upper)
    if not ramps.empty:
        adjusted = spread_label_positions(
            endpoints,
            lower=y_upper * 0.025,
            upper=y_upper * 0.96,
            min_gap=y_upper * 0.035,
        )
        for airport, value in endpoints:
            endpoint = endpoint_rows[airport]
            color = ramp_colors[airport]
            label_y = adjusted[airport]
            label_x = min(float(endpoint["month_index"]) + 0.7, RAMP_MONTHS + 0.15)
            ax.plot(
                [endpoint["month_index"], label_x - 0.15],
                [value, label_y],
                color=color,
                alpha=0.45,
                linewidth=0.9,
            )
            ax.text(
                label_x,
                label_y,
                display_code(airport),
                va="center",
                ha="left",
                fontsize=9,
                fontweight="bold",
                color=TEXT,
                clip_on=False,
            )
    add_footer(
        fig,
        coverage=coverage,
        fingerprint=fingerprint,
        caveat="First observed month may be partial (opening mid-month); airports opened before the dataset start are excluded as left-censored.",
    )
    fig.subplots_adjust(left=0.08, right=0.90, top=0.84, bottom=0.14)
    return save_chart(fig, "newcomer_airport_rampup_24m", ramps)


def chart_share_movers(
    movers: pd.DataFrame,
    *,
    chart_id: str,
    title: str,
    subtitle: str,
    pax_change_header: str,
    latest_pax_header: str,
    coverage: str,
    fingerprint: str,
    caveat: str = "",
) -> Path:
    fig, ax = plt.subplots(figsize=FIGSIZE_WIDE, facecolor=BG)

    if movers.empty:
        x_limit = 1.0
        ax.text(
            0.5,
            0.5,
            "No qualifying share movers in the published data",
            transform=ax.transAxes,
            ha="center",
            va="center",
            fontsize=12,
            color=SUBTLE,
        )
        airports: list[str] = []
    else:
        airports = movers["airport"].tolist()
        values = movers["delta_pp"].astype(float).values
        colors = [POSITIVE if value >= 0 else NEGATIVE for value in values]
        y = np.arange(len(movers))
        ax.barh(y, values, color=colors, edgecolor="none", height=0.68)
        x_limit = clean_upper_bound(float(np.max(np.abs(values))) * 1.35)
        label_offset = x_limit * 0.025
        for y_pos, row in enumerate(movers.itertuples(index=False)):
            value = float(row.delta_pp)
            ax.text(
                value + label_offset if value >= 0 else value - label_offset,
                y_pos,
                fmt_pp(value),
                va="center",
                ha="left" if value >= 0 else "right",
                fontsize=9,
                color=TEXT,
            )
            pax_change = float(row.latest_passengers - row.previous_passengers)
            pax_change_color = POSITIVE if pax_change >= 0 else NEGATIVE
            ax.text(
                1.13,
                y_pos,
                fmt_signed_millions(pax_change),
                transform=ax.get_yaxis_transform(),
                va="center",
                ha="right",
                fontsize=9,
                color=pax_change_color,
                clip_on=False,
            )
            ax.text(
                1.31,
                y_pos,
                fmt_context_millions(float(row.latest_passengers)),
                transform=ax.get_yaxis_transform(),
                va="center",
                ha="right",
                fontsize=9,
                color=TEXT,
                clip_on=False,
            )
        header_y = len(movers) + 0.15
        for x_pos, header in ((1.13, pax_change_header), (1.31, latest_pax_header)):
            ax.text(
                x_pos,
                header_y,
                header,
                transform=ax.get_yaxis_transform(),
                va="bottom",
                ha="right",
                fontsize=8,
                fontweight="bold",
                color=SUBTLE,
                clip_on=False,
            )
        ax.set_ylim(-0.75, len(movers) + 0.75)

    ax.axvline(0, color=BASELINE, linewidth=1)
    ax.set_yticks(range(len(airports)))
    ax.set_yticklabels([display_code(k) for k in airports], fontsize=10, color=TEXT, fontweight="bold")
    ax.set_xlim(-x_limit, x_limit)
    ax.xaxis.set_major_formatter(mticker.FuncFormatter(fmt_axis_pp))
    ax.set_xlabel("Percentage-point share change", color=SUBTLE, fontsize=11)
    style_axis(ax, title, subtitle, "")
    ax.grid(axis="x", color=GRID, linewidth=0.6)
    ax.grid(axis="y", visible=False)
    add_footer(fig, coverage=coverage, fingerprint=fingerprint, caveat=caveat)
    fig.subplots_adjust(left=0.10, right=0.72, top=0.84, bottom=0.14)
    return save_chart(fig, chart_id, movers)


def chart_domestic_market_share_gainers(
    monthly: pd.DataFrame,
    *,
    coverage: str,
    fingerprint: str,
) -> Path:
    pivot = domestic_airport_month_matrix(monthly)
    pivot = comparison_series(pivot)
    latest_periods, previous_periods = complete_share_window_periods(
        pivot.index,
        window=DOMESTIC_SHARE_WINDOW_MONTHS,
    )
    movers = market_share_movers(
        pivot,
        window=DOMESTIC_SHARE_WINDOW_MONTHS,
        min_traffic=DOMESTIC_SHARE_MIN_TRAFFIC,
        top_n=DOMESTIC_SHARE_TOP_N,
    )
    subtitle = share_movers_subtitle(
        movers,
        latest_periods=latest_periods,
        previous_periods=previous_periods,
        active=active_entity_count(pivot, latest_periods + previous_periods),
        noun="airports",
        scope="Share of domestic airport throughput",
        fmt=format_month_period,
    )
    if movers.empty:
        title = "Domestic airport throughput share movers"
    else:
        top = movers.iloc[-1]
        title = (
            f"{airport_label(str(top['airport']))} gained the most domestic share "
            f"({fmt_pp(float(top['delta_pp']))})"
        )
    return chart_share_movers(
        movers,
        chart_id="domestic_market_share_gainers",
        title=title,
        subtitle=subtitle,
        pax_change_header="Throughput change",
        latest_pax_header="Latest 12M throughput",
        coverage=coverage,
        fingerprint=fingerprint,
        caveat="Share of combined throughput across all active domestic airports; a share loss can coincide with growing absolute traffic.",
    )


def chart_international_gateway_share_gainers(
    quarterly: pd.DataFrame,
    *,
    coverage: str,
    fingerprint: str,
) -> Path:
    pivot = international_airport_quarter_matrix(quarterly)
    pivot = comparison_series(pivot)
    latest_periods, previous_periods = complete_share_window_periods(
        pivot.index,
        window=INTERNATIONAL_SHARE_WINDOW_QUARTERS,
    )
    movers = market_share_movers(
        pivot,
        window=INTERNATIONAL_SHARE_WINDOW_QUARTERS,
        min_traffic=INTERNATIONAL_SHARE_MIN_TRAFFIC,
        top_n=INTERNATIONAL_SHARE_TOP_N,
    )
    subtitle = share_movers_subtitle(
        movers,
        latest_periods=latest_periods,
        previous_periods=previous_periods,
        active=active_entity_count(pivot, latest_periods + previous_periods),
        noun="gateways",
        scope="Indian airport gateway throughput",
        fmt=format_quarter_period,
    )
    if movers.empty:
        title = "International gateway throughput share movers"
    else:
        top = movers.iloc[-1]
        title = (
            f"{airport_label(str(top['airport']))} gained the most international share "
            f"({fmt_pp(float(top['delta_pp']))})"
        )
    return chart_share_movers(
        movers,
        chart_id="international_gateway_share_gainers",
        title=title,
        subtitle=subtitle,
        pax_change_header="Throughput change",
        latest_pax_header="Latest 4Q throughput",
        coverage=coverage,
        fingerprint=fingerprint,
        caveat="Share of combined throughput across Indian international gateways; a share loss can coincide with growing absolute traffic.",
    )


def chart_airport_seasonality_fingerprint(
    monthly: pd.DataFrame,
    *,
    coverage: str,
    fingerprint: str,
) -> Path:
    matrix = seasonality_fingerprint_matrix(monthly)
    fig, ax = plt.subplots(figsize=FIGSIZE_HEATMAP, facecolor=BG)

    # Diverging: cool blue below the airport's average month, warm red above,
    # neutral (near-surface) at exactly 100.
    cmap = mcolors.LinearSegmentedColormap.from_list(
        "seasonality_light",
        [PRIMARY, NEUTRAL_MID, NEGATIVE],
    )
    cmap.set_bad(GRID)
    norm = mcolors.TwoSlopeNorm(
        vmin=SEASONALITY_VMIN,
        vcenter=SEASONALITY_VCENTER,
        vmax=SEASONALITY_VMAX,
    )

    if matrix.empty:
        im = ax.imshow(np.empty((0, 12)), aspect="auto", cmap=cmap, norm=norm)
        ax.text(
            0.5,
            0.5,
            "No qualifying airports for seasonality fingerprint",
            transform=ax.transAxes,
            ha="center",
            va="center",
            fontsize=12,
            color=SUBTLE,
        )
    else:
        values = matrix.clip(SEASONALITY_VMIN, SEASONALITY_VMAX).to_numpy(dtype=float)
        im = ax.imshow(values, aspect="auto", cmap=cmap, norm=norm)

    ax.set_facecolor(BG)
    if matrix.empty:
        season_title = "Airport seasonality fingerprint"
    else:
        month_means = matrix.mean(axis=0)
        peak_month = int(month_means.idxmax())
        season_title = (
            f"{MONTH_ABBR[peak_month]} is the busiest month across "
            f"{len(matrix.index)} major airports ({month_means.max() - 100:+.1f}% vs average)"
        )
    ax.set_title(
        season_title,
        fontsize=16,
        fontweight="bold",
        color=TITLE,
        loc="left",
        pad=26,
    )
    ax.text(
        0.0,
        1.012,
        f"{len(matrix)} of {matrix.attrs.get('eligible', 0)} eligible airports · complete airport-years "
        f"{matrix.attrs.get('first', '')}–{matrix.attrs.get('last', '')} excluding "
        f"{' and '.join(map(str, SEASONALITY_EXCLUDED_YEARS))} · airport-throughput index · 100 = average · red above, blue below",
        transform=ax.transAxes,
        ha="left",
        va="bottom",
        fontsize=9.5,
        color=SUBTLE,
    )
    ax.set_xticks(range(12))
    ax.set_xticklabels([MONTH_ABBR[i] for i in range(1, 13)], color=SUBTLE)
    ax.set_yticks(range(len(matrix.index)))
    ax.set_yticklabels([display_code(k) for k in matrix.index], color=TEXT, fontsize=8)
    ax.tick_params(axis="both", length=0)
    for spine in ax.spines.values():
        spine.set_visible(False)

    cbar = fig.colorbar(im, ax=ax, fraction=0.025, pad=0.015)
    cbar.set_label("Index, 100 = airport average month", color=SUBTLE, fontsize=10)
    cbar.ax.tick_params(colors=SUBTLE, labelsize=8)
    cbar.outline.set_edgecolor(GRID)

    add_footer(
        fig,
        coverage=coverage,
        fingerprint=fingerprint,
        caveat="Averaged over each airport's complete calendar years; a new airport's index reflects fewer years.",
    )
    fig.subplots_adjust(left=0.10, right=0.94, top=0.86, bottom=0.10)
    return save_chart(
        fig, "airport_seasonality_fingerprint", matrix.rename_axis("airport").reset_index()
    )


def fmt_change_pct(ratio):
    if ratio is None or not np.isfinite(ratio):
        return "Unavailable"
    if ratio == 0:
        return "0.0%"
    sign = "−" if ratio < 0 else "+"
    pct = abs(ratio) * 100
    if pct < 0.005:
        return sign + "<0.01%"
    return sign + (f"{pct:.2f}%" if pct < 0.05 else f"{pct:.1f}%")


def window_metric(key, values, width, shift):
    values = values.reindex(
        pd.period_range(values.index.min(), values.index.max(), freq=values.index.freq)
    )
    sums = values.rolling(width, min_periods=width).sum()
    end = sums.last_valid_index()
    result = dict(
        id=key,
        status="unavailable",
        value=None,
        change_ratio=None,
        change_label="Unavailable",
        period=None,
        compare=None,
    )
    if end is None:
        return result
    prior = end - shift
    value, base = int(sums[end]), sums.get(prior)
    change = value / base - 1 if pd.notna(base) and base else None
    result.update(
        status="complete" if end == values.index.max() else "incomplete",
        value=value,
        period=dict(start=str(end - width + 1), end=str(end)),
        compare=dict(
            start=str(prior - width + 1), end=str(prior), value=int(base) if pd.notna(base) else None
        ),
        change_ratio=change,
        change_label=fmt_change_pct(change),
    )
    return result


def generate_dashboard_summary(monthly, quarterly, carrier, *, fingerprint):
    # National passengers carried come from DGCA totaldom.
    national = domestic_demand_series(carrier).national
    intl = international_gateway_throughput(quarterly)
    latest = window_metric("latest_month", national, 1, 12)
    annual = window_metric("trailing_12m", national, 12, 12)
    four = window_metric("international_4q", intl, 4, 4)
    end = national.last_valid_index()
    airports = add_month_period(monthly)
    airports = airports[airports.period == end]
    q = add_quarter_period(quarterly)

    def pct(metric):
        change = metric["change_ratio"]
        return None if change is None else round(change * 100, 4)

    return dict(
        schema_version="2.0",
        data_date=load_metadata().get("data_date"),
        generated_date=date.today().isoformat(),
        fingerprint=fingerprint,
        latest_complete_month=str(end) if end else None,
        incomplete_periods=carrier.attrs.get("incomplete_periods", {}),
        metrics=[latest, annual, four],
        domestic=dict(
            latest_month=str(end) if end else None,
            latest_month_passengers_carried=latest["value"],
            latest_month_yoy_pct=pct(latest),
            trailing_12m_passengers_carried=annual["value"],
            trailing_12m_yoy_pct=pct(annual),
            passengers_metric="scheduled_domestic_passengers_carried",
            airports_latest_month=int(airports.airport.nunique()) if len(airports) else None,
            airport_throughput_latest_month=int(airports.passengers.sum()) if len(airports) else None,
        ),
        international=dict(
            latest_quarter=str(intl.index.max()),
            latest_4q_passengers=four["value"],
            latest_4q_yoy_pct=pct(four),
            gateways_latest_quarter=int(q[q.period == intl.index.max()].airport.nunique()),
        ),
    )


def write_dashboard_summary(
    monthly: pd.DataFrame,
    quarterly: pd.DataFrame,
    carrier: pd.DataFrame,
    *,
    fingerprint: str,
) -> Path:
    summary = generate_dashboard_summary(
        monthly, quarterly, carrier, fingerprint=fingerprint
    )
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    DASHBOARD_SUMMARY_PATH.write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return DASHBOARD_SUMMARY_PATH


def dataset_manifest_entry(
    path: Path,
    *,
    rows: int | None = None,
    coverage: str | None = None,
) -> dict:
    entry = {
        "path": str(path.relative_to(ROOT)),
        "sha256": sha256_file(path),
    }
    if rows is not None:
        entry["rows"] = int(rows)
    if coverage is not None:
        entry["coverage"] = coverage
    return entry


def build_chart_manifest(
    chart_records: Mapping[str, dict],
    *,
    monthly: pd.DataFrame,
    quarterly: pd.DataFrame,
    carrier: pd.DataFrame,
    domestic_coverage_text: str,
    international_coverage_text: str,
    carrier_coverage_text: str,
    overall_fingerprint: str,
) -> dict:
    return {
        "manifest_version": 2,
        "chart_script": "scripts/chart.py",
        "input_fingerprint": overall_fingerprint,
        "datasets": {
            "airport_monthly": dataset_manifest_entry(
                DOMESTIC_MONTHLY_PATH,
                rows=len(pd.read_csv(DOMESTIC_MONTHLY_PATH)),
                coverage=domestic_coverage_text,
            ),
            "airport_international_quarterly": dataset_manifest_entry(
                INTERNATIONAL_QUARTERLY_PATH,
                rows=len(quarterly),
                coverage=international_coverage_text,
            ),
            "reporting_status": dataset_manifest_entry(
                STATUS_PATH, rows=len(pd.read_csv(STATUS_PATH)), coverage=carrier_coverage_text
            ),
            "domestic_national_monthly": dataset_manifest_entry(
                NATIONAL_PATH,
                rows=len(carrier),
                coverage=carrier_coverage_text,
            ),
        },
        "charts": dict(sorted(chart_records.items())),
    }


def write_chart_manifest(
    chart_records: Mapping[str, dict],
    *,
    monthly: pd.DataFrame,
    quarterly: pd.DataFrame,
    carrier: pd.DataFrame,
    domestic_coverage_text: str,
    international_coverage_text: str,
    carrier_coverage_text: str,
    overall_fingerprint: str,
) -> Path:
    manifest = build_chart_manifest(
        chart_records,
        monthly=monthly,
        quarterly=quarterly,
        carrier=carrier,
        domestic_coverage_text=domestic_coverage_text,
        international_coverage_text=international_coverage_text,
        carrier_coverage_text=carrier_coverage_text,
        overall_fingerprint=overall_fingerprint,
    )
    CHARTS_DIR.mkdir(parents=True, exist_ok=True)
    MANIFEST_PATH.write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return MANIFEST_PATH


def chart_params(chart_id: str) -> dict:
    params = {
        "india_domestic_demand_pulse": {"moving_average_months": 12},
        "top_airport_traffic_trends": {
            "trailing_window_months": 12,
            "latest_top_n": 10,
            "previous_top_n": 10,
            "max_lines": 12,
        },
        "newcomer_airport_rampup_24m": {
            "ramp_months": RAMP_MONTHS,
            "left_censor_buffer_months": LEFT_CENSOR_BUFFER_MONTHS,
            "min_cumulative_available": RAMP_MIN_CUMULATIVE_AVAILABLE,
            "min_peak_month": RAMP_MIN_PEAK_MONTH,
            "min_observed_months": RAMP_MIN_OBSERVED_MONTHS,
            "max_labels": RAMP_MAX_LABELS,
        },
        "domestic_market_share_gainers": {
            "window_months": DOMESTIC_SHARE_WINDOW_MONTHS,
            "min_traffic": DOMESTIC_SHARE_MIN_TRAFFIC,
            "top_n_each_side": DOMESTIC_SHARE_TOP_N,
        },
        "international_gateway_share_gainers": {
            "window_quarters": INTERNATIONAL_SHARE_WINDOW_QUARTERS,
            "min_traffic": INTERNATIONAL_SHARE_MIN_TRAFFIC,
            "top_n_each_side": INTERNATIONAL_SHARE_TOP_N,
        },
        "airport_seasonality_fingerprint": {
            "min_complete_years": SEASONALITY_MIN_COMPLETE_YEARS,
            "excluded_years": list(SEASONALITY_EXCLUDED_YEARS),
            "min_latest_t12": SEASONALITY_MIN_LATEST_T12,
            "max_airports": SEASONALITY_MAX_AIRPORTS,
            "vmin": SEASONALITY_VMIN,
            "vcenter": SEASONALITY_VCENTER,
            "vmax": SEASONALITY_VMAX,
        },
    }
    return params[chart_id]


# Per-chart source table + metric semantics. The same `passengers` column means
# different things across layers, so reproducibility metadata must record which
# layer a chart reads and what the number actually means. Carrier = passengers
# carried (counted once); airport = endpoint throughput (arrivals + departures).
CHART_SEMANTICS = {
    "india_domestic_demand_pulse": (
        "domestic_national_monthly",
        "scheduled_domestic_passengers_carried",
    ),
    "top_airport_traffic_trends": (
        "airport_monthly",
        "domestic_airport_throughput_arrivals_plus_departures",
    ),
    "newcomer_airport_rampup_24m": (
        "airport_monthly",
        "domestic_airport_throughput_arrivals_plus_departures",
    ),
    "domestic_market_share_gainers": (
        "airport_monthly",
        "domestic_airport_throughput_share",
    ),
    "international_gateway_share_gainers": (
        "airport_international_quarterly",
        "indian_international_gateway_throughput",
    ),
    "airport_seasonality_fingerprint": (
        "airport_monthly",
        "domestic_airport_throughput_index",
    ),
}


def chart_inputs(chart_id: str) -> list[str]:
    return [CHART_SEMANTICS[chart_id][0]] + (
        [] if chart_id.startswith("international") else ["reporting_status"]
    )


def register_chart(path: Path, chart_id: str) -> dict:
    primary_source_table, metric_semantics = CHART_SEMANTICS[chart_id]
    return {
        **exhibits.EXHIBITS.get(chart_id, {}),
        "file": str(path.relative_to(ROOT)),
        "sha256": sha256_file(path),
        "inputs": chart_inputs(chart_id),
        "primary_source_table": primary_source_table,
        "metric_semantics": metric_semantics,
        "params": chart_params(chart_id),
    }


def chart_airport_passenger_race(
    monthly: pd.DataFrame,
    *,
    coverage: str,
    fingerprint: str,
) -> Path:
    trailing = _domestic_trailing_airport_passengers(monthly)
    if trailing.empty:
        raise ValueError("No complete trailing passenger windows found")

    global_max = float(trailing.max(axis=1).max())
    fixed_xlim = global_max * 1.28
    frame_periods = list(trailing.index)
    meta = load_metadata()
    data_str = "Data: DGCA"
    if meta.get("data_date"):
        data_str += f" (as of {meta['data_date']})"
    footer = f"{repo_url()} | {data_str} | Generated {date.today()} | Coverage: {coverage}"

    images = []
    for frame_idx, period in enumerate(frame_periods, start=1):
        series = trailing.loc[period].sort_values(ascending=False)
        top10 = series.head(10)
        if top10.empty:
            continue

        airports = list(reversed(top10.index.tolist()))
        values = list(reversed(top10.values.tolist()))
        colors = [stable_color(airport) for airport in airports]
        national_total = float(trailing.loc[period].sum())

        fig, ax = plt.subplots(figsize=FIGSIZE_WIDE, facecolor=BG)
        ax.set_facecolor(BG)
        ax.barh(
            range(len(airports)),
            values,
            color=colors,
            height=0.72,
            edgecolor="none",
        )

        label_offset = global_max * 0.012
        for y_pos, value in enumerate(values):
            ax.text(
                value + label_offset,
                y_pos,
                f"{value / 1_000_000:.1f}M",
                va="center",
                ha="left",
                fontsize=10,
                color=TEXT,
                fontweight="bold",
            )

        ax.set_yticks(range(len(airports)))
        ax.set_yticklabels(
            [display_code(k) for k in airports], fontsize=12, color=TEXT, fontweight="bold"
        )
        ax.set_xlim(0, fixed_xlim)
        ax.set_xlabel(
            "Trailing 12-month domestic airport passenger movements",
            color=TEXT,
            fontsize=11,
        )
        ax.xaxis.set_major_formatter(mticker.FuncFormatter(fmt_millions))
        ax.tick_params(colors=TEXT, labelsize=9)
        ax.grid(axis="x", alpha=0.2, color=GRID, linestyle="--")
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        ax.spines["bottom"].set_color(GRID)
        ax.spines["left"].set_color(GRID)

        month_label = f"{MONTH_ABBR[int(period.month)]} {int(period.year)}"
        ax.text(
            0.0,
            1.13,
            month_label,
            transform=ax.transAxes,
            ha="left",
            va="bottom",
            fontsize=26,
            fontweight="bold",
            fontfamily="monospace",
            color=ACCENT,
        )
        ax.text(
            0.0,
            1.075,
            "India Airport Passenger Race",
            transform=ax.transAxes,
            ha="left",
            va="bottom",
            fontsize=18,
            fontweight="bold",
            color=TITLE,
        )
        ax.text(
            0.0,
            1.035,
            "Domestic airport passenger movements by airport | Trailing 12-month total",
            transform=ax.transAxes,
            ha="left",
            va="bottom",
            fontsize=9,
            color=SUBTLE,
        )
        ax.text(
            1.0,
            1.105,
            f"{national_total / 1_000_000:,.0f}M passengers",
            transform=ax.transAxes,
            ha="right",
            va="bottom",
            fontsize=17,
            fontweight="bold",
            fontfamily="monospace",
            color=TEXT,
        )
        ax.text(
            1.0,
            1.06,
            "national trailing total",
            transform=ax.transAxes,
            ha="right",
            va="bottom",
            fontsize=9,
            color=SUBTLE,
        )
        ax.text(
            1.0,
            -0.17,
            footer,
            transform=ax.transAxes,
            ha="right",
            va="top",
            fontsize=10,
            color=MUTED,
        )

        fig.subplots_adjust(left=0.14, right=0.92, top=0.78, bottom=0.18)
        buf = io.BytesIO()
        fig.savefig(buf, format="png", dpi=100, facecolor=BG)
        plt.close(fig)
        buf.seek(0)
        images.append(Image.open(buf).copy())
        buf.close()

        if frame_idx % 24 == 0:
            print(
                f"    airport_passenger_race: frame {frame_idx}/{len(frame_periods)}",
                flush=True,
            )

    if not images:
        raise ValueError("No race frames generated")

    durations = [PASSENGER_RACE_FRAME_MS] * len(images)
    durations[-1] = PASSENGER_RACE_LAST_FRAME_MS
    out = CHARTS_DIR / "airport_passenger_race.gif"
    images[0].save(
        out,
        save_all=True,
        append_images=images[1:],
        duration=durations,
        loop=0,
        optimize=True,
    )
    return out


def generate_charts(
    monthly: pd.DataFrame,
    quarterly: pd.DataFrame,
    carrier: pd.DataFrame,
    *,
    only: str | None,
    include_gifs: bool,
    domestic_coverage_text: str,
    international_coverage_text: str,
    carrier_coverage_text: str,
    domestic_fingerprint: str,
    international_fingerprint: str,
    carrier_fingerprint: str,
) -> dict[str, dict]:
    selected_ids = [only] if only else CHART_IDS
    chart_records: dict[str, dict] = {}

    chart_functions = {
        "india_domestic_demand_pulse": lambda: chart_india_domestic_demand_pulse(
            carrier,
            coverage=carrier_coverage_text,
            fingerprint=carrier_fingerprint,
        ),
        "top_airport_traffic_trends": lambda: chart_top_airport_traffic_trends(
            monthly,
            coverage=domestic_coverage_text,
            fingerprint=domestic_fingerprint,
        ),
        "newcomer_airport_rampup_24m": lambda: chart_newcomer_airport_rampup(
            monthly,
            coverage=domestic_coverage_text,
            fingerprint=domestic_fingerprint,
        ),
        "domestic_market_share_gainers": lambda: chart_domestic_market_share_gainers(
            monthly,
            coverage=domestic_coverage_text,
            fingerprint=domestic_fingerprint,
        ),
        "international_gateway_share_gainers": lambda: chart_international_gateway_share_gainers(
            quarterly,
            coverage=international_coverage_text,
            fingerprint=international_fingerprint,
        ),
        "airport_seasonality_fingerprint": lambda: chart_airport_seasonality_fingerprint(
            monthly,
            coverage=domestic_coverage_text,
            fingerprint=domestic_fingerprint,
        ),
    }

    for chart_id in selected_ids:
        print(f"  Generating: {chart_id}.png", flush=True)
        path = chart_functions[chart_id]()
        chart_records[chart_id] = register_chart(path, chart_id)
        print(f"    Saved: {path.relative_to(ROOT)}", flush=True)

    if include_gifs:
        print("  Generating: airport_passenger_race.gif", flush=True)
        gif_path = chart_airport_passenger_race(
            monthly,
            coverage=domestic_coverage_text,
            fingerprint=domestic_fingerprint,
        )
        print(f"    Saved: {gif_path.relative_to(ROOT)}", flush=True)

    return chart_records


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate dashboard charts from published canonical datasets."
    )
    parser.add_argument(
        "--include-gifs",
        action="store_true",
        help="Also generate optional GIF animations.",
    )
    parser.add_argument(
        "--skip-gifs",
        action="store_true",
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--only",
        choices=CHART_IDS,
        help="Generate one static chart instead of the full visible set.",
    )
    parser.add_argument(
        "--skip-dashboard-summary",
        action="store_true",
        help="Do not write data/processed/dashboard_summary.json.",
    )
    parser.add_argument(
        "--skip-manifest",
        action="store_true",
        help="Do not write charts/manifest.json.",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> None:
    args = parse_args(argv)

    if not DOMESTIC_MONTHLY_PATH.exists():
        raise FileNotFoundError("No processed domestic airport data. Run clean.py first.")
    if not INTERNATIONAL_QUARTERLY_PATH.exists():
        raise FileNotFoundError("No processed international airport data. Run clean.py first.")
    if not NATIONAL_PATH.exists():
        raise FileNotFoundError("No DGCA national totals. Run clean.py first.")

    print("=== Generating Charts ===\n", flush=True)

    monthly = load_domestic_monthly()
    quarterly = load_international_quarterly()
    carrier = load_national()
    domestic_coverage_text = domestic_coverage(monthly)
    international_coverage_text = international_coverage(quarterly)
    carrier_coverage_text = carrier_domestic_coverage(carrier)
    domestic_fingerprint = input_fingerprint([DOMESTIC_MONTHLY_PATH, STATUS_PATH])
    international_fingerprint = input_fingerprint([INTERNATIONAL_QUARTERLY_PATH])
    carrier_fingerprint = input_fingerprint([NATIONAL_PATH, STATUS_PATH])
    overall_fingerprint = input_fingerprint(
        [DOMESTIC_MONTHLY_PATH, INTERNATIONAL_QUARTERLY_PATH, NATIONAL_PATH, STATUS_PATH]
    )

    chart_records = generate_charts(
        monthly,
        quarterly,
        carrier,
        only=args.only,
        include_gifs=args.include_gifs and not args.skip_gifs,
        domestic_coverage_text=domestic_coverage_text,
        international_coverage_text=international_coverage_text,
        carrier_coverage_text=carrier_coverage_text,
        domestic_fingerprint=domestic_fingerprint,
        international_fingerprint=international_fingerprint,
        carrier_fingerprint=carrier_fingerprint,
    )

    if not args.skip_dashboard_summary:
        print("  Writing: data/processed/dashboard_summary.json", flush=True)
        summary_path = write_dashboard_summary(
            monthly,
            quarterly,
            carrier,
            fingerprint=overall_fingerprint,
        )
        print(f"    Saved: {summary_path.relative_to(ROOT)}", flush=True)

    if not args.skip_manifest:
        print("  Writing: charts/manifest.json", flush=True)
        manifest_path = write_chart_manifest(
            chart_records,
            monthly=monthly,
            quarterly=quarterly,
            carrier=carrier,
            domestic_coverage_text=domestic_coverage_text,
            international_coverage_text=international_coverage_text,
            carrier_coverage_text=carrier_coverage_text,
            overall_fingerprint=overall_fingerprint,
        )
        print(f"    Saved: {manifest_path.relative_to(ROOT)}", flush=True)

    print("\nDone.", flush=True)


if __name__ == "__main__":
    main()
