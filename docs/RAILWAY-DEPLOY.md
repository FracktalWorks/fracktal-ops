# Railway Deploy — Fresh Setup / Cleanup Runbook

For the `OPS` person driving the Railway dashboard. Target: `backend`,
`slicer-service`, `dfm` each as their own Railway service in one project,
each deployed via its own GitHub Actions workflow
(`.github/workflows/deploy-{backend,slicer,dfm}.yml`). `frontend` is
intentionally out of scope here (static build — decide separately whether
it's Railway or Vercel/Netlify).

## 0. Before touching anything — audit what exists

Nothing has actually been deployed successfully yet — this is a genuine
fresh start, not a live-traffic cutover. So there's no need to protect an
existing working service; just clear out whatever half-finished services
already exist in the Railway project and set up the three below cleanly.

For each existing service (if any), it's still worth a quick glance before
deleting — Settings → Build (Root Directory / Dockerfile Path) and
Settings → Variables — in case any env var value (a real `DATABASE_URL`,
a generated `JWT_SECRET_KEY`) is worth carrying over rather than
regenerating. Otherwise, delete freely.

**Root cause of why backend never actually deployed**: the repo had two
conflicting configs — a root-level `railway.json` (`dockerfilePath:
apps/backend/Dockerfile`, assumed repo-root build context) and
`apps/backend/railway.json` (`dockerfilePath: Dockerfile`, assumed
`apps/backend`-scoped context) — while `apps/backend/Dockerfile` itself
was written for repo-root context (`COPY apps/backend/pyproject.toml
...`) and both `docker-compose.yml` and `deploy-backend.yml`'s
`--root-directory apps/backend` actually build with `apps/backend`-scoped
context. Confirmed locally: `docker build -f apps/backend/Dockerfile
./apps/backend` failed with `COPY apps/backend/pyproject.toml: not
found` — this would have failed on Railway too, every time.

**Fixed (2026-07-15)**: `apps/backend/Dockerfile` rewritten for
`apps/backend`-scoped context (no more `apps/backend/` prefixes), the
stale root-level `railway.json` deleted. All three services now use the
same convention — Root Directory = `apps/<service>` in the Railway
dashboard, one `railway.json` inside that folder, Dockerfile paths
relative to it. Verified: `docker build` succeeds for all three
(`backend`, `slicer-service`, `dfm`), and the `dfm` image boots and
answers `GET /health` with 200.

## 1. Clear out the existing services

Since nothing is live yet, there's no cutover to sequence — copy out any
env var worth keeping (a real `DATABASE_URL`/`DIRECT_URL` you don't want
to re-type), then delete every existing service via Settings → Danger
Zone and start the three below from scratch.

## 2. Create/reconfigure the three services

For each of `backend`, `slicer-service`, `dfm`:

| | Root Directory | Dockerfile Path | Health check |
|---|---|---|---|
| backend | `apps/backend` | `Dockerfile` | `GET /` |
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
