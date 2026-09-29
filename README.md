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
│  Postgres (Cloud SQL)  │
│  + GCS file storage    │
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

### Testing

| Service | Test Command | Description |
|---|---|---|
| `apps/frontend` | `npm test` | Runs Vitest unit & component test suite (19 tests) |
| `apps/frontend` | `npm run test:e2e` | Runs Playwright E2E headless browser smoke suite |
| `apps/frontend` | `npx tsc -b` | Runs TypeScript compiler type check |
| `apps/backend` | `uv run python -m unittest test_routes_integration.py` | Runs FastAPI DB-backed route integration tests |
| `apps/backend` | `uv run python -m unittest test_pricing_engine.py` | Runs pricing engine unit tests |
| `apps/dfm` | `uv run python -m unittest test_dfm.py` | Runs DFM 10-check geometry engine tests (58 tests) |
| `apps/slicer-service` | `uv run python -m unittest test_geometry.py` | Runs slicer geometry & G-code parsing tests |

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
| Storage | Cloud SQL (Postgres 17) + Google Cloud Storage |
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

---

## Local development

### Prerequisites

- Node.js >= 18, npm >= 9 (frontend)
- Python >= 3.11, [uv](https://docs.astral.sh/uv/) (backend, dfm, slicer-service)
- `apps/dfm` submodule checked out: `git submodule update --init --recursive`
  (only needed if you're working on DFM checks locally — see `CLAUDE.md`'s
  "Submodule mechanics" section)
- Docker Desktop running, if you need the real CuraEngine slicing path (see
  below) rather than the degraded bare `uv run` slicer-service

### One command

```powershell
./scripts/dev.ps1
```

This checks ports 8001 (backend), 8002 (slicer-service), 8006 (dfm), 8080
(frontend) for anything already listening, reports what it finds (prompting
before killing anything — pass `-Force` to skip the prompt), then starts each
service that isn't already running as its own background PowerShell job and
prints a health-matrix summary once they're up. It returns control to your
terminal immediately; use `Get-Job` / `Receive-Job -Name dev-<service>` /
`Stop-Job -Name dev-<service>` to inspect or stop individual services
afterwards.

### Local database

Develop against a throwaway local Postgres, never the shared cloud database.
Needs Docker + `uv`; works from Git Bash on Windows.

```bash
scripts/dev-db.sh up        # postgres:17-alpine on localhost:5433 (named volume, healthchecked)
scripts/dev-db.sh migrate   # prisma migrate deploy against the LOCAL db only
scripts/dev-db.sh seed      # seed_config -> seed_catalog -> seed_admin (+ an internal user)
scripts/dev-db.sh status    # health, applied migrations, row counts
scripts/dev-db.sh reset     # drop the local volume and start over (asks first)
```

`scripts/dev-db.sh all` runs up + migrate + seed. Then put the URL from
`apps/backend/.env.example` (commented `localhost:5433` values) into your own
git-ignored `apps/backend/.env` — `main.py` loads `.env` with `override=True`,
so `.env` beats your shell. `migrate`/`seed` refuse to run unless the URL's
host is `localhost`/`127.0.0.1`/`::1`, and only ever use `migrate deploy`
(never `migrate dev`/`db push` — see `CLAUDE.md`). Local staff logins:
`admin@fracktal.local` / `admin12345` and `internal@fracktal.local` /
`internal12345`. Port 5433 avoids clashing with a Postgres you already run on
5432 (the older `postgres` service in `docker-compose.yml` is unrelated).

Want real tuned config locally instead of seed data? Export it from the source
DB and import into an *empty* local DB (`reset` → `up` → `migrate`, skip `seed`)
with `apps/backend/scripts/config_snapshot.py` — see "Database cutover" in
`docs/GCP-CLOUD-RUN-DEPLOY.md`. Snapshot files (`*.snapshot.json`) are
git-ignored because they can hold password hashes. Files are created mode 0600
on Linux/macOS, but **on Windows that mode is a no-op**: write snapshots to a
directory only you can read, keep the `*.snapshot.json` name, and delete the file
after use. Percent-encode any `@`/`:`/`/`/`?`/`#` in a database password
(`%40` ...); the tool refuses URLs with `hostaddr=`/`service=`, libpq endpoint
env vars (`PGHOST`, `PGHOSTADDR`, `PGPORT`, ...) or an unescaped `@`, and
refuses to import into the host the snapshot came from (`--allow-same-host`,
loopback only, for two local databases).

Tests for the snapshot tool: `uv run python -m unittest test_config_snapshot`
(always-on, in CI) and, with Docker running,
`uv run --extra snapshot python -m unittest test_config_snapshot_roundtrip`
(real two-Postgres round trip; skips cleanly without Docker).

### Common failure modes

- **Slicer-service prints/slices look wrong or the process errors on
  startup**: the real CuraEngine binary this service wraps is only unpacked
  and wired up inside its Docker image (`apps/slicer-service/Dockerfile`) —
  running it bare via `uv run uvicorn` (what `dev.ps1` does) is dev-only and
  degraded. Use `docker compose up slicer-service` instead if you need real
  slicing behavior, not just the API shape.
- **Port 8080 (frontend) is reported as "in use" but you don't remember
  starting it**: a previous `npm run dev` / Vite process is very likely still
  alive in the background (Vite doesn't always exit cleanly when a terminal
  is closed). `dev.ps1` will show you the owning PID — kill it (or re-run
  with `-Force`) before starting a fresh one.
- **A service starts but its health check reports "down"**: check for a
  missing `.env` file in that app's directory first (`apps/backend`,
  `apps/slicer-service`, `apps/dfm` each expect their own `.env`, none of
  which are committed) — a missing `DATABASE_URL` etc. will make `backend`
  fail to boot even though `uv run uvicorn` appears to start. Check job
  output with `Receive-Job -Name dev-<service>` for the actual error.
- **`apps/backend` DB-backed routes (`/api/admin/*`, `/api/infill/`,
  `/api/precision/`, ...) all 500 with a connection error on Windows**
  (seen as `WinError 4551`-style failures, #91): `prisma-client-py`
  downloads an unsigned query-engine binary to
  `~/.cache/prisma-python/binaries/<version>/.../query-engine-windows.exe`
  and spawns it as a subprocess on every DB connection — a locked-down
  Windows machine (corporate WDAC/AppLocker policy) will silently block
  that exe from running since it's unsigned and freshly written outside
  `Program Files`. Not reproducible on every machine — it depends entirely
  on that machine's local security policy, so "works for me" from a
  teammate on the same code doesn't mean anything's wrong with the repo.
  Fix is machine-side, not code-side: get the exact path above (or the
  whole `binaries/` cache directory) allowlisted in whatever's blocking it
  — ask IT for a WDAC/AppLocker exception if it's a managed machine. If
  you can't get an exception, developing inside WSL2 sidesteps this
  category of block entirely (Windows Application Control doesn't apply
  inside the Linux subsystem).
