# Additional export check for the guarded mode

Decided 2026-12-27 after reviewing solver metrics, the 12 primary export pairs
and six development exports. The guarded sampler already exists in the first
public revision. This is an exploratory check of its fixed implementation.
The 50-step secondary measurements are still in progress.

Use the other 102 full proposed charts already generated for the mesh study.
Exclude the first eligible record of every test shard, including all previously
reported export pairs. Earlier center crops and solver-only results overlap.
These surfaces do not constitute a new independent test of the solver.

* For each chart run exact sampling, unguarded sampling at 1/8 pitch and
  guarded sampling with the same radius. Use pitch 2. Keep failures in the
  ledger. Leave both sampler and underlying UVs unchanged.
* Check identities and hashes. Write and read the XYZ TIFFs, reconstruct from
  face IDs and barycentrics, test mask and boundary immobility, source chart
  orientation and movement bounds. Check for a normal reversal relative to
  exact sampling and any previously acceptable face exceeding 5% stretch.
* Score median relative change in excess and direction counts vs exact.
  Count P95 and mean stretch regressions, losses in area within tolerance
  and rollbacks. Compare all methods with the original input grid for
  context. Treat absolute differences within 1e-10 as ties. Include the
  fraction of proposed moves retained and area ratio as diagnostics.
* This check concerns the float32 output surface. It does not test text,
  CT appearance, global 3D collisions, or deployed speed.
