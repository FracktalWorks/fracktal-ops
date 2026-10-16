# Contract — `POST /estimate`

> **Retired 2026-10-16 (#391).** The Tier 1 estimator was removed from pricing on
> 2026-10-14 and deleted (code, CI, Cloud Run services, secrets) on 2026-10-16:
> every FDM price is a real CuraEngine slice. Kept for the record; the measured
> research stays in `docs/research/fdm-costing/`.

**Version:** 1.0 · **Producer:** Track B (`apps/estimator`) · **Consumer:** Track A (`apps/backend`)
**Spec background:** [`../ESTIMATION-ENGINE.md`](../ESTIMATION-ENGINE.md)

The single entry point for *how much material and how long*. One contract, two
backends. The caller does not choose the physics — it states the job and reads
`source` to learn which engine answered.

---

## 1. Tier policy

**For FDM, CuraEngine is primary. The parametric estimator is the fallback.**

| `backend` | Behaviour |
|---|---|
| `slicer` | Tier 2 only. FDM only. Errors if unavailable. |
| `estimator` | Tier 1 only. Always available, sub-second. Used for live preview and every non-FDM process. |
| `auto` *(default)* | **FDM:** try Tier 2; on failure or timeout fall back to Tier 1 and set `fallback` in the response. **Non-FDM:** Tier 1 directly — no slicer exists for those. |

Live price preview calls with `backend=estimator` because Tier 2 is too slow to
sit behind a slider. The binding quote calls with `backend=auto`.

---

## 2. Request

```jsonc
{
  "fileRef": "https://storage/...signed...",   // or multipart file upload
  "fileFormat": "stl",                          // stl | obj | 3mf | step | iges

  // ── Geometry framing — BOTH ARE REQUIRED. See RISKS-AND-GOTCHAS G-1, G-2 ──
  "scale": {
    "unit": "mm",                               // mm | cm | m | in
    "factor": 1.0                               // extra explicit scale, default 1.0
  },
  "orientation": {                              // applied by the CALLER before
    "rotationXDeg": 0,                          // slicing; echoed here so the
    "rotationYDeg": 90,                         // estimate records its own pose
    "rotationZDeg": 0
  },

  "process": "fdm",                             // fdm|sla|dlp|sls|mjf|dmls
  "quantity": 1,

  "parameters": {                               // resolved by the backend from
    "layerHeightMm": 0.2,                       // Machine + Material + ParameterSet
    "lineWidthMm": 0.42,
    "wallCount": 3,
    "topLayers": 4,
    "bottomLayers": 3,
    "infillPercent": 20,
    "infillPattern": "gyroid",
    "supportEnabled": true,
    "supportAngleDeg": 50,
    "supportDensityPercent": 15,
    "supportPattern": "zigzag",
    "supportType": "normal",                    // normal | tree
    "adhesionType": "skirt",                    // skirt | brim | raft | none
    "initialLayerHeightMm": 0.25
  },

  "machine": {
    "machineId": "uuid",
    "slicerPrinterId": "julia_advanced",        // Tier 2 profile key (FDM only)
    "estimatorProfileKey": "julia_advanced",    // Tier 1 kinematics
    "qualityProfileKey": "julia_advanced_std",
    "nozzleDiameterMm": 0.4,
    "buildVolumeMm": [280, 280, 300],
    "speeds": { "wall": 45, "innerWall": 60, "skin": 40,
                "infill": 80, "support": 60, "travel": 150 },
    "accelerationMmS2": 2000,
    "jerkMmS": 12,
    "minLayerTimeS": 5,
    "startupTimeS": 240
  },

  "material": {
    "materialId": "uuid",
    "slicerMaterialKey": "cf-nylon",            // MUST be sent — audit P1-3
    "densityGCm3": 1.16,
    "wasteFactor": 0.08,
    "speedMultiplier": 1.0,
    "printTempC": 260,
    "bedTempC": 80
  },

  "calibration": {                              // passed in, never looked up here
    "timeA": 1.04, "timeB": 120, "massA": 1.01,
    "samples": 63,
    "envelope": { "maxHeightMm": 180, "maxVolumeMm3": 400000 }
  },

  "mode": "fast",                               // fast | exact
  "backend": "auto",
  "timeoutMs": 120000,
  "idempotencyKey": "uuid"                      // see G-19
}
```

### 2.1 Required-field rules

- **`scale` and `orientation` are mandatory.** There is no implicit default. A
  caller that does not know the units must resolve them before calling — the
  estimator will not guess. This is what prevents G-1.
- **The caller applies the rotation to the mesh** before sending. CuraEngine's CLI
  cannot rotate. The `orientation` block is recorded, not executed.
- **`slicerMaterialKey` is required for FDM.** Omitting it is a `400`, not a
  silent PLA default.
- **Unknown keys in `parameters` are a `400`.** Silent-ignore is the failure mode
  that hid the `materialKey` bug for months (G-11).

---

## 3. Response

Identical shape from both tiers.

```jsonc
{
  "geometry": {
    "volumeMm3": 12432.5,
    "surfaceAreaMm2": 9821.3,
    "boundingBoxMm": [84.1, 40.2, 22.0],          // AABB in the given orientation + scale
    "boundingBoxVolumeMm3": 74387.0,              // ← billing basis for powder beds
    "orientedBoundingBoxMm": [84.1, 40.2, 21.4],  // minimal OBB, reference only
    "orientedBoundingBoxVolumeMm3": 72354.6,
    "heightMm": 22.0,                             // → layer count
    "packingRatio": 0.167,                        // volumeMm3 / boundingBoxVolumeMm3
    "triangleCount": 18204,
    "isWatertight": true,
    "geometryHash": "sha256:…",                   // of the ORIENTED, SCALED mesh
    "unitWarning": null                            // set when the bbox looks implausible
  },
  "estimate": {
    "printTimeSeconds": 15120,
    "layers": 110,
    "partVolumeMm3": 11890.2,
    "supportVolumeMm3": 2140.7,
    "massGrams": 34.2,
    "supportMassGrams": 6.1,
    "buildSharePercent": null,                  // powder-bed only
    "partsPerBuild": null,                      // powder-bed only, for G-13
    "estimatedMachineTimeSeconds": null,        // volume path — convenience only,
                                                // the pricing engine is authoritative
    "timeByFeature": { "wall": 6420, "skin": 3110, "infill": 3980,
                       "support": 1180, "travel": 430 },
    "volumeByFeature": { "wall": 5210, "skin": 2980, "infill": 3700 }
  },
  "source": "slicer",                           // slicer | estimator
  "fallback": null,                             // set when auto fell back — see §4
  "confidence": {
    "level": "measured",                        // measured | calibrated |
                                                // uncalibrated | extrapolating
    "expectedErrorPercent": 5,
    "calibrationSamples": 63,
    "warnings": []
  },
  "settingsEcho": {                             // Tier 2 only — see §5
    "verified": true,
    "divergences": []
  },
  "engineVersion": "slicer-1.4.2",
  "computeMs": 8420,
  "cacheHit": false
}
```

### 3.0 Two response shapes, one schema

Which fields are populated depends on the process, not on the caller.

| Process | Populated | Null |
|---|---|---|
| **FDM** | `printTimeSeconds`, `layers`, `partVolumeMm3`, `supportVolumeMm3`, `massGrams`, `timeByFeature`, `volumeByFeature` | `buildSharePercent`, `partsPerBuild` |
| **SLA · DLP · SLS · MJF · DMLS** | `geometry.*` (all volumes), `layers`, `partsPerBuild`, `estimatedMachineTimeSeconds` | `timeByFeature`, `volumeByFeature`, `massGrams` *(mass is derived by pricing from volume × density)* |

**The volume path returns geometry, not money and not time-as-truth.** The four
quantities that matter are `volumeMm3`, `boundingBoxVolumeMm3`, `heightMm` and
`surfaceAreaMm2`; the pricing engine turns them into cost using admin rates
(`../PRICING-ENGINE-SPEC.md` §3.2). `estimatedMachineTimeSeconds` is returned as a
convenience when time rates are passed in, but **the pricing engine owns those
rates and its number is authoritative.**

For volume-based processes the request needs far less: `parameters` reduces to
`layerHeightMm` (for layer count) plus any process-specific toggles. Sending FDM
keys such as `wallCount` or `infillPercent` on an SLS request is a `400`.

### 3.1 Cache key

The estimator caches on the **full** tuple, not just geometry (G-20):

```
geometryHash + scale + orientation + all parameters + machine profile
             + material key + mode + backend/source + engineVersion
```

An `engineVersion` bump invalidates. A fixed bug must never keep serving its old
answer from cache.

---

## 4. Fallback semantics — Cura primary, parametric backup

When `backend=auto` and Tier 2 fails, the response carries:

```jsonc
"source": "estimator",
"fallback": {
  "attemptedBackend": "slicer",
  "reason": "timeout",                 // timeout | unavailable | error | invalid_output
  "detail": "no response in 120000 ms",
  "retryable": true,
  "retryAfterS": 300
}
```

**The caller (Track A) must then:**

1. Apply the `fallback_margin_buffer_percent` `EngineSetting` (default 10 %) so a
   fallback quote is never systematically cheaper than a sliced one.
2. Mark the `QuoteLine` `provisional` and surface it to the customer as an
   indicative price with a confirmation window.
3. If the line value exceeds `fallback_manual_review_threshold`, route to a human
   instead of auto-quoting.
4. **Enqueue an async retry.** On success, compare:
   - within the confidence band → silently promote to `sliced`, keep the price;
   - outside the band → flag for review before production; if an order already
     exists, notify internal staff with the delta.

Item 4 is not optional. Without it a brief outage permanently degrades every
quote made during it. See `RISKS-AND-GOTCHAS.md` G-5.

---

## 5. Settings verification (Tier 2 only)

CuraEngine silently ignores settings it does not recognise — `TEAM-TASKS.md` B0
records identical G-code from `infillPercent=5` and `infillPercent=80`.

After every slice the estimator **parses the G-code header and compares the echoed
settings against what was requested.** Any divergence populates
`settingsEcho.divergences` and, for pricing-relevant settings, **fails the
request** rather than returning a confidently wrong number.

```jsonc
"settingsEcho": {
  "verified": false,
  "divergences": [
    { "key": "infill_sparse_density", "requested": 80, "applied": 20 }
  ]
}
```

---

## 6. Errors

| Status | Meaning | Caller action |
|---|---|---|
| `400` | invalid input — unknown parameter, missing `scale`/`orientation`, missing `slicerMaterialKey` | fix the call; this is a bug |
| `409` | settings verification failed (§5) | do not price; alert |
| `413` | mesh exceeds the triangle/size ceiling (G-3) | offer decimation or route to a human |
| `422` | mesh unusable — not watertight enough to section | route to repair or a human |
| `503` | Tier 2 unavailable and `backend=slicer` was demanded | retry with `auto` |
| `504` | timeout | `auto` already fell back; `slicer` should retry later |

---

## 7. Also available

```http
GET /estimator/profiles
```

Returns the printer, quality and material profile keys that actually resolve, for
both tiers. **The admin machine/material forms are validated dropdowns backed by
this** — it is what makes it impossible to save a configuration the engines cannot
run (audit P1-2).

```jsonc
{
  "slicerPrinterIds": ["julia_basic", "julia_advanced", "julia_pro_dual"],
  "estimatorProfileKeys": ["julia_basic", "julia_advanced", "…"],
  "qualityProfileKeys":  ["julia_advanced_std", "…"],
  "materialKeys": ["pla", "petg", "abs", "cf-nylon"],
  "slicerHealthy": true
}
```
