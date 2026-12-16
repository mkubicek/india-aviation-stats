---
type: cleanup-assumption
title: Exclude disrupted 2020 and 2021 from seasonal profiles
category: statistical
covers: []
falsification: seasonality-sensitivity
params: {points: 5, minimum_fraction: 0.10}
resource: ../scripts/chart.py
---

Lockdowns and reopening distort recurring month-of-year patterns. Compare the
same airports with and without these two years, requiring twelve observations
per airport-year in each run. Restore all complete years if fewer than 10% of
the displayed cells move by more than five index points.
