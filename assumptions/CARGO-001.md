---
type: cleanup-assumption
title: Freight activity can be published with an empty passenger block
category: completeness
covers: []
falsification: cargo-only
params:
  carriers: [QuikJet Cargo, Blue Dart Aviation]
resource: ../mappings.yaml
---

The January to April 2026 QuikJet nonscheduled international section lists
flights, distances and freight. January alone has 192.013 tonnes in row 61.
For cargo-only operators with reported positive freight, read a blank passenger
count as zero. Reject any evidence of passengers or passenger-km and review
the classification before publishing. Empty future-month rows remain absent.
