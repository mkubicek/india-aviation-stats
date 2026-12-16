# Data dictionary

Every published file is a **single-grain table**: one airport (or airline) is
one entity, and one file has one time grain. Schema versions live in
`data/processed/metadata.json` (`tables.<name>.schema_version`); a breaking
change bumps the version and is recorded in the `schema_changelog`.

`passengers == departures + arrivals` on every airport row, and all passenger
counts are integers. `airport`, `origin` and `destination` remain legacy keys.
Join on `airport_id`, `origin_id` and `destination_id`. Their companion fields
`iata`, `origin_iata` and `destination_iata` are blank when the code cannot be
verified for the entire period. For example, legacy MAQ denotes Kannur (CNN)
and NMIA denotes Navi Mumbai (NMI). VTZ_BPM is an unsplit system observation
for August 2026 and international Q3 during the [VTZ transfer](../assumptions/VTZ-001.md).

## `domestic_national_monthly.csv` · v1.0

The key is `year`, `month` and `service_type`. `passengers` counts journeys once.
`source` identifies DGCA totaldom. Use the scheduled domestic rows for national
demand. Airline rows provide a separate breakdown. Adding the two counts twice.

## Reference and coverage tables · v1.0

- `airports.csv` contains one stable ID per legacy key, airport name, city,
  state, ICAO and IATA codes, validity dates, coordinates in degrees and the
  first and last observed domestic months. A system can lack a single location.
- `airport_coverage.csv` counts `periods_expected` on the published calendar,
  `periods_observed` and `periods_zero` by airport, calendar year and cadence
  (M or Q). `missing` lists internal gaps separated by semicolons. The first
  and last observed periods refer to the entity's entire history.
- `reporting_status.csv` identifies the `dataset` and `period` (YYYY-MM),
  `status`, `reason` and source `evidence`. Use complete observations for
  comparisons. Counts in incomplete periods remain available.

---

## `domestic_route_monthly.csv` - directed domestic routes (schema v2.0)

One row per `(year, month, origin, destination)`: directed monthly route
passengers between two Indian airports. Each normalized DGCA city-pair row
splits into `City1 -> City2 = PaxToCity2` and `City2 -> City1 = PaxFromCity2`
(explicit zero directions kept); both endpoints resolve through the
validity-window resolver, and self-pairs are dropped.

| column | type | meaning |
|---|---|---|
| `year` | int | calendar year |
| `month` | int | 1-12 |
| `origin` | str | legacy origin key |
| `destination` | str | legacy destination key |
| `passengers` | int | passengers flown origin -> destination that month (segment count) |

Route endpoints must never exceed airport endpoints. The airport table resolves
each endpoint independently. The January 2025 HYD self-pair contributes two
departures and two arrivals at the airport only. A connecting itinerary can
appear once on each flown segment.

## `airport_monthly.csv` - domestic monthly (canonical core)

Domestic endpoint movements. **Schema v3.0.**

| column | type | unit | key | notes |
|---|---|---|---|---|
| `year` | int | calendar year | ✓ | |
| `month` | int | 1–12 | ✓ | |
| `airport` | string | canonical key | ✓ | legacy identifier |
| `passengers` | int | persons | | `= departures + arrivals` |
| `departures` | int | persons | | embarked at this airport |
| `arrivals` | int | persons | | disembarked at this airport |

Key: exactly one row per `(airport, year, month)`. Source: DGCA domestic
city-pair workbooks.

`passengers` here means **airport passenger movements / endpoint throughput**  - 
it equals `departures + arrivals` at the airport. Because each domestic city-pair
passenger is attributed to *both* route endpoints, summing this column across all
airports gives domestic **airport throughput** (~2× journeys), **not** domestic
passengers carried. For national domestic passengers carried, use
`domestic_national_monthly.csv` with `service_type == scheduled_domestic`.

## `airport_international_quarterly.csv` - international quarterly

Quarterly gateway throughput. **v2.0.** `gateway_type` is `airport` or
`combined`. Goa is combined under `GOI_GOX` from 2023 Q3.

| column | type | unit | key | notes |
|---|---|---|---|---|
| `year` | int | calendar year | ✓ | |
| `quarter` | int | 1–4 | ✓ | |
| `airport` | string | canonical key | ✓ | Indian endpoints only |
| `passengers` | int | persons | | `= departures + arrivals` |
| `departures` | int | persons | | |
| `arrivals` | int | persons | | |

Key: one row per `(airport, year, quarter)`. Foreign counterpart cities are
dropped. Source: DGCA international city-pair workbooks.

`passengers` means **Indian international gateway endpoint traffic**. Foreign
counterpart cities are dropped, so the table represents Indian airport gateway
throughput - not foreign-airport totals and not airline-carried passengers.

## `airport_yearly.csv` (derived convenience view)

Whole-calendar-year totals, **derived** from `airport_monthly.csv` and
`airport_international_quarterly.csv` (domestic years need all 12 months;
international years all 4 quarters at national level). **v3.0.**
Check entity coverage separately. GOI and GOI_GOX each have two quarters in 2023.

| column | type | unit | key | notes |
|---|---|---|---|---|
| `year` | int | calendar year | ✓ | complete years only |
| `airport` | string | canonical key | ✓ | |
| `category` | string | `domestic`/`international` | ✓ | |
| `passengers` | int | persons | | |

## `carrier_monthly.csv` - carrier monthly (airline operating stats)

Airline-level monthly stats. Airlines **link, not collapse** - a merged brand
keeps its own series (`succeeded_by` in `mappings.yaml`). **v2.0.**

| column | type | unit | key | notes |
|---|---|---|---|---|
| `airline` | string | canonical name | ✓ | spelling canonicalized only |
| `service_type` | string | enum | ✓ | `scheduled_domestic`, `nonscheduled_domestic`, `scheduled_international`, `nonscheduled_international` |
| `year` | int | calendar year | ✓ | |
| `month` | int | 1–12 | ✓ | |
| `aircraft_km_thousands` | float | thousand aircraft-km | | |
| `passengers` | int | persons | | |
| `passenger_km_thousands` | float | thousand passenger-km (RPK) | | revenue passenger kilometres |
| `seat_km_thousands` | float | thousand seat-km (ASK) | | available seat kilometres |
| `freight_tonnes` | float | tonnes | | |
| `mail_tonnes` | float | tonnes | | |
| `total_tonne_km_thousands` | float | thousand tonne-km | | |
| `available_tonne_km_thousands` | float | thousand tonne-km | | |
| `passenger_load_factor` | float | percent (0–100) | | |
| `weight_load_factor` | float | percent (0–100) | | DGCA source has rare >100 outliers; surfaced as advisory |

Key: one row per `(airline, service_type, year, month)`. Aggregate "Total" rows
dropped. Source: DGCA domestic carrier workbooks. Every float column is published
rounded to **3 decimals** (`metrics.CARRIER_DECIMALS`), so a value never depends on
how a source workbook stored the cell; `passengers` is a whole number.

`passengers` means **passengers carried** by the airline in that month and service
type. Use scheduled national totals for demand. The carrier breakdown is
incomplete in 2017.

---

## Not in the data (by design)

- **`tier`** - not published. The metro/tier bands are a presentation aid (chart
  colours only), not an official classification; see METHODOLOGY. They appear in
  no published CSV.
- **`category` on airport_monthly** - constant (`domestic`) once the cadence is split.
