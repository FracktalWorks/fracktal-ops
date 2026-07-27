# Smoke Test — Fracktal OPS

Two layers: the **API smoke script** (2 minutes, automatable) and the
**browser walkthrough** (5 minutes, human eyes). Run both before merging
anything that touches the quote pipeline, and after every deploy.

## Layer 1 — API smoke script

```bash
# services required: backend :8001, slicer :8002 (docker), dfm :8006
cd apps/backend
uv run python ../../scripts/smoke.py
```

20 checks: service health · auth guards (401s) · upload → slicer + DFM +
audit row · density-correct material slicing (CF-Nylon 1.14) · DFM
auto-orient speed (<30 s) · pricing breakdown (machine time + margin) ·
**live config edit changes the next quote with no restart** · SLS
zero-support invariant · checkout math (GST + courier) · cleanup of all
SMOKETEST data. Exit code 0 = pass.

## Layer 2 — browser walkthrough (http://localhost:8080)

Pre-flight: type-check with `npx tsc -b` (never `--noEmit`: it checks nothing here); `apps/frontend/.env` present (see `.env.example`), dev server
restarted after any env change, hard refresh.

1. **Upload** — drag a real STL → card appears, 3D preview loads, DFM
   panel shows overhang %/manifold within ~30 s. No red console errors
   (the `Skipping price … no slicer analysis yet` debug line is expected
   before first Calculate).
2. **Configure** — pick application → process (FDM) → material → color →
   resolution → density. Each step reveals the next.
3. **Calculate** — spinner → real breakdown (material + machine time +
   support + labor + margin all non-zero). DevTools Network shows
   `POST :8002/analyze` then `POST /api/pricing/calculate`.
4. **Config sensitivity** — switch material (e.g. PLA → CF-Nylon) and
   re-Calculate → price changes; switch precision → measured print time
   changes (it re-slices).
5. **Admin knob** — `/admin` → Pricing Engine → set
   `default_margin_percent` to 60 → re-Calculate on the part → price
   jumps. Set it back.
6. **Order** — add to cart → checkout → order number appears; order
   visible under `/orders` and in the internal portal.
7. **DFM Blocker** — upload a model that critically fails DFM (e.g., massive 
   overhangs or score < 50) → The Calculate button is replaced by a red 
   "Critical Printability Issues" banner and a "Request Manual Review" button.
8. **Oversize/edge** (optional) — upload a >bed-size model: today this
   quotes on defaults (fit-check lands with workstream C); note behavior.

Failures: capture console + Network tab + `docker logs slicer-service`
before fixing — evidence first, then patch.
