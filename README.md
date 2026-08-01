# Fracktal OPS

**Automated 3D-printing quoting and manufacturing platform, built for Fracktal Works.**

A customer uploads a 3D model, gets a real price computed from a real slice
and a real printability check — not a parametric guess — configures it,
and orders. Internal staff quote the harder cases and run production.
Admins configure the pricing engine that drives all of it.

---

## Architecture

Four services, three of them versioned together in this repo and one as a
separately-deployed dependency:

```
┌──────────────────────────────────────────────────────────────────────┐
│                          apps/frontend  (React)                       │
│  Customer portal (open, guest-first)  ·  Dashboard (Internal+Admin,   │
│  role-gated, one merged shell)  ·  standalone public /dfm-check tool  │
└───────────────────────────────┬────────────────────────────────────────┘
                                 │  HTTPS (/api)
┌───────────────────────────────▼────────────────────────────────────────┐
│                        apps/backend  (FastAPI)                        │
│   the only public API — auth, projects, orders, pricing, admin config │
└───────┬─────────────────────────────────────────────┬─────────────────┘
        │                                              │
┌───────▼───────────────┐                    ┌─────────▼──────────────┐
│  apps/slicer-service   │                    │  apps/dfm (submodule)  │
│  FastAPI + vendored    │                    │  FastAPI + trimesh —   │
│  CuraEngine — real     │                    │  10-check printability │
│  slice, not a formula  │                    │  engine, own repo:     │
└────────────────────────┘                    │  FracktalWorks/        │
                                               │  DFM-Engine            │
┌────────────────────────┐                    └─────────────────────────┘
│  Postgres (Supabase)   │
│  + Supabase storage    │
└────────────────────────┘
```

- **`apps/backend` is the only service the frontend talks to for anything
  stateful** (auth, orders, admin config) — it orchestrates the other two
  engines. `apps/slicer-service` and the standalone `/dfm-check` tool are
  the two exceptions the browser calls directly (see `docs/WORKFLOW.md`).
- **Pricing is never a client-side formula.** The backend's pricing engine
  (`apps/backend/app/services/pricing_engine.py`) takes a real CuraEngine
  slice (time, mass, support volume) for FDM, and first-principles
  per-process cost models (`process_models.py`) for SLA/DLP/SLS/MJF and
  friends. If you ever find a hardcoded price formula in the frontend,
  it's a bug, not a feature — this has happened twice and been reverted
  twice, see `docs/PROGRESS.md`.
- **DFM (Design-for-Manufacturing) is a real geometry engine**, not a
  checklist — 10 checks (wall thickness, overhang, trapped cavities,
  warping risk, and more), weighted composite scoring, auto-orientation.
  It lives in its own repository (`FracktalWorks/DFM-Engine`) and is
  pulled in here as a **git submodule** — see "Working with the DFM
  submodule" below before touching anything under `apps/dfm`.
- **The frontend has two portals, not three.** Internal and Admin were
  merged into one role-gated `/dashboard` shell; old `/internal/*` and
  `/admin/*` links still redirect there. Full detail in `docs/WORKFLOW.md`.

---

## Project flow

**Customer side** — everything below happens on one page
(`CustomerHomePage.tsx`), no login required until checkout:

```
upload STL/STEP/3MF/OBJ/IGES (≤100MB)
  → geometry analysis (slicer-service) + DFM score (DFM engine), both real
  → configure: application → process → material → color → resolution → infill → qty
  → Calculate → real slice + real pricing engine → price breakdown
  → DFM score gates Confirm (low score → "Get Help" lead routing instead)
  → cart → checkout → order
```

**Dashboard side** (`/dashboard`, `internal`/`admin` roles) — one shell:
quote builder (full config incl. printer/process selection, custom line
items, discounts), quotes list, order pipeline, saved-projects view, and
(admin-only, nested role guard) materials/processes/printers/pricing-engine
configuration — no redeploy needed to change a margin or rate.

Full page-by-page detail: `docs/WORKFLOW.md`.

---

## Repo layout

```
fracktal-ops/
├── apps/
│   ├── frontend/          React 18 + TS, Vite, Zustand, React Three Fiber
│   ├── backend/           FastAPI, Prisma (async) → Postgres, JWT auth
│   ├── slicer-service/    FastAPI wrapper around a vendored CuraEngine binary
│   └── dfm/               git submodule → FracktalWorks/DFM-Engine
├── docs/                  architecture, specs, contracts, task board — start at docs/START-HERE.md
├── .github/workflows/     per-service CI (test/typecheck) + deploy to Railway
├── docker-compose.yml     wires backend + slicer-service (frontend/dfm not in this file)
└── CLAUDE.md              day-to-day dev reference: exact run/test commands, architecture backlog
```

No root `package.json`/workspace despite the `apps/` layout — each app is
its own project with its own package manager (npm for frontend, `uv` for
the three Python services).

---

## Getting started

**Prerequisites:** Node.js ≥ 18 + npm ≥ 9 · Python ≥ 3.11 +
[uv](https://docs.astral.sh/uv/) · Docker (only needed for slicer-service's
vendored CuraEngine binary)

```bash
# Fresh clone — apps/dfm is a submodule, needs an extra step
git clone --recurse-submodules https://github.com/FracktalWorks/fracktal-ops.git
# (or, if you already cloned without it: git submodule update --init --recursive)
```

| Service | Command | Port |
|---|---|---|
| `apps/frontend` | `npm install && npm run dev` | 8080 |
| `apps/backend` | `uv sync && uv run uvicorn main:app --reload --port 8001` | 8001 |
| `apps/slicer-service` | `uv sync && uv run uvicorn main:app --port 8002` (Docker for the real CuraEngine binary — see its Dockerfile) | 8002 |
| `apps/dfm` (from inside the submodule) | `uv sync && uv run uvicorn main:app --port 8006` | 8006 |

Each service needs its own `.env` — copy from the matching `.env.example`.
Full run/test commands (including how to typecheck the frontend correctly —
`npx tsc -b`, **not** `tsc --noEmit`) live in `CLAUDE.md`.

**Verify the whole stack end-to-end:** `docs/SMOKE-TEST.md` (2-minute manual
checklist) and `scripts/smoke.py` (API-level, ~20 checks).

### Working with the DFM submodule

`apps/dfm` is empty on a fresh clone until `git submodule update --init
--recursive` runs. Editing files inside it and committing from
`fracktal-ops` does **nothing** — the moment you `cd apps/dfm` you're inside
`DFM-Engine`'s own git repo, not this one. Commit and push from there, then
back in `fracktal-ops` run `git add apps/dfm && git commit` to bump the
pinned SHA everyone else's clone will pick up. Full detail: `CLAUDE.md`'s
"Submodule mechanics" section.

---

## Tech stack

| Layer | Technology |
|---|---|
| Frontend | React 18, Vite, TypeScript, Tailwind CSS, Zustand |
| 3D viewer | React Three Fiber, Three.js |
| UI components | shadcn/ui, Radix UI, Lucide Icons |
| Routing | React Router v6 (data router) |
| Backend | FastAPI, Prisma (async ORM) → PostgreSQL, JWT auth |
| Slicing | Vendored CuraEngine binary, real material/quality profiles |
| DFM | trimesh-based geometry analysis (separate repo/service) |
| Storage | Supabase (Postgres + object storage) |
| Deploy | Railway, one GitHub Actions workflow per service |

---

## Documentation

**`docs/START-HERE.md` is the entry point for any architecture or
product-level work** — reading order, three-track team structure
(Platform & Commerce / Engines / Experience), and the document map.
A few load-bearing ones:

| Doc | What it's for |
|---|---|
| `docs/AUDIT-2026-07-30.md` | What's real vs. broken, with `file:line` evidence |
| `docs/TARGET-ARCHITECTURE.md` | Where the system should land, and what must not be rewritten |
| `docs/ROADMAP.md` | Phased plan (P0 Foundation → P1 Launch gate → P2 Estimation/pricing → P3 Processes/ops → P4 Growth) |
| `docs/PRICING-ENGINE-SPEC.md` / `docs/ESTIMATION-ENGINE.md` | The pricing model and the Cura-independence (Tier 1/Tier 2 estimator) design |
| `docs/contracts/*.md` | Frozen interface boundaries between tracks — changing one needs all three track owners' sign-off |
| `docs/TEAM-TASKS.md` | The actual day-to-day task board — pending work only |
| `docs/PROGRESS.md` | Completed-work history (what shipped, when, why) |
| `docs/WORKFLOW.md` | As-built frontend reference — every route, page, and flow |
| `CLAUDE.md` | Day-to-day dev reference: exact commands, architecture backlog, known issues |

---

## Current status

The quoting *engine* is close to production quality: real CuraEngine
slicing, a genuine 10-check DFM engine, first-principles multi-process cost
models. The *transaction layer* around it — auth, price integrity, payment
— is the active area of hardening; see `docs/AUDIT-2026-07-30.md` and
`docs/TEAM-TASKS.md` for exactly what's open and who owns it.

One architecture decision is currently unresolved and tracked explicitly:
this codebase's `ProcessFamily`-based pricing schema needs reconciling
against a newer `Machine`/`MachineMaterial` design spec'd separately —
see `docs/TEAM-TASKS.md`'s Hard section.

---

## License

MIT © Fracktal Works
