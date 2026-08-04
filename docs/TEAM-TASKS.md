# Fracktal OPS — Team Task Breakdown

**Status:** active tactical board · updated 2026-08-04.
**Rule for every task:** done = subtasks checked + tests green (`unittest` / `tsc`) + verified live on the running stack + PR reviewed by one teammate.
**Every open task below now names its actual owner directly** (not just in
the "Team assignments" summary section) — if you're reading a task with no
name on it, it's either already done or genuinely still Pavan's (flagged
🔴 HARD). If a task names someone else and you think it's actually yours,
ask Pavan before starting — don't just reassign it to yourself.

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

**Follow-up found + fixed 2026-08-04, same root shape as H1**: the H1 fix
itself hardcoded `infill_pattern=grid` (multiplier 2 in CuraEngine's own
`infill_line_distance` formula) to make the computation deterministic —
but every Julia/Volterra/etc. machine actually bakes `triangles`
(multiplier 3). `slicer.py` now reads each machine's own baked pattern
from its `.def.json` instead of assuming grid. Verified: triangles vs.
grid at identical density/nozzle is exactly a 1.5× distance ratio — a
real, substantial, now-fixed overestimate of both mass and machine time
on every Julia-family machine. (Reported as "prices drastically double
vs. the real Fracktory desktop app" — this is a real, quantified
contributor; not confirmed as the *complete* explanation without a
side-by-side against Pavan's actual Fracktory comparison data.)

**That side-by-side now exists, run 2026-08-04** — the real Fracktory 5.9.13
desktop app (installed locally, `C:\Program Files\Fracktory 5.9.13`, bundles
CuraEngine 5.9.2) was sliced directly via its own `CuraEngine.exe` CLI
against 3 real STL files (`laptop-stand`, `Stanford_Bunny`, `caliper`) across
7 configs each (infill 10/20/50%, quality Normal/High/Coarse, nozzle
0.25/0.4/0.6mm), using its own real printer (`julia_250`), its own real
default material (`fracktal_plapluss_175`, PLA+, 205°C/60°C, density 1.24),
and compared against our `apps/slicer-service` slicing the *identical* files
at matched settings (closest available printer: `julia_basic`; material:
our vendored `pla`, 190°C — we don't carry a `plapluss` profile, a real gap,
see §B0.5/B0.6). Full 21-row raw data (both engines' print time/mass/
filament-volume per config) is preserved in `docs/PROGRESS.md`'s
2026-08-04 entry.

**Result — mass matches, time does not**: filament mass agreed within
0.5–8% across all 21 configs (validates the density/volume math end to
end). Print time was **consistently and substantially overestimated by our
app — 1.3× to 3.06×** — and the overestimate gets *worse* the smaller the
part (caliper, the smallest of the 3: 2.3×–3.06×; laptop-stand, mid-sized:
1.3×–1.66×; bunny: 1.4×–2.1×, noisier). This inverse-with-size pattern is
the strongest lead yet on the "prices drastically double" complaint being
about **time, not mass** — small/detailed parts are penalized hardest,
which matches customer reports of small parts quoting absurdly high more
than large ones.

**Ruled out live** (both tested directly against the running container,
not guessed): `cool_min_layer_time` — our vendored def bakes 75s vs. the
real Fracktory chain's 6s, a striking-looking mismatch, but forcing it to 6s
on the caliper reproduced byte-identical output (3697s either way) —
per-layer time here never actually dropped below either threshold, so the
clamp isn't biting. `retraction_combing` — identical (`off`) in both real
and vendored defs, not the differentiator.

**Not yet root-caused** — this needs the same rigorous `-v` verbose-output
diff methodology H1 itself used (dump every resolved setting from both
engines for the same config, diff line-by-line, isolate exactly which
setting(s) diverge), not another guess-and-test cycle. Prime candidates
still unexamined: wall/skin speed ratios (`speed_wall_0` vs `speed_wall_x`),
z-seam/travel-optimization settings, and the two engine versions being
genuinely different builds (5.5.0 vendored vs. 5.9.2 real) with possibly
different stock defaults for settings neither side explicitly overrides.
**Whoever picks up §B0.5/B0.6 (Reeban) is best positioned for this** — it's
the same "compare our vendored defs against the real Fracktory-5 source"
work, just with a live, quantified target to chase now instead of a vague
complaint.

**Also fixed 2026-08-04, same session**: `Machine.nozzleSizeMm` (the
dashboard field) now actually reaches the real slice as an explicit
override — previously nozzle size only ever came from regex-parsing a
hardcoded string inside the machine's own `.def.json`, so editing it in
the dashboard did nothing. Wired through for the internal quote builder
(which has real machine selection); the customer flow still has no
machine-selection UI at all (see §C1/backlog #21, auto printer selection)
so there's no "selected machine" to pull a real nozzle size from there yet
— that's a separate, bigger ticket, not re-scoped here.

### H2. Reconcile the pricing/schema architecture against the founder's spec

✅ **Done 2026-08-04 — scoped pass, decided with Pavan.** The full target
(persisted `QuoteLine`, integer-paise money, `ParameterSet`/
`PostProcessingStep`/`CustomerPricingAgreement`/`EngineConfigAudit`/
`MachineMaterialCalibration`, six-level resolution with `resolvedFrom`
provenance, `POST /api/pricing/quote`) is explicitly **deferred as a
separate, larger P0 ticket** — not started, not part of this pass.

**What actually landed**: `Printer` renamed to `Machine` throughout
(schema, backend routes, frontend — was a full rename, not just an alias);
real `processId` FK on `Machine` (previously only a loose `ProcessFamily`
enum match, no actual relation — two `Process` rows could share a family
with no way to tell which one a given machine belonged to); new
`MachineMaterial` join table (structure only — no CRUD routes/UI yet, see
§C2); `dmls` added to the `ProcessFamily` enum (no cost model yet,
quote-on-request only per the founder's own spec).

**Migration safety note for whoever touches `schema.prisma` next**: this
project has no `prisma/migrations/` history — `prisma db push` diffs the
schema against the live DB directly. It does **not** detect a `@@map()`
rename as a rename — it reads it as "drop old table, create new empty
one." Renaming `Printer`→`Machine` this way would have silently deleted
all 5 live machine rows and orphaned `quote_line_items.printerId` across
every real order. Fixed by running the rename as raw SQL first (`ALTER
TABLE ... RENAME`), then updating `schema.prisma` to match reality so the
next `db push` only saw genuinely additive changes. If you're doing
another table/column rename, follow the same order — SQL first, schema
file second, never the other way around.

Verified live against the dev Supabase instance: `GET
/api/admin/machines/` returns all 5 rows with a real `processId` resolving
correctly to the `FDM` `Process` row. 42 backend tests green, frontend
`tsc -b` clean (0 errors).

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

**H1 and H2 are both done as of 2026-08-04** — nothing below is blocked on
them anymore. §C1/§C2 specifically are now fully startable, not just
"start once unblocked" — the schema foundation they needed is live.

**Backend — mid-level:**
- **[@ReebanAustrive](https://github.com/ReebanAustrive)** —
  1. **§B0.5/B0.6** — vendored material/printer data reconciliation
     against Fracktory-5. Read `.claude/skills/slicer-service/SKILL.md`
     first — it has the exact candidate files/names already researched.
     **Also read H1's 2026-08-04 side-by-side entry above first** — a real
     Fracktory-vs-our-app comparison run that day found print time
     consistently overestimated 1.3×–3× (worse on small parts), mass
     matching within ~1–8%; two candidate causes were tested and ruled
     out live. This needs an `-v` verbose-output diff between both
     engines for the same config to actually root-cause, same rigor as
     H1's own investigation — worth doing as part of this same
     reconciliation pass since it's the same "our defs vs. the real ones"
     work either way.
  2. **§B4** — real per-variant quality profiles, plus the
     `profiles/quality/` not-actually-read gap noted in §E (same area,
     do it in the same PR).
  3. **§C1** — machine-fit analyzer + split plan. Fully unblocked now
     (H2 landed) — build the new `Machine`/`Material` fields directly,
     no more "don't start the schema yet" caveat.
  4. **§F3.4** — seed real per-material DFM thresholds. Blocked on Pavan
     supplying real shop calibration numbers; build the admin-entry
     plumbing now against placeholder values, swap in real ones when he
     has them.
- **[@SandhanamK](https://github.com/SandhanamK)** —
  1. **§B1 (backend half)** — `SliceCache` Prisma table + cache-key
     logic. **Needs §A1 (Aniket) done first to be meaningful** — check
     with him before starting.
  2. **§D1 — done, see §D. table** (PR #73, merged). One known
     limitation flagged there for whenever this area gets touched again.
  3. **§C2** — wire `DfmRule` actions/charges into quoting, plus
     `MachineMaterial` CRUD routes/UI (table exists from H2, no admin
     screen yet — bundle it into the same PR). Fully unblocked now.
  4. **§D2** — tune process parameters + author the missing `PA6`/
     `PEEK`/`ULTEM`/`ULTEM-9085` material profiles. Both need real
     numbers from Pavan/finance first — build the admin-entry/profile-
     authoring plumbing now, swap in real values once supplied.
  5. **§D3** — per-process DFM rules, in the separate `DFM-Engine` repo
     (you already have context there from the footprint-tolerance fix).
  6. **§E3.1–E3.5** — Railway env hardening. Confirm dashboard access
     with Pavan first. **The Supabase `service_role` key rotation
     specifically needs Pavan looped in before you rotate it** — shared
     production secret, not a work-blocker.
  7. **§F4.2** — a "watch and raise it" trigger, not a today-task: keep
     an eye on real order volume, raise it once there's enough data to
     act on.
  8. **§E1.3** — quick check-in with the `backend` branch's author on
     whether `pricing_configurations` is still relevant now that H2
     landed. Should be a 10-minute conversation, not new engineering.

**Frontend — mid-level:**
- **[@aniketmukherjee-jpg](https://github.com/aniketmukherjee-jpg)** —
  1. **§A1.3/A1.4/A1.6/A1.7** — walk the full customer journey live
     (upload → configure → Calculate → cart → checkout → order), fix
     every break with console/network/backend-log evidence, screen-record
     the working result for the PR. Everyone else's downstream work
     depends on this landing.
  2. **§C1 (frontend half)** — build the customer-facing "optimize
     orientation" UX once you and Pavan agree on the UX pattern (see the
     flag below) — the backend plumbing (`rotationXDeg/Y/Z` params) is
     already live and tested, just needs a real caller.
  3. **§E5.3** — build the DFM-failure gate/banner/hand-off UI — the
     fields it needs already reach the frontend.

  **Two product decisions to get from Pavan before finishing #2 and #3
  above** (flag both in one conversation, don't guess): (a) should DFM's
  recommended orientation auto-apply, or does the customer see a toggle
  to accept/decline it? (b) for a DFM-failing part, auto-quote-with-
  charges vs. always-route-to-consult?
- **[@Naveenthesparrow](https://github.com/Naveenthesparrow)** —
  1. **§E4** — Vitest + RTL setup, ≥10 tests on the money path.
  2. **§B1 (frontend half)** — estimate-vs-measured price badge, once
     Sandhanam's backend half lands.
  3. **§B3** — persist DFM auto-orient through to the real slice. Needs
     §B1 merged first.

---

## 🟡 MID/LOW — assignable to team (review via PR)

### §A. Finish customer-flow stabilization (`FE + BE pair`, ~1–2 days)

**Owner: Aniket (@aniketmukherjee-jpg).** Everyone else's downstream work
(Sandhanam's §B1 backend half, then Naveen's §B1 frontend half and §B3)
is blocked on this landing — pick it up first, this week.

- [ ] A1.3/A1.4 **(Aniket)** Walk the full journey yourself, live, in a
      browser: drop an STL → part card appears → 3D preview renders → DFM
      panel shows a score → change material/infill/precision → click
      Calculate → price breakdown appears → add to cart → checkout →
      confirm you can see the resulting row in the `Order` table (ask
      Sandhanam/Reeban for DB read access if you don't have it). Log the
      exact step, console error, network response, and backend log line
      for every break you hit — "it doesn't work" isn't enough to act on,
      the evidence is what makes the fix reviewable.
- [ ] A1.6 **(Aniket)** Specifically verify: does changing material change
      the price? Does changing precision (layer height) change the price?
      **Read this first**: H1 above already found and fixed a real bug
      where layer-height/infill changes weren't reaching the slice — if
      you find this still broken after pulling latest `main`, it's likely
      a *regression* of an already-fixed bug (report it as such, tag
      Pavan), not a new one to investigate from scratch.
- [ ] A1.7 **(Aniket)** Screen-record the full working journey from A1.3/
      A1.4 above (any tool — Loom, OBS, Windows Game Bar) and attach the
      video to your PR. This is the acceptance evidence for the whole
      section, not a nice-to-have.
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

### §B. FDM quoting accuracy remainder (`BE + FE`, needs H1 resolved first for B1/B3 to be meaningful — H1 is now done, no longer a blocker)

*Full technical context: `.claude/skills/slicer-service/SKILL.md`.*

- [ ] B0.5/B0.6 **(Reeban, independent — start immediately, no blockers.)**
      Reconcile our vendored printer/material data against the real
      `Fracktory-5` source repo. Two concrete decisions to bring back for
      Pavan to confirm, don't just pick one silently: (1) `julia_basic` has
      no direct upstream match — `julia_250` looks right for the basic
      tier, `volterra_300_alf` for the heated-chamber/engineering-material
      tier; replace our placeholder outright or add the real rows
      alongside it? (2) material list mismatch both ways — we carry
      `fracktal_aquatek-bvoh` where they have `fracktal_bvoh`, plus an
      untracked `fracktal_cpe` on our side; they carry `abs+`/`cf-abs`/
      `cf-pc`/`cf-petg`/`peek`/`plapluss`/`ultem9085` that we don't have at
      all — which of those are we actually planning to support?
- [ ] B1. **(Sandhanam — backend half; Naveen — frontend half, after
      Sandhanam's lands. Both need Aniket's §A1 merged first — the cache
      only pays off once the customer flow it sits underneath is actually
      working.)** Slice-result cache: new `SliceCache` Prisma table, cache
      key = sha256(geometry hash + full slice config), skip re-invoking
      CuraEngine on an exact repeat. Naveen: once Sandhanam's table/lookup
      is live, add an "estimated" vs. "measured" badge in the customer UI
      so it's honest about which number a shown price came from.
- [ ] B3. **(Naveen — needs B1 merged first.)** `InlinePartCard.tsx`'s
      `handleCalculate` currently sends the as-uploaded, unrotated STL to
      the slicer regardless of what DFM's auto-orient recommended — wire
      the accepted `best_orientation` (rotationXDeg/Y/Z — plumbing already
      live server-side, see H1's note above and §C1) through to that real
      slice call so the customer actually gets priced in their improved
      orientation, not the as-uploaded one.
- [ ] B4. **(Reeban, same PR as B0.5/B0.6 is fine — → `P2-5`.)** Author real
      per-variant quality profiles: `julia_250`/`volterra_300_alf` need
      `base_fracktal_printer`'s 7 global quality tiers vendored in (not yet
      copied — currently borrowing another variant's speeds, see
      CLAUDE.md backlog #20). Naming is already decided, don't relitigate
      it: `Normal`/`High`/`Ultra`, unchanged across every quality dir
      checked. *(The G-code `;TYPE:SKIRT` misattribution bug once
      mentioned here is already fixed — see PR #62 below, nothing to do.)*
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

- [ ] C1. **(Reeban — backend/service half; Aniket — frontend half, after
      a product call from Pavan, see below.)** Machine-fit analyzer + split
      plan. Reeban: add the additive schema fields (`slicerId`/
      `bedMarginMm`/`qualityDirName`/`heatedChamber`/`maxNozzleTempC` on
      `Machine`, `slicerMaterialKey` on `Material` — H2 already landed the
      `Machine` rename and `processId` FK these build on top of, no more
      "wait for schema" caveat), then a 6-permutation bbox-fit service
      (reuse the algorithm `apps/dfm`'s `build_volume.py` already has —
      it's a separate repo now, so reimplement rather than import; see
      `.claude/skills/slicer-pricing-architecture/SKILL.md`) and the
      split-plan ceil-division into segments/seams for parts too big for
      any single machine.
      Aniket: DFM's accepted auto-orient recommendation already has real
      plumbing all the way to the slice (`apps/slicer-service` `/analyze`'s
      `rotationXDeg/Y/Z` params, fixed 2026-08-04 — see
      `docs/RISKS-AND-GOTCHAS.md` G-2) but nothing in the frontend calls it
      with real values yet — build the actual customer-facing "optimize
      orientation" UX and thread DFM's `best_orientation` through
      `InlinePartCard.tsx`'s `slicerAnalyze()` call. **Get this one product
      decision from Pavan before you build it, don't guess**: does the
      recommended orientation auto-apply, or does the customer see a
      toggle to accept/decline it first?
- [ ] C2. **(Sandhanam.)** Wire `DfmRule` actions + charges into quoting.
      `dfm_policy.py`'s pass/warn/surcharge/consult/block resolution is
      scaffolding today — its own docstring says wiring into
      `/pricing/calculate` is unscheduled, and `pricing.py` has zero DFM
      references. Add `dfmVerdict`/`fitReport`/`charges[]` to the
      `/pricing/calculate` response, verdict banners + split-plan notice in
      the FE, and confirm a rule edited live in Admin changes quoting
      behavior with no redeploy (that's the actual acceptance test — not
      just "the field exists"). **Bundle into the same PR**: `H2` added the
      `MachineMaterial` table (per-machine-per-material cost override) but
      no CRUD routes or admin screen exist for it yet — build both, same
      shape as the existing Material/Machine admin CRUD.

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
- [ ] D2. **(Sandhanam — blocked on Pavan/finance supplying real numbers;
      build the plumbing now against placeholders, swap in real values
      once supplied, don't wait idle → `P4-7`.)** Tune process parameters
      with real shop numbers: get a source sheet from Pavan/finance
      (invoices, machine utilization, measured recoat times), enter it via
      the existing Admin → Pricing Engine page, back-test against 2–3
      known past jobs per process to confirm the output price matches
      reality. **DMLS note (per founder spec)**: stays quote-on-request
      only until this calibration lands — do not wire it to auto-price.
      **Bundle in the same PR, same blocker shape**: 5 of 10 live materials
      (`ULTEM-9085`/`ULTEM`/`PolyPropylene`/`PA6`/`PEEK`) had no matching
      physics profile and were silently slicing as PLA — `PolyPropylene`/
      `TPU` already fixed 2026-08-04 (real files existed under different
      keys, just needed the alias). `PA6`/`PEEK`/`ULTEM`/`ULTEM-9085` still
      have zero real Fracktal-branded `.xml.fdm_material` data — get real
      datasheets (density, print/bed temp) from Pavan/finance, then author
      those 4 profiles the same way the existing ones are structured
      (`apps/slicer-service/profiles/materials/`).
- [ ] D3. **(Sandhanam — you already have context here from the
      footprint-tolerance fix in the separate `DFM-Engine` repo → `P4-2`,
      `CLAUDE.md` backlog #8/#23.)** Per-process DFM rules for SLA/DLP/
      SLS/MJF/PolyJet: min-wall, trapped-volume, powder-escape, and
      clearance checks each need their own thresholds (today everything
      uses FDM's numbers regardless of process) — wire them through the
      already-existing `DfmRule` table, no new schema needed.

### §E. Hygiene, CI, deployment (`OPS`, parallel, low-risk)

- [ ] E1.3 **(Sandhanam — quick, ~10-minute conversation, not new
      engineering.)** Check with the `backend` branch's author whether its
      `pricing_configurations` table is still relevant now that H2 has
      landed the `Machine`/`MachineMaterial`/`processId` schema — it may
      be entirely superseded, in which case the task is just closing it
      out, not reconciling it.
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
- [ ] E3.1–E3.5 **(Sandhanam — confirm Railway dashboard access with Pavan
      first.)** Railway env hardening: fresh `JWT_SECRET_KEY`, scoped CORS
      origins, `SLICER_SERVICE_URL`/`DFM_SERVICE_URL` set correctly; a
      first real staging deploy, run `seed_config.py` against it, run
      `scripts/smoke.py` against staging and confirm it's green; confirm
      the slicer image's `materials.py`/nozzle-size fixes actually survived
      into the deployed image (don't assume — check a live response).
      **Rotate the Supabase `service_role` key** — it transited a chat
      earlier, do this regardless of anything else in this list, but
      **loop Pavan in before you actually rotate it**, it's a shared
      production secret and rotating it blind could break another
      service's access.
- [ ] E4. **(Naveen — independent, no blockers, start immediately.)**
      Frontend test foundation (→ `P1-8`): set up Vitest + React Testing
      Library, write ≥10 tests covering the actual money path (the pricing
      response adapter in `lib/api.ts`, the `addToCart` skip-unpriced-item
      regression test, `InlinePartCard`'s real-endpoint calls), wire the
      suite into CI so it runs on every PR.
- [ ] E5.3 **(Aniket — blocked on one product decision from Pavan, flag it
      explicitly, don't guess and build the wrong one.)** Build the actual
      DFM-failure gate/banner/hand-off UI — `dfmError`/`analysisError`
      already reach the frontend, this is purely the UI layer. **Decision
      needed first (E5.1/E5.2)**: `docs/PRICING-ENGINE-V2-PROPOSAL.md`
      §B10.1 has the open question, still unresolved by any of the
      founder's newer docs — for a DFM-failing or oversize part, does the
      system auto-quote with extra charges, or always route to a human
      consult? Get Pavan's call on this specific question before starting.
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

- [ ] F3.4 **(Reeban — blocked on Pavan supplying real shop calibration
      numbers; build the admin-entry plumbing now against placeholder
      values so it's ready to receive them, don't fabricate the numbers
      yourself.)** Seed real per-material DFM thresholds (min wall
      thickness, overhang angle, etc. per material rather than one global
      2mm/45° default).
- [ ] F4.2 **(Sandhanam — not a today-task, a "watch and raise it"
      trigger.)** Promote specific DFM engine checks into the live
      `DfmRule` pricing pipeline. Deliberately deferred until there's
      enough real order volume to trust the comparison — keep an eye on
      order counts and bring it back up once it looks worth doing, don't
      start building it speculatively now.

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
