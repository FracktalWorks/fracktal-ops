# AWS Migration Plan — Render/Cloudflare Pages → AWS

**Status: planned, not started.** Nothing described here has been built.
This is the target architecture for when the app graduates out of
test-mode QA on Render/Cloudflare Pages (see `docs/RENDER-DEPLOY.md`/
`docs/CLOUDFLARE-PAGES-DEPLOY.md` for the current deploy) into real
production traffic at scale.

## Trigger condition

Don't start this migration until **both**:

1. The current Render/Cloudflare Pages deploy has been through a full
   round of the post-deployment bug bash (`docs/TEAM-TASKS.md`'s
   "🧭 Post-deployment bug bash — team assignments") with no open
   severe findings, and
2. Real usage (or realistic load testing) has actually shown Render's
   free/low tiers are the constraint — not moved preemptively just
   because AWS is "more production-grade." Render's real, documented
   limits are: no private networking on the free tier (`RENDER-DEPLOY.md`
   §1), fixed 512MB memory ceilings per free service, and cold-start
   sleep on idle. If none of those have actually bitten in practice,
   moving early just adds AWS's own operational overhead (VPCs, IAM,
   ECS task defs, ALBs) for no real gain yet.

## Why AWS, when the time comes

- **Real private networking.** All three backend-ish services
  (`backend`/`slicer-service`/`dfm`) can talk over VPC security groups
  instead of public `.onrender.com` URLs — closes a gap this repo's own
  docs flag today (`RENDER-DEPLOY.md`: "Render's free tier has no private
  networking anyway").
- **Right-sized memory for `dfm`.** `RISKS-AND-GOTCHAS.md` G-3's real,
  documented risk — a 100MB-class STL in `trimesh` "can occupy several
  GB" and will OOM a 512MB container — gets a real fix (a properly sized
  Fargate task) instead of "start free and hope." Pair this with the
  triangle-count-ceiling/decimation fix G-3 also prescribes; a bigger
  container raises the ceiling on the same unbounded-input problem, it
  doesn't remove it.
- **No cold starts, real autoscaling.** Fargate services stay warm and
  scale on real load instead of Render free's sleep-on-idle behavior.
- **Already containerized.** Every service already has a working
  Dockerfile (`apps/backend`, `apps/slicer-service`, `apps/dfm`) — the
  migration is "run the same image somewhere else," not a rewrite.

## Target architecture (draft — confirm before building)

| Service | Today (Render/CF Pages) | AWS target | Notes |
|---|---|---|---|
| `frontend` | Cloudflare Pages (static, edge CDN) | **S3 + CloudFront** | Closest like-for-like: same static-build-to-edge-CDN shape. AWS Amplify Hosting is the lower-ops alternative if the team would rather trade a little cost/control for simpler CI/CD — worth a real comparison at decision time, not assumed here. |
| `backend` | Render free web service | **ECS Fargate**, behind an **ALB** | Stateless FastAPI, scales on request count/CPU. VPC-private to slicer-service/dfm; only the ALB is public. |
| `slicer-service` | Render free web service | **ECS Fargate** | CPU-bound (CuraEngine subprocess) — size the task's vCPU for real slice workloads, not the free tier's assumption. Autoscale on CPU utilization; a real slice is synchronous and blocking per request. |
| `dfm` | Render free web service (separate `DFM-Engine` repo, submodule-pinned here) | **ECS Fargate**, sized ≥2–4GB memory | The one real risk today — see G-3 above. Deploy story stays the same shape (independent repo/pipeline, pinned by SHA), just a different target. |
| Postgres + file storage | Supabase (external, unchanged since before this deploy existed) | **Unchanged by default** | This migration is about compute/hosting, not the database. Moving to RDS is a separate, independent decision — don't bundle it into this migration unless there's a real reason (e.g. wanting DB and compute in the same VPC for latency/cost). Revisit only if asked. |
| Secrets | Render/Cloudflare Pages env vars | **AWS Secrets Manager** (or SSM Parameter Store for non-sensitive config) | Rotate everything on the move — don't copy today's env vars verbatim, especially the Supabase `service_role` key already flagged as standing security debt (`TEAM-TASKS.md` E3.4). |
| CI/CD | Render/CF Pages git-push auto-deploy | **GitHub Actions → ECR → ECS deploy** | Existing `.github/workflows/{backend,slicer-service,frontend}-tests.yml` test gates stay as-is; add a deploy job per service once this migration actually starts. |
| Domain/TLS | `*.onrender.com` / `*.pages.dev` | **Route 53 + ACM**, real domain | First time this app has a real custom domain — decide the domain before this stage, not during it. |
| Logs/metrics | Render's built-in dashboard | **CloudWatch Logs + Metrics** | Pairs with the still-open Sentry item (`TEAM-TASKS.md`) for error tracking specifically. |

## Phased approach (once triggered)

1. **Stand up AWS infra in parallel — don't touch Render yet.** VPC,
   ECS cluster, ECR repos, task definitions, ALB, S3+CloudFront for the
   frontend. Push the same Docker images already built for Render.
2. **Wire cross-service env vars for the new URLs/private networking**
   (same category of step as the Render deploy's `SLICER_SERVICE_URL`/
   `DFM_SERVICE_URL` wiring, just VPC-internal endpoints this time).
3. **Run `scripts/smoke.py` against the AWS stack** — same script, same
   "don't commit the URL edit" pattern already established this session.
4. **Parallel-run both stacks** for a real burn-in period before cutover
   — cheap insurance against an AWS-specific bug (IAM permission gaps,
   security group misconfig) surfacing only under real traffic.
5. **DNS cutover** (Route 53) once the AWS stack has been verified stable.
6. **Decommission the Render services and Cloudflare Pages project**
   only after cutover has held for a real observation window — don't
   delete the fallback immediately.

## Open decisions to make when this actually starts

- S3+CloudFront vs. AWS Amplify Hosting for the frontend (cost/ops
  tradeoff, not decided here).
- Whether Postgres/storage moves off Supabase too, or stays external
  indefinitely (default assumption above: stays).
- Real AWS account/billing setup, IAM structure, and who owns it —
  organizational decision, not a technical one, needs Pavan.
- Approximate monthly cost at expected real scale — AWS at production
  sizing is not a free tier the way Render's starting point was; get a
  real estimate (Fargate task sizing × instance count, ALB, CloudFront,
  data transfer) before committing, not after.

## Explicitly not in scope for this doc

Rewriting any service, changing the database, or changing the DFM/
slicer/pricing architecture — this is a hosting-platform migration only,
same containers, same code.
