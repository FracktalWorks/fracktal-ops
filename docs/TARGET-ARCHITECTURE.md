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
                         │  auth · quotes · orders      │
                         │  pricing · config · CRM      │
                         └──┬─────────┬─────────┬───────┘
                            │         │         │
            ┌───────────────▼──┐  ┌───▼──────┐  │  ┌────────────────────┐
            │ apps/slicer-svc  │  │ apps/dfm │  │  │ Postgres (Supabase)│
            │  CuraEngine      │  │ trimesh  │  │  │  + object storage  │
            └──────────────────┘  └──────────┘  │  └────────────────────┘
                                                │
                                   ┌────────────▼──────────────┐
                                   │  payment gw · email · SMS │
                                   └───────────────────────────┘
```

**Changes from today**

- `apps/dfm` and `apps/slicer-service` become **strictly internal** (called only
  by `apps/backend`), except the deliberately public `/dfm-check` tool, which
  keeps its own rate limit. The browser no longer calls the slicer directly —
  today `lib/api.ts` does, via `VITE_SLICER_API`.
- Add a **job runner** (Phase 3) for slices that exceed the request budget:
  enqueue → poll/SSE → result. Large STEP assemblies will not fit in a 300 s HTTP
  call.
- Add **object storage as the only file location.** Today `upload.py` writes to
  Supabase when configured and falls back to local disk — on Railway that
  filesystem is ephemeral, so uploads silently vanish between deploys.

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

`QuoteLineItem` already exists and already carries most of these columns
(`printTimeSeconds`, `materialCost`, `machineTimeCost`, `calculatedPrice`,
`status`). The work is:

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

The core problem (P1-2): the admin `Printer`/`Material` tables and the slicer's
own profile files are two unconnected registries.

### 6.1 Bind the registries

Add to `Printer`:

| Column | Purpose |
|---|---|
| `slicerPrinterId` | the profile slicer-service actually loads (`julia_basic`, …) |
| `qualityProfileKey` | which quality profile set applies |
| `isAutoSelectable` | eligible for automatic machine selection |
| `powerWatts` | for the electricity cost term (§6.3) |
| `depreciationPerHour` | split out of the blended `costPerHour` |

Add to `Material`:

| Column | Purpose |
|---|---|
| `slicerMaterialKey` | the `.xml.fdm_material` profile key |
| `processFamily` | which process this material belongs to |
| `wasteFactor` | purge/prime/failure allowance |

Then enforce at write time: **an admin cannot save a Material/Printer whose
slicer key does not resolve in slicer-service.** Add
`GET /slicer/profiles` returning available printer and material keys, and make the
admin form a dropdown backed by it rather than a free-text field. This turns a
whole class of silent misconfiguration into a form validation error.

### 6.2 Thread `materialKey` through (P1-3)

Two call sites, both currently wrong:

| Call site | Today | Target |
|---|---|---|
| `upload.py` preview slice | hardcoded PLA / 20 % / 0.2 mm | either send real config, or **stop pricing on it** and label it "estimate" in the UI |
| `InlinePartCard.tsx` calculate slice | infill/layer/quality ✅, `materialKey` ❌ | resolve `Material.slicerMaterialKey` and send it |

Backend-side, `/pricing/calculate` should own the slice call entirely, so the
browser cannot get this wrong again — the frontend sends `fileId + config`, the
backend calls the slicer with the resolved material key, prices it, and persists
the `QuoteLine`. **One round trip, one source of truth, no client-held secrets.**

### 6.3 A more honest cost model

Today `costPerHour` blends machine depreciation, electricity, and overhead into one
number. The open-source [quote engine](https://github.com/Machine-Shop-Suite/3D-Printing-Quote-Engine)
splits these, and shop-floor staff find split numbers far easier to validate:

```
machine_cost = time_h × (depreciation_per_hour + power_kw × electricity_rate)
material_cost = mass_g × (1 + waste_factor) × price_per_gram
labour_cost   = setup_minutes × labour_rate + post_processing_charges
overhead      = overhead_per_hour × time_h
margin        = (sum above) × margin_percent
```

Every term already has, or gets, an `EngineSetting` row. Keep the existing
material-override → printer → global precedence chain — it is a good design.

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
| **Backups** | Automated Postgres backups + a documented, *tested* restore. |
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
  precedence order.
- **The DFM engine** — 10 checks, weighted category scoring, auto-orient,
  material thresholds, analysis cache.
- **The Pricing V2 config layer** (`EngineSetting`, `ProcessParameter`,
  `DfmRule`, `PostProcessingCharge`) and its TTL cache.
- **`process_models.py`** first-principles cost models per process family.
- **The Project-based multi-part flow** — this is the right UX and matches how
  customers actually think. It stays.
- **The three-portal split** (Customer / Internal / Admin) and the role model.
