# Railway Deploy — Fresh Setup / Cleanup Runbook

For the `OPS` person driving the Railway dashboard. Target: `backend`,
`slicer-service`, and `dfm`, each as their own Railway service in one
project. **`frontend` deploys separately, on Cloudflare Pages, not
Railway** (decided 2026-08-18 for a low-cost test-mode deploy — a plain
static SPA costs nothing to host at the edge and doesn't need Railway
compute; see `docs/CLOUDFLARE-PAGES-DEPLOY.md` for its own runbook,
which references the public Railway URLs this doc produces). `apps/
frontend/railway.json`/`Dockerfile` are left in the repo in case Railway
hosting for frontend is ever revisited, but this doc no longer deploys
them. **As of 2026-08-04, `backend`/`slicer-service` no longer deploy via
GitHub Actions** — `.github/workflows/deploy-{backend,slicer,frontend}.yml`
(test + auto-deploy on push) were removed; see `docs/PROGRESS.md` for why.
Each service now deploys however Railway's own dashboard is configured
for it (its native GitHub-push auto-deploy, or a manual `railway up` —
confirm which with whoever owns the Railway project, this doc doesn't
assume one). `.github/workflows/claude.yml` and `claude-pr-review.yml`
(the Claude Code GitHub integration/review bot) are unaffected. **`dfm`
moved to its own repo** (`FracktalWorks/DFM-Engine`) — it's an
independently versioned/deployed service now, decoupled from
`fracktal-ops` at the code level (HTTP + JSON wire shape only, same as
before the move), so it deploys from its own `deploy.yml` in that repo
instead of a path-filtered workflow here.

## 0. Before touching anything — audit what exists

Nothing has actually been deployed successfully yet — this is a genuine
fresh start, not a live-traffic cutover. So there's no need to protect an
existing working service; just clear out whatever half-finished services
already exist in the Railway project and set up the four below cleanly.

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
`apps/backend`-scoped context, stale root-level `railway.json` deleted.
All four services now use the same convention — Root Directory =
`apps/<service>` in the Railway dashboard, one `railway.json` inside that
folder, Dockerfile paths relative to it. Verified locally for all four:
`docker build` succeeds; booted the `dfm` image (`GET /health` → 200) and
the `frontend` image (root → 200, a deep client route like
`/internal/quotes` → 200 via SPA fallback, confirmed build-arg URLs are
actually baked into the served JS bundle).

## 1. Clear out the existing services

Since nothing is live yet, there's no cutover to sequence — copy out any
env var worth keeping (a real `DATABASE_URL`/`DIRECT_URL` you don't want
to re-type), then delete every existing service via Settings → Danger
Zone and start the four below from scratch.

## 2. Deploy order — backend/slicer/dfm, then wire frontend separately

Deploy these three in any order between themselves (none need each
other's URLs at build time):

1. Create + deploy `backend`, `slicer-service`, `dfm`.
2. Note each service's public Railway domain (Settings → Networking →
   Public Networking, or the auto-generated `*.up.railway.app` domain).
3. Hand those three public domains to `docs/CLOUDFLARE-PAGES-DEPLOY.md`'s
   own steps to deploy `frontend` there — it needs them baked in as
   `VITE_*` build-time vars (same requirement Railway would have had,
   just on a different platform).
4. Once frontend has a real Cloudflare Pages domain, come back here and
   set `backend`'s `CORS_ALLOWED_ORIGINS` to it, redeploy.

For each of the three:

| | Source repo | Root Directory | Dockerfile Path | Health check |
|---|---|---|---|---|
| backend | `fracktal-ops` | `apps/backend` | `Dockerfile` | `GET /` |
| slicer-service | `fracktal-ops` | `apps/slicer-service` | `dockerfile` | `GET /health` |
| dfm | `FracktalWorks/DFM-Engine` | `/` (repo root) | `Dockerfile` | `GET /health` |

Connect `backend`/`slicer-service` to this (`fracktal-ops`) repo, `dfm` to
the separate `FracktalWorks/DFM-Engine` repo — same branch (`main`) in
both cases — and let Railway auto-detect the `railway.json` in each
service's root directory; don't hand-set build settings that duplicate
what's already in the file.

## 3. Environment variables

**backend** (see `apps/backend/.env.example`):
- `DATABASE_URL`, `DIRECT_URL` — Supabase pooler/direct connection strings
- `JWT_SECRET_KEY` — generate fresh, don't reuse local dev's
- `CORS_ALLOWED_ORIGINS` — the deployed frontend's Cloudflare Pages origin
  (set in §2 step 4, after frontend exists — not localhost)
- `SLICER_SERVICE_URL` — internal address of the slicer-service deploy (see §4)
- `DFM_SERVICE_URL` — internal address of the dfm deploy (see §4)
- Razorpay/SMTP vars — see `docs/CLOUDFLARE-PAGES-DEPLOY.md`, which covers
  the payments/email wiring added alongside this split since it also
  touches frontend's own build-time vars.

**slicer-service**: no required env vars beyond what Railway injects
automatically (`$PORT`). Confirm the built image includes `materials.py`
— `apps/slicer-service/dockerfile`'s `COPY main.py models.py slicer.py
geometry.py materials.py ./` line already does this; just verify the
built image on Railway actually has it (this was previously missing and
caused a live bug — see `CLAUDE.md` P1 item 5's history).

**dfm**: no required env vars beyond `$PORT`.

**frontend no longer deploys on Railway** — see
`docs/CLOUDFLARE-PAGES-DEPLOY.md` for its build-time `VITE_*` vars and
its own build/hosting setup. `apps/frontend/railway.json`/`Dockerfile`/
`nginx.conf` are unused by this doc now but left in the repo as a valid
fallback if Railway hosting for frontend is ever revisited.

## 4. Wiring backend → slicer-service / dfm

Prefer Railway's **private networking** (same project, internal traffic,
no public hop, no CORS) for backend's calls to slicer-service/dfm — this
is different from frontend's calls, which must stay public (§3). Each
service gets an internal hostname of the form
`<service-name>.railway.internal`, reachable from other services in the
same project/environment on the port the container actually listens on.
Check each service's Settings → Networking tab for the exact private
domain Railway assigns — don't guess the hostname format from memory,
confirm it in the dashboard, since Railway has changed this a couple of
times.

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
3. Complete `docs/CLOUDFLARE-PAGES-DEPLOY.md`'s own deploy + verify steps
   for `frontend`, then open the deployed frontend URL in a browser, open
   DevTools → Network, and actually walk the upload → configure →
   Calculate → order journey (same as `docs/SMOKE-TEST.md` Layer 2) —
   confirms the baked-in `VITE_*` URLs are correct and CORS is actually
   working from a real browser origin, which `scripts/smoke.py` can't
   catch (it doesn't send an `Origin` header the way a browser does).
4. Push a trivial change to any `apps/<service>/**` (`backend`/
   `slicer-service`) on a branch and open a PR in `fracktal-ops` — confirm
   that service's CI workflow runs (it now gates every PR, not just
   deploys). For `dfm`, do the same in the separate
   `FracktalWorks/DFM-Engine` repo against its own workflow. For
   `frontend`, see `docs/CLOUDFLARE-PAGES-DEPLOY.md`'s own verify step.
