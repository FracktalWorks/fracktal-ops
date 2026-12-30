# apps/backend — agent contract

Owns the HTTP API (`main.py`, `app/api/routes/*`), pricing (`app/services/pricing_engine.py`,
`process_models.py`, `precision.py`), orders/checkout/payments, auth (JWT + roles),
file storage, and the consumer side of DFM (`app/services/dfm_*.py`, `routes/dfm.py`).
Talks to slicer-service and the DFM engine over HTTP only (`SLICER_SERVICE_URL`,
`DFM_SERVICE_URL`).

## Commands (from `apps/backend`)

- Setup: `uv sync --frozen` then `uv run prisma generate`
- One suite: `JWT_SECRET_KEY=local-test uv run python -m unittest test_pricing_engine.py`
  (63 tests, ~6 s)
- CI selection (every `test_*.py` except the live-DB three):
  `JWT_SECRET_KEY=local-test uv run python -m unittest $(ls test_*.py | grep -v -x -E 'test_(customer_quotes|quote_status|quotes_list)\.py')`
- Migration drift check (read-only): `uv run prisma migrate status`
- After changing a Pydantic model the frontend uses: `uv run python export_openapi.py`,
  then `npm run generate:api-types` in `apps/frontend`.

## Rules

- **DB-backed tests go through `local_db_guard.py`** and must point at a local
  Postgres (`bash scripts/dev-db.sh up` from the repo root). A test run against
  the shared cloud DB once left fake materials visible to customers.
- **Schema**: Track A owns `prisma/schema.prisma`. New migrations come from
  `prisma migrate dev` on a local DB, run by a human, and are applied to prod
  automatically on merge. Agents don't write under `prisma/migrations/`.
- Declare `response_model=` on new routes; a key returned in a dict but missing
  from the declared model is silently dropped (this has hidden real fields twice).
- Convert, round and format money only through `app/services/money.py`
  (rupees ↔ integer paise, GST and shipping constants); don't add new literals.
- Every price comes from a real slice; don't reintroduce estimated pricing.
- Never send slicer-service or DFM more than `FORWARD_MAX_BYTES` (31 MiB) of
  file bytes: Cloud Run refuses the request. Bigger files go by storage key
  (`ENGINES_READ_FROM_STORAGE`) or to staff (`AUTO_PRICE_MAX_BYTES`, 422
  `LARGE_FILE`); see `app/api/core/upload_limits.py`. An engine's storage
  failure (`app/services/engine_storage.py`) is not an outage: keep it out
  of the circuit breakers.
- Don't run: `seed_*.py`, `backfill_process_family.py`, `scripts/*.py` other than
  `verify_db_restore.py`. They write to whatever `DATABASE_URL` points at.
