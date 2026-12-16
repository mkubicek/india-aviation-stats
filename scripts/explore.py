"""Build a small search index and one independently loadable airport per file."""

import csv
import json
from pathlib import Path

import pandas as pd
import yaml

from metrics import latest_complete_span

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data/processed"


def read(name):
    with (DATA / (name + ".csv")).open() as stream:
        yield from csv.DictReader(stream)


def dump(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n")


def build(out=ROOT / "explore"):
    directory = out / "airport"
    directory.mkdir(parents=True, exist_ok=True)
    mappings = yaml.safe_load((ROOT / "mappings.yaml").read_text())
    catalog = {row["airport"]: row for row in read("airports")}
    files = {key: dict(dom={}, intl={}, routes={}) for key in catalog}
    for layer, field in [
        ("airport_monthly", "dom"),
        ("airport_international_quarterly", "intl"),
    ]:
        for row in read(layer):
            p = row["year"] + (
                "-" + row["month"].zfill(2) if field == "dom" else "Q" + row["quarter"]
            )
            files[row["airport"]][field][p] = [
                int(row[k]) for k in ("passengers", "departures", "arrivals")
            ]
    for row in read("domestic_route_monthly"):
        for i, (a, b) in enumerate(
            [("origin", "destination"), ("destination", "origin")]
        ):
            dest = files[row[a]]["routes"].setdefault(row[b], {})
            period = row["year"] + "-" + row["month"].zfill(2)
            pair = dest.setdefault(period, [None, None])
            if pair[i] is not None:
                raise ValueError(f"Duplicate route {row}")
            pair[i] = int(row["passengers"])
    airports = {}
    for key, info in files.items():
        if not any(info.values()):
            continue
        raw = catalog[key]
        entry = {
            k: raw[k]
            for k in (
                "name",
                "city",
                "state",
                "iata",
                "icao",
                "iata_valid_from",
                "iata_valid_to",
            )
            if raw[k]
        }
        entry["id"] = raw["airport_id"]
        if key in mappings["airport_systems"]:
            entry["members"] = mappings["airport_systems"][key]["members"]
        aliases = {
            name for name, value in mappings["airport_aliases"].items() if value == key
        }
        for variant in mappings["airports"].get(key, {}).get("variants", []):
            aliases.add(variant if isinstance(variant, str) else variant["label"])
        entry["aliases"] = sorted(aliases)
        airports[key] = entry
        dump(directory / (entry["id"] + ".json"), info)
    for path in directory.glob("*.json"):
        if path.stem not in {item["id"] for item in airports.values()}:
            path.unlink()
    status = {
        r["period"]: r
        for r in read("reporting_status")
        if r["dataset"] == "airport_monthly"
    }
    complete = pd.PeriodIndex(
        [k for k, v in status.items() if v["status"] == "complete"], freq="M"
    )
    latest = str(complete.max())
    busiest = sorted(
        (k for k in airports if latest in files[k]["dom"]),
        key=lambda k: -files[k]["dom"][latest][0],
    )[:6]
    first = min(
        [min(status)]
        + [
            q[:4] + "-" + str(int(q[-1]) * 3 - 2).zfill(2)
            for info in files.values()
            for q in info["intl"]
        ]
    )
    dump(
        out / "index.json",
        dict(
            airports=airports,
            start=first,
            end=max(status),
            complete=latest,
            window_end=str(latest_complete_span(complete, 12)[-1]),
            busiest=busiest,
            incomplete={
                k: v["reason"] for k, v in status.items() if v["status"] != "complete"
            },
            route_columns=list(next(read("domestic_route_monthly"))),
        ),
    )
    print(f"Published {len(airports)} airport files")


if __name__ == "__main__":
    build()
