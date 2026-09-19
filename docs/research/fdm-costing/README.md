# FDM costing research — benchmark scripts

Companion to [`../../FDM-COSTING-RESEARCH.md`](../../FDM-COSTING-RESEARCH.md)
(2026-09-17). Research code, not production code: no tests, no service, and
`estimator.py`'s settings block `P` is hard-wired to what headless CuraEngine
actually used in the benchmark (see that doc's Appendix B), not to the
Fracktal profile values.

| File | Purpose |
|---|---|
| `make_corpus.py` | generates the 14 synthetic test parts with trimesh (+ scales bunny/cycloidal/featuretype if present in `../models_src`) |
| `run_one.py` | slices one STL through `apps/slicer-service`'s real `cura_command.py` → CuraEngine, records time/material, per-`;TYPE:` path lengths, travel, retractions, wall time, peak RSS, and the settings the engine actually resolved. Run from `apps/slicer-service` with its `uv` venv and `CURA_ENGINE_BIN`/`LD_LIBRARY_PATH` set |
| `estimator.py` | the slicer-free layer-based estimator (cross-sections → wall band / skin / infill / support → extruded volume + trapezoid-planner time with Cura's min-layer-time rule) plus the two bulk baselines (`bulk_v0` volume-only, `bulk_v1` shell+infill). Needs trimesh, shapely ≥ 2, scipy, numpy |
| `robust_sections.py` | contour chaining + gap-stitching ladder (0.02 → 10 mm) + even-odd nesting; replaces trimesh `polygons_full`, which drops every open contour |
| `summarize.py` | per-part markdown table + MAPE / leave-one-out calibrated stats |
| `results.csv`, `summary.md` | the numbers reported in the research doc |

Reproduction steps are in the research doc's Appendix C.
