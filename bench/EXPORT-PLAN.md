# Secondary exports, reproducibility and scan illustrations
Written 2026-12-27 after inspecting development outputs and solver-only metrics,
before evaluating exports on the reserved set. This is an additional analysis.

* For all 12 original full paired cases, reuse the final 72-step-budget and
  libigl 10-step maps. For each, measure an uncorrected export at pitch 2, then
  the optional same-face sampling correction with radius 0.125 times pitch.
  Write the x/y/z TIFFs and read back. Test mask and face-id invariance within
  each pair, boundary immobility, reconstruction using saved barycentric weights,
  and the UV and XYZ shift bounds. Include failures, including degenerate output.
* Report the same regular-grid distortion metrics computed directly on the stored
  float32 XYZ values, the ratio of exported triangle area to input triangle area,
  and number of samples. Area ratio is not a precise surface coverage metric.
  Check signed orientation in the input parameter domain using the coordinates
  recovered from stored sample provenance. Do not read physical foldovers from
  the sign of a regular UV grid. Include the change in P95 and any regressions
  relative to the input as well as to the exact inverse sampler.
* The original center series spanned periods of shared host contention. Repeat
  the full set of 36 center pairs in one pass and compare digests, quality and
  timing distributions. Report both runs. Do not infer end-to-end VC3D latency.
* For visual context use the first eligible record of each of shards 1, 5, 10
  and 14. Show the same CT scalar field on the same piecewise-linear mesh for
  the initial grid, SLIM 10 and the proposed map, plus a mid-Z XY section. Display
  limits are shared within each comparison. No reading, ink or text claims.
  The geometry workflow and tests must work without downloading any scans.
