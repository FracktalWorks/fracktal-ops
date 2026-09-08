# DFM Engine — Integration Reference

This covers only how `fracktal-ops` talks to the DFM (Design for
Manufacturing) engine. **The engine itself now lives in its own repo,
`FracktalWorks/DFM-Engine`** — for per-check algorithms, scoring formulas,
known bug classes, or anything below the HTTP boundary, read that repo's
`HOW_IT_WORKS.md` directly. This doc used to describe both; keeping them
together caused drift once the code moved, so this file now covers the
integration contract only.

## What it is, in one paragraph

A standalone FastAPI service that analyzes an uploaded STL for FDM
manufacturability problems (mesh integrity, overhang, wall thickness,
trapped cavities, build-volume fit, and more) and returns a 0–100
printability score with plain-English recommendations, before a customer
pays for a part that can't actually be printed as designed.

## Three doors into one engine

```
                    FracktalWorks/DFM-Engine  (port 8006)
                                 ▲
        ┌────────────────────────┼────────────────────────┐
        │                        │                         │
  apps/backend           Browser → DFM-Engine       Browser → DFM-Engine
  POST /api/dfm/analyze   directly (no auth,          directly (public
  (quote-flow "DFM         "Full DFM Report"           /dfm-check tool)
  Analysis" panel) —        button in the
  legacy-shape adapted      quote flow)
```

1. **Customer quote flow** — via a thin proxy on `apps/backend`
   (`POST /api/dfm/analyze` → `app/services/dfm_engine.py` →
   `dfm_adapter.py`).
2. **Public, no-login "check your part" tool** at `/dfm-check` — browser
   calls the DFM-Engine service directly (`lib/dfmCheckerApi.ts`).
3. **"Full DFM Report" button** inside the quote flow — also calls
   DFM-Engine directly, for the fuller breakdown (cavity/build-volume
   included) on a part already being quoted.

## Why not just "browser calls the engine, done"?

Two real constraints, both discovered by testing the naive version:

1. **Two response shapes have to coexist.** The quote flow's DFM panel has
   depended on one field layout since before this engine existed
   (`manifold` / `thin_wall` / `printability_score` 0.0–1.0). The engine's
   real output is richer (`mesh_integrity` / `wall_thickness` / `score`
   0–100, plus cavity/build-volume/auto-orient). `apps/backend`'s
   `app/services/dfm_adapter.py` translates one into the other — a pure
   relabeling, no computation, verified field-by-field against the engine's
   own response models — so the quote-flow UI never had to change.
2. **Public rate-limiting and real customer traffic can't share a door.**
   The engine rate-limits by IP (anyone can hit `/dfm-check`, no login). If
   every real customer's quote-flow DFM check went through that same public
   door, the whole company's traffic would share one apparent IP
   (`apps/backend`'s), tripping the anonymous-abuse limit after a handful of
   uploads company-wide in any minute. The fix: the quote flow's DFM check
   goes through `apps/backend`, which attaches a server-side-only shared
   secret (`X-Internal-Key`, from `DFM_INTERNAL_KEY`) the engine trusts to
   skip the IP limit — a secret a browser could never safely hold. The
   public tool and "Full DFM Report" button correctly stay subject to the IP
   limit, since they're genuinely anonymous traffic.

## Configuration

- `DFM_SERVICE_URL` (`apps/backend`, runtime) — where the backend proxy
  sends server-to-server calls, with the internal-key exemption attached.
- `VITE_DFM_API` (`apps/frontend`, build-time) — where the browser calls
  DFM-Engine directly for `/dfm-check` and "Full DFM Report". Must be a
  **public** URL reachable from a browser, not a private-networking
  hostname.
- `DFM_INTERNAL_KEY` — shared secret, must match exactly between
  `apps/backend` and the DFM-Engine deployment. Fails **closed** by design —
  unset on either side, every caller (including the backend) falls back to
  normal IP rate limiting rather than silently exempting everyone.

Local dev: `apps/dfm` is a git submodule of `FracktalWorks/DFM-Engine` (see
`CLAUDE.md`'s "Submodule mechanics"), checked out locally but independently
owned/versioned. Point the above at a shared staging deployment by default
for normal frontend/backend work — no need to run it locally unless you're
actually changing DFM checks, in which case `cd apps/dfm && uv sync && uv
run uvicorn main:app --port 8006` and override `VITE_DFM_API`/
`DFM_SERVICE_URL` to `http://localhost:8006`. See `apps/frontend/.env.example`
/ `apps/backend/.env.example` for the exact env var pattern, and
`docs/GCP-CLOUD-RUN-DEPLOY.md` for how it's deployed.

## What it does NOT do

- Does not slice the model — that's `apps/slicer-service` (CuraEngine).
- Does not calculate pricing — that's `apps/backend`'s pricing engine.
  Today's DFM verdicts are informational only; they don't gate
  `/pricing/calculate` (see `apps/backend/app/services/dfm_policy.py`'s own
  docstring — wiring that in is deliberately deferred).
- Does not modify the STL — reports issues and recommends fixes only.
