# Fracktal OPS — agent contract

Fracktal Quotes: automated FDM 3D-printing quoting and ordering. A customer
portal and a merged Internal+Admin staff dashboard (React) sit on a FastAPI
backend that prices every part from a real CuraEngine slice plus a DFM
(printability) check. Product scope is **FDM only**.

`CLAUDE.md` is the long-form decision log; `docs/START-HERE.md` is the entry
point for product/scope work. This file is the short contract. Before editing,
read every `AGENTS.md` from the root down to the files you touch; the closest
one wins on local detail. If a change alters a directory's purpose, commands or
rules, update its `AGENTS.md` in the same PR.

## Layout

No root `package.json` or workspaces: each app is its own project.

| Path | What | Contract |
|---|---|---|
| `apps/frontend` | Customer + staff UI (React 18, TS, Vite, Zustand, R3F; npm) | [apps/frontend/AGENTS.md](apps/frontend/AGENTS.md) |
| `apps/backend` | API, pricing, orders, auth (FastAPI, Prisma → Postgres; uv) | [apps/backend/AGENTS.md](apps/backend/AGENTS.md) |
| `apps/slicer-service` | CuraEngine wrapper (FastAPI; uv) | [apps/slicer-service/AGENTS.md](apps/slicer-service/AGENTS.md) |
| `apps/dfm` | DFM engine, **git submodule** of `FracktalWorks/DFM-Engine` | its own repo |
| `docs/` | Specs, contracts, plans, runbooks | [docs/AGENTS.md](docs/AGENTS.md) |
| `scripts/` | Local dev DB, smoke test; `ops/`, `ci/`, `gcs/` are human-only | — |
| `.agents/AGENTS.md` | UI design-system rules | read before any UI work |

## Commands

Run from the app directory. Each was run on 2026-10-22 against `main`.

| App | Setup | Test | Also |
|---|---|---|---|
| backend | `uv sync --frozen` then `uv run prisma generate` | `JWT_SECRET_KEY=local-test uv run python -m unittest test_pricing_engine.py` (one suite). CI runs every `test_*.py` except `test_customer_quotes.py`, `test_quote_status.py`, `test_quotes_list.py`, which need a live DB. | `uv run uvicorn main:app --reload --port 8001` |
| frontend | `npm ci` | `npx vitest run src/lib` (one dir) · `npm test` · `npx tsc -b` | `npm run build`, `npm run test:e2e`. `npm run lint` is not run in CI and currently reports errors on `main`. |
| slicer-service | `uv sync --frozen` | `uv run python -m unittest test_geometry.py` (one suite) · `uv run python -m unittest discover -p "test_*.py"` | real slicing needs `bin/` unpacked (see its Dockerfile) |
| dfm | `git submodule update --init` | `uv run python -m unittest test_dfm.py` inside `apps/dfm` | — |

The backend refuses to import without `JWT_SECRET_KEY`; any value works for
tests. Never prefix `uv run` with `rtk`.

## Rules a newcomer breaks

1. **Every push to `main` deploys to production** (`.github/workflows/deploy.yml`:
   staging, then prod, including `prisma migrate deploy`). Branch, open a PR,
   never push to `main`. An agent may merge a PR only when all of these hold:
   it has been reviewed against the issue it fixes, every CI check passes, it
   merges cleanly, and it touches none of `prisma/migrations/`,
   `.github/workflows/`, `.claude/`, `scripts/{ops,ci,gcs}/` or `apps/dfm`
   (those PRs are merged by a human). Use `gh pr merge <n> --merge`.
2. **Never run anything against a real database.** If `apps/backend/.env`
   exists, check `DATABASE_URL` first; one has pointed at production before.
   Seed scripts, `prisma migrate deploy|dev|reset|resolve` and `prisma db push`
   are human-only.
3. **Schema changes go through `prisma migrate`, never `db push`.** A rename is
   hand-written SQL plus `migrate resolve`, never an auto-generated drop+create.
4. **`apps/dfm` is another repo.** Editing it here commits nothing to
   fracktal-ops: commit in `FracktalWorks/DFM-Engine`, then bump the pin.
5. **Every price comes from a real slice.** Don't add parametric or estimated
   pricing paths; the Tier-1 estimator was deliberately removed (2026-10-16).
6. **Frozen interfaces:** `docs/contracts/*.md` change only with all three track
   owners' approval; Track A owns `apps/backend/prisma/schema.prisma`.
7. Don't edit vendored `apps/slicer-service/resources/` or `bin/`, or the
   generated `apps/frontend/src/types/api-schema.d.ts` (regenerate it:
   `uv run python export_openapi.py` in backend, then
   `npm run generate:api-types` in frontend).
8. **Human-only**, enforced for agents by `.claude/plan-guard.config.json`:
   `gcloud` mutations, `wrangler` deploys, `cloud-sql-proxy`,
   `gh workflow run`, `scripts/{ops,ci,gcs}/*`, `prod-db-studio`, `.env` files,
   `prisma/migrations/`, `.github/workflows/`. Merging is rule 1's: the gate
   allows it, the conditions there are the agent's to keep.

## Code intelligence

Query CodeGraph (`codegraph_explore`) before reading files. The
`agentic-harness` MCP server adds `map_repository`, `find_symbol` and
`review_change`; paths they skip are in `.harnessignore`.
