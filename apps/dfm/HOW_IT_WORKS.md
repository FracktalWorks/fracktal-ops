# DFM Engine — How It Actually Works

A from-the-code technical reference for this service specifically: what
happens between a file landing on `/analyze` and a `DFMReport` going back out,
with exact algorithms, formulas, and file references. For the higher-level
"what is this and why does it exist" writeup (architecture across the 3
consumers, API surface, security model), see `docs/DFM.md` at the repo root —
this doc is the internals companion to that one, and goes deeper on the
per-check math than that doc does.

---

## 1. What this service is

A standalone FastAPI app (`main.py`). No database, no queue, no auth beyond a
shared internal key for server-to-server calls and a per-IP rate limit for
anonymous public traffic (`rate_limit.py`). It takes one STL file and returns
one JSON report, synchronously, in a single request — there is no job/polling
model. Everything is computed with `trimesh` + `numpy`; there is no ML, no
external service calls (slicer-service, the backend) from inside this
process — that isolation is deliberate, see the module docstrings in
`checks/orientation.py` for why auto-orient here is geometry-only.

## 2. Request lifecycle — `POST /analyze`

```
UploadFile
  -> _save_upload_to_temp()               (main.py) — 50MB cap, writes to a temp file
  -> resolve_thresholds(materialKey, ...)  (material_thresholds.py) — see §4
  -> check_mesh_integrity(temp_path)       (checks/mesh_integrity.py) — loads the mesh; M8 runs first
       |
       +-- if parse failed: short-circuit, return a score-0 report immediately
       |
  -> analyze_overhangs(mesh, ...)          (checks/overhang.py)
  -> check_thin_walls(mesh, ...)           (checks/wall_thickness.py)
  -> check_cavities(mesh)                  (checks/cavity.py) — also runs check_cavity_access() internally
  -> check_support_risk(mesh, ...)          (checks/support_risk.py) — bridge span (O3) + trapped overhang (O4)
  -> check_warping_risk(mesh, ...)          (checks/warping.py) — S3
  -> check_sharp_corners(mesh)              (checks/sharp_corners.py)
  -> check_build_volume(mesh, ...)         (checks/build_volume.py) — only if bedX/Y/Z given
  -> auto_orient(mesh, ...)                (checks/orientation.py) — only if autoOrient=true
  -> build_report_summary(...)             (scoring.py) — turns 8 raw results into score + verdicts + text
  -> DFMReport(...)                        (models.py) — the response
```

Every check function takes the same `trimesh.Trimesh` object (loaded once,
reused) and returns its own typed Pydantic result — the checks don't call each
other or share mutable state, so each is independently unit-testable
(`test_dfm.py` exercises every one directly, not just through the endpoint).

**Cache short-circuit (`analysis_cache.py`):** before `check_mesh_integrity`
runs, `/analyze` hashes the uploaded bytes (SHA-256, computed in the same
streaming pass as the size-capped write) and checks an in-memory cache keyed
by that hash. On a hit — the common "upload once, toggle through several
materials" flow — it reuses the parsed mesh plus every material-INDEPENDENT
result (mesh integrity, cavity, sharp corners, auto-orient) instead of
redoing them, and only recomputes the threshold-dependent checks (overhang,
thin wall, support risk, warping) fresh. This matters most for auto-orient,
which is the one part of `/analyze` that makes real network calls to
slicer-service — without the cache, every material toggle re-ran up to 5
real CuraEngine slices just to re-derive numbers that don't depend on the
material at all. Deliberately in-process (TTL 15min, capped at 50 entries,
oldest evicted first) rather than Redis/a DB — apps/dfm stays stateless/
DB-less by design (§1); this is a soft, best-effort cache, not a durable
store, and a restart or eviction just means the next request falls back to
doing the full analysis, same as before this existed.

## 3. The checks, in detail

### 3.1 Mesh Integrity — `checks/mesh_integrity.py`

Runs first and owns the initial STL parse (`load_stl_or_none`) — everything
else in the pipeline assumes a valid `trimesh.Trimesh` exists, so a garbage
upload fails fast here with a clear message instead of an obscure exception
three checks later.

- **Watertight**: `mesh.is_watertight` (trimesh builtin — every edge shared by
  exactly 2 faces, consistent winding).
- **Non-manifold edges (M2)**: one vectorized pass, `np.unique(mesh.edges_sorted, axis=0, return_counts=True)`,
  classifies every edge at once — count 1 is a boundary (a hole), count 3+ is
  genuinely non-manifold (overlapping/duplicated geometry, a structurally
  different problem). An earlier version reported both as one generic "open
  boundaries (holes)" message regardless of which was actually true — fixed
  to report `non_manifold_edge_count` and its own message separately.
- **Volume validity**: `mesh.is_volume`; negative volume flags inverted
  normals.
- **Winding consistency**: `mesh.is_winding_consistent`.
- **Degenerate faces**: `mesh.area_faces < 1e-10 mm²` (literal zero-area
  triangles — duplicated/collapsed vertices). Their **locations** are now
  captured too (`degenerate_face_locations`, capped at 20, ranked by nothing
  in particular since they're all equally "wrong") via
  `mesh.triangles_center[degenerate_indices]`.
- **Holes**: boundary edges (`mesh.edges_sorted`, kept only where an edge
  belongs to exactly 1 face) are grouped into connected **loops** via a small
  graph walk (build a vertex→edge adjacency map, walk each unvisited loop
  until it closes) — one loop = one hole, giving an *exact* `hole_count`
  (previously approximated as `len(boundary_edges) // 3`, which assumed every
  hole is a 3-edge triangular gap and silently mis-counted anything bigger).
  Each loop's **location** traces its actual rim: up to 8 real, evenly-spaced
  boundary-loop vertices per hole (via `np.linspace` over the loop's vertex
  list when it has more than 8), capped at 40 points total across all holes
  (`hole_locations`) — genuine mesh coordinates sitting exactly on the
  affected edge, not one averaged centroid per hole (an earlier version did
  that, but a centroid can land in empty space in the middle of an irregular
  gap, nowhere near a real edge). If the loop-walk itself throws on some edge
  case, it falls back to one point per boundary-edge midpoint and the
  recommendation text says "approximately N holes" instead of a bare count —
  `hole_count_is_exact` tracks which path ran.
- **is_manifold** = `is_watertight AND is_winding_consistent AND degenerate_count == 0`.
- **Unit-scale sanity check**: `max(bounds[1]-bounds[0])` — if it's over
  2000mm or under 0.5mm, sets `unit_scale_warning` (info-level text, doesn't
  touch score/verdict) suggesting the upload might be in the wrong units
  (a model authored in inches uploaded as-is becomes a 25.4x-scaled part —
  extremely common, previously invisible).

### 3.2 Overhang — `checks/overhang.py`

For every face: `angle_from_z = degrees(arccos(dot(face_normal, [0,0,1])))`.
0° = facing straight up, 90° = vertical wall, 180° = facing straight down.
`overhang_angle_limit = 180 - threshold_angle_deg` (default 45°, so the limit
is 135° — a face 46° "from vertical" in the conventional FDM sense sits at
angle_from_z = 90+46 = 136°, just past the limit).

Two refinements on top of the raw angle test:

- **On-plate exclusion**: faces whose centroid is within 0.1mm of the mesh's
  own minimum Z are never counted, however steep — they're resting on the
  build plate, not overhanging.
- **Borderline leniency ramp**: instead of a hard 0/1 cutoff at the limit,
  each face gets a `weight = clip((angle_from_z - overhang_angle_limit) / 10, 0, 1)`
  — 0 weight right at the limit, ramping to full weight 10° past it. A face
  1° over the limit contributes ~10% of its area to `overhang_surface_area`,
  not 100%.
- **Minimum face-area filter**: `face_areas < 0.05mm²` get zero weight
  regardless of angle — sliver/degenerate faces from mesh noise don't count
  as a real overhanging wall. (Deliberately much smaller than an external
  proposal's suggested 5mm² default — verified against a normally-tessellated
  sphere fixture where every legitimate face is already under 1.2mm²; 5mm²
  would silently zero out overhang detection on any moderately fine mesh.)

`overhang_percentage = sum(face_areas * weight) / total_surface_area * 100`.
Reported `overhang_face_centroids` (capped at 20) are the faces with the
highest `area * weight` (severity-weighted, not just biggest).

### 3.3 Wall Thickness — `checks/wall_thickness.py`

Samples 1000 points on the surface (`trimesh.sample.sample_surface`, **seeded
at 42** — unseeded, the same file could report a different
`min_wall_thickness_mm` on two identical calls, which looked like the engine
disagreeing with itself). For each sample: cast a ray inward along
`-face_normal`, measure distance to the first intersection — that's the local
wall thickness at that point.

- A point is "thin" if `thickness < limit_mm` (material-resolved, see §4).
- **Severity-weighted percentage**: `weight = clip((limit_mm - thickness) / (limit_mm * 0.5), 0, 1)`
  — a sample at 1.95mm against a 2mm limit is barely-thin (low weight); a
  sample at 0.1mm is severely thin (weight 1, since it's past half the
  limit). `thin_wall_percentage = mean(weight) * 100`. `has_thin_walls` and
  the reported `thin_regions` (capped at 20, sorted thinnest-first) still use
  the raw `< limit_mm` cutoff — the weighting only affects how harshly the
  *aggregate* percentage scores, not whether a point is worth surfacing at all.

### 3.4 Cavity — `checks/cavity.py`

Two genuinely different failure modes, both under one `CavityResult`:

**Trapped volume (`check_cavities`)** — a hollowed part with *no* opening at
all. `mesh.split(only_watertight=False)` decomposes the mesh into connected
components (an outer shell + one or more fully separate inner shells share no
geometry if there's no drain hole). For every pair, a bounding-box containment
check filters cheaply, then `outer.contains(sample_of_inner_vertices)` (a
real ray-cast point-in-mesh test, sampled at ~50 points) confirms containment
with `>90%` agreement. **Note**: `mesh.split()`'s `fill_holes()` step uses
`networkx.cycle_basis` internally whenever a resulting component isn't
already watertight — this package was missing from `pyproject.toml` until
this was found and fixed; the failure was silently swallowed by a broad
`except: components = [mesh]`, meaning this check likely never worked
correctly on the non-watertight-component case (only ever verified against
fixtures where both shells were already sealed).

**The `inner` component in a candidate pair must also be watertight, and its
volume must clear `MIN_CAVITY_VOLUME_MM3` (1.0mm³)** — both added after a
real bug found via manual testing: a badly non-manifold real-world file (52
non-manifold edges) split into 479 disconnected components, only 11 of them
watertight. `Trimesh.volume`'s own docstring says this is "garbage" for a
non-watertight mesh — yet `check_cavities()` was calling `.volume` on every
`inner` candidate regardless, and several of these degenerate shards
happened to pass the bounding-box + vertex-containment test purely by
coincidence, producing **234 false "0.0mm³ trapped" cavities** on that one
file (confirmed by reproducing the exact split/containment counts directly).
Requiring `inner.is_watertight` makes the volume meaningful in the first
place; the minimum-volume floor rejects genuine near-zero numerical noise
even on a watertight inner shard. `cavities` (the marker list) is now also
capped at 20 like every other check's location list, with `cavity_count`
carrying the true total — this was the one check in the whole service
missing that cap, and was the direct cause of a real-world lag report (200+
simultaneous `<Html>` labels in the 3D viewer).

**Narrow accessibility (`check_cavity_access`)** — the complementary case: a
cavity *with* an opening, but one too narrow to be useful (can't drain
resin/powder, can't fit a support-removal tool through it). Finds boundary
loops (same graph-walk as mesh_integrity.py's hole detection, independently
implemented here so each check module stays testable on its own), then per
loop:
1. **Estimated diameter** = `2 * mean(distance from each loop vertex to the loop's own centroid)`.
2. **Inward direction** = the negated average face-normal of every face
   touching the loop's vertices (those faces' *outward* normals point away
   from the solid; the opposite direction heads into the cavity).
3. Ray-cast from just past the opening plane
   (`centroid + inward_direction * (diameter*0.1 + 0.05)`) along that inward
   direction; the nearest hit is the **estimated depth** (distance to the far
   wall of the cavity).
4. Flag if `depth / diameter >= 5.0` (default) — a 1mm hole into a 2mm-deep
   dimple is fine; a 1mm hole into a 20mm-deep cavity is not.

This runs on every mesh regardless of whether `check_cavities()` finds any
trapped volume — the common real case (one shell, one small drain hole)
*never* splits into 2 components (it's still one connected mesh), so this
can't be folded into the trapped-volume path; it's checked unconditionally.

### 3.5 Bridge Span & Trapped Overhang — `checks/support_risk.py`

Two genuinely different questions about whether an overhang can actually be
*built*, both distinct from Overhang (O1)'s per-face angle percentage — O1
can tell you a face is angled past the limit, but can't tell you how FAR an
unsupported span reaches, or whether a support column could physically reach
it at all.

**Bridge Span (O3)** — a true FDM bridge is near-horizontal, not merely
angled: faces within `near_horizontal_deg` (15°) of straight down qualify,
excluding on-plate faces and the same `min_face_area_mm2` noise filter as
overhang.py. Qualifying faces are grouped into connected regions via
face-adjacency clustering (same graph-walk pattern as sharp_corners.py's
edge clustering, applied to faces instead of mesh edges), and each region's
horizontal (XY) bounding-box diagonal is measured as its **span**. Flagged
if `span_mm >= max_bridge_span_mm` (material-resolved — PLA cools fast and
bridges ~40mm reasonably, TPU is too flexible to bridge much past ~10mm).
**Known limitation**: the span measured is the region's *entire* footprint,
not just the truly-unsupported gap between anchor points — a slab resting on
two columns reports its full length, not just the gap between them, since
the check only knows a face's Z relative to the whole mesh's minimum, not
whether it's resting on another part of the same object. A documented
simplification, not a bug: fixing it properly would need real
proximity/contact analysis, out of scope for the same reason self-
intersection detection was deferred (see §7).

**Trapped Overhang (O4)** — for every overhang face (O1's general angle test,
not just the near-horizontal subset), ray-cast straight down from its
centroid (origin nudged along the face's own outward normal by the same
0.01mm epsilon wall_thickness.py uses, so the ray starts in open air instead
of immediately re-hitting its own triangle). If the nearest hit below is
*other solid geometry* rather than the build plate, a support column can
never reach this face from below in this orientation — regardless of how
much support material is used. This is strictly worse than an ordinary
overhang (which O1 already flags and which CAN always be supported with
enough material): it's flagged as a hard failure in scoring, not a warning.
Verified with a column-plus-two-cantilevered-shelves fixture: the lower
shelf's overhang rays clear down to the plate (not trapped); the upper
shelf's overhang rays hit the lower shelf's top surface first (trapped,
`blocked_at_z_mm` matching the lower shelf's height, not the plate).

### 3.6 Warping Risk — `checks/warping.py`

A materially different physical concern from Sharp Corners (S1), even though
a public reference DFM tool we reviewed bundles "sharp corners & warping"
under one check ID — warping is driven by differential thermal contraction
across a large FLAT area cooling unevenly (the classic ABS corner-lift), not
by stress concentration at a sharp edge. A smooth heatsink can have zero
sharp corners but a huge warp-prone flat base; a small bracket can have
sharp corners with no flat base large enough to warp at all — treating them
as one check would conflate two independent failure modes.

Reuses the same `on_plate_mask` convention as orientation.py (face centroid
within 0.1mm of the mesh's own minimum Z), clusters connected on-plate faces
via face-adjacency (same graph-walk as support_risk.py's, duplicated rather
than imported per this codebase's independent-testability convention), and
takes the **largest** contiguous region's total area. Flagged if that area
exceeds the material's `warp_safe_area_mm2` (material-resolved — PLA barely
shrinks and tolerates ~10,000mm² before this becomes a real risk; ABS/ASA/
Nylon/PC shrink far more and are flagged past ~2,500-3,500mm²).

### 3.7 Sharp Corners / Fillets — `checks/sharp_corners.py`

Flags unfilleted internal (concave) corners — mechanical stress-concentration
points, distinct from every other check here since it's about long-term part
strength, not printability per se. Added after reviewing a public reference
DFM tool that implements a similar idea but doesn't distinguish concave from
convex edges at all (over-reporting external corners, which aren't stress
risers the way an unfilleted internal corner is).

Built directly on trimesh's own adjacency classification rather than
recomputing angles by hand:
- `mesh.face_adjacency` — every pair of faces sharing an edge.
- `mesh.face_adjacency_angles` — the angle between the two faces' normals
  (0° = coplanar, larger = sharper turn).
- `mesh.face_adjacency_convex` — trimesh's own convex/concave classification
  per edge (verified directly: a plain box's edges are 100% convex; a
  hand-built L-shaped prism has exactly one concave edge, at its one genuine
  internal notch, both confirmed by direct measurement before trusting the
  approach).

Only `~convex` (concave) edges are considered. Severity ramps from 0 weight
at `min_angle_deg` (30°, a genuine corner — well above the small per-edge
angles a finely-tessellated *curved* surface produces from tessellation
alone) to full weight at `full_severity_angle_deg` (90°, a hard right-angle
corner with no fillet at all): `weight = clip((angle - 30) / (90 - 30), 0, 1)`.
`sharp_corner_percentage = sum(weight) / total_adjacency_edges * 100`.

**Why a single sharp edge is a reasonable proxy for "no fillet"**, without
real curvature analysis: a genuinely filleted transition, once triangulated,
spreads its turn across many small-angle steps over a strip of narrow faces.
A hard, unfilleted corner is tessellated as ONE edge carrying the whole turn
angle. So one sharp concave edge is real evidence of an abrupt, unfilleted
transition — a smooth fillet mathematically can't concentrate that much turn
into a single edge.

**Clustering**: connected sharp edges (sharing a vertex) are grouped into one
location per physical corner via a graph walk — the same pattern as
`mesh_integrity.py`'s and `cavity.py`'s boundary-loop grouping — so one long
corner line (made of many small triangulated edges) is reported once, not as
dozens of near-duplicate points. Each reported `SharpCorner` carries the
cluster's centroid, its sharpest edge's angle, and how many edges it merged.

### 3.8 Build Volume — `checks/build_volume.py`

Given bed X/Y/Z (only run if all three are supplied): checks whether the
part's bounding box fits the bed in *any* of the 6 axis-permutation
rotations, not just as-uploaded — `fitting_rotation_deg` reports which
permutation worked, if any.

### 3.9 Auto-Orient — `checks/orientation.py`

Geometry-only (no slicer call — see the module's own docstring for why this
deliberately differs from the version used by the live quoting flow).

**Candidate generation**: the mesh's convex hull faces, grouped by rounded
normal and ranked by total area — the top 6 unique normals become candidate
"rest flat on this face" rotations (via `trimesh.geometry.align_vectors` to
point that normal toward `-Z`). Plus a 45°-increment grid fallback (0/45/90/
135/180/270 on X and Y) so organic/sculpted shapes with no dominant flat face
still get *some* candidates.

**Scoring** (lower = better; the composite, not any single factor, decides):

```
score = 0.5 * normalized_overhang_pct        (min-max normalized across this part's own candidates)
      + 0.2 * normalized_support_volume       (min-max normalized, same convention)
      + 0.2 * (1 - width_to_height_ratio)     (tip-over risk)
      + instability_penalty                   (continuous ramp below MIN_STABLE_CONTACT_RATIO -- see below)
```

**Stability floor (`base_contact_ratio`, `MIN_STABLE_CONTACT_RATIO = 0.02`) —
fixed after a real user-reported bug**: a part was shown auto-oriented into a
pose tipped up and balanced on a single corner, touching the plate at almost
nothing — yet Overhang read 0.0% and this was the *recommended* orientation.
The cause: overhang is a face-ANGLE test, and a mostly-vertical pose has
almost no downward-facing surface at all, so it reads as having virtually no
overhang regardless of how physically unstable it is. The old footprint
penalty compared contact area to the part's *total surface area*, which
conflates "small patch on a complex part" with "genuinely can't stand" and
wasn't reliable enough to out-weigh overhang's 50% weight. `base_contact_ratio`
instead compares footprint area to THIS POSE'S OWN bounding-box (X×Y) shadow —
a stable flat-face rest covers most of its own shadow; a corner-balanced pose
covers almost none of it, no matter how wide the bounding box looks. Any
candidate below the 2% floor is now **excluded from ever being recommended**
(a soft penalty alone wasn't sufficient — see
`test_never_recommends_a_corner_balanced_pose` in `test_dfm.py`, which
reproduces the exact shape: a thin 20×20×1 plate tipped 45° on two axes reads
0% overhang with a ~0 contact ratio). Candidates below the floor still appear
in the `candidates` list for transparency, just never as `is_recommended`.

**Support volume** (`_estimate_support_volume_mm3`) exists because overhang
*surface area* alone can't distinguish two candidates that have identical
overhang percentage but very different support-material cost — a face
suspended high above the plate needs far more support than the same face
held close to it. For every overhang face (same general angle test as O1,
reused here rather than imported per this codebase's duplicate-for-
independent-testability convention), ray-cast straight down from its
centroid; the drop to whatever's below (other solid geometry, or the plate)
times the face's own area is treated as a rough support-material prism,
summed across all overhang faces. Weight rebalanced from the original
0.7/0.2/0.1 split to 0.5/0.2/0.2/0.1 to make room for it without
overwhelming overhang percentage, still the single heaviest factor.

`width_to_height_ratio = min(1.0, min(bbox_x, bbox_y) / z_height)` — an
*absolute* stability measure (how wide the base is relative to how tall the
build is), not "shorter than my other candidates." This replaced a raw
min-max-normalized z-height term for exactly that reason: two parts with
identical overhang % but very different absolute proportions shouldn't score
equally tippy just because they're being compared within their own candidate
set. Proven to matter, not cosmetic: a 60×10×10 plank has ~0% overhang in
*every* axis-aligned resting orientation (a box has no angled faces at all,
so overhang can't discriminate among them) — the width-to-height term is the
only thing that can tell "lying flat" from "standing on its narrow end," and
the recommendation correctly picks the former.

**Rotation composition convention — matters to every consumer, not just this
module**: candidate rotations are built and applied internally as
`Rz · Ry · Rx` (`_rotation_matrix()` — rotate the mesh about X first, then Y,
then Z), and every candidate's `overhang_percentage`/`z_height_mm`/
`footprint_area_mm2` is scored against *that specific composed pose*. This
matters because it's not the only valid way to compose three axis rotations,
and picking a different order produces a genuinely different final
orientation whenever more than one axis is non-zero — verified directly:
Three.js's default Euler order (`Rx · Ry · Rz`, the opposite order) reproduces
a visibly different pose for the same `(rx, ry, rz)` triple. The frontend
(`ModelViewer.tsx`, `ModelThumbnail.tsx`) must build its rotation as
`THREE.Euler(x, y, z, 'ZYX')` — the one Three.js order whose decomposition
formula matches `Rz · Ry · Rx` exactly — rather than relying on the default
order, or the displayed model silently stops matching the orientation this
module actually verified as low-overhang.

`improvement_percent` = how much the best candidate reduces overhang % versus
the model's original as-uploaded orientation.

## 4. Material-aware thresholds — `material_thresholds.py`

`resolve_thresholds(materialKey, explicit_thin_wall_limit, explicit_overhang_threshold)`
resolves, **per field independently**:

1. An explicit value, if the caller passed one — always wins.
2. Else, the matching entry in `MATERIAL_THRESHOLDS` (a plain dict keyed by
   the same `materialKey` strings `apps/slicer-service/materials.py` uses —
   `pla`, `tpu`, `cf-nylon`, etc. — for naming consistency only; this table
   carries none of that service's slicing-physics data and isn't read by it).
3. Else, the global default (2.0mm / 45°, matching what every caller sent
   before `materialKey` existed).

`resolve_support_thresholds(materialKey, ...)` follows the identical
precedence for the two support-risk thresholds (`max_bridge_span_mm`,
`warp_safe_area_mm2`) — kept as a separate function rather than folded into
`resolve_thresholds()` so existing callers of that one are unaffected.

No database involved by design — this service intentionally has none, since
it also serves anonymous public `/dfm-check` traffic. This is a different
concept from `apps/backend`'s `DfmRule` table (which answers a pricing-gate
question — surcharge/block a quote — not "what can this material actually
print"); see the module docstring for the full reasoning.

## 5. Scoring — `scoring.py`

Partitioned by priority category, not a flat point-per-check tally. Each
category owns a fixed slice of the 100-point budget; each check inside a
category contributes a 0-1 severity fraction; a category's total severity is
the **sum** of its checks' fractions, **capped at 1.0** before being weighted.

```
Structural Integrity        40 pts   Mesh Integrity, Trapped Cavities
Printability / Support Risk 30 pts   Overhang, Trapped Overhang, Bridge Span, Cavity Access
Dimensional                 20 pts   Wall Thickness, Build Volume
Advisory / Durability       10 pts   Sharp Corners, Warping Risk

score = 100 - min(1, structural_severity)*40 - min(1, support_severity)*30
            - min(1, dimensional_severity)*20 - min(1, advisory_severity)*10
```

**Why capped-sum-per-category, not flat per-check deductions**: several
checks correlate on the same underlying geometry — Overhang, Trapped
Overhang, and Bridge Span can all fire on one physical overhanging feature
(O3/O4 are, by construction, subsets of O1's general overhang-face test).
An earlier flat-deduction version let one real defect get counted three
times (Overhang -10, Trapped Overhang -25, Bridge Span -12 = -47), nearly
crossing `apps/backend`'s `DFM_LEAD_THRESHOLD = 50` (below which a part is
force-routed to manual review instead of auto-quoted) for what was one
design mistake, not three. Capping each category's contribution at its own
weight means correlated checks still compound (reflecting real, worse-than-
one-check-alone severity) but can never exceed what that category could
ever fairly cost — verified directly: the same fixture that scored 53 under
the old flat-deduction scheme now scores 70.

Category weights (40/30/20/10) and the per-check severity fractions inside
`build_report_summary()` are still hand-tuned constants, not derived from a
formula — the kind of thing that gets retuned as real files are tested
against. A parse failure (M8) short-circuits immediately to a 0 score,
bypassing category logic entirely.

Priority ordering reasoning: Structural gets the largest budget because
nothing else matters if the geometry itself isn't sound (an absolute
blocker). Support Risk is next since it determines whether a *structurally
sound* part can actually be printed and finished. Dimensional constraints
matter but are independent of support strategy. Advisory checks (Sharp
Corners, Warping Risk) get the smallest budget since neither blocks
printing — they affect long-term part quality only.

## 6. Click-to-highlight location data

Every check that reports specific defect coordinates does so in **raw STL mm
coordinates** (the same frame the uploaded file's vertices are in) — the
frontend (`ModelViewer.tsx`) is responsible for putting a marker through the
exact same scale + center-offset + rotation transform the displayed mesh
itself went through; see that file's `toLocalPosition()` and its surrounding
comments for the derivation. Default marker radius is also derived from the
model's own scale (a fixed real-world mm radius converted through the same
scale factor), not a fixed local-unit constant — otherwise the same radius
renders as a tiny speck on a small part and a comically oversized blob on a
large one. The fields, capped at 20-40 entries each so payload size stays
bounded on complex meshes:

| Check | Field | What it is |
|---|---|---|
| Wall Thickness | `thin_regions[].location` | Sampled point where thickness < limit |
| Overhang | `overhang_face_centroids` | Centroid of a qualifying overhanging face |
| Trapped Cavities | `cavities[].centroid` | Centroid of the trapped inner shell |
| Cavity Access | `narrow_openings[].location` | Centroid of a too-narrow opening's boundary loop |
| Mesh Integrity | `hole_locations` / `degenerate_face_locations` | Real boundary-loop vertices (up to 8/hole) / degenerate face centroid |
| Sharp Corners | `corners[].location` | Centroid of a clustered concave-edge corner |
| Bridge Span | `bridges[].location` | Centroid of a clustered near-horizontal bridge region |
| Trapped Overhang | `trapped_overhangs[].location` | Centroid of the blocked overhang face |
| Warping Risk | `location` | Centroid of the largest contiguous flat build-plate contact region |

These are proven-real, not placeholder — `test_dfm.py` includes tests that
inject defects at deliberately known coordinates (e.g. three degenerate
triangles at `(100,100,100)`/`(200,200,200)`/`(300,100,300)`) and assert the
engine reports back exactly those coordinates.

**Solid face highlighting (not just point markers)** — every check that
operates at the face level also exposes the TRUE set of affected face
indices (into the original mesh's face array), separate from the capped
point-marker fields above:

| Check | Field |
|---|---|
| Mesh Integrity | `degenerate_face_indices`, `non_manifold_face_indices` |
| Overhang | `overhang_face_indices` |
| Wall Thickness | `thin_face_indices` |
| Sharp Corners | `corner_face_indices` |
| Bridge Span | `SupportRiskResult.bridge_face_indices` |
| Trapped Overhang | `SupportRiskResult.trapped_overhang_face_indices` |
| Warping Risk | `face_indices` |
| Cavity Access | `narrow_opening_face_indices` |

Not capped the same way the location arrays are (20-40 entries) — these are
plain ints, cheap even at thousands of entries, capped generously at 10,000
(`MAX_FACE_INDICES` in each check module) purely as a pathological-mesh
safety valve. Trapped Cavities (`CavityResult.cavities`) is the one check
without a face-index field: its centroid comes from a `trimesh.split()`
sub-mesh, which has its own independent local face indexing with no built-in
mapping back to the parent mesh's face array — remapping that is a real, but
separately-scoped, follow-up.

The frontend (`ModelViewer.tsx`) renders these as a solid per-vertex color
overlay directly on the model surface, painted through a `FaceHighlight[]`
prop: a `Float32Array` color attribute is built once per selected check,
defaulting every vertex to the base teal and overwriting each highlight
group's face vertices with that group's color (Mesh Integrity uses two
groups simultaneously — degenerate faces and non-manifold faces are
distinct defect types that both want their own color at once). This works
safely because `STLLoader` produces non-indexed geometry — every triangle
owns 3 unique vertex entries, so coloring one face's vertices can never
bleed into a neighboring face that happens to share a position. Point
markers (above) are kept alongside the solid highlight, not replaced by it:
they give a precise click target and label even for locations that aren't
naturally face-shaped (a Wall Thickness sample point, a hole's traced rim).

**Per-marker `<Html>` labels are capped separately from the dots themselves**
(`MAX_LABELED_MARKERS = 8` in `DfmCheckPage.tsx`) — a real, measured
performance issue, not a hypothetical one: `<Html>` labels are actual DOM
nodes drei re-projects into screen space every frame, and 200+ of them
simultaneously (the Trapped Cavities bug above, before it was fixed, or any
check with a genuinely large count) visibly stuttered while orbiting/
zooming on a real file. Past the cap, a check's dots still render (cheap,
GPU-only, no per-frame DOM cost) but without labels — same reasoning Wall
Thickness's markers already used for exactly this reason, now applied
uniformly to every labeled marker kind.

**Capped-list counts vs. true counts** — a real bug, found via manual
testing, worth understanding precisely: `SharpCornerResult.corner_count`,
`SupportRiskResult.{bridge_count,trapped_overhang_count}`, and
`CavityResult.narrow_opening_count` are the TRUE total counts, computed
BEFORE their corresponding marker lists (`corners`, `bridges`,
`trapped_overhangs`, `narrow_openings`) get capped at `max_reported` (20)
for payload size. Scoring, verdict text, and recommendations all read the
`_count` fields — never `len(list)` — specifically because a mesh with (say)
200 trapped-overhang faces must not score or read identically to one with
exactly 20. Confirmed as a real, previously-shipped bug: a real uploaded
mesh's "20 unfilleted internal corner(s)" and "20 overhang face(s) blocked"
messages were both silently capped-list artifacts — the true counts were
201 and 192 respectively.

## 7. Known limitations / calibration notes

- Thresholds in `material_thresholds.py` are engineering estimates, not
  lab-measured — expect to retune once real prints are tested against them.
- The overhang/wall-thickness leniency ramps (10° / 50%-of-limit) are
  reasonable starting spans, not derived from anything — worth revisiting
  once there's a real corpus of borderline parts to tune against.
- `check_cavity_access`'s depth-to-diameter ratio (5.0 default) is a simple
  heuristic, not a true reachability/path-planning simulation — it can't
  tell if a narrow opening leads to a cavity with a *second*, wider opening
  elsewhere (which would make it fine).
- Self-intersection detection and duplicate-face detection (both mentioned in
  the external proposal) are not implemented — deferred as comparatively
  expensive/narrow-value relative to the unit-scale check, which catches a
  much more common real mistake for much less compute.
- `check_sharp_corners`'s "one sharp edge = no fillet" proxy is a heuristic,
  not true fillet-radius measurement — it can't report an actual radius, only
  flag that a corner's transition is abrupt. `min_angle_deg`/
  `full_severity_angle_deg` (30°/90°) are reasonable starting points, not
  derived from a real stress-analysis corpus.
- No STEP/IGES/3MF import — STL only.
- `check_bridge_span`'s measured span is the qualifying region's *entire*
  footprint, not just the truly-unsupported gap between anchor points — see
  §3.5 for why (the check has no notion of "resting on another part of the
  same mesh," only Z relative to the whole mesh's minimum).
- `_estimate_support_volume_mm3`'s support-material estimate is a simple
  per-face drop-height prism, not a real slicer-grade support-generation
  simulation (no consideration of support density, interface layers, or
  tree/organic support geometry) — good enough to *rank* candidate
  orientations relative to each other, not to predict actual support grams.
- **Severity is now proportional to real extent, not a flat per-defect
  penalty** (fixed after a user-reported case: a 7mm distance ring standing
  on its edge scored 54/100 — "Trapped Overhang: 88 overhang face(s)
  blocked... Re-orient the part or redesign this feature" — despite
  printing perfectly fine):
  - `check_trapped_overhang` (O4) now requires a minimum vertical air gap
    (`min_gap_mm`, default 3.0mm) between the overhang face and the
    blocking geometry below it before counting it as genuinely
    unsupportable. Without this, the top-inner surface of ANY small hole
    printed with its axis horizontal ray-casts straight down onto the
    opposite side of the same hole a few mm below — geometrically
    "blocked," but this is exactly how every circular hole prints (the
    slicer bridges across the shrinking gap near the top) and isn't a
    real support-strategy problem. `TrappedOverhang.gap_mm` exposes the
    measured gap. See `test_small_ring_on_edge_is_not_a_trapped_overhang`
    in `test_dfm.py` for the reproduction (88 → 0 on the real file).
  - `scoring.py`'s Mesh Integrity severity now scales with
    `boundary_edge_count`/`non_manifold_edge_count`/`degenerate_face_count`
    as a *fraction* of the mesh's own edge/triangle count, instead of a
    flat `+= 1.0` for any non-manifold mesh regardless of scale. This also
    fixed a real dead-code bug: the old `else` branch's inverted-normals/
    degenerate-face refinements could never execute, since
    `is_manifold = is_watertight AND is_winding_consistent AND
    degenerate_count == 0` means any one of those three failing already
    routes into the `if not is_manifold` branch — so the "nicer" nuanced
    severity path was unreachable in every real report.
  - Both fixes are a first pass, not a final calibration — the
    multipliers (`hole_severity`'s ×8, `non_manifold_severity`'s ×15,
    `min_gap_mm`'s 3.0mm) are reasoned defaults, not derived from a real
    print-outcome corpus, same caveat as the other heuristics in this
    section.
- **Trapped Overhang/Bridge Span/Cavity Access severity was still raw-count-
  based even after the fix above** (found via a follow-up user report: the
  Stanford Bunny, 112k triangles, reported 1412 trapped-overhang faces and a
  single degenerate triangle; the user assumed the 1-degenerate-triangle
  Mesh Integrity warning was tanking the score, but it actually costs
  ~0.004 points post-fix — the real 30-point hit was Trapped Overhang's old
  formula, `min(1.0, 0.6 + 0.15*(count-1))`, which saturates the ENTIRE
  Support Risk category budget at just 4 trapped faces regardless of mesh
  size). Trapped Overhang's severity is now proportional to
  `trapped_overhang_count / overhang.overhang_face_count` — what fraction of
  the part's OWN overhanging surface is additionally unreachable, not an
  absolute count — so the same 1412 faces costs far less on a 112k-triangle
  organic mesh than it would on a simple part where that's most of its
  overhang. Bridge Span and Cavity Access got a lighter-touch fix (halved
  per-item growth rate) for the same reason, without a full ratio rework.
  See `test_trapped_overhang_severity_is_proportional_not_raw_count` in
  `test_dfm.py` — same absolute trapped count (10) against a 2000-face vs.
  20-face overhang total must NOT produce the same severity.

## 8. File map

```
main.py                    FastAPI app, /analyze and single-check debug endpoints
models.py                  Every Pydantic response shape
scoring.py                 Raw check results -> score + verdicts + recommendations
material_thresholds.py     materialKey -> per-material thresholds (wall/overhang/bridge-span/warp-area)
rate_limit.py               Per-IP rate limiting middleware (public endpoints only)
checks/
  mesh_integrity.py        M1/M2/M4/M8 + unit-scale sanity check
  overhang.py               O1 (angle test + leniency ramp + area filter)
  wall_thickness.py         W1 (ray-cast + leniency ramp)
  cavity.py                 C1 (narrow-opening accessibility) + C2 (trapped volume)
  support_risk.py            O3 (bridge span) + O4 (trapped/unsupportable overhang)
  warping.py                  S3 (largest contiguous flat build-plate area)
  sharp_corners.py              S1 (unfilleted concave-corner stress risers)
  build_volume.py                 B1 (bed fit, all 6 axis permutations)
  orientation.py                    Auto-orient candidate search + composite scoring (incl. support volume)
test_dfm.py                 Full suite -- synthetic fixtures with known expected answers
```
