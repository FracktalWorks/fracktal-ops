# Backend Caching Architecture — Audit & Proposal

**Status:** PROPOSAL — for review before implementation, no code changed by this doc
**Author:** Engineering (with Claude), 2026-08-27
**Reviewers:** _add yourselves_
**Triggered by:** founder's ask — "needs more audit rails on dual compute, get/post/pull
data requests coming from across two portals... im not sure as ive escalated this to
implement a cache eviction strategy" — and the open, unstaffed
`docs/TEAM-TASKS.md` (Sandhanam) item: *"Redis-only-if-scaled decision, tied to the
deployment-architecture review... not a standalone task."*

> **Platform note, 2026-09-09**: written when `backend` still ran on Render.
> `backend` has since fully migrated to GCP Cloud Run. A decision was made
> to decommission Render (delete every service), but actual deletion is pending manual verification. The two
> docs this audit cites (`docs/RENDER-DEPLOY.md`, `docs/RENDER-VS-GCP-
> COMPARISON.md`) are themselves deleted. The "single instance" premise
> below is still accurate today (Cloud Run's `backend` has no
> `--min-instances`/`--max-instances` spread configured), so this doc's
> conclusion (in-process cache, not Redis, until that changes) still holds
> — read every "Render" mention below as historical context for *why* that
> premise was true at the time, not a claim about where `backend` runs now.

---

## Part A — Executive Summary

**Top-line recommendation: cache, but in-process, not Redis — and only the reference
tables, never quote/order state.**

- `apps/backend` runs as a **single Render instance** today (`docs/RENDER-DEPLOY.md`;
  `docs/RENDER-VS-GCP-COMPARISON.md`'s 2026-08-26 decision explicitly keeps `backend`
  on Render, unchanged) — confirmed no horizontal scaling, no replica count anywhere
  in deploy config. An in-process cache is **not** a stopgap here, it's the *correct*
  answer for the deployed topology, and this repo already has a working, proven
  precedent for exactly this pattern (see §B1).
- **Redis is not justified yet.** It solves a problem this deployment doesn't have
  (sharing cache state across replicas) and adds a new managed dependency, a new
  failure mode, and a new monthly cost for zero benefit at 1 instance. Recommend
  revisiting only if/when `backend` itself goes multi-instance — tie the decision to
  that event, not to a calendar date. This closes the open Sandhanam item: the
  decision is **not yet — take the in-process path now, re-open Redis only if backend
  horizontal-scales.**
- **What to cache**: `Material`, `Machine`, `Process`, `InfillOption`,
  `PrecisionOption`, `MachineMaterial` (override rows) — genuinely slow-changing
  catalog/reference data, edited by an admin a handful of times a week, read on
  nearly every request from both portals. **Never** cache `QuoteLineItem`, `Order`,
  `Project`, or anything with live status semantics — those must stay
  read-from-Postgres-every-time, full stop.
- **Eviction strategy**: TTL + write-through invalidation, together — not either
  alone. This is not a new pattern for this codebase: `app/services/config.py`
  already does exactly this (60s TTL, `invalidate()` called from every admin CRUD
  write) for the *pricing config* tables (`EngineSetting`/`ProcessParameter`/
  `DfmRule`/`PostProcessingCharge`). **The fix here is to extend the same,
  already-proven pattern to the catalog tables it doesn't yet cover** — not to invent
  a new mechanism.

**The single most wasteful confirmed pattern**: `POST /api/pricing/calculate`
(`apps/backend/app/api/routes/pricing.py`) re-fetches the **entire** active-rows
table for `Process`, `Material`, `Machine`, and `PrecisionOption` — 4 separate
`find_many()` calls, each pulling every row and filtering by id/name **in Python**
(`resolve_by_id_or_label`), not in SQL — on **every single quote calculation**, from
both the customer-facing configurator and the internal quote builder. At today's
catalog size (dozens of rows) this is small per-call, but it is 4 full-table
transfers-and-scans, unconditionally, on the highest-traffic pricing-critical
endpoint in the system, for data that changes maybe a few times a week. See §C1 for
the full trace with line numbers.

A close second: `GET /api/quotes/?limit=200` (internal quotes list) issues a 6-way
join (`customer`, `order`, `project`, `material`, `machine`, `process`) **plus** a
separate `count()` query — 2 round trips, one of them a wide join across up to 200
rows — on every dashboard load and every list-page navigation once the client-side
30s cache expires. Same shape on `GET /api/customers/orders/all` (customer+items
join + count). These are legitimately dynamic data and should **not** be
server-side cached the way reference data is — but they are exactly the "genuinely
dynamic, should stay fresh" data type this audit was asked to separate out, and the
query shape itself (unindexed wide join + separate count, re-run on every cache
miss) is worth a lighter-weight fix (see §D4) independent of caching.

**A discovered bug, out of scope to fix here but material to the "dual compute"
question**: the customer-facing reference-data calls in `apps/frontend/src/lib/api.ts`
(`fetchMaterialsApi`, `fetchMachinesApi`, `fetchProcessesApi`, lines 420–433) are
wired to the **staff-only, role-gated** `/api/admin/materials/`, `/api/admin/machines/`,
`/api/admin/processes/` endpoints — not the genuinely public `/api/materials/`,
`/api/infill/`, `/api/precision/` routes that exist specifically for anonymous
customer traffic (`materials.py`'s `public_router`, mounted at `/api/materials/` in
`main.py`). An anonymous customer session carries no `Authorization` header, so
these three calls 401 at the `require_role` dependency, **before Prisma ever runs** —
meaning there is currently **no real dual-compute duplication on materials/machines/
processes between the two portals**, because the customer side of that duplication is
silently failing shut. `CustomerHomePage.tsx` destructures `materials`/`processes`
from `useAllReferenceData()` and gates real logic behind `configsLoaded =
!refDataLoading && !refDataError` (line 97) — with `materials`/`processes` always
erroring for a logged-out customer, this looks like it should be failing the
customer flow live today. This is a correctness bug, not a caching finding — flagged
here because it directly changes the answer to "is there real dual compute on these
three tables" (there isn't, right now, because it's broken) but it needs its own fix,
outside this doc's scope. `infillOptions`/`precisionOptions` **do** genuinely hit
separate public vs. admin-gated endpoints from both portals — that duplication is
real (see §C3).

---

## Part B — What Already Exists (read before proposing anything new)

### B1. The proven precedent: `app/services/config.py`

`apps/backend/app/services/config.py` is a working, in-process, TTL + write-invalidated
cache, already live, already carrying real production traffic — for a *different* set
of tables (`EngineSetting`, `ProcessParameter`, `DfmRule`, `PostProcessingCharge`):

```python
# apps/backend/app/services/config.py, lines 22-90 (verbatim structure)
_TTL_SECONDS = 60.0
_cache: dict = {"data": None, "fetched_at": 0.0}

async def _load() -> dict:
    settings_rows = await db.enginesetting.find_many()
    param_rows = await db.processparameter.find_many()
    rule_rows = await db.dfmrule.find_many(where={"isActive": True})
    charge_rows = await db.postprocessingcharge.find_many(where={"isActive": True})
    ...
    return {"settings": ..., "processParams": ..., "dfmRules": ..., "charges": ...}

async def get_config() -> dict:
    """Full config snapshot (cached). Returns empty structures on DB failure
    so pricing falls back to code defaults rather than erroring a quote."""
    now = time.monotonic()
    if _cache["data"] is not None and (now - _cache["fetched_at"]) < _TTL_SECONDS:
        return _cache["data"]
    try:
        _cache["data"] = await _load()
        _cache["fetched_at"] = now
    except Exception as e:
        logger.error(f"Engine config load failed — using code defaults: {e}")
        if _cache["data"] is None:
            return {"settings": {}, "processParams": {}, "dfmRules": {}, "charges": []}
    return _cache["data"]

def invalidate() -> None:
    """Called by admin CRUD routes after any config write."""
    _cache["data"] = None
    _cache["fetched_at"] = 0.0
```

`engine_config.py` (the admin CRUD router over these same tables) calls
`engine_config.invalidate()` after every write — the write-through half of the
strategy. The module docstring is explicit about *why* a TTL is kept even with
invalidation: *"a TTL guards multi-replica deployments where another instance
wrote"* — i.e. this was already designed defensively for a future multi-instance
world, even though today's single instance doesn't strictly need the TTL half at
all (invalidation alone would be correct on 1 instance; the TTL is cheap insurance).

**This is exactly the mechanism this proposal recommends extending to the catalog
tables.** No new library, no new pattern to review, no new operational surface — copy
this module's shape for a second cache keyed on `Material`/`Machine`/`Process`/
`InfillOption`/`PrecisionOption`/`MachineMaterial`, with `invalidate()` called from
`materials.py`/`machines.py`/`processes.py`/`infill.py`/`precision.py`'s existing
POST/PATCH/DELETE handlers.

### B2. The client-side half already exists and is done well

`apps/frontend/src/hooks/useReferenceData.ts` — a React Query layer, `staleTime: 5 *
60 * 1000` (5 min) on every reference-data hook (`useMaterialsQuery`,
`useMachinesQuery`, `useProcessesQuery`, `useInfillOptionsQuery`,
`usePrecisionOptionsQuery`, `useMachineMaterialsQuery`), plus
`useInvalidateReferenceData()` — explicit `queryClient.invalidateQueries(...)` calls
wired into `adminStore.ts` after every admin mutation (18 call sites: materials ×3,
infill ×3, precision ×3, machines ×3, processes ×3, machineMaterials ×3 — one per
create/update/delete on each table).

`apps/frontend/src/hooks/useInternalData.ts` — the same pattern extended to
operational data (`useQuotesQuery`, `useOrdersQuery`, `useProjectsQuery` +
detail-query variants), with a shorter `staleTime: 30 * 1000` reflecting that this
data changes far more often. Its own top-of-file comment documents *why* it exists:
"found live 2026-08-19" that `InternalDashboard`/`InternalQuotesList` were
independently `fetch()`-ing the identical quotes list with zero caching, same for
`InternalDashboard`/`InternalOrdersList` on orders — this was already identified and
fixed as a **client-side** redundant-fetch problem.

**What this means for the audit**: the founder's instinct ("re-fetches on every
request") was right about the *server*, but the *client* side of "does navigating
around the dashboard cause redundant fetches" is already solved, and solved with the
correct pattern (TTL cache + explicit write-invalidation) — this repo's frontend
discipline is already what §B1/B3 propose extending server-side. The gap is
specifically: **nothing shares a cache across different browser sessions**, so every
*distinct* staff member (or a staff session and a customer session) each pay their
own first-load cost against Postgres, independently, even for identical reference
data. React Query's client cache is real, but it's one browser tab's private cache —
it does nothing for the second engineer who opens the dashboard 10 seconds later.

### B3. Confirmed: no Redis, no server-side cache anywhere else

- `apps/backend/pyproject.toml` — full dependency list has no `redis`, no
  `aiocache`, no `fastapi-cache`, nothing cache-shaped beyond stdlib. Confirmed by
  direct read, not assumption.
- `docker-compose.yml` (repo root) — three services (`backend`, `slicer-service`,
  `postgres`), no `redis` service, no cache sidecar.
- Every GET handler read in `materials.py`, `machines.py`, `processes.py`,
  `infill.py`, `precision.py` calls `db.<model>.find_many(...)` directly with no
  cache check of any kind — confirmed by reading all five files in full (see §C2 for
  citations).

---

## Part C — Evidence: the actual data-fetch paths

### C1. `POST /api/pricing/calculate` — the highest-traffic offender

`apps/backend/app/api/routes/pricing.py`, inside `calculate_price_endpoint` (the
`/pricing/calculate` handler), the resolution chain runs **on every call**, hit by
both the customer configurator and `InternalQuoteBuilder`:

| Line | Call | Shape |
|---|---|---|
| 230 | `await db.process.find_many(where={"isActive": True})` | full active-Process table, filtered in Python by `resolve_by_id_or_label` |
| 250 | `await db.process.find_first(where={"isActive": True, "family": ...}, order=...)` | default-process fallback when no `processId` supplied (the customer flow's normal path — no process picker) |
| 260 | `await db.material.find_many(where={"isActive": True})` | full active-Material table, filtered in Python |
| 301 | `await db.machine.find_many(where={"isAvailable": True})` | full available-Machine table, filtered in Python (only when `machineId` supplied) |
| 383 | `await db.machinematerial.find_first(...)` | per-machine material cost override lookup |
| 399 | `await db.precisionoption.find_many(where={"isActive": True})` | full active-PrecisionOption table, filtered in Python |
| 417 | `await db.parameterset.find_many(where={"processId": ..., "isActive": True})` | per-process quality-tier override, additive to the precision match above |

That's **5–7 DB round trips per `/pricing/calculate` call** depending on which
optional fields are supplied, of which 4 (`process`, `material`, `machine`,
`precisionoption`) are `find_many` pulling the *entire* active-rows table and
filtering client-side — this is precisely the item already flagged (unverified until
now) in `docs/TEAM-TASKS.md`'s Pavan section, 2026-08-24 entry: *"the 5 material/
machine/process/precision resolution lookups in `pricing.py`
(`resolve_by_id_or_label`) fetch the entire active-rows table and filter in
Python... invisible today (dozens of rows), becomes 5 full-table
transfers-and-scans per call if the catalog grows into the thousands."* **Verified
directly against current code** — the finding is accurate, with citations now
attached.

This is the textbook shape a reference-data cache exists to eliminate: every one of
these 4 `find_many` calls is answerable from the exact same in-memory table this
proposal's cache would hold, with the Python-side id/name matching
(`resolve_by_id_or_label`) running against the cached list instead of a fresh query.

### C2. Catalog CRUD routes — zero caching, confirmed per-file

All five read directly with no cache layer — read in full, not sampled:

- `apps/backend/app/api/routes/materials.py` — `GET /` (line 99, staff-gated) and
  `GET /` on `public_router` (line 32, customer-facing, `where={"isActive": True}`,
  redacts `marginPercent`/`pricePerArea`/`startupCostBase`/`machineCostPerHour` for
  non-staff callers). Two genuinely different queries (different `where`, different
  field redaction) against the same table.
- `apps/backend/app/api/routes/machines.py` — `GET /` (line 84, staff-gated only, no
  public route exists for machines — customer flow never needs it, per the
  auto-printer-selection design, `docs/TEAM-TASKS.md` backlog #21).
- `apps/backend/app/api/routes/processes.py` — `GET /` (line 39, staff-gated only,
  same reasoning as machines).
- `apps/backend/app/api/routes/infill.py` — `GET /` staff (line 55) + `GET /` public
  (line 17, `where={"isActive": True}`).
- `apps/backend/app/api/routes/precision.py` — `GET /` staff (line 57) + `GET /`
  public (line 17, `where={"isActive": True}`).

None of these five files import anything cache-shaped. Every call is a fresh
Prisma→asyncpg→Supabase Postgres round trip, regardless of how many identical
requests arrived in the same second.

### C3. Genuine cross-portal duplication — confirmed for infill/precision, not
materials/machines/processes (see the bug in Part A)

`infill.py` and `precision.py` each expose a real `public_router` (mounted at
`/api/infill/`, `/api/precision/` in `main.py` lines 100–104) alongside the
staff-gated `router` (`/api/admin/infill/`, `/api/admin/precision/`). Both are
correctly wired end-to-end: `apps/frontend/src/lib/api.ts`'s
`fetchInfillOptionsApi`/`fetchPrecisionLevelsApi` (lines 435–443) call the *public*
paths (`/infill/`, `/precision/`, not `/admin/infill/`), and `useReferenceData.ts`'s
`useInfillOptionsQuery`/`usePrecisionOptionsQuery` are shared verbatim between
`CheckoutPage.tsx`, `CustomerHomePage.tsx`, and `InternalQuoteBuilder.tsx`.

This means: if a customer session and a staff session both request infill/precision
options within the same minute, the backend genuinely runs **two separate Postgres
queries against the same table with two different `WHERE` clauses** (`isActive=True`
only vs. every row) — real, confirmed duplicate compute, exactly the "dual compute"
pattern the founder asked about, for these two tables specifically.

`materials.py` also has a correct `public_router` — but nothing in the frontend
calls it (see the bug in Part A: `fetchMaterialsApi` hits `/admin/materials/`
instead). `machines.py`/`processes.py` have no public route at all, by design (no
customer-side picker exists for either). So today, the *only* tables with confirmed,
live, cross-portal duplicate DB load are `InfillOption` and `PrecisionOption`.
`Material`/`Machine`/`Process` duplication is currently theoretical (blocked by the
auth bug) but becomes real the moment that bug is fixed — worth caching now so the
fix doesn't introduce a fresh redundant-load problem the day it lands.

### C4. Internal-portal operational reads — genuinely dynamic, correctly excluded from this proposal

- `GET /api/quotes/` (`quotes.py` line 207) — `find_many` with a 6-way `include`
  (`customer`, `order`, `project`, `material`, `machine`, `process`), `take=limit`
  (default 100, called with `limit=200` from `useInternalData.ts`), plus a separate
  `db.quotelineitem.count(...)` (line 239) — 2 round trips, the first a wide join.
- `GET /api/customers/orders/all` (`customer.py` line ~720) — `find_many` with
  `include={"customer": True, "items": True}`, `take=limit` (also called with
  `limit=200`), plus `db.order.count(...)` (line 727) — same 2-round-trip shape.
- `GET /api/quotes/{item_id}`, `GET /api/customers/orders/{order_id}` — single-row
  reads with nested includes, called once per detail-page open.

These are correctly *not* proposed for server-side TTL caching — quote/order status
is exactly the kind of data that must never read stale (a staff member deciding
whether to call a customer about a "pending" quote that was actually confirmed 30
seconds ago is a real, bad outcome). The client-side 30s `staleTime` in
`useInternalData.ts` is the right layer for this data, and it's already there. The
one thing worth fixing here — separately from caching, see §D4 — is the unindexed
double round trip (`find_many` + `count`) on a value (`limit=200`, effectively
"give me everything") that could often be answered without a second `count()` query
at all when the result set is smaller than the limit.

---

## Part D — Proposed Architecture

### D1. What to cache

| Table | Cache? | Why |
|---|---|---|
| `Material` | Yes | Edited by admin a handful of times/week; read on every `/pricing/calculate` and every reference-data page load from both portals |
| `Machine` | Yes | Same — fleet composition changes rarely |
| `Process` | Yes | Same — new process families are a rare admin action |
| `InfillOption` | Yes | Same, and already has confirmed live cross-portal duplication (§C3) |
| `PrecisionOption` | Yes | Same as InfillOption |
| `MachineMaterial` (override rows) | Yes | Admin-only feature, small table, read on the same admin pages as the above |
| `ParameterSet` | Yes (extend the same cache) | Same resolution chain as PrecisionOption in `pricing.py` line 417 |
| `EngineSetting`/`ProcessParameter`/`DfmRule`/`PostProcessingCharge` | Already cached | No change — `config.py` already does this correctly |
| `QuoteLineItem`, `Order`, `Project`, `UploadedFile` | **No** | Live transactional state — must always read fresh from Postgres |
| `EngineConfigAudit` | No | Write-only audit trail, no hot read path |
| `Customer`, `User` | No | Per-request identity data, not shared reference data; also a PII-sensitivity reason to keep it uncached and access-logged as today |

### D2. Where: in-process TTL cache, not Redis

**Recommendation: in-process, module-level cache, same shape as `config.py`.**

Reasoning, addressing the trade-off directly rather than "it depends":

- `backend` is confirmed single-instance on Render (`docs/RENDER-DEPLOY.md`; the
  2026-08-26 GCP decision explicitly left `backend` on Render unchanged). An
  in-process cache is coherent — there is exactly one copy of it, so "does the cache
  ever go stale relative to another instance's write" (the one real weakness of
  in-process caching) is not a live concern today.
- Catalog size is dozens of rows across all 6 tables combined — the entire cache
  fits trivially in memory, no eviction-by-size pressure to design around (contrast
  with `apps/dfm/analysis_cache.py`, which genuinely needs byte-bounded eviction
  because it caches large per-upload geometry results — not the same problem
  shape).
- Redis would add: a new managed service to provision and pay for, a new
  connection/auth surface to secure, a new failure mode (cache unavailable — does
  pricing degrade to direct-DB, or fail?), and genuinely zero benefit until there's
  a second backend process for it to synchronize. Provisioning it now would be
  solving a problem this deployment doesn't have, ahead of the deployment actually
  having it.
- **When to revisit**: the moment `backend` itself is planned to run more than one
  instance (not `slicer-service`/`dfm`, which already moved to Cloud Run
  independently and don't share this cache's data shape at all). At that point,
  in-process TTL caches on N replicas start serving stale reads for up to their TTL
  after any one replica's write-invalidation — exactly the gap `config.py`'s own
  docstring already calls out defensively ("a TTL guards multi-replica deployments
  where another instance wrote"). That's the trigger for Redis, not a calendar
  date or a traffic guess.

This directly answers the open Sandhanam item: **Redis-only-if-scaled → decided
"not yet," re-open specifically when backend horizontal-scaling is scheduled, not
before.**

### D3. Eviction strategy: TTL + write-through invalidation, together

The founder specifically asked about cache eviction — worth being explicit about why
both halves are needed, not just one:

- **TTL alone** (e.g. 60s, matching `config.py`) bounds staleness but is imprecise —
  an admin's edit can take up to the full TTL to show up anywhere that didn't
  explicitly invalidate. Simple, but not what `adminStore.ts`'s client-side pattern
  already promises staff ("save a material, the materials list updates immediately"
  — that promise breaks server-side without invalidation, even if the client
  re-fetches, because the server would still serve the pre-edit cached row for up to
  60s).
- **Write-through invalidation alone** (no TTL) is precise but fragile — it only
  covers writes that go through the one code path that remembers to call
  `invalidate()`. A direct DB edit (a manual `psql` fix, a migration backfill, a
  second process that forgets to import the invalidation call) leaves a permanently
  stale cache with nothing to time it out.
- **Both together** (the actual recommendation, and what `config.py` already does):
  invalidation gives immediate correctness for the normal path (admin edits through
  the API), and the TTL is a low-cost backstop for every path that isn't that.

Concrete parameters, mirroring `config.py`'s proven values:

- TTL: 60s (same as `config.py`) for the pricing-critical set
  (`Material`/`Machine`/`Process`/`ParameterSet`); could reasonably go to 5 min
  (matching `useReferenceData.ts`'s existing client-side `staleTime`) for
  `InfillOption`/`PrecisionOption`/`MachineMaterial`, which change even less often
  and aren't on the pricing-critical path in the same way. Keeping it at a uniform
  60s everywhere is simpler to reason about and cheap enough to just do — recommend
  not over-optimizing this number before there's real traffic data to tune it
  against.
- Invalidation call sites: every existing POST/PATCH/DELETE handler in
  `materials.py`, `machines.py`, `processes.py`, `infill.py`, `precision.py` (15
  handlers total, 3 each) gets one call to the new module's `invalidate()` — the
  exact same mechanical change `engine_config.py` already made for its 4 tables.

### D4. Illustrative snippet — NOT applied to the codebase by this doc

```python
# apps/backend/app/services/catalog_cache.py (illustrative — not created by this doc)
"""
Read-through cache over the reference/catalog tables: Material, Machine,
Process, InfillOption, PrecisionOption, MachineMaterial, ParameterSet.
Mirrors app/services/config.py's proven shape exactly — same TTL-plus-
invalidation design, applied to the tables that design doesn't cover yet.
"""
import time, logging
from app.api.core.db import db

logger = logging.getLogger("uvicorn")
_TTL_SECONDS = 60.0
_cache: dict = {"data": None, "fetched_at": 0.0}

async def _load() -> dict:
    return {
        "materials": await db.material.find_many(where={"isActive": True}),
        "machines": await db.machine.find_many(where={"isAvailable": True}),
        "processes": await db.process.find_many(where={"isActive": True}),
        "infillOptions": await db.infilloption.find_many(where={"isActive": True}),
        "precisionOptions": await db.precisionoption.find_many(where={"isActive": True}),
        "machineMaterials": await db.machinematerial.find_many(),
    }

async def get_catalog() -> dict:
    now = time.monotonic()
    if _cache["data"] is not None and (now - _cache["fetched_at"]) < _TTL_SECONDS:
        return _cache["data"]
    try:
        _cache["data"] = await _load()
        _cache["fetched_at"] = now
    except Exception as e:
        logger.error(f"Catalog cache load failed — falling back to direct query: {e}")
        if _cache["data"] is None:
            raise  # unlike config.py, no safe "empty" fallback for pricing-critical data
    return _cache["data"]

def invalidate() -> None:
    """Call from every materials/machines/processes/infill/precision CRUD write."""
    _cache["data"] = None
    _cache["fetched_at"] = 0.0
```

`pricing.py`'s resolution chain (§C1) would then read `catalog["materials"]` /
`catalog["machines"]` / etc. from one `await get_catalog()` call and run the exact
same `resolve_by_id_or_label` matching it does today, in memory — collapsing 4
`find_many` round trips into 1 cache read (itself 0 round trips on a warm cache, or 6
batched round trips on a cold one, still cheaper than today's per-request 4-7).

Note the deliberate difference from `config.py`: pricing-critical catalog data
should **not** silently fall back to an empty structure on a DB failure the way
engine config does (an empty `EngineSetting` set degrades to code-default pricing
constants — acceptable; an empty `Material` list would make every quote 400 with
"unknown material," which is arguably worse than a clear 500 from the DB failure
itself). This is a real design decision to get right at implementation time, not
just a copy-paste of `config.py`.

### D5. Phased plan

**Phase 0 — now, safe, no schema/infra change (recommend doing this next):**
1. Build `catalog_cache.py` per §D4, wire it into `pricing.py`'s 4 `find_many`
   calls (§C1) and into `materials.py`/`machines.py`/`processes.py`/`infill.py`/
   `precision.py`'s GET handlers (§C2) — both the staff and public routers, since
   they read the same underlying rows, just with different `WHERE`/redaction on top
   of the same cached list.
2. Wire `invalidate()` into the 15 existing CRUD write handlers across those 5
   files.
3. Fix the `fetchMaterialsApi`/`fetchMachinesApi`/`fetchProcessesApi` → wrong-router
   bug (Part A) — **as its own PR**, not bundled with the caching change, since it's
   a correctness fix with its own blast radius (it will change what an anonymous
   customer's material/process dropdown actually shows, worth its own review and
   test pass).
4. Optional, lower priority: address the `quotes.py`/`customer.py` list-endpoint
   `find_many` + separate `count()` double round trip (§C4) — not a caching fix
   (this data must stay fresh), but a real, independent efficiency win: skip the
   `count()` call when `len(items) < limit` (the result set proves there's no next
   page, no need to ask Postgres separately).

**Phase 1 — wait for a real trigger, don't schedule speculatively:**
- Redis / shared cache: **trigger = backend goes multi-instance.** Not before.
- Byte- or row-count-bounded eviction sizing beyond a flat TTL: **trigger = catalog
  size actually growing past what comfortably fits in memory** (the same threshold
  `docs/TEAM-TASKS.md`'s existing "invisible today... becomes a real cost if the
  catalog grows into the thousands" framing already uses for the underlying
  `resolve_by_id_or_label` finding this doc addresses).

---

## Part E — Request-count audit: the internal-portal journey

Journey: staff logs in → **Dashboard loads** → clicks **Quotes list** → opens **one
quote's detail** → opens **Quote Builder** (to edit/requote, the point where
machine/material/process/precision dropdowns populate). Cold client cache (first
visit of the session) in both columns; "today" reflects the confirmed absence of any
server-side cache (§B3); "under this proposal" reflects Phase 0 only.

| Step | Endpoint | Backend DB round trips (today) | Backend DB round trips (under proposal, warm cache) |
|---|---|---|---|
| Dashboard load | `GET /api/quotes/?limit=200` | 2 (`find_many` 6-way join + `count`) | 2 — unchanged, correctly excluded (§C4) |
| Dashboard load | `GET /api/customers/orders/all?limit=200` | 2 (`find_many` join + `count`) | 2 — unchanged, correctly excluded |
| → Quotes list (same session, <30s later) | `GET /api/quotes/?limit=200` | 0 (client `staleTime` hit) | 0 — unchanged, client-side already solved this |
| → Open one quote | `GET /api/quotes/{id}` | 1 | 1 — unchanged, correctly excluded |
| → Open Quote Builder: materials | `GET /api/admin/materials/` | 1 | 1 first-in-session, **0** for every other request (any portal) within the TTL |
| → Quote Builder: machines | `GET /api/admin/machines/` | 1 | 1 first-in-session, then 0 |
| → Quote Builder: processes | `GET /api/admin/processes/` | 1 | 1 first-in-session, then 0 |
| → Quote Builder: precision | `GET /api/precision/` | 1 | 1 first-in-session, then 0 |
| → Quote Builder: recalculate a price | `POST /api/pricing/calculate` | 5–7 (§C1: process ×1-2, material, machine, machinematerial, precision, parameterset) | **1** (single `get_catalog()` cache read, warm) |
| **Totals, this journey, one staff session** | | **~14–16 DB round trips** | **~9–11** on a cold cache, **~6–8** on a warm one |

The bigger win isn't this single journey's count — it's what happens **across
concurrent sessions**, which a single-session table can't show directly: today, a
second staff member opening Quote Builder 10 seconds after the first pays the exact
same 4 reference-data round trips again (client cache is per-browser-tab), and every
`/pricing/calculate` call from *either* portal pays its own 5-7 round trips,
independently, no matter how many identical calls just happened. Under this
proposal, only the *first* caller in any 60-second window pays the full cost; every
concurrent or immediately-following caller — regardless of portal, regardless of
staff member — reads from memory. That's the real shape of the fix: it does far less
for "how many times does one person click around" (already handled client-side, see
§B2) and far more for "how many times does the *fleet of concurrent users* hit
Postgres for data that hasn't changed."

---

## Part F — Non-goals / explicitly out of scope for this proposal

- No Redis provisioning, no infra change, no code change — this is a proposal doc
  only, per the guardrails this audit was scoped under.
- No fix to the `fetchMaterialsApi`/`fetchMachinesApi`/`fetchProcessesApi`
  wrong-router bug (Part A) — flagged, not fixed, needs its own PR and its own
  review of what the customer-facing material dropdown should actually show.
- No change to `quotes.py`/`customer.py`'s list-endpoint query shape (§C4) — noted
  as a worthwhile independent efficiency fix, not bundled into the caching proposal.
- No opinion on whether `Customer`/`User` data should ever be cached — deliberately
  excluded as a PII-sensitive, per-request-identity concern, not a reference-data
  one; a different risk profile than everything else in this doc.
- No re-litigation of the `slicer-service`/`dfm` GCP Cloud Run migration
  (`docs/RENDER-VS-GCP-COMPARISON.md`) — that's a separate, already-decided
  deployment-topology question for different services with a different caching
  shape entirely (large per-upload geometry results, not small shared reference
  tables).

---

## Sources / citations

- `apps/backend/app/services/config.py` (full file) — the existing cache precedent
- `apps/backend/app/api/routes/engine_config.py` lines 1–52 — invalidation call
  pattern
- `apps/backend/app/api/routes/pricing.py` lines 180–430 — the resolution chain
  (§C1)
- `apps/backend/app/api/routes/materials.py`, `machines.py`, `processes.py`,
  `infill.py`, `precision.py` (full files) — confirmed no caching (§C2)
- `apps/backend/app/api/routes/quotes.py` lines 200–270 — list/detail query shape
- `apps/backend/app/api/routes/customer.py` lines 700–770 — orders list/detail
  query shape
- `apps/backend/main.py` lines 42–104 — router mounting, public vs. admin prefixes
- `apps/frontend/src/hooks/useReferenceData.ts` (full file) — client-side reference
  cache
- `apps/frontend/src/hooks/useInternalData.ts` (full file) — client-side
  operational-data cache
- `apps/frontend/src/lib/api.ts` lines 30–60, 400–449 — auth header wiring,
  reference-data fetch functions (incl. the wrong-router bug)
- `apps/frontend/src/pages/customer/CustomerHomePage.tsx` lines 85–115 —
  `useAllReferenceData()` usage and `configsLoaded` gate
- `apps/backend/pyproject.toml`, `docker-compose.yml` — confirmed no Redis anywhere
- `docs/RENDER-DEPLOY.md`, `docs/RENDER-VS-GCP-COMPARISON.md` — confirmed backend
  single-instance, staying on Render
- `docs/TEAM-TASKS.md` (Pavan section, 2026-08-24 entries) — the two pre-existing
  findings this doc verifies and builds on
