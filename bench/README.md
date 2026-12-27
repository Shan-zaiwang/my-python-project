# Reproducing the comparisons

## Quick numerical check

From the branch root run `python3 bench/summarize.py` with a standard Python installation. This reads [geometry.csv](../evidence/geometry.csv), [repeat.csv](../evidence/repeat.csv) and [exports.csv](../evidence/exports.csv). It verifies matched IDs, source digests, counts, method pairings, export face assignments and repeat UV digests, then reports medians, paired deltas, ratios and counts as JSON. The CSVs preserve the individual numerical results. There is no compiler or network requirement for this step.

## Rebuild a single real example

The measurement host used CPython 3.14.4 on x86-64 Linux, GCC 15.2, one available logical CPU and the versions in [requirements.txt](requirements.txt). Test the standalone solver first with the [quick start](../README.md#quick-start). For the reference run, use a separate environment matching the measured versions. The range downloader also needs the system Snappy shared library, e.g. the `libsnappy1v5` package on Debian / Ubuntu. A C++17 compiler and GNU Make are required to build the local kernel. Use a clean working directory for new measurements.

```sh
python3 -m venv .bench
. .bench/bin/activate
python3 -m pip install -r bench/requirements.txt
make
make test
python3 bench/fetch.py local/data --shards 1
python3 unwrap.py local/data/PHerc0125-x04754-y04632-z12305.npy local/example --obj
python3 bench/run.py local/data local/res primary --shards 1 --save-uv local/maps
```

The first shard fetch needs about 9 MiB of compressed data. The uncompressed directory contains nine verified example surfaces. `unwrap.py` and `bench/run.py` are separate ways to run the algorithm. Use the CLI for a real export, and the benchmark to isolate solver time and compare against libigl.

## Protocol

The local [evaluation plan](PLAN.md) was written before using the reserved shards for scoring. See also the [secondary export plan](EXPORT-PLAN.md) and [additional full-budget plan](EXTENDED-PLAN.md). These are local notes without an external preregistration. Solver, topology, scoring code and test manifest stayed fixed during the reported solver runs. The program fingerprints the sources and aborts if a prior results directory has a different fingerprint. Use a clean build, since this does not detect a stale compiled library.

1. The ATLAS-15k revision is pinned. For each shard, read an 8 KiB footer, 3 MiB starting at the start of the file, and 3 MiB starting at each of the Y and Z column chunks. Verify checksums before decoding. The X chunk starts inside the first span. Stop at the last complete data page in each prefix. Keep a row only if another row starts in the common decoded prefix of all three columns. Apply the published eligibility flag. Verify IDs, shapes and raw little-endian float32 XYZ hashes. [ranges.json](ranges.json) supplies offsets and digests. [atlas_pages.py](atlas_pages.py) only handles these particular verified pages.
2. Shards 0, 3, 6, 9, 12 and 15 form the development set of 62 patches. Shards 1, 2, 4, 5, 7, 8, 10, 11, 13, 14, 16 and 17 form the reserved set of 114. Every test shard contributed at least three patches. Every test patch was dense. Masks and holes are exercised separately by the offline tests. Scrolls can appear in both sets and patches can be neighbors. No whole-scroll generalization or confidence interval is inferred.
3. Keep the original XYZ positions. Use the same pitch-2 grid, NE–SW split, symmetric Dirichlet objective and unpinned boundary for both solvers. The reference calls `igl.slim_precompute` with no anchors and penalty zero. The main series calls `igl.slim_solve(data, 1)` in a loop, saving cumulative checkpoints at 5 and 10 iterations on the first eligible full patch per test shard. On the first three eligible patches per shard, take 80 × 80 center crops with floor start and add the 50-step checkpoint. Test all other full patches against their initial grid. The proposed method has budget 72 and relative tolerance 1e-7. The comparison uses no rescaling after optimization.
4. Run a fresh process per solver and case. Alternate solver order by case. Import dependencies and read the sample before timing. Start the solve clock on the common XYZ grid and mask. Include mesh packing, precomputation and solver execution. Exclude checkpoint copying, output serialization, scoring, rasterization and import time. The reference also records core time without initial packing. `cpu_s` is process CPU time. `wall_s` is elapsed time. `rss_peak` is the high-water RSS in MiB at the checkpoint, including the interpreter, dependencies, input and earlier checkpoint copies. It is not an allocation profile. Solver threads are limited to one.
5. Report each patch equally when aggregating. Within a patch, average the energy and maximum absolute singular-value deviation by source triangle area. P95 uses unweighted per-face deviations. Area within 5% means both singular values are in [0.95, 1.05]. Check face signs and boundary intersections. The [algorithm notes](../METHOD.md) describe the checks and formulae.
6. On each paired full map, export with pitch 2 using exact inverse interpolation and repeat with the optional 0.125 radius without the later conservative filter. Write and reload TIFXYZ and the sample provenance. Require unchanged source face IDs, mask, boundary and positive orientation in the original chart. Reconstruct every stored sample from the indicated source face. Measure the newly triangulated XYZ on its own grid. The regular output chart alone cannot diagnose a physical fold in 3D.

## Full measurement commands

The reference solves can take hours on one CPU. Allow ample spare RAM and disk space. The main full comparison peaked below 600 MiB per solver process here. The optional `--min-available-mib` on Linux pauses between cases with exit code 75. After restoring resources, rerun the identical command to resume previously completed cases. The runner retains worker errors as `.error` files. Resolve and disclose any failures before collecting a new table. Keep each result directory paired with its original UV directory.

```sh
python3 bench/fetch.py local/data
python3 bench/run.py local/data local/res centers --save-uv local/maps
python3 bench/run.py local/data local/res primary --save-uv local/maps
python3 bench/run.py local/data local/res other --save-uv local/maps
python3 bench/exports.py local/data local/maps local/res local/export
python3 bench/run.py local/data local/repeat centers
python3 bench/summarize.py local/tables --collect local >local/summary.json
python3 bench/figures.py local/data local/maps local/res local/geometry --all-primary
```

For just the proposed method, add `--method pyramid` to `primary` and omit the center and export comparisons. The summary script expects the complete comparison tables. To check the development split, run `python3 bench/fetch.py local/dev --development`.

The planned comparisons above were completed in stages. Shared-host contention and terminated command sessions required resuming some batches from the last stored results. No solver failures remain in the main, center, repeat or export records. Repeating the 36 center pairs gave byte-identical final UV arrays and matching energy values for all saved checkpoints. Performance varied with load.

| Center solver | CPU s, first | CPU s, repeat | Elapsed s, first | Elapsed s, repeat |
|---|---:|---:|---:|---:|
| Pyramid | 0.052 | 0.033 | 0.148 | 0.033 |
| SLIM 50 | 13.515 | 8.410 | 28.308 | 8.545 |

For the 12 primary patches the median of paired SLIM 10 CPU time divided by pyramid CPU time was 89.73. These numbers depend on the specific build, grid sizes and host. The [actual VC3D build](https://github.com/ScrollPrize/villa/blob/main/volume-cartographer/cmake/FetchLibigl.cmake) patches libigl and [uses PaStiX](https://github.com/ScrollPrize/villa/blob/main/volume-cartographer/libs/flatboi/CMakeLists.txt). The [published Python wheels](https://github.com/libigl/libigl-python-bindings/tree/2.6.3) are a separate baseline. A timed application comparison would require building both implementations in the same production toolchain.

In the exact exports, median area ratios were 0.9773 for pyramid and 0.9768 for SLIM 10. Median export excess on pyramid changed from 0.04226 to 0.02526 under the bounded correction. The corresponding SLIM 10 values were 0.03989 and 0.02425. Both benefited in mean excess. On pyramid, within-5% area decreased on 11 patches. Keep this tradeoff in mind. The later guarded replay was designed after observing this effect.

## Does the correction preserve acceptable faces?

After examining the first 12 export pairs we added a guarded sampler. The
[additional protocol](GUARD-PLAN.md) covers all 102 other full charts. Their
solver scores were already known, and some had appeared as center crops.
The three exports per chart use the same UV solution. The unguarded and guarded
settings both limit movement to one eighth of the pitch in UV and XYZ.
The exact sampler places every vertex at the inverse image of a grid point.

| Median over 102 patches | Excess | Mean stretch | P95 stretch | Area within 5% | Area ratio |
|---|---:|---:|---:|---:|---:|
| Exact | 0.104431 | 4.161% | 11.245% | 91.887% | 0.96785 |
| Bounded | 0.054360 | 3.915% | 11.513% | 91.549% | 0.97016 |
| Guarded | 0.081918 | 4.126% | 11.184% | 91.887% | 0.96809 |

Compared with exact sampling, the unguarded variant reduced excess on 95
patches and tied on seven. It also increased P95 stretch on 74, reduced the
area fraction within 5% on 94 and took 9,609 previously acceptable triangles
outside the 5% band across 91 patches. On 88 patches a total of 1,779
triangles had a nonpositive dot product with their corresponding exact-sample
normal. This is a local turn of at least 90 degrees. Every corresponding
source-chart triangle retained positive signed area. These checks address
different questions and neither test excludes all 3D intersections.

The guard retained 18,916 of 122,701 proposed moves. It lowered excess on
93 patches and left nine unchanged. Median paired reduction was 18.44%.
P95 stretch fell on 90 patches and tied on 12. No previously acceptable
triangle left the 5% band, no corresponding normal had a nonpositive dot
product, and no full rollback was needed. Absolute differences up to 1e-10
count as ties. Per-patch improvements and the change in medians are different
statistics.

The initial, unflattened grid is another important reference. Exact resampling
had higher excess on 50 of 102 patches and guarded sampling on 34. Mean stretch
and the fraction within 5% improved on all 102 for both, while some badly
stretched triangles still contributed heavily to excess. The area ratio
compares total triangle areas, with different boundaries and triangle counts.

Each row in [guarded.csv](../evidence/guarded.csv) comes from writing and
reopening a float32 TIFXYZ surface and checking its saved source triangles and
weights. The audit also compares masks, boundary weights, UV and XYZ movement
and chart orientation. The run resumed after a terminated session. All 102
triplets completed. To check the supplied table, run `python3 bench/guard_report.py`.
To generate it again, first follow the full comparison commands above and then run

```sh
python3 bench/guarded.py local/data local/maps local/res local/guarded
python3 bench/guard_report.py local/tables --collect local
```

## Additional full-budget validation

The short reference budget may hide a quality gap. The following secondary run uses the exact same 12 full patches with 50 libigl iterations in one call, and remeasures the proposed solver. It keeps the original measurements separate. Use `--extended` only when all extra cases have finished.

```sh
python3 bench/extended.py local/data local/extended local/xmaps
python3 bench/exports.py local/data local/xmaps local/extended local/xexport
python3 bench/summarize.py local/tables --collect local --extended >local/summary-with-50.json
```

## Optional CT figures

Read [data terms and credits](../DATA.md) before fetching the four public volumes for noncommercial research. With all 12 primary pairs measured, run the following from the branch root.

```sh
python3 bench/profiles.py local/data local/measurements
python3 bench/figures.py local/data local/maps local/res local/figures --ct local/measurements
```

For the first eligible patch of shards 1, 5, 10 and 14, subdivide each source triangle at its edge midpoints. Sample the selected public Zarr volume at these positions using trilinear interpolation. Reuse this scalar field for every chart and interpolate linearly within the subdivided faces. Display the same 1st–99th percentile window for the three surface views of a patch. Sample the horizontal XY slice separately with its own shared window. The Z coordinate is the rounded median of the subdivided patch. Intersect the original and the two exact export meshes with that plane. For each direction, measure from both endpoints and the midpoint of each segment to the closest opposing segment. This is a sampled distance statistic. Uniform sampling by arc length would give a different result.

The public volume is addressed in ZYX chunk order and the geometry in XYZ. `profiles.py` validates layout, reads the required ranges with at most two simultaneous requests and checks the selected voxel and projection digests against [readings.json](readings.json). Remove the local cache if the server changes data and investigate any mismatch. The geometry workflow does not use the volume downloader.

## Checking a transferred channel

After `profiles.py`, run the following from the branch root.

```sh
python3 bench/check_transfer.py local/data local/measurements
```

The check uses the original grid observations (`surface[::2, ::2]`). The
figures above also use samples at edge midpoints. For each of the four
patches, the script makes an exact export and a guarded export with a
correction of 0.125. It checks the support mask, transfers each XYZ component
separately and compares the float32 values with the written `tifxyz` files.
It also checks the CT scalar against an independent affine evaluation around
the first corner of each source triangle. Temporary exports are discarded.

All eight exports agreed on the support of each channel and its corresponding
geometry. Across 330,440 valid output samples we found zero coordinate
mismatches. The maximum absolute CT interpolation difference was
5.69 × 10⁻¹⁴ raw intensity units or less. Unique synthetic row-major IDs
checked the largest-weight rule and tie breaking at the same samples.
These IDs carry no information about the text on a scroll.
