# Assumptions index

Routing table for the cleanup knowledge base (OKF bundle). Verdicts are
recomputed by `validate --assumptions` and shown in `data/processed/DATA_QUALITY.md`;
they are not written back into these files.

| id | title | category | → file |
| --- | --- | --- | --- |
| AIRLINE-001 | Airline mergers are linked, not collapsed - each brand keeps its own series | airline-identity | [AIRLINE-001.md](AIRLINE-001.md) |
| CARGO-001 | Freight activity can be published with an empty passenger block | completeness | [CARGO-001.md](CARGO-001.md) |
| CARRIER-2017 | DGCA totaldom exceeds the airline sum by 4,322,853 | reconciliation | [CARRIER-2017.md](CARRIER-2017.md) |
| CITY-001 | DGCA scheduled totals and city-pair sums differ in these months | reconciliation | [CITY-001.md](CITY-001.md) |
| COK-001 | COCHIN and KOCHI are one airport (COK) - a declared concurrent same-airport merge | deduplication | [COK-001.md](COK-001.md) |
| DXN-001 | GAUTAM BUDDHA NAGAR is Noida International (DXN), a new airport, not a relabel | new-airport | [DXN-001.md](DXN-001.md) |
| F2F-001 | Country totals include Malé–Dhaka, Vancouver–Toronto and five Istanbul pairs with no Indian endpoint | reconciliation | [F2F-001.md](F2F-001.md) |
| GOA-001 | Goa is two airports - Dabolim (GOI) and Mopa (GOX) - and the DGCA "GOI" label is Mopa from 2023 | deduplication | [GOA-001.md](GOA-001.md) |
| GOA-INTL | International Goa becomes a combined gateway in 2023 Q3 | attribution | [GOA-INTL.md](GOA-INTL.md) |
| IDENTITY-001 | Preserve legacy keys separately from airport codes | identity | [IDENTITY-001.md](IDENTITY-001.md) |
| INTL-2018 | The Q3 2018 Table 4 grand total excludes the separately printed foreign-to-foreign section | reconciliation | [INTL-2018.md](INTL-2018.md) |
| IXD-001 | Allahabad and Prayagraj are one airport (IXD) - a clean disjoint rename | rename | [IXD-001.md](IXD-001.md) |
| KLH-001 | Kalaburagi is GBI, not KLH - KLH is Kolhapur (the source/table mixed the IATA codes) | deduplication | [KLH-001.md](KLH-001.md) |
| LUH-001 | The "LUDHIANA" label is two airports - Sahnewal (LUH) through 2025, Halwara (HWR) from 2026 | deduplication | [LUH-001.md](LUH-001.md) |
| NMB-001 | DAMAN is Daman Airport (NMB), newly scheduled civil traffic, not a Diu relabel | new-airport | [NMB-001.md](NMB-001.md) |
| PXN-001 | PURNEA and PURNIA AIRPORT are one airport (PXN) - a disjoint spelling change | rename | [PXN-001.md](PXN-001.md) |
| SEAS-001 | Exclude disrupted 2020 and 2021 from seasonal profiles | statistical | [SEAS-001.md](SEAS-001.md) |
| VTZ-001 | Preserve the unsplit Visakhapatnam transfer month and quarter | attribution | [VTZ-001.md](VTZ-001.md) |
| ZOOM-2017 | September 2017 row 384 reports 1,056 Zoom Air passengers without route endpoints | reconciliation | [ZOOM-2017.md](ZOOM-2017.md) |
