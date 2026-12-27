# Method and interfaces

## What the solver sees

Input is an ordered rectangular H × W array of XYZ positions in voxel units, with optional holes. Rows increase downwards. Each complete cell has corners A (northwest), B (northeast), C (southwest), D (southeast). Two triangles C,A,B and C,B,D use the B–C diagonal. This matches the connectivity in [SurfaceMeshing.cpp](https://github.com/ScrollPrize/villa/blob/main/volume-cartographer/core/src/SurfaceMeshing.cpp). A partial cell contributes nothing. Isolated valid samples have no objective and retain their initial UVs.

TIFXYZ input and output conventions follow the [community reader](https://github.com/ScrollPrize/villa/blob/main/vc_reader/src/cpp/tifxyz/tifxyz.cpp). A scalar mask may have an integer number of subpixels per sample along each axis. A sample is enabled only if all of these subpixels are nonzero. Input grids must contain finite numbers, including the negative-X marker for a missing point. The writer produces uncompressed float32 planes, scale, UUID and bounds. It marks a missing node with −1 in all three channels. No source-side channels are copied. Preserve the original segmentation and any annotations.

## Objective

Let $A_t$ be the 3D area of triangle $t$. Write its edges in a local orthonormal tangent basis, and let $J_t$ map these edges to the two corresponding planar edges. For positive determinant and singular values $s_1,s_2$, the solver minimizes the integral of

$$e_t = \|J_t\|_F^2+\|J_t^{-1}\|_F^2-4
      = \sum_{i=1}^2 (s_i-1/s_i)^2.$$

We report $\sum_t A_t e_t/\sum_t A_t$. A rigid or unrolled developable patch can have zero excess. No alignment, scaling or energy normalization is fit after optimization. Scale matters. If XYZ is not in isotropic voxels, convert to physically consistent coordinates first.

The C++ kernel builds the inverse metric directly from the 3D Gram matrix. For planar edge matrix $U$ and 3D Gram matrix $G$, $\|J\|_F^2=\mathrm{tr}(UG^{-1}U^T)$ and $\det(J)=\det(U)/\sqrt{\det G}$. In 2D the inverse norm squared is the forward norm squared divided by $\det(J)^2$. This gives energy, gradient and scalar directional curvature with one pass over complete cells. [measures.py](measures.py) recomputes energies independently by constructing a tangent basis and recovering the singular values.

## Iteration

1. Start from a positive UV chart. The CLI uses the input pitch in each direction. No boundary points are pinned.
2. Identify sparse, stiff triangles by shape and initial area ratio relative to the patch. Shape uses half the trace of the area-scaled inverse Gram matrix. The selection uses heuristic cutoffs fixed on development data. It touches at most one triangle per ten complete cells, with one allowed on small meshes. Connected selected triangles form groups.
3. Average the gradient within each group. Apply a BPX-style additive multilevel operator with bilinear prolongation and its transpose for restriction. Inactive residuals are zero. Mask the result again, remove translation on active nodes and average within groups. The groups receive common translational increments in the global step.
4. Use a restarted preconditioned nonlinear conjugate-gradient direction. For every face the signed area along this direction is quadratic in step length. Bound the trial length at 90% of the first positive zero, if present. A directional Newton estimate sets the initial step inside this interval. Backtrack for sufficient decrease.
5. Sweep selected vertex fans in both directions. Each local update uses a damped 2 × 2 Hessian, checks incident triangle orientation and requires decrease on the full fan.
6. Stop after a relative reduction at or below the tolerance, a small absolute energy floor, or the step limit. The history records excess, min/max signed area ratio, accepted global step and number of line-search trials. The default budget is 72 steps with a relative tolerance of 1e-7.

Each pass uses linear storage in the rectangular grid size. Restriction and prolongation span a geometric series of grid sizes. Group setup includes sorting and total run time depends on iteration and line search counts. No proof of global optimality, mesh-independent convergence or a particular speed ratio is claimed.

## Global overlap check

All faces are tested again for orientation and conditioning. [topology.py](topology.py) extracts boundary loops, rejects pinches, self-intersections and touching components, and checks that winding is 0 or 1 on both sides of each loop. On a manifold grid with positive face signs, internal oriented edges cancel. The winding number away from edges then counts covering triangles. The check can detect global overlap that a local flip count misses. Floating point predicates have limits, especially at very large offsets or near coincident boundaries. The code rejects ambiguous inputs in several such cases.

`fit` by itself is a numerical optimizer. Use `validate_uv` before consuming a new map. The CLI and the rasterizer run this validation. The procedure does not detect a tracing error in the original XYZ data. Separate disconnected components can drift in the shared preconditioner. Process them individually if they overlap.

## Resampling

The inverse sampler centers a regular target grid in the mapped bounding rectangle. A bounding-box scan locates each hit, then uses barycentric interpolation on the original triangle. Shared edges have a deterministic first hit. A target quad can otherwise span a small hole when its four corners all hit material. The sampler tests for source boundary segments crossing the open target cell and drops enough corner nodes to remove these bridges. Missing samples receive face ID −1 and zero weights.

| Option | Sampling behavior |
|---|---|
| No correction | Interpolate exactly at the regular target coordinates, subject to floating point rounding. Recommended for registration. |
| `--correction 0.125` | Try moving interior samples within the same source triangle to reduce severe re-triangulation distortion. |
| `--correction 0.125 --guarded` | Replay a subset of these proposals subject to additional constraints, trading some improvement in mean excess for control of the upper tail. |

The radius is a fraction of output pitch in [0, 0.2]. With pitch 2 and radius 0.125 the maximum shift is 0.25 voxels, measured separately in 3D and in source UV. The algorithm compares each rounded 3D candidate against the rounded exact sample. A three-color ordering prevents simultaneous edits to neighboring triangles. Boundary nodes and missing nodes stay fixed. Candidate checks include a sufficient decrease in the incident area-weighted energy, a local area floor and upper bounds on the sum and maximum of the incident per-face energies. These local conditions can still increase P95 stretch.

Guarded replay rejects a move if it pushes a previously acceptable face above 5%, increases local maximum stretch, or reverses the normal relative to the exact sampler. It limits counts beyond 5%, 10%, 20% and the two order statistics used for P95. The last two thresholds come from the current exact export. A signed area budget protects the weighted fraction that meets the 5% criterion. It checks the result again and reverts to exact samples on a failed global test. These checks target geometric metrics and do not optimize image readability. The mask and source face identifiers stay fixed across all three choices.

**Why report the output separately?** A low-distortion map on a fixed mesh does not imply low distortion on triangles joining the new samples. Boundary coverage, a changed diagonal relative to folds in the sheet, and float32 XYZ quantization can all affect the result. The area ratio in the report is the sum of 3D triangle areas divided by the corresponding original sum. It is only an approximate proxy for coverage. For a highly curved patch, inspect the report and compare smaller pitches or keep the original mesh.

## Recovering a sample

Run this from the repository root after the demo. `face_id` indexes the `faces` array. Vertex indices are row-major on the input grid. `uv` is in source voxel units. The OBJ uses a single square normalization for both axes and an upward texture V coordinate.

```python
import numpy as np
from surfaces import load_surface

source, _, _ = load_surface("demo-output/page")
stored, _, _ = load_surface("demo-output/flat/tifxyz")
with np.load("demo-output/flat/map.npz", allow_pickle=False) as mesh:
    faces = mesh["faces"]
with np.load("demo-output/flat/samples.npz", allow_pickle=False) as samples:
    ids, weights = samples["face_id"], samples["barycentric"]
ok = ids >= 0
triangles = source.reshape(-1, 3)[faces[ids[ok]]]
xyz = np.einsum("ij,ijk->ik", weights[ok], triangles)
np.testing.assert_array_equal(xyz.astype("f4"), stored[ok])
```

## Transferring a scalar layer

Use `transfer.py` on locally generated maps from one run. An input plane has the source row and column order. Its pixel `[r, c]` belongs to the same 3D vertex as `xyz[r, c]`. Dimensions must match. Equal sizes alone cannot establish that two files are registered. A scan slice, a differently pitched texture, an RGB image or an annotation in a viewer's screen coordinates needs an explicit registration step first. Supply one scalar channel at a time.

For an output node, read its triangle and final three stored weights. This works even when a correction shifted the sampling location inside that triangle.

* `linear` returns the weighted sum as float64. All vertices with **positive** weight must have a finite observation. A missing vertex with exactly zero weight does not invalidate an edge sample.
* `labels` preserves the input integer or boolean dtype. Take the label at the vertex with the largest weight. Exact ties use the smallest row-major vertex index, independent of triangle orientation. This is a voting rule in barycentric coordinates. It does not minimize 3D Euclidean distance. If the selected observation is missing, keep the output missing. Thin features can disappear.

The optional integer or boolean source mask treats zero as unknown. Missing geometry, trimmed bridges and missing observations leave a zero in both output planes. A genuine zero is distinguished by `valid.tif`. The geometric support of the source chart is unchanged. The output directory contains only the two scalar TIFFs and counts in `report.json`. This is a one-way sampling operation. Preserve the source and inspect the output before reusing it.

## Related work

- Bramble, Pasciak and Xu, [Parallel Multilevel Preconditioners](https://doi.org/10.2307/2008789), 1990, for the multilevel idea.
- Kovalsky, Galun and Lipman, [Accelerated Quadratic Proxy for Geometric Optimization](https://doi.org/10.1145/2897824.2925920), 2016, for preconditioning in geometric optimization.
- Rabinovich et al., [Scalable Locally Injective Mappings](https://igl.ethz.ch/projects/slim/), 2017, for the reference solver.

The contribution here is a specific implementation for ordered papyrus grids, the treatment of isolated stiff triangles, the sampler with provenance and its guarded replay. The objective and the underlying multilevel and line-search ideas have a long history.
