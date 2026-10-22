# apps/frontend — agent contract

Owns the customer portal (`src/pages/customer`), the merged Internal+Admin staff
dashboard (`src/pages/internal`, `src/pages/admin`), the public DFM check page,
the 3D viewer (`src/components/quote/ModelViewer.tsx`, R3F) and client state
(`src/store/*`, Zustand). Deployed to Cloudflare Pages by `deploy.yml` only.

## Commands (from `apps/frontend`)

- Setup: `npm ci`
- One directory: `npx vitest run src/lib` (71 tests, ~12 s)
- All unit tests: `npm test` · type-check: `npx tsc -b` (~17 s) · build: `npm run build`
- E2E (Playwright, mocked backend): `npm run test:e2e`
- `npm run lint` is not in CI and reports existing errors on `main`; don't treat
  them as yours, and don't fix them in an unrelated PR.

## Rules

- UI follows `DESIGN_SYSTEM.md` and `.agents/AGENTS.md` (Fracktal red `#f25e50`,
  Montserrat / JetBrains Mono, 6px radius).
- Prices come from the backend (`/pricing/calculate` via `src/lib/api.ts`); never
  compute or fake a price client-side.
- `src/types/api-schema.d.ts` is generated: regenerate it, don't hand-edit it.
- Staff API calls go to `/api/internal/*`; the `Admin*.tsx` file names are
  historical, not a permission boundary.
- `VITE_*` values for production live in Cloudflare/CI, not in a committed
  `.env.production`.
