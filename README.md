# Papyrus grid flattening

Flatten an already traced papyrus sheet on a CPU. Keep the original mesh with new UV coordinates, or write a new TIFXYZ surface whose samples can be traced back to individual source triangles.

This independent implementation addresses the [Vesuvius Challenge flattening problem](https://scrollprize.org/2026_open_problems). It uses the regular sampling structure of a scroll segment to avoid building and factoring a global sparse system. A local solver handles isolated stiff triangles. An inverse sampler records the source face and three interpolation weights for every output point. The program measures the exported grid as well as the continuous UV map.

**Scope.** The input already locates the papyrus in 3D. The method does not find a sheet, detect ink, recover letters or verify a reading. All examples below use the same traced surface for the three methods.

**Development disclosure.** Shan-zaiwang authorized this independent release. OpenAI Codex designed, implemented, tested and documented the method and generated the numerical comparisons. No endorsement or integration by the Vesuvius Challenge team is implied.

[Quick start](#quick-start) · [Measured results](#measured-results) · [Four CT comparisons](#four-ct-comparisons) · [Method](METHOD.md) · [Reproduction](bench/README.md) · [Data and licenses](DATA.md)

## Quick start

Linux, a C++17 compiler, Make and Python 3.10 or newer. The solver and demo use only NumPy and tifffile. Build inside the directory containing this README.

```sh
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install -r requirements.txt
make
make test
make demo
```

The demo builds a synthetic curled sheet with a hole. On the measured build, its mean energy excess falls from 0.2722 to below 1e-10 on the original triangles. Inspect `demo-output/flat/report.json`, `demo-output/flat/surface.obj` and `demo-output/flat/tifxyz/`. The demo refuses to overwrite an existing directory. To repeat it, use `python3 demo.py another-folder`.

### Use a traced surface

```sh
python3 unwrap.py path/to/segment local/flat --obj
python3 unwrap.py path/to/segment local/map --map-only
python3 unwrap.py page.npy local/new-grid --input-pitch 2 --pitch 2 --correction 0.125 --guarded
```

Supply a TIFXYZ directory with scalar `x.tif`, `y.tif`, `z.tif` and `meta.json`, or a numeric `H × W × 3` NumPy array ordered XYZ. TIFXYZ `scale` is an XY pair of samples per voxel. The input pitch is its reciprocal. NPY defaults to 2 voxels per node. A negative X represents missing data. A source `mask.tif` can further exclude nodes. Only cells with four valid corners contribute. The default output pitch is the smaller of the input pitches.

Choose a new output folder outside the source. The program leaves the source untouched. The geometry command does not copy auxiliary channels automatically. Transfer a registered scalar layer separately, as below.

| Output | What it represents |
|---|---|
| `map.npz` | Original-grid UVs in voxel units, input validity, faces and optimizer history |
| `report.json` | Distortion, signed area ratios, topology checks, time and sampling statistics |
| `samples.npz` | Source face ID and barycentric weights for each output point, with ID −1 for missing points |
| `tifxyz/` | Regular float32 XYZ planes, new bounds and scale |
| `surface.obj` | With `--obj`, the original active mesh and square-normalized UVs |

**For registered textures**, keep the map or use the default exact inverse sampler. A new regular grid cuts off partial boundary cells and can add distortion. **For a fresh geometry export**, the optional guarded correction can move a sample within its original face by up to the selected fraction of one pitch in both UV and XYZ. It keeps the output indexing regular while changing the actual sample positions. See [sampling tradeoffs](METHOD.md#resampling) before using it.

### Move a label map or intensity plane

Use a single TIFF or NPY plane with one value at each **original** grid node. First try it with the demo's Z coordinates, a continuous field with a known answer.

```sh
python3 transfer.py demo-output/flat demo-output/page/z.tif local/height --mode linear
```

Compare `local/height/values.tif`, rounded to float32 on valid pixels, with `demo-output/flat/tifxyz/z.tif`. For integer class IDs, use `--mode labels` to select one contributing class at each sample. An optional observation mask can mark unlabeled source nodes.

```sh
python3 transfer.py local/flat classes.npy local/labels --mode labels --mask observed.tif
```

In both modes, `valid.tif` contains 255 for observed samples and 0 elsewhere. A valid class can be zero. Keep this mask with the new plane. The operation uses the actual exported positions, including guarded corrections. It requires a raster export. Check [the grid and missing-data assumptions](METHOD.md#transferring-a-scalar-layer) before using it with real annotations.

The [transfer check](bench/README.md#checking-a-transferred-channel) covers
330,440 valid output samples on four patches, with both exact and guarded
sampling. All three transferred coordinates matched the exported float32
geometry at every valid sample. Integer IDs test which source vertex supplied
a label. They do not measure the accuracy of human annotations.

## Measured results

On 114 reserved [ATLAS-15k](https://huggingface.co/datasets/Qualzz20/ATLAS-15k) patches from 10 scrolls, every patch improved over its initial regular chart. Across patches, median area-weighted symmetric Dirichlet excess fell from **0.08469 to 0.02047**. The median fraction of source area within 5% stretch in both directions increased from **59.6% to 89.9%**. The resulting charts had zero detected local flips or boundary failures. There were 5,630,272 input nodes across the patches. These are correlated convenience samples.

We also ran a paired comparison on the first eligible full patch from each of the 12 test shards. A separate set of 36 center crops tests a longer iteration budget. Columns below are medians over patches. Lower excess and lower P95 stretch are better.

| Mesh and method | Excess | P95 stretch | Area within 5% | CPU seconds | Process peak MiB |
|---|---:|---:|---:|---:|---:|
| Full 12 · regular input | 0.060897 | 16.39% | 63.16% | — | — |
| Full 12 · SLIM 5 | 0.012072 | 6.98% | 92.38% | 29.005 | 458.5 |
| Full 12 · SLIM 10 | 0.011488 | 6.86% | 92.51% | 58.500 | 458.5 |
| Full 12 · pyramid, up to 72 | 0.011326 | 6.83% | 92.49% | 0.632 | 47.6 |
| Center 36 · SLIM 50 | 0.001124 | 2.44% | 99.16% | 13.515 | 107.9 |
| Center 36 · pyramid, up to 72 | 0.001124 | 2.44% | 99.16% | 0.052 | 39.4 |

On 11 of 12 full patches, the proposed chart had lower excess than SLIM 10. On PHerc1203 it was **1.61% higher**. On three patches the P95 stretch was higher. The two methods have different iteration costs. Timings measure the solver paths on one shared Linux host, including preparation and excluding disk I/O, scoring and rendering. The libigl 2.6.3 Python wheel uses a different build from [VC3D flatboi](https://github.com/ScrollPrize/villa/tree/main/volume-cartographer/libs/flatboi), which has a patched libigl and PaStiX. An application speedup has not been measured. Both center runs and the effect of contention are in the [benchmark notes](bench/README.md).

**The export can be the limiting step.** Two of the 12 exact exports had higher excess than their input grids, even though both continuous charts improved. The unguarded bounded sampler reduced export excess on all 12 with higher P95 stretch on six patches, unchanged P95 on four and lower P95 on two. The guarded option was developed later to protect already acceptable faces and the upper tail. [Export measurements](evidence/exports.csv) label the exact and unguarded variants. The default stays exact.

**Guarded sampling on the 102 remaining full charts.** Against exact sampling, it lowered excess on 93 patches, tied on nine and retained all previously acceptable triangles within the 5% stretch band. The median paired reduction in excess was **18.44%**. Against the initial input grid, excess still rose on 34 patches. Unguarded corrections changed some local normals by at least 90° relative to exact sampling on 88 patches. See [all 306 export records](evidence/guarded.csv) and the [audit protocol](bench/README.md#does-the-correction-preserve-acceptable-faces).

The CLI prints the chart and resampled scores separately. Check `export_review` in `report.json` for regressions against the input grid. The comparison uses different triangulations and may lose boundary cells.

Recompute the statistics without a compiler or any scan downloads.

```sh
python3 bench/summarize.py
python3 bench/guard_report.py
```

## Four CT comparisons

Top rows project the same mid-surface measurements with a fixed intensity window per patch. Orange traces show the original or exported surface intersected with the same raw XY cut at the median Z of the subdivided patch. Lower rows compare stretch on the same source cells. Open a figure to zoom in. The four shards were selected before scan sampling.

### PHerc0125

![PHerc0125 source and flattening comparisons including the section at Z 12307](evidence/images/PHerc0125-ct.svg)

### PHerc0306B

![PHerc0306B source and flattening comparisons including the section at Z 7701](evidence/images/PHerc0306B-ct.svg)

### PHerc0814

![PHerc0814 source and flattening comparisons including the section at Z 14997](evidence/images/PHerc0814-ct.svg)

### PHerc1203

![PHerc1203, the case where SLIM 10 had lower excess, and section at Z 7493](evidence/images/PHerc1203-ct.svg)

In these cuts, the 95th percentile distance from the pyramid export trace to the original is 0.071–0.107 voxels. The reverse direction reaches a maximum of 2.233 voxels on PHerc0306B. Sampling loses some edges. These checks use segment endpoints and midpoints. A single plane cannot establish that a sheet never jumps layers. [Numeric section reports](evidence/images/) include both directions for both methods.

## Attribution

Original software is under the [MIT License](LICENSE). CT-derived figures and section measurements use [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/). Scan data are from Giorgio Angelotti et al., *Vesuvius Challenge – CT Scans of Herculaneum Papyri*, Vesuvius Challenge. [Full credits, changes and dataset terms](DATA.md) apply. No raw volume chunks or original surface arrays are distributed here.
