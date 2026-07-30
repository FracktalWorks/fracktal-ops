# Fracktal OPS — Development Roadmap & Work Plan

**Date:** 2026-07-30 · **Horizon:** ~14 weeks to commercial launch, then continuous
**Companion docs:** [`AUDIT-2026-07-30.md`](./AUDIT-2026-07-30.md) · [`TARGET-ARCHITECTURE.md`](./TARGET-ARCHITECTURE.md) · [`UX-SPEC.md`](./UX-SPEC.md)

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
| **2** | Config truth & quote accuracy | 3 wks | 🔒 partial | What Admin configures is what the machine runs and what the customer is charged |
| **3** | Operations & CRM | 5 wks | no | An order can be produced, tracked, and measured against its quote |
| **4** | Growth | continuous | no | Widget, STEP, auto-repair, per-customer pricing |

Phases 0→1→2 are sequential. Phase 3 can start in parallel with late Phase 2.

```
Week  1  2  3  4  5  6  7  8  9 10 11 12 13 14
P0   ███████
P1         ██████████████
P2                       ███████████
P3                             ██████████████████
P4                                         ██████ →
                        ▲                        ▲
                   launch gate            beta customers
                   review (wk 6)          onboarded
```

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
- [ ] Extend `QuoteLineItem` → `QuoteLine` with geometry/slicer/config/engine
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

## Phase 2 — Config truth & quote accuracy *(3 weeks)*

Makes the admin panel real and the quotes honest.

### P2-1 · Bind Admin config to the slicer — `BE + FE` · 4 d 🔒
Audit P1-2. See `TARGET-ARCHITECTURE.md` §6.1.
- [ ] `GET /api/slicer/profiles` → available printer + material keys
- [ ] `Printer.slicerPrinterId`, `qualityProfileKey`, `isAutoSelectable`,
      `powerWatts`, `depreciationPerHour`
- [ ] `Material.slicerMaterialKey`, `processFamily`, `wasteFactor`
- [ ] Admin forms use validated dropdowns; saving an unresolvable key is refused
- **AC:** it is impossible to save a Material or Printer the slicer cannot load.

### P2-2 · Thread `materialKey` through — `BE + FE` · 3 d 🔒
Audit P1-3 → TEAM-TASKS #22.
- [ ] `/pricing/calculate` resolves `Material.slicerMaterialKey` and passes it
- [ ] `upload.py` preview either sends real config or is labelled "estimate" and
      not used for pricing
- [ ] `InlinePartCard` DFM call passes `materialKey` for per-material thresholds
- **AC:** slicing the same part as PLA vs CF-Nylon yields materially different
  print times, and the quote reflects it.

### P2-3 · Split cost model — `BE + PM` · 3 d
`TARGET-ARCHITECTURE.md` §6.3.
- [ ] Split blended `costPerHour` into depreciation + electricity + overhead
- [ ] Add `electricity_rate`, `overhead_per_hour` as `EngineSetting`s
- [ ] Material waste factor applied to mass
- **AC:** the breakdown shows five distinct cost terms; shop staff can validate
  each against a real bill.

### P2-4 · Admin pricing console UX — `FE` · 4 d
`UX-SPEC.md` §3.2.
- [ ] Surface `unit`/`min`/`max`/`description` on every setting
- [ ] Staged edits with one atomic Save (replaces per-field PATCH)
- [ ] **Impact preview**: re-price a sample part + 30-day backtest before saving
- [ ] Audit log page with old → new and one-click revert
- **AC:** changing margin shows the resulting price delta before it is saved, and
  the change is attributable afterwards.

### P2-5 · Auto machine selection — `BE + FE` · 3 d → TEAM-TASKS #21
- [ ] Pick the cheapest available printer whose build volume fits the part bbox
      and which supports the material
- [ ] Oversize → flag for splitting (feeds Phase 3)
- [ ] Internal portal may override; customer flow is auto-only
- **AC:** a 350 mm part is not quoted on a 280 mm machine.

### P2-6 · DFM rules & charges evaluation — `BE + FE` · 4 d → TEAM-TASKS C2
`DfmRule` and `PostProcessingCharge` rows are stored but never evaluated.
- [ ] `dfm_policy.py` wired into `/pricing/calculate`
- [ ] Actions applied: `pass | warn | surcharge | consult | block`
- [ ] Surcharges appear as named line items in the breakdown
- [ ] Deterministic resolution for duplicate material-agnostic rows
      (`schema.prisma:112-118`)
- **AC:** a thin-walled part gets its configured surcharge, shown by name to the
  customer.

### P2-7 · Native quality profiles — `AM + shop floor` · ~1 wk elapsed → TEAM-TASKS B4/#20
- [ ] Author real profiles for the 8 Julia variants currently borrowing
      `julia_extended`
- **AC:** each variant slices with its own speeds; predicted vs actual print time
  within 10 % on a calibration set.

---

## Phase 3 — Operations & CRM *(5 weeks)*

Turns a quoting tool into the business system. This is where Fracktal's ownership
of the Julia fleet becomes a structural advantage no competitor can copy.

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

### P3-6 · Machine-fit & split plan — `BE` · 3 d → TEAM-TASKS C1
- [ ] Detect oversize parts; propose a split plan with seam count
- [ ] Apply the joining charge from `PostProcessingCharge`
- **AC:** an oversize part is quoted as N sections plus joining, not rejected.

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
| P4-2 | **STEP/IGES analysis** — accepted today but never analysed (`upload.py:64` is `.stl`-only) | AM | 8 d | Every serious B2B customer sends STEP |
| P4-3 | **Per-process DFM rules** (SLS/SLA/MJF) | AM | 5 d | → TEAM-TASKS D3 / backlog #8, #23 |
| P4-4 | **CAD auto-repair** — hole filling, normal fixing, non-manifold repair | AM | 8 d | Converts today's DFM rejections into orders |
| P4-5 | **Customer accounts & teams** — shared projects, POs, approval flows | BE+FE | 6 d | Required for enterprise accounts |
| P4-6 | **Fleet integration** — dispatch G-code to Julia machines, live progress | BE+OPS | 10 d | The moat: quote → schedule → print → actuals, closed loop |
| P4-7 | **Analytics** — conversion funnel, quote-to-order rate, margin by segment | BE+FE | 5 d | Tells you which of P4-1…P4-6 to do next |
| P4-8 | **Process calibration** — tune seeded SLA/SLS/MJF params to real costs | AM+finance | 3 d | → TEAM-TASKS D2; those numbers are engineering estimates today |

---

## Team allocation

Assuming 4 engineers + PM.

| Phase | BE | FE | AM (DFM/geometry) | OPS |
|---|---|---|---|---|
| 0 | migrations, dead code | React Query, dead code | — | CI, dev env, Sentry |
| 1 | **quotes, auth, payments, notifications** | checkout, quote UX, tests | DFM gate | storage, deploy |
| 2 | config binding, materialKey, rules | admin console | quality profiles | — |
| 3 | order model, production, CRM | boards, CRM UI, decomposition | actuals analysis | job runner |

**Critical path runs through backend in Phase 1.** If one thing slips, it is
P1-1 (server-authoritative quotes) — everything else in the phase depends on the
`QuoteLine` record existing. Start it on day one and pair on it.

---

## Risks

| Risk | Impact | Mitigation |
|---|---|---|
| Phase 1 rework touches the money path late | High | Do P1-1 first; freeze the order payload contract in week 1 |
| Migration baseline mismatches production | High | Dump and diff production schema before baselining; rehearse on a restored copy |
| Payment gateway approval delay (Indian KYC) | Medium | Start the merchant application in **week 1** of Phase 0 — it is paperwork-bound, not engineering-bound |
| Quality profiles need shop-floor time | Medium | Book machine time for P2-7 early; it is elapsed-time-bound, not effort-bound |
| Two 1400-line components block parallel FE work | Medium | Decompose in Phase 3 alongside feature work, not as a big-bang refactor |
| Process params are engineering estimates, not shop costs | Medium | Keep non-FDM processes **not Live** until P4-8 calibration; gate on the §3.5 checklist |

---

## Launch checklist

Before the first real customer transacts:

- [ ] Every 🔒 ticket in Phases 1 and 2 closed
- [ ] Price tampering rejected (verified by an actual crafted request)
- [ ] Cross-session data access returns 404 (verified)
- [ ] Payment sandbox → production switch tested, webhook idempotency verified
- [ ] GST invoice reviewed and signed off by an accountant
- [ ] Every customer-facing email triggered and read on a real device
- [ ] Database backup taken **and a restore rehearsed**
- [ ] Sentry receiving events from all four services in production
- [ ] Load test: 20 concurrent slices without timeouts or a pinned worker pool
- [ ] Rollback procedure written and rehearsed
- [ ] `scripts/smoke.py` green against production
