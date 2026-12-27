# Additional full-size check, 2026-12-27

The 12 paired full cases at 5 / 10 steps were completed. A PyPI wheel
is a reference solver, not the exact solver in volume-cartographer. To
look for a quality gap hidden by this shorter budget, run a further
paired pass on exactly those same 12 full cases. Compute the libigl
result for 50 iterations in one call. Retain and report the previous
5 and 10 step runs independently. Repeat the candidate with its frozen
defaults. Alternate order by record as before. Report differences of
energy, strain, p95, fraction within 5 percent, flips and topology
regardless of which method is favored. Do not infer implementation
speed versus the modified libigl and PaStiX in the VC3D application.

If all outputs are available, repeat the export analysis on the 50-step
map at both radii and the four fixed CT illustrations. The 10-step and
50-step comparisons serve different purposes and stay separate. This
is a secondary analysis decided after inspecting the other solver runs.
