# Scaling & complexity analysis — full stack

**Status: researched 2026-08-24, ready to act on.** A formal Big-O, memory,
bandwidth, and caching analysis across all four services (backend, DFM
engine, slicer-service, frontend), commissioned specifically to answer:
does this app scale, and where does it actually break first. Three
research passes, each grounded in direct code reads with file:line
evidence — not survey-level advice. This doc is the synthesis; each
section's detail is heavier than what's excerpted here where noted.

> **Platform note, 2026-09-09**: the "Render tier call" this doc argues
> against below was superseded by a full platform migration — all four
> services now run on GCP Cloud Run / Cloudflare Pages. A decision was made
> to decommission Render (delete every service), but actual deletion is
> pending manual verification. `docs/RENDER-DEPLOY.md`/
> `docs/RENDER-VS-GCP-COMPARISON.md` deleted with it). The actual finding
> — no triangle-count ceiling exists, a legitimate sub-50MB STL can
> plausibly exceed available memory regardless of platform — is unaffected
> by which host runs the code and remains the live, unmitigated open item
> (see `docs/TEAM-TASKS.md`).

## The one finding that changes an open decision

**`docs/TEAM-TASKS.md`'s still-open Render tier call ($50/mo vs $75/mo)
was being decided on crash-frequency evidence alone. This analysis adds a
harder number: a legitimate, non-adversarial 50MB STL is plausibly
~1,000,000 triangles, and nothing in either DFM or slicer-service caps
triangle count before doing expensive work on it — only the byte-size cap
exists.** Loading and analyzing a mesh that size accumulates enough
derived structures (face adjacency, ray-cast BVH, per-face arrays) to
plausibly reach several hundred MB to low-single-digit GB **for one
request**, independent of any bug — this is the same order-of-magnitude
`RISKS-AND-GOTCHAS.md`'s G-3 always predicted, now confirmed still
unmitigated by anything shipped this session.

**Consequence for the tier decision**: the Render Standard upgrade (2GB)
raises the ceiling for a *single* request, but DFM's analysis cache is
bounded by **entry count (50), not bytes** — several large-but-legitimate
uploads landing within its 15-minute TTL window can push cumulative
resident memory past 2GB even without any one request being pathological.
**The tier upgrade alone is not a complete fix; a triangle-count ceiling
or a byte-bounded cache eviction policy is still needed regardless of
which tier is chosen.** This was always G-3's own prescription — it's
now confirmed still open, not superseded by the tier decision.

**Correction, 2026-08-25**: this section originally floated "decimation
for analysis" as part of the ceiling — that's wrong and worth being
precise about why. Decimating a mesh before DFM's real checks run
distorts the result regardless of *where* the decimation happens, client
or server — Sharp Corners measures the exact angle decimation smooths
away, Wall Thickness/Overhang/Cavity checks all operate on fine local
geometry a simplified mesh no longer represents, and aggressive
decimation can itself introduce non-manifold artifacts that don't exist
in the real part. A part that would genuinely pass or fail on the real
file can flip either direction on a simplified one. The actual
constraint isn't client-vs-server, it's exact-vs-approximate: a
triangle-count ceiling should mean **reject or flag for manual review
above N triangles**, not silently simplify and score the simplified
version — unless a specific check is proven insensitive to it (Build
Volume's bounding-box check is a plausible candidate; auto-orient's
candidate *ranking*, not its final verdict, might tolerate it since it's
a relative comparison across ~43 poses — neither should be assumed
without empirical validation first).

Separately: `RLIMIT_AS` (the 350MB memory cap added 2026-08-24) protects
**only the forked CuraEngine child process** — the Python/uvicorn parent
process itself (loading the mesh, `_rotate_stl`'s copy+transform+export)
runs unconstrained. A large mesh can OOM the container inside Python,
before CuraEngine ever launches. Worth closing this gap specifically,
it's a narrower, cheaper fix than the full triangle-count ceiling.

---

## Time complexity — by area

**Backend** (`apps/backend`): every real hot path is O(1) or small-O(n)
against admin-curated tables (dozens of rows) — genuinely fine at current
scale. The one real latent cost: the 5 material/machine/process/precision
resolution lookups in `pricing.py` fetch the *entire* active-rows table
and filter in Python (`resolve.py::resolve_by_id_or_label`) rather than
pushing the filter into SQL — invisible today, becomes 5 full-table
transfers-and-scans per `/pricing/calculate` call if the catalog ever
grows into the thousands (e.g. per-color/per-batch material SKUs).

**DFM engine** (`apps/dfm`, 10 checks): 8 of 10 checks are genuinely
O(N) or O(N log N) in triangle count, several explicitly capped
(20,000-edge ceilings on boundary-loop walks). Auto-orient's 2026-08-24
fix confirmed: candidate cost dropped from a full BVH rebuild per
candidate to a cheap ray-frame transform against one shared BVH — 2-3
orders of magnitude cheaper per candidate at real mesh sizes. **One real
outlier**: `check_cavities`' pairwise component-containment loop is
**O(C²) with C uncapped** — the only check in the entire suite without an
explicit ceiling on its dominant loop variable, unlike every sibling
check's 20,000-edge cap. A real prior incident already saw C reach 479 on
one bad file; nothing prevents it going higher.

**Slicer-service** (`apps/slicer-service`): G-code parsing is a clean
single O(lines) pass. The `def_json_resolver` merge-step cache added
2026-08-24 is confirmed genuinely O(1) on repeat calls, not just
"cheaper." The `_rotate_stl` mesh-reuse fix confirmed to eliminate a real
second disk parse, not just relocate the cost.

**Frontend** (`apps/frontend`): `stlAnalyzer.ts`'s surface-area
computation is correctly O(N) with zero per-triangle allocation (reuses
pre-allocated vectors). **Its volume computation, two lines below in the
same file, allocates three `new THREE.Vector3()` per triangle** — for a
500K-triangle part, 1.5M short-lived objects in one synchronous pass,
real GC pressure the area loop right above it already demonstrates how to
avoid. The identical pattern is duplicated in `ModelViewer.tsx`, which
also independently re-parses the same STL and recomputes volume from
scratch — two full O(N) passes over the same file, in two different
files, with no shared result cache.

---

## Space/memory complexity — by area

**Backend**: two genuine single-backend-instance assumptions, both
self-documented in their own code comments — the login rate limiter and
the newly-added circuit breaker. Both explicitly say they're not
distributed-safe; the moment the backend runs more than one replica, a
brute-force lockout becomes "5 attempts × N replicas" and a downstream
circuit breaker becomes "3 failures × N replicas before the whole fleet
stops hammering a dead dependency" — the exact failure mode the breaker
was built to prevent, reappearing at the point you'd add replicas to
handle more traffic. Separately, the login rate limiter's dict keys are
never cleaned up (only each key's deque contents self-trim) — a slow,
confirmed, unbounded memory leak keyed by unique (IP, email) pairs ever
seen. `SliceCache` (Postgres) has no eviction/TTL anywhere — permanent
row growth, degrades gracefully (disk, not RAM) but is unmitigated.

**DFM/slicer-service**: see the tier-decision section above — this is
the most consequential finding in the whole analysis. `analysis_cache.py`
caches full parsed `trimesh.Trimesh` objects (not just reports),
count-bounded not byte-bounded. `RLIMIT_AS` scoped too narrowly (child
process only).

**Frontend**: `projectStore.ts`'s persisted `projects` array is
genuinely unbounded (no cap, includes nested `slicer`/`dfm` blob data).
**IndexedDB's file cache (`blobRegistry.ts`) has zero eviction anywhere
in the codebase** — confirmed by grep, zero delete/clear calls exist —
every STL a customer has ever uploaded on that browser accumulates on
disk permanently. This is the single highest-impact frontend finding:
unbounded *disk*, not memory, invisible until someone notices site-data
size. Two `createObjectURL` call sites in `CustomerHomePage.tsx` still
have no matching `revokeObjectURL`, missed by the earlier blob-URL
hardening pass which fixed `InlinePartCard.tsx`/`CheckoutPage.tsx` but not
this file.

---

## Bandwidth — the real cost of one customer session

Traced end to end: **one upload + one `/pricing/calculate` call sends
the same file over the network 7 times** — browser→backend once, then
backend→Supabase, backend→slicer-service ×2 (upload preview + real
Calculate-time slice), backend→DFM ×2 (upload preview + real
Calculate-time analyze), Supabase→backend once. Four of those seven hops
are avoidable multipart re-POSTs a shared object-store reference could
eliminate — a real, quantified, currently-unimplemented opportunity, not
a bug.

**A second, separate, live bandwidth bug on the frontend side**: the
customer-facing DFM re-check added 2026-08-20 (fires when the customer
completes the material wizard step, meant to give a material-aware score)
re-uploads the full raw file **every time the customer exits that wizard
step, regardless of whether the material actually changed** — the
trigger condition only checks that the step was exited. A customer
comparing 3-4 materials before deciding, completely ordinary behavior,
uploads the same file 4-5 times in one session. For a 10MB part, that's
~40-50MB of avoidable bandwidth from one customer's normal exploration.
Server-side caching (DFM's SHA-256 keyed cache) saves the *compute* on
repeat calls but not the *transfer* — the bytes still cross the wire
every time.

Response payload sizes are well-behaved almost everywhere — slicer-
service's response is a fixed ~1KB regardless of mesh size; DFM's marker
lists are correctly capped at 20-40 items. **One exception**:
`warping.py`'s `face_indices` field has no cap at all, unlike every
sibling check's explicit `MAX_FACE_INDICES` slice — on a large,
legitimately flat-bottomed part (not pathological), this field alone
could be several MB.

---

## Caching — what exists, and what's actually consistent

Four real caches exist across the stack, each independently designed:
`SliceCache` (Postgres, backend, no eviction), `config.py`'s in-process
TTL cache (backend, correctly designed for eventual multi-replica
tolerance — the one piece of in-memory state that was), `analysis_cache.py`
(DFM, TTL+count-bounded, correctly so since it caches untrusted uploaded
content), and slicer-service's `def_json_resolver` cache (count-only, no
TTL, correctly so since it caches a small, static, vendored file set).
**The two geometry-service caches are not inconsistent with each other —
they're correctly different, because they cache genuinely different
threat models** (untrusted uploads vs. static config). Not a
consolidation opportunity.

The one real cache-boundary problem is on the frontend: `adminStore`
(Zustand, persisted indefinitely to `localStorage`) and React Query
(`useReferenceData.ts`, 5-minute `staleTime`) **both independently own
the same materials/machines/processes data**, with `App.tsx`
unconditionally firing the legacy `adminStore` fetch on every app mount
regardless of portal. This is live in the actual customer checkout path
(`CustomerHomePage.tsx`, `CheckoutPage.tsx`, `customerJobStore.ts`), not
just leftover admin tooling — despite the React Query migration being
reported complete for `InternalQuoteBuilder.tsx` and 5 admin pages
earlier this session.

---

## Design patterns — consolidated verdict

Patterns in genuinely good shape: the DFM/slicer-service failure
classification (4xx for bad input vs 5xx for real failures) is consistent
and circuit-breaker-friendly; both geometry services being single-worker
+ threadpool-offloaded rather than multi-worker is the *correct* choice
for CPU-bound native work, not a compromise (more workers would just
multiply memory footprint while contending for the same cores CuraEngine/
embreex already saturate); the `dfm_adapter.py` Adapter pattern and the
now-consolidated `create_order_from_quote_lines` shared-creation function
are both clean.

Patterns showing real strain: the backend's 6-level pricing config
resolution chain is a sequence of scattered inline if/elif checks at ~5
independent call sites, not a named, extensible `resolve()` entry point —
CLAUDE.md's own reconciliation note already flags this; adding the next
2 documented-but-unbuilt resolution levels means finding and editing all
5 sites correctly, not appending one handler. `create_order_from_quote_lines`'s
signature has grown to 14 parameters as more callers were folded in —
past the point a plain function is comfortable, heading toward wanting a
config-object. The frontend's four-different-backend-calling-patterns
issue (shared `apiClient` vs. multiple ad hoc `axios.create()` instances
vs. raw `fetch()`) is confirmed still fragmented, not touched by either
hardening pass.

---

## Top findings, whole-system, ranked by real impact

1. **A legitimate sub-50MB STL can plausibly exceed 512MB, and under
   concurrent legitimate load, 2GB too** — no triangle-count ceiling
   exists anywhere, only the byte cap. Directly informs the still-open
   Render tier decision: the upgrade helps but isn't sufficient alone.
2. **`check_cavities`' O(C²) component-loop has no ceiling** — the one
   check in the DFM suite without one, with prior real-world evidence of
   C reaching 479.
3. **IndexedDB's file cache has zero eviction** — unbounded disk growth
   on every customer's browser, forever, confirmed by grep.
4. **The customer-facing DFM re-check re-uploads the full file on every
   wizard-step exit**, not just on material change — ordinary customer
   behavior multiplies upload bandwidth 4-5×.
5. **`adminStore`/React Query duplicate the same reference data in the
   live customer checkout path**, not just admin tooling, with divergent
   staleness (indefinite vs. 5-minute) — a real stale-data risk, not
   just wasted requests.

## What this doc doesn't cover

Real GST/tax logic, the P1-2 session/`ownerRef` redesign, and anything
already tracked in `TEAM-TASKS.md`'s open-items list are out of scope
here — this is a complexity/scaling lens specifically, laid on top of
what's already tracked, not a replacement for it.
