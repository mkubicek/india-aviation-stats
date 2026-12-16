"""Independent passenger controls. Differences are signed source minus comparator."""

from pathlib import Path
import pandas as pd
import yaml
from .checks import _fail, _ok, _warn

ROOT = Path(__file__).resolve().parents[2]


def monthly(frame):
    return frame.year.astype(str) + "-" + frame.month.astype(str).str.zfill(2)


def scheduled(frame):
    data = frame[frame.service_type == "scheduled_domestic"]
    return data.passengers.groupby(monthly(data)).sum()


def compare_sources(layers, directory=ROOT / "data/normalized"):
    """Return observed residuals and missing/duplicate controls independently."""
    issues, residuals = [], {}

    def compare(name, source, comparator):
        delta = source.subtract(comparator)
        missing = delta.index[delta.isna()].tolist()
        if missing:
            issues.append(
                _warn("controls." + name, f"Unavailable for {', '.join(missing)}")
            )
        residuals[name] = {
            str(k): int(round(v)) for k, v in delta.dropna().items() if abs(v) > 0.00001
        }

    path = directory / "control_totals.csv"
    if not path.is_file():
        issues.append(
            _fail("controls.missing", "BLOCKING", "Source controls unavailable")
        )
        totals = pd.DataFrame(columns=["dataset", "period", "measure", "value"])
    else:
        totals = pd.read_csv(path)
    keys = ["dataset", "period", "measure"]
    if totals.duplicated(keys).any():
        issues.append(
            _fail(
                "controls.duplicate",
                "BLOCKING",
                "Duplicate totals for "
                + str(totals.loc[totals.duplicated(keys), keys].values.tolist()),
            )
        )
        totals = totals.drop_duplicates(keys)

    def control(name, values):
        part = totals[totals.dataset == name]
        # Some city files give the two direction sums only. When both forms
        # are present each must independently reconcile.
        combined = part.sort_values("measure").drop_duplicates("period", keep="last")
        compare(name, combined.set_index("period").value, values)
        extra = part[~part.index.isin(combined.index)].set_index("period").value
        if not extra.empty:
            compare(name + "_directions", extra, values.reindex(extra.index))

    nat = scheduled(layers["domestic_national_monthly"])
    airlines = scheduled(layers["carrier_monthly"])
    from metrics import KNOWN_ZERO_MONTHS

    for period in map(str, KNOWN_ZERO_MONTHS):
        if period in airlines and period not in nat:
            nat.loc[period] = 0
    if nat.index.max() < airlines.index.max():
        issues.append(
            _warn("controls.totaldom", "Airline filings extend beyond DGCA totals")
        )
    compare("carrier", nat, airlines)
    airport = layers["airport_monthly"]
    departures = airport.departures.groupby(monthly(airport)).sum()
    city = pd.read_csv(directory / "domestic/city.csv")
    city_periods = city.Year.astype(str) + "-" + city.Month.astype(str).str.zfill(2)
    journeys = (city.PaxToCity2 + city.PaxFromCity2).groupby(city_periods).sum()
    control("city", journeys)
    compare("attribution", journeys, departures)
    for period in map(str, KNOWN_ZERO_MONTHS):
        if period in journeys and period not in nat:
            nat.loc[period] = 0
    compare("city_vs_totaldom", nat[nat.index >= journeys.index.min()], journeys)
    intl = []
    for number, name in enumerate(
        ("carrier_quarterly", "carrier", "country", "city"), 1
    ):
        df = pd.read_csv(directory / "international" / (name + ".csv"))
        periods = "20" + df.Year.astype(str) + "Q" + df.Quarter.astype(str)
        value = df.filter(regex="^Pax").sum(axis=1).groupby(periods).sum()
        control(f"intl{number}", value)
        intl.append(value)
    compare("airline_quarter", intl[0], intl[1])
    compare("country", intl[2], intl[1])
    q = layers["airport_international_quarterly"]
    gateways = q.passengers.groupby(
        q.year.astype(str) + "Q" + q.quarter.astype(str)
    ).sum()
    compare("gateways", intl[2], gateways)
    compare("gateway_table1", intl[0], gateways)
    return residuals, issues


def exceptions():
    result = {}
    for path in sorted((ROOT / "assumptions").glob("*.md")):
        text = path.read_text()
        if text.startswith("---"):
            rule = yaml.safe_load(text.split("---", 2)[1])
            if rule.get("falsification") == "control-residual":
                key = rule["params"]["comparison"]
                if key in result:
                    raise ValueError(f"Duplicate residual policy {key}")
                result[key] = rule["params"]["periods"]
    result["gateway_table1"] = result.get("gateways", {})
    return result


def check_controls(layers, mappings):
    differences, findings = compare_sources(layers)
    allowed = exceptions()
    for name, delta in differences.items():
        if delta != allowed.get(name, {}):
            findings.append(
                _fail(
                    "controls." + name,
                    "BLOCKING",
                    f"Residuals changed: {delta}, expected {allowed.get(name, {})}",
                )
            )
        elif delta:
            findings.append(
                _ok(
                    "controls." + name,
                    "BLOCKING",
                    f"Documented differences in {len(delta)} periods, net {sum(delta.values()):+,}",
                )
            )
        elif not any(i.check == "controls." + name for i in findings):
            findings.append(
                _ok("controls." + name, "BLOCKING", "All available periods reconcile")
            )

    def require(condition, key, message):
        if not condition:
            findings.append(_fail(key, "BLOCKING", message))

    refs = layers["airports"]
    require(
        refs.airport_id.str.fullmatch("[a-z0-9]+(?:-[a-z0-9]+)*").all(),
        "identity.slug",
        "Invalid stable airport identifier",
    )
    require(
        refs.airport_id.notna().all()
        and refs.airport_id.is_unique
        and refs.airport.is_unique,
        "identity.unique",
        "Reference keys must be unique and present",
    )
    ids = dict(zip(refs.airport, refs.airport_id))
    entities = mappings["airports"] | mappings["airport_systems"]
    require(
        ids == {key: info["id"] for key, info in entities.items()},
        "identity.crosswalk",
        "Reference keys differ from reviewed mappings",
    )
    national = layers["domestic_national_monthly"]
    require(
        not national.duplicated(["year", "month", "service_type"]).any()
        and national.passengers.ge(0).all()
        and national.source.eq("DGCA totaldom").all(),
        "national.totals",
        "Invalid or duplicate national total",
    )
    coverage = layers["airport_coverage"]
    require(
        not coverage.duplicated(["year", "airport", "cadence"]).any()
        and coverage.periods_observed.le(coverage.periods_expected).all()
        and coverage.periods_zero.le(coverage.periods_observed).all(),
        "coverage.counts",
        "Invalid coverage count or repeated key",
    )
    refs = refs[~refs.airport.isin(mappings["airport_systems"])]
    if refs.iata.isna().any():
        findings.append(
            _warn(
                "identity.codes",
                "No verified single IATA for "
                + ", ".join(refs[refs.iata.isna()].airport),
            )
        )
    status = layers["reporting_status"]
    require(
        set(status.status) <= {"complete", "incomplete", "provisional"}
        and not status.duplicated(["period", "dataset"]).any(),
        "coverage.status",
        "Invalid or duplicate reporting status",
    )
    for name, df in layers.items():
        for key in ("airport", "origin", "destination"):
            if key in df:
                require(
                    df[key].map(ids).eq(df[key + "_id"]).all(),
                    "identity." + name,
                    "Unknown or inconsistent " + key,
                )
        if "month" in df:
            periods = set(monthly(df))
            missing = periods - set(status.loc[status.dataset == name, "period"])
            require(
                not missing,
                "coverage." + name,
                f"No reporting status for {sorted(missing)}",
            )
    q = layers["airport_international_quarterly"]
    for system, info in mappings["airport_systems"].items():
        for frame, grain in [(q, "quarter"), (layers["airport_monthly"], "month")]:
            for period, group in frame.groupby(["year", grain]):
                present = set(group.airport)
                require(
                    system not in present or not present.intersection(info["members"]),
                    "gateway.overlap",
                    f"{period} includes {system} and member(s)",
                )
    invalid = q.airport.isin(mappings["airport_systems"]) != q.gateway_type.eq(
        "combined"
    )
    require(not invalid.any(), "gateway.type", "Misclassified gateway")
    for (reason, evidence), group in status[status.status != "complete"].groupby(
        ["reason", "evidence"]
    ):
        periods = sorted(group.period.unique())
        findings.append(
            _warn("status." + periods[0], f"{', '.join(periods)} {reason} ({evidence})")
        )
    return findings
