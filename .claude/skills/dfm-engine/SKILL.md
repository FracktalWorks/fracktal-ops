---
name: dfm-engine
description: Reference for how fracktal-ops integrates with the DFM engine — an independently owned/deployed service (FracktalWorks/DFM-Engine) embedded here as a git submodule at apps/dfm. Covers the backend adapter, the internal-key rate-limit exemption, env vars, and submodule mechanics (pin bumping, where to actually commit). Load before touching apps/backend/app/services/dfm_*.py, routes/dfm.py, or anything about how DFM analysis reaches the quote flow / public /dfm-check tool. For the engine's own internals (scoring, checks, bug classes) load the matching dfm-engine skill inside apps/dfm itself.
---

# DFM Engine — integration reference (fracktal-ops side)

**The DFM engine itself moved to its own repo, `FracktalWorks/DFM-Engine`,
on 2026-07-29** (git-subtree-split out of this repo's former `apps/dfm`,
history preserved), **then re-added the same day as a git submodule** at
`apps/dfm` (`.gitmodules`) — so it's checked out locally again, but
`fracktal-ops` only pins a commit SHA, it doesn't own or commit the code.
See `CLAUDE.md`'s "Submodule mechanics" note before editing anything under
`apps/dfm` — committing from inside that folder commits to DFM-Engine's own
repo, not this one, and `fracktal-ops`'s pin has to be bumped separately.
This skill only covers the `fracktal-ops` side of the integration — the
consumer-side code that stays here, plus the HTTP contract between the two.
For scoring formulas, known bug classes, check algorithms, or testing
guidance, `apps/dfm` has its own `dfm-engine` skill and `HOW_IT_WORKS.md` —
go there, don't guess from memory of how this repo's copy used to describe it.

**Read `docs/DFM.md` first** — the full integration write-up (three-door
architecture diagram, why the adapter/internal-key exist, env var
reference). This skill is the condensed version for quick recall.

## What stays in fracktal-ops

- `apps/backend/app/services/dfm_engine.py` — calls the external DFM
  service's `/analyze` with the internal-key exemption.
- `apps/backend/app/services/dfm_adapter.py` — reshapes the engine's real
  response (`mesh_integrity`/`wall_thickness`/`score` 0–100) into the legacy
  quote-flow shape (`manifold`/`thin_wall`/`printability_score` 0.0–1.0) the
  frontend has always depended on. Pure relabeling, no computation — verify
  any change field-by-field against the engine's actual response models in
  the other repo, don't assume the shape from memory.
- `apps/backend/app/services/dfm_policy.py` — measurement → action
  (pass/warn/surcharge/consult/block) evaluator against `DfmRule` config.
  Usable standalone; wiring it into `/pricing/calculate` is deliberately
  unscheduled (its own docstring says so — see `TEAM-TASKS.md` C2.2/C2.3).
- `apps/backend/app/api/routes/dfm.py` — the `/api/dfm/analyze` route the
  quote flow actually calls.
- `apps/frontend/src/lib/dfmCheckerApi.ts` — the public `/dfm-check` tool's
  direct client (bypasses `apps/backend` entirely, hits the engine over
  `VITE_DFM_API`).

None of the above import the engine's Python code directly — the two sides
were already decoupled at the code level before the repo split (HTTP + JSON
wire shape only), which is exactly why the extraction was low-risk.

## Local dev

`apps/dfm` is checked out via the submodule — fresh clones of `fracktal-ops`
need `git submodule update --init --recursive` first (empty otherwise).
Point `DFM_SERVICE_URL` (backend) / `VITE_DFM_API` (frontend) at a shared
staging deployment by default — see `apps/backend/.env.example` /
`apps/frontend/.env.example`. If you're actually changing DFM checks, run it
locally from the submodule (`cd apps/dfm && uv sync && uv run uvicorn
main:app --port 8006`) and override both env vars to `http://localhost:8006`.
`apps/frontend/vite.config.ts`'s `/dfm-api` dev-proxy target must match
whatever port you actually run it on (currently 8006 — this was previously
pointing at the wrong port, 8005, fixed 2026-07-29). Changes made inside
`apps/dfm` must be committed/pushed from *inside that folder* (it's
DFM-Engine's own repo) — then bump `fracktal-ops`'s pin (`git add apps/dfm
&& git commit`) so other clones pick it up.

## Pricing correlation — verified, not assumed

- **Customer portal**: DFM score is real (backend-mediated) and gates the
  UI (Confirm disabled <50, Get Help promoted) — but the actual
  order-confirmation endpoint (`POST /api/customers/confirm-order`) never
  checks a DFM score at all, so the gate is bypassable by calling that
  endpoint directly. Server-side enforcement exists only on the separate
  Project/"Get Help" lead-routing path (`projects.py`'s `DFM_LEAD_THRESHOLD`).
- **Internal/merged dashboard**: read-only consumption (score/verdict badge,
  a fail-filter, quote-builder routing) — no live DFM call, nothing gated.
- `dfm_policy.py`'s pricing-gate logic is scaffolding only, exercised by its
  own unit test — see above.

## Status / what's next

DFM work is paused (moved to its own repo, hardening pass complete as of
2026-07-27) — not abandoned. Backlog items that reference DFM but live in
`fracktal-ops`'s scope: `CLAUDE.md` #22 (wire `materialKey` into
`InlinePartCard.tsx`'s customer-flow call, still open), #23 (per-process DFM
rules). Anything about the engine's own checks/scoring is now the other
repo's backlog, not this one's.
