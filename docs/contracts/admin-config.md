# Contract — Admin Configuration API

**Version:** 1.0 · **Producers:** Track A (routes, audit) + Track B (resolution, preview)
**Consumer:** Track C (admin console)
**Spec background:** [`../PRICING-ENGINE-SPEC.md`](../PRICING-ENGINE-SPEC.md) §4–5

Everything an admin can change that affects a customer's price. Structured so the
frontend can render a technology tab it has never seen before.

---

## 1. Self-describing settings — the key idea

The admin console does **not** hardcode field lists. It renders whatever the API
describes. Adding a sixth technology is then a data migration, not a frontend
project.

```http
GET /api/admin/engine/settings?scope=global
GET /api/admin/engine/settings?scope=process&processId=<uuid>
```

```jsonc
{
  "settings": [
    { "key": "default_margin_percent", "value": 25.0,
      "unit": "%", "minValue": 0, "maxValue": 200,
      "label": "Default margin",
      "description": "Applied to every quote unless the material overrides it.",
      "group": "commercial",
      "lastChanged": { "at": "2026-07-12T09:14:00Z", "by": "vijay",
                       "from": 20.0, "to": 25.0 }
    }
  ]
}
```

`unit`, `minValue`, `maxValue` and `description` already exist as columns and are
currently unused by the UI. **Surface all four** — they are what turns a grid of
unlabelled numbers into something an admin can safely operate.

---

## 2. Staged edits — one atomic save

Today each field PATCHes independently, so a multi-field change is N silent
events and a half-applied state is possible.

```http
POST /api/admin/engine/preview        # dry run — see §3
POST /api/admin/engine/apply          # atomic commit of the whole change set
```

```jsonc
// both take the same body
{ "changes": [ { "scope": "global", "key": "default_margin_percent", "value": 30 },
               { "scope": "process", "processId": "…",
                 "key": "packing_efficiency", "value": 0.11 } ],
  "reason": "Q3 margin review",
  "idempotencyKey": "uuid" }
```

`apply` writes one `EngineConfigAudit` row for the whole set, invalidates the
config cache, and returns the new values. Partial application is not possible.

---

## 3. Impact preview — the feature that makes this a console

```jsonc
// POST /api/admin/engine/preview → 200
{
  "samplePart": { "fileName": "bracket_v3.stl", "materialName": "PETG",
                  "currentUnitPrice": 124000, "newUnitPrice": 130200,
                  "deltaPercent": 5.0 },
  "backtest": { "windowDays": 30, "quoteCount": 214,
                "meanDeltaPercent": 4.7,
                "worstDeltaPercent": 11.2,
                "quotesCrossingMinimum": 3 },
  "warnings": ["3 quotes would newly hit the ₹150 minimum"],
  "buildEconomics": null        // powder-bed only, see §5
}
```

An admin should never change margin without seeing what it does to a real part
and to the last 30 days of quotes. Track B owns the computation; it is a pure
function over stored `QuoteLine` snapshots, so it needs no re-slicing.

---

## 4. Technology-scoped resources

Materials, machines and parameter sets live **inside** a technology. A flat
"Materials" page across five technologies is unusable the moment the second one
goes live.

```http
GET    /api/admin/processes                        → tabs, with isLive
GET    /api/admin/processes/:id/machines
POST   /api/admin/processes/:id/machines
PATCH  /api/admin/machines/:id
GET    /api/admin/processes/:id/materials
POST   /api/admin/processes/:id/materials
PATCH  /api/admin/materials/:id
GET    /api/admin/processes/:id/parameter-sets
GET    /api/admin/processes/:id/post-processing
GET    /api/admin/processes/:id/dfm-rules
GET    /api/admin/charges
GET    /api/admin/calibration?machineId=&materialId=
GET    /api/admin/audit?scope=&from=&to=
POST   /api/admin/audit/:id/revert
```

### 4.1 Profile keys are validated, never free text

Machine and material forms resolve their options from
`GET /estimator/profiles` (see [`estimate.md`](./estimate.md) §7). **Saving a key
the engines cannot load is a `422`.** This is what closes audit P1-2 — today an
admin can create a printer the slicer has never heard of and nothing complains
until a customer gets a wrong price.

```jsonc
// 422
{ "code": "unresolvable_profile", "field": "slicerPrinterId",
  "message": "julia_mk9 is not available in slicer-service",
  "detail": { "available": ["julia_basic", "julia_advanced", "julia_pro_dual"] } }
```

### 4.2 Machine

```jsonc
{ "id": "uuid", "processId": "uuid", "name": "Julia Advanced #2",
  "slicerPrinterId": "julia_advanced",      // Tier 2, FDM only
  "estimatorProfileKey": "julia_advanced",  // Tier 1 kinematics
  "qualityProfileKey": "julia_advanced_std",
  "qualityProfileIsBorrowed": true,         // warn in the UI — backlog #20
  "buildVolumeMm": [280, 280, 300], "nozzleDiameterMm": 0.4,
  "depreciationPerHour": 9500, "powerWatts": 350,     // paise
  "effectiveRatePerHour": 12000,                       // derived, read-only
  "isAvailable": true, "isAutoSelectable": true,
  "materialIds": ["uuid", "uuid"],                     // certification — G-26
  "calibration": { "samples": 63, "timeA": 1.04, "residualPercent": 6.2 } }
```

`effectiveRatePerHour` is returned computed so staff can see
`depreciation + power × electricity + overhead` resolve to one number without
doing the arithmetic themselves.

### 4.3 Go-live checklist

```http
GET  /api/admin/processes/:id/readiness
POST /api/admin/processes/:id/publish
```

```jsonc
{ "ready": false,
  "checks": [
    { "id": "has_material", "label": "At least one material with a real rate",
      "passed": true,  "blocking": true },
    { "id": "packing_measured", "label": "Packing efficiency measured, not defaulted",
      "passed": false, "blocking": true },
    { "id": "calibration_samples", "label": "≥10 calibration samples",
      "passed": false, "blocking": true,
      "waiver": "quote_on_request" }
  ] }
```

`publish` returns `409` while any blocking check fails. A process may go live with
`quote_on_request` as an explicit waiver — the engine computes, a human approves.
**DMLS carries that waiver permanently until calibrated.** This is the mechanism
that stops an uncalibrated process quietly quoting customers.

---

## 5. Powder-bed build economics

For SLS/MJF, cost is dominated by the build, not the part. Preview and the
internal quote view both expose it, because "this part occupies 6 % of a build
costing ₹42,000" is the only way the allocation is legible.

```jsonc
"buildEconomics": { "buildCost": 4200000, "buildHours": 18.5,
                    "partsPerBuild": 17, "thisPartSharePercent": 6.0,
                    "packingEfficiency": 0.10 }
```

---

## 6. Live-quote exposure (G-17)

```http
GET /api/admin/exposure
```

```jsonc
{ "unexpiredQuoteValue": 42000000,
  "pricedAtSupersededRates": { "count": 61, "value": 8400000,
                               "materials": ["PETG", "CF-Nylon"] } }
```

When material costs move, someone needs to see how much live quoted value is
exposed at the old rates. Cheap to compute from snapshots; expensive to discover
the hard way.

---

## 7. Authorization

| Endpoint group | internal | admin |
|---|---|---|
| `GET` config | read | read |
| `POST`/`PATCH` config, `apply`, `publish`, `revert` | ✗ | ✓ |
| `preview` | ✓ | ✓ |
| `exposure`, `calibration` | ✓ | ✓ |

Every write is audited with actor, timestamp, and before/after. Non-negotiable
once more than one person can change pricing.
