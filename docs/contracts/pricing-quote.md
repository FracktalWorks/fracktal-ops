# Contract — `POST /api/pricing/quote`

**Version:** 1.0 · **Producers:** Track A (route, auth, persistence) + Track B (cost model)
**Consumer:** Track C (frontend)
**Spec background:** [`../PRICING-ENGINE-SPEC.md`](../PRICING-ENGINE-SPEC.md)

Replaces today's stateless `POST /api/pricing/calculate`. The critical difference:
**this endpoint persists a `QuoteLine` and returns its id.** Order creation accepts
only that id. The client never asserts a price (audit P0-1).

---

## 1. The internal seam between Track A and Track B

Frozen in week 0 so both can build behind it:

```python
# apps/backend/app/services/pricing_engine.py    ← Track B owns this file
def price_quote_line(
    estimate: EstimateResult,      # verbatim from POST /estimate
    resolved: ResolvedConfig,      # output of the 6-level resolution chain
    dfm: DfmResult | None,         # snapshotted, never re-fetched
    quantity: int,
    customer_agreement: CustomerAgreement | None,
) -> PricedLine: ...
```

```python
# apps/backend/app/api/routes/pricing.py         ← Track A owns this file
#   auth · ownership · idempotency · calls the estimator ·
#   calls price_quote_line() · persists QuoteLine · shapes the response
```

Track A may call `price_quote_line` with a stub returning fixed numbers until
Track B lands it. Track B tests it directly with fixture inputs and needs no route.

---

## 2. Request

```jsonc
{
  "fileId": "uuid",
  "projectId": "uuid|null",
  "processId": "uuid",
  "materialId": "uuid",
  "machineId": "uuid|null",           // null → auto-select cheapest that fits
  "colour": "black",
  "parameters": {                      // only keys valid for this process —
    "layerHeightMm": 0.2,              // see PRICING-ENGINE-SPEC §3.7
    "infillPercent": 20,
    "supportEnabled": true,
    "finish": "as_printed"
  },
  "quantity": 2,
  "scale": { "unit": "mm", "factor": 1.0 },     // REQUIRED — see G-1
  "orientation": "recommended",                  // "recommended" | "as_uploaded"
                                                 // | explicit {rotationXDeg,...}
  "preferSliced": true,                          // false → live-preview estimate
  "idempotencyKey": "uuid"                       // REQUIRED on every call — G-19
}
```

**`preferSliced: false`** is the live-preview path: Tier 1 only, sub-second, and
it still persists a `QuoteLine` (marked `preview`) so nothing is ever priced off
the record. Preview lines expire in an hour and are never orderable.

---

## 3. Response

```jsonc
{
  "quoteLineId": "uuid",
  "status": "priced",                  // priced | provisional | review | blocked
  "estimate": {
    "printTimeSeconds": 15120, "massGrams": 34.2, "supportMassGrams": 6.1,
    "layers": 110, "buildSharePercent": null,
    "source": "slicer",                // slicer | estimator
    "orientation": { "rotationYDeg": 90 },
    "machine": { "id": "uuid", "name": "Julia Advanced #2" }
  },
  "breakdown": [
    { "term": "material", "amount": 31400,
      "basis": "34.2 g × ₹8.50/g × 1.08 waste",
      "resolvedFrom": "material:CF-Nylon" },
    { "term": "support", "amount": 2590,
      "basis": "6.1 g × ₹8.50/g × 0.5", "resolvedFrom": "global" },
    { "term": "machine", "amount": 50400,
      "basis": "4.20 h × ₹120/h", "resolvedFrom": "machine:Julia Advanced #2" },
    { "term": "setup", "amount": 5000,
      "basis": "₹100 ÷ 2 units", "resolvedFrom": "global" },
    { "term": "postProcessing", "amount": 4000,
      "basis": "support removal, 8 min × ₹300/h", "resolvedFrom": "process:fdm" }
  ],
  "cost": 96280,                       // paise, always
  "marginPercent": 35,
  "margin": 33700,
  "unitPrice": 129980,
  "quantity": 2,
  "lineTotal": 259960,
  "minimumApplied": false,
  "charges":   [],                     // surcharges from DfmRule / splitting
  "discounts": [],                     // from a CustomerPricingAgreement
  "confidence": { "level": "measured", "expectedErrorPercent": 5 },
  "gate": {
    "action": "auto",                  // auto | warn | review | block
    "dfmScore": 92, "dfmVerdict": "pass",
    "reasons": [],
    "helpChannels": null               // populated when action is review|block
  },
  "expiresAt": "2026-08-29T00:00:00Z",
  "versions": { "pricing": "3.0.0", "estimator": "slicer-1.4.2", "dfm": "2.4.0" }
}
```

### 3.1 Money rules

- **All amounts are integer paise.** No floats anywhere near currency.
- Compute at full precision; **round once at `lineTotal`**; derive the displayed
  `unitPrice` from it. `round(unit) × qty` and `round(unit × qty)` diverge
  visibly at quantity 100 (G-15).
- `cost + margin` may not equal `unitPrice` when `minimumApplied` is true. Say so
  in the UI rather than letting it read as an arithmetic error.

### 3.1b Volume-based breakdowns

Non-FDM lines carry the same eight terms, derived from volume. The `basis` string
must show the arithmetic so staff can check it:

```jsonc
{ "term": "material",  "amount": 71140,
  "basis": "62.4 cc × ₹7.60/cc × 1.50 refresh", "resolvedFrom": "material:PA12" },
{ "term": "occupancy", "amount": 92340,
  "basis": "486.0 cc bounding box × ₹1.90/cc",  "resolvedFrom": "process:sls" },
{ "term": "machine",   "amount": 44440,
  "basis": "375 layers × 10 s + 62.4 cc × 4 s = 1.11 h × ₹400/h",
  "resolvedFrom": "machine:SLS #1" },
{ "term": "support",   "amount": 0,
  "basis": "powder bed is self-supporting",     "resolvedFrom": "process:sls" }
```

`estimate` additionally carries `boundingBoxVolumeMm3`, `partVolumeMm3`,
`packingRatio` and `partsPerBuild` for these processes, so the UI can explain why
a hollow part costs what it does.

### 3.2 `resolvedFrom`

Every term names the config level that supplied its rate — `global`,
`process:fdm`, `machine:<name>`, `material:<name>`, `customer:<name>`, or
`override:<user>`. This is what makes a quote explainable to a customer and
debuggable by an engineer. **It is not optional.**

---

## 4. Statuses and what the UI does

| `status` | Meaning | Frontend behaviour |
|---|---|---|
| `priced` | sliced or calibrated-estimate; orderable | show price, enable Checkout |
| `provisional` | Tier 2 fell back to Tier 1 (see `estimate.md` §4) | show price, label **"indicative — confirmed within 1 hour"**, allow ordering |
| `review` | low confidence, DFM warn, or over the fallback threshold | show what we know, promote the human hand-off, **disable Checkout** |
| `blocked` | hard DFM flag or unusable geometry | no price; show reasons + repair/split/human options |

`gate.helpChannels` is populated for `review` and `blocked`:

```jsonc
"helpChannels": {
  "chat": true, "call": "+91…", "email": "quotes@fracktal.in",
  "slaHours": 4,
  "prefilledContext": "project 07 · manifold.stl · DFM 31 · 3 thin-wall regions"
}
```

---

## 5. Errors

| Status | Meaning |
|---|---|
| `400` | invalid parameter for this process, missing `scale`, missing `idempotencyKey` |
| `403` | the file or project does not belong to this session/user |
| `409` | idempotency key replay with different content |
| `422` | geometry unusable — route to repair |
| `429` | rate limited (G-22) |
| `503` | estimator unavailable and no fallback possible (non-FDM) |

---

## 6. Ordering a quote line

Belongs to [`orders.md`](./orders.md), restated because it is the whole point:

```
POST /api/orders   { items: [{ quoteLineId, quantity }], delivery, payment }
```

The server re-derives every total from the persisted `QuoteLine`s. **There is no
price field in any inbound order payload.** A line that is expired, already
consumed, `preview`, `review`, `blocked`, or owned by someone else is rejected.
