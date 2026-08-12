# Live end-to-end audit — customer → backend → slicer-service/DFM → internal

**Date:** 2026-08-11
**Method:** Not a code read. All 4 services were already running locally
(backend :8001, slicer-service :8002, DFM :8006, frontend :5173) and were
driven together with a real Playwright browser session against the live
stack — real file upload, real DFM call, real CuraEngine slice, real
Postgres writes — then the resulting rows were queried directly from the
DB and cross-checked against exactly what the internal portal's own code
renders. Root causes below are cited to `file:line`, not inferred.

**Trigger:** the founder asked directly whether customer-requested
parameter values (material/precision/infill/supports/orientation) reach
the internal team at all — this pass exists to answer that with evidence,
not reassurance.

---

## Summary

| # | Finding | Severity | Status |
|---|---|---|---|
| 1 | Precision/quality tier the customer picked never reaches the order internal staff see | **High** | Confirmed, root-caused |
| 2 | Support-structures on/off never reaches internal, and is internally inconsistent even in the raw data | **High** | Confirmed, root-caused |
| 3 | Applied orientation (rotation) never reaches internal, not even in raw data internal could read | **Medium** | Confirmed, root-caused |
| 4 | Supabase storage's real per-file ceiling (50MB) is below what every service advertises (100MB) | **High** | Confirmed, partially fixed live |
| 5 | `MachineMaterial` / `ParameterSet` / `EngineConfigAudit` admin tabs have full CRUD but zero effect on any real quote | **Medium** | Confirmed |
| 6 | Machines/Processes/Pricing Engine/Materials/Overrides/Settings are invisible to the `internal` role (admin-only) | Info (by design, but undocumented) | Confirmed |
| 7 | Machine auto-selection actually works on a real customer quote | ✅ Not a bug | Confirmed live |
| 8 | Material, infill %, and quantity correctly reach and render on the internal order view | ✅ Not a bug | Confirmed live |
| 9 | No console errors, no failed network calls, no service crashes across the full happy-path run | ✅ Not a bug | Confirmed live |

---

## 1. Precision/quality tier is lost before it reaches internal

**What the customer did (live, this test):** selected "High (0.12mm)" in
the Resolution step.

**What internal sees:** nothing. `OrderItem.precisionLabel` and
`precisionOptionId` are both `null` in the DB row this order actually
created, and `InternalOrderDetail.tsx`'s item line doesn't render
precision at all even when it is present (`[process, material, color,
infill].filter(Boolean).join(' • ')` —
[InternalOrderDetail.tsx:387-390](apps/frontend/src/pages/internal/InternalOrderDetail.tsx#L387-L390)
— precision was never in that list to begin with).

**Root cause, confirmed via live data:** the quote's own `configJson`
correctly recorded `"precisionId": "2"` — but that's a short numeric UI
keyword, not the real `PrecisionOption` UUID. `create_order_from_quote_lines`
guards against exactly this shape mismatch and, on failure, **silently
drops the label instead of falling back to anything**:

```python
# apps/backend/app/services/orders.py:131-141
precision_label = None
raw_precision_id = config.get("precisionId")
if raw_precision_id:
    try:
        uuid.UUID(str(raw_precision_id))
    except ValueError:
        raw_precision_id = None          # "2" fails here, silently
if raw_precision_id:
    prec = await db.precisionoption.find_unique(where={"id": raw_precision_id})
    if prec:
        precision_label = prec.label
```

The comment already self-documents the root cause: *"InlinePartCard.tsx
sends the raw UI keyword ('1'/'2'/'3') as precisionId, never a UUID."* The
**price itself is unaffected** — `pricing.py`'s own precision resolution
does a real UUID/label/keyword fuzzy match
([pricing.py:362-376](apps/backend/app/api/routes/pricing.py#L362-L376))
and correctly applied the "High" multiplier in this test. This is purely
a **display/traceability gap**: staff cannot tell what quality tier a
customer paid for, on an order that was in fact priced correctly for it.

**Fix shape:** either have `InlinePartCard.tsx` also send the real
`precisionOptionId` UUID (it already has it — `precisionOptionId` state
exists, see
[InlinePartCard.tsx:1318-1320](apps/frontend/src/components/parts/InlinePartCard.tsx#L1318-L1320)
— it's `config.precisionId` in the API payload that's the numeric
keyword, a separate field from the UUID state), or have
`create_order_from_quote_lines` fall back to keyword/label matching the
same way `pricing.py` already does instead of requiring a strict UUID.

---

## 2. Support-structures toggle is lost, and inconsistent even internally

**What the customer did (live, this test):** explicitly turned the
"Support Structures" toggle ON (confirmed before/after checkbox state:
`false` → `true`).

**What's actually in the DB for the same quote line:**
```
configJson.supportEnabled = true       ← what the customer actually chose
QuoteLineItem.supportType  = "none"    ← the dedicated schema column, same row
```

Two fields on the *same* `QuoteLineItem` disagree with each other.
`supportType` is a real, purpose-built enum column
([schema.prisma:451](apps/backend/prisma/schema.prisma#L451)) but nothing
in the `/pricing/calculate` route ever writes to it — grepped
`apps/backend/app/api/routes/pricing.py` for `supportType`: zero matches.
It just sits at its Prisma `@default(none)` forever, regardless of what
the customer picked. Separately, `OrderItem` (what `InternalOrderDetail.tsx`
actually renders) has **no support-related column at all**, and the
component never reads it from `configJson` either. Net effect: **internal
staff have no way to know whether a customer wants support material
generated**, through either the API response or the screen they use.

**Fix shape:** write `supportType`/a boolean from
`request.config.supportEnabled` when creating the `QuoteLineItem` in
`pricing.py`, and add the field to `OrderItem` (or read it off the linked
`QuoteLineItem` in `create_order_from_quote_lines`, same pattern already
used for `precisionLabel`) so it survives into what internal actually sees.

---

## 3. Applied orientation (rotation) is lost the same way

**What the customer did (live, this test):** clicked "Apply
Recommendation" on the DFM auto-orient panel, applying `[0°, 90°, 0°]`.

**What's in the DB:** `configJson.rotationYDeg = 90.0` — correctly
captured in the raw JSON blob. But there is no rotation column on either
`QuoteLineItem` or `OrderItem`, and `InternalOrderDetail.tsx` never reads
`configJson` at all. A part that was reoriented specifically to reduce
supports/improve printability shows up to internal staff identically to
one printed in its default orientation.

**Severity note:** lower than #1/#2 because orientation doesn't change
price and mostly affects DFM/printability, not billing — but it's the
same underlying pattern (data reaches `configJson`, never reaches
anything internal actually looks at) and worth fixing alongside the other
two rather than separately.

---

## 4. Supabase's real upload ceiling is 50MB, not the 100MB every service advertises

(Root-caused earlier this session from a live teammate report — included
here for completeness since it's part of the same "does the whole
pipeline actually agree with itself" question.)

`apps/backend/app/api/routes/upload.py`, `apps/dfm`, `apps/slicer-service`,
and both frontend upload forms are all consistently set to a 100MB limit.
Tested live against the actual Supabase project: raising the `models`
bucket's `file_size_limit` to 100MB was rejected outright (400) by
Supabase's own API; 50MB was accepted. **The project's real global storage
ceiling is 50MB** — a plan-tier setting, not a bucket setting. Raised the
bucket from its previous 40MB to that real 50MB ceiling live during this
session (a real improvement), but every "100MB" constant in the app is
still promising something the storage backend won't currently accept for
files between 50–100MB. Needs either a Supabase plan/dashboard change to
actually raise the project ceiling, or all four "100MB" constants lowered
to 50MB to stop overpromising.

---

## 5. Admin config with zero effect on any real quote

Grepped the entire backend for consumers of three tables that have full
CRUD admin pages:

- `MachineMaterial` (admin "Overrides" tab) — referenced only in
  `engine_config.py`'s own CRUD route. `select_machine()` and
  `pricing_engine.py` never read it.
- `ParameterSet`, `EngineConfigAudit` — same pattern, schema + admin CRUD
  exist, zero consumers anywhere outside their own route file.

An admin can set a machine/material override in the dashboard today and
it will never touch a customer's price. This matches (and independently
reconfirms against current code, not just the doc) what `CLAUDE.md`'s
Sandhanam section already flagged.

---

## 6. Machines/Processes/Pricing Engine are invisible to the `internal` role

Raised directly by the founder this session. Confirmed: `navigation.ts`
gates Materials/Machines/Infill/Pricing Engine/Overrides/Settings to
`allowedRoles: ['admin']` only
([navigation.ts:50-56](apps/frontend/src/config/navigation.ts#L50-L56)),
enforced again in `ProtectedRoute.tsx`. An `internal`-role login never
sees these tabs or their routes. Deliberate role separation, not a bug —
but it means nobody using internal-only credentials can ever view (let
alone edit) machine/process/pricing config, which may not match what
"internal" was intended to mean day-to-day. Flagged as a product decision,
not fixed.

---

## 7–9. What's confirmed actually working (live, not just read)

- **Machine auto-selection is real.** The test part's bounding box
  (40×40×60mm) was correctly persisted at upload time
  (`UploadedFile.boundingBoxX/Y/Z`), which triggered
  `machine_selection.select_machine()` for real (confirmed: the request
  returned 200 with a real machine-time cost, not the 400
  "nothing fits" `explain_no_fit()` would raise). `resolvedMachine: null`
  in the JSON response is deliberate customer-facing masking
  ([pricing.py:143-148](apps/backend/app/api/routes/pricing.py#L143-L148),
  `_is_staff_caller`), not a sign that selection failed — verified by
  reading the actual gating code, not guessed from the null.
- **Material, infill %, and quantity all correctly survive** the full
  round trip from customer wizard → `QuoteLineItem` → `OrderItem` →
  rendered internal UI. `TPU 85A`, `20% infill`, and `qty: 3` all showed
  up correctly on the internal order.
- **No errors anywhere in the happy path.** Zero failed network requests,
  zero JS console errors, zero uncaught page errors across upload → DFM
  analyze → slice → price → guest checkout. The only console output was
  benign headless-Chromium GPU driver noise (`GL_CLOSE_PATH_NV` /
  "GPU stall due to ReadPixels"), not an application issue.

---

## Scope not covered in this pass

- **Color selection** — the test script's swatch selector accidentally
  hit an unrelated "Rename project" button instead of a real color
  swatch (both happened to have a `title` attribute), so `color` came
  back `null` in this run for a reason unrelated to the app. Needs a
  redo with a corrected selector before drawing any conclusion about
  color specifically.
- **Logged-in customer checkout** (only guest confirm-order was
  exercised here — checkout's own auth-header path was already fixed
  and verified separately earlier this session).
- **Internal Quote Builder path** (`Approve & Create Quote` →
  reanalyze/requote) — a different code path
  ([customer.py:393-425](apps/backend/app/api/routes/customer.py#L393-L425))
  that *does* correctly resolve `precisionLabel` today (it looks up the
  precision by UUID directly from the internal builder's own state, which
  never has the numeric-keyword problem #1 describes) — worth confirming
  that path stays correct if #1's fix touches shared code.
- Admin console pages (Materials/Infill/Precision/Settings field-by-field)
  were not individually re-walked this pass; only the three decorative
  tables in finding #5 were confirmed via grep.
