"""Coverage, identity and source provenance for the published tables."""

import hashlib
import json
import subprocess
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]


def reporting_status(carrier, national, monthly, notes, mappings):
    from metrics import KNOWN_ZERO_MONTHS

    sched = carrier[carrier.service_type == "scheduled_domestic"]
    by_airline = sched.pivot(
        index=["year", "month"], columns="airline", values="passengers"
    )
    by_airline.index = pd.PeriodIndex(
        [f"{y}-{m}" for y, m in by_airline.index], freq="M"
    )
    issues, suspect = {}, {}
    for note in notes.itertuples():
        if note.period == "unknown" or (
            "freight" in note.text.lower() and "passenger" not in note.text.lower()
        ):
            continue
        scope = "city" if "CITYPAIR" in note.file.upper() else "carrier"
        issues.setdefault(
            (scope, note.period),
            (note.text.lstrip("*").removeprefix("Note: "), f"{note.file}!{note.cell}"),
        )
    history = by_airline.reindex(
        pd.period_range(by_airline.index.min(), by_airline.index.max(), freq="M")
    )
    prior = history.fillna(0).rolling(3).sum().shift()
    for period, volumes in prior.iterrows():
        if (
            any(period - i in KNOWN_ZERO_MONTHS for i in range(4))
            or not volumes.sum()
            or history.loc[period - 3 : period - 1].isna().all(axis=1).any()
        ):
            continue
        for airline in volumes.index[
            (volumes >= 0.005 * volumes.sum()) & history.loc[period].isna()
        ]:
            meta = mappings["airlines"].get(airline, {})
            if (
                meta.get("active_from", "")
                <= str(period)
                <= meta.get("active_to", "9999-12")
            ):
                suspect.setdefault(
                    str(period),
                    (
                        f"{airline} absent after material recent traffic",
                        "carrier_monthly, prior three months",
                    ),
                )
    rows = []
    totals = (
        national[national.service_type == "scheduled_domestic"]
        .set_index(["year", "month"])
        .passengers
    )
    residual = totals.sub(sched.groupby(["year", "month"]).passengers.sum())
    for name, df in [
        ("domestic_national_monthly", national),
        ("carrier_monthly", carrier),
        ("airport_monthly", monthly),
        ("domestic_route_monthly", monthly),
    ]:
        for year, month in sorted(set(zip(df.year, df.month))):
            period = f"{year}-{month:02}"
            scope = (
                "city"
                if name in ("airport_monthly", "domestic_route_monthly")
                else "carrier"
            )
            reason, evidence = issues.get((scope, period), ("", ""))
            delta = residual.get((year, month), 0)
            # If totaldom already contains more passengers than the named
            # filings, an absent airline is evidence about the breakdown only.
            # Controls block any unapproved discrepancy before publication.
            if not reason and pd.notna(delta) and delta != 0:
                if name == "carrier_monthly":
                    reason, evidence = "Unreconciled airline breakdown", "DGCA totaldom"
            elif not reason and period in suspect:
                reason, evidence = suspect[period]
            rows.append(
                (period, name, "incomplete" if reason else "complete", reason, evidence)
            )
    return pd.DataFrame(
        rows, columns=["period", "dataset", "status", "reason", "evidence"]
    )


def build_coverage(monthly, quarterly):
    rows = []
    for frame, field, freq in [(monthly, "month", "M"), (quarterly, "quarter", "Q")]:
        labels = (
            frame.year.astype(str)
            + ("-" if freq == "M" else "Q")
            + frame[field].astype(str)
        )
        frame = frame.assign(period=pd.PeriodIndex(labels, freq=freq))
        calendar = pd.period_range(frame.period.min(), frame.period.max(), freq=freq)
        for key, group in frame.groupby("airport"):
            seen = set(group.period)
            first, last = min(seen), max(seen)
            for year in range(first.year, last.year + 1):
                expected = calendar[calendar.year == year]
                observed = group[group.year == year]
                missing = [
                    str(p) for p in expected if first < p < last and p not in seen
                ]
                rows.append(
                    (
                        key,
                        freq,
                        year,
                        len(expected),
                        len(observed),
                        int((observed.passengers == 0).sum()),
                        str(first),
                        str(last),
                        ";".join(missing),
                    )
                )
    return pd.DataFrame(
        rows,
        columns=[
            "airport",
            "cadence",
            "year",
            "periods_expected",
            "periods_observed",
            "periods_zero",
            "first_observed",
            "last_observed",
            "missing",
        ],
    )


def add_identifiers(frame, entities):
    for key in ("airport", "origin", "destination"):
        if key not in frame:
            continue
        pos = frame.columns.get_loc(key) + 1
        ids = frame[key].map({k: r["id"] for k, r in entities.items()})
        codes = frame[key].map({k: r.get("iata") for k, r in entities.items()})
        for legacy, info in entities.items():
            if not ("iata_valid_to" in info or "iata_valid_from" in info):
                continue
            mask = frame[key].eq(legacy)
            if not mask.any():
                continue
            selected = frame.loc[mask]
            dates = selected.year.astype(str)
            freq = "Y"
            if "month" in selected:
                dates += "-" + selected.month.astype(str)
                freq = "M"
            elif "quarter" in selected:
                dates += "Q" + selected.quarter.astype(str)
                freq = "Q"
            periods = pd.PeriodIndex(dates, freq=freq)
            valid = (
                periods.start_time >= info.get("iata_valid_from", "1900-01-01")
            ) & (
                periods.end_time.normalize() <= info.get("iata_valid_to", "2200-12-31")
            )
            codes.loc[selected.index[~valid]] = None
        frame.insert(pos, key + "_id", ids)
        frame.insert(pos + 1, "iata" if key == "airport" else key + "_iata", codes)
    return frame


def reference(monthly, entities):
    periods = monthly.year.astype(str) + "-" + monthly.month.astype(str).str.zfill(2)
    span = periods.groupby(monthly.airport).agg(["min", "max"])
    rows = []
    for key, info in sorted(entities.items()):
        row = dict(airport_id=info["id"], airport=key)
        for field in (
            "iata",
            "icao",
            "name",
            "city",
            "state",
            "lat",
            "lon",
            "iata_valid_from",
            "iata_valid_to",
        ):
            row[field] = info.get(field)
        row["first_month"], row["last_month"] = (
            span.loc[key] if key in span.index else ("", "")
        )
        rows.append(row)
    return pd.DataFrame(rows)


def provenance():
    def sha(path):
        return hashlib.sha256(path.read_bytes()).hexdigest()

    normalized = ROOT / "data/normalized"
    release = dict(
        mappings_sha256=sha(ROOT / "mappings.yaml"),
        sources_manifest_sha256=sha(ROOT / "data/sources_manifest.csv"),
        normalized_sha256={
            str(p.relative_to(normalized)): sha(p)
            for p in sorted(normalized.rglob("*"))
            if p.is_file()
        },
    )
    code = hashlib.sha256()
    for path in sorted((ROOT / "scripts").rglob("*.py")):
        code.update(str(path.relative_to(ROOT)).encode() + b"\0" + path.read_bytes())
    release["code_sha256"] = code.hexdigest()
    release["id"] = hashlib.sha256(
        json.dumps(release, sort_keys=True).encode()
    ).hexdigest()[:16]
    try:
        release["code_commit"] = (
            subprocess.run(
                ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True
            ).stdout.strip()
            or None
        )
    except FileNotFoundError:
        release["code_commit"] = None
    return release
