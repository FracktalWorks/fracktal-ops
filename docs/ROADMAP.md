# Fracktal OPS — Development Roadmap & Work Plan

**Date:** 2026-07-30 · **Horizon:** ~6 weeks to launch gate · ~18 weeks to full engine
**Companion docs:** [`AUDIT-2026-07-30.md`](./AUDIT-2026-07-30.md) · [`TARGET-ARCHITECTURE.md`](./TARGET-ARCHITECTURE.md) · [`UX-SPEC.md`](./UX-SPEC.md) · [`ESTIMATION-ENGINE.md`](./ESTIMATION-ENGINE.md) · [`PRICING-ENGINE-SPEC.md`](./PRICING-ENGINE-SPEC.md)

### How this relates to `TEAM-TASKS.md`

`TEAM-TASKS.md` is the **existing tactical backlog** (workstreams A–F) and stays
the day-to-day board. This document is the **phase structure above it** — it says
what must be true before launch and in what order. Where a ticket below already
exists there, it is cross-referenced as `→ TEAM-TASKS X#`. Nothing in
`TEAM-TASKS.md` is discarded; items are absorbed into phases.

### Conventions

- **Ticket ID** `P<phase>-<n>` · **Owner keys:** BE backend · FE frontend ·
  AM DFM/geometry · OPS devops · PM product
- **Estimates** are engineer-days for one engineer, excluding review.
- **Definition of done** (every ticket): code + tests green + verified on the
  running stack + reviewed by one teammate + docs updated if behaviour changed.
- 🔒 = launch blocker. Nothing ships to real customers until every 🔒 is closed.

---

## Phase overview

| Phase | Theme | Duration | Blocker? | Exit criterion |
|---|---|---|---|---|
| **0** | Foundation & safety net | 2 wks | prerequisite | A schema change can be made and deployed safely; a broken PR cannot merge |
| **1** | Trustworthy transactions | 4 wks | 🔒 **launch gate** | A stranger can order and pay, and cannot cheat, and everyone gets told |
| **2** | Estimation & pricing engines | 6 wks | 🔒 partial | FDM is priced from real quantities through fully admin-configurable rules |
| **3** | Processes, ingestion & operations | 6 wks | no | SLA/SLS/MJF/DMLS quotable · STEP accepted · orders produced and measured |
| **4** | Growth | continuous | no | Widget, repair, splitting, CRM depth, fleet integration |

Phases 0→1→2 are sequential. Phase 3 overlaps late Phase 2.

```
Week  1  2  3  4  5  6  7  8  9 10 11 12 13 14 15 16 17 18
P0   ███████
P1         ██████████████
P2                       ██████████████████████
P3                                     ██████████████████████
P4                                                     ██████ →
                        ▲                    ▲
                   launch gate         FDM engine complete
                   review (wk 6)       (both tiers, configurable)
```

**Two engines, distinct from each other and from the DFM service** — the three
specs that define Phase 2 and 3:

| Engine | Owns | Spec |
|---|---|---|
| **Estimation** | how much material, how long — geometry only, no money | [`ESTIMATION-ENGINE.md`](./ESTIMATION-ENGINE.md) |
| **Pricing** | what those quantities cost — money only, no geometry | [`PRICING-ENGINE-SPEC.md`](./PRICING-ENGINE-SPEC.md) |
| **DFM** | is it printable, and in what orientation — **separate repository** | external |

---

## Phase 0 — Foundation & safety net *(2 weeks)*

Cheap, compounding, and it makes every later phase faster. Do not skip it.

### P0-1 · Establish migration discipline — `BE + OPS` · 2 d 🔒
Audit finding P0-6. No migration history exists today.
- [ ] Pick one canonical schema file; delete `schema.postgres.prisma` and `dev.db`
- [ ] Baseline the current production schema as migration `0000_init`
- [ ] Switch from `db push` to `prisma migrate`; commit `prisma/migrations/`
- [ ] Apply the outstanding drift documented in `CLAUDE.md` (Material pricing
      fields, `Quote`/`SystemSettings` removal, V2 config tables) as real
      migrations
- [ ] Migration runs as a deploy step in each `deploy-*.yml`
- **AC:** a fresh database reaches current schema from migrations alone; CI fails
  if `schema.prisma` changes without a migration.

### P0-2 · CI correctness gates — `OPS` · 2 d 🔒 → TEAM-TASKS E2
- [ ] PR job: `npx tsc -b` + `npm run build` + `npm run lint` (frontend)
- [ ] PR job: `uv run python -m unittest` for backend, dfm, slicer-service
- [ ] Branch protection: no merge without green
- **AC:** a PR that breaks types or tests cannot merge.

### P0-3 · Money as integers — `BE` · 2 d
Audit P2-5. Do it now, while `orders` is nearly empty.
- [ ] Migrate every currency column `Float → Int` (paise)
- [ ] Central `formatINR()` / `toPaise()` helpers on both sides
- **AC:** `pricing_engine` tests pass with integer arithmetic; no float currency
  column remains.

### P0-4 · Error tracking & structured logs — `OPS` · 2 d
Audit P2-8.
- [ ] Sentry in all four services, release-tagged
- [ ] Request ID generated at the frontend, propagated through backend → slicer/dfm
- [ ] JSON structured logs; no bare `print()` on customer paths
- **AC:** a deliberately failed slice in staging produces one correlated,
  searchable trace across three services.

### P0-5 · One-command dev environment — `OPS` · 2 d → TEAM-TASKS A3
- [ ] `scripts/dev.sh` brings up all four services + health matrix
- [ ] Committed `.env.example` for every app (3 of 4 exist; frontend's needs the
      full var list)
- [ ] README "Local development" with prerequisites and common failures
- **AC:** a fresh clone reaches a working stack in under 10 minutes;
  `scripts/smoke.py` passes.

### P0-6 · Delete dead code — `FE + BE` · 1 d
Audit P1-1, P2-2.
- [ ] Drop `Job`, `JobItem`, `CartItem` models + any references
- [ ] Delete `MainLayout`, `Sidebar`, `JobItemDrawer`, `PartConfigDrawer`,
      `ConfigSelector`, `StickyCartSummary`
- [ ] Reconcile `PricingConfiguration` vs `EngineSetting` with its author,
      delete the loser → TEAM-TASKS E1
- **AC:** `tsc -b` clean; no orphaned tables; one pricing-config system.

### P0-7 · Adopt React Query — `FE` · 3 d
Audit P2-3, P2-4. It is installed, mounted, and unused.
- [ ] Server state → `useQuery`/`useMutation` with typed keys
- [ ] Zustand keeps client-only state
- [ ] Remove the localStorage↔backend debounce sync in `projectStore`
- **AC:** no `axios` call outside the API layer; project state survives a refresh
  by refetching, not by localStorage.

---

## Phase 1 — Trustworthy transactions *(4 weeks)* 🔒 **the launch gate**

Everything here is an audit P0. This is the phase that lets the business take
money without risk.

### P1-1 · Server-authoritative quotes — `BE` · 5 d 🔒 ⛔ **highest priority**
Audit P0-1. See `TARGET-ARCHITECTURE.md` §3.
- [x] Extend `QuoteLineItem` → `QuoteLine` with geometry/slicer/config/engine
      snapshots, `engineVersion`, `expiresAt`, `consumedByOrderItemId`
- [ ] `/pricing/calculate` persists the row and returns `{ quoteLineId,
      breakdown, expiresAt }`
- [ ] `/pricing/calculate` owns the slicer call server-side (removes the browser's
      direct slicer access)
- [ ] New `POST /api/orders` accepts **only** `quoteLineId + quantity`; recomputes
      every total server-side
- [ ] Reject expired, already-consumed, or non-owned quote lines
- [ ] Remove all price fields from inbound order payloads
- **AC:** a crafted request setting `totalPrice: 1` is rejected; an order's total
  always equals the server's recomputation; a quote can be re-derived from its
  own row 30 days later.
- **Tests:** price-tampering rejection, expiry, double-consumption, re-derivation.

### P1-2 · Identity, sessions & authorization — `BE + FE` · 5 d 🔒
Audit P0-2. See `TARGET-ARCHITECTURE.md` §4.
- [ ] Signed httpOnly anonymous session cookie issued on first upload
- [ ] `ownerRef` on Project / QuoteLine / Order; enforced on every read and write
- [ ] Claim flow: register/login rewrites `anonymousId` rows to `userId`
- [ ] Apply the §4.2 guard matrix to every route
- [ ] Rate limiting on `/files/upload` and `/pricing/calculate`
- [ ] Password reset + email verification (neither exists today)
- **AC:** project/order IDs from another session return 404; guest checkout still
  works end-to-end; registering at checkout inherits the guest's projects.

### P1-3 · Server-side DFM gate — `BE + AM` · 3 d 🔒
Audit P0-3.
- [ ] Order creation reads the persisted DFM verdict from each `QuoteLine`
- [ ] Below threshold → reject with a structured reason the UI can render
- [ ] Internal staff may override with a recorded reason
- [ ] Threshold is an `EngineSetting`, not a constant
- **AC:** an order for a part with DFM 31 is refused via direct API call, with a
  message naming the failing checks.

### P1-4 · Payments & invoicing — `BE + FE` · 6 d 🔒
Audit P0-4.
- [ ] Integrate an Indian gateway (Razorpay recommended: UPI + cards + netbanking)
- [ ] Order → payment intent → webhook → `paid`; idempotent webhook handling
- [ ] Payment failure/retry/abandonment states
- [ ] GST-compliant invoice PDF (GSTIN, HSN, CGST/SGST/IGST split, sequential
      invoice numbers) stored against the order
- [ ] "Pay later" gated on an admin-set account flag
- **AC:** a real sandbox payment moves an order to `paid` and produces a
  compliant invoice; a replayed webhook does not double-credit.

### P1-5 · Notifications — `BE` · 4 d 🔒
Audit P0-5.
- [ ] Transactional email provider + templates: order confirmation, payment
      receipt, quote sent, quote reminder, status change, shipped
- [ ] Internal alerts (email + Slack) on new lead, new order, payment failure
- [ ] "Get Help" → customer acknowledgement with an SLA + internal page
- [ ] Templates and recipients editable in `/admin/settings`
- **AC:** every state change a customer cares about produces exactly one message;
  a lead is visible to a human within 60 seconds.

### P1-6 · Quote lifecycle end-to-end — `BE + FE` · 4 d
- [ ] Wire `QuoteLine.status` `draft → sent → accepted/rejected/expired`
- [ ] Internal "Send to customer" emails a link to `/quote/:id`
- [ ] Customer accept → order; reject → captures reason, routes to team
- [ ] Margin override in the quote builder requires a reason and is audited
      (`UX-SPEC.md` §2.4)
- **AC:** a quote sent from the internal portal can be accepted by the customer
  and becomes a payable order without staff involvement.

### P1-7 · File storage hardening — `BE + OPS` · 2 d 🔒
- [ ] Object storage only; remove the local-disk fallback (ephemeral on Railway)
- [ ] Signed, expiring download URLs; no public bucket listing
- [ ] Server-side type/size validation and a mesh-integrity sanity check
- **AC:** uploads survive a redeploy; a raw storage URL without a signature 403s.

### P1-8 · Customer-flow test coverage — `FE + BE` · 4 d → TEAM-TASKS E4
Audit P2-6.
- [ ] Vitest + RTL + MSW; cover upload → configure → price → order
- [ ] DB-backed route tests for pricing, orders, projects, auth
- [ ] One Playwright E2E of the full journey against the running stack
- **AC:** the money path has automated coverage; E2E runs in CI nightly.

**Phase 1 exit review (end of week 6):** walk the full journey as a stranger on a
clean browser — upload, configure, price, attempt to tamper, pay, receive email,
see the order. Every 🔒 closed.

---

## Phase 2 — Estimation & pricing engines *(6 weeks)*

The two engines that decide what a part costs, plus the admin surface that
configures them. **FDM only in this phase** — other technologies reuse the same
machinery in Phase 3.

### P2-1 · Estimator service — geometry & layer profile — `BE + AM` · 5 d 🔒
`ESTIMATION-ENGINE.md` §2–3.1, tickets E1–E2.
- [ ] `apps/estimator` scaffold with the `/estimate` contract; result cache keyed
      on geometry hash + parameters + source
- [ ] Layer profile: cross-sections via `mesh_multiplane`, per-layer area,
      perimeter, island and hole counts
- [ ] Adaptive sampling with refinement at abrupt section changes; `fast` and
      `exact` modes
- **AC:** a 100k-triangle mesh profiles in under 500 ms in fast mode; area and
  perimeter match exact mode within 2 %.

### P2-2 · FDM estimation model — `BE + AM` · 8 d 🔒
Tickets E3–E5. **The critical path of this phase.**
- [ ] Feature decomposition: wall, skin, infill line lengths per layer
- [ ] Extruded volume + mass, with the 100 %-infill self-check against mesh volume
- [ ] Time model: acceleration de-rating, travel, per-layer overhead, and the
      **minimum-layer-time cooling floor**
- [ ] Support volume by ray-cast overhang projection, with the 3 mm self-bridging
      exclusion
- **AC:** volume within 5 % of a slicer's on every corpus part; time within 20 %
  uncalibrated.

### P2-3 · Validation corpus & accuracy gate — `AM` · 3 d 🔒
Ticket E6. `ESTIMATION-ENGINE.md` §7.
- [ ] ~30 reference parts covering thin-wall, solid, tall-thin, lattice, overhang,
      many-island, tiny, near-build-volume and organic meshes
- [ ] Ground truth from shop actuals where available, Tier 2 slices otherwise
- [ ] `test_estimator_corpus.py` fails CI when any part leaves its tolerance band
- **AC:** accuracy is a measured, enforced number — not a claim.

### P2-4 · Slicer as Tier 2 behind the shared contract — `BE` · 3 d 🔒
Ticket E11. `ESTIMATION-ENGINE.md` §1.0, §6. **The slicer stays** — it becomes the
authoritative FDM number, reached only through `/estimate`.
- [ ] `apps/slicer-service` served behind `/estimate` with `backend=slicer`,
      returning the identical response shape
- [ ] `auto` mode: Tier 2 for FDM when healthy, automatic fallback to Tier 1 with
      lowered confidence and a review flag on failure or timeout
- [ ] Frontend stops calling the slicer directly; every Tier 2 run is logged as a
      Tier 1 calibration sample
- **AC:** killing the slicer degrades quotes to estimates and never breaks
  quoting; the response shape is byte-compatible across both tiers.

### P2-5 · Carried-over slicer correctness fixes — `BE + AM` · 3 d 🔒
Ticket E12. Audit P1-3. Now that Tier 2 *is* the binding number, these become
pricing-correctness bugs rather than accuracy bugs.
- [ ] Send `materialKey` on every slice — today every quote runs PLA thermals
- [ ] Native quality profiles for the 8 Julia variants borrowing `julia_extended`
      → TEAM-TASKS B4/#20
- [ ] Drop the hardcoded 20 % / 0.2 mm upload preview; that job moves to Tier 1
- **AC:** the same part quoted as PLA vs CF-Nylon returns materially different
  print times.

### P2-6 · Calibration layer & confidence — `BE` · 2 d
Ticket E7. `ESTIMATION-ENGINE.md` §3.6.
- [ ] `MachineMaterialCalibration` with least-squares fit from `JobActual` and
      from Tier 2 comparison samples
- [ ] `confidence.level` — uncalibrated / calibrated / extrapolating / measured
- [ ] Envelope check: parts outside the fitted range are flagged, not extrapolated
- **AC:** an out-of-envelope part routes to a human instead of returning a
  confident wrong number.

### P2-7 · Pricing config schema & resolution chain — `BE` · 5 d 🔒
`PRICING-ENGINE-SPEC.md` §4, tickets PE1–PE2.
- [ ] `Printer` → `Machine` with `processId`; add `ParameterSet`,
      `PostProcessingStep`, `MachineMaterial`, `CustomerPricingAgreement`,
      `EngineConfigAudit`
- [ ] Six-level resolution: quote override → customer → material → machine →
      process → global, first non-null wins
- [ ] `resolvedFrom` provenance recorded on every cost term
- [ ] Delete `PricingConfiguration` after reconciliation → TEAM-TASKS E1
- **AC:** every number in a breakdown names the config level it came from.

### P2-8 · Universal cost skeleton + FDM model — `BE` · 6 d 🔒
`PRICING-ENGINE-SPEC.md` §2–3.1, tickets PE3–PE4.
- [ ] Eight-term skeleton: material, support, machine, consumables, setup,
      post-processing, overhead, scrap
- [ ] Machine rate split into depreciation + power × electricity + overhead
- [ ] All money in integer paise
- [ ] Persists the `QuoteLine` with a full input + config snapshot
- **AC:** the FDM worked example in `PRICING-ENGINE-SPEC.md` §4.4 reproduces exactly;
  changing any one config row moves the price in the expected direction.

### P2-9 · DFM gate, confidence routing & human hand-off — `BE + FE` · 3 d 🔒
`PRICING-ENGINE-SPEC.md` §6. Absorbs the old DFM-rules ticket → TEAM-TASKS C2.
- [ ] Consume the external DFM service's contract; estimate in its recommended
      orientation and record that orientation on the quote
- [ ] Gate: block / auto-price / price-with-warning / route-to-human, thresholds
      per process
- [ ] `DfmRule` actions evaluated — `pass | warn | surcharge | consult | block`;
      surcharges appear as named line items
- [ ] Hand-off offers chat, call and email with an SLA; the lead reaches internal
      staff pre-populated in the quote builder
- **AC:** a DFM-31 part cannot be auto-priced via a direct API call; the same part
  produces a lead a human sees within 60 seconds.

### P2-10 · Extract the DFM engine to its own repository — `AM + OPS` · 3 d
- [ ] Move `apps/dfm` to its own repo with an independent release cycle
- [ ] Freeze and version the score/orientation/flags contract
      (`ESTIMATION-ENGINE.md` §5.1); consumer-side contract tests in this repo
- [ ] Keep the public `/dfm-check` tool and its rate limiting with the service
- [ ] Record `dfmVersion` on every `QuoteLine`
- **AC:** the DFM repo releases independently; a contract change fails this
  repo's CI before it reaches production.

### P2-11 · Auto machine selection — `BE + FE` · 3 d → TEAM-TASKS #21
- [ ] Cheapest available machine whose build volume fits the oriented bbox and
      which is certified for the chosen material
- [ ] Oversize → flag for splitting (P3-8)
- [ ] Internal override allowed; customer flow is auto-only
- **AC:** a 350 mm part is never quoted on a 280 mm machine.

### P2-12 · Admin pricing console — `FE` · 8 d
`PRICING-ENGINE-SPEC.md` §5, tickets PE6–PE8.
- [ ] Global tab, plus one tab per technology generated from `ProcessParameter`
      rows — so a sixth technology is a data migration, not a frontend project
- [ ] Per technology: parameters, machines, materials, parameter sets,
      post-processing, DFM gate
- [ ] Every field shows unit, valid range and a plain-language explanation
- [ ] Staged edits with one atomic Save; **impact preview** (sample part
      re-price + 30-day backtest); audit log with one-click revert
- **AC:** changing margin shows the price delta before saving, and the change is
  attributable to a person afterwards.

**Phase 2 exit review:** an admin changes a machine rate; the next FDM quote
reflects it without a restart; the breakdown names which config level supplied
every term; and killing the slicer degrades to estimates rather than failing.

---

## Phase 3 — Processes, ingestion & operations *(6 weeks)*

Broadens the engine across technologies, accepts the files customers actually
send, and turns a quoting tool into a business system. This is where Fracktal's
ownership of the Julia fleet becomes an advantage no competitor can copy.

### P3-0 · SLA, DLP, SLS, MJF, DMLS — the volume path — `BE + FE` · 13 d
Estimator ticket B3-0, pricing tickets B3-1…B3-3b.
**These processes are quoted from volume, not from slicing.** The estimator
returns part volume, bounding-box volume, height and surface area; the pricing
engine applies admin-set rates (₹/cc for material, ₹/cc of bounding box for
chamber occupancy, and machine time derived as
`layers × ₹/layer-time + cc × s/cc`).
- [ ] Shared volume estimator — four quantities, no layer profile, sub-100 ms
- [ ] Shared volume cost model with `costingMode` and `costBasis` so machine cost
      cannot be double-counted against a blended ₹/cc rate
- [ ] Per-process parameterisation as **config rows, not code branches**
- [ ] Powder-bed packing, quantity build-rounding, and the project-level batch pass
- [ ] DMLS: metal support, hours of manual removal, argon, plate, stress relief
- [ ] Build-economics view in the internal portal
- [ ] Per-process go-live checklist; **DMLS ships quote-on-request**
- **AC:** the SLS worked example in `PRICING-ENGINE-SPEC.md` §4.5 reproduces
  exactly; a hollow part prices its chamber occupancy above its material cost; no
  technology can be published to customers until its checklist passes.

### P3-8 · STEP / IGES ingestion — `AM + BE` · 8 d
`ESTIMATION-ENGINE.md` §9.1. Today these are accepted and never analysed — every
serious B2B customer sends STEP.
- [ ] CAD kernel (OpenCascade) in its own container; STEP first, IGES after
- [ ] Exact B-rep volume, area, bbox; explicit units (kills the mm/inch ambiguity)
- [ ] Controlled-deviation tessellation feeding both estimator tiers
- [ ] Assembly tree → one upload becomes N project parts with quantities
- [ ] IGES surface stitching, degrading to tessellation with a warning on failure
- **AC:** a STEP assembly uploads, splits into parts, and each is quoted with
  exact geometry.

### P3-1 · Canonical order model — `BE` · 4 d
Audit P1-1.
- [ ] `OrderItem` references `quoteLineId`; drop the denormalized display strings
- [ ] Re-slice and re-price any order item from its own record
- [ ] `[Reorder]` in the customer portal
- **AC:** any historical order item can be re-sliced without the original upload
  session.

### P3-2 · Production board — `BE + FE` · 6 d
`UX-SPEC.md` §2.5. Audit P1-5.
- [ ] `ProductionJob` (order item → printer, state, scheduled/started/finished)
- [ ] Kanban: queued → assigned → printing → post-processing → QC → ready
- [ ] Machine assignment validates build volume and material capability
- [ ] Per-machine queue, utilisation, availability toggle
- **AC:** an operator runs a full day from the board without a spreadsheet.

### P3-3 · Actuals capture & calibration report — `BE + FE` · 4 d → TEAM-TASKS D1
The feedback loop. Without it, pricing accuracy is unmeasurable forever.
- [ ] `JobActual`: actual print time, mass, failures, rework, operator notes
- [ ] Quoted-vs-actual report by material, process, machine, part size
- [ ] Flag systematic over/under-quoting to Admin
- **AC:** after 50 jobs, the report identifies which material's estimates are
  worst — and by how much.

### P3-4 · CRM — `BE + FE` · 6 d
Audit P1-6.
- [ ] `Contact`, `Note`, `Activity` on `Customer`; company accounts
- [ ] Lead pipeline: new → contacted → quoted → won/lost, with reasons
- [ ] Customer 360: orders, quotes, LTV, payment behaviour
- [ ] Per-customer pricing agreements (discount %, custom margin, credit terms)
- **AC:** an internal user sees a customer's full history before quoting them,
  and an agreed discount applies automatically.

### P3-5 · Async job runner — `BE + OPS` · 4 d
- [ ] Queue slices/DFM runs exceeding the request budget; poll or SSE for result
- [ ] Slice-result cache keyed by geometry hash + config → TEAM-TASKS B1
- **AC:** a 200 MB STEP assembly quotes without an HTTP timeout; an unchanged
  re-quote is instant.

### P3-6 · Part splitting — `BE + FE` · 7 d → TEAM-TASKS C1
`ESTIMATION-ENGINE.md` §9.3. Two cases sharing machinery. Needs P2-11.
- [ ] **Multi-body files:** detect disconnected shells; offer "split into N parts",
      each becoming its own project item with its own quote *(2 d)*
- [ ] **Oversize parts:** detect against the largest eligible machine; propose a
      split plan — axis-aligned cuts in v1, with a manual override in the internal
      portal, since seam placement is still a judgement call *(5 d)*
- [ ] Price as Σ sections + a joining charge per seam from `PostProcessingCharge`
- **AC:** an oversize part is quoted as N sections plus joining rather than
  rejected; a 3-body STEP upload becomes 3 quoted items.

### P3-9 · Mesh repair — `AM + FE` · 8 d
`ESTIMATION-ENGINE.md` §9.2. Converts today's DFM rejections into orders.
- [ ] Repairs: hole filling, normal re-orientation, degenerate/duplicate face
      removal, self-intersection fix by voxel remesh, shell selection
- [ ] **Offered, never silent** — before/after score, volume delta and a 3D diff;
      the customer chooses
- [ ] Repair writes a **new file with its own geometry hash**; the quote
      references the repaired file so the shop floor prints what was priced
- [ ] Re-run DFM after repair; a volume change beyond a threshold routes to a
      human rather than auto-accepting
- **AC:** a non-manifold STL that is unquotable today can be repaired, re-scored
  and quoted, with the customer having seen exactly what changed.

### P3-7 · Component decomposition — `FE` · 5 d
Audit P2-1. Do it *with* Phase 3 UI work, not as a standalone refactor.
- [ ] `CustomerHomePage` and `InlinePartCard` split per
      `TARGET-ARCHITECTURE.md` §8.2; no file over ~400 lines
- [ ] Generated TypeScript client from FastAPI's OpenAPI schema
- **AC:** `tsc -b` clean; no behaviour change; the priced flow's tests still pass.

---

## Phase 4 — Growth *(continuous)*

Ordered by expected commercial return; re-prioritise with real customer data.

| # | Item | Owner | Est | Why |
|---|---|---|---|---|
| P4-1 | **Embeddable quote widget** — iframe/script for customer sites | FE+BE | 5 d | DigiFabster's main distribution channel; direct lead source |
| P4-2 | **Per-process DFM rules** (SLA/SLS/MJF/DMLS) — in the DFM repo | AM | 5 d | → TEAM-TASKS D3 / backlog #8, #23; each process has different min-wall and clearance limits |
| P4-3 | **Split-plan optimiser** — non-axis-aligned cuts, registration features | AM | 6 d | Upgrades P3-6's v1 manual cuts once real usage shows what customers split |
| P4-4 | **Customer accounts & teams** — shared projects, POs, approval flows | BE+FE | 6 d | Required for enterprise accounts |
| P4-5 | **Fleet integration** — dispatch to Julia machines, live progress, auto-actuals | BE+OPS | 10 d | The moat: quote → schedule → print → actuals, closed loop, self-calibrating |
| P4-6 | **Analytics** — conversion funnel, quote-to-order rate, margin by segment | BE+FE | 5 d | Tells you which of P4-1…P4-5 to do next |
| P4-7 | **Process calibration** — tune SLA/SLS/MJF/DMLS params to real shop costs | AM+finance | 3 d | → TEAM-TASKS D2; those numbers are engineering estimates today, and DMLS stays quote-on-request until this lands |
| P4-8 | **Multi-material / multi-extruder FDM** | BE+AM | 4 d | Per-extruder volumes and tool-change time; deferred until single-extruder FDM is calibrated |

---

## Team allocation

Assuming 4 engineers + PM.

| Phase | BE | FE | AM (geometry/DFM) | OPS |
|---|---|---|---|---|
| 0 | migrations, dead code | React Query, dead code | — | CI, dev env, Sentry |
| 1 | **quotes, auth, payments, notifications** | checkout, quote UX, tests | DFM gate | storage, deploy |
| 2 | pricing config + cost skeleton, Tier 2 wiring | **admin pricing console** | **estimator: layer profile, FDM model, corpus** | DFM repo split, estimator deploy |
| 3 | per-process cost models, order model, CRM | boards, CRM UI, build economics | **STEP ingestion, repair, splitting** | job runner |

**Two critical paths, in different phases:**

- **Phase 1 → backend.** P1-1 (server-authoritative quotes) blocks everything else
  in the phase. Start it on day one and pair on it.
- **Phase 2 → geometry.** P2-2 (the FDM estimation model) is 8 days of focused
  geometry work that P2-3 and P2-6 both depend on, and it is the one task that
  cannot be parallelised away. If the AM engineer is also finishing the DFM repo
  split, that is a genuine conflict — sequence the repo split *after* the FDM
  model, or give it to OPS.

---

## Risks

| Risk | Impact | Mitigation |
|---|---|---|
| Phase 1 rework touches the money path late | High | Do P1-1 first; freeze the order payload contract in week 1 |
| Migration baseline mismatches production | High | Dump and diff production schema before baselining; rehearse on a restored copy |
| Payment gateway approval delay (Indian KYC) | Medium | Start the merchant application in **week 1** of Phase 0 — it is paperwork-bound, not engineering-bound |
| Quality profiles need shop-floor time | Medium | Book machine time for P2-5 early; it is elapsed-time-bound, not effort-bound |
| Two 1400-line components block parallel FE work | Medium | Decompose in Phase 3 alongside feature work, not as a big-bang refactor |
| Process params are engineering estimates, not shop costs | Medium | Keep non-FDM processes **not Live** until P4-7 calibration; gate on the go-live checklist |
| **Tier 1 estimator never reaches acceptable FDM accuracy** | Medium | Contained by design — Tier 2 (the slicer) stays the binding FDM number, so a weak Tier 1 costs live-preview quality, not correctness. The corpus gate (P2-3) surfaces any shortfall immediately rather than in production. |
| **Non-FDM processes have no Tier 2 to fall back on** | High | SLA/SLS/MJF/DMLS ride on Tier 1 alone. Ship each as *quote-on-request* until it has ≥10 calibration samples. **DMLS ships quote-on-request regardless** — a wrong metal quote costs lakhs. |
| CAD kernel (OpenCascade) is a heavy native dependency | Medium | Its own container, exactly like the slicer. Tessellation deviation is an admin setting, not a constant. IGES degrades to surface tessellation with a warning rather than failing the upload. |
| Repair silently changes design intent | Medium | Repair is opt-in with a visible before/after diff, writes a new geometry hash, re-runs DFM, and routes volume changes beyond a threshold to a human |

---

## Launch checklist

Before the first real customer transacts:

- [ ] Every 🔒 ticket in Phases 1 and 2 closed
- [ ] Price tampering rejected (verified by an actual crafted request)
- [ ] Cross-session data access returns 404 (verified)
- [ ] Payment sandbox → production switch tested, webhook idempotency verified
- [ ] GST invoice reviewed and signed off by an accountant
- [ ] Every customer-facing email triggered and read on a real device
- [ ] Database backup taken **and a restore rehearsed** (Cloud SQL: point-in-time recovery and deletion protection are on since 2026-09-28. Procedure in `docs/DATABASE-BACKUP-DISASTER-RECOVERY.md`, verification tooling in `apps/backend/scripts/verify_db_restore.py`. Still pending: the first restore rehearsal, run by a person per that runbook's §5 "Restore rehearsal" and logged there, #206)
- [ ] Sentry receiving events from all four services in production
- [ ] Load test: 20 concurrent slices without timeouts or a pinned worker pool
- [ ] Rollback procedure written and rehearsed
- [ ] `scripts/smoke.py` green against production
