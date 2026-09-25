# apps/estimator — Tier 1 geometry estimator

FC-5 / FC-6 / FC-7 in `docs/TEAM-TASKS.md`. Implements `POST /estimate` per
[`docs/contracts/estimate.md`](../../docs/contracts/estimate.md). The design is
[`docs/ESTIMATION-ENGINE.md`](../../docs/ESTIMATION-ENGINE.md), as amended by
[`docs/FDM-COSTING-RESEARCH.md`](../../docs/FDM-COSTING-RESEARCH.md) §7.2.

- **FDM:** a per-layer cross-section model. The code is ported from
  `docs/research/fdm-costing/estimator.py`.
- **SLA / DLP / SLS / MJF / DMLS:** the §4.2 volume path, which uses part
  volume, bounding-box volume, height and surface area.
- **Tier 2 (CuraEngine) over HTTP (E11).** `backend=slicer|auto` calls
  `apps/slicer-service`'s `POST /analyze` (`SLICER_SERVICE_URL`, default
  `http://localhost:8002`). Failures become the contract §4 `fallback`
  block (`auto`) or a §6 503/504 (`slicer`). Settings are verified before
  and after the slice (§5, `tier2_settings.py`); a pricing-relevant
  divergence is a 409. Every verified slice is logged as a Tier 1
  calibration sample.

## Run

```bash
uv sync
uv run uvicorn main:app --port 8003
uv run python -m unittest test_contract test_geometry test_calibration \
    test_fdm_model test_cache_and_volume test_estimator_corpus \
    test_tier2_settings test_slicer_backend

# Against a real slicer-service (opt-in; e.g. the apps/slicer-service image):
ESTIMATOR_LIVE_SLICER_URL=http://localhost:8002 uv run python -m unittest test_tier2_live
```

`test_tier2_settings.py` includes a drift guard: it runs slicer-service's own
`build_cura_command` in a subprocess and checks, key by key, that
`tier2_settings.resolve()` predicts exactly the `-s` values it emits.

`test_estimator_corpus.py` is the §7.3 regression gate. It rebuilds the
research corpus deterministically (`corpus.py`) and scores it against
`docs/research/fdm-costing/results.csv`, using the settings CuraEngine actually
ran with (`corpus_settings.py`). Those are **not** the FC-1 seed values.

## Endpoints

| Route | What it does |
|---|---|
| `POST /estimate` | The contract. Takes a JSON body with `fileRef`, or `multipart/form-data` with a `file` part and the request JSON in a `payload` field. |
| `GET /estimator/profiles` | Contract §7. Printer, quality and material keys that `tier2_settings.resolve()` accepts, i.e. that both tiers can run (plus `machineClassByPrinter`). |
| `POST /calibration/samples`, `GET /calibration/{machine}/{material}` | The FC-7 sample store and its fit. **Not part of the contract.** `/estimate` only takes its coefficients from the request. Verified Tier 2 slices are stored here automatically. |
| `GET /health` | Health check. |

## Modules

| File | Role |
|---|---|
| `sections.py` | Z-bucketed vectorised slicing, contour chaining and stitching, even-odd nesting, and the sliding-window skin fold |
| `fdm_model.py` | Wall band, skin, infill, kinematic time, Cura's min-layer-time rule and a layer memo |
| `support_model.py` | CuraEngine's overhang layer recursion (FC-6) |
| `kinematics.py` | Trapezoid planner and junction-jerk corners |
| `settings.py` | Turns the contract blocks into the model's settings, using Cura's `infill_line_distance` formula |
| `calibration.py` | `a*T+b` correction, confidence levels, least-squares fit and the SQLite sample store |
| `geometry.py` | The contract's `geometry` block, the hash and the mesh gate. Duplicated from `slicer-service` on purpose (the docstring explains why). |
| `volume_model.py` | The §4.2 volume path |
| `cache.py` | The §3.1 result cache. Its key also includes `calibration` (see the docstring). Fallback answers are not cached. |
| `slicer_backend.py` | The Tier 2 HTTP client and its failure classification into §4 `fallback` reasons |
| `tier2_settings.py` | Tier 2 request mapping, the `materialKey` shape that resolves (issue #248), and §5 verification |

## Tier 2 settings verification — what it can and cannot see

slicer-service's `/analyze` takes only printer, quality tier, layer height,
infill %, supports, material, density and nozzle. Walls, top/bottom layers,
speeds, acceleration, min layer time, infill pattern, support structure,
adhesion and initial layer height come from its machine-class seed and the
material XML, and it deletes the G-code before answering. So:

- **Before the slice**, `resolve()` reproduces what slicer-service will emit
  for each of those keys and compares it with what the caller asked for. A
  pricing-relevant difference is a 409 without slicing. The material XMLs are
  a real source of these: 18 of them set `speed_print`, which rescales every
  print speed.
- **After the slice**, the layer count, support volume (supports off) and
  infill volume (0 % requested) are checked against the applied settings;
  infill volume is also compared to a Tier 1 run at the applied settings, but
  that comparison is advisory (see `INFILL_RATIO_BAND`).

**Fallback settings (1.1.1).** An `auto` FDM fallback runs Tier 1 at the
settings the Tier 2 plan would have applied (`main._fallback_request`), not
on the raw request. `apps/backend` leaves walls/skin/speeds unset because it
has no admin-owned copy of the FC-1 record, and Tier 1 on that sparse request
models 0 walls and 0 skin: on a 30 mm cube that is -42 % time and -39 %
material compared with the seed values. If the plan cannot resolve (an unknown
printer or material), the fallback uses the raw request and adds a warning.

A per-setting echo straight from CuraEngine would need slicer-service to
return its resolved `-s` pairs / G-code header, which it does not today.
