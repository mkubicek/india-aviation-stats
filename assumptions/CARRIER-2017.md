---
type: cleanup-assumption
title: DGCA totaldom exceeds the airline sum by 4,322,853
category: reconciliation
falsification: control-residual
covers: []
params:
  comparison: carrier
  periods:
    2017-01: 286465
    2017-02: 238032
    2017-03: 282824
    2017-04: 298224
    2017-05: 332151
    2017-06: 350738
    2017-07: 342543
    2017-08: 415853
    2017-09: 394372
    2017-10: 451680
    2017-11: 436901
    2017-12: 493070
resource: ../data/normalized/control_totals.csv
---

DGCA totaldom exceeds the airline sum by 4,322,853. AirAsia India is absent throughout 2017. Reopen on recovery or revision. Never assign the residual to a carrier by inference.

Recompute source minus comparator for each period from the normalized DGCA tables. Any different amount, disappearance or new period triggers review.
