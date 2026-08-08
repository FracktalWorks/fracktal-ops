# Fracktal OPS — Team Task Breakdown

**Status:** active tactical board · updated 2026-08-08 — P1-1/P1-3 (PR #110) and Reeban's slicer integration (PR #112 → #123) both fixed and merged; single-slice architecture now live end-to-end. Pre-handoff live flow testing found + fixed CRIT-10/11 (unauthenticated order PII leak + item deletion) and 2 correctness bugs (thin_wall check inverted, confirm-order/checkout 500ing on every real order) — see below. **🚨 One CRITICAL bug found, stopgapped but NOT root-caused — see CRIT-12 below: supports crashed CuraEngine on every real part, disabled in the UI as a stopgap.**

## 🚨 CRIT-12 (BE/slicer), NOT yet root-caused — supports disabled as a stopgap

Found live 2026-08-08 testing the full customer flow in a real browser.
`InlinePartCard.tsx`'s `calculatePrice()` call hardcoded `supportEnabled:
true` — **there was no UI toggle at all**, every single customer quote
requested supports unconditionally. Any real part with an overhang (i.e.
almost anything non-trivial — confirmed with a synthetic mushroom/overhang
shape, not just the one real customer STL that surfaced this) crashed
CuraEngine with heap corruption (`malloc(): unsorted double linked list
corrupted`, `pure virtual method called`, `terminate called without an
active exception`) instead of returning a price. The crash is subprocess-
isolated (CuraEngine runs via `subprocess.run`), so it fails one request
with a 500 rather than taking down the whole service — but it means
**every quote for a part needing support material has been silently
broken**, not a rare edge case.

**Root cause, confirmed but not yet fixed**: `def_json_resolver.py`'s
flatten/merge/reconstruct pipeline (the system PR #123 added to solve the
earlier `roofing_layer_count` "missing setting" bug class) drops or
mishandles Cura settings that use a computed `"value"` formula with no
`"default_value"` fallback. Support-generation code paths reference far
more of the deep setting tree than plain slicing does, so this bug class
— present but rare in plain slicing — becomes near-guaranteed once
supports are requested. **Reproduced identically against both CuraEngine
5.5.0 and 5.9.0** (copied the old 5.5.0 binary + its runtime libs into the
live container and ran the exact same command directly) — this rules out
"wrong CuraEngine version" as the cause; it's our own flattening code.

**A real fix was attempted and reverted** — swapping the vendored,
apparently-deliberately-curated `resources/process/FDM/fdmprinter.def.json`
for the complete, authentic upstream Cura file fixed the specific missing
settings it was tested against (`brim_outside_only`), but introduced many
*more* unresolved `"value"`-formula settings and broke plain (non-support)
slicing too — confirmed as a regression, reverted immediately, normal
slicing re-verified working on the rebuilt image. Do not attempt this
swap again without first solving the underlying formula-resolution gap in
`def_json_resolver.py` — the vendored file's apparent minimalism looks
like an existing, deliberate workaround for the same limitation, not an
oversight.

**Stopgap shipped**: `supportEnabled` forced to `false` in
`InlinePartCard.tsx` (`c171fcfe`). **Not yet fixed**: the actual
`def_json_resolver.py` bug. Whoever picks this up next should:
1. Reproduce with the synthetic mushroom-shape STL (a cylinder stem +
   wide overhanging cap — trivial to regenerate via `trimesh`, any
   watertight mesh with a real overhang triggers it, no need for a
   customer's actual file).
2. Instrument `generate_flattened_file()` to log every setting CuraEngine
   warns about (`"JSON setting 'X' has no [default_]value!"`) across a
   support-enabled run, and cross-reference against the real upstream
   Cura source for what a correct `default_value` should be — likely a
   batch fix (add explicit `default_value` overrides for the affected
   settings in `base_fracktal_printer.def.json`, matching the existing
   `roofing_layer_count` precedent), not a single-line fix.
3. Re-enable `supportEnabled` in `InlinePartCard.tsx` only after a
   support-enabled slice on a real overhang shape succeeds end-to-end,
   verified live against the actual Docker image — not just unit tests.

## ✅ P1-6 merged, 2026-08-08 (PR #117, third attempt)

Aniket's third pass at P1-6 (#101 → #111 → #117) genuinely fixed both
remaining issues: the IDOR ownership check now correctly resolves through
`Customer.userId` (not comparing `Customer.id` to `User.id` directly,
#111's mistake), and the test suite is real `unittest`, not the broken
`pytest` setup. Found and fixed one more bug live during verification —
`QuoteStatus.test.tsx` mocked a module (`lib/api-client`) that doesn't
exist, failing `tsc -b` outright — pushed directly to the PR branch.
**Verified live**: 81/81 backend tests (real DB), `tsc -b` clean, 21/21
frontend tests. Merged. #101 and #111 closed as superseded — nothing left
to carry over from either.

## ✅ P1-1/P1-3 fixed and merged, 2026-08-08 (PR #110, single-slice architecture)

The 3 issues found auditing PR #110's `/calculate` rewrite (double-
slicing, `resolved_machine["name"]`-as-`printerId` mismatch, DFM
orientation dropped before the priced slice) were taken on directly and
fixed on top of #110's real, already-correct work (migration committed,
DFM threshold 30 everywhere, CRIT-8/9 ownership checks, the unprompted
`MachineMaterial` CRUD + admin page + 4 new material profiles — all of
that shipped as-is).

**The fix**: `/calculate` is now the single authoritative slice —
it returns its own `geometry`/`slicer` stats alongside the price, so
`InlinePartCard` no longer makes a separate pre-price `slicerAnalyze()`
call. `resolvedMachine.slicerPrinterId`/`resolvedMaterial.slicerMaterialKey`
replace the display-name fields for the real slicer call. Orientation is
threaded from `appliedOrientation` into the one remaining
`calculatePrice()` call.

**Two more live bugs found verifying this end-to-end, both fixed**:
- `pricing.py`'s own re-slice sent form fields `rotationX`/`rotationY`/
  `rotationZ` — slicer-service's `/analyze` actually expects
  `rotationXDeg`/`rotationYDeg`/`rotationZDeg`. FastAPI silently defaulted
  the mismatched fields to `0.0`, meaning **rotation never reached the
  backend's real slice at all**, independent of anything the frontend
  sent. Confirmed live: two different rotations produced byte-identical
  output before the fix, correctly diverged after (237s/24 layers vs
  340s/42 layers for 45°/30°).
- Machine auto-selection was reading `request.geometry.boundingBox` —
  but `PriceRequest` has no `geometry` field under this PR's own request
  shape. Live `AttributeError` on every real no-`machineId` customer
  quote. Now reads the bbox from the `UploadedFile`'s own upload-time
  analysis.

Also recovered 9 `QuoteLineItem` columns + 1 FK that a migration recorded
as applied but a flaky pooled connection had silently dropped (same
failure mode as the earlier machine-identity migration this session).

Verified live end-to-end against a real Docker-built slicer-service and
the live dev DB. **Merged.**

## ✅ Reeban's PR #112 fixed and merged, 2026-08-08 (as PR #123)

The real blocker (`resolve_printer_profile()` only knowing family-level
defaults, `julia_basic` 500ing) is resolved in Reeban's latest push —
`profiles.py` now has full per-model resolution across all 18 real
printer models, `.def.json` inheritance chains are flattened at slice
time so CuraEngine never needs upstream-definition search paths, and the
Docker build fetches CuraEngine directly from the Cura 5.9.0 AppImage
instead of relying on a committed binary tree.

Pushed as a fresh PR (**#123**, `#112` closed as superseded) rather than
force-pushing over `slier-ops` — #112's diff deletes the entire committed
`apps/slicer-service/bin/squashfs-root/` tree (180K+ lines), which timed
out mid-checkout on the machine doing this merge. The old `bin/` and
`profiles/definitions|extruders|materials|quality` trees were left in
place rather than risk another slow mass deletion — harmless, unused now
that `main.py` resolves every `printerId` through the new `resources/`
tree; flagged as a followup cleanup, not blocking.

**Bugs found and fixed while verifying live** (none caught by the
branch's own 104 tests):
- `def_json_resolver.py` hardcoded `/tmp` for flattened temp files —
  broke on native Windows. Switched to `tempfile.gettempdir()`.
- `main.py` raised a raw 500 instead of a clean 400 on an unknown
  printerId/materialKey (the resolver calls ran before the try/except
  block that handles slicing errors).
- **Real pricing bug**: Twin Dragon 600 (the only real dual-extruder/IDEX
  machine) reported `filamentGrams: 0` on every successful slice —
  CuraEngine reports multi-extruder filament volume per-extruder
  (`Filament (mm^3): 0` for extruder 0, `Filament 2: <real volume>` for
  extruder 1, since the part printed entirely on the second extruder),
  and `geometry.py`'s parser only ever read the first line. Any part
  auto-routed to Twin Dragon 600 would have priced at ~zero material
  cost. Fixed to sum every extruder's contribution (stdout log AND the
  G-code header fallback, which is similarly comma-separated per
  extruder) — 2 new regression tests added.

Verified live: real Docker build (fetches the AppImage at build time),
`julia_250`/`volterra_300_alf`/`twin_dragon_600` all slice correctly with
real differentiated output, rotation confirmed reaching the slice, a bad
printerId returns a clean 400, and a full `/pricing/calculate` against
the live dev DB through this real build returns a real priced quote. 106
slicer-service tests pass. **Merged** (PR #123).

---

## 🚨 Incident, 2026-08-07 — shared dev database fully reset

**What happened**: at 09:56:54 UTC, `prisma migrate dev` hit a migration-
history mismatch it couldn't reconcile and reset the entire shared dev
database (project `zdnyqtsxmxregmbciire`) — every table, for the whole
team. Confirmed via `_prisma_migrations` timestamps (all 5 pre-existing
migrations "finished" within a 7-second window, the signature of a
drop-and-replay reset, not organic day-by-day application) and every
table showing `n_tup_ins: 0` since.

**Who/why**: traced via git, not guesswork. The commit that triggered it
(`f5ac0605`, PR #110, "fix-all the isuue on pr") pushed 7 minutes after
the reset, under Sandhanam's GitHub push auth but with `git config
user.name`/`user.email` never set on whatever machine ran it (`Author:
Your Name <your.email@example.com>` — every commit in that fix series,
not just one). Consistent story: a fresh environment fixing the "no
migration file" review comment on PR #110, whose local migration history
had nothing in common with the shared DB's real state — close to the
worst-case setup for `migrate dev`'s reset-on-drift behavior.

**What was actually lost vs. recoverable** (checked before assuming
anything, not guessed):
- `EngineSetting`/`ProcessParameter` (all pricing formula knobs, **all 6
  process families including SLA/SLS/MJF/DLP/PolyJet/VacuumCasting**) —
  **zero real loss**. These are checked-in Python constants
  (`seed_config.py`, `process_models.py`'s `PROCESS_PARAMS`) that just
  needed re-running.
- `materials`/`machines`/`processes` (the real catalog) — genuinely
  lost, no seed script existed for these before today. Rebuilt via the
  new `seed_catalog.py` (see below) — physics/specs are real, pricing is
  an explicit flagged placeholder pending Pavan/finance.
- `users`/`orders`/`customers`/`projects` — almost certainly test data;
  `ROADMAP.md`'s launch gate is still in progress, nothing indicates a
  real paying customer ever went through this environment.

**Recovery, this session**:
1. `seed_config.py` re-run — 69 rows restored (14 EngineSetting, 48
   ProcessParameter across all 6 families, 5 DfmRule, 2
   PostProcessingCharge).
2. New `apps/backend/seed_catalog.py` (companion script, same idempotent
   philosophy): 13 real materials with density/print-temp physics parsed
   directly from our own vendored `.xml.fdm_material` files, the FDM
   `Process` row, 3 real `Machine` rows (see below), `PrecisionOption`
   multipliers pulled from the restored `EngineSetting` values (not
   invented), standard `InfillOption` tiers. `Material.pricePerGram`/
   `Machine.costPerHour` are explicit placeholders (₹3.5/g, ₹100/hr,
   matching `seed_config.py`'s own existing fallback constants) — run
   `seed_catalog.py --check-placeholders` any time to list every row
   still needing a real number.
3. **Action for Pavan/finance**: real per-material rates and per-machine
   shop costs. Nothing in this repo (code, docs, or Fracktory-5) has ever
   had these numbers — they only ever lived in the now-reset DB, entered
   by hand. Floor-team sign-off on the placeholder list is the right next
   step, not a guess from me.
4. **Process fix worth the whole team knowing about**: this is the
   second time (see H2 in the CRITICAL section below for the first) that
   treating one shared Supabase instance as if it were each engineer's
   own local dev DB has caused real damage. Worth a real per-developer DB
   isolation story, or at minimum a guard that refuses `migrate dev`
   against a URL matching the team's known shared host.

## ✅ Also shipped this session (2026-08-07 evening)

- **PR #118 (merged)**: real 3-tier machine catalog (Julia 250, Volterra
  300 ALF, Twin Dragon 600 — real specs pulled live from
  `FracktalWorks/Fracktory-5` @ `Fracktory-5.9`, corrects Twin Dragon
  600's build volume to 700×600×400) + `machine_selection.py`, a new
  build-volume/material-temperature-aware auto-selection module wired
  into `pricing.py`'s `/calculate` whenever `machineId` isn't supplied
  (the real customer-flow case today — no machine picker exists).
  Additive only: doesn't touch the real slice-time `printerId`, which
  stays blocked on Reeban's B0.5/B0.6 reconciliation (see his section).
  13/13 new tests, 93/93 full suite, verified live against the real
  restored DB (small PLA → Julia 250, CF-Nylon → Volterra 300 ALF,
  oversized part → Twin Dragon 600, impossible size → explicit no-match).
- **PR #119 (merged)**: found while checking whether the customer
  material dropdown actually reaches the real slice — it mostly did, but
  `InlinePartCard.tsx`'s two materialKey-sending calls sent the
  material's **display name**, not its real slicer key. Silently
  resolved to PLA physics for any material whose name didn't already
  match its key — concretely broken for 3 of the 13 just-reseeded
  materials ("Carbon Fiber"→cf-nylon, "TPU 85A"/"TPU 95A"→tpu85a/tpu95a).
  Root cause: `Material.slicerMaterialKey` was never threaded through
  `adminStore.ts`'s materials fetch, which maps the API response to a
  fixed field allowlist. Fixed the whole chain.

---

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

**Found 2026-08-06 — all four now fixed. CRIT-8/9 were fixed as part of
PR #110 (verified live during this session's #110 merge work); CRIT-10/11
were still genuinely open and were fixed + verified live 2026-08-08
during pre-handoff flow testing (both had zero auth/ownership check at
all — confirmed by direct code read, not assumed from the original
finding):**

- [x] **CRIT-8 (BE).** ✅ Fixed (PR #110). `POST /api/customers/checkout`
      now checks `existing_order.userId` against `current_user` before
      allowing a caller to attach to / modify an existing order (see the
      explicit `# Check existing order ownership (CRIT-8)` comment at the
      top of `place_order`).
- [x] **CRIT-9 (BE).** ✅ Fixed (PR #110). `POST /api/customers/confirm-order`
      now requires `current_user` and rejects `current_user.id != body.userId`
      for a customer-role caller before linking an order to that
      `userId`.
- [x] **CRIT-10 (BE).** ✅ Fixed 2026-08-08. `DELETE
      /api/customers/orders/{order_id}/items/{item_id}` now applies the
      same rule as CRIT-8/9: a guest order (no `userId`) stays reachable
      by UUID alone; an order linked to a registered user requires that
      user or staff. Verified live: anonymous 403, a different logged-in
      customer 403, the owner 200.
- [x] **CRIT-11 (BE).** ✅ Fixed 2026-08-08. `GET
      /api/customers/orders/{order_id}` — same rule, same live
      verification. Also found + fixed a real regression this introduced:
      `CheckoutPage.tsx`/`OrderPage.tsx` fetch orders via a raw `axios`
      call with no `Authorization` header at all, so a logged-in customer
      viewing their own (now correctly `userId`-linked, per CRIT-9) order
      would have been locked out by this exact fix — both now send
      `getAuthHeaders()`.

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

### Resolved review items, 2026-08-06

- [x] **Infill-percent change → 500, reported directly by Pavan —
  root-caused and fixed, PR #98.** Initial synthetic-cube reproduction
  attempt failed (a clean test at every infill level succeeded), but
  re-testing surfaced the real bug one layer down: `apps/backend/app/
  api/routes/slicer.py`'s slice-cache proxy (PR #85) read the wrong
  nesting level when writing to cache (`slicer_result.get(key)` on a
  NESTED `{"geometry":..., "slicer":...}` response — every field lookup
  silently hit its zero default, confirmed against 3 real poisoned rows
  in the live DB) and returned a **different, flat response shape with
  no `geometry` key at all** on a cache hit. Net effect: the *second*
  identical request for the same file+config got back a response
  missing required fields — a real, concrete explanation for a 500 on
  a repeat request, not the specific 20%→50% transition itself. Fixed,
  75/75 tests pass (3 new regression tests pin both bugs). **PR #98
  merged.** A second-order bug from this same fix — the malformed-response
  guard forwarded a broken body to the caller as a fake 200 instead of
  erroring, which crashed the customer quote card
  (`InlinePartCard.tsx` reading `slicerResult.slicer.X` unguarded) —
  found live via a pasted browser stack trace, fixed (backend now 502s,
  frontend hardened), open as **PR #102**.
- [x] **`roofing_layer_count` CuraEngine crash — the blocker PR #97's own
  live verification found but left unresolved, now fixed.**
  `base_fracktal_printer.def.json` (and its dual/idex/pellet dependents)
  crashed CuraEngine mid-slice (`Trying to retrieve setting with no value
  given: roofing_layer_count`, then `pure virtual method called`).
  Root cause: the override supplies only `{"value": "1"}`, no
  `default_value`, and this setting is `settable_per_mesh` — CuraEngine's
  per-mesh settings resolution can't fall back. Fixed by adding the
  missing `default_value: 0`; reproduced the crash and the fix live
  against the real CuraEngine 5.5.0 binary. A repo-wide scan found 78
  other overrides in the same file with the identical risky shape
  (value-only, no default_value, on a settable_per_mesh setting) — only
  this one was empirically confirmed to actually crash, so the other 77
  are flagged, not touched, pending individual verification. Open as
  **PR #103** — this was the actual blocker on Reeban's real
  `main.py`/`slicer.py` integration, now clear.
- [x] **DFM score differs between the public `/dfm-check` tool and the
  internal customer-flow panel for the same uploaded model (64 vs. 67)
  — confirmed expected behavior, not a bug, but flagged for a UX fix.**
  `DfmCheckPage.tsx` defaults to `materialKey: ''` ("Generic 2mm/45°")
  unless a visitor picks a real material; `InlinePartCard.tsx`'s Full
  DFM Report passes the customer's actually-selected material (real,
  per-material thresholds via `apps/dfm/material_thresholds.py`) — this
  is the exact CLAUDE.md #22 fix from 2026-08-05, working as intended.
  Same geometry, genuinely different pass/fail thresholds, so a
  different score is correct. **Real gap**: neither UI explains *why*
  the numbers differ, so it reads as an inconsistency to anyone bouncing
  between the two surfaces. Small, unassigned — a tooltip/note on one or
  both surfaces clarifying "this reflects generic limits" / "this
  reflects [material]'s real limits" would close it. Good quick pickup
  for whoever has a gap between P1 tickets.

### Phase 1 — the actual launch gate 🔒 (the big one)

**Staffed 2026-08-06 — first assignment P1 has ever had.** Wave 1 below
is active now; P1-2/P1-4 are deliberately queued, not parallel — only 3
people are actually free right now (Reeban is mid-rework on PR #87), and
P1-4 structurally needs P1-1 landed first anyway (a payment intent
attaches to a real, trusted order total — see the payments doc inventory
in `docs/PROGRESS.md`'s 2026-08-06 entry for the full spec pointers).
Sandhanam's §4 (blocked on Pavan regardless) and §5 (not launch-blocking)
are deprioritized to make room for his P1-1/P1-3 below — not dropped,
just after.

**Wave 1 (active):**

- **P1-1 · Server-authoritative quotes** 🔒⛔ · `BE` · 5d · **Sandhanam.**
  Prices are still computed and trusted from the browser — nothing
  persists a quote server-side, so a crafted request can set its own
  total. The single most important open item in the codebase; given the
  safety-critical stakes and that this is `confirm-order`'s core trust
  boundary, assigned to the team's deepest backend track record
  (slice-cache, `DfmRule` wiring, actuals capture, Railway ops) rather
  than as a first backend project for someone newer to this codebase's
  backend half.
- **P1-3 · Server-side DFM gate** 🔒 · `BE+AM` · 3d · **Sandhanam, bundled
  with P1-1 — same PR.** Same endpoint (`confirm-order`), same trust
  boundary: `pricing.py`'s server-side check gets added right alongside
  the DFM-score check rather than as two separate PRs touching the same
  function. The gate we tuned to 30 is 100% client-side today and
  bypassable by a direct API call.
- **P1-6 · Quote lifecycle end-to-end** · `BE+FE` · 4d · **Aniket.** Not
  🔒 but real — `QuoteLine.status` draft→sent→accepted/rejected has no
  wiring. Matches the DFM-gate-UI/state-wiring shape of his already-done
  work.
- **P1-8 (remaining half) · Test coverage** · `FE+BE` · ~2d left ·
  **Naveen, then P1-7 below once this closes.** DB-backed route tests and
  a Playwright E2E smoke run are still open on top of his own E4
  foundation.
- **P1-7 · File storage hardening** 🔒 · `BE+OPS` · 2d · **Naveen, after
  P1-8.** Still local-disk fallback, ephemeral on Railway — an upload can
  vanish on redeploy. Small, self-contained — a reasonable first
  backend-leaning ticket after finishing test coverage.

**Wave 2 (queued, not staffed yet — pick up once Wave 1 clears):**

- **P1-4 · Payments & invoicing** 🔒 · `BE+FE` · 6d. Design already
  exists in real detail — `docs/contracts/orders.md` §5 (endpoint shapes,
  webhook idempotency rule, a worked GST tax-breakdown JSON),
  `docs/tracks/TRACK-A-PLATFORM.md` A1-7, `docs/RISKS-AND-GOTCHAS.md`
  G-14 (GST place-of-supply compliance gap) and G-30 (KYC lead time) —
  this is not a bare one-liner, someone just needs to build it. Needs
  P1-1 landed first (a payment intent needs a real trusted order total to
  attach to), plus Pavan/finance for a real HSN code table and an
  accountant's sign-off on the tax design before it ships.
  **🔴 Action for Pavan, independent of engineering timeline, this week**:
  submit the Razorpay merchant KYC application now — per G-30, this is
  paperwork-bound (days to weeks) and "no amount of engineering
  accelerates it." Starting it now doesn't commit anyone to a code
  timeline, it just stops the paperwork from being the long pole later.
- **P1-2 · Real sessions & authorization** 🔒 · `BE+FE` · 5d. Today's
  mechanism is the `ids=` query-param stopgap from CRIT-2 — works, but
  doesn't survive a cleared localStorage or work across devices.
- **P1-5 · Notifications** 🔒 · `BE` · 4d. No transactional email at all
  — no order confirmation, no lead alert, nothing.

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
- [x] **P2-12 (structural half) — fixed 2026-08-05, PR #88.** The "why
  isn't Processes structurally under Pricing Engine" disconnect is
  closed: `AdminEngine.tsx`'s tabs now come from the real `Process`
  table (one tab per row, not a hardcoded 7-family array), each with an
  inline-editable identity header and "+ Add Process" on the page;
  `AdminProcesses.tsx` retired. Also fixed the actual bug this was
  masking — `pricing.py` only populated `resolvedProcess` when a
  `processId` was explicitly passed, and no real caller has a process
  picker, so `Process.multiplier` never reached a real quote regardless
  of what Admin showed. Schema gained a nullable `processId` FK on
  `ProcessParameter`/`DfmRule`/`PostProcessingCharge` (additive
  migration) so two processes sharing a family can diverge, with a new
  precedence tier in `config.py` (process-specific > family-wide >
  global). Verified live end-to-end (multiplier edit → real quote moved
  by the exact expected factor; process-specific override confirmed to
  win over family default) plus 62/62 backend tests. **Still open** (the
  remaining, unstarted scope): impact preview before saving, one-click
  audit revert, and per-process quality-profile generation — none of
  that was in the structural-fix scope Pavan confirmed for this pass.

### Phase 3/4 — expected to be unowned, listed for completeness only

Nothing here is urgent given P1/P2 aren't done — P3-0 (SLA/DLP/SLS/MJF/
DMLS volume-based pricing, 13d), P3-8 (STEP/IGES ingestion — the actual
fix for `RISKS-AND-GOTCHAS.md`'s "an inch STL quotes 16,387× wrong"),
P3-1/2/4/5/9, P3-7. Sequencing already assumes these wait.

### The actual question this raises

**Resolved 2026-08-06 — see "Phase 1" above for the actual assignment.**
This section flagged, twice, that P1 had zero owners while people sat
idle; as of today it has real owners for the first time (Sandhanam:
P1-1+P1-3; Aniket: P1-6; Naveen: P1-8 remainder→P1-7), confirmed directly
with Pavan rather than assigned unilaterally. P1-2/P1-4 are deliberately
still queued, not staffed — see Phase 1's "Wave 2" note for why. Kept
here, not deleted, so the reasoning that led here stays visible.

---

## 👤 Reeban (@ReebanAustrive)

**Everything in this section is yours.** Order below is priority, not
strict sequence — B0.5/B0.6 and B4 are independent and can start today;
C1 and F3.4 can run alongside them.

**Status on items 1 and 2 below, updated 2026-08-06 (afternoon) — PR #87
is closed** (you closed it yourself today, 12:32, after #97 landed the
safe parts — nothing left open on it). **The `roofing_layer_count`
blocker below is now fixed (PR #103)** — root cause was a missing
`default_value` on the override (it's `settable_per_mesh`, so CuraEngine
couldn't fall back); verified live against the real binary. A scan found
78 other overrides in the same file with the identical risky shape
(value-only, no default_value) — not touched, since only this one was
confirmed to actually crash; worth a systematic check during your
integration pass rather than assuming they're all fine.

**Update, 2026-08-07 morning — you started the wiring (good, exactly
right instinct), but two branches (PR #106 `slicer-latest`, PR #108
`slier-ops`) both hit real trouble, both got REQUEST CHANGES:**
1. **The entire vendored CuraEngine AppImage got accidentally
   duplicated** — `apps/slicer-service/bin/squashfs-root` got copied to
   a *new* `bin-test/squashfs-root` instead of replacing it in place, in
   both branches' `resolves merge conflicts` commit (~34,800 files each,
   hundreds of MB — this is why GitHub's own diff API couldn't render
   either PR). Needs `git rm -r apps/slicer-service/bin-test` and a
   `.gitignore` entry before either branch is reviewable normally.
2. **Both branches' `task: B05, B06, B4, E` commit deletes the live
   `profiles/definitions/*.def.json` tree** the production pipeline
   reads from today — the exact mistake PR #87 made that #97 already
   had to rescue from once. Please don't delete that tree; the new
   `resources/` modules are additive, the old tree stays until
   `main.py`/`slicer.py` are actually cut over to reading from the new
   one everywhere.
3. **`main.py`'s new `/analyze` handler has a guaranteed crash in both
   branches** — `material.print_temperature_c`, `material.bed_temperature_c`,
   `material.extra_settings` in the `config` dict still reference the old
   `material` variable from `load_material()`, but that call was removed
   in favor of `fracktal_mat = resolve_fracktal_material(...)`. `material`
   is never assigned — every `/analyze` request throws `NameError`. These
   three should read from `fracktal_mat` instead.

**#106 and #108 look like near-duplicate branches of the same work**
(same commit messages, same bugs, same binary duplication) — recommend
picking one, doing a clean rebuild off current `main` for just the real
integration work (skip the `bin-test/` accident entirely this time), and
closing the other as a duplicate once you've decided which to continue —
same pattern as #92/#94 a couple of days ago. The underlying intent is
exactly right and exactly what's needed next; it's the branch state that
needs a redo, not the approach.

**Update, 2026-08-07 midday — closed both, a third attempt (#112) also
needs changes, and the actual blocker has a name now.** You closed #106
and #108 yourself. A third PR, #112, reopened the same `slier-ops` branch
with one new commit — but it didn't fix the three root issues above, and
introduced a new build break on top (`COPY .../CuraEngine
/app/bin/CuraEngineBash` — but `patchelf` right below it still targets
the old `/app/bin/CuraEngine` path, which no longer exists, so the image
can't build). Also REQUEST CHANGES.

**More importantly — found the real reason this wiring keeps being hard,
and it's not a bug**: `profiles.py`'s `resolve_printer_profile()`
currently only resolves **one hardcoded default definition per printer
*family*** (`FAMILY_DEFAULTS["Julia"] → "julia_200.def.json"`), not per
real `Machine`/variant — and `validate_printer_id()`'s normalization map
only accepts bare family names ("julia", "dragon", "snowflake", ...),
not variant IDs like `"julia_basic"` or `"julia_extended"`. Wiring this
into the live `/analyze` path today — even with all three bugs fixed —
would silently collapse every distinctly-priced machine down to
whichever file happens to be each family's hardcoded default (real
per-variant files DO exist under `resources/profiles/Julia/Definition/`
— `julia_extended.def.json`, `julia_plus.def.json`, etc. — the function
just has no way to select one). This is your own B0.5/B0.6 question,
now confirmed as the actual blocker rather than a nice-to-have: which
Fracktory-5 printer maps to which of our variant names, and does
`resolve_printer_profile()` need a variant-selection mode before any
real cutover. **Needs Pavan's call before the next wiring attempt** —
not a reason to stop, just the right order: resolve the catalog question
first, then wire, rather than wiring against defaults that don't match
what a customer or internal quote-builder actually selected.

**Rescued and merged separately, so the next attempt has less to fight**:
**#113** (merged) copies `resources/` and your five new modules into the
actual built Docker image — additive only, zero change to `main.py` or
the live search path, verified live end-to-end. Your next branch can
build straight off current `main` and the new modules will already be
inside the container to test against, without a manual `docker cp` step.

**Update, 2026-08-07 afternoon — #112 (same branch, two more commits):
real, substantial progress, still not mergeable, but close.**
- ✅ **Bin-test duplication — fully fixed.** Downloads/extracts the
  CuraEngine AppImage during the Docker build instead of vendoring it in
  git — better than just deleting `bin-test/`, actually removes the
  whole failure class. `.gitignore` updated to match.
- ✅ **Undefined `material` crash — fully fixed.**
- ✅ **New, genuinely good: `def_json_resolver.py`** — a proper
  general-purpose fix for the exact bug class `roofing_layer_count`
  exposed (my fix in #103 was a narrow one-field patch; this flattens
  the whole inheritance chain in Python, which is the more correct fix
  for CuraEngine's headless-loader setting-drop behavior). Worth keeping
  regardless of what happens with the rest of this PR.
- ❌ **`profiles/{definitions,extruders,materials,quality}` is still
  deleted**, and `main.py`'s `printerId` default is now fully wired to
  `resolve_printer_profile()` (changed from `"julia_basic"` to
  `"Julia"`) — no longer just unwired risk, this is now live behavior if
  merged. **Tested directly against the built image**: a request with no
  `printerId` (matches real customer traffic) resolves fine to
  `julia_200.def.json`; a request with `printerId=julia_basic` (**the
  current live default, used everywhere in this codebase today**)
  returns a raw **500** (`ValueError: Invalid Printer_id`, uncaught).
  This is no longer a theoretical risk — it's a reproduced break. Also:
  that `ValueError` should be caught and turned into a 400, not leak as
  a 500, independent of the bigger question.

Genuinely close — the remaining blocker is still the B0.5/B0.6
printer-catalog decision (or, short of that, a compatibility path in
`main.py` for the machine IDs actually in use today, like
`julia_basic`), not more bug-fixing.

Original review: PR #87 ("Slicer ops," `slicer-ops` branch) — **not
mergeable, REQUEST CHANGES.** `main.py` imports a function
(`slice_object`) that no longer exists anywhere in the rewritten
`slicer.py`, so the service crash-loops before it ever binds its port.
Past that, a second guaranteed crash in `/analyze` (undefined variable),
a core function whose body doesn't match its own signature, a missing
`CURA_ENGINE_SEARCH_PATH` entry, and the real vendored `.xml.fdm_material`
library deleted with no data-file replacement (the hardcoded dict
standing in for it had already drifted — ABS density 1.10→1.05 g/cm³,
~4.5% off). Full findings with file:line evidence are in the PR's review
comments.

**The actual decision, made explicitly rather than either merging blind
or leaving it idle**: separated three questions — (1) is the new
architecture sound? Yes — the modules are individually well-tested
(`nozzle_selector.py` 35/35, `cura_command.py` 17/18, `extruders.py`
16/16, `profiles.py` 8/8). (2) Is it safe to ship now? No — the deleted
material-physics data can't be safely reconstructed without your real
datasheets, and nothing had been verified against the actual CuraEngine
binary. (3) Should the good parts be preserved? Yes. **Executed**: PR #97
(merged) restored the real vendored `profiles/{definitions,extruders,
materials,quality}` tree (never deleted), landed your five new modules +
their resources data as **additive, unwired** code — `main.py`/`slicer.py`
untouched, live pipeline unaffected — and ran a **real, live verification**
against the actual running CuraEngine 5.5.0 (the Docker container, not
simulated): confirmed the `CURA_ENGINE_SEARCH_PATH` gap is real and
fixable in one line, then found a **second, independent blocker** even
after that fix — `roofing_layer_count`'s `"value"` formula in
`base_fracktal_printer.def.json` still doesn't resolve
("Trying to retrieve setting with no value given") despite being
correctly declared, root cause not yet found. Both are now documented
with exact reproduction steps in PR #97 instead of just suspected.

**What's still yours to do**: the actual integration — wire `main.py`/
`slicer.py` to call the new modules for real, then resolve the
`roofing_layer_count` gap (the new lead from the live verification above)
before any real cutover. The restructuring and per-material/per-nozzle
resolution work itself doesn't need a redo. Happy to pair on the wiring
specifically if useful.

**✅ Resolved, 2026-08-08 — see "Reeban's PR #112 fixed and merged" above.**
The B0.5/B0.6 catalog decision got made (with Pavan's explicit sign-off on
"staff-level" judgment calls): `julia_basic` retired as the default
printerId in favor of `julia_250` (confirmed via real Fracktory-5.9 data —
`julia_basic` never had an upstream counterpart at all), real
`julia_250`/`volterra_300_alf`/`twin_dragon_600` machine rows seeded with
real build volumes/temps, and `resolve_printer_profile()`'s per-model gap
(item 1 below) is now fixed on the merged branch — every real Machine
catalog id resolves to its own real `.def.json`, not a family default.
Item 1 below is kept for its historical material-list questions (still
open — #2 in that item, the `abs+`/`cf-abs`/etc. material coverage
question, was not part of this pass), but the printer-catalog blocker
itself is closed.

1. **Vendored data reconciliation against Fracktory-5** (`B0.5/B0.6`,
   backend). Reconcile our vendored printer/material data against the real
   `Fracktory-5` source repo. Read `.claude/skills/slicer-service/SKILL.md`
   first — it has the exact candidate files/names already researched. Two
   concrete decisions to bring back for Pavan to confirm, don't just pick
   one silently: (1) `julia_basic` has no direct upstream match —
   `julia_250` looks right for the basic tier, `volterra_300_alf` for the
   heated-chamber/engineering-material tier; replace our placeholder
   outright or add the real rows alongside it? (2) material list mismatch
   both ways — we carry `fracktal_aquatek-bvoh` where they have
   `fracktal_bvoh`, plus an untracked `fracktal_cpe` on our side; they
   carry `abs+`/`cf-abs`/`cf-pc`/`cf-petg`/`peek`/`plapluss`/`ultem9085`
   that we don't have at all — which of those are we actually planning to
   support?

   **Fold this in, same investigation**: H1's 2026-08-04 side-by-side (see
   above) found our app consistently overestimates print time 1.3×–3.06×
   vs. the real Fracktory app on the exact same STL files, worse on
   smaller parts — mass matched fine, only time is wrong. Two candidate
   causes were tested live and ruled out (`cool_min_layer_time`,
   `retraction_combing` — identical either way). This needs a `-v`
   verbose-output diff between both engines for one matched config
   (dump every resolved setting from each, diff line-by-line) to actually
   find the divergent setting(s) — same rigor as H1's own investigation.
   It's the same "our defs vs. the real ones" comparison work either way,
   so do it as part of this same pass.

2. **Real per-variant quality profiles** (`B4`, backend → `P2-5`). Author
   real quality profiles: `julia_250`/`volterra_300_alf` need
   `base_fracktal_printer`'s 7 global quality tiers vendored in (not yet
   copied — currently borrowing another variant's speeds, see CLAUDE.md
   backlog #20). Naming is already decided, don't relitigate it:
   `Normal`/`High`/`Ultra`, unchanged across every quality dir checked. Also
   fold in the `profiles/quality/` not-actually-read gap (real per-
   material/per-nozzle-size quality profiles exist but are never read —
   only the generic global quality file applies; documented in
   `.claude/skills/slicer-service/SKILL.md`) — same area, same PR.
   *(The G-code `;TYPE:SKIRT` misattribution bug once flagged here is
   already fixed, PR #62 — nothing to do.)*

3. **Machine-fit analyzer + split plan, backend/service half** (`C1` →
   `P3-6`/`P2-9`). Fully unblocked now that H2 landed — build directly, no
   "wait for schema" caveat. Add the additive schema fields (`slicerId`/
   `bedMarginMm`/`qualityDirName`/`heatedChamber`/`maxNozzleTempC` on
   `Machine`, `slicerMaterialKey` on `Material`), then a 6-permutation
   bbox-fit service reusing the algorithm `apps/dfm`'s `build_volume.py`
   already has (it's a separate repo now, so reimplement rather than
   import — see `.claude/skills/slicer-pricing-architecture/SKILL.md`),
   and the split-plan ceil-division into segments/seams for parts too big
   for any single machine. Aniket owns the frontend half of this same
   ticket (DFM auto-orient UX) — no shared blocker between your halves,
   coordinate only on the schema field names.

4. **Seed real per-material DFM thresholds** (`F3.4`). Blocked on Pavan
   supplying real shop calibration numbers — build the admin-entry
   plumbing now against placeholder values so it's ready to receive them
   the moment he has them; don't fabricate numbers yourself in the
   meantime.

---

## 👤 Sandhanam (@SandhanamK)

**P1-1 + P1-3 — PR #110, re-reviewed 2026-08-08. All 5 original issues
are genuinely fixed** — migration file committed and reconciled against
the live DB, DFM threshold is 30 everywhere now, CRIT-8 and CRIT-9 both
closed with real ownership checks, stray debug files removed. Also real,
unprompted bonus work: 4 new material profiles (PA6/PEEK/ULTEM/
ULTEM-9085 — closes your own D2 gap) and full `MachineMaterial` CRUD +
a new `AdminMachineMaterials.tsx` page (closes your own C2 gap). Good
work — genuinely thorough.

**But a bigger, new issue turned up underneath, in the same push that
triggered the DB reset incident**: `/pricing/calculate`'s entire request
contract got rewritten (`{geometry, slicer, config}` →
`{uploadedFileId, config, dfmMeasurements}`, server does its own slice +
DFM pass now, returns a `quoteLineId`). Genuinely the right direction —
real server-authoritative pricing, matches P1-1's actual goal, and the
frontend was updated to match, not a half-finished oversight. Three real
problems in it though:
1. The part now gets sliced twice — frontend still slices directly for
   the live preview, then `/calculate` does its own independent re-slice
   server-side. The visible preview no longer determines the price.
2. The server-side re-slice sends `resolved_machine["name"]` straight
   through as `printerId` — but the still-live `profiles/definitions/`
   tree only has old-naming files. The new real machine names ("Julia
   250", "Volterra 300 ALF") don't match anything there, so those two
   would 500 on the slicer call.
3. The customer's applied DFM orientation never reaches the new
   `calculatePrice()` call at all, even though `JobConfig` now has
   rotation fields ready for it — silently reintroduces the
   "orientation never reaches the real price" bug from earlier this
   week, in a new form.

Full detail + a suggested resolution (stop double-slicing — let the
backend's one slice be authoritative, which also makes the
orientation-drop problem disappear structurally, not just patch around
it) is on the PR. This is the biggest, most important thing open right
now — worth a real conversation, not another silent pass. §4 (blocked on
Pavan regardless) and §5 (not launch-blocking) stay deprioritized. §3
(DfmRule/charges wiring) — you've actually already started this
(`evaluate_dfm_policy` wiring is in the same PR) — keep going once the
slicing-contract question above is resolved.

**Everything below this is yours, in the order it was before.** §1 is a
10-minute check-in, do it first. §2 is done (see below). Everything else
here is independent.

1. **Check in on the `backend` branch** (`E1.3`). Quick, ~10-minute
   conversation, not new engineering: ask the `backend` branch's author
   whether its `pricing_configurations` table is still relevant now that
   H2 has landed the `Machine`/`MachineMaterial`/`processId` schema — it
   may be entirely superseded, in which case the task is just closing it
   out, not reconciling it.

2. [x] **Slice-result cache, backend half — done, PR #85 (merged 2026-08-06).**
   `SliceCache` Prisma table + `POST /api/slicer/analyze` proxy route,
   cache key = sha256(file hash + sorted config JSON), skip re-invoking
   CuraEngine on an exact repeat; cache-write failure doesn't fail the
   request. **Two real bugs found in review and fixed before merge**: the
   new `/backtest` endpoint (same PR, Task D2) built `resolvedMaterial`
   from a raw `model_dump()` instead of the renamed keys
   `calculate_price()` actually reads (`ratePerGram`, not `pricePerGram`),
   and sent the machine dict as `resolvedPrinter` instead of
   `resolvedMachine` — both silently fell back to hardcoded defaults
   instead of the real order's material/machine economics, no error
   anywhere. Also: `schema.prisma`'s `SliceCache` model had no migration
   file (applied directly to the shared dev DB, same pattern as the H2
   incident) — added the missing migration, marked applied against the
   already-matching live table. Naveen's frontend half (`B1`/`B3`) is
   also done — see his section.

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

**P1-6 · Quote lifecycle end-to-end — ✅ done, merged 2026-08-08 (PR
#117, third attempt).** #101 → #111 → #117: both remaining issues from
#111's review are genuinely fixed this time — the ownership check
correctly resolves through `Customer.userId` (not comparing `Customer.id`
to `User.id` directly), and the test suite is real `unittest`, not the
broken `pytest`/`_generate_mock_jwt` setup. One more bug found and fixed
live during verification (pushed directly to the PR branch, not sent
back for another round): `QuoteStatus.test.tsx` mocked
`'../lib/api-client'`, a module that doesn't exist in this codebase —
failed `tsc -b` outright. Fixed by mocking `axios.create()` itself via
`vi.hoisted()`. Verified: 81/81 backend tests against the real DB,
`tsc -b` clean, 21/21 frontend tests. #101 and #111 closed as superseded.
Nothing queued behind this — good work getting it fully closed out.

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

2. [x] **DFM "optimize orientation" UX, frontend half — done, PR #89
   (merged 2026-08-06, re-extracted from the earlier #86).** Recommendation
   card (`[X°, Y°, Z°]`), Apply/Reset, and an Auto/Manual mode toggle in
   `InlinePartCard.tsx`; `orientationUtils.ts` (new) resolves/validates
   DFM's recommendation (rejects NaN/Infinity/all-zero) and computes
   initial state per mode. **The product-decision question below was
   answered by shipping both options, defaulting to manual** —
   `DEFAULT_ORIENTATION_MODE = 'manual'` (explicit opt-in via "Apply
   Recommendation"), with a live toggle to 'auto' (applies on arrival) if
   a customer wants it. **Flagging, not asserting**: this was an
   engineering default chosen inside the PR, not a confirmed sign-off from
   Pavan the way the DFM-gate threshold decision was — worth a quick
   confirm that "default to manual, toggle to auto" is really the intended
   product behavior, since nothing in this repo's history shows that
   question was put to him directly. One real bug fixed in review before
   merge: the original test file (`C1DFMOrientation.test.ts`) had zero
   real `describe`/`it` blocks despite a "100% pass" claim — a plain
   function that was never invoked, so nothing executed under `vitest
   run`. Fixed (you landed your own version of the fix, `ef2aaa82`,
   before mine merged — kept yours). Reeban's backend/service half of this
   same ticket (machine-fit + split plan) is separate, still open — see
   his section.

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

**P1-8 — ✅ merged (PR #107).** 9/9 new `test_routes_integration.py`
tests, `tsc -b` clean, 19/19 existing frontend tests green, Playwright
E2E smoke suite added. Nothing further needed.

**P1-7 — ✅ merged (PR #109), afternoon 2026-08-07.** First pass had one
real issue: `store_file()` caught a Supabase upload exception and
silently fell through to local (ephemeral) disk, returning success
either way — which would have quietly reintroduced the exact "uploads
vanish on Railway redeploy" bug this ticket exists to close. **You fixed
it same-day**, exactly as flagged: `store_file()` now returns
`(False, error)` on a Supabase failure instead of degrading silently,
with a new test (`test_supabase_upload_failure_fails_loudly`) pinning
the behavior, plus `apps/frontend/test-results/.last-run.json` untracked
and `test-results/` added to `.gitignore`. Re-verified live in a fresh
worktree before merging: 5/5 new tests, 80/80 across the full backend
suite. Both P1-8 and P1-7 are done — nothing else queued behind these
right now.

1. [x] **Frontend test foundation** (`E4` → `P1-8`). Done — Vitest + RTL
   set up, real tests covering the money path.

2. [x] **Slice-result cache, frontend half — done, PR #90 (merged
   2026-08-06).** "Cached Slice" vs. "Measured (Slice)" badge in
   `InlinePartCard.tsx`'s slicer-estimate panel and the price card,
   driven by `SlicerAnalysisResult.cached` from Sandhanam's backend proxy.

3. [x] **Persist DFM auto-orient through to the real slice** (`B3`) —
   done, same PR #90. **One real conflict surfaced merging this against
   Aniket's PR #89 (also merged today, touching the same rotation code)
   — resolved in favor of #89's version, not this one.** This PR's
   payload used `gatedRotationDeg`, which (as of #89) also includes DFM's
   *passive* recommendation whenever an improving rotation exists, even
   before the customer has explicitly applied it in manual mode. Using
   that for the real pricing-determining slice call would have silently
   re-sent a rotation the customer never consented to. Fixed to use
   `appliedOrientation` (real, user-driven only) for the actual slice
   call; `gatedRotationDeg` stays exactly as this PR had it for the
   `ModelThumbnail`/`ModelViewer` display previews, which are correctly
   meant to show the recommendation either way.

**Also today, unplanned**: filed and got a same-day diagnosis on **#91**
(`[Bug] 500 across backend DB routes, WinError 4551`) — a Windows
Application Control policy blocking `prisma-client-py`'s unsigned
query-engine binary on your machine specifically (not reproducing here,
not a repo bug). Fix is machine-side (allowlist the binary path, or
WSL2) — written up in `README.md`'s troubleshooting section, PR #93.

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

---

## Suggested schedule

All 🚨 CRIT items are done. The Week 1–3 chain below (Aniket's walkthrough
→ Sandhanam's slice-cache backend → Naveen's slice-cache frontend →
Naveen's DFM-orient-to-slice) **completed in full as of 2026-08-06** —
PRs #85, #88, #89, #90 — and Phase 1 (the launch gate) is staffed for the
first time the same day. This table now tracks that staffing, not the
2026-08-01 kickoff anymore.

| Week | Tasks |
|---|---|
| 1 | Aniket: journey walkthrough ✅ · Reeban: vendored-data reconciliation + quality profiles — attempted (PR #87), not mergeable, needs rework · Naveen: test foundation ✅ · Sandhanam: backend-branch check-in |
| 2 | Sandhanam: slice-cache backend half ✅ (PR #85) · Naveen: slice-cache frontend half ✅ (PR #90) |
| 3 | Naveen: DFM-orient-to-slice ✅ (PR #90, resolved a real conflict against Aniket's PR #89) |
| — | Pavan (H1/H2) — both done 2026-08-04 |
| **now (Wave 1)** | **Sandhanam: P1-1+P1-3** — PR #110 open, REQUEST CHANGES (5 issues, see his section) · **Aniket: P1-6** — PR #111 open, REQUEST CHANGES (2 issues, see his section) · **Naveen: P1-8 ✅ merged (PR #107) and P1-7 ✅ merged (PR #109)** — both done · **Reeban**: real integration work rescued into merged **PR #113**; the actual wiring is blocked on a printer-catalog decision from Pavan (B0.5/B0.6), not a bug — see his section |
| **next (Wave 2, queued)** | P1-4 (payments — needs P1-1 landed first; Razorpay KYC application is a separate, immediate action for Pavan, not gated on any of this) · P1-5 (notifications) · P1-2 (sessions/auth) · Sandhanam's §3–7 once P1-1/P1-3 clear · CRIT-8/9/10/11 (unauthenticated/unscoped order endpoints, found 2026-08-06, still open) |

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
