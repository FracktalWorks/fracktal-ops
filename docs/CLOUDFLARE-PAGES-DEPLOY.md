# Cloudflare Pages Deploy — `frontend`

Target: `apps/frontend` only. `backend`, `slicer-service`, and `dfm` all
run on GCP Cloud Run (`docs/GCP-CLOUD-RUN-DEPLOY.md`) — this split
(frontend on Cloudflare's edge, the other three as containers) costs
effectively $0 for `frontend`: it's a plain static SPA (Vite build, no
SSR), so there's no server to pay for at all.

Project: `fracktal-quotes` (**Direct Upload**, no Git connection). Live
domains: `fracktal-quotes.pages.dev` and the custom domain
`fracktal-quotes.appliedadditive.com` (DNS: a CNAME at Hostinger pointing to
`fracktal-quotes.pages.dev`). Staging: `staging.fracktal-quotes.pages.dev`.

**Why Direct Upload (2026-10-06, postmortem #346).** The old project,
`fracktal-frontend`, was connected to GitHub. Cloudflare's builder can't clone
the private `apps/dfm` submodule, so every one of its 44 Git builds failed.
Its automatic deployments were paused, and Cloudflare permanently labels such
a project "Paused". That label was mistaken for an outage five times. A
Direct Upload project has no Git builds and no "Paused" state. **Never
connect this project to Git.** It would bypass staging and the checks below.
If the site looks down, check the site itself (`curl -I` the domain, the
Cloud Monitoring uptime alert) and the latest `deploy.yml` run, not a
dashboard badge.

**Deploys are automatic (since 2026-10-05).** Every push to `main` runs
`.github/workflows/deploy.yml` ("Deploy (production)"); there is nothing to
click. It uploads the built site with `wrangler pages deploy`, so it is the
only thing that changes the live site. For
a push that touches `apps/frontend` (or `apps/backend`) it does the whole
procedure for backend **and** frontend together: tests, a
production migration check, a 0%-traffic backend revision with route
checks (`scripts/release-check.sh`), traffic shift with automatic backend
rollback, the frontend build with the URLs below, the Pages deploy, and a
live-bundle check. Deploy them together — the frontend and backend
must move as a pair (the upload route is `PUT` and staff routes live under
`/api/internal` from `main` onward; an old backend answers 405/404 to a new
frontend and vice versa). Secrets it needs are listed at the top of that
file. The manual steps below are for emergencies only (a by-hand upload is
overwritten by the next push to `main`).

## 1. Build with the real backend URLs baked in

Vite bakes `VITE_*` vars into the static JS bundle at **build** time, not
runtime — set them as shell env vars immediately before building, every
time:

```
VITE_API_URL=https://backend-<hash>.asia-south1.run.app/api
VITE_BACKEND_URL=https://backend-<hash>.asia-south1.run.app
VITE_SLICER_API=https://slicer-service-<hash>.asia-south1.run.app
VITE_DFM_API=https://dfm-<hash>.asia-south1.run.app
VITE_RAZORPAY_KEY_ID=<same test-mode public key backend's RAZORPAY_KEY_ID uses>
```

Get the real Cloud Run URLs via `gcloud run services list --project=calm-segment-184114 --region=asia-south1`
if they've changed. Then, from `apps/frontend`: `npm run build` (output
goes to `dist`, Vite's default — no `outDir` override in
`vite.config.ts`).

## 2. Deploy

```
npx wrangler pages deploy dist --project-name=fracktal-quotes --branch=main
```

Prints a per-deploy preview URL (`https://<hash>.fracktal-quotes.pages.dev`)
immediately; the `.pages.dev` alias and custom domain update within
seconds to a couple of minutes (Cloudflare's edge cache — has been
observed taking up to ~90s on the custom domain specifically while the
`.pages.dev` alias updates instantly; not a failed deploy if the custom
domain lags briefly).

## 3. Verify

1. Confirm the new bundle hash is live: `curl -s https://fracktal-quotes.appliedadditive.com/ | grep -o 'assets/index-[A-Za-z0-9]*\.js'`
   and compare against `dist/`'s actual output filename.
2. Open the live URL, DevTools → Network open, walk the upload →
   configure → Calculate → order journey (same as `docs/SMOKE-TEST.md`
   Layer 2) — confirms the baked-in `VITE_*` URLs are correct and CORS
   is genuinely working from a real browser origin (the one check
   `scripts/smoke.py` can't do — it doesn't send a browser `Origin`
   header).
3. If `backend`'s `CORS_ALLOWED_ORIGINS` doesn't already include both
   the `.pages.dev` domain and the custom domain, every API call from
   the deployed frontend will fail CORS in the browser even though
   `curl` against the same endpoint works fine — update and redeploy
   `backend` if so.
4. CI: `.github/workflows/frontend-tests.yml` already gates every PR
   touching `apps/frontend/**` regardless of hosting platform — nothing
   to change here, just confirm it's still green.

## Per-PR previews

Every PR that touches `apps/frontend` gets its own site,
`https://pr-<number>.fracktal-quotes.pages.dev`, from
`.github/workflows/frontend-preview.yml`. It's built against the **staging**
services (staging database, no payments, no emails) and linked in one PR
comment that updates on every push. `backend-staging` allows these origins
through `CORS_ALLOWED_ORIGIN_REGEX=^https://(staging|pr-[0-9]+)\.fracktal-quotes\.pages\.dev$`.
Production leaves that variable unset. Previews never touch production.

## Upgrade path

No paid tier needed at current traffic — Cloudflare Pages' free tier
(unlimited bandwidth, 500 builds/month) has no meaningful ceiling for a
SPA this size. Revisit only for Cloudflare-specific paid features (WAF
rules, advanced analytics), not for capacity reasons.
