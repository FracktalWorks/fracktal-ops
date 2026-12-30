# GCP Cloud Run Deploy — `slicer-service`, `dfm`, `backend`

**Updated 2026-09-09**: originally written for the `slicer-service`+`dfm`
migration (2026-08-26/27); `backend` migrated the same way shortly after
(2026-09-02) and the redeploy pattern in §4/§5 below applies to all three
identically today (`gcloud run deploy <service> --source .` from that
service's own directory reuses its existing Cloud Run config). All four
services (these three plus `frontend` on Cloudflare Pages) are fully
migrated; the old Render services were suspended, then permanently
deleted 2026-09-09 — there is no rollback path back to Render anymore,
by deliberate choice (see CLAUDE.md's decision record). §0-§6 below are
kept as the original historical migration record (real measured numbers,
not invented); §7 reflects the actual current state.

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
| `slicer-service` | CuraEngine subprocess memory for a modest file is typically tens-to-low-hundreds of MB. `RLIMIT_AS` (350MB) already caps the forked CuraEngine child — but not the Python/uvicorn parent loading the mesh, a known open gap (`TEAM-TASKS.md`, Reeban). | Configurable per-instance memory (set generously below) so the parent process has real headroom while the child-process cap stays the actual safety net. |
| `dfm` | The documented real risk: `docs/RISKS-AND-GOTCHAS.md` G-3 — a 100MB-class STL in trimesh "can occupy several GB," genuinely OOM'd this service twice in production on a 512MB-limited host (2026-08-19, the platform this service ran on before this migration). | Same fix — real memory headroom per instance, directly targeting the actual crash mechanism instead of hoping a small fixed ceiling holds. |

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
index) before building, so you're not shipping a stale DFM version.

## 4. Deploy both as Cloud Run services

**Updated 2026-09-23 (FC-3) — `--min-instances=1` on `slicer-service`
dropped.** Per `FDM-COSTING-RESEARCH.md` §3.2, the warm instance cost
more per month (~$39) than all measured slicing compute combined at
realistic volume, and once Tier 1 (FC-5) answers the interactive path
the warm instance has no remaining latency purpose either. Replaced
with a free Cloud Scheduler job (`slicer-service-warmup`, `asia-south1`,
`*/10 * * * *`, GET `/health`) — keeps at most one instance's cold
start away at any time, at $0 (Cloud Scheduler's free tier is 3 jobs).
Verified live 2026-09-23: job runs, `/health` returns 200.
`--min-instances` is otherwise unset below (equivalent to `0`).
**Updated 2026-09-09** — the rest of the flags reflect the actual live
config, not the original 2026-08-26 launch values (`--max-instances` was
raised 2→4 on both, per the 2026-09-08 latency fix recorded in
`docs/TEAM-TASKS.md`). Verify against `gcloud run services describe
<service>` before trusting this doc's numbers over the live config if
the two ever drift.

**`slicer-service --timeout` raised 180 s → 240 s (issue #246 gate 1).** The
supported-slice CuraEngine budget in `apps/slicer-service/slicer.py` is 180 s;
with the request deadline also 180 s, Cloud Run killed the request first, so
the subprocess timeout could never fire, the informative 504 turned into
Cloud Run's generic one, and the orphaned CuraEngine child kept a
`--concurrency` slot busy. The deadline must now sit at least 30 s above the
slice budget (upload, mesh parse and grounding happen before the subprocess,
the response after it). `DEFAULT_REQUEST_DEADLINE_S` in `slicer.py` mirrors
this value and `test_slice_timeout.py` fails if this flag and that constant
drift apart — change both together. The backend's own httpx timeout to this
service is 300 s, still above the deadline. **This takes effect only when the
service is next deployed / updated** (`gcloud run services update
slicer-service --timeout=240s` applies it without a rebuild).

```
gcloud run deploy slicer-service \
  --image=asia-south1-docker.pkg.dev/calm-segment-184114/fracktal-ops/slicer-service:latest \
  --region=asia-south1 \
  --memory=4Gi \
  --cpu=2 \
  --timeout=240s \
  --max-instances=4 \
  --concurrency=2 \
  --no-allow-unauthenticated \
  --port=8002 \
  --startup-probe-type=http1 \
  --startup-probe-path=/health

gcloud run services add-iam-policy-binding slicer-service \
  --region=asia-south1 \
  --member="serviceAccount:$(gcloud run services describe backend --region=asia-south1 --format='value(spec.template.spec.serviceAccountName)')" \
  --role="roles/run.invoker"

gcloud scheduler jobs create http slicer-service-warmup \
  --location=asia-south1 \
  --schedule="*/10 * * * *" \
  --uri="https://slicer-service-317797157742.asia-south1.run.app/health" \
  --http-method=GET \
  --attempt-deadline=30s \
  --oidc-service-account-email="$(gcloud run services describe backend --region=asia-south1 --format='value(spec.template.spec.serviceAccountName)')" \
  --oidc-token-audience="https://slicer-service-317797157742.asia-south1.run.app"
```

**Switching an existing, public slicer-service to private (#199) — in this
order.** The warm-up job, the backend and the estimator must all be sending
identity tokens *before* the service stops accepting anonymous calls;
otherwise every warm-up ping 403s (cold starts silently return, FC-3) and
every quote falls over until they are.

**Use the script:** `bash scripts/ops/make_slicer_private.sh staging`, then
`… production`. It does steps 2–4 below, checks before and after
(anonymous → 403, token → 200, and the backend still slices through it), and
restores public access by itself if the backend can't slice.
`… production --rollback` re-opens it by hand. The manual steps, for
reference:

```bash
# 1. Deploy a backend (and estimator) revision that sends tokens (#199's code).
# 2. Give the warm-up ping a token (it had none):
gcloud scheduler jobs update http slicer-service-warmup --location=asia-south1 \
  --oidc-service-account-email="$(gcloud run services describe backend --region=asia-south1 --format='value(spec.template.spec.serviceAccountName)')" \
  --oidc-token-audience="https://slicer-service-317797157742.asia-south1.run.app"
# 3. Let the callers in, then shut the public door:
gcloud run services add-iam-policy-binding slicer-service --region=asia-south1 \
  --member="serviceAccount:<backend SA>" --role="roles/run.invoker"
gcloud run services remove-iam-policy-binding slicer-service --region=asia-south1 \
  --member="allUsers" --role="roles/run.invoker"
# 4. Verify: anonymous is refused, a token is accepted.
curl -s -o /dev/null -w "%{http_code}\n" https://slicer-service-317797157742.asia-south1.run.app/health   # expect 403
curl -s -H "Authorization: Bearer $(gcloud auth print-identity-token)" \
  https://slicer-service-317797157742.asia-south1.run.app/health                                         # expect {"status":"ok",...}
```

Rollback: `gcloud run services add-iam-policy-binding slicer-service
--region=asia-south1 --member=allUsers --role=roles/run.invoker`.

### 4.1 Support-Complexity Pre-Gate & Rollout Modes (#232)

While the original mesh pre-gate checks triangle count (>3,000,000) and watertightness
(>20,000 triangles for non-watertight meshes) to protect against CuraEngine's O(n³)
`stitch()` phase, production incident #232 proved that valid, watertight meshes with supports
enabled can still burn the full 180s CuraEngine timeout.

**The slow case:** An ~81,920-triangle watertight noisy sphere with tree supports took >180s
on Cloud Run vCPUs, repeatedly timing out. The bottleneck was CPU-intensive support branch
generation over thousands of fragmented overhang islands.

#### Multi-Signal Composite Heuristic
Rather than a naive single threshold on boundary edges (which caused false positives on
smooth spheres with slight noise in early tests), the pre-gate evaluates a composite heuristic:
1. `triangle_count`: Total mesh faces (min threshold: 40,000).
2. `overhang_face_count`: Faces with normal $Z < -0.5$ (>60° from horizontal, min threshold: 10,000).
3. `overhang_area_mm2` & `overhang_area_ratio`: Absolute and fractional overhang surface area.
4. `overhang_boundary_edge_count`: Adjacency edges between overhang and non-overhang faces (min threshold: 15,000).
5. `roughness_or_boundary_density`: Boundary edges per overhang face ($B / F_{ov}$, min threshold: 0.8). Smooth meshes at any tessellation (e.g. 82k or 320k triangles) have continuous boundaries with roughness $< 0.05 \ll 0.8$, whereas noisy meshes exhibit fragmented boundaries with roughness $> 1.5$.
6. `complexity_score`: $(B \times F_{ov}) / 100,000$. Incident 82k noisy mesh measures ~8,300+ (threshold: 5,000.0).
7. Effective rotation: Normals are transformed using the exact slicer matrix ($R_z \cdot R_y \cdot R_x$) on the already-loaded `trimesh.Trimesh` without re-parsing STL from disk.

#### Rollout Modes (`SUPPORT_COMPLEXITY_MODE`)
- **`shadow` (default)**: Computes all metrics and logs the predicted decision (`allow` or `provisional`), but never alters customer slicing behavior.
- **`provisional`**: High-confidence risky geometry bypasses CuraEngine before burning CPU, returning HTTP 422 with `TOO_COMPLEX_MESSAGE` ("This part takes too long to slice automatically with these settings, so it needs a manual review.") and headers `X-Slicer-Decision: provisional`, `X-Slicer-Reason: support_complexity`. Upstream backend caches this key in the `TOO_COMPLEX` memo for 6 hours so repeated pricing calls skip the slicer.
- **`enforce`**: Enforces production policy with optional hard rejection if `SUPPORT_COMPLEXITY_HARD_REJECT_THRESHOLD > 0.0`.

#### Environment Configuration
| Variable | Default | Description |
|---|---|---|
| `SUPPORT_COMPLEXITY_MODE` | `shadow` | Rollout mode: `shadow`, `provisional`, or `enforce`. |
| `SUPPORT_COMPLEXITY_SCORE_THRESHOLD` | `5000.0` | Composite score threshold $((B \times F_{ov}) / 100,000)$. |
| `SUPPORT_COMPLEXITY_MIN_TRIANGLES` | `40000` | Minimum triangle count to evaluate high risk. |
| `SUPPORT_COMPLEXITY_MIN_OVERHANG_FACES` | `10000` | Minimum overhang face count to evaluate high risk. |
| `SUPPORT_COMPLEXITY_MIN_BOUNDARY_EDGES` | `15000` | Minimum overhang boundary edge count to evaluate high risk. |
| `SUPPORT_COMPLEXITY_MIN_ROUGHNESS` | `0.8` | Minimum boundary-edge-to-overhang-face ratio ($B / F_{ov}$). |
| `SUPPORT_COMPLEXITY_HARD_REJECT_THRESHOLD` | `0.0` | Score ceiling for hard 4xx rejection (0.0 = disabled, routes to review). |

#### Operator Telemetry & Cloud Logging
Telemetry is rendered directly into log messages through the production `uvicorn` logger so Cloud Run captures it:
- `support_complexity_shadow_metric triangles=<n> overhang_faces=<n> boundary_edges=<n> rotation=(<x>,<y>,<z>)`
- `support_complexity_evaluation request_id=<id> triangles=<n> overhang_faces=<n> overhang_face_ratio=<f> overhang_area_mm2=<f> overhang_area_ratio=<f> boundary_edges=<n> roughness=<f> score=<f> decision=<d> mode=<m> reason="..." rotation=(<x>,<y>,<z>)`
- `support_complexity_outcome request_id=<id> decision=<d> outcome=<exact_slice|provisional|timeout|error> cura_invoked=<bool> slice_duration_s=<s> score=<f> triangles=<n> boundary_edges=<n> reason="..."`

Cloud Logging query for inspection:
```text
resource.type="cloud_run_revision"
AND (textPayload=~"support_complexity_evaluation" OR textPayload=~"support_complexity_outcome")
```

#### Status: keep `shadow` (known gap, 2026-12-01)

**Do not set `SUPPORT_COMPLEXITY_MODE` to `provisional` or `enforce` in production.**
Shadow telemetry from the first 35 days shows the score does not predict slow slices:
the two parts that scored over 5,000 (32,536 and 59,218) sliced in 85 s and 47 s,
while four slices that scored 356 and 3,148 timed out at 180 s. Switching modes would
send good parts to manual review and still let the slow ones burn the full budget.
The data and the decision are in `FDM-COSTING-RESEARCH.md` §3.1.1 ("Production shadow
results"). Until the score is re-fitted, the 180 s support budget is the only protection.

```bash
gcloud run deploy dfm \
  --image=asia-south1-docker.pkg.dev/calm-segment-184114/fracktal-ops/dfm:latest \
  --region=asia-south1 \
  --memory=4Gi \
  --cpu=2 \
  --timeout=120s \
  --max-instances=4 \
  --concurrency=3 \
  --set-env-vars=DFM_INTERNAL_KEY=<same value backend already uses> \
  --allow-unauthenticated \
  --port=8006 \
  --startup-probe-type=http1 \
  --startup-probe-path=/health
```

`--concurrency=3` pairs with DFM's own 250,000-triangle cap (#203): DFM
needs ~4.6 KB RAM per triangle, so three capped requests peak near 2.6 GiB
on a 4 GiB instance (measured), while the default concurrency of 4 plus
the old, never-tripping 3M cap let a single legal 49 MB upload OOM-kill it.
Raising either number means re-measuring (DFM-Engine's
`checks/mesh_limits.py` has the method and figures); `DFM_MAX_TRIANGLES`
on both `dfm` and `backend` overrides the cap. Automatic prices up to 50 MB
(backend `ENGINES_READ_FROM_STORAGE`, Metorite 1588) need `dfm` at
`--memory=8Gi`, `GCS_BUCKET` on `dfm` and `slicer-service`, and the backend's
`DFM_MAX_LOAD_TRIANGLES`: `docs/operations/DIRECT-UPLOADS.md` section 6.

`--max-instances` bounds the worst-case concurrent compute (and
therefore worst-case burn rate) independent of the billing kill-switch
above, which reacts to lagged cost data rather than instantaneously.
Revisit upward only once real traffic patterns justify it.
`--min-instances=1` on `slicer-service` was added once cold starts
became a real measured pain point, then dropped 2026-09-23 (FC-3, see
above) once the numbers showed the always-on cost exceeded the traffic
it was serving.

`--no-allow-unauthenticated` — slicer-service is now strictly restricted
to the backend's service account via IAM to prevent public compute exhaustion (Issue #199).
`dfm` currently remains `--allow-unauthenticated` but relies on its own
internal token/rate limiting.

`slicer-service` needs no env vars beyond what Cloud Run injects
(`$PORT`, handled automatically). `dfm` needs `DFM_INTERNAL_KEY` to match
whatever `backend`'s current value already is — pull it from `backend`'s
own live Cloud Run environment variables, don't regenerate a new one
(that would require updating `backend` too, and both must match exactly).

`slicer-service` optionally reads `REQUEST_DEADLINE_S` (default `240`): set it
only if the service is ever deployed with a `--timeout` other than the one
above, so its CuraEngine budget (`SLICE_TIMEOUT_S` / `SLICE_TIMEOUT_SUPPORT_S`,
defaults 60 s / 180 s) keeps a 30 s margin under the real deadline. Any budget
above `deadline - 30 s` is capped, with a warning in the log.

### Redeploying `slicer-service` after a behaviour change

`.github/workflows/deploy.yml` deploys every service on each push to `main`
and **enforces this order** (slicer, dfm, estimator, then backend, then
frontend). The steps below describe what it does, and what to do by hand
only in an emergency. The backend caches previews per (slicer version, file, config)
(`SLICER_CACHE_VERSION` in `apps/backend/app/api/routes/slicer.py`), and that
version is only useful if the slicer is already the new one when the backend
starts writing under the new key.

1. **Slicer first.** `gcloud run deploy slicer-service --source apps/slicer-service …`
   as a no-traffic revision (`--no-traffic --tag rc`), probe it, then shift
   traffic. Cloud Run's `--timeout` is part of the service config, so apply
   the value from the block above at the same time.
2. **Then the backend** carrying the new `SLICER_CACHE_VERSION` (the normal
   `Deploy (production)` workflow). From that moment every row written under the
   old key format is unreachable.
3. **If the backend went out first** (or the version was not bumped for a
   slicer change): the cache now holds the *old* slicer's output under the
   *current* key. Fix it with a fresh key — set the backend env
   `SLICER_CACHE_VERSION=<new value>` (`gcloud run services update backend
   --update-env-vars=SLICER_CACHE_VERSION=<new>`), or bump the code default.
4. *Optional cleanup.* Orphaned `slice_cache` rows are never read again but
   nothing deletes them, and the admin cache metrics count them. It is a
   pure cache, so `DELETE FROM slice_cache;` is safe once step 2 is live.

## 5. Wire `backend` → the new URLs

Each `gcloud run deploy` above prints a `*.run.app` URL on success.
**Updated 2026-09-09**: `backend` is itself on Cloud Run now (it wasn't
at the time this doc was first written), so this is just another Cloud
Run env-var update, same mechanism as everything else here:

```
gcloud run services update backend \
  --region=asia-south1 \
  --update-env-vars=SLICER_SERVICE_URL=<slicer-service's *.run.app URL>,DFM_SERVICE_URL=<dfm's *.run.app URL>
```

`gcloud run deploy backend --source .` (from `apps/backend`, e.g. after a
code change) does NOT read the local `.env` file and does NOT clear
existing env vars — it redeploys the container image while preserving
whatever env vars are already set on the live service. Be sure to configure the startup probe on the backend as well: `--startup-probe-type=http1 --startup-probe-path=/health`.

**Important Note on Health Checks (Startup vs Liveness)**: All three services expose `/health`. The backend's runs `SELECT 1` against the DB (2 s timeout); slicer-service's checks that the `CURA_ENGINE_BIN` binary exists and is executable; dfm's is still a plain liveness reply. These should be wired as **Cloud Run startup probes**, not liveness probes. A startup probe successfully gates initial traffic (delaying routing until the DB connects), fulfilling the health-check requirement without risk. **Do NOT wire these as liveness probes.** If the DB goes down later, a liveness probe would continuously restart all running backend instances (a crash-restart storm) instead of letting them cleanly serve 503s until the DB recovers. 

**Steady-State Monitoring (Mid-Life Failures)**: Because a startup probe only runs at boot, it cannot detect a dependency (like the DB) dying underneath an already-running instance. To detect mid-life failures, you must configure a **GCP Cloud Monitoring Uptime Check** against the `/health` endpoint for each service, with an alerting policy that pages on sustained `503` responses. This is the required companion piece to the startup probes.

Use the
`services update --update-env-vars` form above to actually change one
(never `--set-env-vars` on `backend`: it replaces ALL env vars, dropping
DATABASE_URL/JWT_SECRET_KEY, and the backend then crashes at its JWT startup
guard).

For a normal backend release don't run this by hand: the "Deploy (production)"
workflow (`.github/workflows/deploy.yml`, runs on every push to `main`)
deploys the backend as a 0%-traffic revision, checks it, shifts traffic,
and rolls back automatically if the post-shift checks fail — and deploys
the matching frontend in the same run. `slicer-service`, `dfm` and the
estimator go through `.github/workflows/_deploy-service.yml` in the same
run when their code (or the `apps/dfm` pin) changed: Cloud Build image
`main-<sha>`, 0%-traffic revision, real smoke test
(`scripts/ci/smoke-service.sh`), traffic shift, automatic rollback. Only
the image changes; env vars, secrets, memory and IAM stay as configured
(`dfm` also gets `--concurrency=3`).

## 6. Verify — real results (2026-08-27)

Re-run with actual HTTP requests against the live `*.run.app` URLs (not
just the checklist below) — see method and full numbers first, checklist
status after.

**Method**: generated a genuinely complex watertight test mesh with
`trimesh.creation.icosphere(subdivisions=6, radius=40mm)` plus radial
vertex noise — 81,920 triangles, 40,962 vertices, 3.91MB, well into the
"tens of thousands of triangles" range the OOM incident was about (not a
toy box). Ran it directly against both services' real `/analyze` request
shapes, then 5 sequential realistic-parameter requests against each with
a small box STL (mirrors `scripts/smoke.py`'s exact shapes), then one
real cutover request through `backend` on Render.

**Results:**

- **Health**: both `/health` return `200` instantly
  (`{"status":"ok"}` / `{"status":"ok","service":"dfm-checker",...}`).
- **Sequential latency, realistic small part (5 runs each, box STL,
  `printerId=julia_250`/`materialKey=cf-nylon`/`supportEnabled=true` for
  slicer; `autoOrient=true` for dfm)** — both far faster than anything
  documented for Render (no comparable number existed in the old
  `docs/RENDER-DEPLOY.md`, since deleted, or in `TEAM-TASKS.md`/
  `docs/PROGRESS.md`, so this is the first real baseline captured for
  either service):
  - `slicer-service`: `[0.50s, 0.23s, 0.30s, 0.50s, 0.28s]` — min 0.23s,
    max 0.50s, avg 0.36s. `cf-nylon` mass/volume implied density came
    back at 1.140 g/cm³ (exact match, confirms density-correct re-massing
    survived the move).
  - `dfm`: `[0.43s, 0.12s, 0.13s, 0.14s, 0.13s]` — min 0.12s, max 0.43s,
    avg 0.19s. Score 100/9-checks-pass on the trivial box, as expected.
  - No cold starts observed in either run of 5 — both instances were
    already warm from the health check immediately before. A genuine
    cold start (`Starting new instance... AUTOSCALING` → app startup) was
    observed once, separately, at ~10s (health-check round trip) —
    real, but not the common case once traffic is flowing.
- **Complex STL (81,920 triangles) — `dfm`**: **succeeded**, 6.89s,
  well inside its 120s Cloud Run timeout. Score 65/100 with substantive,
  correct-looking findings (`Trapped Overhang: fail`, `Wall Thickness:
  fail`, `Sharp Corners: warn` — a noisy, dented sphere genuinely has
  those issues; the trivial box scored a clean 100 by contrast, so the
  scoring is discriminating real geometry, not just returning a constant).
  **This is the actual OOM-motivation service from 2026-08-19, and it now
  handles a file an order of magnitude more complex than the box smoke
  test in single-digit seconds with no memory pressure** — confirmed via
  Cloud Run logs for the request window: no `OOM`/`Killed`/memory-limit
  entries at all, just the request's own `INFO` lines.
- **Complex STL (81,920 triangles) — `slicer-service`**: **failed**,
  consistently, with a `504 Gateway Timeout` / `upstream request timeout`
  at ~181s — i.e. it hit Cloud Run's own `--timeout=180s` ceiling, not a
  crash. Confirmed via `gcloud logging read` for the exact request
  window: the only `ERROR`-severity entries are Cloud Run's own
  `"The request has been terminated because it has reached the maximum
  request timeout"` — **no OOM/memory-kill signal anywhere in the logs**.
  CuraEngine was still genuinely slicing (visible via its own `CURA
  COMMAND` log line with `support_enable=true`, `material_crystallinity=
  true`, CF-Nylon profile) when the proxy gave up. Root cause is CPU-time,
  not memory: support generation over a highly irregular, all-overhang
  organic surface (every facet on a noisy sphere is a potential
  overhang) is a genuinely harder case for CuraEngine's support algorithm
  than most flat/mostly-planar real parts of the same triangle count —
  this is a legitimate stress case, but not proven representative of
  typical customer geometry. **This is a new finding, not a re-occurrence
  of the documented 2026-08-19 incident** (that incident was `dfm`
  OOMing on Render's 512MB tier; this is `slicer-service` timing out on
  Cloud Run's 180s request ceiling, a different mechanism entirely, and
  one that would have hit Render's own request timeout too, or worse,
  its 2GB memory ceiling on the CuraEngine child process, had it been
  tested there). **Anomaly during first attempt**: an earlier
  (backgrounded, later killed) run of this same request appeared to
  retry/re-queue itself roughly every 180s for ~14 minutes before being
  manually killed — Cloud Run logs show five distinct `CURA COMMAND` /
  504 cycles from that single client call between 05:24–05:40 UTC. Not
  fully root-caused (plausibly a proxy/connection-reuse retry against a
  container that was still busy from the prior attempt, since
  `--max-instances=2` bounds concurrency); flagging as a genuine open
  question rather than asserting a cause. The isolated, single retryless
  attempt run afterward reproduced the same 504-at-~181s outcome cleanly.
- **`scripts/smoke.py` request-shape replication (steps 3–4, direct
  against Cloud Run)**: both pass. Slicer: cf-nylon density check
  (1.140 g/cm³, matches exactly) and `filamentVolumeMm3` present.
  DFM: `autoOrient=true` analyze completed in well under smoke.py's own
  30s budget (0.43s on the first/coldest of the 5 runs above).
- **Full cutover through `backend` (Render) → Cloud Run**: `POST
  /api/files/upload` with a real STL returned `200`, `analysisError`
  and `dfmError` both `null`, `analysis` and `dfm` both populated.
  `massGrams=2.011` / `filamentVolumeMm3=1622` implies 1.24 g/cm³ — a
  correct PLA density (upload.py's preview call hardcodes PLA, no
  materialKey, matching the known gap documented elsewhere in this repo).
  Took 56.17s end-to-end for a trivial box — noticeably slower than the
  sub-second direct-to-Cloud-Run numbers above, consistent with Render
  cold start plus a Render(→wherever Render is hosted)→Mumbai
  cross-region hop stacked on top of the direct-call latency; not
  re-measured on a second call to separate cold-start from steady-state
  since a repeat upload wasn't warranted for this check.

**Checklist status:**

1. ✅ Both `/health` endpoints return `200` directly.
2. ⚠️ Not run as the literal `scripts/smoke.py` script (needs
   `DATABASE_URL`/admin credentials this session didn't have) — its two
   *direct* slicer/dfm request shapes (steps 3–4) were replicated exactly
   and both pass, see above.
3. ⬜ Full browser walkthrough not re-run this session (no browser
   access) — the equivalent API-level path (upload → slicer → dfm →
   backend) was verified end-to-end via the cutover check above instead.
4. ✅ Latency measured directly, real numbers above — no Render baseline
   existed to compare against (confirmed absent from the old
   `RENDER-DEPLOY.md`, since deleted, or `TEAM-TASKS.md`/`PROGRESS.md`),
   so these numbers are now the first
   baseline for either service on either platform.
5. ⚠️ **Partially confirmed, with a real caveat, not a clean pass.**
   `dfm` — the service with the actual documented OOM history — now
   handles a genuinely complex file that's an order of magnitude past the
   smoke-test box, fast, with no memory pressure. `slicer-service` was
   NOT proven fixed for its own worst case: a complex, support-heavy
   part reliably 504s at the 180s request-timeout ceiling. This is a
   compute-time problem, not the memory problem the migration targeted,
   and per this doc's own guardrails was not "fixed" here (no
   `gcloud run deploy`/timeout changes were made) — it's reported as an
   open finding for a deliberate follow-up decision (raise
   `--timeout`? cap triangle count pre-slice? both remain **1. Real
   limits** and **§8**'s open items, not closed by this pass).

## 7. Render decommission — done, 2026-09-09

The original plan here was to keep the old Render services suspended (not
deleted) as an instant rollback path for a real QA window before removing
them. Cloud Run had been the live stack for real traffic since 2026-08-26/
27 (`slicer-service`/`dfm`) and 2026-09-02 (`backend`) with no rollback
ever exercised, so Pavan's call 2026-09-09 was to permanently delete the
old Render services outright rather than keep a suspended-but-not-deleted
service sitting around as an unused secret/credential-exposure surface.
Done — every old Render service is deleted, not just suspended. There is
no rollback path back to Render anymore; if Cloud Run ever needs to be
abandoned, that's a fresh migration, not a revert.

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

## 10. Object storage on GCS (production since 2026-09-26)

Customer STL files used to live in Supabase Storage, whose quota was exceeded
(uploads failed with 402). Production now stores them in
`gs://calm-segment-184114-uploads` (`asia-south1`). Supabase support was
removed from the code on 2026-09-26: `apps/backend/app/services/storage_service.py`
has two providers, chosen by `STORAGE_BACKEND`: `gcs` (production) or `local`
(disk under `uploads/`; also what unset means, for dev and tests). Any other
value, including a stale `supabase`, fails loudly.

- **Keys are content-addressed**: `quote/<sha256hex><ext>` (ext lowercased).
  Re-uploading identical bytes writes nothing, just refreshes the object's
  `customTime`; `UploadedFile` still gets one row per upload, all sharing the
  same `fileUrl` (`/api/files/quote/<sha>.stl`). Any other key (an old flat
  `<uuid>.stl`) is read as-is from the bucket and never touched by the
  lifecycle rules. The production database held no references to
  Supabase-era files at the cutover, so none were copied.
- **Retention** (GCS only; no-ops on local disk): `touch` sets
  `customTime = now` on every re-reference (pricing a quote, staff-creating a
  quote, a dedupe hit; falls back to `order/<x>` if only that copy remains);
  `promote_to_order` server-side copies `quote/<x>` → `order/<x>` when an
  order is created (`services/orders.py`, keyed by the quote's `folderPath`;
  parts sent for review with no quote line are promoted by their `fileUrl`;
  best-effort — a failure is logged, never fails the order). Reads of
  `quote/<x>` fall back to `order/<x>`.
- **Retention policy = the cleanup job** (`app/services/retention_service.py`,
  run by the `retention-cleanup` Cloud Run Job below; not created yet, so
  today nothing is deleted). AppSettings, admin-editable:
  - `quote_retention_days` (35): an upload, quote line or saved project keeps
    its file 35 days after its last activity; a **cancelled or refunded**
    order keeps its files 35 days counted from the cancellation/refund
    (latest of the order's `updatedAt` and its status-change activity log).
  - `delivered_order_retention_days` (21, owner decision 2026-09-28): a
    delivered order keeps its files 21 days after `deliveredAt`.
  - Any other order (draft, awaiting payment, in production, shipped) keeps
    its files whatever their age.

  References are matched on the storage key, not the URL string (the
  backend has two Cloud Run hostnames), and `quote/<x>` / `order/<x>` count
  as one file. Every file the job keeps is touched (`customTime = now`).
- **Lifecycle = fail-safe behind the job** (`scripts/gcs/lifecycle.json`,
  applied by `scripts/gcs/apply-lifecycle.sh`; GCS deletes "at least N days
  after customTime"). Only for objects the job never reached:
  - `quote/` deleted 90 days after `customTime`;
  - `order/` deleted 365 days after `customTime`;
  - `quote/direct/` (unclaimed direct uploads, the 300 MB upload feature)
    deleted at **age** 2 days. **Not in `lifecycle.json` yet** (2026-12-29):
    a person adds it with the direct-upload rollout
    (`docs/operations/DIRECT-UPLOADS.md` on that branch). Until then an
    unclaimed direct upload falls under the `quote/` 90-day rule.

  Because the job touches what it keeps, these rules only fire on a file the
  job has not looked at for 90 (or 365) days -- e.g. if the job stops
  running. **Don't apply the lifecycle before promotion is deployed and
  verified.**

Setting it up on Cloud Run (already done for production):

```
gcloud storage buckets create gs://<bucket> --location=asia-south1 \
  --uniform-bucket-level-access --public-access-prevention
gcloud storage buckets add-iam-policy-binding gs://<bucket> \
  --member=serviceAccount:<backend runtime SA> --role=roles/storage.objectAdmin
gcloud run services update backend --region=asia-south1 \
  --update-env-vars=STORAGE_BACKEND=gcs,GCS_BUCKET=<bucket>
```

`--update-env-vars` (NOT `--set-env-vars`) — `--set-env-vars` replaces
every env var on the service (DATABASE_URL, JWT_SECRET_KEY, …) and the
backend would crash at its JWT startup guard. In PowerShell, quote any
comma-separated value (`"--update-env-vars=A=1,B=2"`): unquoted, PowerShell
splits it into separate arguments and gcloud applies only the first.

Still open: create and enable the retention job ("Retention Cleanup Job
Deployment" at the end of this file), and apply the lifecycle once promotion
is verified in production (above).

## 11. Database cutover — Supabase to Cloud SQL

**Done 2026-09-26**: the production backend reads and writes Cloud SQL
(revision `backend-00014-sun`; release checks and a real upload verified). The
steps below are kept as the record and for rebuilding a database. The old
Supabase project is untouched; no code uses it any more.

The production database moves from Supabase to Cloud SQL (Postgres 17,
`asia-south1`) as a **fresh database built from this repo's migrations**.
Customer/transactional data (orders, payments, projects, quote lines, uploads,
slice cache, audit rows) is deliberately *not* copied — it is test data. Only
what an admin tuned by hand carries over, via
`apps/backend/scripts/config_snapshot.py`:

`materials`, `processes`, `machines`, `machine_materials`, `infill_options`,
`precision_options`, `parameter_sets`, `process_parameters`,
`engine_settings`, `dfm_rules`, `post_processing_charges`, `app_settings`, and
(with `--include-staff`) the `users` whose role is `internal` or `admin`,
password hashes included.

The tool needs one extra dependency that the production image does not install:
`uv sync --frozen --extra snapshot` (or prefix commands with
`uv run --extra snapshot`). Run everything from `apps/backend`. Pass URLs with
`--source-url`/`--target-url`, or via the `SNAPSHOT_SOURCE_URL` /
`SNAPSHOT_TARGET_URL` environment variables to keep credentials out of shell
history. The tool never reads a `.env` file and never prints a URL or password.

1. **Freeze config edits** on the old system (admin console) for the window.
   Anything an admin changes after the export is not in the snapshot.
2. **Build the empty target from migrations** — `migrate deploy` only, never
   `migrate dev`/`db push`:
   ```
   DATABASE_URL=<target> DIRECT_URL=<target> uv run prisma migrate deploy
   DATABASE_URL=<target> DIRECT_URL=<target> uv run prisma migrate status
   ```
   Do **not** run the seeders against the target: the tables must be empty, and
   the real tuned values come from the snapshot, not from seed defaults.
3. **Export** from Supabase. The session is `BEGIN ISOLATION LEVEL REPEATABLE
   READ READ ONLY`, so the database itself rejects any write and every table
   is read from one consistent snapshot:
   ```
   uv run --extra snapshot python scripts/config_snapshot.py export \
     --source-url "$SOURCE_URL" --out cutover.snapshot.json --include-staff
   ```
   The header records the source *host* only, per-table row counts, and the
   migration names applied on the source. The file holds staff password hashes
   (`*.snapshot.json` is git-ignored — keep that name; see the file-handling note below) — keep it private and delete it after
   the import.
4. **Dry-run the import.** `--confirm-host` must equal the host in the target
   URL, typed by you (the tool never prints the expected value back); a mismatch (or omitting it) refuses
   before any connection is made. `--dry-run` does everything, prints what it
   would insert per table, then rolls back:
   ```
   uv run --extra snapshot python scripts/config_snapshot.py import \
     --target-url "$TARGET_URL" --in cutover.snapshot.json \
     --confirm-host <target host> --dry-run
   ```
   The tool refuses, with a readable list, if the snapshot names a migration
   the target has not applied, if the target lacks a column the snapshot has
   (extra target columns are fine), or if any table it would write to is not
   empty.
5. **Import for real** — the same command without `--dry-run`. All tables are
   inserted in foreign-key order inside one transaction (all-or-nothing);
   nothing is ever updated or deleted. Compare the printed per-table counts with
   the export's. `--merge` exists for a partly-populated target (it inserts only
   rows whose `id` is absent, and a clash on another unique column such as a
   material `name` or a user `email` aborts the whole import).
6. **Point the backend at the new database and verify**: update the service's
   `DATABASE_URL`/`DIRECT_URL` (`gcloud run services update
   --update-env-vars` — NOT `--set-env-vars`, which replaces every env var on
   the service and would crash the backend at its JWT startup guard, see §10),
   then log in as a staff user and check `GET /api/materials/`, the admin
   pricing pages, and one quote. Keep Supabase untouched and read-only until
   that is confirmed.

**Cloud SQL Auth Proxy caveat.** `--confirm-host` compares against the host in
the URL. Through the proxy that is a loopback address, which says nothing about
*which* instance is behind it. Start the proxy on a distinctive local address
(e.g. `--address 127.0.0.7 --port 5544`), use that as the URL host and as
`--confirm-host`, so a stale `localhost` URL can never satisfy the check. A
`?host=/cloudsql/PROJECT:REGION:INSTANCE` URL uses the instance connection
name as the host, which is a strong confirmation on its own.

**Connection-string rules (enforced by the tool).**
- *Percent-encode the password.* If it contains `@`, `:`, `/`, `?` or `#`, write
  `%40`, `%3A`, `%2F`, `%3F`, `%23`. An unescaped second `@` is refused, because
  URL parsers and libpq disagree about where the host starts.
- *No `hostaddr=` or `service=` in the URL, and no `PGHOST`, `PGHOSTADDR`,
  `PGPORT`, `PGSERVICE` or `PGSERVICEFILE` in the environment* (unset them for
  the command). They make libpq connect to a different address than the host you
  read in the URL and confirm; the tool refuses rather than guess. Only one host.
- After connecting, and before any statement runs, the tool checks the live
  connection is to the host you confirmed and aborts if not.
- Importing into the host the snapshot came from is refused. `--allow-same-host`
  lifts this for loopback databases only (two local dev/test databases).
- Database errors during import print only the SQLSTATE, table, column and
  constraint name; never the failing row or DETAIL text (which can hold password
  hashes).

**Snapshot file handling (password hashes).** On Linux/macOS the file is created
mode 0600 (`--force` deletes the old file first, so an old loose mode is not
kept). **On Windows the mode is a no-op**: the file inherits the folder's ACL.
Write it into a directory only you can read (e.g. under your user profile, not a
shared drive, repo checkout or Downloads), keep the `*.snapshot.json` name so
`.gitignore` covers it, and delete it after the import. `export` fails before it
connects to the source if `--out` already exists (unless `--force`).

### Connecting to Cloud SQL (state as of 2026-09-26)

Instance `calm-segment-184114:asia-south1:fracktal-ops-db` (Postgres 17,
db-f1-micro, max ~25 connections). It has no authorised networks: every
connection goes through the Cloud SQL Auth Proxy or the Cloud Run connector,
authenticated by Google IAM. One database, `postgres`, two logins:

| Login | Password (Secret Manager) | Can | Used by |
|---|---|---|---|
| `postgres` | `fracktal-ops-db-password` | read and write | the production backend; deliberate fixes only |
| `fracktal_readonly` | `fracktal-ops-db-readonly-password` | read only | viewing data: Prisma Studio, Cloud SQL Studio, DBeaver |

`fracktal_readonly` has `SELECT` on every table (including tables future
migrations create) and its sessions are read-only by default, so writes are
refused by the database itself. `CONNECT` on the database is revoked from
`PUBLIC`; only these two logins are granted it.

**Viewing production data (the Supabase-dashboard equivalent).**
- *Prisma Studio*, one command from the repo root: `.\scripts\prod-db-studio.ps1`
  in PowerShell, or `bash scripts/prod-db-studio.sh` in a Git Bash window.
  (In PowerShell, plain `bash` is usually WSL, which can't run it.) It starts
  the proxy, reads the read-only password from Secret Manager without
  printing it, and opens Studio.
- *Cloud SQL Studio* in the console (SQL > fracktal-ops-db > Cloud SQL
  Studio): database `postgres`, user `fracktal_readonly`, password from
  `bash scripts/prod-db-studio.sh --password`.
- *Logs*: the database's own logs are in Cloud Logging; per-query timing is
  Query Insights on the instance page; request flow is in the `backend`
  service's Cloud Run logs.

Needs, per person: `roles/cloudsql.client` on the project and
`roles/secretmanager.secretAccessor` on `fracktal-ops-db-readonly-password`.

**Production backend (Cloud Run).** Attach the instance and read the URL from
Secret Manager `fracktal-ops-db-url`, which connects over the unix socket
(`postgresql://postgres:<pw>@localhost/postgres?host=/cloudsql/<connection>&connection_limit=5`):
```
gcloud run services update backend --region asia-south1 \
  --add-cloudsql-instances calm-segment-184114:asia-south1:fracktal-ops-db \
  --remove-env-vars DATABASE_URL,DIRECT_URL
gcloud run services update backend --region asia-south1 \
  --update-secrets DATABASE_URL=fracktal-ops-db-url:latest,DIRECT_URL=fracktal-ops-db-url:latest
```
Two separate commands: gcloud refuses to turn a plain env var into a secret
reference in one step. Add `--no-traffic --tag <name>` to both to check the new
revision on its tag URL before moving traffic.
The runtime service account has `secretAccessor` on that one secret. For the
release workflow's migration checks, set the `PROD_DATABASE_URL` and
`PROD_DIRECT_URL` repository secrets to
`postgresql://postgres:<pw>@127.0.0.1:5432/postgres`: the workflow starts the
proxy on that address when the secret targets it. The deploy service account
needs `roles/cloudsql.client`.

**Development and tests.** Anything that writes (running the backend locally,
DB-backed tests) uses the local `scripts/dev-db.sh` database (Docker,
`localhost:5433`), never production: DB-backed tests treat any `127.0.0.1`
URL as local, so a proxied production URL would pass their guard.

**Migration history.** Production recorded four hand-applied migration names
(`20260824054854_fix_schema`, `20260824111610/…640/…650_fix_crit_schema`) for
dead `intentCategory` columns. They are committed as documented no-op
placeholders so `prisma migrate status` reports "up to date" everywhere and a
fresh database records the same history without recreating the columns.

## 12. Deploying `apps/estimator` (Tier 1) — opt-in, not yet deployed

The estimator is a separate, small Cloud Run service (no CuraEngine; ~855 MB
image, 1 vCPU / 512 MiB per `FDM-COSTING-RESEARCH.md` §3.2). The backend uses it
**only when `ESTIMATOR_SERVICE_URL` is set**; unset, `/pricing/calculate` keeps
calling slicer-service directly, so a backend release never depends on this
service existing.

The build context is the **repo root** (the image bundles
`apps/slicer-service/resources`, so its seeds are the same revision as the slicer
built from that commit):

```bash
docker build -f apps/estimator/Dockerfile -t $REGION-docker.pkg.dev/$PROJECT/fracktal/estimator:$SHA .
docker push  $REGION-docker.pkg.dev/$PROJECT/fracktal/estimator:$SHA
gcloud run deploy estimator --image=... --region=$REGION \
  --cpu=1 --memory=1Gi --min-instances=0 --concurrency=4 --timeout=300s \
  --no-allow-unauthenticated \
  --set-env-vars=SLICER_SERVICE_URL=<slicer-service url>,ESTIMATOR_TIER2_TIMEOUT_MS=120000
```

Order: slicer-service redeploy (§4) → estimator → then set the backend's
`ESTIMATOR_SERVICE_URL` (a new backend revision). Rollback = unset the variable.

Auth: the backend attaches a Google identity token (audience = the estimator
URL, override with `ESTIMATOR_OIDC_AUDIENCE`) to every call to an `https://`
estimator, so its service account needs `roles/run.invoker` on `estimator`.
If the estimator is unavailable (5xx, timeout, circuit open, auth failure),
`/pricing/calculate` prices from slicer-service directly instead of failing.
`SLICER_SERVICE_URL` on the estimator is what enables Tier 2; empty means every
`backend=auto` request answers from Tier 1 with a `fallback` block (the backend
then prices it provisionally with the margin buffer and flags large lines for
review — `docs/contracts/estimate.md` §4).

`POST /api/internal/estimates/reconcile-provisional` re-slices provisional lines
with Tier 2; it needs a caller (Cloud Scheduler, OIDC) — not created yet.

## 13. Monitoring and alerts (#201, since 2026-10-06)

Defined as code in `scripts/ops/setup_monitoring.py` — re-run it after any
change (idempotent: updates in place, never duplicates):

```bash
python scripts/ops/setup_monitoring.py --email fracktalworks3d@gmail.com --email you@example.com
```

| What | Alert when |
|---|---|
| Uptime: `backend /health` (includes the DB), `slicer-service`, `dfm`, the live site | failing from more than one region for 10 min |
| Cloud Run 5xx on backend / slicer-service / dfm / estimator | more than ~3 per minute for 5 min |
| Cloud SQL `fracktal-ops-db` | CPU or memory > 90 %, disk > 85 %, for 10 min |
| A production deploy (`deploy.yml`) fails | a `deploy-failure` GitHub issue is opened (or commented on) |

Every alert's text carries the rollback command and a link to recent
deploys. To add a recipient, pass another `--email` and re-run. Not covered
yet: the private estimator has no external uptime check (its failures show
as backend fallbacks / 5xx).

### Sentry (stack traces)

Every service sends unhandled exceptions and every `logger.error()` to
Sentry once it has a DSN: `backend`, `slicer-service`, `estimator`, `dfm`
(in DFM-Engine), and the browser app. Without a DSN the SDK is a no-op. Each
Cloud Run release is tagged with its revision (`K_REVISION`) and each
frontend release with its commit, so an error points at the exact deploy.

One Sentry project per service. To connect them:

1. For each of `backend`, `slicer-service`, `dfm`, `estimator`, store its
   DSN in Secret Manager as `sentry-dsn-<service>`:
   `printf '%s' "<dsn>" | gcloud secrets create sentry-dsn-backend --data-file=- --project calm-segment-184114`
2. Run `bash scripts/ops/setup_sentry.sh`. It attaches each DSN to the
   production service (`SENTRY_ENVIRONMENT=production`) and its staging
   twin (`staging`). The setup is one-time; deploys keep it.
3. Set the frontend's DSN (public by design) as the GitHub repository
   variable `SENTRY_DSN_FRONTEND`. The next frontend deploy bakes it in.
4. In Sentry, add an alert rule per project ("a new issue is created" →
   email the team).

## 14. Staging (since 2026-10-06)

Every merge to `main` goes to staging first; production only receives the
**same image** after it passes there (`.github/workflows/deploy.yml`).

| Piece | Staging | Isolation from production |
|---|---|---|
| Services | `backend-staging`, `slicer-service-staging`, `dfm-staging`, `estimator-staging` (scale to zero, max 1–2 instances) | own env and secrets (`staging-*` in Secret Manager) |
| Database | `fracktal_staging` on the shared `fracktal-ops-db` instance, role `staging_app` | `staging_app` is in no admin role and is denied on production tables (verified); no extra instance cost |
| Uploads | `gs://calm-segment-184114-uploads-staging` | separate bucket, objects auto-deleted after 14 days |
| Website | https://staging.fracktal-quotes.pages.dev (Cloudflare Pages branch `staging`) | built against the staging service URLs |
| Payments / email | none configured | staging can't charge cards or email customers |

Staff login for staging: `staging-admin@fracktal.local`, password in Secret
Manager `staging-admin-password`. Re-seed or reset staging by running the
seed scripts against `fracktal_staging` (as `staging_app`) through the
Cloud SQL proxy; never point a staging tool at the `postgres` database.
Every migration runs on staging first, destructive or not; production then
applies only additive ones automatically (section "Deploy" in deploy.yml).
# Retention Cleanup Job Deployment

The retention cleanup job is a Cloud Run Job that executes `apps/backend/scripts/run_retention_cleanup.py`. It uses the existing backend container image and runs in the same environment, with access to the same database and storage buckets.

## Overview
- **Service Name**: `retention-cleanup`
- **Container Image**: Reuses the production backend image.
- **Service Account**: Reuses the backend's runtime service account.
- **Trigger**: Cloud Scheduler (runs daily).
- **Execution**: The script handles its own pagination and API calls securely. 
- **Monitoring**: Covered by `scripts/ops/setup_monitoring.py` to alert if the job fails or hasn't succeeded in 48 hours.

## Initial Setup & Dry Run

Before deploying the destructive job to run automatically, you should deploy it as a dry-run to verify the output.

### 1. Create the Cloud Run Job (Dry Run)

This creates the job configured to run with the `--dry-run` flag. It does **not** inherit the `backend` service's settings: a Cloud Run Job has its own env, secrets and Cloud SQL attachment, so each is set here.

What the job needs (and only this):

| Setting | Value | Why |
|---|---|---|
| `DATABASE_URL`, `DIRECT_URL` | secret `fracktal-ops-db-url:latest` | schema.prisma reads both (`url`, `directUrl`); same secret as the backend service |
| `--set-cloudsql-instances` | `calm-segment-184114:asia-south1:fracktal-ops-db` | that secret uses the unix-socket form (`?host=/cloudsql/<connection>`); without the attachment the socket does not exist and the job can't connect. Only drop it if the URL is changed to a TCP host |
| `STORAGE_BACKEND`, `GCS_BUCKET` | `gcs`, `calm-segment-184114-uploads` | unset `STORAGE_BACKEND` means local disk: the job would "delete" files on its own ephemeral disk and remove their DB rows while the bucket keeps them |
| service account | the backend's runtime SA | needs `roles/storage.objectAdmin` on the bucket and `secretAccessor` on the secret (it has both) |
| `JWT_SECRET_KEY` | **not needed** | `retention_service` imports without it since 2026-12-29 (test: `test_retention_service_imports_without_jwt_secret_key`). If the dry run fails at import naming `JWT_SECRET_KEY`, the cleanup script itself imports the web app: fix the script, don't hand the job the JWT secret |

Always run `--dry-run` first, against production data, and read its counts before the job ever deletes anything.

```bash
# Ensure you are targeting the right project and region
PROJECT="calm-segment-184114"
REGION="asia-south1"
BACKEND_SA=$(gcloud run services describe backend --region=$REGION --format='value(spec.template.spec.serviceAccountName)')
BACKEND_IMAGE=$(gcloud run services describe backend --region=$REGION --format='value(spec.template.spec.containers[0].image)')

# Create the job with the --dry-run flag
gcloud run jobs create retention-cleanup \
  --project $PROJECT \
  --region $REGION \
  --image $BACKEND_IMAGE \
  --command "uv" \
  --args "run,python,scripts/run_retention_cleanup.py,--dry-run" \
  --service-account $BACKEND_SA \
  --set-cloudsql-instances "calm-segment-184114:asia-south1:fracktal-ops-db" \
  --set-secrets "DATABASE_URL=fracktal-ops-db-url:latest,DIRECT_URL=fracktal-ops-db-url:latest" \
  --set-env-vars "STORAGE_BACKEND=gcs,GCS_BUCKET=calm-segment-184114-uploads" \
  --max-retries 0 \
  --task-timeout 3600s
```

### 2. Execute and Review the Dry Run

Execute the job manually:

```bash
gcloud run jobs execute retention-cleanup --region $REGION --wait
```

Review the logs to see what files would be deleted:
```bash
gcloud beta run jobs logs tail retention-cleanup --region $REGION
```

You should see output similar to:
```
Retention cleanup dry-run
quote candidates inspected: 45
quote files eligible for deletion: 12
ordered files inspected: 0
ordered files eligible for deletion: 0
saved-project files skipped: 3
storage objects that would be deleted: 12
database rows that would be deleted: 12
errors: 0
```

## Destructive Deployment & Automation

Once the dry-run output is reviewed and confirmed to be correct, update the job to remove the `--dry-run` flag and attach a Cloud Scheduler trigger to run it daily.

### 1. Update the Job to Destructive Mode

```bash
gcloud run jobs update retention-cleanup \
  --region $REGION \
  --args "run,python,scripts/run_retention_cleanup.py"
```

### 2. Schedule the Job

Create a Cloud Scheduler job to trigger the Cloud Run Job every day at 3:00 AM IST (21:30 UTC).

```bash
gcloud scheduler jobs create http retention-cleanup-trigger \
  --location $REGION \
  --schedule "30 21 * * *" \
  --uri "https://${REGION}-run.googleapis.com/apis/run.googleapis.com/v1/namespaces/${PROJECT}/jobs/retention-cleanup:run" \
  --http-method POST \
  --oauth-service-account-email $BACKEND_SA
```

## Updating the Job Image

Whenever the backend image is updated, the Cloud Run Job image needs to be updated as well if you want the job to use the latest code. Since the cleanup script rarely changes, it doesn't need to be updated on every single backend deploy, but it is good practice to keep them in sync.

To update the image to the latest backend image:
```bash
gcloud run jobs update retention-cleanup \
  --region $REGION \
  --image $(gcloud run services describe backend --region=$REGION --format='value(spec.template.spec.containers[0].image)')
```

*(Note: If you automate this, you can add it as a step to `.github/workflows/deploy.yml` right after the backend is deployed).*
