# Pricing Engine V2 — Architecture Proposal

> **[Superseded, 2026-07-31]** Mostly replaced by the founder's
> `docs/PRICING-ENGINE-SPEC.md` (six-level config resolution chain,
> `POST /api/pricing/quote`, `QuoteLine` persistence) and
> `docs/ESTIMATION-ENGINE.md`. Two things here are still genuinely useful
> and don't appear in the new docs:
> - The config tables this proposal designed (`EngineSetting`/
>   `ProcessParameter`/`DfmRule`/`PostProcessingCharge`) are **already live**
>   in the DB (Phase 1 shipped 2026-07-10, see `CLAUDE.md` backlog item 19) —
>   the new spec assumes config-driven pricing without saying which tables
>   already exist for it.
> - **B10** below (open reviewer questions) is not re-decided by the new
>   docs — B10.1 (split-plan UX) is still the open question
>   `docs/TEAM-TASKS.md`'s E5.2 points at.
>
> Read the new docs first; come back here only for B10 or to see which
> config tables predate the new spec.

**Status:** PROPOSAL — for team review before implementation
**Author:** Engineering (with Claude), 2026-07-10
**Reviewers:** _add yourselves_
**Baseline:** branch `fix/architecture-p0-p2` @ `c1501b9d` (multi-process models, material-centric slicing, machine-owned economics — all merged/pushed)

---

## Part A — High-Level Design (HLD)

### A1. Executive summary

We quote 3D-printed parts across 7 processes (FDM, SLA, DLP, SLS, MJF,
PolyJet, Vacuum Casting). FDM — our own Julia fleet — is priced from a real
CuraEngine slice (measured time/mass/support). The other six run
first-principles cost models. This proposal covers the next evolution:

1. **Config-driven engine** — every business parameter (thresholds, rates,
   process constants, charges) moves from hardcoded constants to
   admin-editable database rows.
2. **Quote-time accuracy** — re-slice FDM parts with the customer's *actual*
   configuration and chosen orientation (today the upload-time slice at
   fixed 20% infill / 0.2 mm / julia_basic is priced regardless of what the
   customer selects).
3. **Machine-fit & split-plan** — detect parts larger than any bed, compute
   a sectioning plan, and price the joining/post-processing labor.
4. **DFM rule engine** — measurements stay in code; per-process thresholds
   and reactions (warn / surcharge / consult / block) become config rows.
5. **Calibration loop** — capture actuals per order and tune parameters
   monthly, so accuracy improves with every job we run.

### A2. Goals / non-goals

**Goals**
- G1: No pricing-relevant constant lives in code. Finance changes a number
  in the admin portal; the next quote uses it. No deploy.
- G2: An FDM quote is computed from a slice of the *same geometry,
  orientation, material, infill, and layer height* that production will run.
- G3: Oversized parts never silently fail or silently quote wrong — they get
  a split plan + charges, or route to consultation.
- G4: Every DFM reaction (block/warn/surcharge/consult) is a per-process
  policy row, not an `if` statement.
- G5: Analyzer services (slicer, DFM) remain stateless and horizontally
  scalable; the backend is the single owner of policy.
- G6: A feedback loop exists: quoted vs. actual, per process, reviewed
  monthly.

**Non-goals (this proposal)**
- Build-packing/nesting simulation for SLS/MJF (roadmapped separately as
  "accuracy ladder level 2 for powder bed" — Phase 5+).
- Payments, storefront theming, routesheets (separate Phasio-parity tracks).
- CNC/injection molding (not offered).

### A3. Guiding principles

1. **Physics in code, policy in the database.** Geometry math, slicing, and
   G-code parsing are never admin-editable. Thresholds, rates, factors, and
   reactions always are.
2. **Measure > simulate > calibrate.** Prefer a real slice; else sweep the
   real geometry; else a parametric model whose constants are calibrated
   against shop actuals. Never a magic constant that nobody owns.
3. **Each entity owns its economics.** Material → density + ₹/g.
   Machine → ₹/hr + build volume. Process → physics model + multiplier.
   Pricing composes; it does not own any of these numbers.
4. **Stateless analyzers.** Slicer/DFM receive all parameters per request.
   Config lives only in the backend (cached), so analyzers scale trivially.
5. **Every fallback is visible.** Unknown material → PLA default *with*
   `source: "default"` flagged. Unknown process → FDM. No silent guessing.

### A4. System context (target state)

```
                       ┌────────────────────────── ADMIN PORTAL ──────────────┐
                       │ Materials · Printers · Processes · Engine Settings   │
                       │ DFM Rules · Post-Processing Charges · Calibration    │
                       └──────────────────────────────┬───────────────────────┘
                                                      │ writes (invalidates cache)
                                                      ▼
┌──────────┐   upload    ┌─────────────────────────────────────────────┐
│ CUSTOMER │────────────▶│  BACKEND :8001  (policy owner, orchestrator)│
│ /internal│  configure  │  ┌─────────────┐  ┌────────────────────┐    │
│  portal  │◀───────────▶│  │ Config cache │  │ Quote pipeline     │    │
└──────────┘   quote     │  └─────────────┘  │ 1 fit-check        │    │
                         │        │          │ 2 DFM rule eval    │    │
     thresholds/params   │        ▼          │ 3 orientation      │    │
     injected per request│   Postgres        │ 4 slice @ config   │    │
                         │  (Supabase)       │ 5 price compose    │    │
                         └───────┬───────────┴──────────┬─────────┘    │
                                 │                      │               
                    ┌────────────┴───┐         ┌────────┴────────┐      
                    │ DFM :8006      │         │ SLICER :8002    │      
                    │ stateless      │         │ stateless       │      
                    │ mesh checks    │         │ CuraEngine +    │      
                    │ + layer sweep* │         │ material library│      
                    └────────────────┘         └─────────────────┘      
                                                    (*Phase 5)
```

### A5. The quote pipeline (target)

```
upload ──► geometry + SHA-256 hash ──► audit row (uploaded_files)
   │
   ├─► DFM checks (thresholds from DfmRule) ──► actions: pass│warn│surcharge│consult│block
   ├─► auto-orient ──► chosen orientation (persisted quote→production)
   ├─► machine-fit check ──► machine selected │ split plan (+N-1 seam charges) │ consult
   │
Calculate (customer changes material/infill/precision/qty)
   │
   ├─► FDM: RE-SLICE at chosen orientation + materialKey + infill + layer height + printer
   │        └─► measured time / filamentVolume / support volume (+ per-TYPE time split)
   ├─► non-FDM: process model (params from ProcessParameter) over real geometry
   │
   └─► pricing composition:
        material(₹/g×density) + machine(printer ₹/hr×time) + support + labor
        + post-processing charges (split plan, rules)
        ──► × Process.multiplier ──► margin ──► ₹150 floor ──► × qty ──► shipping
```

### A6. Accuracy ladder & roadmap

| Process | Today | After this proposal | Later (separate) |
|---|---|---|---|
| FDM | measured (upload-time config) | **measured @ real config + orientation, per-TYPE time** | flow calibration ±1% |
| SLA/DLP/PolyJet | parametric (bbox) | parametric w/ calibrated DB params | layer-sweep (simulated) |
| SLS/MJF | parametric (build share guess) | calibrated build share | bin-packing (computed share) |
| Vac. casting | parametric | calibrated mold/labor params | — (inherently manual) |

### A7. Phasing

| Phase | Scope | Effort | Ships value alone? |
|---|---|---|---|
| **P1** | Config tables + admin UI + engine reads from DB (cache) | ~1 wk | ✅ finance owns dials |
| **P2** | Machine-fit + split plan + PostProcessingCharge engine | ~1 wk | ✅ oversize parts handled |
| **P3** | Re-slice at real config + orientation; per-TYPE time split; support-burn guard | ~1–2 wk | ✅ biggest FDM accuracy win |
| **P4** | Actuals capture + quoted-vs-actual report (calibration loop) | ~1 wk | ✅ accuracy compounds monthly |
| P5+ | Layer sweep (vat), bin packing (powder bed), dual-extruder support material | roadmap | — |

Order rationale: P1 unblocks all others (they read config); P2 is pure
function + config; P3 depends on nothing but is the largest single accuracy
jump; P4 needs orders flowing to be useful, so it lands last in this set.

### A8. Risks & mitigations

| Risk | Mitigation |
|---|---|
| Re-slice latency on every Calculate (CuraEngine 5–60 s for big parts) | Debounce in UI; cache slice results by `(geometryHash, orientation, materialKey, infill, layerHeight, printerId)`; upload-time slice remains the instant preview with a "refining price…" state |
| Config cache staleness after admin edits | Write-through invalidation: admin CRUD bumps a `configVersion`; backend re-reads on mismatch (single Postgres read) |
| Bad admin input (0 ₹/hr, 200% margin) | Validation ranges per parameter (stored with the parameter definition); `reviewRequired` flag pattern for out-of-range quotes |
| Split-plan underestimates joining labor | It's a config rate; calibration loop (P4) corrects it; consult action available per rule |
| DB migration risk (live Supabase) | Additive-only migrations (new tables + nullable columns); verified-empty checks before any drop, as done for `quotes`/`system_settings` |

---

## Part B — Low-Level Design (LLD)

### B1. Database schema (Prisma, additive)

```prisma
// B1.1 — global engine economics (singleton-ish; rows keyed by name)
model EngineSetting {
  id          String   @id @default(uuid()) @db.Uuid
  key         String   @unique          // e.g. "default_margin_percent"
  value       Float
  unit        String?                   // "%", "inr", "inr_per_kg", ...
  minValue    Float?                    // admin-input validation range
  maxValue    Float?
  description String
  updatedAt   DateTime @updatedAt
  updatedBy   String?                   // admin user id (audit)
  @@map("engine_settings")
}
// Seed keys: default_margin_percent(25), minimum_unit_price(150),
// support_cost_factor(0.5), shipping_rate_per_kg(80), shipping_minimum(40),
// shipping_weight_buffer(1.2), default_printer_cost_per_hour(100),
// startup_cost_base(100), price_per_area(0.01), gst_percent(18),
// courier_flat_fee(150), support_burn_ratio_consult(0.6)

// B1.2 — per-process physics parameters (replaces PROCESS_PARAMS dict)
model ProcessParameter {
  id            String   @id @default(uuid()) @db.Uuid
  processFamily String                  // "sla"|"dlp"|"sls"|"mjf"|"polyjet"|"vacuum_casting"
  key           String                  // e.g. "recoat_s_per_layer"
  value         Float
  unit          String?
  minValue      Float?
  maxValue      Float?
  description   String
  updatedAt     DateTime @updatedAt
  @@unique([processFamily, key])
  @@map("process_parameters")
}

// B1.3 — DFM policy: measurement → reaction, per process
model DfmRule {
  id            String   @id @default(uuid()) @db.Uuid
  processFamily String                  // "fdm" | "sla" | ... | "*" (all)
  check         String                  // "thin_wall"|"manifold"|"overhang"|"support_burn"|"oversize"
  threshold     Float?                  // meaning depends on check (mm, %, ratio)
  severity      String                  // "info"|"warning"|"critical"
  action        String                  // "pass"|"warn"|"surcharge"|"consult"|"block"
  surchargeId   String?  @db.Uuid       // → PostProcessingCharge when action=surcharge
  isActive      Boolean  @default(true)
  updatedAt     DateTime @updatedAt
  @@unique([processFamily, check])
  @@map("dfm_rules")
}

// B1.4 — chargeable post-processing operations
model PostProcessingCharge {
  id            String   @id @default(uuid()) @db.Uuid
  name          String                  // "Section joining", "Support removal (heavy)"
  processFamily String                  // "fdm" | "*"
  trigger       String                  // "oversize_split"|"dfm_rule"|"manual"
  chargeType    String                  // "flat"|"per_seam"|"per_cm2"|"per_hour"
  amount        Float                   // INR per unit of chargeType
  description   String?
  isActive      Boolean  @default(true)
  @@map("post_processing_charges")
}

// B1.5 — Printer table extension (existing table, additive columns)
model Printer {
  // ...existing fields (buildVolumeX/Y/Z, costPerHour, nozzleSizeMm)...
  processFamily String  @default("fdm") // registry works for SLA/SLS machines too
  slicerId      String?                 // maps DB printer → slicer profile id ("julia_basic")
  bedMarginMm   Float   @default(5)     // usable-bed shrink for fit-check
}

// B1.6 — actuals capture for calibration (existing table, additive columns)
model OrderItem {
  // ...existing fields...
  actualMachineMinutes  Float?
  actualMaterialGrams   Float?
  actualLaborMinutes    Float?
  actualsRecordedAt     DateTime?
  actualsRecordedBy     String?
}

// B1.7 — slice result cache (avoid re-slicing identical requests)
model SliceCache {
  id           String   @id @default(uuid()) @db.Uuid
  cacheKey     String   @unique   // sha256(geomHash|orientation|materialKey|infill|layerH|printer|quality)
  result       Json                // SlicerOutput payload
  createdAt    DateTime @default(now())
  @@map("slice_cache")
}
```

**Migration plan:** one migration, all additive (new tables + nullable/default
columns). Seed script inserts current hardcoded values so behavior is
byte-identical on day one. No drops.

### B2. Config service (backend)

```python
# app/services/config.py
class EngineConfig:
    """Read-through cache over EngineSetting/ProcessParameter/DfmRule/
    PostProcessingCharge. Invalidated by configVersion bump on admin writes."""
    async def setting(key: str) -> float          # raises on unknown key (no silent defaults)
    async def process_params(family: str) -> dict # merged over code defaults
    async def dfm_rules(family: str) -> list[DfmRule]   # family-specific + "*" rows
    async def charges(trigger: str, family: str) -> list[PostProcessingCharge]
```

- Cache: in-process dict + `configVersion` row check (1 indexed read/request;
  Supabase pgbouncer-friendly). Admin CRUD endpoints bump the version.
- `pricing_engine.calculate_price` signature unchanged — the route injects
  a `resolvedConfig` dict exactly like `resolvedMaterial`/`resolvedPrinter`
  today. Engine stays a pure function → tests stay pure.
- `process_models.PROCESS_PARAMS` becomes the **code-default layer**; DB rows
  override per key. (Fallback chain: DB → code default. Never missing.)

### B3. Machine-fit & split-plan analyzer

```python
# app/services/machine_fit.py  (pure function — no I/O)
def fit_check(bbox_mm: tuple[float,float,float],
              printers: list[PrinterInfo],          # same family, isAvailable
              bed_margin_mm: float) -> FitResult

@dataclass
class FitResult:
    fits: list[PrinterFit]        # printers that fit, sorted by costPerHour
    requires_split: bool
    split_plan: SplitPlan | None

@dataclass
class SplitPlan:
    segments: int                 # total sections
    seams: int                    # segments - 1 (joining operations)
    cuts_per_axis: tuple[int,int,int]
    reference_printer: str        # largest usable bed used for the plan
```

**Algorithm** (deterministic, O(printers × 6)):
1. Usable bed per printer = buildVolume − 2×bedMarginMm per axis.
2. Try all 6 axis permutations of the part bbox against each usable bed
   (orientation freedom); a printer "fits" if any permutation fits.
3. If none fit: take the largest-volume usable bed; per axis compute
   `ceil(part_axis / bed_axis)` over the best permutation (minimize total
   segments); `segments = product`, `seams = segments − 1`.
4. Charges: `seams × per_seam` charge rows (trigger `oversize_split`) +
   flat finishing charges; joint material allowance =
   `joint_material_factor` (EngineSetting, default 1.03) applied to mass.
5. DfmRule `oversize` action decides UX: `surcharge` (auto-quote with the
   plan shown) or `consult` (→ project `needs_help`).

Wire-in: called by `/pricing/calculate` (needs bbox + printers) and returned
inside the response as a new optional `fitReport` block (additive).

### B4. DFM rule evaluation

DFM service (**unchanged contract, stateless**) keeps returning raw
measurements. The backend evaluates policy:

```python
# app/services/dfm_policy.py
def evaluate(measurements: DfmMeasurements, rules: list[DfmRule]) -> DfmVerdict
# DfmVerdict = list[RuleOutcome{check, severity, action, message, chargeIds}]
#   + overall: "auto" | "consult" | "blocked"
```

Check → measurement mapping:

| check | measurement | threshold meaning |
|---|---|---|
| `manifold` | is_watertight (bool) | n/a — action fires on False |
| `thin_wall` | thin_area_pct | flagged-% above which action fires |
| `overhang` | overhang_pct (best orientation) | % above which action fires |
| `support_burn` | supportVol/partVol (post-slice) | ratio above which action fires |
| `oversize` | fit_check result | n/a — action fires on requires_split |

Action semantics (enforced in ONE place, `dfm_policy.py`):
`pass` → note only · `warn` → banner, quote proceeds · `surcharge` → attach
charge rows to pricing · `consult` → project status `needs_help`, no
customer-visible price · `block` → upload rejected with reason (manifold
failures only, by default).

Seed rules (matching today's behavior exactly): FDM thin_wall 0.4 mm→warn,
manifold→consult, overhang 50%→warn, support_burn 0.6→consult,
oversize→consult.

### B5. Re-slice at real configuration (FDM accuracy)

**Problem:** upload slices once at `julia_basic / 20% / 0.2 mm / PLA temps`;
customer config changes never re-slice, so FDM price ignores infill/precision.

**Flow (target):**

```
InlinePartCard "Calculate"
  └─► POST /api/pricing/calculate { geometry, config{material, infill,
        precisionId, printerId, orientation}, geometryHash }
        backend:
          1. layer_height = precision → mm  (DB PrecisionOption.layerHeightMm)
          2. cacheKey = hash(geomHash|orientation|materialKey|infill|layerH|printer)
          3. SliceCache hit? → price immediately
             miss → POST slicer /analyze (file streamed from Supabase via
                     existing proxy; materialKey + orientation passed;
                     slicer applies rotation before slicing) → cache → price
```

- **Slicer change (small):** `/analyze` accepts optional
  `rotationX/Y/Z` (deg); applies `trimesh` rotation to the temp STL before
  slicing (same math as DFM's `_rotation_matrix`). ~15 lines.
- **UX:** upload-time slice = instant estimate (badge: "estimate"); re-slice
  swaps in the measured price (badge: "measured") — same pattern the
  internal builder already uses with its Analyze button.
- **Per-TYPE time split** (same PR): `parse_print_statistics` tracks the
  current feedrate (`F` on G0/G1, modal) and integrates
  `distance/feedrate` per `;TYPE:` section → `wallTimeS/infillTimeS/
  supportTimeS` added to `SlicerOutput` (additive). Support machine-time
  then priced explicitly in the engine.

### B6. Calibration loop

1. **Capture:** internal order-detail page gains an "Actuals" mini-form at
   status `quality_check`+ (3 numeric fields → `OrderItem` columns, B1.6).
2. **Report:** `GET /api/admin/calibration/report?from=&to=` → per
   process/material: quoted vs actual machine-minutes and grams,
   mean error %, P90 error — powers an admin "Calibration" tab.
3. **Tune:** finance edits `ProcessParameter`/`EngineSetting` rows from the
   same screen (validation ranges enforced). Monthly ritual, 15 minutes.

### B7. API surface changes (all additive)

| Endpoint | Change |
|---|---|
| `POST /api/pricing/calculate` | config gains `orientation?`, `geometryHash?`; response gains `fitReport?`, `dfmVerdict?`, `charges?[]`, `sliceSource: "estimate"\|"measured"\|"model"` |
| `POST (slicer) /analyze` | gains `rotationX/Y/Z?` form fields |
| `GET/PUT /api/admin/engine-settings` | new — CRUD (admin role) |
| `GET/PUT /api/admin/process-parameters` | new — CRUD (admin role) |
| `GET/PUT /api/admin/dfm-rules` | new — CRUD (admin role) |
| `GET/PUT /api/admin/charges` | new — CRUD (admin role) |
| `POST /api/internal/orders/:id/actuals` | new — internal role |
| `GET /api/admin/calibration/report` | new — admin role |

### B8. Frontend changes

- **Admin:** new "Engine" tab (settings grid grouped by category, inline
  validation from min/max), "DFM Rules" tab (per-process rule table with
  action dropdown), "Charges" tab, "Calibration" tab (report + edit links).
  `AdminPricing.tsx`'s sandbox equation display is replaced by the real
  parameter tables.
- **Customer:** part card shows `estimate → measured` price transition,
  split-plan notice ("printed in N sections — joining included, ₹X"),
  DFM verdict banners driven by `dfmVerdict` (warn/consult copy from rules).
- **Internal:** actuals form on order detail; fit/split override (choose
  machine manually); everything else unchanged.

### B9. Test plan

| Layer | Tests |
|---|---|
| `machine_fit.py` | pure-function suite: fits/6-permutation, margins, split-plan segment math, seam counts, degenerate bboxes |
| `dfm_policy.py` | rule→action matrix, "*" family fallback, severity ordering, charge attachment |
| `config.py` | cache invalidation on version bump, unknown-key raises, DB-over-default merge |
| pricing engine | existing 32 tests unchanged (constants seeded identically) + charges composition + sliceSource paths |
| slicer | rotation-before-slice applied (mock), per-TYPE time integration on synthetic G-code with F changes |
| E2E smoke | oversize part → split plan + charge; infill 20→60 changes measured price; admin margin edit reflects on next quote without restart |

### B10. Open questions for reviewers

1. **Split-plan UX:** auto-quote with charges by default, or always consult
   for oversize? (Proposal default: consult — protects us while joining
   rates are uncalibrated. Flip to surcharge later via the rule row.)
2. **Slice cache store:** Postgres `SliceCache` table (proposed — simple,
   shared) vs Redis (faster, new infra). Postgres is sufficient at current
   volume (~ms reads, results are small JSON).
3. **Re-slice trigger:** on every config change (debounced 800 ms) vs only
   on explicit "Calculate" click? (Proposal: explicit click first — matches
   current UX and caps slicer load; debounce later if desired.)
4. **Who can edit `EngineSetting` vs `ProcessParameter`?** Single `admin`
   role today; do we want a separate `finance` role before this ships?
5. **Actuals granularity:** per OrderItem (proposed) or per Order? Item-level
   is more useful for calibration but more data entry.

---

## Appendix — current-state references

- Pricing engine: `apps/backend/app/services/pricing_engine.py` (FDM path),
  `process_models.py` (6 parametric families + family resolver)
- Slicer: `apps/slicer-service/` — `slicer.py` (CuraEngine CLI, quality-dir
  shim map), `materials.py` (fdm_material XML loader), `geometry.py`
  (G-code stats incl. per-TYPE volumes, `filamentVolumeMm3`)
- DFM: `apps/dfm` (`main.py` + `checks/*.py`, now a git submodule pointing
  at `FracktalWorks/DFM-Engine` — 10 checks, weighted composite scoring,
  auto-orient with a 2%-base-contact-ratio floor; see `CLAUDE.md`'s DFM
  Engine section for the full hardening history)
- Known gaps this proposal addresses: CLAUDE.md backlog items 8, 19, 21, 22, 23
