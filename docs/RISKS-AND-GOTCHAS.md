# Fracktal OPS — End-to-End Risks & Gotchas

**Date:** 2026-07-30 · **Status:** review output — every item is either verified in
code or a design hole in the plan
**Read this before starting any track.** Several items below change what you build,
not just how carefully you build it.

Legend: 🔴 verified defect in code today · 🟠 hole in the plan as written ·
🟡 operational risk to plan around

---

## 0. The five that will actually hurt you

If you read nothing else:

| # | Issue | Why it's top-five |
|---|---|---|
| **G-1** | 🔴 **No units handling anywhere in the live flow** | An inch-authored STL quotes **16,387× wrong** on volume. The `UnitsSelect` component exists but only in dead components. |
| **G-2** | 🔴 **DFM's recommended orientation never reaches the slicer** | The part is priced in the *uploaded* orientation, not the recommended one. Time and support can differ 30 %+. |
| **G-3** | 🟠 **No fallback price policy** | "Cura fails → use parametric" is only half a decision. Which number goes on the quote, and who eats the difference? |
| **G-4** | 🟠 **Powder-bed nesting is priced per part** | Ten SLS parts in one project quoted individually cost far more than one packed build. Customers will notice. |
| **G-5** | 🟠 **GST is hardcoded at 18 % with no place-of-supply logic** | IGST vs CGST+SGST depends on customer state. This is a compliance defect, not a rounding error. |

---

## 1. Geometry & file ingestion

### G-1 🔴 Units are never established — *the highest-severity item in this document*

**Verified:** `UnitsSelect.tsx` and its `convertDimension`/`formatDimension`
helpers exist, but their only importers are `PartCard.tsx` and
`PartConfigDrawer.tsx` — **both dead components with no live importers.** The live
configurator (`InlinePartCard.tsx`) has no units concept at all. Every STL is
assumed to be millimetres.

**Consequence.** STL, OBJ and 3MF carry no unit declaration. A part authored in
inches is read as millimetres: every linear dimension is 25.4× off, area 645×,
**volume 16,387×**. It will either quote absurdly cheap (inch part read as mm) or
fail build-volume checks for no visible reason. SolidWorks and Fusion users export
in inches more often than you would like.

**Required design:**

1. **Heuristic detection at upload.** Flag when the bounding box is implausible —
   under ~5 mm in every axis (probably metres or inches read as mm) or over the
   largest build volume by more than ~10× (probably mm read as… something).
2. **Explicit confirmation in the UI** whenever the heuristic fires: *"This part is
   84 × 40 × 22 — is that millimetres or inches?"* with a live-updating preview.
3. **Store the unit and scale factor on the file record**, and include it in the
   geometry hash. The same mesh at two scales is two different parts.
4. **STEP/IGES carry units explicitly** — read them and skip the guess entirely.
   This is a further argument for prioritising STEP ingestion.
5. **Send the resolved scale to both estimator tiers.** Never rescale in two places.

**Owner:** Track B (detection + scale in the contract), Track C (confirmation UI).
**Do this in Phase 2, not Phase 4.** Every wrong-unit quote is a lost customer or
a loss-making order.

### G-2 🔴 The recommended orientation never reaches the slicer

> [Annotation, `fix/architecture-beta`, 2026-08-04] **Mechanism (item 1)
> fixed** — `apps/slicer-service/main.py`'s `/analyze` now accepts optional
> `rotationXDeg`/`rotationYDeg`/`rotationZDeg`, and `slicer.py::_rotate_stl`
> physically rotates the mesh's vertices (via trimesh, `Rz*Ry*Rx` composed
> to match `apps/dfm/checks/orientation.py`'s exact convention) and slices
> the rotated copy — confirmed this is genuinely required, not just the
> more-correct option: CuraEngine's own documented `mesh_rotation_matrix`
> CLI setting (exactly what this doc's own note 1 predicted wouldn't work)
> was tested directly against the raw engine binary and produced
> byte-identical G-code with vs. without it, at every scope tried, despite
> being correctly attached to the loaded mesh object. Verified live via
> the real `/analyze` endpoint: 20mm test cube, 45° about X, print time
> 4565s → 6083s, mass 4.60g → 5.23g (previously identical either way).
> Zero rotation (the default) is unchanged — no `_rotate_stl` call at all.
> **Still open**: items 2–4 (persisting the transform on `QuoteLine`, the
> job-card display, re-estimating if the customer declines the
> recommendation) — the frontend doesn't yet call `/analyze` with these
> new params at all; that UX wiring (does the customer see an "optimize
> orientation" toggle, is it opt-in or automatic?) is a product decision,
> not implemented here.

**Verified:** no rotation is applied to a mesh anywhere before slicing.
`ModelThumbnail.tsx` accepts a `rotationDeg` prop for *display*, and the DFM
engine returns `auto_orient.best_orientation` — but nothing transforms the mesh
before it goes to CuraEngine, and the slicer's `/analyze` accepts no orientation
parameter at all (its form fields are `file`, `printerId`, `infillPercent`,
`layerHeight`, `qualityType`, `speedPrint`, `supportEnabled`, `materialKey`,
`materialDensity` — no rotation, no transform).

**Consequence.** Auto-orient is advice the pricing path ignores. The customer is
shown "rotating this improves your DFM score from 46 to 71" and then quoted for
the un-rotated part. Layer count, support volume and print time are all for the
wrong pose. And if the shop then prints it in the *recommended* orientation, the
job takes a different time than was quoted — a silent margin leak in whichever
direction.

**Required design:**

1. The **backend applies the rotation to the mesh** before calling either tier —
   CuraEngine's CLI cannot rotate, so this must happen upstream.
2. The `QuoteLine` **records the transform it priced.**
3. The production job card **shows the orientation**, and ideally the shop
   downloads the already-oriented mesh so there is nothing to get wrong.
4. If the customer declines the recommended orientation, re-estimate in the pose
   they chose. Orientation is a priced parameter, not a suggestion.

**Owner:** Track B (transform + contract), Track A (persist on QuoteLine),
Track C (surface the choice).

### G-3 🟠 Mesh size vs. memory

A 100 MB STL is roughly 2 M triangles; loaded into trimesh with adjacency and ray
structures it can occupy several GB. Fifty of those per upload (the current limit)
will OOM whatever container it lands in.

**Required:** a triangle-count ceiling with automatic decimation for *analysis*
(keeping the original for production), per-request memory limits, and a hard cap
on concurrent heavy analyses. Decimation must not change the priced volume beyond
a stated tolerance — validate this in the corpus.

### G-4 🟠 STEP tessellation deviation is a pricing input

Tessellating a B-rep at 0.01 mm vs 0.1 mm deviation gives different mesh volumes
and different surface areas. If the deviation setting changes between quote and
re-quote, the price moves for no visible reason.

**Required:** deviation is an admin setting, pinned into the `QuoteLine` snapshot,
and part of the geometry hash.

---

## 2. The two estimation tiers

### G-5 🟠 "Cura fails → fall back to parametric" is only half a policy

Confirmed direction: **for FDM, CuraEngine is primary and the parametric estimator
is the fallback.** But a fallback that silently produces a different number is a
new problem, not a solution.

**The questions that must be answered before you build it:**

| Question | Recommended answer |
|---|---|
| Which number goes on the quote when Cura fails? | The parametric one, marked `provisional`, with an admin-configurable **safety buffer** (`fallback_margin_buffer_percent`, default 10 %) so a fallback quote is never *cheaper* than a sliced one would likely have been. |
| Does the customer see that it's provisional? | Yes — "indicative price, confirmed within 1 working hour". Hiding it destroys trust when it changes. |
| Above what value do we refuse to auto-quote on a fallback? | An `EngineSetting` threshold. Above it → route to a human. |
| What happens when Cura recovers? | **Retry asynchronously.** If the sliced number lands within the confidence band, silently promote the quote to `sliced`. If it lands outside, flag for review *before* production, and notify the customer if the order is already placed. |
| Who eats a difference on an already-accepted order? | A business decision, not an engineering one — but the system must **surface it**, per-order, with the delta. Default: honour the quoted price, log the variance, and let the calibration loop fix the model. |

**Do not skip the async retry.** Without it, a five-minute Cura outage
permanently converts every quote in that window into a lower-confidence number
nobody ever revisits.

### G-6 🟠 Live-preview vs binding price will visibly disagree

Live preview must be sub-second, so it is parametric. The binding number is
sliced. **The customer will therefore watch the price change** when they click
Calculate. That is not a bug, but it must be designed:

- Label the live number **"estimate"** and the sliced one **"confirmed"**.
- If the delta exceeds a threshold, say so explicitly rather than silently
  swapping the number.
- Track the delta distribution as a production metric — it is Tier 1's accuracy
  scorecard, free of charge.

### G-7 🟠 Cura's supports and ours are different objects

When Tier 2 runs, use **Cura's** support volume and time — not our ray-cast
estimate. When falling back, ours. The `QuoteLine` must record which, because a
production job planned against one support model and printed against the other
will not match.

### G-8 🟡 The calibration chicken-and-egg

Calibration needs shop actuals; actuals need production; production is Phase 3.

**Mitigation:** for FDM, Tier 2 *is* the calibration target — you can fit Tier 1
against thousands of slices without a single physical print. For SLA/SLS/MJF/DMLS
there is no Tier 2, so those need **manual stopwatch-and-scale capture** on the
first jobs. Build the actuals-capture form early (it is a small form) even though
the production board is late.

### G-9 🟡 Non-FDM processes have no safety net

FDM has two independent engines that check each other. The other four have one.
This is the strongest argument for the **quote-on-request** posture on every
non-FDM process until it has calibration samples — and permanently for DMLS until
proven.

---

## 3. What must be sent to CuraEngine

**Verified today, `/analyze` accepts nine fields:** `file`, `printerId`,
`infillPercent`, `layerHeight`, `qualityType`, `speedPrint`, `supportEnabled`,
`materialKey`, `materialDensity`.

**Of those, `materialKey` is never sent by any caller** (audit P1-3), and the
upload-time preview hardcodes `infillPercent=20`, `layerHeight=0.2`.

### G-10 🟠 Parameters that materially change price and are not sent at all

| Parameter | Why it matters | Impact if wrong |
|---|---|---|
| **Mesh orientation** | see G-2 | 30 %+ on time and support |
| **Scale / units** | see G-1 | catastrophic |
| **`materialKey`** | drives temps → cooling → achievable speed | 10–25 % on time for engineering materials |
| **Wall count** | walls are the slowest feature | 15–30 % on time |
| **Top/bottom layer count** | solid skin is slow and dense | 10–20 % |
| **Support angle / density / pattern / type** | today only a boolean | 2× on support material |
| **Build-plate adhesion** (skirt/brim/raft) | a raft adds a full solid base | up to 20 % on small parts |
| **Nozzle diameter** | must match the physical machine, not just the profile | line width, hence everything |
| **Initial layer settings** | slow first layer is a fixed overhead | material on small parts |

**Required:** extend `/analyze` to accept the full parameter set, resolved from
the admin `Machine` + `Material` + `ParameterSet` records — and **fail loudly on
an unrecognised parameter** rather than silently ignoring it, which is how the
current `materialKey` bug survived so long.

### G-11 🟠 Silent-ignore is the failure mode to design out

Today, sending a parameter CuraEngine does not understand produces no error — the
slice just runs with defaults. `TEAM-TASKS.md` B0 records exactly this: identical
G-code from `infillPercent=5` and `infillPercent=80`.

**Required:** after each slice, **assert the settings took effect** — parse the
G-code header, compare the echoed settings against what was requested, and error
on divergence. A slicer that silently ignores your input is worse than one that
crashes.

---

## 4. Pricing correctness

### G-12 🟠 Powder-bed nesting is priced per part, but produced per build

SLS/MJF/DLP cost is dominated by the build, not the part. Quoting ten parts in one
project individually — each carrying its own `buildShare` — massively over-charges
versus packing them into one build. Customers who know the process will notice
immediately, and it is the exact behaviour that makes people distrust automated
quoting.

**Required (v1, honest and simple):**
- Price per part conservatively, and **show it as such**.
- Add a **project-level batch pass** for powder-bed processes: if N parts share a
  process and material, estimate a packed build and re-allocate. Even a crude
  bbox-packing heuristic beats naive summation by a wide margin.
- Give internal staff a **"re-quote as one build"** action in the quote builder.

### G-13 🟠 Quantity breaks the build-share model

`buildShare × quantity` is only valid while the product is below 1. Fifty copies
of an SLS part span multiple builds, with the last one partly empty.

**Required:** `builds_needed = ceil(quantity / parts_per_build)` and charge whole
builds, with the partial final build either absorbed or surfaced as a
"quantity 47 costs the same as 50" hint — which is genuinely useful to customers.

### G-14 🟠 GST is hardcoded and place-of-supply is ignored

`confirm-order` applies a flat `subtotal × 0.18`. Real Indian GST needs:

- **IGST vs CGST+SGST** determined by customer state vs. the place of supply
- **HSN codes** per material/process — 3D printing services and goods differ
- **Sequential, gap-free invoice numbering** per financial year
- **Exports** as zero-rated with LUT handling
- Correct handling when the customer supplies no GSTIN (B2C) vs. does (B2B)

**Required:** tax becomes a resolved calculation with its own config, not a
constant. Get it reviewed by an accountant before launch — this is on the launch
checklist for good reason.

### G-15 🟠 Rounding policy is undefined

With integer paise, `round(unit) × quantity ≠ round(unit × quantity)`. For 100
units the divergence is visible on the invoice.

**Required:** compute in paise at full precision, **round once at the line total**,
and derive the displayed unit price from the line total. Document it in one place
and test it.

### G-16 🟡 Shipping ignores volumetric weight

Couriers charge `max(actual_weight, volumetric_weight)`. A large hollow enclosure
is light and expensive to ship. Current model is weight-only.

**Required:** `volumetric = L × W × H / divisor` (divisor an admin setting,
typically 5000 for domestic), take the max, and account for the packed-box size
rather than the raw part bbox.

### G-17 🟡 Quote expiry vs. material price moves

Quotes are honoured for 30 days from their snapshot — correct behaviour. But if
filament prices move 15 %, the shop is exposed on every live quote.

**Required:** an admin view of **live-quote exposure** — total value of unexpired
quotes priced at superseded material costs — so someone can decide to shorten
validity or absorb it knowingly.

### G-18 🟡 No inventory or lead-time concept

Nothing knows whether a material is in stock or a machine is booked for three
weeks. `confirm-order` hardcodes `estimatedDays: 3`.

**Required at minimum:** a per-material `inStock` flag that hides or flags
unavailable materials, and a **crude capacity model** — even
`sum(queued print hours) / available machine hours` — so the promised date is not
fiction. A missed delivery date costs more goodwill than a slightly higher price.

---

## 5. Correctness & concurrency

### G-19 🟠 No idempotency anywhere

Double-clicking **Calculate** creates two `QuoteLine`s and two slices. Double
submitting checkout creates two orders. A retried webhook double-credits (already
called out) — but the same class of bug exists on every mutating endpoint.

**Required:** client-generated `Idempotency-Key` on every POST that creates
something, deduplicated server-side for a bounded window.

### G-20 🟠 Cache keys must include everything that changes the answer

Geometry hash alone is not enough. The estimate cache key must include: geometry
hash, **scale/units**, **orientation transform**, every resolved parameter,
machine profile, material key, tier/`source`, **and engine version**. A version
bump must invalidate — otherwise a fixed bug keeps serving its old wrong answer.

### G-21 ✅ DFM results must be snapshotted, not re-fetched — fixed, PR #110 (2026-08-08)

If a quote re-reads the DFM score at order time and the DFM engine has been
updated, the gate decision changes retroactively. Snapshot the score, verdict,
orientation and `dfmVersion` onto the `QuoteLine`, and treat it as immutable.

**Closed.** `pricing.py` writes `dfmScore`/`dfmVerdict`/`dfmAnalysisJson` onto
`QuoteLineItem` once at quote time; `confirm-order`/`checkout` read only that
stored snapshot, never re-call the DFM service. Confirmed by a docs-vs-code
audit, 2026-08-10 — left as ✅ here (not deleted) so the table below still
resolves.

### G-22 🟡 Slicer worker exhaustion is a denial-of-service

Uploads are unauthenticated and slicing is expensive. Fifty large STLs pins every
CuraEngine worker and quoting stops for everyone.

**Required in Phase 1, not Phase 3:** per-session concurrency limits, a bounded
queue with fast rejection, hard timeouts, and rate limiting on upload and
calculate. The job runner can come later; the limits cannot.

### G-23 🟡 Guest sessions are device-bound

A guest configures on their phone and checks out on a laptop — and the project is
gone. The anonymous session cookie does not travel.

**Required:** an **"email me this project link"** escape hatch that mints a signed,
expiring resume token. It doubles as a lead capture, which makes it easy to
justify.

---

## 6. Process & production

### G-24 🟡 Quoted orientation must survive to the shop floor

Covered in G-2, restated because it spans tracks: the transform must appear on the
production job card, and the downloadable mesh should already be oriented. A part
printed in a different pose than it was quoted in invalidates the actual, which
then poisons the calibration data.

### G-25 🟡 No rework or reprint state

Prints fail. The scrap rate covers it statistically in pricing, but the operational
flow has nowhere to record "this one failed, reprinting". Without it, actuals are
corrupted by failed jobs and calibration degrades.

**Required:** a `reprint` state on the production job with a reason code, excluded
from calibration samples but included in scrap-rate measurement.

### G-26 🟡 Machine capability vs. material certification

Not every machine should run every material — an abrasive CF filament needs a
hardened nozzle. The `MachineMaterial` table exists in the plan; the **enforcement**
must be real, in auto machine selection *and* in manual internal override.

---

## 7. Delivery risks for a parallel team

### G-27 🟠 `schema.prisma` is a merge-conflict magnet

Three engineers editing one Prisma schema with linear migrations will collide
weekly.

**Rule:** **Track A owns `prisma/schema.prisma` exclusively.** Others file a schema
request; A lands it within one working day. This is the single most important
process rule in `WORK-PLAN.md`.

### G-28 🟠 Contract drift between tracks

Track C builds against an API Track A is still writing. Without frozen contracts
they diverge silently and integration week becomes a rewrite.

**Rule:** contracts in `docs/contracts/` are frozen in week 0 and changed only by
a PR that **all three track owners approve**. Track C codes against MSW mocks
generated from them; Track B against fixture meshes; Track A against a fake
estimator.

### G-29 🟡 The FDM estimation model is one person's critical path

Eight days of focused geometry work that two other tickets depend on and that
cannot be parallelised. If that engineer is also doing the DFM repo split or STEP
ingestion, the phase slips.

**Rule:** protect it. Sequence everything else in Track B after it.

> [Annotation, `fix/architecture-beta`, 2026-07-31] The DFM repo split half of
> this risk is retired — `apps/dfm` is now a working git submodule pointing
> at `FracktalWorks/DFM-Engine` (verified: fresh `uv sync` + full 58-test
> suite pass from the submodule checkout). STEP ingestion is unaffected and
> remains open.
### G-30 🟡 Payment gateway KYC is paperwork-bound

Razorpay merchant onboarding takes days to weeks and no amount of engineering
accelerates it.

**Rule:** submit the application in **week 1 of Phase 0**, before any payment code
is written.

---

## Where each item is handled

| Item | Track | Ticket |
|---|---|---|
| G-1 units | B + C | P2-2a *(new)* |
| G-2 orientation | B + A + C | P2-2b *(new)* |
| G-3 mesh size limits | B | P2-1 |
| G-4 tessellation pinning | B | P3-8 |
| G-5 fallback policy | B + A | P2-4 |
| G-6 estimate vs confirmed UX | C | P2-12 |
| G-7 whose supports | B | P2-4 |
| G-8 calibration bootstrap | B | P2-6 |
| G-9 non-FDM safety net | B + PM | P3-0 go-live checklist |
| G-10/G-11 slicer parameters | B | P2-5 |
| G-12/G-13 nesting & quantity | B | P3-0 |
| G-14 GST | A | P1-4 |
| G-15 rounding | A | P0-3 |
| G-16 volumetric shipping | A | P1-4 |
| G-17 quote exposure | A + C | P2-12 |
| G-18 inventory & lead time | A | P3-2 |
| G-19 idempotency | A | P1-1 |
| G-20 cache keys | B | P2-1 |
| G-21 DFM snapshot | A | P1-1 |
| G-22 worker exhaustion | A | P1-2 |
| G-23 guest device hop | A + C | P1-2 |
| G-24 orientation to floor | A + C | P3-2 |
| G-25 rework state | A | P3-2 |
| G-26 machine capability | B | P2-11 |
| G-27–G-30 delivery | all | `WORK-PLAN.md` |
