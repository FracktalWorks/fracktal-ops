# Fracktal OPS — Team Task Breakdown

**Status:** active tactical board · pending work only, as of 2026-07-31
**Rule for every task:** done = subtasks checked + tests green (`unittest` / `tsc`) + verified live on the running stack + PR reviewed by one teammate.
Owner keys: **BE** backend · **FE** frontend · **AM** DFM/geometry (dfm-engine author) · **OPS** devops-leaning dev · **PM** you.

**Looking for what's already done?** → `docs/PROGRESS.md`. This file used
to carry a condensed "recently completed" section; it's been split out
entirely so this board stays 100% actionable — every line below is
pending work, nothing here is historical narrative.

## How this relates to `docs/ROADMAP.md`

`ROADMAP.md` is the phase structure (Phase 0–4, ticket IDs `P<phase>-<n>`,
🔒 = launch blocker) the founder pushed 2026-07-30. **This doc stays the
day-to-day board** — per `ROADMAP.md`'s own words, nothing here is discarded,
items are absorbed into phases. Where a task below has a roadmap
counterpart, its ticket ID is cross-referenced inline (`→ P2-4`, etc.) — if
the two ever disagree on scope, `ROADMAP.md` wins (it's the newer, reviewed
document), but come back here for exact implementation state and PR history.

---

## 🚨 CRITICAL — security/data-integrity

Found 2026-07-31 by a final pre-implementation full-app pass (4 parallel
audits: backend, frontend, slicer/DFM re-verification, docs).

- [x] **CRIT-1 (BE).** ✅ Fixed 2026-07-31. `GET /api/quotes/`,
      `GET /api/quotes/{item_id}`, `PATCH /api/quotes/{item_id}`
      (`quotes.py:132,185,270`) had no auth guard at all — anyone could
      list every internal quote line item and rewrite
      `calculatedPrice`/`taxAmount`/`shippingPrice`/`internalNotes` on an
      existing record. Added `require_role(["internal","admin"])` to all
      three, matching the pattern already used on `POST /`.
- [x] **CRIT-2 (BE, partial — see note).** `GET /api/customers/` and
      `GET /api/customers/{customer_id}` ✅ fixed 2026-07-31 — confirmed
      zero frontend callers, gated with `require_role(["admin","internal"])`
      same as the `projects.py` precedent. **`GET /api/customers/orders/all`
      and `GET /api/customers/orders/{order_id}` deliberately left
      un-gated** — these are genuinely called by real, unauthenticated
      guest pages today (`CustomerLayout.tsx`, `CustomerQuotesPage.tsx`,
      `OrdersListPage.tsx`, `CheckoutPage.tsx`, `OrderPage.tsx`); a blanket
      role guard would break live guest order-viewing, since guest
      checkout has no session/ownership concept to scope against. Root
      cause confirmed in `OrdersListPage.tsx`'s own comment: *"If not
      [authenticated], show all (for testing/demo)... Ideally the backend
      should filter this based on auth token."* — a known, self-
      acknowledged shortcut, not intended behavior.
      **✅ Fixed 2026-08-01, without waiting for the full anonymous-session
      work.** Added `get_current_user_optional` (`auth.py`) and re-scoped
      `list_orders`: staff JWT → unchanged (everything); a logged-in
      customer JWT → scoped to their own `userId` server-side; anonymous
      → must pass explicit `ids` (comma-separated order UUIDs the browser
      already possesses) or gets an empty result, never the full table.
      The real order ID is now persisted client-side right after checkout
      succeeds (`lib/guestOrders.ts`, called from `CheckoutPage.tsx`), and
      `OrdersListPage.tsx`/`CustomerQuotesPage.tsx`/`CustomerLayout.tsx`
      all send it plus `Authorization` when present
      (`guestOrderIdsQueryParam()` + `getAuthHeaders()`). This is a
      pragmatic stopgap, not the final architecture — a real anonymous-
      session model (`TARGET-ARCHITECTURE.md` §4.1, `P1-2`) is still the
      right long-term fix (survives a cleared localStorage, works across
      devices), but the severe "every order to any anonymous visitor" hole
      is closed today.
      **Follow-up found + fixed 2026-08-03** during a live functional pass:
      the logged-in-customer branch of `list_orders` scopes strictly by
      `Order.userId` and never falls back to `ids=` when a JWT is present —
      and `place_order`'s direct cart-checkout path (used whenever a
      customer checks out without a prior `confirm-order` call) never set
      `userId` on the Order it created, only `customerId` (a separate,
      email-keyed table). Net effect: a logged-in customer using the
      direct-cart checkout flow could never see their own order in their
      order history. Not a security regression — cross-account/anonymous
      access still correctly returns nothing, verified live — just a real
      visibility bug for the account's own data. Fixed: `place_order` now
      sets `userId` on both the create and (as a non-overwriting backfill)
      update paths. Verified live end-to-end against the dev Supabase
      instance: placed an order as a real logged-in test customer,
      confirmed `Order.userId` now matches, `GET
      /api/customers/orders/all` now returns exactly that order.
- [x] **CRIT-3 (BE).** ✅ Fixed 2026-07-31. Path traversal in
      `upload.py`'s `GET /{filename:path}` local-storage fallback —
      resolved the requested path against the `uploads/` directory and
      reject anything that escapes it, instead of a raw
      `os.path.join` + no check.
- [x] **CRIT-4 (AM, cross-repo).** ✅ Fixed 2026-07-31. Confirmed the
      intended target was 100MB (matches the backend's mirrored constants
      and `CustomerHomePage.tsx`'s client cap — this was the tail of an
      earlier, never-finished cap-raise task). Raised
      `apps/dfm/main.py`'s `MAX_UPLOAD_BYTES` 50MB→100MB, committed+pushed
      to `FracktalWorks/DFM-Engine` (`6abb317`), bumped the submodule pin
      here, updated `HOW_IT_WORKS.md`, `DfmCheckPage.tsx`'s two "50MB"
      text references, and doubled `dfmCheckerApi.ts`'s client timeout
      (60s→120s) to give larger meshes room. DFM's own 58-test suite still
      green after the change.

Found 2026-08-01 by a principal-level audit pass across the pricing engine
and the full customer/internal app flow:

- [x] **CRIT-5 (BE).** ✅ Fixed 2026-08-01 (PR #63). Pricing-engine
      correctness: `engine_config.py`'s range check let a NaN value
      straight through (`nan < min_v`/`nan > max_v` are both `False` in
      Python) into every subsequent quote's arithmetic; a `DfmRule.check`
      value had zero validation against what `dfm_policy.py` actually
      evaluates, so a misspelled check name saved fine and silently never
      fired, forever; `pricing.py` silently substituted `materials[0]`
      (whatever the DB returned first) when a `materialId` didn't match
      any row, quoting a completely different material's rate/density/
      margin with no error; `process_models.py`'s per-process param models
      didn't set `extra="forbid"`, so pydantic v2 silently *dropped* a
      misspelled `ProcessParameter` key instead of raising, despite the
      module's own docstring claiming this was already prevented. All four
      fixed with regression tests (56/56 pass).
- [x] **CRIT-6 (FE).** ✅ Fixed 2026-08-01 (PR #64). The DFM printability
      gate was bypassable: `CustomerHomePage.tsx`'s "Get Quote for Entire
      Project" button (the only button in the customer flow actually
      wired to `POST /confirm-order` — each `InlinePartCard`'s own
      `onPlaceOrder` is a no-op) never checked any part's DFM score. Each
      card's own "Confirm" correctly disables below threshold, but that
      was purely decorative — a customer with one low-scoring part among
      several calculated ones could place the whole order anyway. Same
      threshold check now applied at the project level.

---

## 🔴 HARD — reserved for you

### H1. CuraEngine `speed_print` / `infill_sparse_density` insensitivity (was B0.7)

✅ **Root cause found and fixed 2026-08-03**, verified against the real
CuraEngine binary (not just the API wrapper) and end-to-end through the
live `/analyze` HTTP endpoint.

**Root cause**: every Julia/Volterra/Snowflake/Twin-Dragon `.def.json`
baked `speed_print` and `infill_sparse_density` as forced `"value"`
formulas (constants — `"value": "50"`, `"value": "20"`) instead of plain
`"default_value"`. That part matched the old suspicion above. But fixing
*only* that turned out insufficient — direct testing against the raw
CuraEngine binary (`docker exec ... /app/bin/CuraEngine slice ...`, bypassing
slicer.py entirely) showed `-s infill_sparse_density=0` vs. `=100` still
producing **byte-identical G-code**, in every scope (global/`-e0`/mesh).

The real mechanism: `infill_sparse_density` doesn't drive the toolpath
directly — `fdmprinter.def.json`'s own `infill_line_distance` setting does,
via a `"value"` formula that derives it *from* `infill_sparse_density`.
CuraEngine's CLI resolves that formula **once, at JSON-load time** — it
never recomputes a `"value"`-formula setting from a later `-s` override of
its inputs. Confirmed conclusively: `-s infill_line_distance=<X>` set
*directly* changed print time/mass substantially; overriding its input
(`infill_sparse_density`) never did, at any value, on any scope.
`speed_print`'s downstream child speeds (`speed_wall`, `speed_infill`, etc.)
have the identical structural problem, but in practice **no live caller
ever passes `speedPrint`** — real quotes get their wall/infill speeds from
the quality profile's `.inst.cfg` (flat literal numbers, not formulas), so
that half of the bug, while now fully explained, wasn't actually affecting
customer-facing prices. `infillPercent` *is* always passed by every real
quote, so that was the one silently wrong number in every FDM quote.

**Fix**: `apps/slicer-service/slicer.py` now computes `infill_line_distance`
itself (same formula CuraEngine uses for the `grid` pattern, forced
explicitly so it doesn't depend on whatever pattern a given machine's
`.def.json` happens to bake) and passes it straight through via `-s`,
instead of trusting the engine to derive it. All 10 non-base `.def.json`
files had their illegal `speed_print`/`infill_sparse_density` `"value"`
locks removed too, so both are at least correctly overridable now even
though only infill needed the deeper fix.
**Verified**: 20mm test cube, 10% vs. 80% infill — print time 3703s → 7730s,
mass 3.9g → 8.8g (previously byte-identical at any density). 5 new
regression tests in `apps/slicer-service/test_slicer.py` (mock-subprocess,
asserting the CLI args per the PR rubric's own requirement for `slicer.py`
changes) + all 17 existing `test_geometry.py` tests still green.
Also fixed in the same pass: `InlinePartCard.tsx`'s real pricing-determining
slice call never sent `materialKey` despite a comment claiming it did
(the exact gap CLAUDE.md's Slicer Service section already flagged) — now
does, so material choice affects print temperature/cooling too, not just
mass.

### H2. Reconcile the pricing/schema architecture against the founder's spec

This session built a `ProcessFamily`-enum-based per-process schema
(typed Pydantic cost models, `PROCESS_MODEL_REGISTRY`) and migrated it live
against production data. The founder's `docs/PRICING-ENGINE-SPEC.md`
(pulled 2026-07-30, → `P2-7`/`P2-8`) specifies a materially different
design: `Printer` → `Machine` rename + `processId` FK, a new
`MachineMaterial` join table, `ParameterSet`/`PostProcessingStep`/
`CustomerPricingAgreement`/`EngineConfigAudit`/`MachineMaterialCalibration`
tables, a six-level config resolution chain with mandatory `resolvedFrom`
provenance, `POST /api/pricing/quote` replacing `/pricing/calculate`
(persisted `QuoteLine`, integer-paise money, mandatory `idempotencyKey`,
DFM snapshotting, `confidence`/`gate` workflow), volume-based costing modes
for non-FDM processes, and build-packing/batch quoting for powder-bed
processes. DMLS (in the founder's process list, not in this session's
enum) ships quote-on-request only, never auto-priced.

**Why this is reserved**: it's a full schema + API-contract rework
touching every pricing consumer (customer flow, dashboard quote builder,
admin config pages), decided mid-session to be done "everything, including
the P0 stateful rewrite" — then explicitly paused before any implementation
began so this task-extraction pass could happen first. Needs your call on
sequencing against Phase 2's other tickets before a team member starts
cutting schema migrations against live production data again.

---

## 👥 Team assignments (2026-08-03)

Assigned by Pavan. Everything below is picked up directly, worked in your
own branch, and opened as a PR against `main` — review happens on the PR,
nobody needs to sync up before starting. Ping Pavan only if you hit
something that needs a product/schema decision (anything under 🔴 HARD
above, or anything you find that isn't already on this board).

Every task in the Mid/Low tier now has an owner — including the ones
blocked on a decision or data only Pavan can provide. Those are still
*assigned*, just with an explicit "starts once X happens" note, so nobody
is idle waiting to be told to pick something up once the blocker clears.
The only things genuinely reserved for Pavan himself are the *decisions*
(🔴 HARD above, E5.1/E5.2's product call, supplying D2/F3.4's real
numbers) — never the engineering that follows from them.

**Backend — mid-level:**
- **[@ReebanAustrive](https://github.com/ReebanAustrive)** — §B0.5/B0.6
  (vendored material/printer data reconciliation against Fracktory-5) +
  §B4 (real per-variant quality profiles) + the `profiles/quality/` not-
  actually-read gap noted in §E (same area, same PR is fine). Read
  `.claude/skills/slicer-service/SKILL.md` first — it has the exact
  candidate files/names already researched. **Also owns, start once
  unblocked**: §C1 (machine-fit schema + split-plan service — blocked on
  Pavan's 🔴 H2 schema call, don't start the schema fields yet, but the
  6-permutation bbox-fit algorithm itself has no dependency and can be
  written now against either schema shape) and §F3.4 (seed real
  per-material DFM thresholds — blocked on Pavan supplying real shop
  calibration numbers; the admin-entry plumbing can be built now against
  placeholder values, swap in real ones when Pavan has them).
- **[@SandhanamK](https://github.com/SandhanamK)** — §B1's backend half
  (`SliceCache` Prisma table + cache-key logic) + §D1's backend half
  (`OrderItem` actuals fields + capture endpoint) + §E1.3 (quick check-in
  with the `backend` branch's author on whether `pricing_configurations`
  is still relevant). **Sequencing note**: §B1 needs §A1 (below) done
  first to be meaningful — check with Aniket before starting. **Also
  owns, start once unblocked**: §C2 (wire `DfmRule` actions/charges into
  quoting — blocked on 🔴 H2 same as C1), §D2 (tune process parameters —
  the admin-entry + back-test engineering is yours; Pavan/finance still
  need to supply the actual invoice/utilization numbers first), §D3
  (per-process DFM rules in the separate `DFM-Engine` repo — you already
  have context there from the footprint-tolerance fix), §E3.1–E3.5
  (Railway env hardening — confirm you have dashboard access with Pavan
  first; **the Supabase `service_role` key rotation specifically needs
  Pavan looped in before you rotate it**, it's a shared production
  secret, not because you can't do the mechanical work), and §F4.2
  (promote DFM checks into the live `DfmRule` pipeline — this one's a
  real "not yet, not enough data" trigger rather than a today-task; keep
  an eye on real order volume and raise it once it looks worth doing).

**Frontend — mid-level:**
- **[@aniketmukherjee-jpg](https://github.com/aniketmukherjee-jpg)** —
  §A1.3/A1.4/A1.6/A1.7: walk the full customer journey live (upload →
  configure → Calculate → cart → checkout → order), log and fix every
  break with console/network/backend-log evidence, screen-record the
  working result and attach it to the PR. This is the one everyone else's
  work is downstream of — flag Pavan immediately if A1.6 turns up broken
  in a way that looks like the CuraEngine `speed_print` mystery (🔴 H1
  above) rather than a new bug, don't spend time chasing that yourself.
  **Also owns, start once unblocked**: §E5.3 (build the actual DFM-failure
  gate/banner/hand-off UI — the fields it needs already reach the
  frontend; blocked only on Pavan's E5.1/E5.2 call on which UX pattern —
  auto-quote-with-charges vs. always-consult — ping him for that decision
  specifically, then build whichever he picks).
- **[@Naveenthesparrow](https://github.com/Naveenthesparrow)** — §E4
  (Vitest + RTL setup, ≥10 tests on the money path) + §B1's frontend half
  (estimate-vs-measured price badge, once Sandhanam's backend half lands)
  + §B3 (persist DFM auto-orient through to the real slice — needs §B1
  merged first).

---

## 🟡 MID/LOW — assignable to team (review via PR)

### §A. Finish customer-flow stabilization (`FE + BE pair`, ~1–2 days)

- [ ] A1.3/A1.4 Walk the full journey (drop STL → card → 3D preview → DFM
      panel → material/infill/precision → Calculate → breakdown → cart →
      checkout → order row in DB), log and fix any break with
      console+network+backend-log evidence.
- [ ] A1.6 Verify changing material/precision changes price (re-slice path)
      — **note**: per H1 above, this may currently be broken for infill/
      layer-height specifically; a failure here may just be re-confirming
      H1, not a new bug.
- [ ] A1.7 Screen capture of the working journey, attach to PR.
- [x] **Fixed 2026-08-01 (PR #61).** Toast/notification no-op — migrated
      all 9 `addNotification()` call sites to the working `use-toast.ts`
      system (same message/type, just plumbed through the toaster that's
      actually mounted); removed the now-dead `notifications` state/action
      from `uiStore.ts` after confirming zero remaining callers.
- [x] **Fixed 2026-08-01 (PR #61).** Dead buttons — removed `OrderPage.tsx`'s
      "Download Invoice"/"Email Confirmation" (no backend endpoint exists
      for either, confirmed via grep — a button doing nothing is worse than
      no button). `InternalOrdersList.tsx`'s "Filter" wired to a real
      minimal status filter (dropdown populated from statuses actually
      present in the loaded orders) instead of removed.
- [x] A3. ✅ Fixed 2026-08-01 (PR #60). `scripts/dev.ps1` — checks ports
      8001/8002/8006/8080, prompts before killing an occupier (`-Force` to
      skip), starts each service as a background job, polls health
      endpoints, prints a health matrix. `apps/frontend/.env.example`
      confirmed already accurate (no changes needed). README's "Local
      development" section added. **Not yet verified live** (the PR's own
      author had no DB credentials in its isolated worktree to actually
      bring the stack up end-to-end) — a real fresh-clone smoke test is
      still worth doing before trusting this fully.

### §B. FDM quoting accuracy remainder (`BE + FE`, needs H1 resolved first for B1/B3 to be meaningful)

*Full technical context: `.claude/skills/slicer-service/SKILL.md`.*

- [ ] B0.5/B0.6 Reconcile vendored data against the real `Fracktory-5`
      source: `julia_basic` has no upstream equivalent (real candidates
      found: `julia_250` for the basic tier, `volterra_300_alf` for the
      heated-chamber/engineering-material tier — decision needed, replace
      outright or keep as placeholder + add real rows); material list has
      3 divergent/missing entries each way (ours: `fracktal_aquatek-bvoh`
      vs. their `fracktal_bvoh`, plus an untracked `fracktal_cpe`; theirs:
      `abs+`/`cf-abs`/`cf-pc`/`cf-petg`/`peek`/`plapluss`/`ultem9085` we
      don't carry).
- [ ] B1. Slice-result cache (`SliceCache` Prisma table, sha256 cache key
      over geometry+config, estimate-vs-measured price badge in FE) — needs
      A1 done.
- [ ] B3. Persist DFM auto-orient recommendation through to the real slice
      (`InlinePartCard.tsx::handleCalculate` currently sends the
      as-uploaded, unrotated file regardless of what auto-orient
      recommends) — needs B1.
- [ ] B4. Real per-variant quality profiles (→ `P2-5`) — `julia_250`/
      `volterra_300_alf` need `base_fracktal_printer`'s 7 global tiers
      vendored (not yet copied in); canonical 3-tier naming already decided
      (`Normal`/`High`/`Ultra`, zero renaming needed — these names already
      exist unchanged across every quality dir checked). *(The G-code
      `;TYPE:SKIRT` misattribution bug mentioned here is already fixed —
      see PR #62 above.)*
- [x] **Fixed 2026-08-01 (PR #61).** `InlinePartCard.tsx`'s calculate-time
      call now sends `materialKey: selectedMaterial?.name` (confirmed both
      `apps/slicer-service/main.py` and `lib/api.ts` already accepted/
      threaded it — it was just never sent). **Still open, low priority**:
      `upload.py`'s upload-time *preview* call still sends only
      `printerId`/`infillPercent=20`/`layerHeight=0.2` hardcoded (every
      upload previews as PLA) — preview-only, doesn't affect the real
      price, not addressed in this pass.
- [x] **Fixed 2026-08-01 (PR #62, → `P2-4`/`P2-5`).** Per-TYPE time split
      from G-code: `wallTimeS`/`infillTimeS`/`supportTimeS`/`skirtTimeS`
      added to `geometry.py`'s `parse_print_statistics`, threaded through
      `models.py` → `pricing.py`'s `SlicerInput` → frontend types.
      Deliberately **not** wired into `pricing_engine.py`'s actual cost
      formula yet (still one lump `printTimeSeconds`) — additive plumbing
      for a future refinement, flagged as a decision not an oversight.
      `labor_cost` → `post_processing_cost` renamed everywhere in the
      ephemeral `/pricing/calculate` breakdown (backend + frontend); the
      persisted `QuoteLineItem.laborCost` DB column deliberately left
      alone (needs a migration, out of scope here). The `SKIRT` G-code
      bucket bug from B4 below is fixed as part of the same change.

### §C. Fit-check, split plan, DFM rules & charges (`BE + FE`, → `P3-6`/`P2-9`)

✅ **Unblocked 2026-08-04 — H2 landed.** `Machine.processId` (real FK,
replacing the old loose `ProcessFamily` enum match) and the
`MachineMaterial` join table (structure only) both exist now. C1's field
list below (`slicerId`/`bedMarginMm`/`qualityDirName`/`heatedChamber`/
`maxNozzleTempC`, `slicerMaterialKey`) is **additive work on top of that
foundation**, not blocked by it anymore — start whenever picked up.

- [ ] C1. Machine-fit analyzer + split plan — additive schema fields
      (`slicerId`/`bedMarginMm`/`qualityDirName`/`heatedChamber`/
      `maxNozzleTempC` on `Machine`, `slicerMaterialKey` on `Material`),
      6-permutation bbox-fit service reusing the same algorithm
      `apps/dfm`'s `build_volume.py` already has (now cross-repo —
      reimplement rather than import, see
      `.claude/skills/slicer-pricing-architecture/SKILL.md`), split-plan
      ceil-division into segments/seams.
      **New, related, and worth picking up in the same pass**: DFM's
      accepted auto-orient recommendation now has real plumbing all the
      way to the slice (`apps/slicer-service` `/analyze`'s
      `rotationXDeg/Y/Z` params, fixed 2026-08-04 — see
      `docs/RISKS-AND-GOTCHAS.md` G-2) but nothing in the frontend calls
      it with real values yet. Building the actual customer-facing
      "optimize orientation" UX (toggle? auto-apply? — needs a product
      call, flag to Pavan) and threading DFM's `best_orientation` through
      `InlinePartCard.tsx`'s `slicerAnalyze()` call fits naturally here.
- [ ] C2. Wire `DfmRule` actions + charges into quoting — `dfm_policy.py`'s
      pass/warn/surcharge/consult/block resolution is scaffolding today,
      zero wiring into `/pricing/calculate` (its own docstring says so);
      needs `dfmVerdict`/`fitReport`/`charges[]` on the response, verdict
      banners + split-plan notice in FE, live-editable rule behavior
      verified with no redeploy. `MachineMaterial` CRUD routes/UI (table
      exists, no admin screen yet) fits naturally in the same pass.

### §D. Calibration & multi-process hardening (`BE + FE + AM`)

- [x] D1. ✅ **Done 2026-08-04 (PR #73, Sandhanam).** Actuals capture +
      quoted-vs-actual report — `OrderItem` actuals fields,
      `PATCH /orders/items/{id}/actuals` (internal-role capture),
      `GET /reports/calibration` (mean/P90 error per process/material).
      **Known limitation, not a blocker**: process+material matching is a
      "naive" first-match against same-order `QuoteLineItem`s — an order
      with two items of the same process/material could pair actuals with
      the wrong item's quote. Low-stakes (internal reporting only), worth
      hardening whenever this area gets touched again.
- [ ] D2. Tune process parameters with real shop numbers (→ `P4-7`) —
      source sheet from invoices/utilization/measured recoat times, enter
      via the existing Admin → Pricing Engine page, back-test against 2–3
      known past jobs per process. **DMLS note (per founder spec)**: stays
      quote-on-request only until this calibration lands, never auto-priced.
      **Related, same "need real numbers" shape**: 5 of 10 live materials
      (`ULTEM-9085`/`ULTEM`/`PolyPropylene`/`PA6`/`PEEK`) had no matching
      physics profile and silently sliced as PLA — `PolyPropylene`/`TPU`
      fixed 2026-08-04 (real files existed under different keys), but
      `PA6`/`PEEK`/`ULTEM`/`ULTEM-9085` have no real Fracktal-branded
      `.xml.fdm_material` data at all yet. Needs real datasheets (density,
      print/bed temp) before a profile can be authored — same
      "Pavan/finance supplies the numbers" shape as this ticket, worth
      bundling with whoever picks up D2.
- [ ] D3. Per-process DFM rules for SLA/DLP/SLS/MJF/PolyJet (→ `P4-2`,
      `CLAUDE.md` backlog #8/#23) — min-wall/trapped-volume/powder-escape/
      clearance checks, thresholds via the already-ready `DfmRule` table.

### §E. Hygiene, CI, deployment (`OPS`, parallel, low-risk)

- [ ] E1.3 Rebase/align the `backend` branch on the `EngineSetting`-over-
      `pricing_configurations` decision — **check with its author whether
      this is still relevant given H2's pending schema rework**, may be
      moot if that branch gets superseded first.
- [x] E2.3 ✅ Fixed 2026-08-01 (PR #60, → `P0-2`). `uv run prisma validate`
      added to `deploy-backend.yml`'s test job, runs on every backend CI
      pass (unconditional, not path-gated — the check itself is cheap).
- [ ] E2.4 branch protection blocking merge on red CI — **blocked, not a
      code problem**: attempted via the GitHub API 2026-08-01, both read
      and write on `main`'s branch protection return `403 Upgrade to
      GitHub Pro or make this repository public to enable this feature` —
      this repo's current GitHub plan doesn't support branch protection
      rules at all. Needs an org plan upgrade (GitHub Team or higher for
      private repos), not an engineering fix.
- [ ] E3.1–E3.5 Railway env hardening (fresh `JWT_SECRET_KEY`, scoped CORS
      origins, `SLICER_SERVICE_URL`/`DFM_SERVICE_URL`), first real staging
      deploy + `seed_config.py` run + `scripts/smoke.py` against staging,
      **rotate the Supabase service_role key** (it transited a chat
      earlier — do this regardless of anything else here), confirm the
      slicer image's `materials.py` fix survived into the built image.
- [ ] E4. Frontend test foundation (→ `P1-8`) — Vitest + RTL setup,
      ≥10 tests on the money path (pricing adapter, `addToCart` skip-unpriced
      regression, `InlinePartCard` real-endpoint calls), wire into CI.
- [ ] E5.3 Implement the DFM-failure UX decision once made — fields
      (`dfmError`/`analysisError`) already reach the FE, just need the
      actual gate/banner/hand-off behavior built. **E5.1/E5.2 (the decision
      itself + where to record it)**: `docs/PRICING-ENGINE-V2-PROPOSAL.md`
      §B10.1 is still the live open question (not re-decided by the
      founder's new docs) — needs a PM call: auto-quote-with-charges vs.
      always-consult for the DFM-failure/oversize case.
- [x] **Fixed 2026-08-01 (PR #62).** E6 repo hygiene — deleted
      `env_files.txt`/`usr_files.txt`/`requirements.txt`/`tiny.stl` and the
      7 unreachable loose `.inst.cfg` files; added a real
      `apps/slicer-service/.env.example` (`PROFILES_DIR`,
      `CORS_ALLOWED_ORIGINS`); wildcard CORS is now env-configurable
      (defaults to `*`, matching `apps/backend`'s existing pattern); the
      silent `except Exception: pass` around printer-def parsing in
      `slicer.py` now logs via `logger.exception(...)`.
- [ ] **New, from the docs-consistency audit (2026-07-31)**: real per-
      material/per-nozzle-size quality profiles exist under
      `apps/slicer-service/profiles/quality/` but are never read (only the
      generic global quality file applies); a material XML's `<machine>`
      override block is parsed out of scope. Low priority, documented in
      `.claude/skills/slicer-service/SKILL.md`.
- [x] **Fixed 2026-08-01 (PR #59).** `PrecisionCreate`/`PrecisionUpdate`'s
      `description` field silent-data-loss bug — added `description
      String?` to `PrecisionOption` in `schema.prisma` (matches
      `InfillOption`'s existing pattern), wired into both the create and
      update routes, regenerated the Prisma client. **Still open**: the
      real Postgres migration (`prisma db push`) hasn't been run against
      any real database yet — needs someone with DB credentials.
- [x] **Fixed 2026-08-01 (PR #61).** Dead component subtree —
      `PartCard.tsx`/`ThreeModelViewer.tsx`/`STLModel.tsx`/
      `printabilityTests.ts`/`components/parts/index.ts`/
      `PartConfigDrawer.tsx` deleted, each confirmed zero real importers.
      `UnitsSelect.tsx` deliberately **kept** per the caveat below (still
      earmarked for units-handling revival, not noise).
- [x] **Fixed 2026-08-01 (PR #61).** `any[]` on order data — moved
      `OrderItem` into `types/internal.ts` as a shared interface;
      `InternalOrdersList.tsx`/`InternalDashboard.tsx` now import it
      instead of using `any[]`. Caught a latent bug in the process:
      `i.jobItem?.process?.name` doesn't exist on the real shape (was
      always `undefined`) — corrected to `i.jobItem?.processName`.

### §F. DFM Checker remainder (`AM`, low priority — needs real usage data first)

- [ ] F3.4 Seed real per-material DFM thresholds — deliberately still open,
      needs shop calibration input, not fabricated values.
- [ ] F4.2 Promote specific DFM engine checks into the live `DfmRule`
      pipeline — deliberately deferred until compared against enough real
      orders to trust; not a build task yet, a "when we have the data"
      trigger.

---

## Suggested schedule (post 2026-08-03 assignment)

All 🚨 CRIT items are done. All remaining work below is assigned per the
"Team assignments" section above.

| Week | Tasks |
|---|---|
| 1 | Aniket: §A1 walkthrough (unblocks everyone downstream) · Reeban: §B0.5/B0.6 + §B4 (independent, start immediately) · Naveen: §E4 (independent, start immediately) · Sandhanam: §E1.3 (quick) then start §D1's backend half |
| 2 | Sandhanam: §B1 backend half (needs §A1 done) · Naveen: §B1 frontend half (needs Sandhanam's backend half) |
| 3 | Naveen: §B3 (needs §B1 merged) · Sandhanam: finish §D1 |
| — | H1/H2 (you) — no fixed week, unblocks §B3's real value and all of §C whenever resolved |

## Dependency map

```
Aniket §A1 ──► Sandhanam §B1(BE) ──► Naveen §B1(FE) ──► Naveen §B3
Reeban §B0.5/B0.6, §B4 ──► independent, no blockers
Naveen §E4 ──► independent, no blockers
Sandhanam §D1 ──► independent (schema is additive, doesn't touch H2's conflict area)
H1 (you) ──► real value of §B3/B1's "is this slice actually accurate" question
H2 (you) ──► unblocks §C entirely
```
