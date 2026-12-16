# Methodology

How DGCA's public workbooks become the canonical dataset: ingestion,
normalization, entity resolution, and validation.

## Disclaimer

> This is a personal open-source project. Views and analysis are my own and do
> not represent Flughafen Zürich AG, Noida International Airport, or any
> affiliated entity.

---

## Data Sources

### DGCA Monthly and Quarterly Statistics

- **Provider:** Directorate General of Civil Aviation, India
- **URL:** <https://www.dgca.gov.in/digigov-portal/>
- **Format:** Public Excel files discovered through the DGCA portal and S3
  source URLs, normalized locally by `scripts/normalize.py`. A committed
  fingerprint manifest (`data/sources_manifest.csv`) detects when a source file
  is re-published.
- **Coverage:** Domestic monthly city-pair and carrier data; international
  quarterly city-pair, country, carrier, and carrier-month tables
- **Current local coverage:** 2015 through latest available DGCA workbook
- **Access:** Public HTTP GET, no authentication
- **Publication lag:** DGCA publishes a month's workbooks in the last week of the
  following month. May 2026 data appeared on 25 Jun 2026, June 2026 data on
  29 Jul 2026. Early in a calendar month the newest available month is therefore
  two months back, which is the normal state and not a stalled refresh. Workbooks
  are also restated outside that window: the January to March 2026 city-pair
  files were all re-uploaded on 1-2 Jun 2026.
- **Known quirk:** DGCA portal links are sometimes not the exact S3 object key.
  The downloader retries common filename variants such as uppercase month names
  and an extra space after commas.
- **Known quirk:** The portal pre-lists all twelve months of the current year, so
  a live link is not evidence of published data. On 5 Aug 2026 the December 2026
  city-pair link was already listed while the July 2026 object returned 403.
  Availability has to be tested against the S3 object rather than the listing.
  The bucket denies `ListBucket`, so a 403 means "absent or under a name we did
  not try", which is why `_dgca_source_url_variants` exhausts the known filename
  variants before a month is treated as unpublished.
- **Portal structure:** Year sections carry no stable content ID. The 2026
  sections are 9644 (operators) and 9645 (city-pair) while earlier years sit in
  the 951x range. `discover_domestic_urls` recurses from parent content ID 4184
  instead of hardcoding sections, which is what absorbed that move.
- **Temporary source workaround:** If a DGCA international Table 4 Excel file is
  listed by the portal but not publicly retrievable, the matching public PDF is
  ingested for that quarter. Such rows are marked as `source_type=pdf` with a
  note in `data/sources_manifest.csv`.

---

## Statistical Population

- **Scope:** Scheduled passenger traffic reported in DGCA public aviation
  statistics.
- **Domestic airport rows:** Monthly city-pair passenger flows aggregated to
  airport arrivals, departures, and total passengers.
- **International airport rows:** Quarterly city-pair passenger flows filtered
  to known Indian airports, published with a **real `quarter` column** in
  `airport_international_quarterly.csv` (no midpoint-month hack - domestic and
  international never share a cadence).
- **Unit:** Passengers (whole-person integers). Charted passenger totals are not
  flight/movement counts.

---

## Passenger metric semantics

The repository contains both **airport-throughput** and **carrier-passenger**
metrics, and they are not interchangeable even though both columns are named
`passengers`.

Domestic airport rows are **endpoint-throughput** rows: each domestic passenger
appears once at the origin airport (a departure) and once at the destination
airport (an arrival). This is correct for airport-traffic charts and airport
market-share charts, but **national domestic demand must not be computed by
summing airport endpoints** - doing so double-counts every domestic journey
(nationally, airport throughput ≈ 2× journeys).

National domestic demand uses `domestic_national_monthly.csv` filtered to
`service_type == scheduled_domestic`, which counts **passengers carried** once per
journey. This is the source for the domestic demand pulse chart and the domestic
dashboard cards (latest month, trailing-12-month total, and their YoY).

International gateway charts use `airport_international_quarterly.csv`, where
foreign counterpart cities are dropped and only Indian airport gateway endpoints
are retained - so the metric is **Indian gateway throughput**, not airline-carried
international passengers.

The conservation relationship (national airport throughput ≈ 2× scheduled-domestic
passengers carried) is asserted as an advisory validation check
(`semantics.domestic_airport_throughput_vs_carrier`) and regression-tested in
`tests/test_metrics.py`, so airport endpoint throughput can never be silently
reused as national passengers carried. The metric each chart represents is
recorded per chart in `charts/manifest.json` (`primary_source_table`,
`metric_semantics`).

---

## Normalization

### Domestic City-Pair Data

Source rows contain `City1`, `City2`, `PaxToCity2`, and `PaxFromCity2`.

- For `City1`: departures = `PaxToCity2`, arrivals = `PaxFromCity2`
- For `City2`: arrivals = `PaxToCity2`, departures = `PaxFromCity2`
- Airport total = arrivals + departures across all routes
- **Blank one-direction cells are treated as zero, not dropped.** DGCA reports
  some routes in one direction only, leaving the reverse passenger cell blank;
  counting it as zero (rather than dropping the row) keeps one-direction airport
  totals correct. Locked by a test in `tests/test_clean.py`.

### Entity resolution (the cleanup model)

All source labels are mapped to canonical airports through a single **reviewed
entity table** in `mappings.yaml` - never fuzzy matching. A label may carry a
**validity window** (`valid_from`/`valid_to`) because a label's meaning can
change over time. The domestic `GOA` label is Dabolim (`GOI`) through 2018 and Mopa
(`GOX`) from 2023. The resolver refuses to build if a label maps to two airports
with overlapping windows. Alternate spellings (BOMBAY→BOM) live in a flat
`airport_aliases` map; every airport label that previously needed code-side
aliases is now in the table. Resolution is 100% table-driven - there is no
hardcoded fallback.

### International City-Pair Data

Resolve both ends of a quarter with source-specific overrides. A label that
changes identity inside a quarter needs review. Foreign endpoints are excluded.
International `GOA` maps to Dabolim through 2023 Q2 and `GOI_GOX` from 2023 Q3.
A combined gateway and either member cannot coexist in one quarter.

The [VTZ transfer](assumptions/VTZ-001.md) occurred within August 2026.
Use legacy VTZ through July, VTZ_BPM for the unsplit month and BPM from
September. The corresponding international transition is Q3. For market-share
comparisons the three records form a single Visakhapatnam series. Site-level
tables retain each observation separately.

### Carrier data and incomplete periods

The DGCA Total Domestic series stays separate from named airlines. The 2017
scheduled total exceeds the available airline sum by 4,322,853. Keep the
national totals and omit 2017 from airline-share comparisons. See
[CARRIER-2017](assumptions/CARRIER-2017.md). Spelling variants resolve to one
brand. Successors and predecessors keep separate histories. Distances and
transport work retain DGCA's thousands scale, checked at each header.

Retain flagged observations for inspection. Passenger non-filing notes take
priority by source. An active carrier absent after at least 0.5% of the prior
three months' scheduled passengers also raises a flag. Require an observed
baseline outside the April 2020 grounding. Freight-only omissions do not
invalidate passenger measures. The April 2020 scheduled national zero is
documented separately. Other absent or incomplete months break rolling windows.
Each card shows the last qualifying window and the calendar-matched comparison.
A missing comparison or zero denominator leaves growth unavailable.
Share movers use the latest two adjacent full years (24 consecutive months or
8 consecutive quarters). The explorer defaults to the latest 12 consecutive
complete domestic months. Both can end before the latest individual month.

A missing observation between an airport's first and last observations breaks
its moving total. Outside that span matrices use zero for comparison purposes.
Coverage reports both explicit zeros and missing periods. Annual totals can
represent part of an airport's year even when the national calendar is complete.

### Reproducing a release offline

After `uv sync --frozen`, run these commands from the repository root.

```sh
export PYTHONPATH=scripts
uv run python scripts/clean.py
uv run python -m validate --assumptions --revisions
uv run python scripts/chart.py
uv run python scripts/noida.py
uv run python scripts/explore.py
```

The nine CSV tables rebuild from `data/normalized/` and `mappings.yaml` without
a raw cache. Metadata records normalized file hashes, the source manifest hash,
mapping hash, release identifier and code revision. Processing and rendering
dates can change. For new data run `scripts/fetch.py` first. Identical aliases
collapse at workbook level, conflicting copies block publication, and Excel
takes precedence over a fallback PDF. A present source replaces its entire
snapshot. When a source is absent its prior rows and evidence survive with the
last SHA-256 in `stale_sources`. Review stale sources before using the release.

## Airport tiers are presentation-only

The metro/tier bands are a project-defined editorial opinion, **not data**. They
do not appear in any published CSV - they live only in chart-coloring config
(`mappings.yaml: airport_colors`). They are not official DGCA/AAI or
industry-standard classifications.

---

## Charts

The visible dashboard charts are generated only from the published tables in
`data/processed/`. The domestic demand pulse uses `domestic_national_monthly.csv`
(passengers carried); the airport-level domestic charts use `airport_monthly.csv`
(airport throughput); the international gateway chart uses
`airport_international_quarterly.csv`. The script writes `charts/manifest.json`
with input hashes, output hashes, chart parameters, and the per-chart source table
and metric semantics, plus `data/processed/dashboard_summary.json` for the
dashboard cards.

### India Domestic Demand Pulse

`india_domestic_demand_pulse.png` - national monthly **scheduled domestic
passengers carried** (from `domestic_national_monthly.csv`) plus a trailing 12-month carried
total. The KPI block reports the latest month, latest month YoY, latest trailing
12-month total, and trailing 12-month YoY. This is passengers carried (counted
once per journey), not summed airport endpoint throughput.

### Top Airport Traffic Trends

`top_airport_traffic_trends.png` - trailing 12-month domestic **airport passenger
movements** (arrivals + departures) for the union of the current and previous top
10 airports, capped at 12 lines with deterministic airport-code tie-breaks.

### Newcomer Airport Ramp-up

`newcomer_airport_rampup_24m.png` - monthly domestic **airport passenger
movements** during each airport's first 24 DGCA-observed months. Airports first
seen in the first 12 months of the dataset are excluded to avoid left-censoring.
An airport qualifies with at least 3 observed months and either 100,000 cumulative
ramp movements or a 20,000-movement peak month.

### Market Share Movers

`domestic_market_share_gainers.png` - change in each airport's share of domestic
**airport throughput** between the latest trailing 12 months and the previous
trailing 12 months, requiring at least 100,000 throughput in either window. The
chart shows the top 10 share gainers and top 10 decliners; the subtitle states the
selection (how many of the total airports), the metric scope (share of domestic
airport throughput), and the explicit comparison windows so the subset is never
read as the full field or as passengers carried.

`international_gateway_share_gainers.png` - change in each gateway's share of
Indian **gateway throughput** between the latest 4 quarters and the previous 4
quarters, requiring at least 50,000 throughput in either window. The chart shows
the top 8 gainers and top 8 decliners, with the same on-chart disclosure of
selection, scope, and windows. The latest 4 quarters end at the latest
**published** quarter, which can trail the current calendar quarter.

### Airport Seasonality Fingerprint

`airport_seasonality_fingerprint.png` - airport-month **throughput** seasonality
indexed to each airport's own average month (`100 = average month`). Require twelve observed months and positive annual throughput per airport-year.
Exclude 2020 and 2021 and test sensitivity under [SEAS-001](assumptions/SEAS-001.md).
Airports need at least 3 complete years and 100,000 latest
trailing 12-month domestic passengers. The heatmap uses a fixed 60/100/140 color
scale.

### Optional Animation

`airport_passenger_race.gif` - optional trailing 12-month domestic passenger
race, generated only with `uv run python scripts/chart.py --include-gifs`.

---

## Validation

Validation is a partial CI gate, not just advisory. `python -m validate`
emits `validation_report.json` (machine) and `warnings.log` (human).

| Check | Severity | Purpose |
|-------|----------|---------|
| Overlap-classification gate | BLOCKING | refuse to sum two concurrent source labels into one airport unless declared in `concurrent_labels` |
| Cadence integrity | BLOCKING | one row per key; the quarterly table's `quarter ∈ 1..4`; no cross-table cadence mixing |
| Definitional | BLOCKING | `passengers == departures + arrivals`; non-negative integers |
| Schema conformance | BLOCKING | columns/dtypes match the data dictionary; `schema_version` present |
| Conservation | TRIPWIRE | per month `sum(departures) == sum(arrivals)` - symmetric once every label resolves, so a failure means an unmapped city label dropped one endpoint, or a refactor broke the split |
| `routes.endpoint_containment` | BLOCKING | Route departures and arrivals never exceed the corresponding airport counts |
| Independent controls | BLOCKING | Compare workbook totals, journey sums, national totals, airlines, countries and gateways by period. Block duplicate controls and changes to documented signed residuals. Missing individual controls are reported as unavailable. |
| Identity, status and deletions | BLOCKING | Require stable IDs, one reporting flag per published month and explicit reasons for removed keys |
| Carrier value-domain | BLOCKING / ADVISORY | one row per key; load factors 0–100 and metrics ≥ 0 |
| Load-factor precision | BLOCKING | load factors published at 3 decimals; guards against an upstream dtype change restating every airline's value |
| Assumptions ledger | BLOCKING | re-test each `assumptions/<id>.md` falsification → HOLDS/TRIGGERED/STALE/ORPHANED |
| Reverse gate | BLOCKING | any anomaly with no covering assumption file is an undocumented quirk |
| High-volume unmapped name | ADVISORY | a real airport we failed to map is silent loss |
| Coverage continuity | ADVISORY | missing months/quarters |
| Passenger metric semantics | ADVISORY | national airport throughput ≈ 2× scheduled-domestic passengers carried - endpoint throughput must not be reused as national passengers carried |

The cleanup knowledge base lives in `assumptions/` (Open Knowledge Format) and is
re-tested by the `validate-assumptions` skill. Restated published values are
disclosed in `data/processed/REVISIONS.md` (diffed against the last data commit).
Each field change, schema change and removed row is recorded in
`data/processed/revisions.csv`. New rows are counted by table and period.
`PYTHONPATH=scripts uv run python -m validate.revisions --backfill` rebuilds
history from the first comparable schema at `cb5eef8` in a full Git checkout.
Compare release counts by distinct row key. Changes below 1e-9 are ignored.
A removal requires an exact key and reason in `scripts/validate/revisions_allowed.yaml`.

The ledger's tests are **internal** - the data re-checked against itself - so the
gate stays deterministic. Classifying a *new* label (is it a new airport, a
rename, or a distinct airport sharing a code?) needs world knowledge, so it is
handled off the blocking path by an advisory `validate --triage` mode: it turns
each label the gate can detect but not classify into a research question and a
citable OKF skeleton. Web research and human sign-off happen there; only a
confirmed, cited assumption ever reaches `mappings.yaml`.

---

## Known Limitations

1. DGCA source publication timing and workbook layouts may change.
2. International data is quarterly, not monthly (published as its own table).
3. Passenger charts show passenger flow, not aircraft movement count.
4. Airport/airline mapping is only as complete as the reviewed entity tables in
   `mappings.yaml`; an unmapped high-volume label is surfaced as advisory.

---

## Methodology Evolution

The methodology is expected to evolve as reviews find better correction rules. A correction becomes part of the methodology when it is reusable, source-grounded, and improves future reviews rather than only explaining one chart.

Methodology changes should preserve review integrity: evaluate a chart or projection against the current methodology first, then update the methodology explicitly for future rounds. Each material change should record what failure or new evidence caused the update.

---

## Methodology Changelog

| Date | Version | Change |
|------|---------|--------|
| 2026-06 | 0.1.0 | Canonical multi-table dataset: cadence split, table-driven entity resolution with validity windows, falsifiable assumptions ledger + overlap gate, carrier link-not-collapse, tiers moved to presentation-only, six-chart dashboard surface |
| 2026-06 | 0.1.0 | Review correction (release QC): Share Movers charts now disclose their top-N-of-total selection and name the explicit comparison windows on the chart. Evidence - a reviewer read the ~20-bar chart as the full airport field and could only infer the comparison period (latest published quarter ≠ current quarter) from the footer. |
| 2026-06 | 0.1.x | Corrected domestic national dashboard metric. The prior dashboard summed domestic airport endpoint throughput, producing May 2026 = 30,779,402, exactly 2× the scheduled-domestic carrier passenger count of 15,389,701. National domestic demand now uses `carrier_monthly.csv` (`service_type == scheduled_domestic`) passengers carried; airport-level charts remain on endpoint throughput and were relabelled accordingly. Added the passenger-metric-semantics advisory check, manifest `metric_semantics`/`primary_source_table`, and regression tests. |
| 2026-08 | 0.1.x | Widened the revision log to every published table. It previously covered only `airport_monthly` and `airport_international_quarterly`, leaving `carrier_monthly` untracked even though it is the source of the headline national domestic demand series, so a DGCA restatement of that series would have shipped undisclosed. Evidence - the 2026-08-05 refresh rewrote 330 lines of `carrier_monthly.csv` while `REVISIONS.md` reported no changes. `REVISIONS.md` now keys on period plus entity, where entity is the non-time part of each table's key. Also documented the DGCA publication lag and the pre-listed month links that make an unpublished month look available. |
