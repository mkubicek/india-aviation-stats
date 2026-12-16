"""Regression checks for the publication boundary and explorer projections."""

from datetime import date
import json
from pathlib import Path
import re
import shutil

import pandas as pd
import pytest

import chart
import ci_report
import explore
import metrics
import normalize
import publication
from validate import controls, revisions

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data/processed"


def read(name):
    return pd.read_csv(DATA / (name + ".csv"))


def test_one_copy_per_reporting_unit(tmp_path):
    a, b = [
        tmp_path / ("DOM CITYPAIR DATA, " + month + " 2026.xlsx")
        for month in ["OCTOBER", "October "]
    ]
    a.write_bytes(b"same")
    assert normalize.select_sources([a]) == ([a], [], [])
    b.write_bytes(a.read_bytes())
    assert (
        normalize.select_sources([a, b])
        == normalize.select_sources([b, a])
        == ([a], [(a, b)], [])
    )
    b.write_bytes(b"different")
    with pytest.raises(normalize.SourceConflictError) as err:
        normalize.select_sources([a, b])
    assert all(s in str(err.value) for s in (a.name, b.name, "mtime", "bytes"))


def test_normalized_snapshot_stays_exact_on_cache_miss(tmp_path, monkeypatch):
    out = tmp_path / "normalized"
    old = normalize.AGGREGATED_DIR
    shutil.copytree(old, out)
    monkeypatch.setattr(normalize, "AGGREGATED_DIR", out)
    monkeypatch.setattr(normalize, "DGCA_RAW_DIR", tmp_path / "empty")
    normalize.aggregate_all()
    for path in old.rglob("*.csv"):
        assert path.read_bytes() == (out / path.relative_to(old)).read_bytes(), path
    data = json.loads((out / "sources.json").read_text())
    assert data["stale"] and data["stale"].items() <= data["hashes"].items()


def test_note_only_source_survives_cache_miss(tmp_path, monkeypatch):
    monkeypatch.setattr(normalize, "AGGREGATED_DIR", tmp_path)
    monkeypatch.setattr(normalize, "DGCA_RAW_DIR", tmp_path / "empty")
    name = "Details of metro and non metro November 2026.xlsx"
    register = tmp_path / "sources.json"
    register.write_text(json.dumps({"hashes": {name: "abc"}}))
    notes = tmp_path / "domestic/source_notes.csv"
    notes.parent.mkdir()
    snapshot = f"file,sheet,cell,text,period\n{name},1,A33,Missing filing,unknown\n"
    notes.write_text(snapshot)
    normalize.aggregate_all()
    assert notes.read_text() == snapshot
    assert json.loads(register.read_text())["stale"] == {name: "abc"}


@pytest.mark.parametrize("unit", ["THOUSAND", "THOUSANDS", "(IN NUMBER)", "MILLION"])
def test_all_kilometre_units_checked(unit):
    frame = pd.DataFrame([["MONTH"] + [unit] * 16, [None] + [unit] * 16])
    if unit.startswith("THOUSAND"):
        normalize.check_units(frame, Path("test.xlsx"))
    else:
        with pytest.raises(ValueError, match="test.xlsx sheet 1!D2"):
            normalize.check_units(frame, Path("test.xlsx"))


@pytest.mark.parametrize(
    "ratio,label",
    [
        (-0.0003935, "−0.04%"),
        (0.0003935, "+0.04%"),
        (0, "0.0%"),
        (1e-5, "+<0.01%"),
        (-1e-5, "−<0.01%"),
        (-0.0635, "−6.3%"),
        (None, "Unavailable"),
        (float("nan"), "Unavailable"),
    ],
)
def test_signed_changes(ratio, label):
    assert chart.fmt_change_pct(ratio) == label


def test_published_totals_and_internal_gap():
    national = chart.load_national()
    demand = metrics.domestic_demand_series(national)
    assert demand.trailing_12m["2017-12"] == 116775928
    assert demand.national["2020-04"] == 0
    assert demand.national["2026-10"] == 13294975
    assert demand.trailing_12m["2026-10"] == 165131036
    m = read("airport_monthly")
    assert m[(m.year == 2026) & (m.month == 10)].passengers.sum() == 26589950
    matrix = metrics.domestic_airport_matrix(m)
    assert pd.isna(matrix.loc["2025-12", "HSR"])
    assert pd.isna(chart.complete_rolling_sum(matrix, 12).loc["2026-08", "HSR"])
    q = read("airport_international_quarterly")
    assert not q.airport.eq("GOX").any()
    assert q.query("airport=='GOI' and year==2019").passengers.sum() == 489163
    assert q.query("airport=='GOI_GOX' and year==2023").passengers.sum() == 230422
    assert (
        read("carrier_monthly")
        .query(
            "airline=='IndiGo' and year==2016 and month==1 and service_type=='scheduled_domestic'"
        )
        .passenger_km_thousands.item()
        == 2818080
    )


def test_latest_complete_window_has_own_dates():
    national = metrics.domestic_demand_series(chart.load_national()).national.loc[
        :"2026-08"
    ]
    result = chart.window_metric("test", national.drop(pd.Period("2026-07")), 12, 12)
    assert result["period"] == {"start": "2025-07", "end": "2026-06"}
    assert result["value"] == 168113923
    assert result["status"] == "incomplete"
    q = metrics.international_gateway_throughput(
        read("airport_international_quarterly")
    ).loc[:"2026Q3"]
    result = chart.window_metric("test", q.drop(pd.Period("2026Q1")), 4, 4)
    assert result["value"] == 77979936 and result["period"]["end"] == "2025Q4"


@pytest.mark.parametrize("end,width", [("2026-10", 12), ("2026Q3", 4)])
def test_share_windows_wait_for_backfill(end, width):
    end = pd.Period(end)
    both = pd.period_range(end=end, periods=2 * width)
    gap = both.append(pd.PeriodIndex([end + 2]))
    latest, previous = chart.complete_share_window_periods(gap, window=width)
    assert previous + latest == list(both)
    with pytest.raises(ValueError, match="consecutive"):
        chart.complete_share_window_periods(gap[1:], window=width)
    repaired = gap.append(pd.PeriodIndex([end + 1]))
    latest, previous = chart.complete_share_window_periods(repaired, window=width)
    assert previous + latest == list(both + 2)


def test_absence_after_exit_and_resubmission():
    rows = [
        (2023, m, a, 100, "scheduled_domestic")
        for m in range(1, 7)
        for a in ["IndiGo", "SpiceJet", "Go First"]
        if m < 6 or a == "IndiGo"
    ]

    def status():
        frame = pd.DataFrame(
            rows, columns=["year", "month", "airline", "passengers", "service_type"]
        )
        result = publication.reporting_status(
            frame,
            frame.groupby(
                ["year", "month", "service_type"], as_index=False
            ).passengers.sum(),
            frame,
            pd.DataFrame(),
            chart.MAPPINGS,
        )
        return result[result.period == "2023-06"]

    assert status().reason.str.contains("SpiceJet").all()
    rows.append((2023, 6, "SpiceJet", 100, "scheduled_domestic"))
    assert status().status.eq("complete").all()


def test_controls_detect_changed_residual_and_missing_controls(tmp_path):
    layers = {
        name: read(name)
        for name in (
            "airport_monthly",
            "airport_international_quarterly",
            "domestic_national_monthly",
            "carrier_monthly",
        )
    }
    carrier = layers["carrier_monthly"]
    removed = carrier.query(
        "year==2017 and month==1 and airline=='IndiGo' and service_type=='scheduled_domestic'"
    )
    layers["carrier_monthly"] = carrier.drop(removed.index)
    layers["airport_monthly"] = pd.concat([layers["airport_monthly"]] * 2)
    delta, _ = controls.compare_sources(layers)
    assert delta["carrier"]["2017-01"] == 286465 + removed.passengers.item()
    assert delta["attribution"]["2026-10"] == -13294975
    for folder in ("domestic", "international"):
        (tmp_path / folder).symlink_to(
            ROOT / "data/normalized" / folder, target_is_directory=True
        )
    _, issues = controls.compare_sources(layers, tmp_path)
    assert any(f.check == "controls.missing" and f.status == "fail" for f in issues)


def test_revision_key_removal_and_float_threshold(monkeypatch):
    frame = read("carrier_monthly").iloc[:40].copy()
    monkeypatch.setattr(
        revisions,
        "_committed_version",
        lambda path: frame if "carrier_monthly" in path else None,
    )
    findings = revisions.deletion_failures(
        {"carrier_monthly": frame.iloc[:1], "airports": read("airports")}
    )
    assert findings[0].status == "fail" and "39 keys" in findings[0].message
    new = frame.copy()
    new["freight_tonnes"] += 1e-10
    assert not list(revisions.changes("carrier_monthly", frame, new, {}))


def test_incident_lifecycle():
    def decide(data, opened=False):
        return ci_report.decide(data, opened, date(2026, 7, 1), date(2026, 9, 1))

    failure = {
        "tests": "failure",
        "validate": "failure",
        "log": "FAILED monthly 2026-11",
    }
    action, body = decide(failure)
    assert (
        action == "create"
        and "tests" in body
        and "2026-11" in body
        and "45 days" in body
    )
    assert decide(failure, True)[0] == "append"
    assert decide({"validate": "failure"})[0] == "create"
    assert "timeout" in decide({"timed_out": True})[1]
    success = {name: "success" for name in ("tests", "validate", "charts", "push", "pages")}
    assert decide(dict(success, pages="failure"), True)[0] == "append"
    assert decide(dict(success, pages="skipped"), True)[0] != "close"
    assert decide(success)[0] == "none"
    assert decide(success, True)[0] == "close"
    assert decide(dict(success, published=False), True)[0] == "append"


def test_explorer_reconstructs_all_rows(tmp_path):
    explore.build(tmp_path)
    index = json.loads((tmp_path / "index.json").read_text())
    payload = {
        key: json.loads((tmp_path / "airport" / (row["id"] + ".json")).read_text())
        for key, row in index["airports"].items()
    }
    for name, kind in [
        ("airport_monthly", "dom"),
        ("airport_international_quarterly", "intl"),
    ]:
        expected = read(name)
        assert sum(len(obj[kind]) for obj in payload.values()) == len(expected)
        for r in expected.itertuples():
            p = f"{r.year}-{r.month:02}" if kind == "dom" else f"{r.year}Q{r.quarter}"
            assert payload[r.airport][kind][p] == [
                r.passengers,
                r.departures,
                r.arrivals,
            ]
    routes = read("domestic_route_monthly")
    assert sum(
        n is not None
        for obj in payload.values()
        for group in obj["routes"].values()
        for pair in group.values()
        for n in pair
    ) == 2 * len(routes)
    for r in routes.itertuples():
        p = f"{r.year}-{r.month:02}"
        assert payload[r.origin]["routes"][r.destination][p][0] == r.passengers
        assert payload[r.destination]["routes"][r.origin][p][1] == r.passengers
    assert (
        sum(
            n or 0
            for group in payload["GOX"]["routes"].values()
            for p, pair in group.items()
            if "2025-09" <= p <= "2026-08"
            for n in pair
        )
        == 4767084
    )


def test_readme_catalog_and_chart_alternatives():
    tables = json.loads((DATA / "metadata.json").read_text())["tables"]
    names = re.findall(
        r"^\| .([a-z_]+)\.csv. \|", (ROOT / "README.md").read_text(), re.M
    )
    assert set(names) == set(tables)
    for path in ("charts", "charts/noida"):
        records = json.loads((ROOT / path / "manifest.json").read_text())["charts"]
        for name, record in records.items():
            if record["file"].endswith(".png"):
                assert record["alt"] and record["alt"] != name
                assert (ROOT / record["table"]).exists()


def test_long_title_fits():
    fig, ax = chart.plt.subplots(figsize=chart.FIGSIZE_WIDE)
    chart.style_axis(ax, "Long title " * 36, "A measured subtitle")
    chart.fit_text(fig)
    assert 1 < len(ax.get_title(loc="left").splitlines()) <= 3
    chart.plt.close(fig)


def test_transfer_preserves_every_august_direction():
    routes = read("domestic_route_monthly")
    airport = read("airport_monthly")
    monthly = airport.query("year==2026 and month==8 and airport=='VTZ_BPM'")
    assert monthly.passengers.item() == 202305
    assert monthly.iata.isna().all()
    assert (
        airport.query("year==2026 and month==9 and airport=='BPM'").iata.item() == "VTZ"
    )
    subset = routes.query(
        "year==2026 and month==8 and (origin=='VTZ_BPM' or destination=='VTZ_BPM')"
    )
    assert len(subset) == 26 and subset.passengers.sum() == monthly.passengers.item()
    assert (
        subset[subset.origin == "VTZ_BPM"].passengers.sum() == monthly.departures.item()
    )


def test_ledger_preserves_historical_counts():
    history = read("revisions")
    september = history[history.release_date == "2026-09-21"]
    assert september[september.kind == "added"].new.astype(int).sum() == 1420
    assert len(september[september.kind == "removed"]) == 39
    august = history[history.release_date == "2026-08-18"]
    assert august[august.kind == "added"].new.astype(int).sum() == 1448
    assert (
        len(
            august[august.kind == "restated"].drop_duplicates(
                ["table", "period", "entity"]
            )
        )
        == 1855
    )
    assert (
        len(
            history[
                (history.release_date == "2026-08-24") & (history.kind == "restated")
            ]
        )
        == 2
    )
    assert not history.duplicated(
        ["release_id", "table", "period", "entity", "column"]
    ).any()


def test_identical_city_aliases_preserve_repeated_rows(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    rows = [
        ["S.No.", "CITY 1", "CITY 2", "PASSENGERS TO CITY 2", "PASSENGERS FROM CITY 2"],
        [1, "Delhi", "Mumbai", 10, 0],
        [2, "Delhi", "Mumbai", 20, 15],
    ]
    path = src / "DOM CITYPAIR DATA, October 2026.xlsx"
    pd.DataFrame(rows).to_excel(path, header=False, index=False)
    shutil.copyfile(path, src / "DOM CITYPAIR DATA, OCTOBER  2026.xlsx")
    normalize.aggregate_domestic_city(src, tmp_path)
    out = tmp_path / "domestic/city.csv"
    expected = out.read_bytes()
    normalized = pd.read_csv(out)
    assert len(normalized) == 2 and normalized.PaxToCity2.sum() == 30
    normalize.aggregate_domestic_city(src, tmp_path)
    assert out.read_bytes() == expected


def test_seasonality_requires_twelve_months_per_airport_and_excludes_lockdowns():
    frame = pd.DataFrame(
        [
            (y, m, a, 1000 if y == 2020 and m == 1 else 100)
            for a in ("A", "B")
            for y in range(2019, 2023)
            for m in range(1, 13)
            if (a, y, m) != ("B", 2019, 12)
        ],
        columns=["year", "month", "airport", "passengers"],
    )
    result = chart.seasonality_fingerprint_matrix(
        frame, min_complete_years=2, min_latest_t12=0
    )
    assert list(result.index) == ["A"] and result.loc["A", 1] == 100
    baseline = chart.seasonality_fingerprint_matrix(
        frame, min_complete_years=2, min_latest_t12=0, excluded_years=()
    )
    assert baseline.loc["A", 1] > 100
