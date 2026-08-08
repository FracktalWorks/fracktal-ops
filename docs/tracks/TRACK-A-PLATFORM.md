# Track A — Platform & Commerce

**You own:** identity, the quote-as-a-record, orders, payments, notifications,
storage, the database schema, and CI.
**One-line mission:** make it impossible to take money incorrectly.

> **Agent prompt:** read `docs/START-HERE.md`, then this file. Work the next
> unchecked ticket in order. Read every contract under *Contracts I consume*
> before writing code. Never edit paths outside *Paths I own*.

---

## Paths I own

```
apps/backend/prisma/**              ← EXCLUSIVELY. Rule R1.
apps/backend/app/api/**             routes, auth, core
apps/backend/main.py
.github/workflows/**
scripts/**
```

## Paths I must not edit

```
apps/backend/app/services/**        ← Track B
apps/estimator/**, apps/slicer-service/**  ← Track B
apps/frontend/**                    ← Track C
```

## Contracts

**I produce:** [`orders.md`](../contracts/orders.md) ·
[`admin-config.md`](../contracts/admin-config.md) (routes and audit) ·
[`pricing-quote.md`](../contracts/pricing-quote.md) (the route half)

**I consume:** [`estimate.md`](../contracts/estimate.md) ·
[`dfm.md`](../contracts/dfm.md) ·
`price_quote_line()` from Track B

**My fakes:** `apps/backend/tests/fakes/fake_estimator.py` — canned responses
keyed by geometry hash. Build the entire quote route against it; swap at a Friday
checkpoint.

---

## Tickets, in order

### Phase 0 — foundation *(weeks 1–2)*

- [ ] **A0-1 · Migration discipline** · 2 d 🔒
  Pick one canonical schema; delete `schema.postgres.prisma` and `dev.db`.
  Baseline production as `0000_init`. Switch `db push` → `prisma migrate`, commit
  `prisma/migrations/`. Apply the drift recorded in `CLAUDE.md`. Migrations run as
  a deploy step.
  **AC:** a fresh DB reaches current schema from migrations alone; CI fails if
  `schema.prisma` changes without a migration.
  ⚠️ **Dump and diff the production schema before baselining** — a mismatch here
  drops columns on first deploy.

- [ ] **A0-2 · CI correctness gates** · 2 d 🔒
  PR jobs: `npx tsc -b`, `npm run build`, `npm run lint`, and `unittest` for every
  Python app. Branch protection: no merge without green.
  **AC:** a PR that breaks types or tests cannot merge.

- [ ] **A0-3 · Money as integer paise** · 2 d
  Every currency column `Float → Int`. Central `toPaise()`/`formatINR()`.
  **Rounding policy: compute at full precision, round once at the line total,
  derive the unit price from it** (G-15). Do it now, while `orders` is nearly
  empty.

- [ ] **A0-4 · Error tracking & structured logs** · 2 d
  Sentry in every service, release-tagged. Request ID minted at the frontend and
  propagated to estimator and DFM. No bare `print()` on customer paths.

- [ ] **A0-5 · One-command dev environment** · 2 d
  `scripts/dev.sh` brings up the stack with a health matrix. `.env.example` for
  every app. README "Local development".
  **AC:** fresh clone → working stack in under 10 minutes; `scripts/smoke.py` green.

- [ ] **A0-6 · Delete dead schema** · 1 d
  Drop `Job`, `JobItem`, `CartItem`. Reconcile `PricingConfiguration` vs
  `EngineSetting` with its author and delete the loser.

### Phase 1 — the launch gate *(weeks 3–8)*

- [ ] **A1-1 · Server-authoritative quotes** · 5 d 🔒 ⛔ **start here, pair on it**
  `QuoteLineItem` → `QuoteLine` with geometry/estimate/config/engine snapshots,
  `engineVersion`, `estimatorVersion`, `dfmVersion`, `expiresAt`,
  `consumedByOrderItemId`, `status`, and **the orientation transform it priced**
  (G-2). `POST /api/pricing/quote` persists and returns the id.
  **Snapshot the DFM result — never re-fetch at order time** (G-21).
  **AC:** a crafted `totalPrice: 1` is rejected; an order total always equals the
  server's recomputation; a quote re-derives from its own row 30 days later.
  **Write the tampering test first.**

- [ ] **A1-2 · Orders API** · 3 d 🔒
  `POST /api/orders` accepts **only** `{ quoteLineId, quantity }[]`. Rejects
  expired, consumed, `preview`, `review`, `blocked`, or non-owned lines. No price
  field may appear in any inbound payload.

- [ ] **A1-3 · Idempotency** · 2 d 🔒
  `Idempotency-Key` required on every creating POST, deduped server-side for a
  bounded window (G-19). Double-click must not create two orders.

- [ ] **A1-4 · Identity, sessions & authorization** · 5 d 🔒
  Signed httpOnly anonymous session cookie on first upload. `ownerRef` on
  Project/QuoteLine/Order, enforced on every read and write; cross-session returns
  **404, not 403**. Claim flow on register/login. Password reset + email
  verification. `POST /api/session/email-link` so a guest can move devices (G-23).

- [ ] **A1-5 · Rate limits & worker protection** · 2 d 🔒
  Per-session concurrency caps, a bounded queue with fast rejection, and hard
  timeouts on upload and quote. **Do not defer this to Phase 3** — unauthenticated
  uploads plus expensive slicing is a denial-of-service (G-22).

- [ ] **A1-6 · File storage hardening** · 2 d 🔒
  Object storage only; delete the local-disk fallback (ephemeral on Railway).
  Signed expiring URLs, no public listing. Server-side type/size validation.

- [ ] **A1-7 · Payments & GST invoicing** · 6 d 🔒
  Razorpay: order → intent → webhook → `paid`, **idempotent on the provider event
  id**. Failure/retry/abandonment states. GST invoice PDF with **place-of-supply
  logic — IGST vs CGST+SGST, HSN codes, sequential numbering** (G-14). Shipping on
  `max(actual, volumetric)` weight (G-16). "Pay later" gated on an admin flag.
  ⚠️ The merchant application must already be in flight from week 0.

- [ ] **A1-8 · Notifications** · 4 d 🔒
  Transactional email + internal alerts: order confirmation, payment receipt,
  quote sent, status change, shipped, **new lead**. `request-help` must, in one
  transaction, set status + create the lead + acknowledge the customer with an SLA
  + page the team. Templates editable in admin.

- [ ] **A1-9 · Quote lifecycle** · 3 d
  `draft → sent → accepted | rejected | expired`. Send emails a link; accept
  creates an order; reject captures a reason. Margin overrides require a reason
  and are audited.

- [ ] **A1-10 · Fallback quote policy** · 2 d 🔒
  Consume `fallback` from [`estimate.md`](../contracts/estimate.md) §4: apply
  `fallback_margin_buffer_percent`, mark the line `provisional`, route above
  `fallback_manual_review_threshold` to a human, and **enqueue the async retry**
  that promotes or flags when Cura recovers (G-5). The retry is not optional.

### Phase 2 — config & audit *(weeks 9–12)*

- [ ] **A2-1 · Pricing config schema** · 3 d — **partially done, 2026-08-08**:
  `Printer` → `Machine` with `processId` ✅ done, `MachineMaterial` ✅ done
  (full CRUD, PR #110). Still missing: `ParameterSet` (today's
  `PrecisionOption` is a flat, non-technology-scoped stand-in — no
  per-process quality tiers, no speeds/wall-count fields),
  `PostProcessingStep` (only `PostProcessingCharge`, the one-off-charge
  catalogue, exists — no per-part/per-build post-processing step
  catalogue), `CustomerPricingAgreement` (no negotiated per-customer
  margin/discount/terms — the config chain's "customer agreement" level
  doesn't exist), `EngineConfigAudit` (no write-audit at all — admin
  config edits carry no actor/timestamp/before-after; `EngineSetting.
  updatedAt` exists but nothing records *who* or *what changed from*),
  `MachineMaterialCalibration` (no fitted-`a`/`b`/residual table — the
  Tier 1 estimator's calibration data has nowhere to live yet).
- [ ] **A2-2 · Admin config routes + staged apply** · 4 d — self-describing
  settings, atomic `apply`, audit with revert, per [`admin-config.md`](../contracts/admin-config.md).
- [ ] **A2-3 · Live-quote exposure endpoint** · 1 d — G-17.
- [ ] **A2-4 · Async job runner** · 4 d — queue + status polling for Tier 2 slices
  and large STEP files.

### Phase 3 — operations *(weeks 13–18)*

- [ ] **A3-1 · Canonical order model** · 4 d — `OrderItem` → `quoteLineId`; drop
  denormalized strings; enable `[Reorder]`.
- [ ] **A3-2 · Production backend** · 6 d — `ProductionJob`, `JobActual`,
  **reprint state with reason codes** (G-25), machine assignment validating build
  volume and material certification (G-26), **the quoted orientation on the job
  card** (G-24).
- [ ] **A3-3 · Inventory & lead time** · 3 d — per-material `inStock`; a crude
  capacity model so the promised date is not fiction (G-18).
- [ ] **A3-4 · CRM** · 6 d — contacts, notes, activity, pipeline, customer 360,
  pricing agreements.

---

## Watch out for

| | |
|---|---|
| **Schema is yours alone** | B and C file schema requests as issues. Land them within a working day — you are their bottleneck, so treat it as an SLA. |
| **Test the tampering, don't assume it** | `POST` a literal `totalPrice: 1` in a test and assert rejection. The audit's top finding deserves an explicit regression test. |
| **404 not 403** | A `403` on someone else's resource confirms it exists. |
| **Webhooks arrive twice** | Every payment state transition must be idempotent on the provider's event id. |
| **The DFM snapshot is immutable** | Re-fetching at order time makes a quote's gate decision change retroactively when DFM is updated. |
