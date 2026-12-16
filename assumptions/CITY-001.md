---
type: cleanup-assumption
title: DGCA scheduled totals and city-pair sums differ in these months
category: reconciliation
falsification: control-residual
covers: []
params:
  comparison: city_vs_totaldom
  periods:
    2016-07: -216
    2016-10: 2041
    2017-02: 1141
    2017-09: 1056
    2020-06: 3244
    2020-07: 1732
    2020-08: 1361
    2024-08: 252
    2025-01: 92743
    2025-02: 75855
resource: ../data/normalized/control_totals.csv
---

DGCA scheduled totals and city-pair sums differ in these months. Preserve both. October 2016 repeats a prior airline figure and September 2017 has an unallocated Zoom Air row. Other causes remain unresolved.

Recompute source minus comparator for each period from the normalized DGCA tables. Any different amount, disappearance or new period triggers review.
