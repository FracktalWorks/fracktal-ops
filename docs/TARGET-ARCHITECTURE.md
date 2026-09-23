# Fracktal OPS — Target Architecture

**Date:** 2026-07-30 · **Status:** proposed, for team review
**Companion docs:** [`AUDIT-2026-07-30.md`](./AUDIT-2026-07-30.md) · [`UX-SPEC.md`](./UX-SPEC.md) · [`ROADMAP.md`](./ROADMAP.md)

This document describes where the system should land. It is deliberately
*incremental* — every section says what changes and what stays, because the
existing engine work (slicer, DFM, process cost models) is good and must not be
rewritten.

---

## 1. Principles

1. **The server owns every number that becomes money.** The client may display a
   price; it may never assert one.
2. **A quote is an immutable, reproducible record.** Given a quote row, we can
   re-derive its price and re-slice its geometry years later.
3. **Physics in code, policy in the database.** Already the Pricing V2 stance —
   extend it, don't dilute it.
4. **One canonical entity per real-world concept.** A part someone wants printed
   is *one* row type, not four.
5. **Guest-first, but not anonymous-forever.** Uploading must never require login;
   *owning* something must always require an identity (even an ephemeral one).
6. **Every service failure is visible.** No silent `console.warn` or
   `except: pass` on a path that affects a customer.

---

## 2. Service topology

```
                    ┌──────────────────────────────┐
                    │        apps/frontend         │
                    │  Customer · Internal · Admin │
                    └───────────────┬──────────────┘
                                    │  HTTPS (single origin /api)
                    ┌───────────────▼──────────────┐
                    │        apps/backend          │  ← the ONLY public API
                    │  auth · quotes · orders      │     and the orchestrator
                    │  PRICING · config · CRM      │
                    └──┬──────────┬──────────┬─────┘
                       │          │          │
        ┌──────────────▼───────┐  │          │  ┌────────────────────┐
        │   apps/estimator     │  │          │  │ Postgres (Supabase)│
        │  ─────────────────   │  │          │  │  + object storage  │
        │  Tier 1: geometry    │  │          │  └────────────────────┘
        │   cross-sections     │  │          │
        │   all 5 processes    │  │          │  ┌───────────────────────────┐
        │        │             │  │          └─▶│  payment gw · email · SMS │
        │        ▼ backend=    │  │             └───────────────────────────┘
        │  ┌──────────────┐    │  │
        │  │ Tier 2:      │    │  │  ┌────────────────────────────────┐
        │  │ slicer-svc   │    │  └─▶│  DFM service — SEPARATE REPO   │
        │  │ CuraEngine   │    │     │  score · orientation · flags   │
        │  │ FDM only     │    │     │  + public /dfm-check tool      │
        │  └──────────────┘    │     └────────────────────────────────┘
        └──────────────────────┘
        ┌──────────────────────┐
        │  CAD kernel (P3-8)   │  STEP/IGES → B-rep + tessellation
        └──────────────────────┘
```

**Changes from today**

- **`apps/estimator` is new and becomes the single entry point for "how much,
  how long."** It answers for all five processes. For FDM it can dispatch to the
  slicer as Tier 2; for everything else its own geometry model is the only
  engine. See [`ESTIMATION-ENGINE.md`](./ESTIMATION-ENGINE.md) §1.0.
- **`apps/slicer-service` stays** but is demoted to a Tier 2 backend behind the
  estimator's contract. It still produces the authoritative FDM number — it is
  simply no longer the only path to one, so an outage degrades quote *quality*
  rather than availability.
- **The DFM engine moves to its own repository.** It returns a score, a
  recommended orientation, and hard flags; the backend orchestrates it and passes
  the orientation into the estimate. Its versioned contract is recorded on every
  quote. The public `/dfm-check` tool travels with it.
- The **browser stops calling the slicer and DFM directly** — today `lib/api.ts`
  does, via `VITE_SLICER_API` and `VITE_DFM_API`.
- Add a **job runner** (Phase 3) for work that exceeds the request budget:
  enqueue → poll/SSE → result. Tier 2 slices and large STEP assemblies will not
  fit in a synchronous call.
- Add **object storage as the only file location.** Today `upload.py` writes to
  Supabase when configured and falls back to local disk — on Railway that
  filesystem is ephemeral, so uploads silently vanish between deploys.

**Why three separate services rather than one.** Each has a different failure
mode, scaling profile and release cadence: DFM is CPU-bound geometry with a public
endpoint to rate-limit; Tier 1 estimation is CPU-bound and latency-critical;
Tier 2 slicing is slow, heavy and optional. Keeping them separate means the
slicer's 200 MB vendored binary and the CAD kernel's native dependencies never
enter the estimator's image, and any one of them can be replaced without touching
the others.

---

## 3. The Quote record — the keystone change

This single change closes P0-1 and unblocks re-pricing, re-ordering, actuals
capture, and shop-floor integration.

### 3.1 Concept

```
POST /api/pricing/calculate
   → runs slicer + pricing
   → PERSISTS a QuoteLine row containing:
        · geometry snapshot (hash, volume, bbox, triangles)
        · slicer snapshot   (time, filament volume, layers, per-type split)
        · config snapshot   (materialId, processId, printerId, infill,
                             layerHeight, quality, supports, quantity)
        · engine snapshot   (every EngineSetting/ProcessParameter value used,
                             plus engineVersion)
        · the computed breakdown and unit/total price
        · expiresAt (default 30 days)
   → returns { quoteLineId, breakdown, expiresAt }
```

Order creation then accepts **only** `quoteLineId + quantity`:

```
POST /api/orders
   body: { items: [{ quoteLineId, quantity }], delivery, payment, ... }
   server: load each QuoteLine → verify not expired, not consumed,
           owned by this session/user → recompute totals → create Order
```

The client never sends a price again.

### 3.2 Why snapshot the engine settings

An admin edits margin from 25 % → 30 % while a customer has a quote open. Without
the snapshot, "what did we quote them?" is unanswerable. With it, the quote is
self-describing and disputes are resolvable. This also gives quoted-vs-actual
analysis (Phase 3) a stable baseline.

### 3.3 Migration path

> **[Annotation, 2026-08-10, docs-vs-code audit] This section is stale —
> most of "the work" below is already done, as of PR #110 (2026-08-08).**
> `QuoteLineItem` has `geometryHash`/`slicerJson`/`configJson`/
> `engineSnapshotJson`/`engineVersion`/`expiresAt`/`dfmVerdict`/`dfmScore`/
> `dfmAnalysisJson` (item 1, done). `/pricing/calculate` builds this exact
> snapshot and persists a real row, returning `quoteLineId` (item 2, done).
> `confirm-order`/`checkout` load the `QuoteLineItem` by id, reject an
> expired or already-consumed one, and recompute the total server-side
> (item 3, done) — the inbound payload (`ConfirmOrderItemPayload`) already
> carries only `quoteLineId`/`quantity`, no price fields; the old raw-price
> payload shape is dead code (item 4, done). **Still genuinely open**: no
> `consumedByOrderItemId` column — consumption is currently inferred via a
> `find_first` query against `OrderItem.quoteLineId` rather than a direct
> FK, which works but isn't quite what this section originally specified.

`QuoteLineItem` already exists and already carries most of these columns
(`printTimeSeconds`, `materialCost`, `machineTimeCost`, `calculatedPrice`,
`status`). The work was:

1. Add the missing snapshot columns (`geometryHash`, `slicerJson`, `configJson`,
   `engineSnapshotJson`, `engineVersion`, `expiresAt`, `consumedByOrderItemId`).
2. Make `/pricing/calculate` write the row instead of computing statelessly.
3. Repoint `confirm-order` / `checkout` at `quoteLineId`.
4. Delete the price fields from the inbound order payloads.

---

## 4. Identity & authorization

### 4.1 The guest problem, solved properly

Guest checkout must keep working. Replace "unguessable UUID = ownership" with an
**anonymous session token**:

```
First upload  →  server issues a signed, httpOnly, 30-day session cookie
                 carrying an anonymousId
Every Project / QuoteLine / Order is stamped with ownerRef =
                 { userId } OR { anonymousId }
Reads/writes require ownerRef match (or internal/admin role)
On register/login → claim: rewrite anonymousId rows to the new userId
```

This gives real authorization with zero added friction, and turns "Get Help" leads
into claimable accounts.

### 4.2 Route guard matrix (target)

| Route group | Guest (session) | Customer | Internal | Admin |
|---|---|---|---|---|
| `POST /files/upload` | ✅ own session | ✅ | ✅ | ✅ |
| `POST /pricing/calculate` | ✅ own session | ✅ | ✅ | ✅ |
| `GET/PATCH /projects/{id}` | own only | own only | all | all |
| `GET /projects/` (list all) | ❌ | ❌ | ✅ | ✅ |
| `POST /orders` | ✅ own quotes | ✅ | ✅ (on behalf of) | ✅ |
| `GET /orders/{id}` | own only | own only | all | all |
| `PATCH /orders/{id}/status` | ❌ | ❌ | ✅ | ✅ |
| `/admin/engine/*`, materials, printers, processes | ❌ | ❌ | read | ✅ write |

**Also required:** rate limiting on upload/calculate (slicing is expensive — an
unauthenticated attacker can pin every CuraEngine worker), and an audit log on
every admin config write (who changed margin, when, from what to what).

---

## 5. Canonical data model

### 5.1 Consolidation

| Today | Target |
|---|---|
| `Job`, `JobItem`, `CartItem` | **deleted** — dead code |
| `Project`, `ProjectItem` | **kept, promoted** — the container concept, correct and worth keeping |
| `QuoteLineItem` | **promoted to `QuoteLine`** — the priced, reproducible part record |
| `Order`, `OrderItem` | **kept**; `OrderItem` references `quoteLineId` instead of denormalized strings |
| `UploadedFile` | **kept, wired in** — becomes the real file record referenced by `QuoteLine` |
| `PricingConfiguration` | **deleted after reconciliation** into `EngineSetting` |

### 5.2 Target shape

```
User ──< Project ──< ProjectItem ──1:1── QuoteLine ──> UploadedFile
  │                                          │
  │                                          ├──> Material / Process / Printer
  │                                          └──> engineSnapshotJson
  │
  └──< Order ──< OrderItem ──> QuoteLine (consumed)
                     │
                     └──< ProductionJob ──> Printer   (Phase 3)
                              └──< JobActual          (Phase 3)

Customer ──< Contact / Note / Activity                (Phase 3, CRM)
```

**The invariant that makes everything else work:** an `OrderItem` points at a
`QuoteLine`, and a `QuoteLine` carries a full machine-consumable config. So the
shop floor can re-slice any order item, and finance can re-derive any price.

### 5.3 Money representation

Change every currency column from `Float` to **integer paise** (`Int`), with a
single formatting helper on each side. Do it in Phase 0 while the order table is
still nearly empty — after launch it becomes a data migration with financial risk.

---

## 6. Config truth: making Admin real

The core problem (audit P1-2): the admin `Printer`/`Material` tables and the
engines' own profile registries are unconnected. Full detail lives in
[`PRICING-ENGINE-SPEC.md`](./PRICING-ENGINE-SPEC.md) §4–5; the architectural
commitments are here.

### 6.1 One machine registry, five technologies

`Printer` → **`Machine`**, with a `processId`, because an SLA vat and a DMLS
system occupy the same role but are not "printers" in the FDM sense.

| Column | Purpose |
|---|---|
| `processId` | which technology this machine belongs to |
| `slicerPrinterId` | Tier 2 profile key (FDM machines only) |
| `estimatorProfileKey` | Tier 1 kinematics: speeds, acceleration, min layer time |
| `qualityProfileKey` | which parameter set applies |
| `isAutoSelectable` | eligible for automatic machine selection |
| `powerWatts`, `depreciationPerHour` | split out of the blended `costPerHour` |

`Material` gains `processId`, `slicerMaterialKey`, `wasteFactor`, and the
process-specific physical properties each cost model needs.

**Enforced at write time:** an admin cannot save a Machine or Material whose
profile key does not resolve. `GET /estimator/profiles` returns the available
keys, and the admin form is a validated dropdown rather than free text. A whole
class of silent misconfiguration becomes a form validation error.

### 6.2 Thread `materialKey` through (audit P1-3)

Two call sites, both currently wrong. Now that Tier 2 is the *binding* FDM number,
this is a pricing-correctness bug, not just an accuracy one.

| Call site | Today | Target |
|---|---|---|
| `upload.py` preview slice | hardcoded PLA / 20 % / 0.2 mm | replaced by a Tier 1 estimate with the customer's real parameters — faster and correct |
| `InlinePartCard.tsx` calculate slice | infill/layer/quality ✅, `materialKey` ❌ | the browser stops calling the slicer entirely |

**The backend owns the estimate call.** The frontend sends `fileId + config`; the
backend resolves the material and machine profiles, calls `/estimate`, prices the
result, and persists the `QuoteLine`. One round trip, one source of truth, and the
client cannot get it wrong again.

### 6.3 A more honest cost model

Today `costPerHour` blends machine depreciation, electricity, and overhead into one
number. The open-source [quote engine](https://github.com/Machine-Shop-Suite/3D-Printing-Quote-Engine)
splits these, and shop-floor staff find split numbers far easier to validate:

```
machine_cost = time_h × (depreciation_per_hour + power_kw × electricity_rate
                         + overhead_per_hour)
material_cost = mass_g × (1 + waste_factor) × price_per_gram
labour_cost   = setup_cost / quantity + Σ post_processing_steps
scrap_uplift  = ÷ (1 − scrap_rate)
margin        = (sum above) × margin_percent
```

`PRICING-ENGINE-SPEC.md` §2 generalises this to the eight-term skeleton every
process shares. The existing material-override → machine → process → global
precedence chain is a good design and is extended, not replaced — see §4.1 there
for the full six-level chain.

---

## 7. Reliability & operations

| Concern | Target |
|---|---|
| **Migrations** | `prisma migrate` with a committed `migrations/` directory. One canonical schema file; delete `schema.postgres.prisma` and `dev.db`. Migration runs as a deploy step, gated in CI. |
| **File storage** | Supabase object storage only, no local-disk fallback. Fail loudly if unconfigured. |
| **Long slices** | Job queue + status polling for anything over ~60 s (Phase 3). |
| **Error tracking** | Sentry in all four services; release + request-ID correlation. |
| **Structured logs** | JSON logs with a request ID propagated frontend → backend → slicer/dfm. |
| **Health** | `/health` on every service reporting downstream dependency status; a `/health/deep` that does a trivial slice + DFM run. |
| **Backups** | Automated Postgres backups + a documented, *tested* restore (runbook & tooling in `docs/DATABASE-BACKUP-DISASTER-RECOVERY.md`; live rehearsal pending operator Supabase execution). |
| **Secrets** | No secret ever in `VITE_*`. Everything server-side and injected. |

---

## 8. Frontend architecture

The engine work is solid; the frontend is where the highest-churn risk sits.

1. **Adopt the React Query that is already installed.** All server state moves to
   `useQuery`/`useMutation` with typed keys. Zustand keeps *only* client state
   (current selection, drawer open, theme). This deletes most of the
   store/localStorage/backend three-way sync (P2-4).
2. **Decompose the God components.** Target: no file over ~400 lines.
   - `CustomerHomePage` → `useProjectUpload`, `useFileAnalysis`, `<PartList>`,
     `<ProjectHeader>`, `<ProjectSummaryBar>`
   - `InlinePartCard` → `<PartViewer>`, `<PartConfigurator>` (one component per
     step), `<PartDfmPanel>`, `<PartPriceBlock>`
3. **A generated API client.** FastAPI already emits OpenAPI; generate the TS
   client so request/response drift becomes a compile error rather than a runtime
   `undefined`.
4. **Delete dead components** (P2-2) in the same PR as the decomposition.
5. **Contract tests** on the priced flow (upload → configure → price → order)
   with the network mocked (MSW), so the flow that carries money has coverage.

---

## 9. What explicitly does *not* change

To be unambiguous, because these are good and expensive to rebuild:

- **The CuraEngine slicing pipeline** and its printer/quality/material profile
  precedence order. It keeps producing the authoritative FDM number; only its
  *position* changes — it moves behind the estimator's contract as Tier 2 instead
  of being called directly.
- **The DFM engine's checks and scoring** — 10 checks, weighted categories,
  auto-orient, material thresholds, analysis cache. It moves to its own
  repository; the code inside does not change.
- **The Pricing V2 config layer** (`EngineSetting`, `ProcessParameter`,
  `DfmRule`, `PostProcessingCharge`) and its TTL cache. It is extended, not
  replaced — `PRICING-ENGINE-SPEC.md` §4 adds tables around this core.
- **`process_models.py`'s first-principles per-process cost models.** These are a
  genuinely good foundation and become the basis of the multi-process pricing
  engine. What changes is their *inputs*: real per-layer cross-section data from
  the estimator replaces the `volume ÷ height` average-layer-area approximation.
- **`materials.py`'s `.xml.fdm_material` library** — real Fracktal-authored
  material physics. It becomes a seed source for the admin Material table and
  keeps feeding Tier 2.
- **The Project-based multi-part flow** — this is the right UX and matches how
  customers actually think. It stays.
- **The three-portal split** (Customer / Internal / Admin) and the role model.

> **[Unreconciled conflict, `fix/architecture-beta`, 2026-07-31]** This
> branch already merged Internal + Admin into one role-gated `/dashboard`
> shell (`DashboardLayout.tsx` — admin-only pages carry a nested guard
> inside the same shell rather than a separate portal). That's a direct
> contradiction of this line, not a partial reading of it. This was raised
> with the founder verbally earlier and the verbal answer relayed back was
> to keep the merge and treat this doc's line as not-yet-updated to match —
> flagging here in writing rather than silently deleting your line, since
> "the doc says X, the verbal call was not-X" should be visible to whoever
> reads this next, not just remembered. See `docs/WORKFLOW.md`'s Portal
> Architecture section for the shipped shape.

### 9.1 The one reversed decision

`CLAUDE.md` recorded: *"FDM quotes are slicer-backed — never replace this with
parametric time formulas."* That is now **partially reversed, deliberately**:

- **Still true:** the binding FDM number comes from a real slice.
- **Now also true:** a geometry-derived estimator runs alongside it, serves live
  feedback, covers the four processes no slicer can, and takes over when the
  slicer is unavailable.

The original concern — that parametric equations hallucinate, as Phasio's did —
is addressed by *how* the estimator works, not by avoiding it: cross-section-derived
quantities rather than bulk heuristics, a calibration fit against shop actuals and
against Tier 2 output, an accuracy regression gate in CI, and an engine that
**refuses to quote outside its calibrated envelope** instead of guessing.
