"""Clean normalized DGCA aggregates into the standardized canonical tables.

Resolution is 100% table-driven (``mappings.yaml`` entity tables + the flat
``airport_aliases`` spelling map) via the validity-window resolver - there is no
hardcoded fallback. A label that does not resolve is foreign (international
counterpart city) and is dropped; a *domestic* label that fails to resolve is a
real coverage loss and is surfaced.

Unresolved endpoints are handled per table, deliberately: ``airport_monthly``
attributes each endpoint independently (a known airport keeps its traffic even
if its counterpart label is unknown), while ``domestic_route_monthly`` needs
both endpoints and excludes the row. ``check_routes`` asserts route endpoints
never exceed airport endpoints.

Published tables (in ``data/processed/``) - four source tables + one derived view:
  ``domestic_route_monthly.csv``         domestic directed routes, monthly
  ``airport_monthly.csv``                domestic, monthly (the canonical core)
  ``airport_international_quarterly.csv`` international, real quarter
  ``carrier_monthly.csv``                airline monthly (see clean carrier)
  ``airport_yearly.csv``                 derived from monthly + quarterly (whole years)

Schema (the airport tables): ``passengers == departures + arrivals``, whole-person
integers. No ``tier`` (presentation-only, lives in chart config) and no
``category`` on airport_monthly (constant once domestic-only).
"""

import json
from datetime import date
from pathlib import Path

import pandas as pd
import yaml

from entities import build_airport_resolver, build_airline_resolver
from metrics import CARRIER_DECIMALS
from entities import international_resolver
from publication import reporting_status, add_identifiers, reference, build_coverage, provenance

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "data" / "raw"
AVIATION_AGG_DIR = ROOT / "data" / "normalized"
PROCESSED_DIR = ROOT / "data" / "processed"
PROCESSED_DIR.mkdir(parents=True, exist_ok=True)

MAPPINGS = yaml.safe_load((ROOT / "mappings.yaml").read_text())

# Validity-window entity resolver. Handles labels whose meaning changes over time
# (Goa "GOA" = Dabolim through 2018, Mopa from 2023) and the flat spelling aliases
# (BOMBAY->BOM, TRIVANDRUM->TRV). Built once; the only resolution path.
AIRPORT_RESOLVER = build_airport_resolver(
    MAPPINGS, extra_aliases=MAPPINGS.get("airport_aliases")
)
KNOWN_IATA = set(MAPPINGS.get("airports", {}).keys())
AIRLINE_RESOLVER = build_airline_resolver(MAPPINGS)

# DGCA carrier "Type" -> tidy service_type.
SERVICE_TYPE = {
    "ScheduledDomestic": "scheduled_domestic",
    "NonScheduledDomestic": "nonscheduled_domestic",
    "ScheduledInternational": "scheduled_international",
    "NonScheduledInternational": "nonscheduled_international",
}
# Raw carrier column -> tidy column (documented, units in the data dictionary).
CARRIER_COLUMNS = {
    "Aircraft Kilometres": "aircraft_km_thousands",
    "Passenger Number": "passengers",
    "Passenger Kilometers": "passenger_km_thousands",  # RPK
    "Seat Kilometers": "seat_km_thousands",  # ASK
    "Passenger Load Factor": "passenger_load_factor",
    "Freight": "freight_tonnes",
    "Mail": "mail_tonnes",
    "Total Tonne Kilometer": "total_tonne_km_thousands",
    "Available Tonne Kilometer": "available_tonne_km_thousands",
    "Weight Load Factor": "weight_load_factor",
}
# Aggregate rows in the source that are not airlines.
CARRIER_TOTAL_ROWS = {"Total Domestic", "Total International"}

# Per-table schema versions (consumers detect breaking changes via metadata.json).
SCHEMA_VERSIONS = {
    "airport_monthly": "3.0",
    "airport_yearly": "3.0",
    "airport_international_quarterly": "2.0",
    "carrier_monthly": "2.0",
    "domestic_route_monthly": "2.0",
    "airports": "1.0",
    "airport_coverage": "1.0",
    "reporting_status": "1.0",
    "domestic_national_monthly": "1.0",
}
SCHEMA_CHANGELOG = [
    {
        "version": "3.0",
        "tables": ["airport_monthly", "airport_yearly"],
        "change": "Stable IDs and period-valid IATA columns.",
    },
    {
        "version": "2.0",
        "tables": ["domestic_route_monthly", "airport_international_quarterly"],
        "change": "IDs and IATA at each endpoint. International gateway_type distinguishes combined systems.",
    },
    {
        "version": "2.0",
        "tables": ["carrier_monthly"],
        "change": "Unit labels corrected, values unchanged.",
        "renames": {
            v.removesuffix("_thousands"): v for v in CARRIER_COLUMNS.values() if v.endswith("_thousands")
        },
    },
    {
        "version": "1.0",
        "tables": [k for k, v in SCHEMA_VERSIONS.items() if v == "1.0"],
        "change": "Reference, coverage, reporting status and DGCA totaldom.",
    },
    {
        "version": "2.0",
        "tables": ["airport_monthly", "airport_yearly"],
        "change": "Cadence split: airport_monthly is domestic-only (international "
        "moved to airport_international_quarterly with a real quarter column). "
        "Dropped 'category' from airport_monthly and 'tier' from all tables. "
        "Passenger columns are integers.",
    },
    {
        "version": "1.0",
        "tables": ["domestic_route_monthly"],
        "change": "New directed route table at (year, month, origin, destination) "
        "grain: each DGCA city pair splits into City1->City2 = PaxToCity2 and "
        "City2->City1 = PaxFromCity2, endpoints resolved through the validity-"
        "window resolver, explicit zero directions kept. A route needs both "
        "endpoints resolved and distinct; airport_monthly keeps its independent "
        "endpoint-level attribution, so route endpoint sums are a subset of "
        "airport endpoint sums (asserted by validation), never a replacement.",
    },
]

ENTITIES = MAPPINGS["airports"] | MAPPINGS["airport_systems"]


def resolve_airport(label, year, month):
    """Resolve a source label to a canonical airport key, or None if unmapped."""
    return AIRPORT_RESOLVER.resolve(label, int(year), int(month))


def source_csv(rel_path: str) -> Path:
    return AVIATION_AGG_DIR / rel_path


def _split_endpoints(df: pd.DataFrame, period_cols: list[str]) -> pd.DataFrame:
    """City-pair rows -> per-airport departures/arrivals for the given period.

    Each pax count is attributed to BOTH endpoints (origin departure, destination
    arrival), the standard airport-traffic accounting. Returns a frame keyed by
    ``period_cols + ['city']`` with departures/arrivals summed.
    """
    df = df.copy()
    df["PaxToCity2"] = pd.to_numeric(df["PaxToCity2"], errors="coerce").fillna(0)
    df["PaxFromCity2"] = pd.to_numeric(df["PaxFromCity2"], errors="coerce").fillna(0)

    as_origin = (
        df.groupby(period_cols + ["City1"])
        .agg(departures=("PaxToCity2", "sum"), arrivals=("PaxFromCity2", "sum"))
        .reset_index()
        .rename(columns={"City1": "city"})
    )
    as_dest = (
        df.groupby(period_cols + ["City2"])
        .agg(arrivals=("PaxToCity2", "sum"), departures=("PaxFromCity2", "sum"))
        .reset_index()
        .rename(columns={"City2": "city"})
    )
    combined = pd.concat([as_origin, as_dest], ignore_index=True)
    return (
        combined.groupby(period_cols + ["city"])
        .agg(departures=("departures", "sum"), arrivals=("arrivals", "sum"))
        .reset_index()
    )


def _finalize(df: pd.DataFrame, key_cols: list[str]) -> pd.DataFrame:
    """One row per key, integer passenger columns, deterministic sort.

    Departures/arrivals are rounded to whole people, then passengers is recomputed
    as their sum so the definitional invariant holds exactly on integers.
    """
    out = (
        df.groupby(key_cols, as_index=False)
        .agg(departures=("departures", "sum"), arrivals=("arrivals", "sum"))
    )
    out["departures"] = out["departures"].round().astype("int64")
    out["arrivals"] = out["arrivals"].round().astype("int64")
    out["passengers"] = out["departures"] + out["arrivals"]
    cols = key_cols + ["passengers", "departures", "arrivals"]
    return out[cols].sort_values(key_cols).reset_index(drop=True)


# ── domestic routes + monthly ───────────────────────


def resolve_pair_endpoints(df: pd.DataFrame) -> pd.DataFrame:
    """Attach resolved endpoints (``_a1``/``_a2``) and numeric pax columns.

    Resolution is per (label, year, month) so validity windows apply. An
    unresolved endpoint stays NaN; callers decide what that means for their
    table (the two tables deliberately differ, see below).

    NOTE on duplicate pair rows: DGCA occasionally splits one city pair across
    two rows in the same month (observed 2015-09 and 2025-12). Those rows are
    SUMMED, not deduplicated: the summed month total tracks its neighbours
    while a deduplicated one falls well below them, so the split rows are
    partial figures. ``check_route_source`` surfaces the count each refresh.
    """
    df = df.copy()
    df["PaxToCity2"] = pd.to_numeric(df["PaxToCity2"], errors="coerce").fillna(0)
    df["PaxFromCity2"] = pd.to_numeric(df["PaxFromCity2"], errors="coerce").fillna(0)
    labels = pd.concat(
        [
            df[["City1", "Year", "Month"]].rename(columns={"City1": "label"}),
            df[["City2", "Year", "Month"]].rename(columns={"City2": "label"}),
        ]
    ).drop_duplicates()
    resolved = {
        (r.label, r.Year, r.Month): resolve_airport(r.label, r.Year, r.Month)
        for r in labels.itertuples()
    }
    df["_a1"] = [resolved[(r.City1, r.Year, r.Month)] for r in df.itertuples()]
    df["_a2"] = [resolved[(r.City2, r.Year, r.Month)] for r in df.itertuples()]
    return df


def report_unresolved(df: pd.DataFrame) -> int:
    """Print the unmapped-label warning; return the endpoint-side pax lost.

    Counts each unresolved SIDE (not the whole row): the mapped counterpart of
    an unmapped label keeps its own traffic in ``airport_monthly``, so only the
    unmapped side's passengers are lost. ``dropna=False`` so a blank/NaN label
    is reported rather than silently swallowed by the groupby.
    """
    unresolved = df[df["_a1"].isna() | df["_a2"].isna()]
    if unresolved.empty:
        return 0
    side1 = unresolved.loc[unresolved["_a1"].isna()].assign(
        label=lambda d: d["City1"].fillna("(blank)"),
        pax=lambda d: d["PaxToCity2"] + d["PaxFromCity2"],
    )
    side2 = unresolved.loc[unresolved["_a2"].isna()].assign(
        label=lambda d: d["City2"].fillna("(blank)"),
        pax=lambda d: d["PaxToCity2"] + d["PaxFromCity2"],
    )
    both = pd.concat([side1[["label", "pax"]], side2[["label", "pax"]]])
    top = both.groupby("label", dropna=False)["pax"].sum().sort_values(ascending=False)
    print(f"    WARNING: {len(top)} unmapped DOMESTIC label(s), "
          f"{int(both['pax'].sum()):,} endpoint pax not attributed "
          f"(top: {', '.join(f'{c}={int(v):,}' for c, v in top.head(5).items())})")
    return int(both["pax"].sum())


def build_domestic_routes(df: pd.DataFrame) -> pd.DataFrame:
    """Directed domestic routes: ``year, month, origin, destination, passengers``.

    Each city-pair row yields two directed rows (City1->City2 = PaxToCity2 and
    City2->City1 = PaxFromCity2), keeping explicit zero directions. A route
    needs BOTH endpoints known, so rows with an unresolved endpoint are
    excluded here (they are still counted for the resolved endpoint in
    ``airport_monthly`` - see ``monthly_from_pairs``). Self-pairs after
    resolution are excluded: a route needs two distinct airports.
    """
    df = resolve_pair_endpoints(df) if "_a1" not in df.columns else df
    routable = df[df["_a1"].notna() & df["_a2"].notna() & (df["_a1"] != df["_a2"])]
    if routable.empty:
        return pd.DataFrame(
            columns=["year", "month", "origin", "destination", "passengers"]
        ).astype({"year": "int64", "month": "int64", "passengers": "int64"})

    directed = pd.concat(
        [
            routable.rename(columns={"_a1": "origin", "_a2": "destination"}).assign(
                passengers=routable["PaxToCity2"]
            )[["Year", "Month", "origin", "destination", "passengers"]],
            routable.rename(columns={"_a2": "origin", "_a1": "destination"}).assign(
                passengers=routable["PaxFromCity2"]
            )[["Year", "Month", "origin", "destination", "passengers"]],
        ],
        ignore_index=True,
    ).rename(columns={"Year": "year", "Month": "month"})
    routes = (
        directed.groupby(["year", "month", "origin", "destination"], as_index=False)
        .agg(passengers=("passengers", "sum"))
    )
    routes["passengers"] = routes["passengers"].round().astype("int64")
    return routes.sort_values(["year", "month", "origin", "destination"]).reset_index(drop=True)


def monthly_from_pairs(df: pd.DataFrame) -> pd.DataFrame:
    """Airport monthly endpoints from the resolved pair rows.

    Endpoint-level attribution: a resolved airport keeps its own departures and
    arrivals even when the OTHER endpoint of the pair is unmapped, so one
    unknown label can never delete a known airport's traffic. This is why
    ``airport_monthly`` is not derived from the route table: the route table
    requires both endpoints, this does not. ``check_routes`` asserts the two
    agree wherever they can (route rows never exceed airport rows).
    """
    resolved = df[df["_a1"].notna() | df["_a2"].notna()]
    if resolved.empty:
        return pd.DataFrame(
            columns=["year", "month", "airport", "passengers", "departures", "arrivals"]
        ).astype({"year": "int64", "month": "int64"})
    as_origin = (
        resolved[resolved["_a1"].notna()]
        .groupby(["Year", "Month", "_a1"])
        .agg(departures=("PaxToCity2", "sum"), arrivals=("PaxFromCity2", "sum"))
        .reset_index()
        .rename(columns={"_a1": "airport"})
    )
    as_dest = (
        resolved[resolved["_a2"].notna()]
        .groupby(["Year", "Month", "_a2"])
        .agg(arrivals=("PaxToCity2", "sum"), departures=("PaxFromCity2", "sum"))
        .reset_index()
        .rename(columns={"_a2": "airport"})
    )
    combined = pd.concat([as_origin, as_dest], ignore_index=True).rename(
        columns={"Year": "year", "Month": "month"}
    )
    return _finalize(combined, ["year", "month", "airport"])


def process_domestic_monthly() -> tuple[pd.DataFrame | None, pd.DataFrame | None]:
    """domestic routes + monthly, from the same resolved city-pair rows."""
    path = source_csv("domestic/city.csv")
    if not path.exists():
        print("  WARNING: domestic/city.csv not found, skipping", flush=True)
        return None, None

    print(f"  Processing {path.relative_to(ROOT)} -> domestic routes + monthly...", flush=True)
    df = pd.read_csv(path)
    if df.empty:
        print("    WARNING: domestic/city.csv has no rows, skipping", flush=True)
        return None, None
    resolved = resolve_pair_endpoints(df)
    report_unresolved(resolved)
    self_pairs = resolved[
        resolved["_a1"].notna() & (resolved["_a1"] == resolved["_a2"])
    ]
    if not self_pairs.empty:
        pax = int((self_pairs.PaxToCity2 + self_pairs.PaxFromCity2).sum())
        print(f"    {len(self_pairs)} self-pair row(s) ({pax:,} pax) kept in "
              "airport_monthly, excluded from routes (a route needs two airports)")

    routes = build_domestic_routes(resolved)
    monthly = monthly_from_pairs(resolved)
    if monthly.empty:
        print("    WARNING: no rows resolved to a known airport, skipping", flush=True)
        return None, None
    endpoints = int(pd.concat([routes["origin"], routes["destination"]]).nunique()) if not routes.empty else 0
    print(f"    domestic routes: {len(routes):,} directed route-month rows, {endpoints} airports")
    print(f"    domestic monthly: {len(monthly):,} airport-month rows, "
          f"{monthly['airport'].nunique()} airports, "
          f"{int(monthly['year'].min())}-{int(monthly['year'].max())}")
    return monthly, routes


# ── international quarterly ──────────────────────────


def process_international_quarterly() -> pd.DataFrame | None:
    """international quarterly: ``year, quarter, airport, passengers, departures, arrivals``.

    Real quarter column (no midpoint-month hack). Only Indian airports are kept;
    foreign counterpart cities resolve to None and are dropped.
    """
    path = source_csv("international/city.csv")
    if not path.exists():
        print("  WARNING: international/city.csv not found, skipping", flush=True)
        return None

    print(f"  Processing {path.relative_to(ROOT)} -> international quarterly...", flush=True)
    df = pd.read_csv(path)
    df["Year"] = df["Year"].apply(lambda y: y + 2000 if y < 100 else y)

    quarterly = _split_endpoints(df, ["Year", "Quarter"]).rename(
        columns={"Year": "year", "Quarter": "quarter"}
    )
    resolve = international_resolver(MAPPINGS)
    quarterly["airport"] = [resolve(r.city, r.year, r.quarter) for r in quarterly.itertuples()]
    quarterly = quarterly[quarterly["airport"].isin(ENTITIES)]
    result = _finalize(quarterly, ["year", "quarter", "airport"])
    result["gateway_type"] = result.airport.map(
        lambda k: "combined" if k in MAPPINGS["airport_systems"] else "airport"
    )
    print(f"    international quarterly: {len(result):,} airport-quarter rows, "
          f"{result['airport'].nunique()} Indian airports, "
          f"quarters {sorted(result['quarter'].unique())}")
    return result


# ── derived yearly view ─────────────────────────────


def build_yearly(monthly: pd.DataFrame | None, quarterly: pd.DataFrame | None) -> pd.DataFrame:
    """yearly (derived): ``year, airport, category, passengers``, whole years only.

    Domestic years need all 12 months; international years need all 4 quarters.
    """
    frames = []
    if monthly is not None and not monthly.empty:
        complete = monthly.groupby("year")["month"].nunique()
        years = set(complete[complete == 12].index)
        dom = monthly[monthly["year"].isin(years)]
        agg = dom.groupby(["year", "airport"], as_index=False)["passengers"].sum()
        agg["category"] = "domestic"
        frames.append(agg)
    if quarterly is not None and not quarterly.empty:
        complete = quarterly.groupby("year")["quarter"].nunique()
        years = set(complete[complete == 4].index)
        intl = quarterly[quarterly["year"].isin(years)]
        agg = intl.groupby(["year", "airport"], as_index=False)["passengers"].sum()
        agg["category"] = "international"
        frames.append(agg)
    if not frames:
        return pd.DataFrame(columns=["year", "airport", "category", "passengers"])
    out = pd.concat(frames, ignore_index=True)
    return out[["year", "airport", "category", "passengers"]].sort_values(
        ["year", "category", "airport"]
    ).reset_index(drop=True)


def process_airport_data() -> dict[str, pd.DataFrame]:
    """Build and write the route, monthly, quarterly, and yearly tables."""
    monthly, routes = process_domestic_monthly()
    quarterly = process_international_quarterly()
    yearly = build_yearly(monthly, quarterly)

    if monthly is None or routes is None or quarterly is None:
        raise ValueError("Missing required normalized airport inputs")
    written = {
        "domestic_route_monthly": routes,
        "airport_monthly": monthly,
        "airport_international_quarterly": quarterly,
        "airport_yearly": yearly,
        "airport_coverage": build_coverage(monthly, quarterly),
    }
    for frame in written.values():
        add_identifiers(frame, ENTITIES)
    written["airports"] = reference(monthly, ENTITIES)
    if not yearly.empty:
        total = yearly.groupby("airport")["passengers"].sum().sort_values(ascending=False)
        print("\n  Top 10 airports (derived yearly, all categories):")
        for iata, pax in total.head(10).items():
            print(f"    {iata:>10s}: {pax:>15,}")
    return written


# ── carrier monthly (passthrough for now; tidied in clean carrier step) ──


def process_carrier_data():
    """carrier monthly: tidy airline-monthly operating stats.

    One row per (airline, service_type, year, month). Airline names are
    canonicalized for spelling only (Airheritage -> Air Heritage); brand/legal
    mergers are NOT collapsed (Vistara keeps its own series; the merger is
    recorded via succeeded_by in mappings.yaml). Aggregate "Total" rows dropped.
    """
    path = source_csv("domestic/carrier.csv")
    if not path.exists():
        print("  WARNING: domestic/carrier.csv not found, skipping", flush=True)
        return None
    print(f"  Processing {path.relative_to(ROOT)} -> carrier monthly...", flush=True)
    df = pd.read_csv(path)

    totals = df[df.Airline == "Total Domestic"].rename(
        columns={"Year": "year", "Month": "month", "Passenger Number": "passengers"}
    )
    totals["service_type"] = totals.Type.map(SERVICE_TYPE)
    totals["source"] = "DGCA totaldom"
    totals = totals[["year", "month", "service_type", "passengers", "source"]].sort_values(
        ["year", "month", "service_type"]
    )
    totals["passengers"] = totals.passengers.astype("int64")
    df = df[~df["Airline"].isin(CARRIER_TOTAL_ROWS)].copy()
    df["airline"] = df["Airline"].apply(
        lambda a: AIRLINE_RESOLVER.resolve(a, 2000, 1) or str(a).strip()
    )
    df["service_type"] = df["Type"].map(SERVICE_TYPE)
    df = df[df["service_type"].notna()]
    df = df.rename(columns={"Year": "year", "Month": "month", **CARRIER_COLUMNS})

    keep = ["airline", "service_type", "year", "month"] + list(CARRIER_COLUMNS.values())
    tidy = df[keep].copy()
    for col in CARRIER_COLUMNS.values():
        tidy[col] = pd.to_numeric(tidy[col], errors="coerce")
    tidy["passengers"] = tidy["passengers"].round().astype("Int64")
    # One row per (airline, service_type, year, month): sum spelling-merged duplicates.
    metrics = [c for c in CARRIER_COLUMNS.values() if c not in ("passenger_load_factor", "weight_load_factor")]
    agg = {c: "sum" for c in metrics}
    agg.update({"passenger_load_factor": "mean", "weight_load_factor": "mean"})
    tidy = (
        tidy.groupby(["airline", "service_type", "year", "month"], as_index=False).agg(agg)
        .sort_values(["year", "month", "service_type", "airline"])
        .reset_index(drop=True)
    )
    # Every float column is published at one fixed precision (CARRIER_DECIMALS),
    # so a published value never depends on an unrelated workbook's dtype and
    # summing artefacts do not leak into the file. Passengers stay integer.
    for column in tidy.select_dtypes("float").columns:
        tidy[column] = tidy[column].round(CARRIER_DECIMALS)

    return tidy, totals


def write_metadata(written: dict[str, pd.DataFrame]) -> None:
    """metadata.json: data date + per-table schema_version + schema_changelog."""
    tables = {}
    for name, df in written.items():
        tables[name] = {
            "schema_version": SCHEMA_VERSIONS.get(name, "1.0"),
            "rows": int(len(df)),
            "columns": list(df.columns),
        }
    meta = {
        "data_date": str(date.today()),
        "schema_version": "2.0",
        "release": provenance(),
        "stale_sources": json.loads(source_csv("sources.json").read_text())["stale"],
        "processed_date": str(date.today()),
        "tables": tables,
        "schema_changelog": SCHEMA_CHANGELOG,
    }
    (PROCESSED_DIR / "metadata.json").write_text(json.dumps(meta, indent=2) + "\n")
    print(f"  Saved: metadata.json (data_date={meta['data_date']})")


def main() -> None:
    print("=== Cleaning Data ===\n", flush=True)
    written = process_airport_data()
    carrier, totals = process_carrier_data()
    written.update(
        carrier_monthly=carrier,
        domestic_national_monthly=totals,
        reporting_status=reporting_status(
            carrier,
            totals,
            written["airport_monthly"],
            pd.read_csv(source_csv("domestic/source_notes.csv")),
            MAPPINGS,
        ),
    )
    for name, frame in written.items():
        frame.to_csv(PROCESSED_DIR / f"{name}.csv", index=False)
        print(f"Saved {len(frame):,} rows of {name}")
    write_metadata(written)
    print("\nDone.", flush=True)


if __name__ == "__main__":
    main()
