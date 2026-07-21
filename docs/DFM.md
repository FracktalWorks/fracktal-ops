# DFM Engine — Reference

## 1. Overview

The DFM (Design for Manufacturing) engine analyzes uploaded 3D models (STL
files) **before production** to catch manufacturability problems specific to
FDM 3D printing — before a customer pays for a part that can't actually be
printed as designed.

It runs as `apps/dfm`, a standalone FastAPI service (no shared code with the
rest of the platform). It serves three consumers from one engine and one
codebase:

1. The **customer quote flow** (via a thin proxy on `apps/backend`)
2. A **public, no-login "check your part" tool** at `/dfm-check`
3. A **"Full DFM Report" button** inside the quote flow, for customers who
   want the fuller breakdown (cavity/build-volume included) on a part they're
   already quoting

### What it does NOT do
- Does not slice the model — that's `apps/slicer-service` (CuraEngine)
- Does not calculate pricing — that's `apps/backend`'s pricing engine
- Does not modify the STL — it reports issues and recommends fixes only

---

## 2. The 6 checks

| Check | Code | What it catches |
|---|---|---|
| Mesh Integrity | M1/M2/M4/M8 | Watertight holes, inconsistent normals, degenerate faces, unparseable files |
| Overhang | O1 | Surfaces that will droop or fail without support |
| Wall Thickness | W1 | Features thinner than the nozzle can physically print |
| Trapped Cavity | C1/C2 | Hollow sections with no drain hole — trapped material/pressure |
| Build Volume | B1 | Part too large for the target printer's bed, in any orientation |
| Auto-Orient | — | Suggests the rotation that most reduces support/overhang |

### 2.1 Mesh Integrity (M1/M2/M4/M8)

**Problem**: STL files exported from CAD can have structural defects — open
boundaries, inconsistent face winding, zero-area triangles, or be unparseable
garbage entirely. These cause unpredictable slicing: missing layers, internal
voids, or outright failures.

**Checks performed**:

| Sub-check | Description |
|---|---|
| M8 — Format | File parses as a valid STL with at least one triangle |
| M1 — Watertight | Every edge is shared by exactly 2 faces (no holes) |
| Winding consistency | All face normals point outward consistently |
| M4 — Degenerate faces | No zero-area triangles |
| M2 — Manifold (composite) | Watertight AND consistent winding AND no degenerate faces |

A part is only scored on the rest of the checks if it passes M8 — a file that
can't even be parsed short-circuits straight to a 0 score.

### 2.2 Overhang (O1)

**Problem**: FDM prints layer by layer. A surface that extends outward at a
steep angle with nothing underneath will droop or fail without support.

**Detection**: for every mesh face, compute the angle between its normal and
straight up (+Z, the build direction). A face is overhanging if that angle
exceeds `180° - threshold` (default threshold 45°, the standard for FDM).
Faces resting flush on the build plate are excluded from the count.

**Output**: percentage of total surface area that's overhanging.

### 2.3 Wall Thickness (W1)

**Problem**: every nozzle has a minimum feature size it can physically
extrude. Anything thinner either gets skipped (a gap) or merges unpredictably.

**Detection**: sample points across the mesh surface, cast a ray inward
(opposite the surface normal) from each, and measure the distance to the
opposite wall. Any measurement below the configured limit (default 2mm in the
live quote flow, matching typical wall-thickness guidance) flags that region.

**Output**: minimum thickness found, percentage of samples below the limit,
and the specific thin locations (for visual reference).

### 2.4 Trapped Cavity (C1/C2)

**Problem**: a hollowed part with no escape/drain hole traps material,
moisture, or pressure inside a fully enclosed void — a shelled part *with* a
drain hole is fine; without one, it's a defect.

**Detection**: topologically, a part with a sealed internal cavity is two (or
more) disconnected watertight shells that share no geometry — an outer shell
and one or more inner ones. `trimesh.split()` does the connected-component
decomposition; each pair of components is checked for bounding-box
containment first (cheap filter), then confirmed with a ray-cast
point-in-volume test (`Trimesh.contains()`) on a sample of the inner
component's vertices.

**Output**: whether any cavity was found, how many, and their combined
trapped volume.

### 2.5 Build Volume (B1)

**Problem**: a part that doesn't fit the printer's bed in its as-designed
orientation might still fit if rotated.

**Detection**: compares the part's bounding box against the given bed
dimensions across all 6 axis permutations (every way the part's X/Y/Z extents
can map onto the bed's X/Y/Z), so a part that only fits after a 90° swap is
correctly reported as fitting. Requires bed dimensions to be passed in — the
engine doesn't own printer data itself, so this check is skipped entirely if
none are supplied.

### 2.6 Auto-Orient

**Problem**: the orientation a part sits in dramatically affects support
material and print time — a small rotation can cut both substantially, and
manually testing every orientation isn't realistic per part.

**Detection**: generates candidate rotations by aligning the largest flat
faces of the mesh against the build plate (plus a 45°-grid fallback for
organic shapes with no dominant flat face), scores each by a weighted
composite of overhang %, resulting build height, and plate footprint (heavier
weight on overhang), and recommends the lowest-scoring (best) candidate.

Deliberately geometry-only — no slicer round-trip. An earlier design (kept in
the pre-consolidation service) could optionally verify top candidates with a
real slice for print-time-accurate ranking, but that requires calling
`apps/slicer-service`, which would break this service's isolation and is
inappropriate for anonymous public traffic. Geometry-only scoring runs in
under a second; nothing live today ever requests the slicer-verified variant.

---

## 3. Scoring

Every `/analyze` call returns a composite **0–100 score** plus a **Pass /
Warn / Fail** verdict per check:

| Deduction | Points |
|---|---|
| Not manifold | −40 |
| Inverted normals | −10 |
| Degenerate faces present | −5 |
| Overhang > 50% | −25 |
| Overhang 25–50% | −10 |
| Thin walls > 20% of samples | −20 |
| Thin walls 5–20% of samples | −10 |
| Thin walls present but < 5% | −5 |
| Trapped cavity | −15 (+5 per additional cavity, capped at −35) |
| Doesn't fit build volume | −30 |

An unparseable file (fails M8) scores 0 immediately, skipping every other
check. Plain-English recommendations are generated alongside the score (e.g.
*"⛔ Significant thin walls detected (32% of sampled points below 2.0mm).
Thicken walls to at least the nozzle diameter."*).

---

## 4. Architecture — one engine, three doors in

```
                         apps/dfm  (port 8006)
        mesh_integrity · overhang · wall_thickness · cavity ·
              build_volume · score (0-100) · checks[]
                                 ▲
           ┌─────────────────────┼─────────────────────┐
           │                     │                     │
  apps/backend           Browser → apps/dfm     Browser → apps/dfm
  POST /api/dfm/analyze   directly (no auth,     directly (public
  (quote-flow "DFM         "Full DFM Report"      /dfm-check tool)
  Analysis" panel) —        button in the
  legacy-shape adapted      quote flow)
```

**Why not just "browser calls the engine, done"?** Two real constraints
shaped this, both discovered by testing the naive version, not decided
up front:

1. **Two response shapes have to coexist.** The quote flow's DFM panel has
   depended on one field layout since before this engine existed
   (`manifold` / `thin_wall` / `printability_score` 0.0–1.0). The engine's
   real output is richer (`mesh_integrity` / `wall_thickness` / `score`
   0–100, plus cavity/build-volume). `app/services/dfm_adapter.py` on
   `apps/backend` translates one into the other — a pure relabeling, no
   computation — so the quote-flow UI never had to change.
2. **Public rate-limiting and real customer traffic can't share a door.**
   The engine is genuinely public (anyone can hit `/dfm-check`, no login),
   so it rate-limits by IP (10 requests/60s). Routing every real customer's
   quote-flow DFM check through that same public door would mean the whole
   company's traffic shares one apparent IP (`apps/backend`'s), tripping the
   anonymous-abuse limit after ~10 uploads company-wide in any minute. The
   fix: the quote flow's DFM check goes through `apps/backend`
   (`POST /api/dfm/analyze`), which attaches a server-side-only shared
   secret (`X-Internal-Key`) the engine trusts to skip the IP limit — a
   secret a browser could never safely hold, since anyone can read a page's
   JS. The public tool and the "Full DFM Report" button correctly stay
   subject to the IP limit, since they're supposed to be anonymous traffic.

---

## 5. API reference

All endpoints accept `multipart/form-data` with an STL `file`.

| Endpoint | Purpose | Key params |
|---|---|---|
| `POST /analyze` | Full report — all checks + score | `overhangThreshold` (45°), `thinWallLimit` (0.4mm), `thinWallSamples` (1000), `bedX/Y/Z` (optional, enables build-volume), `autoOrient` (bool) |
| `POST /overhang` | Overhang only | `threshold` |
| `POST /thin-walls` | Wall thickness only | `limit`, `samples` |
| `POST /manifold` | Mesh integrity only | — |
| `POST /cavity` | Trapped-cavity only | — |
| `POST /build-volume` | Build-volume-fit only | `bedX`, `bedY`, `bedZ` (required) |
| `POST /auto-orient` | Orientation suggestion only | `threshold` |
| `GET /health` | Liveness check | — |

`GET /health` is exempt from rate limiting so uptime monitors always get
through regardless of traffic.

**Via `apps/backend`** (used by the quote flow, not called directly by the
browser):

| Endpoint | Purpose |
|---|---|
| `POST /api/dfm/analyze` | Same STL analysis, proxied server-side to `apps/dfm` with the internal-key exemption, response reshaped to the legacy quote-flow contract |

---

## 6. Security

- **Rate limiting**: in-memory per-IP sliding window, 10 requests/60 seconds,
  applied to every upload-driven endpoint. Deliberately not Redis-backed —
  the service runs as a single replica, so an in-process window is
  sufficient; revisit only if this ever scales to multiple replicas.
- **Internal-key exemption**: `apps/backend`'s server-to-server calls carry
  an `X-Internal-Key` header matching `DFM_INTERNAL_KEY`, set identically on
  both services. Fails **closed** by design — if the key is unset on either
  side (e.g. a misconfigured deploy), every caller falls back to normal IP
  rate limiting rather than silently exempting everyone.
- **Upload caps**: 50MB max file size, STL-only, rejected before any
  trimesh processing touches the file.
- **No data retention**: uploaded files are written to a temp path for the
  duration of the request and deleted immediately after — nothing is stored.

---

## 7. Verification status

- **95 automated tests** across the platform touch this engine's logic
  directly or through integration (engine's own suite, the backend adapter,
  pricing/policy tests) — all green.
- **Live end-to-end**: full customer journey (upload → slice → DFM → price →
  checkout → order) verified via `scripts/smoke.py` against all 4 real
  running services — 20/20 checks passing.
- **Rate-limit behavior verified both directions**: repeated calls through
  the backend's internal-key path never 429; repeated anonymous calls
  directly to the engine correctly 429 after the 10th within 60 seconds.
- **Promotion evidence**: before this became the one live engine, it ran in
  shadow mode alongside the (now retired) previous engine across 15 real
  uploads — 11 clean agreements, and the remaining 4 traced to bugs since
  fixed (a threshold mismatch, and the old engine erroring pre-fix), not
  genuine disagreements.

---

## 8. Known limitations / open items

- **Per-material thresholds** (e.g. a flexible material needing a different
  thin-wall limit than a rigid one) — schema and resolution logic exist
  (`DfmRule.materialId`, `dfm_policy.py`), but real threshold values still
  need actual shop calibration input, not fabricated numbers.
- **Checks don't gate pricing yet.** Today's DFM verdicts are informational
  (shown to the customer) but don't automatically block, surcharge, or
  require review on a quote — that wiring (`dfm_policy.py::evaluate()` into
  `/pricing/calculate`) is deliberately deferred until enough real-order
  data justifies which checks are strict enough to gate money.
- **FDM-only.** No SLA/SLS/MJF-specific manufacturability checks yet (those
  processes have different wall-thickness/clearance constraints).
