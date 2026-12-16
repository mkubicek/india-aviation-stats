# India Aviation Stats

Explore passenger traffic in India using DGCA’s monthly domestic and quarterly
international statistics. Download the underlying tables, inspect individual
airports and review changes to earlier releases.

**Live dashboard:** <https://mkubicek.github.io/india-aviation-stats/>

> **Disclaimer:** This is a personal open-source project. Views and analysis
> are my own and do not represent Flughafen Zürich AG, Noida International
> Airport, or any affiliated entity.

## The data

The nine tables in [data/processed](data/processed/) are documented in the
[data dictionary](docs/data-dictionary.md). For national domestic demand,
select `scheduled_domestic` from `domestic_national_monthly.csv`.

| Table | Grain | Scope |
|---|---|---|
| `airport_monthly.csv` | airport × month | domestic - the canonical core |
| `airport_international_quarterly.csv` | airport × quarter | international |
| `carrier_monthly.csv` | airline × service × month | airline operating stats |
| `airport_yearly.csv` | airport × year × category | calendar-year totals, check entity coverage |
| `domestic_route_monthly.csv` | directed pair × month | domestic passenger segments |
| `domestic_national_monthly.csv` | service × month | DGCA Total Domestic |
| `airports.csv` | airport or system | identifiers, location and observation dates |
| `airport_coverage.csv` | entity × year × cadence | observed, missing and zero periods |
| `reporting_status.csv` | dataset × month | completeness, reason and evidence |

Use `airport_id` for joins and check `reporting_status.csv` before comparing
periods. A stable example download URL follows.

```
https://raw.githubusercontent.com/mkubicek/india-aviation-stats/main/data/processed/airport_monthly.csv
```

## How the cleanup is validated

DGCA's workbooks are genuinely messy (a `PASSENEGER` header typo, shifting S3
keys, 2-digit years, the same airport under several spellings). Every cleanup
decision is **checkable and re-run on every refresh**, because a naive heuristic
would silently corrupt the data:

- **Goa** has two domestic airport series. International traffic is assigned to
  Dabolim through 2023 Q2 and published as a combined Goa gateway thereafter.
- **The overlap gate** refuses to sum two concurrent source labels into one
  airport unless a human has declared it - a new DGCA label landing on an
  existing airport reds CI until classified, never silently merges.
- **A falsifiable ledger.** Every non-trivial decision is a static Markdown file
  in [`assumptions/`](assumptions/) (Open Knowledge Format) with evidence,
  citations, and a named falsification test. `validate --assumptions` re-tests
  each against current data → HOLDS/TRIGGERED/STALE/ORPHANED in
  [`DATA_QUALITY.md`](data/processed/DATA_QUALITY.md).

See [METHODOLOGY.md](METHODOLOGY.md) for the validation table. `mappings.yaml` is
the canonical entity table (every source label → airport); `assumptions/` records
the non-trivial cleanup decisions.

## Dashboard

[Overview](index.html) · [Airport explorer](explore.html) · [Noida](noida.html)

For local use run `python3 -m http.server 8000 --bind 127.0.0.1` at the repository
root and open [the local dashboard](http://127.0.0.1:8000/). Chart tables load on
demand. The explorer fetches the directory and the selected airport only.

## Charts

Generated from the published tables, no editorial overlays. National domestic
demand uses **scheduled domestic passengers carried** (`domestic_national_monthly.csv`,
counted once per journey); airport charts use **airport throughput**
(`airport_monthly.csv`, arrivals + departures), which is the correct airport-level
metric and is roughly twice the national passengers-carried figure. Each chart's
source table and metric semantics are recorded in
[`charts/manifest.json`](charts/manifest.json).

### India Domestic Demand Pulse

Scheduled domestic passengers carried, by month and trailing 12-month total.

![India Domestic Demand Pulse](charts/india_domestic_demand_pulse.png)

### Top Airport Traffic Trends

Trailing 12-month domestic airport passenger movements (arrivals + departures).

![Top Airport Traffic Trends](charts/top_airport_traffic_trends.png)

### Newcomer Airport Ramp-up

![Newcomer Airport Ramp-up](charts/newcomer_airport_rampup_24m.png)

### Market Share Movers

Share of domestic airport throughput, and of Indian international gateway throughput.

![Domestic Market Share Movers](charts/domestic_market_share_gainers.png)

![International Gateway Share Movers](charts/international_gateway_share_gainers.png)

### Airport Seasonality Fingerprint

![Airport Seasonality Fingerprint](charts/airport_seasonality_fingerprint.png)

### Bonus animation

The passenger race GIF can be regenerated with `uv run python scripts/chart.py --include-gifs`.

![Airport Passenger Race](charts/airport_passenger_race.gif)

## Pipeline

```
fetch → normalize → clean → validate → chart
 (1) fetch DGCA raw   (2) dedup + trace   (3) standardized set   (4) charts
```

```bash
uv sync
uv run python scripts/fetch.py     # download DGCA raw + fingerprint manifest
uv run python scripts/clean.py     # build the canonical tables
PYTHONPATH=scripts uv run python -m validate --assumptions --revisions
uv run python scripts/chart.py     # static dashboard charts + JSON summary
PYTHONPATH=scripts uv run python scripts/noida.py
uv run python scripts/explore.py
uv run pytest
```

GitHub Actions runs weekly on Mondays at 08:00 UTC. A failed refresh keeps
the previous publication and reports diagnostics in one `refresh-incident`
issue. A healthy run closes it. [Revisions](data/processed/REVISIONS.md)
summarize additions, deletions and restatements across all nine tables.
For an offline rebuild, skip the fetch step and use the committed normalized inputs.

DGCA publishes a month's workbooks in the last week of the following month, so
early in a calendar month the newest month here is two months back. That is the
source cadence, not a stale refresh. See
[METHODOLOGY.md](METHODOLOGY.md#dgca-monthly-and-quarterly-statistics).

## How to cite

> Kubicek, M. (2026). *India Aviation Stats: a cleaned DGCA passenger-traffic
> dataset.* GitHub. https://github.com/mkubicek/india-aviation-stats

## License

MIT - see [LICENSE](LICENSE). Data sourced from DGCA (public).
