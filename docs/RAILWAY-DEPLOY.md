# Railway Deploy — Fresh Setup / Cleanup Runbook

For the `OPS` person driving the Railway dashboard. Target: `backend`,
`slicer-service`, `dfm` each as their own Railway service in one project,
each deployed via its own GitHub Actions workflow
(`.github/workflows/deploy-{backend,slicer,dfm}.yml`). `frontend` is
intentionally out of scope here (static build — decide separately whether
it's Railway or Vercel/Netlify).

## 0. Before touching anything — audit what exists

For every service currently in the Railway project, note down:
- Name, and which app it's actually supposed to be (some may be
  duplicates/dead attempts)
- Settings → Build: Root Directory + Dockerfile Path it's configured with
- Settings → Variables: full env var list (copy these out — you'll need
  them again)
- Whether it has a live deployment / custom domain actually receiving
  traffic, or if it's stale (check the deploy log timestamp)

**Known landmine on `backend` specifically**: the repo has two conflicting
`railway.json` files —

- root `railway.json`: `dockerfilePath: apps/backend/Dockerfile` (assumes
  build context = repo root — matches how `apps/backend/Dockerfile`'s
  `COPY apps/backend/pyproject.toml ...` lines are actually written)
- `apps/backend/railway.json`: `dockerfilePath: Dockerfile` (relative —
  assumes build context = `apps/backend` itself)

These can't both be the config actually in effect. Before deleting
anything, check the **live** backend service's Settings → Build to see
which one it's resolving (Root Directory value tells you). Whichever one
is live is the pattern that actually works on this account — trust that
one, and the other file's stale JSON explains why a second/broken backend
service may exist. Don't need to fix the repo files themselves unless you
find the live one is actually broken.

`slicer-service` and `dfm` don't have this conflict — they were set up
fresh with one `railway.json` each, using the `apps/<service>`-scoped
build context (Root Directory = `apps/slicer-service` / `apps/dfm`,
`dockerfilePath` relative to that).

## 1. Capture, then delete stale services

For each service you're deleting: copy its env vars somewhere safe first
(a scratch note, not committed anywhere) in case a value only existed
there. Then delete via Settings → Danger Zone.

Do **not** delete a service that currently has live traffic / a working
custom domain until its replacement is confirmed healthy — deploy the
replacement first, verify `/health` or `/`, then cut over.

## 2. Create/reconfigure the three services

For each of `backend`, `slicer-service`, `dfm`:

| | Root Directory | Dockerfile Path | Health check |
|---|---|---|---|
| backend | *(whatever step 0 found live — likely repo root)* | matches | `GET /` |
| slicer-service | `apps/slicer-service` | `dockerfile` | `GET /health` |
| dfm | `apps/dfm` | `Dockerfile` | `GET /health` |

Connect each to this GitHub repo, same branch (`main`), and let Railway
auto-detect the `railway.json` in that root directory — don't hand-set
build settings that duplicate what's already in the file.

## 3. Environment variables

**backend** (see `apps/backend/.env.example`):
- `DATABASE_URL`, `DIRECT_URL` — Supabase pooler/direct connection strings
- `JWT_SECRET_KEY` — generate fresh, don't reuse local dev's
- `CORS_ALLOWED_ORIGINS` — the deployed frontend's origin (not localhost)
- `SLICER_SERVICE_URL` — internal address of the slicer-service deploy (see §4)
- `DFM_SERVICE_URL` — internal address of the dfm deploy (see §4)

**slicer-service**: no required env vars beyond what Railway injects
automatically (`$PORT`). Confirm the built image includes `materials.py`
— `apps/slicer-service/dockerfile`'s `COPY main.py models.py slicer.py
geometry.py materials.py ./` line already does this; just verify the
built image on Railway actually has it (this was previously missing and
caused a live bug — see `CLAUDE.md` P1 item 5's history).

**dfm**: no required env vars beyond `$PORT`.

## 4. Wiring backend → slicer-service / dfm

Prefer Railway's **private networking** (same project, internal traffic,
no public hop, no auth needed) over public URLs. Each service gets an
internal hostname of the form `<service-name>.railway.internal`, reachable
from other services in the same project/environment on the port the
container actually listens on. Check each service's Settings → Networking
tab for the exact private domain Railway assigns — don't guess the
hostname format from memory, confirm it in the dashboard, since Railway
has changed this a couple of times.

Set `SLICER_SERVICE_URL`/`DFM_SERVICE_URL` on **backend** to those private
addresses once confirmed. Fall back to the public Railway domain only if
private networking isn't enabled for this project.

## 5. Secret hygiene while you're in here (TEAM-TASKS E3.4)

**Rotate the Supabase `service_role` key** — it transited a chat earlier
and should be treated as compromised. Generate a new one in Supabase →
Settings → API, update it in Railway's `backend` env vars, and in every
local `.env` on the team.

## 6. Verify

1. Each service's `/health` (or `/` for backend) returns 200 from its own
   Railway domain.
2. From `apps/backend` locally, with `.env` pointed at the *staging*
   `DATABASE_URL`/`DIRECT_URL`: `uv run python ../../scripts/smoke.py`
   against the staging URLs (temporarily edit the `BACKEND`/`SLICER`/`DFM`
   constants at the top of `scripts/smoke.py`, or export equivalent env
   vars if you'd rather not edit the file) — full 20-check pass = staging
   is genuinely working end to end, not just "service is up."
3. Push a trivial change to `apps/slicer-service/**` or `apps/dfm/**` on a
   branch and open a PR — confirm `deploy-slicer.yml`/`deploy-dfm.yml`'s
   test job runs (it now gates every PR, not just deploys).
