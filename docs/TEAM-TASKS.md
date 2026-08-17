# Fracktal OPS — Team Task Breakdown

**Status:** active tactical board · updated 2026-08-07 (afternoon — P1-7 merged, re-checked who's actually responded).

**✅ Merged, 2026-08-07**: **#102, #103, #104 (critical auth fix), #105,
#107 (P1-8 tests), #113** (midday), and **#109 (P1-7 storage, afternoon)**
— all on `main`. #113 rescued the one safe piece of Reeban's #106/#108
(new quality/nozzle modules + `resources/` actually copied into the
built Docker image, additive, verified live). #106/#108 closed by Reeban;
a third attempt on the same branch (#112) also got REQUEST CHANGES — see
Reeban's section for the real, still-open blocker (a printer-catalog
decision needed from Pavan, not another bug pass).

**#109's fix, checked and merged same-day** — genuinely responsive:
three follow-up commits closed the silent-fallback issue exactly as
asked (`store_file()` now fails loudly instead of quietly degrading to
ephemeral disk), added a test that pins the fixed behavior, and untracked
the stray `test-results/` artifact. Re-verified live in a fresh worktree
before merging: 5/5 new tests pass, 80/80 across the full backend suite.

**#101/#111 (Aniket) and #110 (Sandhanam) have had zero new commits
since their reviews** — checked commit timestamps against review
timestamps directly, not just PR "last updated": #110's newest commit
predates its review by 46 minutes, #111's newest commit is the same one
already reviewed. Nothing to re-check yet; still waiting on the IDOR
ID-type fix (#111) and the migration file/DFM-threshold/CRIT-8-9/stray-files
fixes (#110).

---

**⚠️ Status change, 2026-08-07 (morning)**: all 7 PRs open overnight/this
morning were reviewed against their tasks, code quality, and
dependencies — **every single one got REQUEST CHANGES except PR #107**
(approved, verified live: 9/9 new integration tests pass, `tsc -b`
clean, 19/19 existing frontend tests still pass). Full detail is in each
person's section below; summary:

- **PR #110 (Sandhanam, P1-1+P1-3)** — the core work (server-persisted
  `quoteLineId` validation, once-only consumption, expiry, DFM
  threshold gate) is real and well-shaped, but: **no migration file**
  for a 9-field `schema.prisma` change (repeats the exact H2 near-miss
  this repo already got burned by once), the new DFM gate defaults to
  threshold **50** when the established value everywhere else in the
  app is **30** (would reject orders the UI shows as passing), CRIT-8
  and CRIT-9 (logged yesterday, same file) are still open despite this
  PR touching the exact functions they're in, and three stray debug
  files (`query.py`, `test_prisma.py`, `pricing.py.patch`) got
  committed by accident.
- **PR #106 / #108 (Reeban, slicer integration)** — real, wanted
  integration work (wiring `profiles.py`/`material_quality.py` into
  `main.py`), but both branches accidentally duplicated the entire
  vendored CuraEngine AppImage extraction under a new `bin-test/`
  folder (~35,000 files, hundreds of MB — this is why GitHub's diff API
  couldn't even render either PR), both delete the live
  `profiles/definitions/*` tree the production pipeline reads from
  today (the exact mistake PR #87 made, that #97 already had to
  rescue), and both have a guaranteed crash in the new `/analyze`
  handler (references an undefined `material` variable). The two
  branches look like near-duplicates of the same work — recommend
  picking one, rebuilding clean off current `main`, closing the other.
- **PR #109 (Naveen, P1-7 storage)** — clean abstraction, genuinely
  good test coverage, but the refactor silently swallows a Supabase
  upload failure and falls through to local (ephemeral) disk instead of
  erroring — which quietly reintroduces the exact "files vanish on
  Railway redeploy" bug this ticket exists to close, just harder to
  detect now (no Sentry yet to catch the warning log it leaves behind).
- **PR #107 (Naveen, P1-8 tests)** — ✅ **approved**, nothing to fix.
- **PR #101 → #111 (Aniket, P1-6)** — real fix attempt on top of
  yesterday's review (#111), 2 of 3 issues genuinely closed
  (`statusActorId`/`statusUpdatedAt` now wired correctly), but the new
  ownership check compares the wrong ID space (`QuoteLineItem.customerId`,
  a `Customer.id`, against the JWT's `sub`, a `User.id` — these are
  different tables/PKs and will never match, so it closes the IDOR but
  also 403s every legitimate customer), and the test still can't
  actually run (`pytest` was added under `[tool.poetry.dev-dependencies]`,
  which `uv` doesn't read at all — verified live,
  `ModuleNotFoundError: No module named 'pytest'`).

Merging is blocked by the harness's own permission classifier for this
session — **every approve/request-changes decision above is posted as a
real GitHub review, but none of the mergeable ones (#107, plus #102-105
from yesterday, still unmerged) have actually been merged yet.** Needs
Pavan to merge directly or grant merge permission.

---

**⚠️ Status change, 2026-08-06 (afternoon)**: local `main` was found 102
commits stale (never fast-forwarded since 2026-07-28) — fixed, no
content was lost (0 unique local commits). PR #98 (slice-cache fix) is
**now merged**. PR #100 (orientation viewer fix) is **merged**. **PR #87
is now closed** — Reeban closed it himself today after #97 landed the
safe parts; nothing left open on that PR. A follow-on crash from PR #98's
own fix (malformed slicer response reaching the frontend unguarded) was
found live via a browser stack trace, fixed, and opened as **PR #102**
(open, ready for review). The `roofing_layer_count` CuraEngine crash PR
#97 had found but left unresolved — the actual blocker on Reeban's
integration work — was root-caused, fixed, and verified live against the
real binary: **PR #103** (open, ready for review). **PR #101** (Aniket,
P1-6 frontend+backend) is open but got a **REQUEST CHANGES** review: an
IDOR on the new `PATCH /status` endpoint (any customer role can
accept/reject anyone's quote, no ownership check), a guaranteed `tsc -b`
break (unimported `Mail` icon), and a new backend test that can't even
import (`pytest` isn't a declared dependency, `_generate_mock_jwt`
doesn't exist anywhere) — not safe to merge as-is despite this PR's own
edit marking P1-6 "done." See Aniket's section for detail.

**🚨 Also found today**: unauthenticated admin self-registration
(CRIT-7, **fixed**, PR #104) and four more unauthenticated/unscoped
order endpoints (CRIT-8 through CRIT-11, **not yet fixed** — see the top
of the CRITICAL section below for detail and why they weren't patched
same-day). Separately, a docs-vs-code architecture audit found
`docs/contracts/dfm.md` §4 and `RISKS-AND-GOTCHAS.md` G-2 both still
describe "DFM's recommended orientation never reaches the slicer" as an
open defect — it's now substantially closed (PRs #89/#90/#100,
2026-08-03 through today); those docs need a status update, not more
engineering. `docs/WORK-PLAN.md`'s "Track A owns schema.prisma
exclusively" rule is also confirmed stale — 5+ different authors have
committed to it — confirming this doc (not the track structure) is what
actually drives work.

**⚠️ Status change, 2026-08-06 (morning, superseded above where noted)**:
the B1→B3 slice-cache/DFM-orient chain that was blocking Sandhanam→Naveen
shipped end to end (PR #85, #88, #89, #90). **Phase 1 (the launch gate)
has real owners for the first time** — Sandhanam: P1-1+P1-3; Aniket:
P1-6; Naveen: P1-8 remainder→P1-7; P1-2/P1-4 deliberately queued next,
not staffed yet — see Phase 1 in the UNASSIGNED section below for the
full reasoning. PR #86 (Aniket's stale `updated-frontend` branch) and its
two later duplicates (#92, #94) are all closed — everything worth keeping
is already merged via #89/#95. Also found and logged: the public vs.
internal DFM score difference (64 vs. 67, same model) is expected
behavior, not a bug — see "Resolved review items" below.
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

Found 2026-08-06 (afternoon) by an end-to-end flow/loophole review — not
previously tracked anywhere in this doc or CLAUDE.md:

- [x] **CRIT-7 (BE).** ✅ Fixed 2026-08-06, PR #104. `POST
      /api/auth/admin/register` and `POST /api/auth/internal/register`
      had **zero auth** — no invite code, no check the caller already had
      a privileged role. Anyone who POSTed a name/email/phone/password
      got a valid `role:"admin"` JWT back immediately, linked straight
      off the public `/admin/login` and `/internal/login` pages. Verified
      live (then cleaned up) against the real shared Supabase dev DB — an
      unauthenticated request created a working admin account. Fixed:
      both routes now require an existing admin's JWT
      (`require_role(["admin"])`), same pattern as CRIT-1/2. Register
      links removed from both login pages.
      **⚠️ Not yet re-verified against a live 403** — the local dev
      server used to confirm the exploit didn't pick up the fix live
      (needs a restart), so re-check this actually blocks the request
      once deployed, don't merge on faith alone given the severity.

**🚨 Found 2026-08-06, NOT yet fixed — needs a priority call, flagged
rather than patched unilaterally since some of these touch the same
guest-checkout trust boundary CRIT-2/CRIT-4 deliberately preserved
(breaking that would be its own regression):**

- [ ] **CRIT-8 (BE).** `POST /api/customers/checkout`
      (`customer.py:307-353`) — when `body.orderId` is supplied, the
      route fetches the existing order and reassigns its `customerId` to
      whoever's email is in the request body, with **no check that the
      caller owns that order**. Anyone who learns/guesses another
      customer's `orderId` can hijack it — reassign it to themselves,
      flip its status, control delivery/payment fields — while the
      original customer's line items ride along.
- [ ] **CRIT-9 (BE).** `POST /api/customers/confirm-order`
      (`customer.py:137-190`) — no auth dependency at all, yet accepts a
      client-supplied `body.userId` and links the new order to that
      user's account if it exists. Anyone who obtains a victim's `userId`
      (leaks easily — `GET /me`, referral links, support tickets) can
      inject arbitrary confirmed orders into that victim's order history.
- [ ] **CRIT-10 (BE).** `DELETE
      /api/customers/orders/{order_id}/items/{item_id}`
      (`customer.py:644-703`) — no auth, no ownership check. Anyone who
      knows an orderId+itemId (both guessable off the next item) can
      delete line items from any order.
- [ ] **CRIT-11 (BE).** `GET /api/customers/orders/{order_id}`
      (`customer.py:615-637`) — no auth, no ownership check, returns full
      customer PII (name/email/phone) plus order contents to anyone with
      a valid order UUID. Inconsistent with its own neighbor,
      `list_orders` (`/orders/all`), which does correctly scope by
      role/ownership per CRIT-2's 2026-08-01 fix — this one was missed.

Fixing CRIT-9/10/11 cleanly likely means adding real ownership checks
(compare against `get_current_user_optional` + the `ids=` guest-session
param CRIT-2 already established), not just slapping `require_role` on
— a guest-checkout-safe version of each needs a moment's thought, not a
copy-paste of CRIT-7's fix. Recommend Sandhanam or whoever's free
triages these against P1-1/P1-3 (they're the same trust-boundary family,
`confirm-order` in particular is literally the same endpoint P1-3 is
already scoped to touch).

**Update, 2026-08-07**: confirmed CRIT-8 and CRIT-9 are still open —
PR #110 (Sandhanam's P1-1+P1-3) touches `confirm_order`/`place_order`
directly (adding quote validation right alongside them) but doesn't
close either gap. See Sandhanam's section above for the specific line
references. CRIT-10/CRIT-11 untouched by anything open right now.

---

## 🔴 HARD — reserved for Pavan

### H1. CuraEngine `speed_print` / `infill_sparse_density` insensitivity (was B0.7)

✅ **Root cause found and fixed 2026-08-03**, verified against the real
CuraEngine binary (not just the API wrapper) and end-to-end through the
live `/analyze` HTTP endpoint.

**Concrete next steps, in priority order:**
- [ ] **Measure `SliceCache` hit rate** · **Sandhanam.** No instrumentation
  exists today to know if this cache is actually earning its keep in
  practice — add a simple hit/miss counter (log line or metric) before
  deciding whether it needs tuning (e.g., a looser cache key that
  survives cosmetic config differences that don't actually change the
  slice output).
- [x] **Quick win landed 2026-08-10**: `adminStore.ts`'s `fetchConfigurations()`
  (materials/machines/processes/machine-materials/infill/precision — 6 GET
  requests) was firing twice in immediate succession on every customer
  home page load — once from `App.tsx`'s root mount, again from
  `CustomerHomePage.tsx`'s own mount. Added a module-level in-flight/
  settled-promise cache so every caller within one SPA session shares a
  single real fetch, and removed the now-redundant call in
  `CustomerHomePage.tsx`. Cuts 6 redundant requests off every home page
  load immediately, no framework change. Verified: `tsc -b` clean, 21/21
  frontend tests pass.
- [x] **P0-7 · Adopt React Query on the frontend — done 2026-08-11**
  (`61af6b05`, pushed directly to `main` by **Naveen**). Real
  `useQuery`-backed `useReferenceData.ts` hook now covers the reference-data
  set (materials, machines, processes, precision/infill options), with its
  own test coverage (`useReferenceData.test.tsx`). The dedup stopgap above
  is superseded by this for that data set — worth checking whether any
  other fetch-once-per-session Zustand reads should migrate next, but the
  ticket itself is closed.
- [ ] **CDN / `Cache-Control` for the built frontend static assets** ·
  **Sandhanam**, as part of the deployment-architecture review above.
  No CDN or cache-header strategy exists today for the Vite production
  build — a static SPA build served with long-lived immutable
  `Cache-Control` (content-hashed filenames already support this)
  materially cuts both load time for repeat visitors and origin server
  load, at effectively zero engineering cost relative to the win.
- [ ] **Consider Redis only if/when the backend scales to multiple
  replicas** · **Sandhanam**, tie this decision to the deployment-
  architecture review, not a standalone task. The two in-process caches
  above are correct and sufficient for a single instance; don't add
  infrastructure complexity ahead of an actual scaling need.
- [ ] **Support-mesh/slice pre-warming, exploratory** · **Reeban.** Not
  scoped yet — worth investigating whether the common
  "upload once, toggle through material/infill options" customer pattern
  (the same one `analysis_cache.py` already optimizes for on the DFM
  side) has an equivalent cheap win on the slicer side beyond what
  `SliceCache`'s exact-match key already covers.
- [ ] **Async job queue for slicing** · **unassigned, watch-and-raise.**
  Found 2026-08-10: every slice this session ran synchronously inside the
  HTTP request — a modest test file took 20-30+ seconds end to end,
  blocking the FastAPI worker handling it for the full duration. Not
  urgent at current traffic, but the concrete trigger to watch for:
  concurrent uploads becoming common, or slices regularly exceeding
  ~10-15s. Cheapest first step needs no new infrastructure — FastAPI
  `BackgroundTasks` + a poll endpoint; a real queue (Redis + RQ/Celery)
  is the right long-term shape once volume justifies the operational
  cost.
- [ ] **Confirm whether Railway is actually sleeping the backend on
  idle** · **Sandhanam**, fold into the existing Railway env-hardening
  item above. Raised by Pavan 2026-08-10 — not independently verified
  this session (needs the actual dashboard/plan checked, not guessed).
  If real: either disable it / move to an always-on tier if traffic
  justifies it, or add a cheap external uptime ping (hit `/health` every
  few minutes) as a low-effort mitigation that doesn't require a plan
  change.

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
Sandhanam's C2 item below); `dmls` added to the `ProcessFamily` enum (no
cost model yet, quote-on-request only per the founder's own spec).

**Migration safety note for whoever touches `schema.prisma` next**: this
project has no `prisma/migrations/` history — `prisma db push` diffs the
schema against the live DB directly. It does **not** detect a `@@map()`
rename as a rename — it reads it as "drop old table, create new empty
one." Renaming `Printer`→`Machine` this way would have silently deleted
every live machine row and orphaned `quote_line_items.printerId` across
every real order. The safe order is SQL rename first (`ALTER TABLE ...
RENAME`), then `schema.prisma` updated to match reality so the next
`db push` only sees genuinely additive changes — SQL first, schema file
second, never the other way around.

⚠️ **Correction, 2026-08-04 (later the same day)**: this section previously
said the above was already verified live against the dev Supabase
instance, returning "all 5 rows." **That was wrong — the SQL rename had
never actually been run.** Live debugging (chasing why `/dashboard/
machines` showed nothing and `pricing/calculate` 400'd on every request)
found the real database still had a `printers` table with 2 rows (not 5),
`materials.printerCostPerHour` under its old name, `quote_line_items.
printerId` unrenamed, no `machine_materials` table, and **zero rows in
`processes`** (the H2 plan's own "live-data check" claiming one FDM
`Process` row already existed was also never actually true). The code
(`schema.prisma`, generated Prisma client) had been changed to expect all
of this and nothing in the database had caught up — every admin
machines/materials read had been silently 500ing since H2 "landed."
**Actually fixed for real this time**: ran the exact SQL rename above
(preserving both real machine rows — Julia Basic ₹100/hr, Julia Extended
₹150/hr), created the missing FDM `Process` row, backfilled `processId`
on both machines, then `prisma db push` for the remaining additive pieces
(`machine_materials`, the FK, the `dmls` enum value). Verified live this
time, not just claimed: `GET /api/admin/machines/`, `GET /api/admin/
materials/`, and `POST /api/pricing/calculate` all confirmed returning 200
with real data straight after. **Lesson for anyone reading an older
"verified live" claim in this repo's docs**: re-check against the actual
running system before trusting it — a claim can go stale, or turn out to
have never been true, and this file just proved both.

---

## 🟠 UNASSIGNED — audited 2026-08-05, needs a staffing/sequencing call

Every task below is real, tracked in `ROADMAP.md`, and **currently owned
by nobody**. Built by walking every `ROADMAP.md` ticket (P0–P4) and every
still-open `CLAUDE.md` backlog item and checking off what's actually
assigned somewhere in this file — everything left is listed here, grouped
by phase, in priority order within each phase. This is not a to-do list
to just start working through top-to-bottom — see the note at the end.

### Phase 0 — foundation (mostly cheap, compounding, currently skipped)

- [x] **P0-1 · Migration discipline — done 2026-08-05.** Deleted the
  confirmed-dead `schema.postgres.prisma` (badly stale — still had
  pre-H2 `Printer`/`printerCostPerHour`) and stray `dev.db` (unreferenced
  SQLite file from weeks ago). Baselined the current live schema as
  migration `0_init` (`prisma migrate diff --from-empty ... --script`,
  then `prisma migrate resolve --applied 0_init` — a metadata-only marker
  against the real DB, not a schema change, since every table already
  existed). Verified: `prisma migrate status` reports "Database schema is
  up to date." Updated `CLAUDE.md` and `PR-REVIEW-RUBRIC.md` with the new
  discipline (`migrate dev` going forward, never bare `db push`; renames
  still need the SQL-first-then-resolve-applied procedure H2 already
  established, since `migrate dev` has the exact same rename-blindness
  `db push` did). This is the direct fix for today's H2 near-miss.
- **P0-3 · Money as integers** · `BE` · 2d. Every price field is still
  `Float`. Cheap now, expensive once `orders` has real volume.
- **P0-4 · Error tracking & structured logs** · `OPS` · 2d. Zero Sentry
  anywhere across all 4 services — confirmed by grep, the only "sentry"
  hits are inside the vendored Cura AppImage, unrelated.
- [x] **P0-6 (remaining half) · Delete dead code — done 2026-08-05**,
  except one step needs your go-ahead. `MainLayout`/`PartConfigDrawer`
  had already been deleted in an earlier pass; `Sidebar`
  (`components/ui/sidebar.tsx`, unused shadcn boilerplate), `JobItemDrawer`,
  `ConfigSelector`, `StickyCartSummary` all confirmed zero real importers
  and deleted. `Job`/`JobItem`/`CartItem` Prisma models removed from
  `schema.prisma` along with every back-relation across `Material`/
  `InfillOption`/`PrecisionOption`/`User`/`Customer`/`UploadedFile`, and
  `OrderItem`'s `jobItemId`/`jobItem` fields (confirmed always-null in
  practice — zero backend code ever wrote a real value, zero of the real
  `order_items` rows have one set). `customer.py`'s now-broken `include`/
  write-path fixed to match. Verified: `prisma validate` clean, `main.py`
  imports with all 67 routes intact, 44/44 backend tests pass, `tsc -b`
  clean. **Still needs `prisma db push --accept-data-loss` run against the
  real dev DB to actually drop the `jobs`/`job_items`/`cart_items` tables
  and the `order_items.jobItemId` column** — confirmed live first (all
  three tables are 0 rows, zero `order_items` reference a `jobItemId`),
  but the write itself was blocked by the harness's own safety classifier,
  same as H2's migration — needs you to run it or explicitly say go.
  `CheckoutPage.tsx`/`customerJobStore.ts`/`types/customer.ts`'s own
  `JobItem`/`CartItem` — a same-named but *entirely separate*, client-side-
  only concept with no backend route behind it at all — deliberately left
  untouched; that's a different, bigger question about whether that whole
  legacy customer flow is still needed, not a P0-6 cleanup item.
- **P0-7 · Adopt React Query** · `FE` · 3d. Installed, mounted, still
  unused — confirmed today, zero `useQuery`/`useMutation` call sites.
- **P0-2 · CI correctness gates** 🔒 — **this one got worse today, not
  better.** The deploy workflows (test+type-check jobs) were removed per
  explicit request; there is currently no automated test gate on this
  repo at all, and this plan's GitHub tier can't enforce branch
  protection either (E2.4). Worth a deliberate decision, not neglect —
  see the note at the end.

### Phase 1 — the actual launch gate 🔒 (the big one)

**Nobody owns any of this.** Per `ROADMAP.md`'s own words, P1-1 is
"highest priority" and blocks everything else in the phase — and it has
no assignee, no started work, nothing.

- **P1-1 · Server-authoritative quotes** 🔒⛔ · `BE` · 5d. Prices are
  still computed and trusted from the browser — nothing persists a quote
  server-side, so a crafted request can set its own total. This is the
  single most important open item in the entire codebase right now.
- **P1-4 · Payments & invoicing** 🔒 · `BE+FE` · 6d. Zero payment gateway
  integration anywhere (grepped, confirmed). Nobody can actually pay
  today. **Time-sensitive beyond the engineering**: Razorpay merchant KYC
  is paperwork-bound, not effort-bound — `ROADMAP.md`'s own risk table
  flags starting the application in week 1 regardless of when the code
  gets built.
- **P1-2 · Real sessions & authorization** 🔒 · `BE+FE` · 5d. Today's
  mechanism is the `ids=` query-param stopgap from CRIT-2 — works, but
  doesn't survive a cleared localStorage or work across devices.
- **P1-7 · File storage hardening** 🔒 · `BE+OPS` · 2d. Still local-disk
  fallback, ephemeral on Railway — an upload can vanish on redeploy.
- **P1-5 · Notifications** 🔒 · `BE` · 4d. No transactional email at all
  — no order confirmation, no lead alert, nothing.
- **P1-3 · Server-side DFM gate** 🔒 · `BE+AM` · 3d. Flagged (not
  assigned) in Aniket's section above: `confirm-order` has zero DFM
  enforcement server-side, the gate we just tuned to 30 is 100%
  client-side and bypassable by a direct API call.
- **P1-6 · Quote lifecycle end-to-end** · `BE+FE` · 4d. Not 🔒 but real —
  `QuoteLine.status` draft→sent→accepted/rejected has no wiring.
- **P1-8 (remaining half) · Test coverage** · `FE+BE` · ~2d left. Naveen's
  E4 covered the Vitest/RTL foundation; DB-backed route tests and a
  Playwright E2E smoke run are still open.

### Phase 2 — real gaps inside the phase the team IS working

- **P2-1/2/3 · Estimator service (Tier 1 geometry engine)** 🔒 · `BE+AM`
  · 16d combined. `apps/estimator` doesn't exist at all — confirmed,
  `ls apps/` shows only backend/dfm/frontend/slicer-service. The whole
  "slicer demoted to pluggable Tier 2" architecture in
  `ESTIMATION-ENGINE.md` is still just a spec. This is the single
  largest unstarted chunk of engineering in the codebase.
- **P2-11 (dispatch half) · Auto machine selection** · `BE+FE` · CLAUDE.md
  backlog #21. Reeban's C1 covers the bbox-fit *analyzer* (does a part
  fit a given machine); the actual "pick the cheapest available machine
  that fits" dispatch logic on top of it isn't explicitly scoped anywhere.
- **P2-5 (leftover) · Upload-preview slice's hardcoded 20%/0.2mm — turns
  out not independently fixable, investigated 2026-08-05.** This call
  fires from `upload.py::process_single_file` at raw upload time, before
  the customer has selected material/infill/precision/machine at all —
  there's no real per-part config to substitute in yet, and no machine
  selection UI exists in the customer flow either (backlog #21). The
  actual fix is replacing this eager real-CuraEngine-slice with a fast
  geometry-only estimate once one exists — i.e. this is blocked on P2-1/
  2/3 (the Tier 1 estimator, `apps/estimator`, unstarted), not a
  standalone task. Left in the unassigned list under P2-1/2/3 rather than
  as its own item now.
- [x] **CLAUDE.md #22 — fixed 2026-08-05.** `InlinePartCard.tsx`'s "Full
  DFM Report" call never sent `materialKey` — was always stuck on the
  generic 2mm/45° default regardless of the customer's selected material.
  Now passes it, resolving real per-material thresholds
  (`apps/dfm/material_thresholds.py`). **Deliberate trade-off, documented
  in the fix's own comment**: the quick DFM score shown elsewhere on the
  same card is computed once at upload time (before any material is
  selected) and has no re-analysis-on-material-change plumbing — that's
  a separate, bigger gap, not fixed here — so this on-demand detailed
  report can now show a genuinely more accurate number than the quick
  score above it, not necessarily the same one. `tsc -b` clean.
- **P2-12 (remaining scope) · Admin pricing console.** What exists today
  (Admin → Pricing Engine, the tabs you were just looking at) is a real
  start, but the spec'd target — tabs generated dynamically from
  `ProcessParameter` rows (so a 6th technology is a data migration, not a
  frontend project), impact preview before saving, one-click audit
  revert — isn't built. This is also the thing that prompted the "why
  isn't Processes structurally under Pricing Engine" question — worth
  reading together with that conversation.

### Phase 3/4 — expected to be unowned, listed for completeness only

Nothing here is urgent given P1/P2 aren't done — P3-0 (SLA/DLP/SLS/MJF/
DMLS volume-based pricing, 13d), P3-8 (STEP/IGES ingestion — the actual
fix for `RISKS-AND-GOTCHAS.md`'s "an inch STL quotes 16,387× wrong"),
P3-1/2/4/5/9, P3-7. Sequencing already assumes these wait.

### The actual question this raises

All 4 current team members are already loaded with Phase 2 polish work.
Phase 1 — the launch gate — has zero engineering hours assigned to it
anywhere. That's a real, deliberate-looking gap now, not an oversight:
someone needs to either (a) pull a person off current Phase 2 work onto
P1-1 specifically, since it's called out as blocking everything else in
that phase, (b) bring in more capacity, or (c) explicitly confirm the
sequencing stays "finish Phase 2 accuracy work first" — which is a valid
call, but should be a call, not a default. Flagging rather than
unilaterally reassigning anyone's already-committed work.

---

## 👤 Reeban (@ReebanAustrive)

**Everything in this section is yours.** Order below is priority, not
strict sequence — B0.5/B0.6 and B4 are independent and can start today;
C1 and F3.4 can run alongside them.

- [ ] **P1-4 · Payments & invoicing** 🔒 · **unstaffed — needs an owner.**
  BE+FE, ~6d. Design already exists in real detail:
  `docs/contracts/orders.md` §5 (endpoint shapes, webhook idempotency,
  a worked GST tax-breakdown JSON), `docs/tracks/TRACK-A-PLATFORM.md`
  A1-7, `docs/RISKS-AND-GOTCHAS.md` G-14 (GST place-of-supply) and G-30
  (KYC lead time). P1-1 (its hard dependency) is done, so this is now
  fully unblocked from an engineering standpoint — only staffing and
  Pavan's Razorpay merchant KYC application (paperwork-bound, days to
  weeks, worth starting now regardless of the code timeline) remain.
  Recommend Sandhanam once the monitoring/cloud items above are stable,
  given his P1-1 context on the exact trust boundary this attaches to —
  confirm with Pavan before reassigning him again.
- [ ] **P1-2 · Real sessions & authorization** 🔒 · **unstaffed.** BE+FE,
  ~5d. Today's mechanism is the `ids=` query-param stopgap from CRIT-2 —
  works, but doesn't survive a cleared localStorage or work across
  devices.
- [ ] **P1-5 · Notifications** 🔒 · **unstaffed.** BE, ~4d. No
  transactional email at all — no order confirmation, no lead alert.
- [ ] **Send-to-production email handoff — new, not previously tracked,
  confirmed absent from every architecture doc (not just unbuilt).**
  Found via a live workflow test 2026-08-10, then explicitly checked
  against every doc under `docs/` (`grep -i "hand-off"` across all of
  them): the docs *do* describe a "human hand-off" — but it's a
  *customer*-facing one, routing a customer whose part failed DFM or is
  low-confidence to chat/call/email support (`ROADMAP.md` P2-9,
  `PRICING-ENGINE-SPEC.md` §6.4, `contracts/orders.md`'s
  `POST /projects/:id/request-help`). Nothing anywhere describes
  *internal staff* sending a job's STL + config to Fracktory's actual
  production side. This isn't unimplemented spec — it's a real
  operational need nobody has designed yet. Needs product scoping from
  Pavan (who receives it, what details, is it really email or a
  different mechanism — e.g. a shared drive/folder, a printer-queue
  system) before this is even a sized ticket. Bundle the scoping
  conversation with P1-5 above, since both need the same underlying
  email-sending capability built first regardless of the answer.
- [ ] **Disconnected quote lines — structural finding, needs a decision**
  · unassigned. Every call to `/pricing/calculate` creates a brand-new
  `QuoteLineItem`, never updates an existing one — confirmed live
  2026-08-10: a customer's own checkout and an internal reanalysis of the
  identical file produced two unrelated quote-line rows, and "accepting"
  a quote via `PATCH /quotes/{id}/status` has no relationship to whether
  an order already exists for that same part. There's no "quote accepted
  → order automatically created" pipeline, unlike what the older written
  `docs/contracts/orders.md` describes. Whether this needs fixing (e.g. a
  real edit-in-place quote flow) or is fine as-is (the direct
  configure→price→checkout path already works standalone) is a product
  question, not obviously a bug — flagging for a deliberate call rather
  than assuming either way.

---

## 👤 Sandhanam (@SandhanamK)

**Everything in this section is yours.** §1 is a 10-minute check-in, do it
first. §2 needs Aniket's walkthrough (his section below) merged first —
ping him before starting. Everything else here is independent.

1. **Check in on the `backend` branch** (`E1.3`). Quick, ~10-minute
   conversation, not new engineering: ask the `backend` branch's author
   whether its `pricing_configurations` table is still relevant now that
   H2 has landed the `Machine`/`MachineMaterial`/`processId` schema — it
   may be entirely superseded, in which case the task is just closing it
   out, not reconciling it.

2. **Slice-result cache, backend half** (`B1`). New `SliceCache` Prisma
   table, cache key = sha256(geometry hash + full slice config), skip
   re-invoking CuraEngine on an exact repeat. **Needs Aniket's customer-
   flow walkthrough (his section below) merged first** — the cache only
   pays off once the flow it sits underneath is actually working; check
   with him before starting. Naveen owns the frontend half (the "estimated
   vs. measured" badge) once your table/lookup lands.

3. **Wire `DfmRule` actions + charges into quoting** (`C2` → `P3-6`/`P2-9`).
   Fully unblocked now. `dfm_policy.py`'s pass/warn/surcharge/consult/block
   resolution is scaffolding today — its own docstring says wiring into
   `/pricing/calculate` is unscheduled, and `pricing.py` has zero DFM
   references. Add `dfmVerdict`/`fitReport`/`charges[]` to the
   `/pricing/calculate` response, verdict banners + split-plan notice in
   the FE, and confirm a rule edited live in Admin changes quoting
   behavior with no redeploy (that's the actual acceptance test, not just
   "the field exists"). **Bundle into the same PR**: H2 added the
   `MachineMaterial` table (per-machine-per-material cost override) but no
   CRUD routes or admin screen exist for it yet — build both, same shape
   as the existing Material/Machine admin CRUD.

4. **Tune process parameters with real shop numbers** (`D2` → `P4-7`).
   Blocked on Pavan/finance supplying real numbers — build the plumbing
   now against placeholders, swap in real values once supplied, don't wait
   idle. Get a source sheet from Pavan/finance (invoices, machine
   utilization, measured recoat times), enter it via the existing Admin →
   Pricing Engine page, back-test against 2–3 known past jobs per process
   to confirm the output price matches reality. **DMLS note (per founder
   spec)**: stays quote-on-request only until this calibration lands — do
   not wire it to auto-price. **Bundle in the same PR, same blocker
   shape**: 5 of 10 live materials (`ULTEM-9085`/`ULTEM`/`PolyPropylene`/
   `PA6`/`PEEK`) had no matching physics profile and were silently
   slicing as PLA — `PolyPropylene`/`TPU` already fixed 2026-08-04 (real
   files existed under different keys, just needed the alias). `PA6`/
   `PEEK`/`ULTEM`/`ULTEM-9085` still have zero real Fracktal-branded
   `.xml.fdm_material` data — get real datasheets (density, print/bed
   temp) from Pavan/finance, then author those 4 profiles the same way
   the existing ones are structured (`apps/slicer-service/profiles/
   materials/`).

5. **Per-process DFM rules** (`D3` → `P4-2`, CLAUDE.md backlog #8/#23), in
   the separate `DFM-Engine` repo (you already have context there from the
   footprint-tolerance fix). Min-wall, trapped-volume, powder-escape, and
   clearance checks for SLA/DLP/SLS/MJF/PolyJet each need their own
   thresholds (today everything uses FDM's numbers regardless of process)
   — wire them through the already-existing `DfmRule` table, no new schema
   needed.

6. **Railway env hardening** (`E3.1–E3.5`). Confirm Railway dashboard
   access with Pavan first. Fresh `JWT_SECRET_KEY`, scoped CORS origins,
   `SLICER_SERVICE_URL`/`DFM_SERVICE_URL` set correctly; a first real
   staging deploy, run `seed_config.py` against it, run `scripts/smoke.py`
   against staging and confirm it's green; confirm the slicer image's
   `materials.py`/nozzle-size fixes actually survived into the deployed
   image (don't assume — check a live response). **Rotate the Supabase
   `service_role` key** — it transited a chat earlier, do this regardless
   of anything else in this list, but **loop Pavan in before you actually
   rotate it**, it's a shared production secret and rotating it blind
   could break another service's access.

   **New, found 2026-08-04**: `claude-pr-review.yml` (the automated PR
   review bot, still active — not one of the deleted deploy workflows)
   fails on every single run with `Environment variable validation
   failed: Either ANTHROPIC_API_KEY, CLAUDE_CODE_OAUTH_TOKEN, or workload
   identity federation... is required`. This is a missing GitHub repo/org
   secret, not a code problem — needs whoever has admin access to this
   repo's Settings → Secrets to add one. Likely needs Pavan specifically
   (org-level credential), same as the Supabase key above — confirm before
   assuming you have the access yourself.

7. **DFM engine checks into pricing** (`F4.2`) — not a today-task, a
   "watch and raise it" trigger. Promote specific DFM engine checks into
   the live `DfmRule` pricing pipeline once there's enough real order
   volume to trust the comparison. Keep an eye on order counts, don't
   start building this speculatively now.

**Already done, yours, for reference**: `D1` — actuals capture +
quoted-vs-actual report shipped 2026-08-04, PR #73 (`OrderItem` actuals
fields, `PATCH /orders/items/{id}/actuals`, `GET /reports/calibration`).
One known limitation, not urgent: process+material matching is a "naive"
first-match against same-order `QuoteLineItem`s, so an order with two items
of the same process/material could pair actuals with the wrong item's
quote — worth hardening whenever this area gets touched again, no ticket
needed yet.

---

## 👤 Aniket (@aniketmukherjee-jpg)

**Everything in this section is yours.** §1 first — Sandhanam's B1 (in
his section above) and Naveen's B1/B3 (in his section below) are both
blocked on it landing.

1. **Walk the full customer journey live** (`A1.3/A1.4/A1.6/A1.7`) — ✅
   **A1.3/A1.4/A1.6 done, per your own PR #76 evidence, extracted and
   merged separately 2026-08-05** (that PR itself wasn't merged as a whole
   — see the "PR #76" note in the Completed reference section below for
   why). Real fixes found and fixed along the way: a public `GET /api/
   materials` endpoint didn't exist at all, so the customer flow couldn't
   load the material catalog; `precisionId` wasn't being resolved against
   the real DB `PrecisionOption` record, so editing a precision's
   multiplier in Admin had zero effect on the actual quote. Both now
   fixed and merged. Verified live: an E2E test (`test_customer_flow.py`)
   passed the full lifecycle (upload → geometry → DFM → pricing → order
   creation, real order `FW-19FCC36D339`); material sensitivity confirmed
   (Tough PLA ₹247.30 → CF-Nylon ₹294.58, +₹47.28); precision sensitivity
   confirmed (Fine 0.12mm ₹247.30 → Standard 0.20mm ₹193.78, −₹53.52).
   **A1.7 (screen recording)**: your PR's own docs said "not required,
   PM confirmed" — that specific claim wasn't independently verified the
   way the DFM decision was, so flagging rather than asserting it as
   settled; if you didn't actually say this, a recording's still worth
   having as the acceptance evidence for the journey above.

2. **DFM "optimize orientation" UX, frontend half** (`C1` → `P3-6`/`P2-9`).
   DFM's accepted auto-orient recommendation already has real plumbing all
   the way to the slice (`apps/slicer-service` `/analyze`'s
   `rotationXDeg/Y/Z` params, fixed 2026-08-04 — see `docs/RISKS-AND-
   GOTCHAS.md` G-2) but nothing in the frontend calls it with real values
   yet. Build the actual customer-facing "optimize orientation" UX and
   thread DFM's `best_orientation` through `InlinePartCard.tsx`'s
   `slicerAnalyze()` call. Reeban owns the backend/service half of this
   same ticket (machine-fit + split plan) — no shared blocker.
   **Get this product decision from Pavan first, don't guess**: does the
   recommended orientation auto-apply, or does the customer see a toggle
   to accept/decline it first?

3. **DFM-failure gate/banner/hand-off UI** (`E5.3`) — ✅ **decision made
   2026-08-04, by Pavan directly.** (Correction: this used to cite
   `docs/PRICING-ENGINE-V2-PROPOSAL.md` §B10.1 as the open question —
   that citation was wrong, §B10.1 is actually about split-plan/oversize
   UX, a separate question that's still genuinely open, see Reeban/Aniket's
   C1 item above. The DFM-score gate below was never actually documented
   as an open question anywhere; it was simply shipping at the wrong
   threshold.) **The decision**: no gate at all for DFM score ≥ 30 (normal
   auto-quote, no surcharge); below 30, hard block — Confirm stays
   disabled, customer is routed to "Get Help." No auto-quote-with-charges
   tier. Threshold lowered from the old 50 to 30 across every place it's
   enforced or displayed: `projects.py`'s `DFM_LEAD_THRESHOLD`,
   `InlinePartCard.tsx`'s `isDfmFail` + its score-color tier,
   `CustomerHomePage.tsx`'s `DFM_FAIL_THRESHOLD`, `projectStore.ts`'s
   pass/warn/fail bucketing (kept aligned to the real gate rather than its
   own separate line, so "red" always means "actually blocked"), and
   `DfmCheckPage.tsx`'s `scoreColor`. `dfmError`/`analysisError` already
   reach the frontend from before — this was purely a threshold value +
   copy fix, not new UI plumbing.

   **Still open, unrelated to this decision, flagged while investigating**:
   `POST /api/customers/confirm-order` still has zero DFM checks
   server-side — `projects.py`'s `DFM_LEAD_THRESHOLD` only ever sets a
   project's *status* to `needs_help`, it doesn't reject the order itself.
   The gate is enforced entirely client-side (`InlinePartCard.tsx`
   disabling Confirm), so it's bypassable by calling `confirm-order`
   directly. This exact gap is already tracked as a 🔒 launch blocker —
   `ROADMAP.md`'s P1-3 ("Server-side DFM gate") — not a surprise, just a
   reminder it's still real and still open.

   **PR #76 — resolved 2026-08-05.** The DFM-surcharge feature (flat ₹500,
   Confirm never disabled) was never merged — it directly contradicted
   this decision. The independently-good parts (public `/api/materials`,
   the precision-multiplier DB-resolution fix, the 3D-viewer modal fix)
   were hand-extracted onto a clean branch off `main` and merged
   separately (PR #81). PR #76 itself was closed, not merged, with a
   comment explaining the split and crediting the original work. Two
   pieces of that PR were deliberately **not** carried over: (1) the DFM
   surcharge, per this decision; (2) `slicer.py`'s silent fallback to a
   parametric volume/time estimate when CuraEngine can't be found/
   executed — this is the exact "never replace the real slice with a
   parametric formula" principle `CLAUDE.md` states most emphatically,
   and it was wired into the same code path every real customer price
   goes through, not gated behind any dev-only flag. If Windows-native
   local dev (no Docker) genuinely needs a fallback, it should come back
   as its own reviewed change with an explicit flag that's never set in
   the real deployed container, and a response field the frontend must
   render distinctly (never presented as a real slice) — not a silent
   substitution. `geometry.py`'s G92-parsing rewrite also wasn't carried
   over — a lateral reimplementation with no verified bug behind it,
   paired with removing a `.strip()` call that added risk without a
   demonstrated benefit.

---

## 👤 Naveen (@Naveenthesparrow)

**Everything in this section is yours.** §1 is independent, start today.
§2 and §3 are sequential and both depend on other people's work landing
first (Sandhanam's B1 backend half, then your own B1 frontend half).

1. **Frontend test foundation** (`E4` → `P1-8`). Independent, no blockers
   — start immediately. Set up Vitest + React Testing Library, write ≥10
   tests covering the actual money path (the pricing response adapter in
   `lib/api.ts`, the `addToCart` skip-unpriced-item regression test,
   `InlinePartCard`'s real-endpoint calls), wire the suite into CI so it
   runs on every PR.

2. **Slice-result cache, frontend half** (`B1`). Once Sandhanam's
   `SliceCache` table/lookup (his section above) lands, add an "estimated"
   vs. "measured" price badge in the customer UI so it's honest about
   which number a shown price came from.

3. **Persist DFM auto-orient through to the real slice** (`B3`). Needs
   your own B1 work merged first. `InlinePartCard.tsx`'s `handleCalculate`
   currently sends the as-uploaded, unrotated STL to the slicer regardless
   of what DFM's auto-orient recommended — wire the accepted
   `best_orientation` (rotationXDeg/Y/Z — plumbing already live
   server-side, see H1's note above and Aniket's C1 item) through to that
   real slice call so the customer actually gets priced in their improved
   orientation, not the as-uploaded one.

---

## ✅ Completed reference (already done — no action needed, not owned by anyone)

Kept only so ticket IDs below still resolve to something concrete; the
narrative version of all of these lives in `docs/PROGRESS.md`.

- [x] **A — Fixed 2026-08-01 (PR #61).** Toast/notification no-op —
      migrated all 9 `addNotification()` call sites to the working
      `use-toast.ts` system; removed the now-dead `notifications` state/
      action from `uiStore.ts`.
- [x] **A — Fixed 2026-08-01 (PR #61).** Dead buttons — removed
      `OrderPage.tsx`'s "Download Invoice"/"Email Confirmation" (no
      backend endpoint exists for either). `InternalOrdersList.tsx`'s
      "Filter" wired to a real minimal status filter instead of removed.
- [x] **A3 — Fixed 2026-08-01 (PR #60).** `scripts/dev.ps1` — checks ports
      8001/8002/8006/8080, prompts before killing an occupier, starts each
      service as a background job, polls health endpoints, prints a health
      matrix. **Not yet verified live** via a real fresh-clone smoke test.
- [x] **B — Fixed 2026-08-01 (PR #61).** `InlinePartCard.tsx`'s
      calculate-time call now sends `materialKey`. **Still open, low
      priority**: `upload.py`'s upload-time *preview* call still sends
      only hardcoded defaults (every upload previews as PLA) —
      preview-only, doesn't affect the real price.
- [x] **B — Fixed 2026-08-01 (PR #62, → `P2-4`/`P2-5`).** Per-TYPE time
      split from G-code: `wallTimeS`/`infillTimeS`/`supportTimeS`/
      `skirtTimeS` added to `geometry.py`'s `parse_print_statistics`,
      threaded through to frontend types. Deliberately not wired into
      `pricing_engine.py`'s actual cost formula yet (still one lump
      `printTimeSeconds`). `labor_cost` → `post_processing_cost` renamed
      everywhere in the ephemeral `/pricing/calculate` breakdown.
- [x] **D1 — Done 2026-08-04 (PR #73, Sandhanam).** See Sandhanam's
      section above for the one known limitation.
- [x] **E2.3 — Fixed 2026-08-01 (PR #60, → `P0-2`), superseded 2026-08-04.**
      `uv run prisma validate` was added to `deploy-backend.yml`'s test
      job — that workflow file no longer exists (see the status note near
      the top of this doc), so this check doesn't run anywhere anymore.
      Not re-opening as a task; noted here so nobody goes looking for a
      workflow file that's gone.
- [x] **E2.4 — blocked, not a code problem.** Branch protection blocking
      merge on red CI: GitHub API returns `403 Upgrade to GitHub Pro or
      make this repository public` — this repo's plan doesn't support
      branch protection at all. Needs an org plan upgrade, not engineering.
- [x] **E6 — Fixed 2026-08-01 (PR #62).** Repo hygiene — deleted
      `env_files.txt`/`usr_files.txt`/`requirements.txt`/`tiny.stl` and 7
      unreachable `.inst.cfg` files; added a real
      `apps/slicer-service/.env.example`; wildcard CORS now
      env-configurable; silent `except Exception: pass` around
      printer-def parsing now logs.
- [x] **E — Fixed 2026-08-01 (PR #59).** `PrecisionCreate`/
      `PrecisionUpdate`'s `description` field silent-data-loss bug fixed.
      **Still open**: the real Postgres migration hasn't been run against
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
>>>>>>> 7714e61e (fix: address PR review comments for backtest endpoint and revert TEAM-TASKS)

---

## Suggested schedule

All 🚨 CRIT items are done. The Week 1–3 chain below (Aniket's walkthrough
→ Sandhanam's slice-cache backend → Naveen's slice-cache frontend →
Naveen's DFM-orient-to-slice) **completed in full as of 2026-08-06** —
PRs #85, #88, #89, #90 — and Phase 1 (the launch gate) is staffed for the
first time the same day. This table now tracks that staffing, not the
2026-08-01 kickoff anymore.

---

## 🟢 Phase 3/4 — deliberately deferred, listed for completeness only

Nothing here is urgent given P1/P2 aren't fully staffed: P3-0
(SLA/DLP/SLS/MJF/DMLS volume-based pricing, ~13d), P3-8 (STEP/IGES
ingestion — the actual fix for "an inch STL quotes 16,387× wrong"),
P3-1/2/4/5/9, P3-7. Sequencing already assumes these wait until Phase 1/2
close.

---

## 👤 Reeban (@ReebanAustrive) — pending

1. [x] **Print-time overestimate investigation — substantially resolved,
   re-verified 2026-08-10.** The 2026-08-04 finding (our app overestimated
   print time 1.3×–3.06× vs. real Fracktory) used `julia_basic`, a
   placeholder printer id with no real upstream counterpart — retired the
   same week `julia_250` became the real default (see "Reeban's PR #112
   fixed and merged" above). Re-ran the same methodology today against 6
   fresh real customer files (not synthetic), `julia_250`/PLA/Normal/20%
   infill/supports-on, real Fracktory 5.9.13 (`CuraEngine.exe` 5.9.2)
   vs. our live slicer-service (Linux CuraEngine 5.9.0): **time agreed
   within 0.0%–2.1%, mass within 0.0%–0.7%, computed price within
   0.0%–0.7%** across every file — caliper, Stanford Bunny, a random STL,
   a small Czech-named part, an enclosure cover, and a 3MF (converted to
   STL via trimesh for both sides; came back non-manifold, worth a DFM
   look separately). Full methodology and raw numbers in `PROGRESS.md`'s
   2026-08-10 entry. **One real, small residual gap found in the same
   pass**: our `material_quality.py`'s hardcoded PLA print temperature
   (205°C) doesn't match the real vendored `fracktal_pla_175.xml.fdm_material`
   (190°C) — didn't move today's numbers meaningfully for PLA, but worth
   reconciling all 14 materials' hardcoded temps against their real XML
   files rather than trusting they still match (bundle into item 2 below,
   same "our defs vs. the real ones" reconciliation work).
2. [ ] **Real per-variant quality profiles** (B4 → P2-5). `julia_250`/
   `volterra_300_alf` need `base_fracktal_printer`'s 7 global quality
   tiers vendored in — currently borrowing another variant's speeds.
   Naming already decided: `Normal`/`High`/`Ultra`, don't relitigate.
   Fold in the still-open "`profiles/quality/` real per-material/
   per-nozzle-size profiles exist but are never read" gap in the same PR.
3. [ ] **Split-plan for oversize parts** (remaining half of C1, backend/
   service). The bbox-fit + cheapest-machine dispatch is done
   (`machine_selection.py`) — what's still missing is the ceil-division
   split-plan into segments/seams for a part too big for any single
   available machine. No schema/UX decision made yet for how a
   multi-segment order is represented or priced.
4. [ ] **Material coverage decision** — bring back to Pavan which of
   Fracktory-5's `abs+`/`cf-abs`/`cf-pc`/`cf-petg`/`peek`/`plapluss`/
   `ultem9085` to actually support, and whether our own
   `fracktal_aquatek-bvoh`/`fracktal_cpe` (not upstream) stay.
5. [ ] **Seed real per-material DFM thresholds** (F3.4) — blocked on
   Pavan supplying real shop calibration numbers; build the admin-entry
   plumbing now against placeholder values so it's ready the moment real
   numbers land, don't fabricate numbers yourself.
6. [ ] **Product functional testing — slicer/DFM spot-check** (see
   Testing section above).
7. [ ] **Caching, exploratory** — support-mesh/slice pre-warming (see
   Caching section above).

---

## 👤 Sandhanam (@SandhanamK) — pending

0. [x] **`ParameterSet` schema — done 2026-08-11.** Both `ParameterSet`
   and `EngineConfigAudit` are live in `schema.prisma` and the database.
   Found while reviewing PR #126 (`fra-ops`): the tables already existed
   in the shared dev DB, byte-identical to the intended design, from
   somewhere in that branch's history — just never committed. Reconciled
   git to match reality (`prisma migrate resolve --applied`) instead of
   re-running the DDL. Nothing reads/writes either table yet — wiring
   `ParameterSet` into `pricing_engine.py`'s resolution chain, and
   `EngineConfigAudit` into `engine_config.py`'s write endpoints, is
   still open, unassigned follow-up.
0.5. [ ] **Payment history schema — status upgraded from "not started" to
   "started, undocumented, needs reconciling."** Found 2026-08-11 while
   reviewing PR #126: the live dev DB already has a `payments` table, a
   `PaymentStatus` enum, and integer-paise money columns on
   `orders`/`order_items`/`project_items`/`projects`/`quote_line_items`
   — matching this item's own already-designed shape — but **none of it
   exists in git, on any of this repo's 43 branches** (checked). `payments`
   has 0 rows; `orders.totalAmountPaise` is null/zero on all 10 real
   orders — unused scaffolding, not live data, so nothing is at risk, but
   nobody else can currently reproduce this schema from a clean clone.
   Needs Sandhanam (or whoever started this) to either finish and commit
   it properly, or confirm it's abandoned so it can be rolled back —
   Pavan to check in directly. Left untouched pending that call.
1. [ ] **Check in on the `backend` branch** (E1.3). ~10-minute
   conversation: ask that branch's author whether its
   `pricing_configurations` table is still relevant now that `Machine`/
   `MachineMaterial`/`processId` shipped — may be entirely superseded, in
   which case the task is just closing it out.
2. [ ] **Per-process DFM rules** (D3 → P4-2). SLA/DLP/SLS/MJF/PolyJet each
   need their own min-wall/trapped-volume/powder-escape/clearance
   thresholds (today everything uses FDM's numbers). Wire through the
   already-existing `DfmRule` table — no new schema needed. In the
   separate `DFM-Engine` repo.
3. [ ] **Tune process parameters with real shop numbers** (D2 → P4-7) —
   blocked on Pavan/finance supplying invoices, machine utilization, and
   measured recoat times so this can be back-tested against 2–3 known
   past jobs. Build the plumbing now against placeholders.
   **Update, 2026-08-10**: PEEK and ULTEM 9085's material physics data
   turned out to already exist, real, in the vendored `.xml.fdm_material`
   library (density/print-temp/bed-temp/cost all present) — they were
   just never seeded into the DB at all (13 materials live today, not the
   full 19 the vendored files actually cover). Not added in this pass —
   whether to add them (and the 5 further Fracktory materials we don't
   carry at all: `abs+`/`cf-abs`/`cf-pc`/`cf-petg`/`plapluss`) is the
   existing material-coverage decision below, a catalog call for Pavan,
   not a data-availability gap anymore. PA6 specifically still has no
   real Fracktal-branded file under any name.
   **DMLS stays quote-on-request only** until this calibration lands —
   do not wire it to auto-price.
4. [ ] **CPE material, no real data anywhere — Pavan.** The live DB has a
   "CPE" material row with no corresponding `.xml.fdm_material` file in
   our vendored tree or the real Fracktory 5.9.13 install — found
   2026-08-10 while reconciling all materials against real data (every
   other material got its density/temp/price corrected against real
   values in the same pass; CPE was deliberately left untouched rather
   than inventing numbers). Needs a call: source real physics/pricing
   data for it, or retire the row — worth checking whether it's ever
   actually been quoted against before deciding.
5. [ ] **DFM engine checks into pricing** (F4.2) — not a today-task, a
   "watch and raise it" trigger once there's enough real order volume to
   trust the comparison. Don't build speculatively now.
6. [ ] **Monitoring & observability** — see dedicated section above
   (P0-4, structured logging, incident alerting, health checks).
7. [ ] **Cloud deployment & architecture** — see dedicated section above
   (Railway hardening, deploy-architecture review, CI gate, submodule
   pin discipline).
8. [ ] **Caching & performance** — see dedicated section above
   (`SliceCache` hit-rate measurement, CDN/`Cache-Control`, Redis-if-scaled
   decision).
9. [ ] **Admin console functional testing** — see Testing section above.

---

## 👤 Aniket (@aniketmukherjee-jpg) — pending

*Status update (2026-08-11): All assigned pending items completed and merged to `main` via commit `dc5a388d`.*

1. [x] **P0-3 · Money as integers** — completed and merged to `main` (`dc5a388d`, 2026-08-11). Integer minor unit (`*Paise`) fields added across Prisma schema, backend pricing engine, and frontend money utilities.
2. [x] **Internal portal functional testing** — completed and merged (`dc5a388d`, 2026-08-11). Verified quote builder overrides, quote status transitions (`draft->sent->accepted/rejected`), internal order list/detail views, and DFM fail-filter routing (`score < 30`).
3. [x] **Product decisions confirmed with Pavan (2026-08-10)**:
   - **DFM orientation UX default**: manual by default, auto-orient available via toggle. Confirmed as intended behavior.
   - **A1.7 screen recording**: explicitly **waived by Pavan** — not required as acceptance evidence.
4. [x] **InlinePartCard orientation badge re-hydration follow-up** — completed and merged (`dc5a388d`, 2026-08-11). `InlinePartCard.tsx` re-hydrates `appliedOrientation` state from `item.config.rotationXDeg/YDeg/ZDeg` on component remount.

---

## 👤 Naveen (@Naveenthesparrow) — pending

1. [ ] **Own the product functional testing pass** — see dedicated
   section above (driver for the customer-journey checklist, coordinates
   the other three portal checklists). **Status, 2026-08-11**: PR #131
   added `apps/frontend/src/__tests__/customerJourney.test.tsx` and
   `docs/CUSTOMER-JOURNEY-TEST-REPORT.md` — real, passing unit-test
   coverage over hand-built mock data (upload/DFM-gate/cart/checkout
   logic in isolation), merged for that value. That is **not** the same
   thing as this item, which asks for a live pass driving the actual
   running app across all four checklists (including the explicitly
   required cross-device/mobile check, not touched at all). A same-day
   live E2E audit (`docs/E2E-LIVE-AUDIT-2026-08-11.md`) drove the real
   app instead and found real gaps the mock-based suite couldn't have
   caught (precision/supports/orientation not reaching the internal
   order view). PR #131's branch was also cut before several live
   checkout bugs were found and fixed the same day (auth headers,
   `quoteLineId` propagation), so its own report predates them. Still
   open — needs an actual browser-driven pass, not more unit tests.
2. [x] **P0-7 · Adopt React Query** — done 2026-08-11 on
   `feat/fe-react-query-adoption` (`61af6b05`), see Caching section above.

---

## Suggested order (not strict sequence — items without a dependency can start immediately)

| Priority | Item | Owner |
|---|---|---|
| 1 | Admin bootstrap (`seed_admin.py`) | Pavan |
| 1 | Real pricing numbers (materials/machines/process params/datasheets) | Pavan |
| 2 | Product functional testing (4 checklists) | Naveen (driver) + Aniket + Sandhanam + Reeban |
| 2 | Monitoring/observability (Sentry, structured logs, incident alerts) | Sandhanam |
| 2 | Railway env hardening + deploy-architecture review | Sandhanam (needs Pavan's access grant) |
| 3 | React Query adoption | Naveen |
| 3 | CDN/Cache-Control for frontend build | Sandhanam |
| 3 | `SliceCache` hit-rate measurement | Sandhanam |
| 3 | Money-as-integers (P0-3) | Aniket |
| 4 | Real per-variant quality profiles (+ reconcile material temps) | Reeban |
| 4 | Split-plan for oversize parts | Reeban |
| 4 | Per-process DFM rules | Sandhanam |
| — | P1-4 Payments, P1-2 Sessions, P1-5 Notifications | unstaffed, pick up after the above |
| — | P2-1/2/3 Estimator service | unstaffed, needs a ship/defer call from Pavan |

## Dependency map

```
Aniket (walkthrough) ──► Sandhanam (slice-cache BE) ──► Naveen (slice-cache FE) ──► Naveen (DFM-orient-to-slice)
                          ✅ done                        ✅ done                     ✅ done — chain complete 2026-08-06
Reeban (vendored-data reconciliation, quality profiles) ──► attempted (PR #87), needs rework, not done
Naveen (test foundation) ──► done, independent
Sandhanam (actuals capture, done) ──► independent (schema was additive)
H1/H2 (Pavan) ──► both done 2026-08-04

── Phase 1, staffed 2026-08-06, reviewed 2026-08-07, first merges landed midday ──
Sandhanam ──► P1-1+P1-3, PR #110 open, REQUEST CHANGES (migration file, DFM threshold, CRIT-8/9, stray files)
Aniket    ──► P1-6, PR #111 open, REQUEST CHANGES (ownership-check ID mismatch, pytest still uninstalled)
Naveen    ──► P1-8 ✅ MERGED (PR #107) ──► P1-7 ✅ MERGED (PR #109) — both done, nothing queued
Reeban    ──► slicer integration: #106/#108 closed (bin-test dup, deleted live profiles, undefined-var crash),
              #112 (same branch) also REQUEST CHANGES, safe part rescued as #113 (✅ MERGED)
          ──► real wiring blocked on Pavan: which Fracktory-5 printer variant maps to which of our machine
              names (B0.5/B0.6) — resolve_printer_profile() only knows family-level defaults today, not
              per-Machine variants, so wiring it in before this is answered would misprice real quotes
P1-1 (Sandhanam) ──► P1-4 (payments, Wave 2 — needs a real trusted order total to attach a payment intent to)
Pavan     ──► Razorpay KYC application, independent action, starts now regardless of P1-4's code timeline
Pavan     ──► B0.5/B0.6 printer-catalog decision — now the actual blocker on Reeban's next PR, not optional polish
Pavan     ──► merge permission — nothing above can land until merging is unblocked or done directly by Pavan
```
