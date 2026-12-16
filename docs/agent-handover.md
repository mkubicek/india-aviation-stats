# India Aviation Stats — coding agent handover

**Review and implementation date** 16 December 2026. All 15 changes have been implemented in the working tree. The original audit and assumptions follow the implementation record so a future maintainer can compare the release with the baseline.

## Implementation record

Start with [the quality report](../data/processed/DATA_QUALITY.md), [revisions](../data/processed/REVISIONS.md) and [the schema dictionary](data-dictionary.md). Use the [offline rebuild](../METHODOLOGY.md#reproducing-a-release-offline) for a reproducible review. The refresh workflow, live issue lifecycle and deployment still need verification on GitHub. No issues were changed during local testing.

| Item | Implemented decision and evidence | Next review action |
| --- | --- | --- |
| 1 · B | The normalizer selects one whole workbook per filing. October has 665 city pairs and 26,589,950 airport movements. Repeated pairs remain intact. | Compare hashes on conflict. Keep partial rows unless the workbook totals justify removal. |
| 2 · B | Source notes and active-airline checks feed reporting_status. November 2026 remains available with SpiceJet’s non-filing disclosed. October is the last complete headline month. | Recheck both the city-pair and carrier notes on resubmission. A cleared note must also pass the material-carrier check. |
| 3 · A | DGCA Total Domestic gives 116,775,928 scheduled journeys in 2017. The airline sum is short by 4,322,853. Airline-share charts omit that breakdown. | Review CARRIER-2017 if the gap changes. Keep aggregate rows out of carrier shares. |
| 4 · B | International Dabolim regains 964,605 movements for 2019–22. Combined Goa begins in 2023 Q3. | Check GOA-INTL and member overlap before accepting separate airport rows. |
| 5 · B | Five carrier fields have thousands in their names. Unit headers are checked. IndiGo’s January 2016 scheduled domestic passenger-km field reads 2,818,080 thousand. | Migrate consumers using the rename map in metadata. Recheck each new header layout. |
| 6 · B | Period controls reconcile the recovered Virgin Atlantic row to 18,422,132 passengers in 2026 Q3 Table 2. Documented residuals have exact amounts. | Inspect unavailable controls for 2025 Q1 Table 1 and 2026 Q1 Table 4, plus the two extreme weight load factors. |
| 7 · A | The scheduled workflow uploads diagnostics, blocks publication on failed stages and manages one refresh incident. Local checks used dry runs. | Check the first live run and GitHub issue permissions. Review existing issue 9 separately. |
| 8 · B | The heatmap uses 60 of 82 eligible airports. Excluding 2020 and 2021 moves 261 of 720 cells by more than five points. The 2016 city-pair warning excludes that year. | Review SEAS-001 if the sensitivity share falls below 10%. |
| 9 · C | Stable IDs separate legacy keys from IATA. The [VTZ transfer](../assumptions/VTZ-001.md) preserves August’s 202,305 movements and 26 route rows as one unsplit transfer period. | Use physical IDs for joins. Keep the combined Q3 gateway until site-level evidence exists. Verify unassigned codes for Mundra, Pithoragarh and Uttarlai. |
| 10 · B | Coverage separates missing observations from zeros. Removing July gives a dated June 2026 trailing total of 168,113,923. Removing 2026 Q1 gives 77,979,936 through 2025 Q4. | Check coverage before interpreting partial airport-years. |
| 11 · B | All nine tables reproduce byte for byte without raw workbooks. All 39 carrier rows removed on 21 September are present again. The revision ledger survives reruns. | For 18 August, 51 of the 1,906 raw row differences were below 1e-9. The ledger therefore reports 1,855 restated rows. Review removals against exact keys. |
| 12 · A | Three cards display 13,294,975 domestic journeys in October, 165,131,036 over 12 months, and 75,553,434 international movements over four quarters through 2026 Q3. | Check signed changes, comparison dates and error states when updating the summary schema. |
| 13 · A | The explorer loads a directory and one selected airport file. Every directed route appears at both ends. GOX September 2025 to August 2026 exports exactly 4,767,084 movements. | Exercise search, keyboard selection, history and the CSV download in a live browser after deployment. |
| 14 · A | Six dashboard charts and 15 Noida exhibits have measured text, descriptive alt text and linked tables. | Inspect long titles and endpoint labels when a new airport enters. Check keyboard navigation at mobile width. |
| 15 · B | Mumbai switching and regional demand inferred from Hindon remain untestable. Capacity comparisons name both windows. | Only introduce a causal verdict with new evidence that identifies the counterfactual. |

## Original audit

The remainder records the pre-implementation evidence and recommended actions. Where the current release differs, use the implementation record above. The [project conventions](../AGENTS.md) and [methodology](../METHODOLOGY.md) govern subsequent refreshes.

## Baseline and scope

The [local commit](https://github.com/mkubicek/india-aviation-stats/tree/7cf043e19ddab0746e33b5a6d4fa4daeeef92855) and [GitHub main at review](https://github.com/mkubicek/india-aviation-stats/tree/bce8fc78f2be1de88154c1d8e62d13ffc0d8e171) contained the same five CSVs. The generation dates were September 28 and October 12 respectively. Check the current branch and latest workflow runs before assuming any incident remains open.

| Evidence | Result at review |
|---|---|
| Published release | 155,931 rows across five tables, no duplicate natural keys, domestic through August 2026, international through 2026 Q2 |
| Published dashboard | August carried 12,126,478, airport throughput 24,252,956, trailing 12 months carried 166,685,863, trailing four quarters international 76,027,579 |
| Checks | 124 tests passed, nine assumptions held, two advisories, 21 local PNG hashes matched |
| Source recovery | Five missing files recovered by hash. Four CSVs reproduced byte for byte. Thirteen newer carrier and total workbooks differed from the manifest. All 3,464 published carrier keys and passenger values matched. Two other fields differed by 0.001 tonne each. |
| Isolated rebuild only | September and October 2026 reconciled after deduplication. November excluded SpiceJet. International Q3 exposed a parser error. These months and Q3 were outside the reviewed release. |

The review changed no code, data or workflows. Use the numbers below as dated regression examples. DGCA can revise workbooks in place. Compare hashes before treating a difference as a regression. Optional local audit exports are in `~/Downloads/india-aviation-review-2026-12-16/` on the review machine. The implementation must work without that directory.

## Suggested sequence

| Batch | Items | Deliverable |
|---|---|---|
| Restore publication | 1, 2, 7 | One source per reporting unit, visible completeness, failure reporting |
| Repair history | 3, 4, 5, 6 | Reconciled passenger series, verified units and independent checks |
| Make results reproducible | 10, 8, 9, 11 | Calendar rules, corrected seasonality, stable identity and revision history |
| Improve presentation | 12, 14, 15 | Consistent headlines, accessible exhibits and defensible claims |
| Expand access | 13 | Static airport and route explorer |

Keep the batches independently reviewable. Capture the old result and a failing example before changing a rule. Apply the correction, then record reusable decisions in the narrowest appropriate place. Use `mappings.yaml` for classifications, `assumptions/<id>.md` for non-trivial cleanup with evidence and a falsification test, methodology for definitions and `scripts/validate/` for measurable checks. Preserve the last good publication on a failed run.

## Work items

### 1. Deduplicate source workbooks before aggregation

**Evidence.** The [December 15 job](https://github.com/mkubicek/india-aviation-stats/actions/runs/49466117453/job/152274871634) counted October twice. One and two spaces before the year led to the [same file](https://public-prd-dgca.s3.ap-south-1.amazonaws.com/InventoryList/dataReports/aviationDataStatistics/airTransport/domestic/monthly/DOM%20CITYPAIR%20DATA,%20OCTOBER%202026.xlsx), SHA-256 `2c7a331a5e317b2aff6d543691125daa9a62364cc80410fa4390fcf3d6612335`.

**Assumption to verify.** Identical content for the same logical source is redundant. Distinct rows within a workbook can represent legitimate partial figures.

**Recommended actions.** In `scripts/normalize.py` and `scripts/manifest.py`, identify sources by family, period and operator or table where applicable. Record requested and resolved names plus hash. Select one identical copy deterministically, including on a warm cache. Quarantine conflicting copies until version precedence is established. Preserve the Excel/PDF fallback rule.

**Acceptance.** Test one copy, two aliases, conflicting hashes and a cache rerun. October throughput falls from 53,179,900 to 26,589,950 against 13,294,975 carried. Keep the 62 rows across 31 repeated unordered pairs in September 2015 and December 2025. Both months reconcile when summed.

### 2. Track reporting completeness explicitly

**Evidence.** All tests passed with 13,905,198 November journeys. DGCA disclosed missing SpiceJet submissions in [city pairs, A626](https://public-prd-dgca.s3.ap-south-1.amazonaws.com/InventoryList/dataReports/aviationDataStatistics/airTransport/domestic/monthly/DOM%20CITYPAIR%20DATA,%20NOVEMBER%202026.xlsx) and [domestic totals, A39](https://public-prd-dgca.s3.ap-south-1.amazonaws.com/InventoryList/dataReports/aviationDataStatistics/airTransport/domestic/monthly/totaldom26.xlsx).

**Assumption to verify.** Sources can agree because they share an omission. An absent operator may also have ceased or merged. A generic provisional heading alone does not establish missing traffic.

**Recommended actions.** Preserve relevant footnotes and workbook coordinates in normalization. Compare expected operator coverage using service type, active dates and succession links. Record period, dataset, status, reason and evidence in metadata. Distinguish complete, provisional and incomplete, giving known omissions priority. Make the treatment of provisional periods explicit. Keep incomplete windows out of headline growth and show the last eligible period with its dates.

**Acceptance.** Test a missing established airline, a legitimate exit and a later corrected submission. The November example stays visibly partial even when all sums agree. A complete resubmission restores eligibility and logs a revision.

### 3. Reconcile the 2017 domestic carrier shortfall

**Evidence.** The [DGCA scheduled total](https://public-prd-dgca.s3.ap-south-1.amazonaws.com/InventoryList/dataReports/aviationDataStatistics/airTransport/domestic/monthly/totaldom17.xlsx) is 116,775,928. Published airlines sum to 112,453,075. AirAsia India has no 2017 rows. The listed `airasia17.xlsx` returned 403.

**Assumption to verify.** The absent file is a likely contributor. The 4,322,853 residual cannot be assigned to AirAsia from this evidence. [AirAsia's preliminary annual count](https://www.airasia.com/cdn/docs/common-docs/investor-relations/airasia-preliminary-operating-statistics-4q17-final.pdf#page=7) differs.

**Recommended actions.** Retain DGCA totals separately before `process_carrier_data()` removes aggregate rows. Recover a comparable official monthly filing and reconcile each month. If unavailable, flag the breakdown as incomplete. A national aggregate fallback requires a documented source change, a published input and updated metric metadata. Never insert a synthetic airline or sum an aggregate with its constituents.

**Acceptance.** Each month reconciles or has a quantified, visible exception. Test missing-file behavior and the effect on national growth, carrier shares and the Noida group comparison. Keep the exception open until supported by evidence.

### 4. Resolve international Goa separately from domestic Goa

**Evidence.** Unresolved international `GOA` removed 964,605 movements in 2019–22. The published series assigns 103,578 in 2023 Q1 and 93,437 in Q2 to GOX. [AERA](https://aera.gov.in/uploads/consultations/17501470932899.pdf#page=9) places Mopa's international opening in July 2023.

**Assumption to verify.** Dabolim served the earlier international traffic. Later bare `GOA` may represent both airports. Domestic label semantics cannot establish the international split.

**Recommended actions.** Review [GOA-001](../assumptions/GOA-001.md), including its inconsistent GOA/GOI wording. Add source-specific, date-bounded mappings in `mappings.yaml` and pass source context through `scripts/entities.py` and `process_international_quarterly()`. Verify earlier assignments. Where a split is unsupported, publish a clearly typed combined gateway with a versioned schema and no overlap with its components. Preserve domestic mappings.

**Acceptance.** Recover the verified 2019–22 rows once. GOX has no international traffic before 2023 Q3. Reconcile totals and shares by quarter, check the annual rollup, and verify domestic outputs are unchanged. Explain the separate 35,062 residual under item 6.

### 5. Correct distance and tonne-kilometre units

**Evidence.** [IndiGo's 2016 workbook](https://public-prd-dgca.s3.ap-south-1.amazonaws.com/InventoryList/dataReports/aviationDataStatistics/airTransport/domestic/monthly/indigo16.xlsx) reports thousands in the aircraft, passenger, seat and tonne-kilometre columns. The dictionary specifies base units.

**Assumption to verify.** Scale may vary by year, carrier or layout. Passenger counts, freight tonnes, mail tonnes and percentages have their own units.

**Recommended actions.** Inventory source headers, including merged cells. Convert verified scales exactly once before rounding in `normalize.py` or `clean.py`. Flag unknown units. Version the carrier schema, update the dictionary and record affected columns in revisions. Check absolute calculations in `scripts/noida.py`.

**Acceptance.** January 2016 IndiGo scheduled domestic yields 18,509,000 aircraft km, 2,818,080,000 passenger-km and 3,328,760,000 seat-km. Test an already base-unit input and an unknown header. Passenger counts and like-scaled load factors stay unchanged.

### 6. Add independent validation and strengthen assumption tests

**Evidence.** The doubled October input produced an advisory and a successful validator exit. Tests caught it. The 2026 Q3 [monthly airline table, row 92](https://public-prd-dgca.s3.ap-south-1.amazonaws.com/InventoryList/dataReports/aviationDataStatistics/airTransport/international/quaterly/26Q3_2.xlsx) lost 217,160 Virgin Atlantic passengers because its serial cell was blank. [Quarterly row 91](https://public-prd-dgca.s3.ap-south-1.amazonaws.com/InventoryList/dataReports/aviationDataStatistics/airTransport/international/quaterly/26Q3_1.xlsx) confirms the figure.

**Assumption to verify.** Comparable populations should reconcile. DGCA country totals occasionally include foreign-to-foreign pairs. A valid data row can lack a serial number.

**Recommended actions.** Validate row structure and numeric fields in `_parse_international_table()` while excluding totals and notes. Compare domestic scheduled operators with their control total, and international gateway, country and carrier series by quarter. Add carrier presence and schema checks in `scripts/validate/`. Block unexplained losses and duplicate inputs. Record scoped, evidenced exceptions. Replace the single-label pairwise test in [LUH-001](../assumptions/LUH-001.md) with resolver boundary tests. Supplement Goa's lifetime size check with actual source-period assignments.

**Acceptance.** Q3 airline months reconcile to 18,422,132 after restoring the row. Exclude foreign-to-foreign movements from Indian throughput even when counted in source subtotals. Residuals of 1,921 in 2019 Q2, 25,947 in 2019 Q3 and 7,194 in 2022 Q1 explain 35,062. Test deleted carriers, swapped mappings and missing comparison sources. Surface unavailable checks explicitly. Retain both historical weight-load-factor outliers as visible advisories pending evidence.

### 7. Alert on failed or skipped publication

**Evidence.** Nine scheduled runs failed after October 12. In [update.yml](../.github/workflows/update.yml), a test failure skips validation and its issue step. The [October 19 failure](https://github.com/mkubicek/india-aviation-stats/actions/runs/39278066177) concerned September, a separate incident.

**Assumption to verify.** Omitting Air India Express's 1,465,102 September passengers reproduces the observed ratio of 2.282927. The failed cache was unavailable, so this cause remains unconfirmed. Newer September files reconcile at 11,821,833.

**Recommended actions.** Collect step outcomes even after failure. Handle fetch, timeout, clean, test, validation, chart and push failures. Preserve diagnostics as artifacts and update one labelled incident with the stage, period and run URL. Distinguish a healthy no-change run from a failed refresh. Keep recovery status independent of the blocked dashboard build.

**Acceptance.** Simulate early test failure, validation failure, timeout, repeat failure and successful recovery without posting live test issues. Failures retain the last good release. Recovery closes the incident only when the missed publication is resolved.

### 8. Calculate seasonality from complete airport-years

**Evidence.** Of 60 displayed airports, 53 had at least one partial airport-year. AYJ had only 424 passengers in December 2023. Dividing that one month's total by twelve produced an index of 1,200 for that December.

**Assumption to verify.** Each contributing airport-year needs twelve valid monthly observations and a positive annual sum. A complete national calendar does not guarantee airport-level coverage.

**Recommended actions.** In `seasonality_fingerprint_matrix()` and the Noida seasonality calculation, apply item 10 before selecting airports. Compute each monthly index as 1,200 times monthly passengers divided by the airport-year sum. Average by calendar month across eligible years. Require three complete years, then apply the existing traffic and selection rules. Compare results with and without pandemic years before proposing any further exclusion.

**Acceptance.** The following December indices use the original selection for diagnostic comparison. Recompute eligibility for publication.

| Airport | Reviewed index | Full airport-years only | Full years | Eligible by years |
|---|---:|---:|---:|---|
| AYJ | 471.69 | 107.54 | 2 | No |
| HSR | 236.36 | 120.19 | 1 | No |
| MAQ | 263.57 | 116.90 | 6 | Yes |
| ISK | 266.46 | 138.66 | 7 | Yes |

Each eligible airport's twelve indices should average 100 within numerical tolerance. Recompute the title and disclose the selection.

### 9. Publish stable airport identifiers and a reference table

**Evidence.** [The airport operator](https://connect.adani.com/media/2026/feb26/nmial/) identifies Navi Mumbai as NMI. The release uses NMIA in eight airport-months and 592 directed route rows. The dataset also contains `name:uttarlai`.

**Assumption to verify.** Airport identity persists through code changes. Some entities lack verified codes. A metropolitan airport system and a physical airport have different meanings.

**Recommended actions.** Generate an airport reference table from reviewed mappings. Include a stable ID, verified IATA/ICAO codes, names, state, location, dates and system membership where supported. Keep dated aliases separately if needed. Plan a versioned crosswalk before migrating NMIA. Update both route endpoints, charts, palette bindings, Noida group lists and metadata together. Declaring the first `variants` list replaces implicit labels, so retain the intended city and name explicitly.

**Acceptance.** Every fact key resolves to one reference entity at its observation date. Legacy lookups still work. Migrating the identifier preserves 2,942,737 movements in the reviewed monthly series, with no duplicate rows or split series.

### 10. Separate absence, zero and calendar completeness

**Evidence.** The annual view includes 248 domestic and 31 international airport-years with fewer than twelve months or four quarters. Some reflect new openings. Simulated gaps exposed stale rolling values in `generate_dashboard_summary()`.

**Assumption to verify.** Missing records can indicate closure, pre-opening, zero traffic or missing reporting. April 2020 is a documented national scheduled domestic zero. That fact alone does not classify every airport-month.

**Recommended actions.** Define coverage by entity, metric and period in `METHODOLOGY.md`. Expose observed period counts and partial-year status in a versioned annual view or companion table. Audit `build_yearly()`, matrix zero-filling in `scripts/metrics.py`, rolling calculations in `chart.py` and Noida comparisons. Reindex to calendar periods. Require complete current and comparison windows, and bind every value to its actual end date.

**Acceptance.** Remove July 2026 in a fixture. The June-ending total of 168,113,923 cannot appear as August's trailing value. Remove 2026 Q1 and the four-quarter total ending Q2 must be unavailable. An explicitly dated earlier complete window is acceptable. Test partial openings, documented zeros and zero comparison bases.

### 11. Preserve reproducible releases and revision history

**Evidence.** The manifest records hashes, while old workbooks may be replaced upstream. `REVISIONS.md` describes only the latest diff and can return to “No changes” on the next run.

**Assumption to verify.** A cache can be lost. Confirm what normalized material can be retained or redistributed before choosing storage.

**Recommended actions.** Extend `scripts/manifest.py` and `scripts/validate/revisions.py` with immutable release IDs, source URLs and hashes, normalized snapshot references, code and mapping versions, and a cumulative machine-readable change log. Separate newly covered periods, corrections, deletions and schema migrations. Check all published keys against the last successful release. Keep raw downloads gitignored.

**Acceptance.** Rebuild from a pinned snapshot without a warm cache. Verify output hashes or document any remaining nondeterminism. An unexplained historical deletion blocks publication. Repeating a run creates no duplicate revision entries and preserves prior history.

### 12. Simplify national dashboard metrics

**Evidence.** The rolling domestic comparison was 166,685,863 versus 166,751,484, or approximately −0.03935%. The web card and PNG displayed opposite signed zeros.

**Assumption to verify.** Readers need an unambiguous period, metric and comparison. Freshness, source coverage and rendering time may differ.

**Recommended actions.** Align `index.html`, `dashboard_summary.json` generation and chart formatters. Pair latest monthly domestic demand, trailing domestic demand and four-quarter international throughput with their respective growth rates. Show both endpoints of comparison windows, completeness and last successful refresh. Retain sufficient precision before formatting. Use adaptive decimals for small changes and a visible unavailable state when loading fails.

**Acceptance.** The reviewed annual change displays consistently as −0.04% across surfaces. Test positive and negative near-zero values, exact zero, missing JSON and incomplete windows. Keep domestic airport throughput separate from national passengers carried.

### 13. Add a static airport and route explorer

**Evidence.** The reviewed release contains 136,232 directed route-months. The dashboard offers no route search or filtered export.

**Assumption to verify.** The first useful workflow is finding an airport, understanding its traffic and identifying its largest served destinations. Static hosting remains suitable. This is a proposed feature, with no user research claimed.

**Recommended actions.** Build after items 9 and 10. Start with code, alias and city search, separate domestic monthly and international quarterly views, ranked domestic destinations, period filters, shareable URLs and filtered CSV downloads. Add airport comparisons next. Load route data on demand. Preserve explicit zeros and direction. Describe route traffic as flown segments.

**Acceptance.** A shared URL restores the selection. Exports match source rows and displayed totals. Keyboard and mobile use work. The landing page loads no route archive. Unsupported international route detail stays unavailable.

### 14. Make exhibits readable and accessible

**Evidence.** The Hindon and ramp benchmark titles reach the right image boundary. The newcomer exhibit plots 24 series and the heatmap has 60 rows. Several image descriptions repeat the chart name.

**Assumption to verify.** A chart and its accessible alternative should communicate the same computed finding, dates, selection and caveat.

**Recommended actions.** Measure title and label bounds after layout in both chart generators. Wrap or shorten computed titles. Add meaningful generated alt text, accessible tables and chart-specific downloads. Evaluate small multiples for newcomer ramps and a scrollable, labelled heatmap table on mobile. Follow the repository palette, contrast, attribution and selection rules.

**Acceptance.** Run bounding-box checks with long titles and extreme values. Inspect all generated exhibits at desktop and phone widths. Confirm readable labels, keyboard access, matching data tables, CVD validation and no unsupported ticks beyond the last observation.

### 15. Separate measured comparisons from causal claims

**Evidence.** The Noida claims register called cannibalization partly supported because BOM's year-over-year shortfall equalled 51% of NMIA volume. The exhibit itself acknowledges that the counterfactual is unobservable.

**Assumption to verify.** Aggregate traffic can measure changes at the incumbent and across the system. It cannot identify individual switching or growth without the new airport.

**Recommended actions.** Update `register_entries()`, `chart_relief_valve()` and [the thesis register](noida-theses.md). Report measured changes and both window endpoints. Keep causal claims untestable unless suitable evidence exists. Explain limitations and what future data would help in page text. Reconcile the README, methodology and dictionary with five baseline tables, weekly refreshes and independent airport attribution. Generate inventory counts from metadata when adding tables.

**Acceptance.** Test positive, negative, zero and missing comparisons. No percentage threshold implies causation. The January 2025 HYD self-pair explains two departures and two arrivals retained at the airport and excluded from routes. Documentation and validation both describe containment, allowing that difference.

## Implementation and verification

Use a separate working copy for ingestion experiments. Fetching updates the manifest and normalized aggregates. Cleaning, validation and rendering regenerate tracked files. The existing raw cache on the review machine was older than the publication. Preserve the baseline before rebuilding.

1. Record `git status --short --branch`, `git rev-parse HEAD`, published coverage and source hashes. Check for new commits or restatements that supersede a finding.
2. Run the relevant test modules first. Use small deterministic fixtures for malformed headers, alias collisions, missing periods, conflicting source versions and partial submissions. Raw-dependent tests may skip without source files.
3. Run the full sequence below in the isolated copy for a release candidate. The fetch step already runs normalization. For a pinned replay, stage the verified inputs and replace the fetch command with `PYTHONPATH=scripts uv run python -c 'import normalize; normalize.aggregate_all()'`.

```sh
set -e
uv sync --frozen
uv run python scripts/fetch.py
uv run python scripts/clean.py
uv run pytest -q
PYTHONPATH=scripts uv run python -m validate --assumptions --revisions
uv run python scripts/chart.py
PYTHONPATH=scripts uv run python scripts/noida.py
uv run python scripts/explore.py
git diff --stat
git status --short
```

4. Inspect `data/processed/validation_report.json`, `DATA_QUALITY.md`, `REVISIONS.md`, the dashboard summary and both chart manifests. Review source coverage, deleted keys, unit changes and changed totals separately. Re-run with unchanged inputs to check idempotence. Keep optional GIF generation out of normal refreshes.
5. For each completed item, report the evidence, decision, changed files, tests, before-and-after values and unresolved exceptions. Call out schema migrations and any affected published history. A successful local rebuild is separate from a successful deployment.
