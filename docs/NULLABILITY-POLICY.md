# Nullable-vs-Required Data Policy & Contract

**Authoritative Policy Document — Fracktal OPS**  
**Issue:** #320 — Establish and Enforce a Nullable-vs-Required Data Policy  
**Last Updated:** 2026-10-26  
**Status:** Canonical Policy

---

## 1. Scope and Motivation

Fracktal OPS handles end-to-end additive manufacturing workflows across three portals (Customer, Staff Internal, and Admin Configuration), spanning file ingestion, geometry extraction, DFM analysis, algorithmic multi-process pricing, customer self-checkout, staff quotation, order fulfillment, production actuals, and payment reconciliation.

Historically, numerous columns were marked optional (`?` in Prisma / `Optional[T] = None` in Pydantic) without an explicit distinction between:
- Fields that must exist for every valid record.
- Fields that are legitimately absent early in an entity's lifecycle and become required upon reaching a later state.
- Fields that are intentionally nullable overrides or optional metadata.
- Fields that are nullable due to legacy migrations or incomplete definitions.

This policy defines the authoritative contract across the database schema (`apps/backend/prisma/schema.prisma`), server-side validation layers, API models, and frontend consumers.

---

## 2. Classification Categories

Every field across all 27 Prisma models is classified into exactly one category:

### Category A — Always Required (Global Invariant)
The field must be present and non-null for every persisted row. Omission on creation or explicit `null` at any time is an unrecoverable validation error.
- **Enforcement:** Database `NOT NULL` column constraint + Pydantic required type (no default `None`).
- **Examples:** Primary identifiers (`id`), unique business keys (`orderNumber`, `cacheKey`), core pricing terms (`calculatedPrice`), process family discriminators, creation timestamps.

### Category B — Required After Lifecycle Transition (State Invariant)
The field is absent or incomplete during early creation/draft states, but **must be strictly present and valid** before the entity can transition into subsequent lifecycle states.
- **Enforcement:** Prisma column remains nullable (`?`) to permit valid intermediate states; state-transition validators strictly verify presence and validity at the service layer prior to committing status changes.
- **Examples:**
  - `UploadedFile` geometry fields (`volumeMm3`, `surfaceAreaMm2`, `boundingBoxX/Y/Z`, `triangleCount`, `isManifold`) when status transitions to `ready`.
  - `Order.customerId` and customer shipping address when transitioning from pre-checkout `model_confirmed` to `placed` / `confirmed`.
  - `Order.trackingNumber` when status transitions to `shipped` (unless `deliveryMethod == pickup`).
  - `Order.deliveredAt` when status transitions to `delivered`.
  - `QuoteLineItem.sentAt` and `sentById` when quote status transitions to `sent`.
  - Production actuals (`actualMachineTimeSeconds`, `actualMaterialGrams`) when production is logged.

### Category C — Intentionally Nullable (Semantic Null)
`NULL` is a valid, permanent, domain-meaningful value. Converting `NULL` to empty strings, zero, or synthetic sentinels is strictly forbidden.
- **Enforcement:** Column is nullable; documentation and serializers explicitly define fallback or omission semantics.
- **Examples:**
  - Per-material pricing overrides (`Material.marginPercent`, `density`, `pricePerArea`): `NULL` explicitly means "fall back to global/machine default".
  - Scope discriminators (`ProcessParameter.processId`, `DfmRule.materialId`): `NULL` means "family-wide" or "all materials".
  - DFM rule thresholds (`DfmRule.threshold`): `NULL` denotes boolean-only checks (e.g. `manifold`).
  - Unauthenticated guest ownership (`Order.userId`, `Project.userId`): `NULL` denotes anonymous/guest session.
  - Audit actors (`ActivityLog.userId`, `EngineConfigAudit.userId`): `NULL` indicates automated system/seed execution.

### Category D — Transitional / Dual Representation
Field added to support evolutionary architecture (e.g. integer paise migration alongside float currency).
- **Enforcement:** Application services maintain both representations atomically during write paths until the deprecated representation is retired.
- **Examples:** `totalAmountPaise`, `subtotalPaise`, `deliveryCostPaise`, `taxAmountPaise`, `unitPricePaise`.

### Category E — Invalid Nullable Field
A field that should never be null under business logic, but was temporarily allowed by schema or loose types.
- **Enforcement:** Requires deterministic backfill, migration handoff to human DBA, and immediate service-layer `None` rejection.
- **Example:** `OrderItem.fileName`.

---

## 3. Complete Model & Field Inventory

### 3.1 Materials & Catalog (`Material`, `Process`, `Machine`, `MachineMaterial`, `InfillOption`, `PrecisionOption`, `ParameterSet`)

| Model | Field | Type | Cat | DB Nullable | Default | Business Meaning of Null / Invariant Rule |
| :--- | :--- | :--- | :---: | :---: | :---: | :--- |
| `Material` | `id` | String | A | No | uuid() | Primary key. |
| `Material` | `name` | String | A | No | — | Unique commercial name (e.g. "PLA", "Tough Resin"). |
| `Material` | `description` | String | C | Yes | — | Optional catalog description for customer UI. |
| `Material` | `pricePerGram` | Float | A | No | — | Base raw material cost per gram (INR). |
| `Material` | `colors` | String[] | A | No | — | Available colors list (empty allowed if raw). |
| `Material` | `isActive` | Boolean | A | No | true | Catalog availability flag. |
| `Material` | `family` | ProcessFamily | A | No | fdm | Technology family (fdm, sla, sls, etc.). |
| `Material` | `density` | Float | C | Yes | — | Null falls back to 1.24 g/cm³ default in pricing engine. |
| `Material` | `marginPercent` | Float | C | Yes | — | Null falls back to global `default_margin_percent`. |
| `Material` | `pricePerArea` | Float | C | Yes | — | Null falls back to global `default_price_per_area`. |
| `Material` | `startupCostBase`| Float | C | Yes | — | Null falls back to global `default_startup_cost_base`. |
| `Material` | `machineCostPerHour`| Float| C | Yes | — | Null falls back to Machine hourly rate. |
| `Material` | `slicerMaterialKey`| String| C | Yes | — | Null falls back to generic PLA profile in CuraEngine. |
| `Material` | `printTemperatureC`| Float| C | Yes | — | Advisory nozzle temp for machine compatibility check. |
| `Material` | `createdAt`, `updatedAt`| DateTime | A | No | now() | Timestamps. |
| `Process` | `id` | String | A | No | uuid() | Primary key. |
| `Process` | `name` | String | A | No | — | Unique process display name. |
| `Process` | `description` | String | C | Yes | — | Optional process overview. |
| `Process` | `family` | ProcessFamily | A | No | — | Determines mathematical cost model in backend. |
| `Process` | `multiplier` | Float | A | No | 1.0 | Global process cost markup factor. |
| `Process` | `isActive` | Boolean | A | No | true | Catalog toggle. |
| `Machine` | `id` | String | A | No | uuid() | Primary key. |
| `Machine` | `name`, `model` | String | A | No | — | Human-readable identifier and hardware model. |
| `Machine` | `buildVolumeX/Y/Z`| Float | A | No | — | Physical chamber limits in millimeters. |
| `Machine` | `nozzleSizeMm` | Float | A | No | — | Standard nozzle diameter in mm. |
| `Machine` | `costPerHour` | Float | A | No | — | Machine hourly operating rate (INR). |
| `Machine` | `isAvailable` | Boolean | A | No | true | Fleet availability toggle. |
| `Machine` | `family` | ProcessFamily | A | No | fdm | Hardware process family. |
| `Machine` | `processId` | String | A | No | — | Required FK linking machine to its Process row. |
| `Machine` | `slicerPrinterId`| String | C | Yes | — | CuraEngine printer definition ID (`julia_250`, etc.). |
| `Machine` | `qualityDirName`| String | C | Yes | — | Quality directory name in slicer assets. |
| `Machine` | `heatedChamber` | Boolean | A | No | false | Enclosure heating capability. |
| `Machine` | `maxNozzleTempC`| Float | C | Yes | — | Thermal ceiling limit for filament compatibility. |
| `MachineMaterial`| `id`, `machineId`, `materialId` | String | A | No | — | Compatibility relationship. |
| `MachineMaterial`| `costPerHourOverride` | Float | C | Yes | — | Optional rate override for this machine-material pair. |
| `InfillOption` | `id`, `label`, `percent` | String/Int | A | No | — | Infill preset configuration. |
| `InfillOption` | `description` | String | C | Yes | — | Optional informational tooltip. |
| `PrecisionOption`| `id`, `label`, `layerHeightMm`, `multiplier` | String/Float | A | No | — | Layer height resolution tier. |
| `PrecisionOption`| `description` | String | C | Yes | — | Optional description. |
| `ParameterSet` | `id`, `processId`, `label`, `layerHeightMm`, `wallCount`, `multiplier` | Any | A | No | — | Per-process quality tier specification. |
| `ParameterSet` | `speedMmS` | Float | C | Yes | — | Optional print speed override. |

---

### 3.2 Pricing Configuration & Engine Settings (`EngineSetting`, `AppSetting`, `ProcessParameter`, `DfmRule`, `PostProcessingCharge`, `EngineConfigAudit`, `SliceCache`)

| Model | Field | Type | Cat | DB Nullable | Default | Business Meaning of Null / Invariant Rule |
| :--- | :--- | :--- | :---: | :---: | :---: | :--- |
| `EngineSetting` | `id`, `key`, `value`, `description` | Any | A | No | — | Global numeric pricing policies. |
| `EngineSetting` | `unit` | String | C | Yes | — | Unit tag (e.g. "%", "inr", "ratio"). |
| `EngineSetting` | `minValue`, `maxValue` | Float | C | Yes | — | Optional admin validation constraints. |
| `AppSetting` | `id`, `key`, `value`, `description` | String | A | No | — | Global string configurations. |
| `ProcessParameter`| `id`, `key`, `value`, `description` | Any | A | No | — | Process engineering parameters. |
| `ProcessParameter`| `processFamily` | ProcessFamily | C | Yes | — | Null = applies globally to all processes. |
| `ProcessParameter`| `processId` | String | C | Yes | — | Null = family-wide; set = specific Process entity. |
| `ProcessParameter`| `unit`, `minValue`, `maxValue` | Any | C | Yes | — | Optional unit tag and bounds. |
| `DfmRule` | `id`, `check`, `severity`, `action`, `isActive` | Any | A | No | — | Manufacturability rule definition. |
| `DfmRule` | `processFamily` | ProcessFamily | C | Yes | — | Null = applies to all process families. |
| `DfmRule` | `processId` | String | C | Yes | — | Null = family-wide; set = specific Process entity. |
| `DfmRule` | `threshold` | Float | C | Yes | — | Null for boolean checks (manifold); numeric for dimensions. |
| `DfmRule` | `surchargeId` | String | B | Yes | — | Required when `action == 'surcharge'`, references PostProcessingCharge. |
| `DfmRule` | `materialId` | String | C | Yes | — | Null = applies to all materials in family; set = material override. |
| `PostProcessingCharge` | `id`, `name`, `trigger`, `chargeType`, `amount` | Any | A | No | — | Post-processing fee schedule. |
| `PostProcessingCharge` | `processFamily`, `processId`, `description` | Any | C | Yes | — | Optional process scoping and description. |
| `EngineConfigAudit` | `id`, `action`, `changes`, `createdAt` | Any | A | No | — | Audit record of configuration changes. |
| `EngineConfigAudit` | `userId` | String | C | Yes | — | Null for automated seed/system adjustments. |
| `EngineConfigAudit` | `reason`, `idempotencyKey` | String | C | Yes | — | Optional audit explanation and deduplication token. |
| `SliceCache` | `id`, `cacheKey`, `fileHash`, `configJson` | Any | A | No | — | Slicer output caching table. |
| `SliceCache` | `printTimeSeconds`, `filamentGrams`, `layers`, `supportVolumeMm3`, `infillVolumeMm3`, `shellVolumeMm3` | Any | A | No | — | Mandatory cached slicer output values. |
| `SliceCache` | `volumeMm3`, `surfaceAreaMm2`, `boundingBoxX/Y/Z`, `triangleCount`, `isManifold` | Any | C | Yes | — | Optional cached geometry telemetry. |
| `SliceCache` | `wallTimeS`, `infillTimeS`, `supportTimeS`, `skirtTimeS`, `filamentVolumeMm3` | Any | C | Yes | — | Optional granular slicer telemetry. |

---

### 3.3 Users, Customers, Uploads & Geometry (`User`, `Customer`, `UploadedFile`, `DfmShadowResult`)

| Model | Field | Type | Cat | DB Nullable | Default | Business Meaning of Null / Invariant Rule |
| :--- | :--- | :--- | :---: | :---: | :---: | :--- |
| `User` | `id`, `name`, `email`, `role`, `createdAt` | Any | A | No | — | Authenticated staff and registered customers. |
| `User` | `passwordHash` | String | B | Yes | — | Null for OAuth/SSO accounts; required for credentials login. |
| `User` | `phone`, `company` | String | C | Yes | — | Optional user profile details. |
| `Customer` | `id`, `name`, `email`, `createdAt` | Any | A | No | — | Customer billing entity (decoupled from User). |
| `Customer` | `phone` | String | B | Yes | — | Required prior to order placement/shipping. |
| `Customer` | `company` | String | C | Yes | — | Optional corporate entity name. |
| `Customer` | `address`, `city`, `state`, `pincode` | String | B | Yes | — | Required prior to courier delivery order confirmation. |
| `UploadedFile` | `id`, `originalName`, `fileUrl`, `fileSizeBytes`, `fileType`, `geometryHash`, `analysisStatus`, `uploadedAt` | Any | A | No | — | File storage identity. |
| `UploadedFile` | `volumeMm3`, `surfaceAreaMm2`, `boundingBoxX/Y/Z`, `triangleCount`, `isManifold` | Any | B | Yes | — | Null when `analysisStatus in ('pending', 'analyzing', 'error')`; **strictly required when `analysisStatus == 'ready'`**. |
| `UploadedFile` | `retentionCheckedAt` | DateTime | C | Yes | — | Null until processed by retention cleanup worker. |
| `DfmShadowResult` | `id`, `verdict`, `score`, `checksJson`, `agreesWithLive`, `createdAt` | Any | A | No | — | Shadow-mode telemetry comparing DFM engines. |
| `DfmShadowResult` | `uploadedFileId`, `liveDfmJson`, `error` | Any | C | Yes | — | Optional link, audit baseline JSON, and execution error. |

---

### 3.4 Quoting, Commerce & Production (`QuoteLineItem`, `Order`, `OrderItem`, `Payment`, `Project`, `ProjectItem`, `ActivityLog`)

| Model | Field | Type | Cat | DB Nullable | Default | Business Meaning of Null / Invariant Rule |
| :--- | :--- | :--- | :---: | :---: | :---: | :--- |
| `QuoteLineItem` | `id`, `quantity`, `calculatedPrice`, `status`, `createdAt` | Any | A | No | — | Binding price quotation record. |
| `QuoteLineItem` | `customerId` | String | B | Yes | — | Null for anonymous self-serve quote; required when quote is formally sent or ordered. |
| `QuoteLineItem` | `orderId` | String | B | Yes | — | Null until quote line is consumed into an order. |
| `QuoteLineItem` | `projectId` | String | C | Yes | — | Optional link if quote line originated from a project. |
| `QuoteLineItem` | `materialId`, `processId`, `color` | String | B | Yes | — | Null during unconfigured draft; required when priced/calculated. |
| `QuoteLineItem` | `uploadedFileId`, `geometryHash` | String | B | Yes | — | Required once priced to anchor server-authoritative geometry. |
| `QuoteLineItem` | `printTimeSeconds`, `filamentGrams`, `layers`, `slicerJson`, `configJson` | Any | B | Yes | — | Slicer parameters; required once priced. |
| `QuoteLineItem` | `materialCost`, `machineTimeCost`, `supportCost`, `laborCost` | Float | B | Yes | — | Cost breakdown terms; populated upon pricing calculation. |
| `QuoteLineItem` | `engineSnapshotJson` | Json | B | Yes | — | Immutable calculation audit; set on auto-calculate, cleared on manual staff price override. |
| `QuoteLineItem` | `engineVersion`, `expiresAt` | Any | B | Yes | — | Engine tracking and quote validity period. |
| `QuoteLineItem` | `dfmVerdict`, `dfmScore`, `dfmAnalysisJson` | Any | B | Yes | — | DFM results evaluated at quote time. |
| `QuoteLineItem` | `sentAt`, `sentById` | Any | B | Yes | — | **Crucial discriminator:** Null for self-checkout lines; set when staff formally sends quote. |
| `QuoteLineItem` | `quoteGroupId` | String | C | Yes | — | Optional multi-item quote package grouping UUID. |
| `QuoteLineItem` | `*Paise` fields | Int | D | Yes | — | Integer paise fields maintained in sync with float amounts. |
| `Order` | `id`, `orderNumber`, `status`, `deliveryMethod`, `deliveryCost`, `estimatedDays`, `paymentMethod`, `subtotal`, `taxAmount`, `totalAmount`, `createdAt` | Any | A | No | — | Authoritative commerce order record. |
| `Order` | `customerId` | String | B | Yes | — | Null during pre-checkout `model_confirmed` staging for unauthenticated guest; **required for `placed`, `confirmed`, `paid`, `in_production`**. |
| `Order` | `userId` | String | C | Yes | — | Intentionally null for guest checkout orders. |
| `Order` | `trackingNumber` | String | B | Yes | — | Null until shipped; **required when `status == 'shipped'` unless delivery is pickup**. |
| `Order` | `sentToProductionAt` | DateTime | B | Yes | — | Null until staff dispatches order to production. |
| `Order` | `deliveredAt` | DateTime | B | Yes | — | Null until delivered; **required when `status == 'delivered'`**. |
| `Order` | `projectId`, `projectName`, `notes` | String | C | Yes | — | Optional project source linkage and customer notes. |
| `Order` | `*Paise` fields | Int | D | Yes | — | Integer paise fields maintained in sync with float amounts. |
| `OrderItem` | `id`, `orderId`, `quantity`, `unitPrice`, `totalPrice` | Any | A | No | — | Line item snapshot on confirmed order. |
| `OrderItem` | `fileName` | String | E | Yes (Schema) | — | **Invalid nullable:** Must be NOT NULL; represents the file name for manufacturing. |
| `OrderItem` | `materialName`, `color`, `processName` | String | B | Yes | — | Manufacturing specifications snapshotted from quote. |
| `OrderItem` | `uploadedFileId` | String | B | Yes | — | Direct link to physical geometry file for production G-code. |
| `OrderItem` | `quoteLineId` | String | C | Yes | — | Link to originating quote line item. |
| `OrderItem` | `actualMachineTimeSeconds`, `actualMaterialGrams`, `actualsCapturedAt`, `actualsCapturedBy` | Any | B | Yes | — | Production actuals logged by machine operators. |
| `OrderItem` | `failedPartsCount`, `reworkCount` | Int | A | No | 0 | Quality tracking counts. |
| `Payment` | `id`, `orderId`, `gateway`, `intentId`, `amount`, `status`, `createdAt` | Any | A | No | — | Financial transaction record. |
| `Payment` | `eventId` | String | C | Yes | — | Webhook deduplication ID; null until webhook receipt. |
| `Project` | `id`, `name`, `status`, `createdAt` | Any | A | No | — | Customer project / review workspace. |
| `Project` | `userId` | String | C | Yes | — | Null for anonymous guest browsing sessions. |
| `Project` | `customerEmail` | EmailStr | B | Yes | — | Required when requesting engineering review or help. |
| `Project` | `totalPrice` | Float | B | Yes | — | Null while unconfigured; set once items priced. |
| `ProjectItem` | `id`, `projectId`, `fileName`, `quantity`, `helpRequested` | Any | A | No | — | Part inside a customer project. |
| `ProjectItem` | `fileUrl`, `fileId` | String | B | Yes | — | Uploaded asset links; required once upload completes. |
| `ProjectItem` | `unitPrice`, `totalPrice`, `dfmScore`, `dfmVerdict` | Any | B | Yes | — | Populated upon calculation. |
| `ActivityLog` | `id`, `action`, `createdAt` | Any | A | No | — | Polymorphic event audit trail. |
| `ActivityLog` | `userId`, `projectId`, `quoteLineId`, `orderId`, `details` | Any | C | Yes | — | Context-dependent audit references and metadata. |

---

## 4. Lifecycle Invariants & State Transition Rules

The server enforces these state invariants via transition validators in `app/services/workflow_service.py`:

### 4.1 Upload Lifecycle (`UploadedFile`)
- **`pending` / `analyzing`:** Geometry fields (`volumeMm3`, `surfaceAreaMm2`, `boundingBoxX/Y/Z`, `triangleCount`, `isManifold`) may be null.
- **`ready`:** All core geometry fields (`volumeMm3`, `surfaceAreaMm2`, `boundingBoxX`, `boundingBoxY`, `boundingBoxZ`, `triangleCount`, `isManifold`) **must be non-null and valid**. Downstream pricing calls must reject unanalyzed files.
- **`error`:** Geometry metrics may be null.

### 4.2 Quote Line Lifecycle (`QuoteLineItem`)
- **`draft`:** May have unselected materials or uncalculated prices during early configurator interaction.
- **Pricing Completion:** A quote line cannot have `calculatedPrice > 0` without non-null `uploadedFileId`, `materialId`, `processId`, `color`, `geometryHash`, and `configJson`.
- **`sent`:** Must have `sentAt` set to timestamp, `sentById` set to acting staff member, and `customerId` associated.
- **`accepted`:** Must have valid price and configuration. Once consumed into an order, `orderId` is attached.

### 4.3 Order Lifecycle (`Order`)
- **`model_confirmed`:** Pre-checkout state. Allows null `customerId` for anonymous guest configurator sessions prior to contact form completion.
- **`placed` / `confirmed` / `in_production`:**
  - `customerId` **must be non-null**.
  - Linked `Customer` must have non-null `name`, `email`, and `phone`.
  - If `deliveryMethod != pickup`, `Customer` must have non-null `address`, `city`, `state`, and `pincode`.
  - All linked `OrderItem` rows must have non-null `fileName`, `materialName`, `color`, and `processName`.
- **`paid`:** Must have a corresponding `Payment` record with `status == succeeded`, or paymentMethod in (`bank_transfer`, `pay_later`).
- **`shipped`:** `trackingNumber` **must be non-null** unless `deliveryMethod == pickup`.
- **`delivered`:** `deliveredAt` **must be non-null**.

### 4.4 Payment Lifecycle (`Payment`)
- **`succeeded`:** Must have non-null `gateway`, `intentId`, `amount > 0`, and valid `orderId`.

---

## 5. API Request Validation & PATCH Semantics

All backend endpoints must adhere to standard nullability handling rules:

1. **Create Operations (`POST`):**
   - Required fields (Category A) must not be omitted and must reject explicit `null`.
   - Optional fields default to `None` and represent intentional absence.

2. **Partial Updates (`PATCH`):**
   - **Omitted Field:** The field is NOT updated in the database; existing value is preserved (`exclude_unset=True`).
   - **Explicit `null` on Category C Field:** The field is updated to `NULL` in the database to clear an override (e.g., `{"marginPercent": null}` clears material override back to global default).
   - **Explicit `null` on Category A or Category B Required Field:** Must be strictly rejected with `HTTP 422 Unprocessable Entity` or `HTTP 400 Bad Request`. Clients are never permitted to nullify required data.

---

## 6. Migration and Backfill Plan for Human Database Owner

### 6.1 Schema Adjustments Identified
1. **`OrderItem.fileName`**: Currently `String?` in `schema.prisma`. It represents the physical part name and must never be null.
   - **Backfill Strategy:**
     ```sql
     -- For any legacy OrderItem where fileName IS NULL, backfill from UploadedFile or fallback
     UPDATE "order_items" oi
     SET "fileName" = COALESCE(
         (SELECT uf."originalName" FROM "uploaded_files" uf WHERE uf.id = oi."uploadedFileId"),
         'part_' || SUBSTRING(oi.id::text, 1, 8) || '.stl'
     )
     WHERE oi."fileName" IS NULL;
     ```
   - **Constraint SQL:**
     ```sql
     ALTER TABLE "order_items" ALTER COLUMN "fileName" SET NOT NULL;
     ```

2. **Transitional Paise Fields (`*Paise`):**
   - `Order`: `deliveryCostPaise`, `subtotalPaise`, `taxAmountPaise`, `totalAmountPaise`.
   - `OrderItem`: `unitPricePaise`, `totalPricePaise`.
   - `QuoteLineItem`: `materialCostPaise`, `machineTimeCostPaise`, `supportCostPaise`, `laborCostPaise`, `calculatedPricePaise`, `taxAmountPaise`, `shippingPricePaise`.
   - **Backfill Strategy:**
     ```sql
     UPDATE "orders"
     SET "deliveryCostPaise" = ROUND("deliveryCost" * 100),
         "subtotalPaise" = ROUND("subtotal" * 100),
         "taxAmountPaise" = ROUND("taxAmount" * 100),
         "totalAmountPaise" = ROUND("totalAmount" * 100)
     WHERE "totalAmountPaise" IS NULL;

     UPDATE "order_items"
     SET "unitPricePaise" = ROUND("unitPrice" * 100),
         "totalPricePaise" = ROUND("totalPrice" * 100)
     WHERE "totalPricePaise" IS NULL;

     UPDATE "quote_line_items"
     SET "calculatedPricePaise" = ROUND("calculatedPrice" * 100),
         "taxAmountPaise" = ROUND("taxAmount" * 100),
         "shippingPricePaise" = ROUND("shippingPrice" * 100)
     WHERE "calculatedPricePaise" IS NULL;
     ```

---

## 7. Policy for Adding Future Fields

Whenever a software engineer or agent proposes adding a field to `schema.prisma`:
1. **Identify the Category (A, B, C, D, or E).**
2. **If Category A:** The column must be defined as `NOT NULL`. If the table already contains existing rows, an appropriate database default (`@default(...)`) or a deterministic backfill migration is required before adding the column.
3. **If Category B:** The column must be documented with its lifecycle invariants in this policy document, and an accompanying check must be registered in `workflow_service.py`.
4. **If Category C:** The semantic meaning of `NULL` must be documented in comments in `schema.prisma` and in this policy document.
5. **No Blind Nulls:** Never mark a column optional simply to avoid migration complexity.
