# Fracktal OPS — Parallel Work Plan

**Date:** 2026-07-30 · **Team shape:** 3 engineers (2-engineer variant in §7)
**Entry point for everyone:** [`START-HERE.md`](./START-HERE.md)

This document is about **coordination**, not scope. What to build is in
[`ROADMAP.md`](./ROADMAP.md); this says who builds it, in what order, and how three
people avoid colliding.

---

## 1. The split

Split by **seam**, not by layer. Layer-splitting (one person does "backend", one
does "frontend") forces constant handoffs. Seam-splitting gives each engineer a
vertical slice they can finish alone.

| Track | Name | Owns | Rough shape |
|---|---|---|---|
| **A** | **Platform & Commerce** | identity, quotes-as-records, orders, payments, notifications, storage, schema, CI | backend + infra |
| **B** | **Engines** | estimator (both tiers), slicer wiring, pricing models, calibration, file ingestion | geometry + Python |
| **C** | **Experience** | customer flow, admin console, internal portal | frontend + UX |
| | *[Annotation, `fix/architecture-beta`, 2026-07-31] "admin console" and "internal portal" are now one merged `/dashboard` shell, not two separate builds — see `docs/tracks/TRACK-C-EXPERIENCE.md`'s note.* | | |

Each track has a **primary contract it produces** and contracts it consumes. As
long as the contracts hold, the three of you barely need to talk.

```
        ┌────────────────┐  produces orders.md, admin-config.md (routes)
   A ──▶│  apps/backend  │  consumes estimate.md, dfm.md
        │  prisma/       │
        └────────────────┘
        ┌────────────────┐  produces estimate.md, pricing internals
   B ──▶│ apps/estimator │  consumes dfm.md
        │ apps/slicer-*  │
        │ backend/app/services/
        └────────────────┘
        ┌────────────────┐  consumes pricing-quote.md, orders.md, admin-config.md
   C ──▶│ apps/frontend  │
        └────────────────┘
```

---

## 2. Ownership map — who may edit what

Enforced by `.github/CODEOWNERS`. **A PR touching another track's paths needs that
track owner's approval.**

| Path | Owner | Notes |
|---|---|---|
| `apps/backend/prisma/**` | **A, exclusively** | see §3 — the most important rule here |
| `apps/backend/app/api/**` | A | routes, auth, persistence, orchestration |
| `apps/backend/app/services/**` | **B** | pricing engine, estimator client, process models |
| `apps/backend/main.py`, `app/api/core/**` | A | |
| `apps/estimator/**` *(new)* | B | |
| `apps/slicer-service/**` | B | |
| `apps/frontend/**` | **C** | |
| `apps/frontend/src/lib/api/generated/**` | nobody | generated from OpenAPI; never hand-edited |
| `docs/contracts/**` | **all three** | changes need unanimous approval |
| `.github/workflows/**` | A | |
| `docs/**` (other) | anyone | keep it current |

### 2.1 The one shared file, and how it works

`apps/backend/app/api/routes/pricing.py` is the seam between A and B. It is split
by **function**, not by file:

```python
# routes/pricing.py                 ← A owns
#   auth · ownership · idempotency · calls the estimator ·
#   calls price_quote_line() · persists QuoteLine · shapes the response

# services/pricing_engine.py        ← B owns
def price_quote_line(estimate, resolved, dfm, quantity, agreement) -> PricedLine
```

That signature is frozen in week 0 ([`contracts/pricing-quote.md`](./contracts/pricing-quote.md) §1).
A stubs it; B implements it; neither waits.

---

## 3. Rules that prevent collisions

**R1 · Track A owns `schema.prisma` exclusively.**
Three people editing one Prisma schema with linear migrations collide weekly.
B and C file a **schema request** (a GitHub issue with the exact columns needed);
A lands it within one working day. This is the single most important process rule
in this document (`RISKS-AND-GOTCHAS.md` G-27).

**R2 · Contracts are frozen in week 0 and changed only by unanimous PR.**
Everything in `docs/contracts/` is a boundary someone is coding against. Change it
deliberately, not accidentally.

**R3 · Work against fakes, never against someone's branch.**
Committed fakes in `tests/fakes/` per app. C uses MSW handlers built from the
contract examples; A uses a fake estimator keyed by geometry hash; B uses fixture
meshes and a fake config resolver. **Nobody is ever blocked on someone else's
merge.**

**R4 · The frontend API client is generated.**
`npm run gen:api` from the backend's OpenAPI schema. Request/response drift
becomes a compile error rather than a runtime `undefined`. Nobody hand-writes
types that mirror the backend.

**R5 · Integration checkpoint every Friday.**
90 minutes, all three, on one machine: swap fakes for real implementations, run
`scripts/smoke.py`, fix what broke. Small and weekly beats a two-week integration
phase at the end.

**R6 · One PR does one ticket.**
Ticket id in the branch name (`track-a/P1-1-quote-record`) and the PR title. A PR
that touches two tracks' paths is a design smell — split it.

**R7 · Trunk-based, short-lived branches.**
Nothing lives longer than three days. Feature flags for anything half-built.
Long-lived branches plus a shared Prisma schema is how teams lose a week.

---

## 4. Sequencing

Dependencies that genuinely block, and nothing else:

```
Week 0        CONTRACT FREEZE — all three, 2 days
                └─▶ docs/contracts/* + fakes committed

A: ──migrations──auth/sessions──QuoteLine record──payments──notifications──▶
                      │                  │
                      │                  └──▶ needed by C's checkout
                      └──▶ needed by everyone (schema)

B: ──estimator core──FDM model──corpus──Tier 2 wiring──pricing engine──▶
                                    │              │
                                    │              └──▶ needed by A's quote route
                                    └──▶ needed by C's live preview

C: ──React Query──part flow──checkout──admin console──internal portal──▶
```

**Hard blockers — only three exist:**

| Blocker | Blocks | Mitigation |
|---|---|---|
| A's schema + migrations | everyone | Week 0–1. Nothing else starts until migrations are clean. |
| B's `price_quote_line` | A's quote route | A stubs it from day one; swap at a Friday checkpoint. |
| A's `POST /api/orders` | C's checkout | C builds against MSW from `orders.md`; swap at a checkpoint. |

Everything else is genuinely parallel.

### 4.1 Two-week blocks

| Weeks | Track A | Track B | Track C |
|---|---|---|---|
| **0** | *contract freeze — all three, together* | | |
| **1–2** | migrations, CI gates, money-as-paise, Sentry, dev env | estimator scaffold + layer profile | React Query migration, delete dead code, generated API client |
| **3–4** | 🔒 QuoteLine record + `POST /orders`; idempotency | 🔒 FDM feature decomposition + volume | part-flow rebuild: five card states, error surfacing, units UI |
| **5–6** | 🔒 sessions/auth/ownership; rate limits; storage | 🔒 FDM time model + support; **units + orientation** | 🔒 checkout, quote accept/reject, money-path tests |
| **7–8** | 🔒 payments + GST invoicing; notifications | corpus + accuracy gate; Tier 2 behind the contract | live preview vs confirmed UX; DFM help flow |
| **9–10** | pricing config schema; audit log; exposure | pricing config resolution + cost skeleton + FDM model | 🔒 admin console: global + technology tabs |
| **11–12** | order model; async job runner | calibration; DFM repo split; auto machine selection | admin: machines, materials, parameter sets, impact preview |
| **13–14** | production board backend; actuals capture | SLA · SLS · MJF · DMLS models | production board UI; build economics view |
| **15–16** | CRM; inventory & lead time | STEP ingestion | CRM UI; internal portal depth |
| **17–18** | hardening; launch checklist | mesh repair; part splitting | repair/split UX; component decomposition |

🔒 = launch blocker. **The launch gate is the end of week 8**; weeks 9–18 broaden
the engine and build operations.

---

## 5. Definition of done

Every ticket, no exceptions:

- [ ] Code + tests green (`npx tsc -b` / `uv run python -m unittest`)
- [ ] Verified on the running stack, not just in tests — use `/verify`
- [ ] Reviewed by one teammate (contracts: all three)
- [ ] Contract updated if the boundary moved
- [ ] Docs updated if behaviour changed
- [ ] No new `console.warn`-only or `except: pass` failure paths on a customer path

---

## 6. Working with coding agents

Each engineer's agent should be pointed at their track brief, not at the whole
repo:

```
Read docs/START-HERE.md, then docs/tracks/TRACK-<X>-<NAME>.md.
Work the next unchecked ticket in that file, in order.
Before writing code, read every contract listed under "Contracts I consume".
Do not edit paths outside "Paths I own" — file a schema request instead.
```

**Rules for agents, same as for people:**

- The track brief is the source of truth for *what next*. `ROADMAP.md` is the
  source of truth for *why*.
- Contracts are read-only unless the ticket says otherwise.
- When blocked on another track, build against the fake and keep going.
- Update the checkbox in the track brief when a ticket lands. That file is the
  shared status board.

---

## 7. If you only have two engineers

Merge **A + C** into one "Product" track and keep **B** as "Engines".

| Track | Owns | Rationale |
|---|---|---|
| **Product** (A+C) | backend platform, commerce, all three portals | one person owns the customer's whole path, contract friction drops to near zero |
| **Engines** (B) | estimator, slicer, pricing models, ingestion | genuinely different skill set; the seam at `price_quote_line` is clean |

**Consequences to accept:** the launch gate moves from week 8 to roughly week 11,
and admin console work lands after payments rather than beside it. Do **not**
instead split as backend/frontend — that recreates the handoff problem the seam
split exists to avoid.

Do not merge B into anything. The FDM estimation model is eight days of focused
geometry work on the critical path, and interleaving it with commerce work is how
it slips (`RISKS-AND-GOTCHAS.md` G-29).

---

## 8. Week-0 checklist

Before any track starts:

- [ ] All three read [`AUDIT-2026-07-30.md`](./AUDIT-2026-07-30.md) and
      [`RISKS-AND-GOTCHAS.md`](./RISKS-AND-GOTCHAS.md) §0
- [ ] Contracts reviewed and merged with all three approvals
- [ ] Fakes committed in `tests/fakes/` for each contract
- [ ] `.github/CODEOWNERS` merged
- [ ] Track briefs assigned; each engineer has read theirs end to end
- [ ] **Razorpay merchant application submitted** — paperwork-bound, weeks of
      lead time, and no engineering accelerates it (G-30)
- [ ] Production database dumped and diffed against `schema.prisma` before
      baselining migrations
- [ ] Friday checkpoint in everyone's calendar
