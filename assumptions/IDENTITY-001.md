---
type: cleanup-assumption
title: Preserve legacy keys separately from airport codes
category: identity
covers: [MAQ, NMIA, DEP, DGH, BPM, VTZ]
falsification: reference-crosswalk
params:
  entries:
    MAQ: [kannur, CNN, VOKN]
    NMIA: [navi-mumbai, NMI, VANM]
    DEP: [deoghar, DGH, VEDO]
    DGH: [durgapur, RDP, VEDG]
    BPM: [bhogapuram, VTZ, VOVI]
    VTZ: [visakhapatnam, VTZ, VEVZ]
resource: ../mappings.yaml
---

Match each legacy key to its physical site by city and airport name. Retain
the legacy key for compatibility, even where it resembles a different site's
code. Use stable IDs for joins. Check the crosswalk against [OurAirports
data](https://ourairports.com/data/), the [Navi Mumbai operator](https://connect.adani.com/media/2026/feb26/nmial/)
and the [VTZ transfer order](https://egazette.gov.in/WriteReadData/2026/274893.pdf#page=2).
Review changes to these identifiers. Check code validity at both ends of
each period. A blank code means no verified single assignment for that period.
