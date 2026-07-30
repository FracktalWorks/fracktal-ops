# Contract — DFM Service

**Version:** 1.0 · **Producer:** the DFM repository *(separate repo)* · **Consumers:** Track A, Track B

The DFM engine moves out of this repository. It answers one question — *is this
printable, and in what orientation* — and returns a score. It does **not** price,
does **not** estimate time, and is **never** called by the frontend directly.

---

## 1. Request

```http
POST /analyze
```

```jsonc
{
  "fileRef": "https://storage/...signed...",
  "fileFormat": "stl",
  "scale": { "unit": "mm", "factor": 1.0 },   // REQUIRED — G-1 applies here too
  "process": "fdm",
  "materialKey": "cf-nylon",                   // drives per-material thresholds
  "thresholds": {                              // optional explicit overrides;
    "minWallMm": 1.2,                          // omit to use the material's own
    "overhangAngleDeg": 45
  },
  "autoOrient": true
}
```

**`materialKey` must be sent.** Audit backlog item 22 records that the customer
flow's DFM call never passes it, so every part is checked against the global
2 mm / 45° default regardless of material. A CF-Nylon part that can hold 1.2 mm
walls is failed against PLA's threshold.

---

## 2. Response

```jsonc
{
  "score": 46,                        // 0–100 composite
  "verdict": "warn",                  // pass | warn | fail
  "orientation": {
    "rotationXDeg": 0, "rotationYDeg": 90, "rotationZDeg": 0,
    "scoreInThisOrientation": 71,
    "baseContactRatio": 0.34          // stability guard — see below
  },
  "checks": [
    { "id": "thin_wall", "severity": "warning", "count": 3,
      "detail": "3 regions below 2.0 mm",
      "faceIndices": [1204, 1205, 3310] }     // powers the 3D overlay
  ],
  "flags": ["non_manifold"],          // HARD flags — block automated pricing
  "engineVersion": "dfm-2.4.0",
  "computeMs": 1840
}
```

### 2.1 Hard flags

`flags` are categorically different from a low `score`. A flag means *we cannot
responsibly price this at all*: `non_manifold`, `zero_volume`, `oversize`,
`suspect_units`. The pricing engine maps any flag to `gate.action = "blocked"`
regardless of score.

---

## 3. How consumers must use it

**Track A (orchestrator):**

1. Call DFM **before** the estimate — its orientation is an input to pricing.
2. **Snapshot** `score`, `verdict`, `orientation`, `flags` and `engineVersion`
   onto the `QuoteLine`. Never re-fetch at order time: a DFM version bump would
   retroactively change a quote's gate decision (G-21).
3. If DFM is unreachable, **do not quote silently** — estimate in the uploaded
   orientation, mark the line `review`, and route to a human.

**Track B (estimator):**

- Never calls DFM. The backend passes the orientation in. Two independent
  services, one coordinator — either can be replaced without touching the other.
- May reuse DFM's overhang face data for support estimation when it is provided;
  otherwise computes its own.

**Track C (frontend):**

- Never calls DFM directly. Both because the public `/dfm-check` rate limit would
  throttle real customers, and because a shared exemption secret cannot live in
  browser JavaScript.
- Uses `checks[].faceIndices` to highlight failing geometry in the 3D viewer.
  This data already exists and is currently only used by the public tool.

---

## 4. Orientation is a priced parameter

The single most important consequence of this contract, and a verified defect
today (`RISKS-AND-GOTCHAS.md` G-2): **nothing currently applies DFM's recommended
rotation to the mesh before slicing.**

The required flow:

```
DFM returns rotationYDeg: 90
      │
      ▼
backend APPLIES the rotation to the mesh          ← CuraEngine cannot rotate
      │
      ▼
POST /estimate  { orientation: {...}, ... }        ← estimate is for THAT pose
      │
      ▼
QuoteLine records the transform it priced
      │
      ▼
production job card shows it; the shop downloads the ORIENTED mesh
```

If the customer declines the recommendation, re-estimate in the pose they chose.
A part printed in a different orientation than it was quoted in produces a wrong
margin *and* a corrupted calibration sample.

---

## 5. Repo split checklist

Track B owns the migration (`ROADMAP.md` P2-10):

- [ ] Move `apps/dfm` to its own repository with an independent release cycle
- [ ] Freeze this contract; publish a versioned OpenAPI schema
- [ ] **Consumer-side contract tests in this repo** — a DFM change that breaks
      this shape must fail *our* CI, not surface in production
- [ ] Keep the public `/dfm-check` tool and its per-IP rate limit with the service
- [ ] Keep the internal-key exemption so server-to-server calls are not throttled
- [ ] Record `dfmVersion` on every `QuoteLine`
- [ ] `apps/dfm/HOW_IT_WORKS.md` and the `dfm-engine` skill travel with the repo
