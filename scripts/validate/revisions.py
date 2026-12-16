"""Revision log: which published values moved since the last data commit.

Git *is* the snapshot store - the processed CSVs are committed, so we diff the
freshly-regenerated working-tree CSV against the version in the last commit
(``git show HEAD:<path>``) keyed on the table's natural key. A restated past value
then reads as a disclosed restatement in ``REVISIONS.md``, not a silent edit.

Run this BEFORE committing the new data (regenerate → validate → revisions →
commit), so HEAD still holds the previous refresh.
"""

from __future__ import annotations

import io
import argparse
import json
import yaml
import numpy as np
import subprocess
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent.parent
PROCESSED_DIR = ROOT / "data" / "processed"
REVISIONS_PATH = PROCESSED_DIR / "REVISIONS.md"

LAYERS = {
    "domestic_national_monthly": ["year", "month", "service_type"],
    "airports": ["airport_id"],
    "airport_coverage": ["year", "cadence", "airport"],
    "reporting_status": ["period", "dataset"],
    "airport_monthly": ["year", "month", "airport"],
    "airport_international_quarterly": ["year", "quarter", "airport"],
    "carrier_monthly": ["year", "month", "airline", "service_type"],
    "domestic_route_monthly": ["year", "month", "origin", "destination"],
    # Derived, so a movement here with no movement above is a derivation bug.
    # Keyed with `category`: (year, airport) alone is NOT unique here.
    "airport_yearly": ["year", "airport", "category"],
}
MATERIAL_PCT = 1.0  # surface deltas above this percent prominently
PERIOD_COLS = ("year", "month", "quarter")  # key columns that locate a row in time


def _committed_version(rel_path: str, ref="HEAD") -> pd.DataFrame | None:
    try:
        blob = subprocess.run(
            ["git", "show", f"{ref}:{rel_path}"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=True,
        ).stdout
    except subprocess.CalledProcessError:
        return None
    if not blob.strip():
        return None
    return pd.read_csv(io.StringIO(blob))


def compute_changes(
    old: pd.DataFrame, new: pd.DataFrame, key: list[str]
) -> list[tuple]:
    """Pure diff of passenger values keyed on ``key``: (period, entity, old, new, kind).

    ``period`` is the time part of the key (year/month/quarter); ``entity`` is
    whatever else identifies the row - an airport, or an airline plus service
    type, or a route's origin and destination.
    """
    period_cols = [k for k in key if k in PERIOD_COLS]
    entity_cols = [k for k in key if k not in PERIOD_COLS]
    merged = old.merge(
        new, on=key, how="outer", suffixes=("_old", "_new"), indicator=True
    )
    merged = merged.rename(columns={"_merge": "merge_ind"})
    changes = []
    for row in merged.itertuples(index=False):
        d = row._asdict()
        old_p, new_p, ind = (
            d.get("passengers_old"),
            d.get("passengers_new"),
            d["merge_ind"],
        )
        period = "-".join(str(d[k]) for k in period_cols)
        entity = " ".join(str(d[k]) for k in entity_cols)
        if ind == "left_only":
            changes.append((period, entity, int(old_p), None, "removed"))
        elif ind == "right_only":
            changes.append((period, entity, None, int(new_p), "added"))
        elif old_p != new_p:
            changes.append((period, entity, int(old_p), int(new_p), "restated"))
    return changes


def count_other_column_changes(
    old: pd.DataFrame, new: pd.DataFrame, key: list[str]
) -> int:
    """Rows present in both versions whose non-key, non-passenger values moved.

    ``compute_changes`` itemises passengers only, so a table can be rewritten
    wholesale in another column and still show as "no changes": an upstream
    dtype accident once restated every published load factor from 86.66 to
    86.66023056391617 without touching a passenger count. This counts those
    rows so the log states they exist.
    """
    shared = [
        c
        for c in old.columns
        if c in new.columns and c not in key and c != "passengers"
    ]
    if not shared:
        return 0
    merged = old.merge(new, on=key, how="inner", suffixes=("_old", "_new"))
    if merged.empty:
        return 0
    moved = pd.Series(False, index=merged.index)
    for column in shared:
        a, b = merged[f"{column}_old"], merged[f"{column}_new"]
        moved |= ~((a == b) | (a.isna() & b.isna()))
    return int(moved.sum())


def diff_layer(name: str, key: list[str]) -> dict:
    path = PROCESSED_DIR / f"{name}.csv"
    if not path.exists():
        return {"layer": name, "status": "absent"}
    new = pd.read_csv(path)
    # A key that is not unique turns the outer merge into a cartesian product and
    # invents changes in an unchanged file, so refuse rather than report fiction.
    dup = int(new.duplicated(key).sum())
    if dup:
        raise ValueError(
            f"{name}: {dup} row(s) share the diff key {key}; "
            "the layer's key in LAYERS is wrong"
        )
    old = _committed_version(f"data/processed/{name}.csv")
    if old is None:
        return {"layer": name, "status": "baseline", "rows": len(new)}
    return {
        "layer": name,
        "status": "diffed",
        "changes": compute_changes(old, new, key),
        "other_column_changes": count_other_column_changes(old, new, key),
    }


FIELDS = [
    "release_id",
    "release_date",
    "table",
    "period",
    "entity",
    "column",
    "old",
    "new",
    "kind",
]
LEDGER = PROCESSED_DIR / "revisions.csv"
ALLOWED = Path(__file__).with_name("revisions_allowed.yaml")


def natural_index(name, frame, ids):
    df = frame.copy()
    keys = []
    for field in LAYERS[name]:
        if field in ("airport", "origin", "destination"):
            id_field = field + "_id"
            if id_field not in df:
                df[id_field] = df[field].map(ids).fillna(df[field])
            field = id_field
        keys.append(field)
    indexed = df.set_index(keys)
    if not indexed.index.is_unique:
        raise ValueError(f"Non-unique {name} key {keys}")
    return indexed


def labels(index, keys):
    fields = dict(zip(keys, index if isinstance(index, tuple) else (index,)))
    period = str(fields.pop("period", fields.pop("year", "")))
    if "month" in fields:
        period += f"-{fields.pop('month'):02}"
    if "quarter" in fields:
        period += f"Q{fields.pop('quarter')}"
    return period, " ".join(map(str, fields.values()))


def deletion_failures(layers):
    from .checks import _fail

    allowed = yaml.safe_load(ALLOWED.read_text()) or {}
    ids = dict(zip(layers["airports"].airport, layers["airports"].airport_id))
    findings = []
    for name, new in layers.items():
        old = _committed_version(f"data/processed/{name}.csv")
        if old is None:
            continue
        try:
            a, b = [natural_index(name, f, ids) for f in (old, new)]
        except ValueError as error:
            findings.append(_fail("revisions." + name, "BLOCKING", str(error)))
            continue
        removed = [
            " ".join(labels(k, a.index.names)) for k in a.index.difference(b.index)
        ]
        missing = [k for k in removed if not allowed.get(name, {}).get(k)]
        if missing:
            findings.append(
                _fail(
                    "revisions." + name,
                    "BLOCKING",
                    f"{len(missing)} keys disappeared, including {missing[:10]}",
                )
            )
    return findings


def changes(name, old, new, ids):
    if old is None:
        old = new.iloc[:0]
    for col in sorted(set(new) ^ set(old)):
        yield (
            "",
            "",
            col,
            col if col in old else "",
            col if col in new else "",
            "schema",
        )
    a, b = [natural_index(name, f, ids) for f in (old, new)]
    keys = a.index.names
    for idx in a.index.difference(b.index):
        yield *labels(idx, keys), "row", a.loc[idx].to_json(), "", "removed"
    additions = {}
    for idx in b.index.difference(a.index):
        period, _ = labels(idx, keys)
        additions[period] = additions.get(period, 0) + 1
    for period, n in sorted(additions.items()):
        yield period, "", "rows", "", n, "added"
    shared = a.index.intersection(b.index)
    if shared.empty:
        return
    a, b = a.loc[shared], b.loc[shared]
    for col in a.columns.intersection(b.columns):
        x, y = a[col], b[col]
        if pd.api.types.is_numeric_dtype(x) and pd.api.types.is_numeric_dtype(y):
            changed = (x - y).abs().ge(1e-9) | (x.isna() != y.isna())
        else:
            changed = x.fillna("").astype(str) != y.fillna("").astype(str)
        for i in np.flatnonzero(changed):
            yield *labels(shared[i], keys), col, x.iloc[i], y.iloc[i], "restated"


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def events(ref="HEAD", snapshot=None):
    ids = (
        pd.read_csv(PROCESSED_DIR / "airports.csv")
        .set_index("airport")
        .airport_id.to_dict()
    )
    day = (
        git("show", "-s", "--format=%as", snapshot)
        if snapshot
        else json.loads((PROCESSED_DIR / "metadata.json").read_text())["data_date"]
    )
    release = day + "-" + git("rev-parse", "--short=10", ref)
    for name in LAYERS:
        path = f"data/processed/{name}.csv"
        new = (
            _committed_version(path, snapshot) if snapshot else pd.read_csv(ROOT / path)
        )
        if new is None:
            continue
        old = (
            None
            if snapshot and snapshot.startswith("cb5eef8")
            else _committed_version(path, ref)
        )
        for event in changes(name, old, new, ids):
            yield release, day, name, *event


def render(ledger):
    lines = [
        "# Published revisions",
        "",
        "[Every changed field and removed row](revisions.csv) is available as CSV. "
        "Added rows are counted by period. A restatement can change several fields.",
        "",
    ]
    for release, frame in ledger.groupby("release_id", sort=False):
        lines.extend(
            [
                f"## {release}",
                "",
                "| Table | Added rows | Removed rows | Restated rows | Changed fields | Schema |",
                "| --- | ---: | ---: | ---: | ---: | --- |",
            ]
        )
        for table, part in frame.groupby("table"):
            count = sum(int(n) for n in part[part.kind == "added"].new)
            edited = part[part.kind == "restated"]
            schema = ", ".join(
                ("+" if r.new else "−") + r.column
                for r in part[part.kind == "schema"].itertuples()
            )
            rows = len(edited.drop_duplicates(["period", "entity"]))
            lines.append(
                f"| {table} | {count:,} | {(part.kind == 'removed').sum():,} | {rows:,} | {len(edited):,} | {schema} |"
            )
        lines.append("")
    return "\n".join(lines) + "\n"


def run_revisions(write=True, backfill=False):
    prior = (
        pd.read_csv(LEDGER, dtype=str, keep_default_na=False)
        if LEDGER.exists()
        else pd.DataFrame(columns=FIELDS)
    )
    rows = []
    if backfill:
        for commit in git(
            "rev-list", "--reverse", "cb5eef8^..HEAD", "--", "data/processed/*.csv"
        ).splitlines():
            rows.extend(events(commit + "^", commit))
    rows.extend(events())
    fresh = pd.DataFrame(rows, columns=FIELDS).fillna("").astype(str)
    # Replace the working release, including when a trial change was reverted.
    day = json.loads((PROCESSED_DIR / "metadata.json").read_text())["data_date"]
    pending = day + "-" + git("rev-parse", "--short=10", "HEAD")
    ledger = pd.concat([prior[prior.release_id != pending], fresh], ignore_index=True)
    ledger = ledger.drop_duplicates(
        ["release_id", "table", "period", "entity", "column"], keep="last"
    )
    ledger = ledger.sort_values(
        ["release_id", "table", "period", "entity", "column"],
        ascending=[False, True, True, True, True],
    )
    if write:
        ledger.to_csv(LEDGER, index=False)
        REVISIONS_PATH.write_text(render(ledger))
    print(f"Revision log has {len(ledger):,} entries")
    return ledger


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--backfill", action="store_true")
    run_revisions(backfill=parser.parse_args().backfill)
