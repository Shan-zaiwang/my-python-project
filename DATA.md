# Data, credit and licensing

## Code

The original software, synthetic demo and documentation in this branch are offered under the [MIT License](LICENSE). Third-party data, publications and CT-derived material retain their own terms. The benchmark uses libigl through the [official Python bindings](https://github.com/libigl/libigl-python-bindings/tree/2.6.3). No third-party compiled code, pretrained models or raw scan data are included.

## Surface geometry

[Qualzz20 / ATLAS-15k](https://huggingface.co/datasets/Qualzz20/ATLAS-15k/tree/fabd0c5496d5584a5f4c5783ee60d471198e182f), revision `fabd0c5496d5584a5f4c5783ee60d471198e182f`. The [dataset card](https://huggingface.co/datasets/Qualzz20/ATLAS-15k/blob/fabd0c5496d5584a5f4c5783ee60d471198e182f/README.md) specifies MIT for the surface dataset and refers to the separate scan terms. The manifests preserve IDs, row positions, scan locations and coordinate checksums to identify the inputs. Use the original data provider for the geometry.

All selected patches have `3DINK_PRIZE_ALLOWED` set to true. No ink labels, learned models or hidden evaluation data were used. The work concerns progress on geometric flattening.

## Scan citation

Giorgio Angelotti, Stephen Parsons, Sean Johnson, Elian Rafael Dal Prà, Johannes Rudolph, Paul Tafforeau, Alessandro Mirone, Paul Henderson, Hendrik Schilling, Forrest McDonald, David Josey, Youssef Nader, C. Seth Parker, W. Brent Seales. *Vesuvius Challenge – CT Scans of Herculaneum Papyri*. Vesuvius Challenge, 2026.

[Vesuvius Challenge dataset and citation](https://scrollprize.org/data) · [Public data documentation](https://github.com/ScrollPrize/open-data) · [AWS Open Data registry](https://registry.opendata.aws/vesuvius-challenge-herculaneum-scrolls/). Accessed 27 December 2026 UTC. The four scans below were acquired in 2025 and are identified by their level-zero paths in [readings.json](bench/readings.json).

| Patch ID | Scan prefix | XY slice Z |
|---|---|---:|
| PHerc0125-x04754-y04632-z12305 | 20250821151825 | 12307 |
| PHerc0306B-x02198-y04543-z07698 | 20250521133212 | 7701 |
| PHerc0814-x02059-y03249-z14997 | 20250804134230 | 14997 |
| PHerc1203-x03553-y02619-z07494 | 20250820131727 | 7493 |

The CT-derived SVG research figures, section data and scan-specific readings under `evidence/images/` and `bench/readings.json` are made available under [Creative Commons Attribution–NonCommercial 4.0 International](https://creativecommons.org/licenses/by-nc/4.0/). Maintain the scan credit and license, identify changes and observe the noncommercial restriction. The MIT software license does not extend to these materials. None of the scan providers endorses this work.

For the illustrations the software sampled the original CT intensities by trilinear interpolation on a subdivided traced surface, projected that field into three charts, selected an XY plane, computed mesh intersections, applied a common percentile window within each comparison, and plotted geometric measurements and labels. These are scientific visualizations. No model generated or labeled text in the scans.

To run only the geometry benchmark, skip all CT download steps. The four illustrated comparisons are already supplied. The optional downloader reads limited byte ranges from the public Zarr volumes without credentials. Review the [data terms](https://scrollprize.org/data) before using those scans.
