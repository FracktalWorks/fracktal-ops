# Cloudflare Pages Deploy — `frontend`

For the person driving the Cloudflare dashboard. Target: `apps/frontend`
only — `backend`, `slicer-service`, and `dfm` deploy on Railway per
`docs/RAILWAY-DEPLOY.md`, not here. This split (frontend on Cloudflare
Pages, the other three on Railway) was chosen 2026-08-18 for a low-cost
test-mode deploy: `apps/frontend` is a plain static SPA (Vite build →
nginx in its Dockerfile, no SSR, no server-side requirement) that costs
nothing to host at the edge, versus paying for Railway compute it doesn't
need.

**Do this after** `docs/RAILWAY-DEPLOY.md` §2 (backend/slicer-service/dfm
deployed) — this doc's build-time env vars need those three services'
real public URLs.

## 1. Create the Pages project

Cloudflare dashboard → Workers & Pages → Create → Pages → Connect to Git
→ select this repo (`fracktal-ops`), branch `main`.

**Build settings:**
- Root Directory: `apps/frontend`
- Build command: `npm run build`
- Build output directory: `dist` (Vite's default — confirmed no `outDir`
  override in `apps/frontend/vite.config.ts`)

Cloudflare Pages builds directly from `npm run build`'s static output —
`apps/frontend/Dockerfile`/`nginx.conf` are Railway/Docker-specific and
unused here, left in the repo for that fallback path (see
`docs/RAILWAY-DEPLOY.md`'s header note).

## 2. Environment variables (build-time, not runtime)

Settings → Environment Variables (Production), set **before** the first
build — Vite bakes `VITE_*` into the static JS bundle at build time, so
any change needs a new build, not just a restart, same rule as the
Railway path would have had:

- `VITE_API_URL` = `https://<backend>.up.railway.app/api`
- `VITE_BACKEND_URL` = `https://<backend>.up.railway.app`
- `VITE_SLICER_API` = `https://<slicer-service>.up.railway.app`
- `VITE_DFM_API` = `https://<dfm>.up.railway.app`
- `VITE_RAZORPAY_KEY_ID` = the same test-mode public key backend's
  `RAZORPAY_KEY_ID` uses (public key only, never the secret — see
  `apps/backend/.env.example`'s Razorpay block)

Use the **public** Railway domains from `docs/RAILWAY-DEPLOY.md` §2 step
2 — the browser calls `slicer-service` and `dfm` directly
(`src/lib/api.ts`'s `slicerClient`/`dfmClient`), not only through
`backend`, so it needs addresses reachable from the public internet, not
Railway's private `.railway.internal` networking.

## 3. Deploy, then close the loop with backend

1. Trigger the first build/deploy. Note the real `*.pages.dev` domain
   Cloudflare assigns (or a custom domain if one's mapped).
2. Go back to `docs/RAILWAY-DEPLOY.md` §2 step 4: set `backend`'s
   `CORS_ALLOWED_ORIGINS` to this real Cloudflare Pages domain, redeploy
   backend. Without this, every API call from the deployed frontend fails
   CORS in the browser even though `curl` against the same endpoint works
   fine.

## 4. Verify

1. Open the deployed `*.pages.dev` URL, DevTools → Network open, walk the
   upload → configure → Calculate → order journey (same as
   `docs/SMOKE-TEST.md` Layer 2) — confirms the baked-in `VITE_*` URLs
   are correct and CORS is genuinely working from a real browser origin
   (this is the one check `scripts/smoke.py` can't do — it doesn't send
   an `Origin` header the way a browser does).
2. Place a real test order with `payment.method="card"` or `"upi"` and
   complete Razorpay's hosted test checkout — confirms `VITE_RAZORPAY_KEY_ID`
   is correctly wired end to end, not just present in the build.
3. CI: `.github/workflows/frontend-tests.yml` already gates every PR
   touching `apps/frontend/**` regardless of hosting platform — nothing
   to change here, just confirm it's still green.

## Upgrade path

No paid tier needed at QA/internal-testing traffic levels — Cloudflare
Pages' free tier (unlimited bandwidth, 500 builds/month) has no
meaningful ceiling for a SPA this size. Revisit only if this project ever
needs Cloudflare-specific paid features (WAF rules, advanced analytics),
not for capacity reasons.
