# GCP Cloud Run Deploy — `slicer-service`, `dfm`

For the person driving the migration off Render. Target: `slicer-service`
and `dfm` only, each as its own Cloud Run service. `frontend` (Cloudflare
Pages) and `backend` (Render) are **not** moving — neither has crash
history, no reason to add migration risk to either. Decision record:
`docs/RENDER-VS-GCP-COMPARISON.md`.

## 0. Project state as of 2026-08-26 (already done)

- **Project**: `calm-segment-184114` (display name `fracktal-works`) —
  pre-existing, not newly created for this migration.
- **Billing account**: `01E87C-D5D040-F710EE` ("Fracktal-Ops billing"),
  open, ICICI debit card standing instruction registered (₹75,000 cap,
  "As Presented" — charges whatever is actually billed each cycle, auto-
  debited, no manual per-invoice approval).
- **Billing was verified linked and working 2026-08-26, then deliberately
  unlinked again** (`gcloud billing projects link` was reverted) pending
  Finance sign-off — **confirm `gcloud billing projects describe
  calm-segment-184114` shows `billingEnabled: true` before running
  anything past §2** (deploying, or even creating the Artifact Registry
  repo, needs billing enabled; steps before that are free/administrative
  and safe to run regardless).
- **APIs already enabled** on the project: `run.googleapis.com`,
  `artifactregistry.googleapis.com`, `cloudbuild.googleapis.com`.
- **Region decided**: `asia-south1` (Mumbai) — closest to the actual
  India-based user base (GST/Razorpay/rupee pricing throughout), over
  `us-central1`'s marginally lower list price. Set as the local `gcloud`
  config default (`run/region`, `artifacts/location`) on the machine this
  was set up from — re-set on whatever machine actually runs the deploy
  commands, or pass `--region=asia-south1` explicitly on every command
  below instead of relying on the config default.
- **GSTIN verification**: not checked from this doc — `gcloud` doesn't
  expose the billing account's tax/payment-profile fields. Confirm
  manually at console.cloud.google.com/billing → the billing account →
  Payment settings → Payment profile → Tax info.
- **Spend guard, built 2026-08-26**: GCP has no native hard spending cap
  — budgets alone only notify, they don't block usage. Built the real
  enforcement pattern instead: a Cloud Billing Budget
  (`fracktal-ops-5usd-cap`, ₹450 ≈ $4.73 at the time this was set up,
  scoped to this project only) with alert thresholds at 50/90/100%,
  publishing to Pub/Sub topic `billing-budget-kill-switch`, consumed by
  Cloud Function `billing-kill-switch` (region `asia-south1`, source in
  this session's scratchpad, not committed to this repo — small enough
  to just redeploy from the description in this doc if it's ever lost).
  The function unlinks billing from the project (`projects.
  updateBillingInfo` with an empty `billingAccountName`) once real spend
  reaches 90% of the ₹450 budget (~₹405 / ~$4.25) — deliberately below
  100%, since Cloud Billing's cost data lags real usage by hours and
  waiting for the exact threshold risks the kill firing after the
  overage already happened. **This is a genuine circuit breaker, not a
  soft throttle** — it takes the services down entirely (billing
  disabled ⇒ Cloud Run stops serving) and needs to be manually relinked
  (`gcloud billing projects link`) to restore service. Runs on a
  dedicated service account (`billing-kill-switch@...`) with only
  `roles/billing.projectManager` on this one project — can't touch
  anything else. Complements, doesn't replace, the `--max-instances`
  cap on the Cloud Run deploys below, which bounds the burn *rate*
  immediately with no lag.

## 1. Real limits, stated plainly

| Service | Real risk | Why Cloud Run helps |
|---|---|---|
| `slicer-service` | CuraEngine subprocess memory for a modest file is typically tens-to-low-hundreds of MB. `RLIMIT_AS` (350MB) already caps the forked CuraEngine child — but not the Python/uvicorn parent loading the mesh, a known open gap (`TEAM-TASKS.md`, Reeban). | Configurable per-instance memory (not Render's fixed 2GB) — set generously (below) so the parent process has real headroom while the child-process cap stays the actual safety net. |
| `dfm` | The documented real risk: `docs/RISKS-AND-GOTCHAS.md` G-3 — a 100MB-class STL in trimesh "can occupy several GB," genuinely OOM'd this service twice on Render's free 512MB tier (2026-08-19). | Same fix — real memory headroom per instance, directly targeting the actual crash mechanism instead of hoping the free tier holds. |

**This migration does not fix the underlying gap** — no triangle-count
ceiling exists yet on either service (`TEAM-TASKS.md`'s top-level open
item). More memory per request pushes the wall further away; it doesn't
remove it. Don't treat this migration as closing that item.

## 2. Create the Artifact Registry repo (needs billing enabled)

```
gcloud artifacts repositories create fracktal-ops \
  --repository-format=docker \
  --location=asia-south1 \
  --description="slicer-service + dfm images"
```

One shared repo, two images (`slicer-service`, `dfm`) distinguished by
tag path — simpler than two repos for two images that always deploy
together.

Configure Docker to auth against it (one-time, per machine that builds/
pushes):

```
gcloud auth configure-docker asia-south1-docker.pkg.dev
```

## 3. Build and push both images

From the repo root (both Dockerfiles already read `$PORT` and bind
`0.0.0.0` — Cloud Run's exact contract, confirmed 2026-08-26, zero
Dockerfile changes needed):

```
docker build -t asia-south1-docker.pkg.dev/calm-segment-184114/fracktal-ops/slicer-service:latest apps/slicer-service
docker push asia-south1-docker.pkg.dev/calm-segment-184114/fracktal-ops/slicer-service:latest

docker build -t asia-south1-docker.pkg.dev/calm-segment-184114/fracktal-ops/dfm:latest apps/dfm
docker push asia-south1-docker.pkg.dev/calm-segment-184114/fracktal-ops/dfm:latest
```

**`dfm`'s build context is the submodule checkout** (`apps/dfm`), which
tracks `FracktalWorks/DFM-Engine`'s own repo at whatever SHA
`fracktal-ops` currently pins — confirm the pin is current
(`git -C apps/dfm log -1` vs. what's committed in `fracktal-ops`'s git
index) before building, so you're not shipping a stale DFM version, same
caution `docs/RENDER-DEPLOY.md` already calls out for the Render path.

## 4. Deploy both as Cloud Run services

Memory sized deliberately higher than Render's fixed 2GB ceiling — the
entire point of this migration was more headroom against the documented
OOM mechanism, not the same number on a different platform.

```
gcloud run deploy slicer-service \
  --image=asia-south1-docker.pkg.dev/calm-segment-184114/fracktal-ops/slicer-service:latest \
  --region=asia-south1 \
  --memory=4Gi \
  --cpu=2 \
  --timeout=180s \
  --max-instances=2 \
  --allow-unauthenticated \
  --port=8002

gcloud run deploy dfm \
  --image=asia-south1-docker.pkg.dev/calm-segment-184114/fracktal-ops/dfm:latest \
  --region=asia-south1 \
  --memory=4Gi \
  --cpu=2 \
  --timeout=120s \
  --max-instances=2 \
  --set-env-vars=DFM_INTERNAL_KEY=<same value backend already uses> \
  --allow-unauthenticated \
  --port=8006
```

`--max-instances=2` on each is deliberate, not just a default left in —
it bounds the worst-case concurrent compute (and therefore worst-case
burn rate) independent of the billing kill-switch above, which reacts to
lagged cost data rather than instantaneously. Revisit upward only once
real traffic patterns justify it.

`--allow-unauthenticated` matches Render's current posture (no private
networking there either — `backend` already calls both over the public
internet, same tradeoff `docs/RENDER-DEPLOY.md` §1 already accepted).
Revisit before any real customer traffic, not blocking for this
migration.

`slicer-service` needs no env vars beyond what Cloud Run injects
(`$PORT`, handled automatically). `dfm` needs `DFM_INTERNAL_KEY` to match
whatever `backend`'s current value already is — pull it from `backend`'s
live Render environment variables, don't regenerate a new one (that
would require updating `backend` too, and both must match exactly).

Cold start: real on Cloud Run (unlike Render Standard, though Render's
own free tier already sleeps after 15min idle — this isn't a regression
from what QA has already been living with). `--min-instances=1` removes
it entirely at a small always-on cost if it becomes a real QA annoyance —
not set by default above, add it if needed.

## 5. Wire `backend` → the new URLs

Each `gcloud run deploy` above prints a `*.run.app` URL on success. On
Render (`backend`'s dashboard → Environment):

- `SLICER_SERVICE_URL` → the new slicer-service `*.run.app` URL
- `DFM_SERVICE_URL` → the new dfm `*.run.app` URL

Redeploy `backend` after changing these (Render env var changes need a
redeploy to take effect, same as every other var change documented in
`docs/RENDER-DEPLOY.md`).

## 6. Verify

1. Each service's `/health` returns `200` from its own `*.run.app`
   domain directly (`curl https://<service>-<hash>-el.a.run.app/health`).
2. `uv run python scripts/smoke.py` from `apps/backend` locally, `.env`
   pointed at Render's real `DATABASE_URL`/`DIRECT_URL`, with the
   script's `SLICER`/`DFM` constants edited to the new `*.run.app` URLs.
3. Full browser walkthrough against the real deployed frontend: upload →
   DFM check → configure → Calculate → checkout — the same check
   `docs/RENDER-DEPLOY.md` §7 already requires, re-run now that two of
   the four services moved.
4. **Latency test against the real deployed services** — genuinely
   untracked on Render too (`TEAM-TASKS.md`, Sandhanam's open item).
   Time a real upload → DFM check → Calculate pass end to end. Watch
   specifically for anything approaching Cloudflare's or the frontend
   proxy's own timeout ceiling, and for how Cloud Run cold starts compare
   to Render's sleep-then-wake behavior QA has already been living with.
5. Confirm a genuinely large/complex STL (the class of file that
   previously OOM'd `dfm` on Render 2026-08-19) now completes instead of
   502ing.

## 7. Decommission the Render services (only after §6 passes)

Don't delete `slicer-service`/`dfm` on Render until the Cloud Run
versions have been live and verified for a real QA window — keep them as
an instant rollback path (`SLICER_SERVICE_URL`/`DFM_SERVICE_URL` back to
the old `.onrender.com` URLs) in case something surfaces only under real
traffic that `scripts/smoke.py` and a manual walkthrough didn't catch.

## 8. What this migration does NOT close

Carried over from `TEAM-TASKS.md`'s top-level open item, worth repeating
here so it isn't assumed fixed by this doc: no triangle-count ceiling
exists on either service (a legitimate sub-50MB STL is plausibly ~1M
triangles, plausibly several hundred MB to low-single-digit GB once DFM's
derived structures populate), and `dfm`'s `analysis_cache.py` is bounded
by entry count (50), not bytes. More memory per instance makes the wall
further away, not gone — track that work separately, not as a side effect
of this migration landing.

## 9. Real per-request cost

`docs/GCP-CLOUD-RUN-COST-ANALYSIS.md` — pulled from Cloud Run's own
billing metrics (`billable_instance_time`, CPU/memory utilization, request
count) and Cloud Billing Catalog pricing on 2026-08-27, against the first
real test traffic both services received. Headline: individual requests
cost fractions of a rupee at this 2vCPU/4Gi sizing, but a 1,000/day
combined traffic level projects to ~$4.58/month — close enough to the
existing $5 spend-guard cap to matter for sizing it once real traffic
exists. Read that doc's §6 caveats before treating any number there as a
forecast — the only real requests measured so far were trivially small
test files, not representative customer STLs.
