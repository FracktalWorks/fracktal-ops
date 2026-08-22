# Render Deploy — `backend`, `slicer-service`, `dfm`

For the person driving the Render dashboard. Target: `backend`,
`slicer-service`, and `dfm`, each as their own free Render Web Service.
`frontend` deploys separately, on Cloudflare Pages — see
`docs/CLOUDFLARE-PAGES-DEPLOY.md`.

**Why Render** (decided 2026-08-19): Railway was the original pick for
real private networking and no fixed memory ceiling, but its free trial
credit ran out — creating anything new on Railway now requires
committing to the Hobby plan's $5/mo floor immediately. Render's free
tier stays genuinely $0. The real tradeoffs (fixed 512MB RAM per
service, no private networking between services, sleep after 15 min
idle) are accepted for this test-mode/internal-QA deploy — see the risk
callouts below and the upgrade path at the end. The Railway-specific
config this repo briefly had (`apps/*/railway.json`,
`docs/RAILWAY-DEPLOY.md`) has been removed — Render is the deploy target
now, not a fallback among options.

## 0. Before touching anything

**Nothing has been deployed anywhere yet.** Postgres and file storage
are already hosted on Supabase (credentials in `apps/backend/.env`) —
this deploy points at that existing instance.

**Rotate the Supabase `service_role` key before wiring it into anything**
(in progress as of this doc's writing — confirmed live that
`apps/backend/.env`'s `SUPABASE_KEY` genuinely decodes to a `service_role`
JWT, not the `anon` key `.env.example` describes, and has been flagged as
compromised). Use the freshly-rotated value here, not the old one.

## 1. Real limits, stated plainly (not wishful)

| Service | Real risk | Why it's still the right call for now |
|---|---|---|
| `backend` | Low. Standard FastAPI + Prisma, no heavy in-process compute. | — |
| `slicer-service` | CuraEngine subprocess memory for a modest test file is typically tens-to-low-hundreds of MB, not GB. Risk grows near the 50MB upload cap on a very complex file — a genuine unknown, not a known-safe number. | Watch, don't pre-pay for headroom against a worst case internal QA files are unlikely to hit routinely. |
| `dfm` | The one documented real risk: `docs/RISKS-AND-GOTCHAS.md` G-3 — a 100MB-class STL in trimesh "can occupy several GB," "will OOM whatever container it lands in." 512MB is genuinely undersized for that worst case. | No free tier anywhere has meaningfully more RAM (Fly.io no longer has a real free tier; Render's own paid Starter tier stays at 512MB, only Standard at $25/mo reaches 2GB). If it OOMs: the container's OOM-killer SIGKILLs the process, a QA tester sees an abrupt 502, the service auto-restarts on the next request — recoverable on retry with a smaller file, not data loss. |

Also real: **no private networking** on Render's free tier the way
Railway's docs assume — `backend`→`slicer-service`/`dfm` calls go over
the public internet (same as frontend's calls already had to). Not a
new risk exactly, just worth knowing these two services are reachable
by anyone with the URL, not just backend — acceptable for a test-mode
deploy with no real customer data flowing through it yet, revisit before
any real traffic.

## 2. Deploy order

1. Create + deploy `backend`, `slicer-service`, `dfm` on Render (any
   order between these three — none need each other's URLs at build
   time).
2. Note each service's public `.onrender.com` domain.
3. Hand those three URLs to `docs/CLOUDFLARE-PAGES-DEPLOY.md`'s own
   steps to deploy `frontend`.
4. Once frontend has a real Cloudflare Pages domain, come back here and
   set `backend`'s `CORS_ALLOWED_ORIGINS` to it, redeploy.

For each Render service (Dashboard → New → Web Service → connect this
repo, or `render blueprint launch` — see §5):

| | Root Directory | Dockerfile Path | Health Check Path |
|---|---|---|---|
| backend | `apps/backend` | `Dockerfile` | `/` |
| slicer-service | `apps/slicer-service` | `dockerfile` | `/health` |
| dfm | connect the separate `FracktalWorks/DFM-Engine` repo, root `/` | `Dockerfile` | `/health` |

Select **Free** instance type for all three. Render auto-injects `$PORT`
into the container the same way Railway does — no Dockerfile changes
needed for any of the three.

**dfm is a genuinely separate GitHub repo** (`FracktalWorks/DFM-Engine`),
not a folder inside this one — `fracktal-ops` only pins a commit SHA to
it via a git submodule (`.gitmodules`). Connect this Render service
directly to that repo, not to `fracktal-ops`. Confirm the pinned SHA in
`fracktal-ops` is current (`git -C apps/dfm log -1` vs. what's actually
committed in `fracktal-ops`'s git index) before deploying, so you're not
shipping a stale DFM version.

## 3. Environment variables

**backend** (Render → Environment):
- `DATABASE_URL`, `DIRECT_URL` — Supabase pooler/direct strings (rotated
  `service_role`, per §0)
- `JWT_SECRET_KEY` — generate fresh, don't reuse local dev's
- `CORS_ALLOWED_ORIGINS` — comma-separated, every real frontend origin the
  browser will call from (§2 step 4). As of 2026-08-19 this is
  `https://fracktal-frontend.pages.dev,https://fracktal-quotes.appliedadditive.com`
  — both the Cloudflare Pages domain AND the custom domain once one is
  attached (a custom domain doesn't replace the `.pages.dev` one, it's
  additive — keep both listed, or the `.pages.dev` domain itself starts
  CORS-failing). Found live 2026-08-19: adding the custom domain here
  without updating this var broke every authenticated/admin API call from
  the new domain (materials/machines/processes/infill/precision/projects/
  DFM/upload all CORS-failed) while `.pages.dev` kept working.
- `SLICER_SERVICE_URL` — slicer-service's public `.onrender.com` URL
- `DFM_SERVICE_URL` — dfm's public `.onrender.com` URL
- `DFM_INTERNAL_KEY` — shared secret, must match dfm's own value below
- `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET` — test-mode keys (free
  signup, no KYC for test mode)
- `RAZORPAY_WEBHOOK_SECRET` — from §6
- `FRONTEND_URL` — Cloudflare Pages domain
- SMTP vars — optional, leave unset to keep emails logged-not-sent
  during QA unless Mailtrap credentials are ready

**slicer-service**: no required env vars beyond what Render injects.

**dfm**: `DFM_INTERNAL_KEY` (must match backend's).

**frontend**: see `docs/CLOUDFLARE-PAGES-DEPLOY.md` — its `VITE_*`
build-time vars point at these three services' `.onrender.com` URLs
instead of `.up.railway.app`.

## 4. Wiring backend → slicer-service / dfm

No private networking on the free tier — set `SLICER_SERVICE_URL`/
`DFM_SERVICE_URL` on backend to the same **public** `.onrender.com` URLs
frontend uses. Render does support private networking within a paid
workspace if this is ever worth revisiting — not available/needed here.

## 5. Using the Render CLI (optional, faster than clicking through the dashboard 3x)

The official `render` CLI (`render-oss/cli` on GitHub) can create
services non-interactively once authenticated (`render login`). A
`render.yaml` Blueprint at the repo root can define all 3 services in
one file and be deployed with `render blueprint launch` — worth using if
driving this via CLI rather than the dashboard; check `render --help`
and `render blueprint --help` for the exact current syntax, since this
CLI is under active development and flags may have shifted since this
doc was written.

## 6. Configure the Razorpay webhook (manual, on Razorpay's dashboard)

Same as the Railway doc's equivalent step — the only way to test the
payment flow built this session, since its webhook handler has never had
a real target to receive from.

1. Once backend is deployed and stable: Razorpay Dashboard → Settings →
   Webhooks → Add New Webhook.
2. URL: `https://<backend>.onrender.com/api/webhooks/payment`.
3. Active events: `payment.captured`, `payment.failed`.
4. Copy the webhook secret shown at creation time (shown once) into
   backend's `RAZORPAY_WEBHOOK_SECRET`, redeploy backend.

## 7. Verify

1. Each service's health check path returns `200` from its own
   `.onrender.com` domain.
2. From `apps/backend` locally, `.env` pointed at the *staging*
   `DATABASE_URL`/`DIRECT_URL`: `uv run python ../../scripts/smoke.py`
   against the staging URLs (edit the `BACKEND`/`SLICER`/`DFM` constants
   near the top of the file).
3. Complete `docs/CLOUDFLARE-PAGES-DEPLOY.md`'s frontend deploy, then
   open it in a browser and actually walk upload → configure → Calculate
   → order — the only check that exercises CORS from a real browser
   origin.
4. **Latency test against the real deployed services, not localhost** —
   genuinely untracked before this deploy (see `TEAM-TASKS.md`'s
   pre-deploy checklist). Time a real upload → DFM check → Calculate →
   checkout pass end to end. Watch specifically for anything approaching
   Render's or Cloudflare's own proxy timeout defaults, and for whether
   Render's 15-min-idle sleep + cold start meaningfully changes the
   customer-visible experience compared to localhost testing.
5. Place a real test order with `payment.method="card"` or `"upi"`,
   complete Razorpay's test checkout, confirm the order flips from
   `pending_payment` to `paid`.

## 8. Upgrade path if the free tier proves too small

- `slicer-service` or `dfm` OOMing: Render **Standard** ($25/mo, 2GB) for
  just that one service (Render allows mixing free and paid services in
  one workspace).
- `backend` cold starts becoming a real QA annoyance: Render **Starter**
  ($7/mo, same 512MB but no sleep).
- If real customer traffic ever starts: this whole doc is a test-mode
  deploy, not production — revisit GST/tax logic (currently hardcoded
  flat 18%, `RISKS-AND-GOTCHAS.md` G-14) and Razorpay live-mode keys
  (KYC-gated, G-30) before treating this as production-ready.
