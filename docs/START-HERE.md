# START HERE

**The entry point for everyone — engineers and their coding agents.**
Last updated 2026-07-30.

---

## What this project is

An automated 3D-printing quoting and manufacturing platform. A customer uploads
parts into a project, configures them, gets a real price, and checks out. Internal
staff quote the hard ones and run production. Admins configure the pricing that
drives all of it.

**Where we actually are:** the quoting *engine* is close to production quality —
real slicing, a serious DFM engine, per-process cost models. The *transaction
layer* around it is prototype quality: prices are client-supplied and trusted, the
money path is unauthenticated, and there is no payment capture. Read
[`AUDIT-2026-07-30.md`](./AUDIT-2026-07-30.md) before forming an opinion.

---

## Read in this order

| # | Document | Why | Time |
|---|---|---|---|
| 1 | [`AUDIT-2026-07-30.md`](./AUDIT-2026-07-30.md) | what exists, what's broken, with `file:line` evidence | 20 min |
| 2 | [`RISKS-AND-GOTCHAS.md`](./RISKS-AND-GOTCHAS.md) §0 | **the five things that will actually hurt you** | 5 min |
| 3 | [`TARGET-ARCHITECTURE.md`](./TARGET-ARCHITECTURE.md) | where we're going and what must not be rewritten | 15 min |
| 4 | [`WORK-PLAN.md`](./WORK-PLAN.md) | how three people work in parallel without colliding | 10 min |
| 5 | **your track brief** (below) | what you build, in order | 15 min |
| 6 | the contracts your track consumes | the boundaries you code against | 20 min |

Everything else is reference — read it when a ticket sends you there.

---

## Pick your track

| Track | Mission | Brief |
|---|---|---|
| **A — Platform & Commerce** | make it impossible to take money incorrectly | [`tracks/TRACK-A-PLATFORM.md`](./tracks/TRACK-A-PLATFORM.md) |
| **B — Engines** | produce quantities and prices we can defend — and know when we can't | [`tracks/TRACK-B-ENGINES.md`](./tracks/TRACK-B-ENGINES.md) |
| **C — Experience** | make a correct price legible, and a failing part recoverable | [`tracks/TRACK-C-EXPERIENCE.md`](./tracks/TRACK-C-EXPERIENCE.md) |

Your track brief is the **status board**. Tick a checkbox when a ticket lands.

---

## For coding agents

Paste this, substituting your track:

```
Read docs/START-HERE.md, then docs/tracks/TRACK-<X>-<NAME>.md.

Work the next unchecked ticket in that file, in order.
Before writing any code, read every contract listed under "Contracts I consume".
Do not edit paths outside "Paths I own" — file a schema request issue instead.
When blocked on another track, build against the committed fake and keep going.
Tick the checkbox in the track brief when the ticket is done.

Definition of done: tests green, verified on the running stack (/verify),
one reviewer, contract updated if the boundary moved.
```

**Agent rules:**

- The **track brief** says what to do next. The **roadmap** says why. The
  **contracts** say what shape it takes. Don't invent a fourth source of truth.
- Contracts are read-only unless the ticket explicitly says to change one — and
  changing one needs all three track owners to approve.
- Prefer `codegraph_explore` over grep→read loops (see `CLAUDE.md`).
- Run `/code-review` before committing non-trivial changes, and `/verify` to
  drive the real flow — a green test suite is necessary, not sufficient.

---

## Document map

**Plan** — read to understand scope and sequencing
```
AUDIT-2026-07-30.md      19 findings, ranked, with evidence
RISKS-AND-GOTCHAS.md     30 end-to-end holes; §0 is the top five
TARGET-ARCHITECTURE.md   target state, canonical data model, what not to touch
ROADMAP.md               5 phases, tickets with acceptance criteria
WORK-PLAN.md             3 tracks, ownership map, collision rules, schedule
```

**Specs** — read when a ticket sends you there
```
ESTIMATION-ENGINE.md     the two-tier estimator; STEP, repair, splitting
FDM-COSTING-RESEARCH.md  measured: Cura vs slicer-free estimators; why Cura stays; the
                         formula-evaluation bug; work items FC-1…FC-8 in TEAM-TASKS.md
PRICING-ENGINE-SPEC.md   cost models, config hierarchy, admin console
UX-SPEC.md               wireframes and interaction rules, all three portals
```

**Contracts** — the boundaries between tracks
```
contracts/README.md          how to use these
contracts/estimate.md        backend ↔ estimator (both tiers)
contracts/pricing-quote.md   frontend ↔ backend pricing
contracts/dfm.md             backend ↔ DFM service (separate repo)
contracts/orders.md          frontend ↔ backend commerce
contracts/admin-config.md    frontend ↔ backend config
```

**Track briefs** — your daily work list
```
tracks/TRACK-A-PLATFORM.md
tracks/TRACK-B-ENGINES.md
tracks/TRACK-C-EXPERIENCE.md
```

**Existing reference** — still current
```
TEAM-TASKS.md            the tactical backlog; still the day-to-day board
WORKFLOW.md              frontend flow reference
DFM.md                   DFM engine reference (moves with that repo)
SMOKE-TEST.md            2-minute end-to-end verification
PR-REVIEW-RUBRIC.md      what reviewers check
GCP-CLOUD-RUN-DEPLOY.md  backend/slicer-service/dfm deployment (all 3 on Cloud Run)
CLOUDFLARE-PAGES-DEPLOY.md  frontend deployment
```

---

## The five things to know before you write code

1. **Prices are client-supplied and trusted today.** `POST /api/customers/confirm-order`
   reads `totalPrice` from the request body. Fixing this (Track A, ticket A1-1) is
   the highest-priority work in the project.
2. **No units handling exists in the live flow.** An inch-authored STL quotes
   16,387× wrong on volume. `UnitsSelect` exists but only in dead components.
3. **DFM's recommended orientation never reaches the slicer.** Parts are priced in
   the uploaded pose while the customer is told to rotate them.
4. **For FDM, CuraEngine is primary and the parametric estimator is the fallback.**
   Not the other way round. The fallback has its own policy — see
   [`contracts/estimate.md`](./contracts/estimate.md) §4.
5. **Track A owns `prisma/schema.prisma` exclusively.** Everyone else files a
   schema request. This one rule prevents most of the merge pain a three-person
   team on a shared schema would otherwise hit.

---

## Running the stack

Per-app commands are in [`../CLAUDE.md`](../CLAUDE.md). Once `scripts/dev.sh`
lands (ticket A0-5) it will be one command with a health matrix.

```
apps/frontend        npm run dev              :8080   type-check: npx tsc -b
apps/backend         uv run uvicorn main:app --reload --port 8001
apps/slicer-service  uv run uvicorn main:app --port 8002
apps/dfm             uv run uvicorn main:app --port 8006
```

Verify end to end with `scripts/smoke.py` and the checklist in
[`SMOKE-TEST.md`](./SMOKE-TEST.md).
