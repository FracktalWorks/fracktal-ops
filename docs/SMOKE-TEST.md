# Fracktal OPS Smoke Test

Use this after pulling a branch, changing pricing/upload/DFM/slicer code, or restarting the local stack.

## Required Services

Confirm these are running before the smoke:

| Service | URL |
| --- | --- |
| Frontend | `http://localhost:8080` |
| Backend | `http://127.0.0.1:8001/` |
| Slicer | `http://127.0.0.1:8002/health` |
| DFM | `http://127.0.0.1:8005/health` |

## API Smoke

Run from the backend app so `uv` and `apps/backend/.env` are used:

```powershell
cd apps/backend
uv run python ../../scripts/smoke.py
```

Expected result:

```text
20/20 checks passed
```

The script verifies:

- unauthenticated customer/admin guards return `401`
- STL upload returns slicer analysis, DFM data, and an upload audit id
- direct slicer request uses the same card payload shape, including `materialKey`
- CF-Nylon mass uses density `1.140 g/cm3`
- DFM auto-orient returns quickly without slicer-scoring timeout
- `POST /api/pricing/calculate` returns non-zero unit price, machine time, and margin
- Admin Pricing Engine margin edits affect the next quote without restart
- SLS process pricing has zero support cost
- checkout creates an order with GST and delivery
- smoke-test customer/order/file rows are cleaned up

## Browser Smoke

1. Open `http://localhost:8080` and hard refresh.
2. In DevTools, confirm the served bundle includes:
   - `VITE_API_URL=http://localhost:8001/api`
   - `VITE_BACKEND_URL=http://localhost:8001`
   - `VITE_SLICER_API=http://localhost:8002`
   - `VITE_DFM_API=http://localhost:8005`
3. Drop a real STL on the customer home page.
4. Confirm the card renders a 3D preview, DFM panel, and slicer estimates.
5. Select material, infill, precision, and quantity.
6. Click Calculate.
7. In Network, confirm Calculate hits `POST /api/pricing/calculate`.
8. Confirm the breakdown shows non-zero material, machine time, margin, and total.
9. Change material or precision and Calculate again; the price should change.
10. Add to cart, checkout, and confirm an order row exists in the backend DB.

Record a short screen capture of the browser pass and attach it to the PR.
