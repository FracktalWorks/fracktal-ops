# Fracktal OPS — Team Task Breakdown

**Status:** active tactical board · updated 2026-08-04.
**Rule for every task:** done = subtasks checked + tests green (`unittest` / `tsc`) + verified live on the running stack + PR reviewed by one teammate.

**Structure changed 2026-08-04 — one section per person, nothing mixed.**
Previously tasks lived under technical-area headings (§A/§B/§C/...) with
owner names sprinkled inline, and a separate summary duplicated the same
list — two places to check, and multiple people's tasks interleaved under
one heading. Now: **find your own name below and everything you own is in
that one section, in full, with nothing from anyone else's plate mixed
in.** Ticket IDs (B0.5, C1, D2, ...) are kept only as a cross-reference tag
back to `docs/ROADMAP.md`/`docs/PROGRESS.md` — you don't need to look them
up elsewhere to know what to do.

If you don't see your name anywhere below, you have nothing currently
assigned — check with Pavan rather than picking up someone else's task.

**⚠️ Status change, 2026-08-04**: `.github/workflows/deploy-{backend,
frontend,slicer}.yml` were deleted (each bundled a test/type-check job
with an auto-deploy-on-push job) — removed per explicit request, not a
default recommendation. Net effect: **there is currently no automated
test gate on this repo at all** — `ROADMAP.md`'s P0-2 ("a PR that breaks
types or tests cannot merge") is now further from true than before, not
closer, and this repo's GitHub plan already couldn't enforce branch
protection anyway (see E2.4 below), so nothing blocks a red PR from being
merged. Separately, the one CI check still wired up
(`claude-pr-review.yml`) has been failing on every run since before this
change too, but for an unrelated reason — the repo is missing an
`ANTHROPIC_API_KEY`/`CLAUDE_CODE_OAUTH_TOKEN` secret, so the action can't
even start. Flagged to Sandhanam's env-hardening section below.

**Looking for what's already done?** → `docs/PROGRESS.md` is the narrative
history. The "✅ Completed reference" section near the bottom of this file
also lists finished tickets with their PR numbers, kept only so ticket IDs
still resolve to something — it's not owned by anyone and needs no action.

## How this relates to `docs/ROADMAP.md`

`ROADMAP.md` is the phase structure (Phase 0–4, ticket IDs `P<phase>-<n>`,
🔒 = launch blocker) the founder pushed 2026-07-30. **This doc stays the
day-to-day board** — per `ROADMAP.md`'s own words, nothing here is discarded,
items are absorbed into phases. Where a task below has a roadmap
counterpart, its ticket ID is cross-referenced inline (`→ P2-4`, etc.) — if
the two ever disagree on scope, `ROADMAP.md` wins (it's the newer, reviewed
document), but come back here for exact implementation state and PR history.

---

## 🚨 CRITICAL — security/data-integrity (all fixed, reference only)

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

## 🔴 HARD — reserved for Pavan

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

**Follow-up found + fixed 2026-08-04, same root shape as H1**: the H1 fix
itself hardcoded `infill_pattern=grid` (multiplier 2 in CuraEngine's own
`infill_line_distance` formula) to make the computation deterministic —
but every Julia/Volterra/etc. machine actually bakes `triangles`
(multiplier 3). `slicer.py` now reads each machine's own baked pattern
from its `.def.json` instead of assuming grid. Verified: triangles vs.
grid at identical density/nozzle is exactly a 1.5× distance ratio — a
real, substantial, now-fixed overestimate of both mass and machine time
on every Julia-family machine.

**Real Fracktory-vs-our-app side-by-side, run 2026-08-04** — the real
Fracktory 5.9.13 desktop app (installed locally, bundles CuraEngine 5.9.2)
was sliced directly via its own `CuraEngine.exe` CLI against 3 real STL
files (`laptop-stand`, `Stanford_Bunny`, `caliper`) across 7 configs each
(infill 10/20/50%, quality Normal/High/Coarse, nozzle 0.25/0.4/0.6mm),
using its own real printer (`julia_250`) and real default material
(`fracktal_plapluss_175`, PLA+, 205°C/60°C, density 1.24), then compared
against `apps/slicer-service` slicing the identical files at matched
settings (closest available printer `julia_basic`; material `pla`, 190°C —
we don't carry a `plapluss` profile, see Reeban's section below). Full
21-row raw data lives in `docs/PROGRESS.md`'s 2026-08-04 entry.

**Result — mass matches, time does not**: filament mass agreed within
0.5–8% across all 21 configs (validates the density/volume math end to
end). Print time was **consistently and substantially overestimated by our
app — 1.3× to 3.06×** — and the overestimate gets *worse* the smaller the
part (caliper, the smallest of the 3: 2.3×–3.06×; laptop-stand, mid-sized:
1.3×–1.66×; bunny: 1.4×–2.1×, noisier). This inverse-with-size pattern is
the strongest lead yet on the "prices drastically double" complaint being
about **time, not mass** — small/detailed parts are penalized hardest,
which matches customer reports of small parts quoting absurdly high more
than large ones. Ruled out live (not guessed): `cool_min_layer_time` (our
def bakes 75s vs. the real chain's 6s — forcing 6s on the caliper reproduced
byte-identical output, so the clamp isn't biting here) and
`retraction_combing` (identical `off` in both). **Not yet root-caused** —
needs the same rigorous `-v` verbose-output diff methodology H1 itself
used. Assigned to Reeban below, folded into his B0.5/B0.6 work since it's
the same "our defs vs. the real Fracktory-5 source" investigation.

**Also fixed 2026-08-04, same session**: `Machine.nozzleSizeMm` (the
dashboard field) now actually reaches the real slice as an explicit
override — previously nozzle size only ever came from regex-parsing a
hardcoded string inside the machine's own `.def.json`, so editing it in
the dashboard did nothing. Wired through for the internal quote builder
(which has real machine selection); the customer flow still has no
machine-selection UI at all (see Reeban's C1 item below, and backlog #21)
so there's no "selected machine" to pull a real nozzle size from there yet
— that's a separate, bigger ticket, not re-scoped here. Verified live
against the rebuilt container: `nozzleSizeMm=0.8` vs. no override produces
substantially different print time/mass/infill volume for the same STL.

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

*Depends on H2's schema decision landing first — `Printer`/`Machine` field
additions below should target whichever schema wins.*

- [ ] C1. Machine-fit analyzer + split plan — additive schema fields
      (`processFamily`/`slicerId`/`bedMarginMm`/`qualityDirName`/
      `heatedChamber`/`maxNozzleTempC` on Printer-or-Machine,
      `slicerMaterialKey` on Material), 6-permutation bbox-fit service
      reusing the same algorithm `apps/dfm`'s `build_volume.py` already has
      (now cross-repo — reimplement rather than import, see
      `.claude/skills/slicer-pricing-architecture/SKILL.md`), split-plan
      ceil-division into segments/seams.
- [ ] C2. Wire `DfmRule` actions + charges into quoting — `dfm_policy.py`'s
      pass/warn/surcharge/consult/block resolution is scaffolding today,
      zero wiring into `/pricing/calculate` (its own docstring says so);
      needs `dfmVerdict`/`fitReport`/`charges[]` on the response, verdict
      banners + split-plan notice in FE, live-editable rule behavior
      verified with no redeploy.

### §D. Calibration & multi-process hardening (`BE + FE + AM`)

- [ ] D1. Actuals capture + quoted-vs-actual report (→ `P3-3`) — `OrderItem`
      actuals fields, internal-role capture endpoint, admin calibration
      report (mean/P90 error per process/material).
- [x] D2. Tune process parameters with real shop numbers (→ `P4-7`) —
      source sheet from invoices/utilization/measured recoat times, enter
      via the existing Admin → Pricing Engine page, back-test against 2–3
      known past jobs per process. **DMLS note (per founder spec)**: stays
      quote-on-request only until this calibration lands, never auto-priced.
- [ ] D3. Per-process DFM rules for SLA/DLP/SLS/MJF/PolyJet (→ `P4-2`,
      `CLAUDE.md` backlog #8/#23) — min-wall/trapped-volume/powder-escape/
      clearance checks, thresholds via the already-ready `DfmRule` table.

### §E. Hygiene, CI, deployment (`OPS`, parallel, low-risk)

- [x] E1.3 Rebase/align the `backend` branch on the `EngineSetting`-over-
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
- [x] **E — Fixed 2026-08-01 (PR #61).** Dead component subtree deleted
      (`PartCard.tsx`/`ThreeModelViewer.tsx`/`STLModel.tsx`/
      `printabilityTests.ts`/`components/parts/index.ts`/
      `PartConfigDrawer.tsx`), each confirmed zero real importers.
- [x] **E — Fixed 2026-08-01 (PR #61).** `any[]` on order data — moved
      `OrderItem` into `types/internal.ts` as a shared interface; caught
      and fixed a latent bug in the process (`i.jobItem?.process?.name`
      didn't exist on the real shape, corrected to `i.jobItem?.processName`).
- [x] **Fixed 2026-08-04.** Upload size limits inconsistent across
      services — `apps/slicer-service` had **no cap at all** (unbounded
      stream straight to a temp file); added the same 100MB streaming cap
      `apps/dfm`/`apps/backend` already enforce. Also corrected two
      frontend values still at the old 40MB
      (`InternalQuoteBuilder.tsx`'s `MAX_FILE_SIZE`, `adminStore.ts`'s
      `settings.maxFileSize`) — neither is actually wired to real
      enforcement today, same "editable but does nothing" shape as
      `Machine.nozzleSizeMm` before that was fixed; corrected for honesty,
      not because they gate anything yet.
- [x] **Fixed 2026-08-04.** `/dfm-check` now always renders the light
      theme regardless of the visitor's OS/browser dark-mode setting
      (previously followed `next-themes`' `system` default like every
      other page, so a dark-mode visitor saw the whole public tool
      rendered dark) — scoped to this one standalone route via a
      `.force-light` CSS class, not an app-wide change. Added the Fracktal
      Works logo to the page header, using the light-background variant
      directly rather than `BrandLogo` (whose light/dark logo swap keys
      off `<html>`'s `.dark` class, which this fix deliberately doesn't
      touch — using `BrandLogo` as-is would've shown the wrong logo
      variant for a dark-mode visitor against this now-always-light page).
- [x] **Fixed 2026-08-04.** Real, previously-undiscovered bug in the
      shared `ModelViewer.tsx` (used by both `/dfm-check` and the real
      customer flow's `InlinePartCard`): every uploaded part rendered
      floating above the grid with a visible gap, worse for flatter/wider
      parts — reported live via screenshots. Root cause: drei's `<Center>`
      had no vertical-alignment prop, so it centered the full bounding
      box regardless of shape; a tall part's height happened to roughly
      match the viewer's fixed scale so the gap was small by coincidence,
      a flat part's much smaller height left it floating well clear of
      the grid. Fixed by adding `top` (drei's prop naming here is
      counterintuitive — verified against `Center`'s own source math that
      `top` is what pins the bounding box's *bottom* face to y=0, not
      `bottom`), so every part's bottom now lands at a fixed y regardless
      of shape or which axis becomes "up" after auto-orient's rotation;
      moved the grid to match (from a guessed `-1.05` to `-0.01`). This
      was not previously tracked as anyone's task — genuinely new.

---

## Suggested schedule

All 🚨 CRIT items are done. All remaining work is assigned per the
per-person sections above.

| Week | Tasks |
|---|---|
| 1 | Aniket: journey walkthrough (unblocks everyone downstream) · Reeban: vendored-data reconciliation + quality profiles (independent, start immediately) · Naveen: test foundation (independent, start immediately) · Sandhanam: backend-branch check-in (quick) |
| 2 | Sandhanam: slice-cache backend half (needs Aniket's walkthrough done) · Naveen: slice-cache frontend half (needs Sandhanam's backend half) |
| 3 | Naveen: DFM-orient-to-slice (needs slice-cache merged) |
| — | Pavan (H1/H2) — both done 2026-08-04 |

## Dependency map

```
Aniket (walkthrough) ──► Sandhanam (slice-cache BE) ──► Naveen (slice-cache FE) ──► Naveen (DFM-orient-to-slice)
Reeban (vendored-data reconciliation, quality profiles) ──► independent, no blockers
Naveen (test foundation) ──► independent, no blockers
Sandhanam (actuals capture, done) ──► independent (schema was additive)
H1/H2 (Pavan) ──► both done 2026-08-04
```
