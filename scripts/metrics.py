#!/usr/bin/env python3
"""Passenger metric semantics for the canonical aviation tables.

The same column name - ``passengers`` - means different things in different
published tables, and conflating them is a real reporting bug. This module is the
single home for that distinction so chart/dashboard code cannot accidentally sum
the wrong layer.

Two passenger layers matter for national totals:

* **National passengers carried** (``domestic_national_monthly.csv``) comes
  from DGCA Total Domestic. Airline breakdowns can be incomplete.
* **Airport endpoint throughput** (``airport_monthly.csv``) - each domestic
  journey is counted twice, once at the origin airport (a departure) and once at
  the destination airport (an arrival). Correct for airport-level analysis; it is
  roughly ``2 × passengers carried`` when summed nationally.

A third layer, the international quarterly table, is **Indian gateway throughput**:
endpoint traffic at Indian airports only (foreign counterpart cities are dropped).

See ``METHODOLOGY.md`` → "Passenger metric semantics" and ``docs/data-dictionary.md``.
"""

from __future__ import annotations

from typing import NamedTuple

import pandas as pd

# Published precision contract for every float column of ``carrier_monthly``
# (the only published table that is not whole integers). Without one, the written
# form of a value depends on how a source workbook happened to store the cell:
# one all-cargo workbook with a blank load-factor column makes the upstream
# aggregate column object dtype, which disables its float formatting and restates
# every airline's published value. Three decimals is what the aggregate already
# intended (``float_format="%.3f"``), it is a kilogram on a tonnes column, and it
# absorbs the binary-float artefacts that summing produces (846.2399999999999).
# clean.py rounds to this; validate blocks a refresh that does not.
CARRIER_DECIMALS = 3

SCHEDULED_DOMESTIC = "scheduled_domestic"

# Months with no published carrier rows that are documented REAL zeros, not
# data gaps: 2020-04 is India's COVID lockdown (scheduled domestic grounded;
# airport_monthly carries the same month as 0). Every other unpublished month
# is treated as missing - filling it with 0 would fabricate a demand collapse
# in every trailing window that spans it.
KNOWN_ZERO_MONTHS = (pd.Period("2020-04", freq="M"),)

# Conservation tolerance: national airport throughput should be ~2× scheduled-
# domestic passengers carried. The DGCA city-pair and carrier workbooks are
# compiled independently. The residual ledger checks exact differences.
CONSERVATION_RATIO_BAND = (1.8, 2.2)


def add_month_period(df: pd.DataFrame) -> pd.DataFrame:
    """Attach a monthly ``period`` column from integer ``year``/``month``."""
    out = df.copy()
    out["period"] = pd.to_datetime(
        {
            "year": out["year"].astype(int),
            "month": out["month"].astype(int),
            "day": 1,
        }
    ).dt.to_period("M")
    return out


def add_quarter_period(df: pd.DataFrame) -> pd.DataFrame:
    """Attach a quarterly ``period`` column from integer ``year``/``quarter``."""
    out = df.copy()
    out["period"] = pd.PeriodIndex(
        out["year"].astype(int).astype(str) + "Q" + out["quarter"].astype(int).astype(str),
        freq="Q",
    )
    return out


def domestic_airline_passengers_carried(carrier: pd.DataFrame) -> pd.Series:
    """Monthly scheduled-domestic passengers carried by airlines.

    Returns one value per month, indexed by a monthly ``PeriodIndex``. Each
    passenger journey is counted once. Use the separate Total Domestic
    series for the national demand pulse because individual filings can be missing.
    """
    c = add_month_period(carrier)
    scheduled_domestic = c[c["service_type"] == SCHEDULED_DOMESTIC]
    return scheduled_domestic.groupby("period")["passengers"].sum().sort_index()


class DomesticDemand(NamedTuple):
    """National scheduled-domestic passengers carried plus derived series."""

    national: pd.Series          # monthly passengers carried (gap-free index)
    trailing_12m: pd.Series      # trailing-12-month total
    monthly_yoy: pd.Series       # month vs same month last year (fraction)
    trailing_12m_yoy: pd.Series  # T12 vs prior T12 (fraction)


def _yoy(series: pd.Series, periods: int) -> pd.Series:
    """Year-over-year change as a fraction; a zero prior base yields NaN.

    Growth against a zero base is undefined, not infinite - and the gap-fill
    below creates a real zero month (2020-04). Mapping the zero denominator to
    NaN keeps a stray ``inf`` out of the series (an ``inf`` would serialize as a
    non-standard ``Infinity`` JSON token that browsers reject).
    """
    prior = series.shift(periods)
    return series / prior.where(prior != 0) - 1


def domestic_national_passengers_carried(national):
    return domestic_airline_passengers_carried(national)


def domestic_demand_series(carrier: pd.DataFrame) -> DomesticDemand:
    """National domestic demand (passengers carried) and its trailing/YoY series.

    The trailing-12 and YoY series use positional ``rolling(12)``/``shift(12)``,
    which are only calendar-correct on a gap-free monthly index, so the series
    is reindexed onto a contiguous ``PeriodIndex``. Only the documented
    ``KNOWN_ZERO_MONTHS`` (2020-04, grounded fleet) become real zeros; any
    other unpublished month stays NaN so every window spanning it reads n/a
    instead of fabricating a collapse.

    Raises ``ValueError`` on an empty/all-filtered carrier frame rather than
    emitting a ``NaT`` latest month and a downstream ``KeyError``: an absent
    scheduled-domestic series means the upstream pipeline is broken, and the
    chart/summary callers all require a populated headline.
    """
    national = domestic_national_passengers_carried(carrier)
    blocked = carrier.attrs.get("incomplete_periods", {})
    national = national.mask(national.index.astype(str).isin(blocked))
    if national.empty:
        raise ValueError(
            "no scheduled_domestic carrier rows - cannot build domestic demand series"
        )
    full = pd.period_range(national.index.min(), national.index.max(), freq="M")
    national = national.reindex(full)
    for period in KNOWN_ZERO_MONTHS:
        if period in national.index and pd.isna(national.loc[period]):
            national.loc[period] = 0
    # Any remaining NaN is an unpublished month: it voids (NaN) every trailing
    # window and YoY that spans it rather than being silently read as zero.
    t12 = national.rolling(12, min_periods=12).sum()
    return DomesticDemand(national, t12, _yoy(national, 12), _yoy(t12, 12))


def latest_complete_span(periods: pd.PeriodIndex, width: int) -> pd.PeriodIndex:
    """Find the newest uninterrupted calendar span without bridging gaps."""
    periods = periods.unique().sort_values()
    for stop in range(len(periods), width - 1, -1):
        span = periods[stop - width : stop]
        if span[0] + width - 1 == span[-1]:
            return span
    raise ValueError(f"No complete span of {width} consecutive periods")


def observed_matrix(data):
    # Zero padding outside the observed span. Internal gaps invalidate windows.
    col = "airport_id" if "airport_id" in data else "airport"
    pivot = data.pivot_table(index="period", columns=col, values="passengers", aggfunc="sum")
    if col == "airport_id":
        keys = data.drop_duplicates(col).set_index(col).airport
        pivot = pivot.rename(columns=keys).rename_axis(columns="airport")
    inside = pivot.notna().cummax() & pivot.notna().iloc[::-1].cummax().iloc[::-1]
    return pivot.where(inside, 0).sort_index()


def domestic_airport_matrix(monthly: pd.DataFrame) -> pd.DataFrame:
    return observed_matrix(add_month_period(monthly))


def domestic_airport_throughput(monthly: pd.DataFrame) -> pd.Series:
    """Monthly domestic airport passenger movements (arrivals + departures).

    Returns one value per month across all Indian airport endpoints. This is
    endpoint throughput, **not** passengers carried: summed nationally it
    double-counts each domestic journey. Do not label it as passengers carried.
    """
    m = add_month_period(monthly)
    return m.groupby("period")["passengers"].sum().sort_index()


def international_gateway_matrix(quarterly: pd.DataFrame) -> pd.DataFrame:
    """Gateway-by-quarter endpoint-throughput matrix for Indian gateways."""
    return observed_matrix(add_quarter_period(quarterly))


def international_gateway_throughput(quarterly: pd.DataFrame) -> pd.Series:
    """Quarterly Indian international gateway passenger throughput.

    Endpoint traffic at Indian airports only - foreign counterpart cities are
    dropped upstream, so this is Indian gateway traffic, not foreign-airport
    totals and not airline-carried passengers.
    """
    q = add_quarter_period(quarterly)
    return q.groupby("period")["passengers"].sum().sort_index()
