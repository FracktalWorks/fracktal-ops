# Fracktal OPS — Team Task Breakdown

**Status:** pending-only tactical board. Restructured 2026-08-10,
reconciled against real code/deploy state 2026-08-20, **reorganized
2026-08-20 (evening) around per-person clarity** now that agent-crew wave
1 closed out a large batch of open items — the per-person section below
is now the authoritative "what's open" view; everything else in this
doc is supporting detail/evidence. **All resolved-item history lives in
`docs/PROGRESS.md`, not here** — if you want to know what already
shipped or why a decision was made, go there.

**Rule for every task:** done = subtasks checked + tests green (`unittest`
/ `tsc`) + verified live on the running stack + PR reviewed by one
teammate.

**Team**: Pavan, Sandhanam (@SandhanamK), Reeban (@ReebanAustrive),
Aniket (@aniketmukherjee-jpg), Naveen (@Naveenthesparrow).

---

## ✅ FIXED, 2026-08-27 — every anonymous customer session was 401ing on reference data

Found while reviewing `docs/BACKEND-CACHING-ARCHITECTURE.md`'s audit,
confirmed live via direct unauthenticated `curl`: `api.ts`'s
`fetchMaterialsApi`/`fetchMachinesApi`/`fetchProcessesApi` all called the
staff-gated `/admin/...` routes, not the genuinely public ones —
`/api/admin/materials/` returned 401 with no auth, `/api/materials/`
(the real public route, already built, just never wired to) returned
200. `machines.py`/`processes.py` have no public route at all
(deliberate — would otherwise leak `costPerHour`). Since
`useAllReferenceData()`'s `isError` is the OR of all five reference
queries, every anonymous customer session had `isError: true`
permanently, which — combined with this session's earlier
`CustomerHomePage.tsx`/`CheckoutPage.tsx` migration to
`useAllReferenceData()` — meant `configsLoaded` likely never became
`true` for a real customer visiting the site. **Fixed**: `fetchMaterialsApi`
now calls the real `/materials/` route; `useMachinesQuery`/
`useProcessesQuery` are now `enabled: isStaff` (neither is actually
customer-facing — machine selection is server-side-only, `processes` is
an unused prop in `InlinePartCard.tsx`). Verified live and via
`tsc -b`/45 frontend tests. Commit `53ce81d7`.

**Open question, not yet answered**: how long was this broken, and did
it predate this session? The old `adminStore.fetchConfigurations()` path
(replaced earlier this session) called the exact same wrong `/admin/...`
endpoints, so this looks pre-existing, not something introduced today —
but nobody has confirmed exactly when, or whether it explains any of the
"why didn't a customer complain about an empty material list" gap in
past QA passes. Worth a deliberate look, not urgent to resolve today.

---

## ✅ DECIDED, 2026-08-26 — `slicer-service` + `dfm` move to GCP Cloud Run

Was an open decision (Render Standard $50-75/mo vs. GCP Cloud Run) —
**finalized 2026-08-26: Cloud Run.** Full comparison in
`docs/RENDER-VS-GCP-COMPARISON.md`. `frontend` (Cloudflare Pages) and
`backend` (Render) are explicitly staying where they are — neither has
crash history, no reason to add migration risk to either.

**Why**: `slicer-service` and `dfm` both genuinely OOM-crashed on
Render's free 512MB tier on 2026-08-19. Cloud Run's free tier plausibly
covers current test-mode traffic at ~$0/mo vs. Render Standard's $50/mo
flat, and its configurable per-instance memory (vs. Render's fixed 2GB)
directly targets the actual crash mechanism, not just a bigger version
of the same ceiling. Client-side rendering was researched and rejected
as an alternative first (`docs/CLIENT-SIDE-RENDERING-RESEARCH.md` —
pricing must stay server-authoritative; separately, decimating geometry
to go faster distorts DFM's real checks regardless of where it runs, see
`docs/SCALING-AND-COMPLEXITY-ANALYSIS.md`'s 2026-08-25 correction) — the
fix was always going to be server capacity, and Cloud Run is the cheaper
way to get it.

**Migration DONE, 2026-08-27.** Full record in `docs/GCP-CLOUD-RUN-DEPLOY.md`
(mirrors `docs/RENDER-DEPLOY.md`'s structure) and `docs/GCP-CLOUD-RUN-COST-ANALYSIS.md`.
Both services live on Cloud Run (`asia-south1`), `backend`'s
`SLICER_SERVICE_URL`/`DFM_SERVICE_URL` repointed and verified end-to-end
(real slice + DFM results flowing through the deployed stack, confirmed
against both a synthetic stress case and a real 112K-triangle Stanford
Bunny), the two old Render services (`fracktal-slicer-service`,
`fracktal-dfm`) suspended (not deleted — instant rollback path if
needed). A real $5/mo spend guard is built and active: a Cloud Billing
Budget (₹450) → Pub/Sub → Cloud Function that auto-disables billing at
90% of cap, plus `--max-instances=2` on both services as an immediate,
no-lag burn-rate bound. **One real finding from testing**:
`slicer-service` hit Cloud Run's 180s request timeout (504, not an OOM)
on a synthetic all-overhang support-heavy geometry — a genuinely new,
separate risk from the OOM this migration fixed, not yet resolved (see
the triangle-ceiling item below). Razorpay test-mode key signup and
Mailtrap SMTP signup remain separate, founder-access-gated items —
**Pavan is handling those two directly**.

- [ ] **New, 2026-08-27 — read `docs/COMPUTE-SCALING-ARCHITECTURE.md`
  before scaling either Cloud Run service up.** Founder asked what it
  takes to handle 50-100 concurrent users bulk-uploading mid-to-large
  STLs. Audit found the real bottleneck is `apps/backend` itself, not
  Cloud Run: `upload.py` already accepts up to 50 files/request and fans
  every one out **unthrottled** via `asyncio.gather` (one file = one
  concurrent slicer + one concurrent dfm call), while `backend` still
  runs single-instance on Render's **Free 512MB tier** and reads each
  file's full bytes into memory before forwarding them anywhere — that
  saturates around single-digit concurrent requests, well before either
  Cloud Run service is stressed. Proposal: async ingestion (backend
  returns 202 immediately) + a Cloud Tasks queue in front of
  `slicer-service`/`dfm` (native per-queue dispatch-rate caps double as
  the "concurrency-limit guard" already flagged below as deferred), plus
  the triangle-ceiling/byte-bounded-cache-eviction guardrails this doc
  already calls out. Also reconciles the tension with the $5 GCP
  spend-guard — even a modest real-traffic scenario needs it resized.
  Proposal-stage only, nothing built yet — needs founder sign-off before
  any of it (including the `backend` Render tier bump, the cheapest/
  highest-leverage single fix found) gets built.

**Still needed regardless of the platform** — the tier decision was
never the whole fix:
A full-stack complexity audit (`docs/SCALING-AND-COMPLEXITY-ANALYSIS.md`)
found neither DFM nor slicer-service caps triangle count before doing
expensive work — only the 50MB byte cap exists. A legitimate (not
adversarial) 50MB STL is plausibly ~1,000,000 triangles, which can
plausibly consume several hundred MB to low-single-digit GB **per
request** once DFM's derived structures (face adjacency, ray-cast BVH)
are populated — this is G-3's original prediction, confirmed still
unmitigated by anything shipped this session. Worse: DFM's analysis
cache is bounded by **entry count (50), not bytes** — several
large-but-legitimate uploads landing within its 15-minute window can
push cumulative memory past 2GB even without any single request being
pathological. **Whichever tier gets chosen, a triangle-count ceiling
(reject/flag above N triangles, NOT silently decimate-then-score — see
`docs/SCALING-AND-COMPLEXITY-ANALYSIS.md`'s 2026-08-25 correction on
why decimating before DFM's real checks run distorts the result exactly
like running them on a spoofed geometry would, wherever the decimation
happens) or a byte-bounded cache eviction policy is still needed** —
this was always G-3's own prescription, and moving to Cloud Run doesn't
close it — more headroom per request just makes the wall further away,
not gone. Also found: `RLIMIT_AS` (the
350MB memory cap added 2026-08-24) protects only the forked CuraEngine
child process, not the Python/uvicorn parent loading the mesh — a large
mesh can OOM the container inside Python before CuraEngine ever runs.
Narrower, cheaper fix than the full ceiling — worth doing regardless.

---

## ✅ FIXED, 2026-08-28 — customer/internal DFM+quoting bugs found via live testing

Founder drove the actual deployed customer + internal portals directly
(not just tests) and surfaced four real, concrete issues:

- **DFM score gate below 30 hard-erred instead of degrading gracefully.**
  `pricing.py` raised a bare `HTTPException(400)` when `dfm_score <
  DFM_MIN_SCORE`, so the customer saw only a red error string — no price,
  no info — while a score ≥30 with a `dfm_policy.py` rule violation
  (e.g. `consult`) already returned a full priced response with `Confirm`
  disabled and `Get Help` promoted. Git history showed the hard gate
  predates `dfm_policy.py`'s verdict system by 10 days and was never
  migrated onto it once that system existed — a leftover, not a
  deliberate choice. **Fixed**: a sub-30 score now forces
  `dfmVerdict="block"` through the same policy path instead of erroring,
  so it gets the same graceful treatment. Commit `066410ab`, 111/111
  backend tests.
- **`InternalQuoteBuilder.tsx`'s re-analyze sent the material's display
  name, not its slicer key** (`"PLA (PLA)"` instead of `"pla"` — the
  disambiguation suffix `seed_catalog.py` adds when a vendor XML
  `<material>` tag collapses onto a shared name), 500ing every re-analyze
  for any material needing disambiguation. Commit `7aa1908b`.
- **`Get Help` never populated the customer's email** even when they
  were logged in — one import away from being wired, just missed.
  Fixed for authenticated customers (commit `911ed12c`). **Still open,
  genuine product decision**: a true anonymous guest still has no
  contact info anywhere in client state to send — block Get Help until
  they enter one, let it through with a caveat, or add a small inline
  email field right in that flow. Needs Pavan's call on how much
  friction belongs at that moment.
- **Multi-part projects looked ungrouped on `InternalQuotesList.tsx`.**
  Traced the data model directly — grouping was never actually lost
  (every line item from one project correctly shares `projectId`, the
  backend already returns it) — the list page just never displayed the
  link. Fixed: added a "From" column; also caught `order.id` missing
  from the page's own type entirely, which would have made that link
  route to a broken URL. Commit `712f9d6d`.
- **Real schema gap found, not fixed (needs a migration)**: opening a
  `?projectId=X` quote always re-runs a fresh slice+DFM analysis, unlike
  the `?orderId=X` path (fixed 2026-08-19) which correctly reuses the
  customer's stored slice. Root cause: `ProjectItem` has no
  `slicerJson`/`configJson`/`dfmAnalysisJson` snapshot fields the way
  `QuoteLineItem` does — there's genuinely nothing richer to fall back
  to today. Real, scoped ticket: extend `ProjectItem` to match, populate
  it when a Get Help project is created, give the project-loading path
  the same `hasRealSlice` short-circuit the order path already has.

Also flagged, not yet actionable: `apps/dfm` returned a 413 on a real
upload that didn't look like its own clean JSON error response — likely
something in front of it (a platform/proxy body-size cap) intercepting
before FastAPI's handler runs. Can't fix from the repo alone; revisit if/
when `backend` ever also moves off Render.

---

## ✅ FIXED, 2026-08-28 (later same day) — latency pass + a same-day regression

Founder asked to reduce backend response latency under concurrent/moderate
load. First concrete step:

- **In-process reference-data cache** (`app/services/reference_cache.py`,
  commit `9f7dceda`) — TTL(60s)+invalidate() cache for `Material`/
  `Machine`/`Process`/`PrecisionOption`/`InfillOption`/`MachineMaterial`/
  `ParameterSet`, mirroring `config.py`'s existing pattern. Cuts 5-7 DB
  round trips off every `/pricing/calculate` call plus the public
  `infill`/`precision` GETs; all 21 admin write endpoints across
  `materials.py`/`machines.py`/`processes.py`/`infill.py`/`precision.py`/
  `engine_config.py` invalidate the relevant key on write. Deliberately
  left `machine_selection.py` uncached after routing it through the cache
  broke `test_machine_selection.py`'s dependency-injected mocking design
  for a smaller win (one query/request there, not repeated) — reverted.
  Deliberately did not cache `materials.py`'s public GET (mutates fetched
  rows in place per-request; would corrupt a shared cached object).
- **Same-day regression, found and fixed within the hour**: right after
  deploying the cache, live verification (`POST /pricing/calculate` with
  `materialId: "PLA"`) started 400ing with "Unknown material 'PLA'" on
  every call, even though `/api/materials/` showed PLA active. Root
  cause was **not the cache** — a material row's `name` was literally
  `"PLA "` (trailing space, edited earlier the same day), so
  `resolve_by_id_or_label`'s exact case-insensitive match failed while
  UUID-based lookups still worked (confirmed by testing both). Same bug
  existed on `"ABS "`. Fixed in `resolve.py` (commit `fead9af8`): both
  sides of the comparison are now `.strip()`ped, so stray whitespace in
  any label can't silently break resolution again, for any of the five
  callers (material/machine/process/precision/ParameterSet) that share
  this helper. Verified live: `materialId: "PLA"` now returns 200 with
  the same price as the UUID-based call. 111/111 backend tests green.
  **Still open, cosmetic only**: the `"PLA "`/`"ABS "` rows themselves
  still have the trailing space in the DB (shows in admin dropdowns) —
  matching works regardless now, but worth a quick admin-panel rename
  when convenient.
- **Not yet done, flagged not built**: `docs/COMPUTE-SCALING-ARCHITECTURE.md`'s
  two safe, no-new-cost Cloud Run tuning items — `--concurrency=2` for
  `slicer-service`/`--concurrency=4` for `dfm` (down from the live
  default of 80) and `--min-instances=1` on both to remove cold-start
  tax. Render backend tier upgrade and the async-ingestion/queue redesign
  remain explicitly gated on Pavan's budget sign-off, not silently built.

---

## ✅ FIXED, 2026-08-29 — quote price lock + real payment flow for accepted quotes

Founder-driven deep audit (5 parallel investigations: latency, User/
Customer identity, pricing-breakdown consistency, order/payment
lifecycle, full codebase/docs staleness) surfaced two real money/trust
risks, verified directly against live code (not just agent-reported)
before fixing:

- **A sent quote's price could be silently changed with no lock, no
  version, no re-notify.** `PATCH /api/quotes/{id}` let staff edit
  `calculatedPrice` and every cost field at any status, including after
  the customer had already been emailed the quote —
  `create_order_from_quote_lines` reads `calculatedPrice` live at accept
  time. **Fixed**, commit `7b94d9d3`: editing a price-affecting field
  while "sent" now reverts the line to "draft" (blocks any pending
  accept via `/status`'s existing `item.status != "sent"` guard until
  staff explicitly re-sends); editing one after "accepted" is rejected
  outright (409) — the Order already has its own frozen price snapshot
  by then, so a further edit could only produce a confusing mismatch,
  not a real correction. 3 new tests against the real DB.
- **No way for a customer to pay for an accepted quote.** Accepting a
  quote created an Order at "confirmed" with no payment step —
  `QuoteDetailPage.tsx` showed only a dead "our team will contact you"
  message, while the working Razorpay integration (webhook, signature
  verification, order-status update) was only reachable from the
  unrelated cart/checkout flow. **Fixed**, commit `82b97333`: quote
  acceptance now creates the order at `pending_payment` via Razorpay
  (mirroring checkout's card/upi branch), and `QuoteDetailPage.tsx` has
  a real Pay button reusing checkout's payment-intent + Checkout.js +
  poll-for-paid flow (extracted to `lib/razorpay.ts` so both pages
  share one implementation). Also fixed a side effect this exposed:
  `create_order_from_quote_lines`'s "reuse an open order for this
  project" lookup was hardcoded to match status `"confirmed"`
  specifically — would have silently stopped merging a multi-part
  project's quote lines into one order once acceptance stopped creating
  `"confirmed"` orders. Now matches whatever `initial_status` the
  caller actually asked for.

131 backend tests (3 new) + 49 frontend tests green, `tsc -b` clean.
Deployed live (Render + Cloudflare Pages, bundle `index-Qlo1nczl.js`).

**Real, unresolved findings from the same audit, not yet actioned —
Pavan's call needed on each:**
- **User/Customer identity model.** Every signup creates only a `User`
  row (role defaults `"customer"`); a `Customer` row is created only at
  checkout, matched to nothing but a raw email string — no FK exists
  between them (deliberately removed 2026-08-18). Most signups never
  buy, so `users` naturally dwarfs `customers`; worse, 6 separate places
  across `auth.py`/`customer.py`/`quotes.py` decide "is this the same
  person" via an inconsistent, unnormalized email-string comparison —
  the exact bug class (whitespace/case) already hit once today in the
  PLA material bug. Three options, all needing a product call: re-add a
  nullable `Customer.userId` FK populated at checkout, collapse the two
  models into one, or add a normalized identity-resolution layer.
- **Internal quote builder wastes compute and can silently diverge from
  what the customer saw.** Opening a `?projectId=X` quote unconditionally
  re-slices + re-runs DFM for every part (`InternalQuoteBuilder.tsx:339`)
  instead of reusing the customer's already-computed estimate, because
  `ProjectItem` has no `slicerJson`/`configJson`/`dfmAnalysisJson`
  snapshot fields the way `QuoteLineItem` does (same gap the 2026-08-28
  entry above already flagged). Real cost is mostly latency (5-16s/part
  on cold Cloud Run) but the real risk is a re-slice matching a
  different material/producing a different number than what the
  customer's own estimate showed, with nothing surfacing the mismatch.
- **Email OTP signup verification — requested, but blocked on a
  prerequisite.** Confirmed via Render's actual production env vars: no
  SMTP is configured anywhere. Every "send quote"/"send to production"
  email today silently no-ops to a log line, not an inbox. Real SMTP
  (Mailtrap or a real provider) needs to land before OTP can do
  anything at all.
- [x] ~~Two safe, no-cost Cloud Run tuning changes~~ — **applied
  2026-09-01** after a real production incident made the need concrete:
  customer uploads (`wieloryb.stl`, a quantum-wavefunction model, a
  pencil holder) were failing with 504s in bursts, tripping the slicer
  circuit breaker. Root cause found: `slicer-service` was running
  `--concurrency=160` (not even the Cloud Run default of 80 — set even
  higher at some point) on 2 vCPU — CuraEngine is a CPU-bound native
  subprocess, so concurrent uploads meant every simultaneous slice
  starved for CPU, turning normal slices into 180s timeouts. Set to
  `--concurrency=2` (slicer-service) / `--concurrency=4` (dfm), both
  verified live and healthy post-deploy. `--min-instances=1` (removes
  the remaining 5.7s/9.5s cold start, but has real idle-billing cost)
  still not applied — Pavan's call.
- **Separately found and fixed the same day, more serious**: the
  billing-kill-switch Cloud Function itself had an empty IAM policy —
  its own Pub/Sub push subscription's service account
  (`billing-kill-switch@...`) had never been granted
  `roles/run.invoker` on the underlying Cloud Run service. It had been
  returning 403 on every single invocation attempt (every few seconds,
  continuously) since the day it was deployed 2026-08-26 — **the
  billing safety net has never actually been able to fire.** Fixed with
  a single `add-iam-policy-binding` grant; verified live afterward —
  the function now runs successfully and correctly evaluated real spend
  (₹0.11 of a ₹450 budget, well under the 405 kill threshold) without
  taking action. Found while investigating an unrelated Cloud Run log
  review the founder requested — not something the original deployment
  verification caught.
- **`machine_selection.py:80`'s uncached `db.machine.find_many` —
  re-examined 2026-09-01, deliberately left as-is, not a "not yet
  applied" item.** Caching it the way `reference_cache.py` does (fetch
  all active rows, filter by family in Python) changes the query shape
  from `where={"isAvailable": True, "family": X}` to `where=
  {"isAvailable": True}` — `test_machine_selection.py` asserts the exact
  original `where` clause on 6 separate tests
  (`assert_awaited_once_with(...)`), so this isn't a one-line fix, it's
  a rewrite of that test's core contract for a marginal win (one query
  per request, already server-side-filtered by family, not repeated
  within a request). Not worth it at today's traffic; revisit only if
  this specific query shows up as a real bottleneck.
- **11 stale doc claims** (CLAUDE.md and docs/*.md drifted from actual
  code in both directions — e.g. `ParameterSet`/`EngineConfigAudit` are
  claimed missing but already exist; this doc's own Sandhanam section
  claiming Cloud Run migration "in progress" was corrected 2026-08-29,
  and the `@@index`/dead-table items in Pavan's section above turned out
  to be two more of the same pattern, found 2026-09-01), **1 dead
  frontend file** (`store/uiStore.ts`, zero importers), **4 backend
  routes with zero test coverage** (`projects.py`, `upload.py`,
  `processes.py`, `machines.py`). Full list available on request, not
  pasted here to keep this doc scannable.

## ✅ FIXED, 2026-09-01 (later same day) — live-reported crash + CEO-flagged issues

Founder relayed a live client-side crash report and two direct issues
Vijay (CEO) flagged after using the deployed app — all root-caused with
real evidence (decoded stack traces, live infra checks), not assumed:

- **"Maximum update depth exceeded" (React error #185) crashing the
  customer configure-parts screen.** Decoded the exact minified stack
  trace via a local rebuild's sourcemap (same bundle hash as deployed,
  confirmed it lined up) — resolved entirely inside `react-dom` +
  `@radix-ui/react-focus-scope`/`react-compose-refs`, reached through a
  nested `Array.map`. Root cause: `CustomerHomePage.tsx:1561` passes
  `onConfigChange` to each `InlinePartCard` as a fresh inline arrow
  function on every one of its own renders (once per part in a
  `.map()`); `InlinePartCard.tsx:503-507`'s default-precision effect
  had that callback in its dependency array, so it re-armed on every
  unrelated parent render, not just real data changes. Fixed with the
  "latest ref" pattern (effect now only depends on the real triggers,
  calls the current callback via a ref). Regression test written and
  verified it actually fails on the old code first (6 calls across a
  forced 5-re-render harness vs. 1 after the fix) — not just a
  plausible-sounding fix. Commit `3606512c`.
- **"Logo during startup is wrong"** (Vijay, dark-mode viewer) — the
  splash screen faked dark mode with a `dark:invert dark:hue-rotate-180`
  CSS filter on the single light-mode logo file, distorting its actual
  colors, instead of showing the real dark-mode logo `BrandLogo.tsx`
  already uses correctly elsewhere. Switched to the same real
  light/dark image-swap pattern. Commit `05b1ed3d`.
- **Recurring Razorpay "preloaded but not used" console warning** — not
  fixable directly (the `<link rel="preload">` tags are injected by
  Razorpay's own minified script, not our HTML), but `checkout.js` was
  loading via a static `<script>` tag in `index.html` on **every page
  view**, including every page that never reaches a Pay button — running
  Razorpay's SDK, and its own bundle preloading, for no reason on most
  sessions. Now loaded on demand (`lib/razorpay.ts`'s
  `loadRazorpayScript`, dedupes concurrent/repeat calls) only by the two
  pages that actually reach checkout. Commit `8617e9b2`.

**Two new gaps found while answering unrelated questions in this same
pass, not yet actioned:**
- **`SENTRY_DSN` is not set on the Render backend** — Sentry integration
  code exists (agent-crew wave 2) but is fully inactive in production;
  the only way to see a real backend error today is manually reading
  raw logs after the fact, same as this whole investigation had to do.
  Needs a real DSN (existing Sentry project, or a quick free-tier
  signup) — Pavan's call.
- **`support_burn` is hardcoded to `0`** in `InlinePartCard.tsx:856` —
  the DFM signal that's supposed to tell `dfm_policy.py`'s pricing gate
  "this part structurally needs support material" is a stubbed
  placeholder, not a real measurement (already known/documented, see
  the 2026-08-08 DFM-policy-wiring entry above). Concretely: a customer
  can disable the Support Structures checkbox on a part with genuine
  unsupported overhangs today and nothing warns or blocks them. Real
  fix needs wiring a genuine overhang measurement through from the DFM
  report — scoped, not started.

---

## 🔴 OPEN DECISION, 2026-09-01 — Customer/User identity model

Founder noticed customer signups all landing in the `users` table and
asked why two tables exist at all. Traced via git archaeology, not
guesswork: the schema didn't start as today's disconnected pair — it
started as **three** models (`Customer` guest/billing, `User` customer
logins, `InternalUser` staff logins, added `0a2ae115` Jun 22), properly
linked (`Customer.userId → User.id`, a real 1:1 unique FK). `InternalUser`
was folded into `User` via a new `role` column on `fefea5dd` (Jul 1,
filed under an unrelated "fix:pricing config" commit message — no
indication this identity-model change was a deliberate call). The
`Customer.userId` FK itself was then dropped entirely on 2026-08-18
("never populated by any live write path," confirmed 0/9 rows had it
set at the time) rather than fixed.

**Recommendation on the table, not yet approved**: restore the FK
(`Customer.userId`, nullable, unique) rather than re-split `User` back
into three tables — re-splitting touches `auth.py`'s JWT claims, every
`require_role` check across ~15 route files, and all three frontend auth
stores, for what's fundamentally a data-linkage gap, not an
auth-architecture one. Plan: additive schema migration → a **dry-run,
read-only backfill report** (surfacing ambiguous/duplicate email matches
for a human decision, never auto-resolving them) → real backfill only
after review → `customer.py`'s checkout sets `userId` going forward →
`quotes.py`/`customer.py`'s ownership checks try `userId` first, keep
email-match only as the guest fallback. Fully reversible (nullable/
additive column). **Waiting on Pavan's go-ahead** on this approach
specifically, and on whether the dry-run report should land before or
after the schema migration itself.

---

## ✅ Open PR backlog cleared, 2026-08-26

All 6 PRs open as of this session (#141, #142, #144, #146, #147, #148,
#149) are now resolved — 5 merged, 2 closed without merging:

- **#144** (Aniket), **#147/#148/#149** (Naveen) — reviewed and merged
  as-is after verification.
- **#141** (Naveen, React Query wiring) and **#142** (Aniket, invoice
  PDF + hardening) — both had drifted too far from `main` for a clean
  merge (two full agent-crew waves had rewritten large parts of what
  they touched), so each was reviewed file-by-file, the still-needed
  parts reapplied fresh, and the PRs closed with credit. #141 turned out
  to still need the customer-side React Query migration (see Naveen's
  section above). #142 turned out to be almost entirely redundant/would
  have reverted #147-#149, but had two real, non-redundant pieces: a
  live bug where staff logging in via the customer `/login` page had
  their session written to the wrong auth store, and a 3D-model-preview
  feature (now on `InternalOrderDetail`/`InternalProjectDetail`/
  `InternalJobCard`) that wasn't tracked anywhere in this doc before
  because it was never scoped as a ticket — just a genuinely useful
  addition found while reviewing.
- **#139** (Sandhanam, dynamic DFM cavity thresholds) — closed without
  merging. Its core feature conflicts with a deliberate decision
  (`clearanceLimit` was removed as dead code two days after this PR
  opened, since the DFM engine's real `/analyze` never read it), its
  `machine_materials.py` addition was already shipped differently, and
  it's the branch tied to the 2026-08-24 incident's byte-identical
  migration file — that question is still open with Sandhanam,
  independent of the PR's fate (see the incident section further down).
- **#146** (Reeban) — closed 2026-08-28 without merging, after a fresh
  file-by-file diff against that day's `main` tip (not GitHub's own
  "Mergeable" status, which was misleadingly clean). Branch predated
  three same-day fixes and, where it touched the same files, silently
  reverted each one: `pricing.py`'s DFM-gate verdict-merge (`066410ab`,
  back to a bare `HTTPException(400)`, regression test reverted too),
  `CustomerHomePage.tsx`'s Get Help email capture (`911ed12c`), and
  `InternalQuotesList.tsx`'s Project/Order "From" column + `order.id`
  type fix (`712f9d6d`). Its headline claimed fix — auto-prepending
  `fracktal_` to `materialKey` in `api.ts` — was reproduced and confirmed
  *broken* against current `main`: `load_material('fracktal_pla')`
  raises `ValueError`, while the bare `'pla'` it used to send already
  resolves correctly (`materials.py`'s filename-stem matching was
  independently restored 2026-08-17 to accept bare keys). The PR's own
  `apps/slicer-service/materials.py` rewrite would have made the prefix
  mandatory everywhere, a backward-incompatible contract change, not an
  additive fix — and its test-suite diff quietly downgraded `high`/
  `ultra` quality-tier assertions to `normal` rather than making them
  pass under the new contract. Two more unexplained changes rode along:
  `slicer.py`'s CuraEngine memory cap raised 350MB→450MB (no comment
  update, guts the deliberate Render-512MB headroom from the 2026-08-19
  incident) and `extruders.py`/`material_quality.py` dropping their
  config-parse error handling and nozzle-size fallback with no rationale
  or new test coverage. One genuinely correct, isolated piece was kept:
  `materials.py`'s `where_clause` dead-code fix (staff callers now see
  inactive materials through the one shared public route every caller,
  staff included, actually uses) — extracted and pushed straight to
  `main` (`dbaf5ef8`), credited to Reeban, 111/111 backend tests green.
  Full evidence in the PR close comment.

Full evidence for each in the PR comments themselves (GitHub), not
duplicated here.

---

## 👤 Per-person — what's open right now

*(The single source of truth for "what do I still have to do." Detail/
evidence for each item lives in the topic sections further down, or in
`PROGRESS.md` for anything already fixed. Reeban's and Sandhanam's
technical backlog shrank a lot after agent-crew wave 2, 2026-08-24 — see
that section below for full detail on what landed.)*

### Pavan

**Direct execution (founder-access-gated, not delegated):**
- [ ] Decide + execute the Render tier upgrade ($50 vs $75/mo, see above)
- [ ] Razorpay test-mode API key signup (free, no KYC) — unblocks
  Aniket's invoice/payment-exercise work
- [ ] Mailtrap SMTP sandbox signup (free, no KYC) — unblocks real email
  testing across the board
- [ ] Rotate the Supabase `service_role` key (flagged compromised since
  the original deploy plan) — Sandhanam can execute once you say go
- [x] ~~Run `prisma db push --accept-data-loss` to drop the dead
  `jobs`/`job_items`/`cart_items` tables~~ — **already done, found
  2026-09-01.** Verified directly against the live DB: `Job`/`JobItem`/
  `CartItem` don't exist in `schema.prisma` anymore, and the `jobs`
  table itself doesn't exist in Postgres either (`relation "jobs" does
  not exist`). This item was stale — whoever did it never checked it off
  here. (Also worth noting for next time: `db push --accept-data-loss`
  is the wrong method per this doc's own rule further up — "use `prisma
  migrate`, never bare `db push`" — if this were still pending, it
  should've been a real migration file, not this instruction.)
- [x] ~~Apply the `@@index` migration wave 2 generated~~ — **already
  done, found 2026-09-01.** Verified all 10 indexes from
  `20260824120000_add_fk_lookup_indexes` exist live via a direct
  `pg_indexes` query. `prisma migrate status` also confirms "Database
  schema is up to date." Same as above — already executed, never
  checked off.
- [ ] A local `apps/backend/.env` with real, live Supabase credentials
  was found sitting on this machine during wave 2 (contrary to what
  `CLAUDE.md` assumed) — confirmed it was never committed to git
  (properly `.gitignore`d), so no leak, but worth knowing it exists and
  deciding whether that's intentional/expected

**Product/business decisions needed** (each blocks a piece of engineering
work until decided):
- [ ] Real pricing numbers (materials/machines/process params/datasheets)
  — blocks Sandhanam's D2/P4-7 tuning and Reeban's material-coverage
  follow-through
- [ ] Ship-or-defer call on the Tier-1 estimator service (P2-1/2/3) —
  largest unstarted chunk of engineering in the codebase, worth a
  deliberate call given "final stage, close fast"
- [ ] Material coverage: which of Fracktory-5's `abs+`/`cf-abs`/`cf-pc`/
  `cf-petg`/`peek`/`plapluss`/`ultem9085` to actually support, and
  whether `fracktal_aquatek-bvoh`/`fracktal_cpe` (non-upstream) stay
- [ ] "CPE" material has zero real physics data anywhere — source it or
  retire the row
- [ ] 67.2MB upload cap — is the current 50MB ceiling right for a
  manufacturing quoting tool, given ground-truth testing showed a
  legitimate customer file can hit it
- [ ] Disconnected quote lines: is "every `/pricing/calculate` call
  creates a new `QuoteLineItem`, never edits in place" a bug worth
  fixing or acceptable as-is
- [ ] Send-to-production email handoff — who receives it, what details,
  is it even email vs. a shared drive/queue system (bundle this
  conversation with notifications work, P1-5)
- [ ] Quote/order lifecycle Phase 2 sign-off — payment-confirmation gate
  before production handoff, and the "send to factory for manual price
  confirmation" escalation path, both need your product call before
  anyone builds them
- [ ] Write down what "done" means for the product functional testing
  pass — a short acceptance checklist so the four portal checklists have
  a real finish line
- [ ] CI branch-protection: current GitHub plan 403s on requiring green
  CI before merge — needs a plan-upgrade-or-not decision
- [ ] Confirm the Supabase `service_role` rotation above actually
  happened before/during the original deploy — no record confirms it did

**Post-deployment bug bash** (once triggered):
- [ ] A real Razorpay test-mode payment end to end (card + UPI) through
  the deployed checkout
- [ ] Admin console CRUD against the real deployed backend + Supabase
- [ ] Tie-breaker for any bug-bash finding severe enough to pause testing

---

### Sandhanam (@SandhanamK)

**Most of your monitoring/observability and backend-correctness backlog
is done as of agent-crew wave 2, 2026-08-24** — Sentry, structured
logging, the two incident-alerting items, the circuit breaker, request-ID
correlation, `SliceCache` hit-rate logging (already existed), CDN/
`Cache-Control`, code-splitting, the sync-call offloads, the shared
resolver, and both the DFM-double-call and `get_current_user`
investigations (both correctly closed as "no change needed," with a real
reason each). Full detail in `PROGRESS.md`. What's left:

- [x] ~~**GCP Cloud Run migration for `slicer-service` + `dfm`**~~ —
  **DONE, 2026-08-27.** Both services live on Cloud Run
  (`asia-south1`), `backend`'s env vars rewired, old Render slicer/dfm
  services suspended (not deleted — rollback path kept), a billing
  spend-guard built and verified (auto-disables billing at 90% of a
  ₹450/$5 budget). Full detail: `docs/GCP-CLOUD-RUN-DEPLOY.md`. Still
  open from this: the `--concurrency`/`--min-instances` tuning and the
  `machine_selection.py` cache gap, see the 2026-08-29 entry above.
- [ ] Basic uptime/health check wired into a **scheduled** run (Sentry
  now catches errors when they happen, but nothing proactively pings the
  4 services — `scripts/smoke.py` still only runs on-demand)
- [ ] Rotate the Supabase `service_role` key (execution — needs Pavan's
  go-ahead first, see his section above) — also apply the new `@@index`
  migration while you have DB access, see his section
- [ ] Confirm the `DFM-Engine` submodule deploy story bumps the pin
  deliberately going forward (the pin itself was just bumped to `30413a8`
  as part of wave 2 landing, see `PROGRESS.md`)
- [ ] Latency/performance test against the real deployed services (not
  localhost) — genuinely untracked so far; watch specifically for
  proxy/gateway timeout ceilings
- [ ] Deployment architecture review (with Pavan) — confirm 4
  independently-deployed services with no staging/rollback story is the
  intended shape
- [ ] Redis-only-if-scaled decision, tied to the deployment-architecture
  review above, not a standalone task — **audited 2026-08-27,
  `docs/BACKEND-CACHING-ARCHITECTURE.md`**: proposes an in-process
  TTL+invalidation cache (same proven shape as `app/services/config.py`)
  over the reference/catalog tables (`Material`/`Machine`/`Process`/
  `InfillOption`/`PrecisionOption`/`MachineMaterial`), explicitly **not**
  Redis — `backend` is single-instance on Render today, confirmed via
  `docs/RENDER-DEPLOY.md`, so Redis has no replica-sharing problem to
  solve yet; re-open specifically when backend goes multi-instance, not
  before. Also verifies (with file:line citations) both the
  `resolve_by_id_or_label` full-table-scan finding below and the 7×
  file-transfer finding, and separately flags a live bug (out of scope
  for that doc to fix): the customer-facing material/machine/process
  reference-data calls are wired to the staff-only `/api/admin/*`
  endpoints instead of the public ones, so they 401 for anonymous
  customers today. Proposal-stage only, not yet built.
- [ ] Post-deployment bug bash: confirm every env var actually took
  effect, CORS works from the real Cloudflare origin, the Razorpay
  webhook fires, SMTP sends (once Mailtrap creds land), plus the
  latency-test item above — own triaging anything infra-shaped others
  find
- [ ] Admin console functional testing checklist
- [ ] Check in with the `backend` branch's author on whether its
  `pricing_configurations` table is still relevant (~10-min conversation)
- [ ] Tune process parameters with real shop numbers — blocked on
  Pavan/finance supplying invoices/utilization/recoat times; build the
  plumbing against placeholders now
- [ ] **Watch-and-raise, not a today-task**: every slice still runs
  synchronously inside the HTTP request — raise it once concurrent
  uploads become common or slices regularly exceed ~10-15s
- [ ] **Watch-and-raise, not a today-task**: comparing DFM engine checks
  against real pricing/order outcomes, once there's enough real order
  volume to trust the comparison
- [x] ~~The login rate limiter's dict keys are never cleaned up~~ —
  **fixed 2026-09-01**, commit `648bf22f`. A periodic sweep (every 300s,
  piggybacked on the existing lock/call path — no new thread/scheduler)
  now deletes any key whose deque is empty or fully stale. 2 new tests
  (`test_login_rate_limit.py`) confirm the sweep both cleans up
  correctly and doesn't interfere with an in-window key's own count.
- [ ] **New, 2026-08-24 — the login rate limiter and the circuit breaker
  are both explicitly single-backend-instance-only** (both say so in
  their own code comments) — a real, self-documented gap the moment more
  than one backend replica is ever added: a lockout becomes "5 attempts
  × N replicas," and the circuit breaker becomes "3 failures × N
  replicas before the fleet stops hammering a dead dependency" — the
  exact thing it was built to prevent. Not urgent at 1 replica; flag
  before ever scaling horizontally.
- [ ] **New, 2026-08-24 — one real customer flow (upload + one
  `/pricing/calculate` call) sends the same file over the network 7
  times** (browser→backend, backend→Supabase, backend→slicer-service ×2,
  backend→DFM ×2, Supabase→backend) — 4 of those hops are avoidable
  multipart re-POSTs a shared object-store reference could eliminate.
  Real, quantified, not urgent at current traffic but worth designing
  around before volume grows.
- [ ] **New, 2026-08-24 — the 5 material/machine/process/precision
  resolution lookups in `pricing.py` (`resolve_by_id_or_label`) fetch the
  entire active-rows table and filter in Python**, not pushed into SQL —
  invisible today (dozens of rows), becomes 5 full-table
  transfers-and-scans per `/pricing/calculate` call if the catalog grows
  into the thousands (e.g. per-color/per-batch material SKUs). Watch,
  not urgent yet.

---

### Reeban (@ReebanAustrive)

**Your technical backlog shrank a lot as of agent-crew wave 2,
2026-08-24** — both DFM priority fixes, DFM per-process Phase 1, the
`.3mf` decision, and nearly the entire `apps/slicer-service` and
`apps/dfm` audit lists are done (the auto-orient fix alone measured a
real 42-BVH-builds-to-1, 3.56s-to-1.63s improvement — full detail in
`PROGRESS.md`). What's left is mostly blocked on real-world data you
have to source, not more code:

- [ ] Real per-variant quality profiles for `julia_250`/`volterra_300_alf`
  (needs physical printer-speed data, not something to fabricate) — fold
  in the material-temp reconciliation from the print-time investigation
- [ ] Split-plan for oversize parts — the bbox-fit/dispatch half is done;
  the ceil-division split-plan into segments/seams still needs a
  schema/UX decision before it can be built
- [ ] Seed real per-material DFM thresholds — blocked on Pavan's shop
  calibration numbers; the admin-entry plumbing is ready for them
- [ ] Support-mesh/slice pre-warming (exploratory) — same "upload once,
  toggle options" pattern `analysis_cache.py` already optimizes on the
  DFM side; worth investigating an equivalent on the slicer side
- [ ] PETG is the one genuinely untested material in the ground-truth
  slicer comparison — needs a real ground-truth run against actual
  Fracktory hardware, not something an agent can do
- [ ] `apps/slicer-service`'s concurrency-limit guard — **stale premise
  found 2026-09-01**: this was waiting on a Render tier decision, but
  `slicer-service` moved to GCP Cloud Run entirely on 2026-08-27 (see
  the DONE entry above), so that blocker no longer applies. The guard
  itself is now folded into the bigger async-ingestion + Cloud Tasks
  queue proposal at the top of this doc (2026-08-27 entry) — a queue's
  native per-queue dispatch-rate cap doubles as this guard. Still
  proposal-stage, still needs founder sign-off, just not blocked on
  Render anymore.
- [ ] The `DFM_INTERNAL_KEY` exemption still skips the per-IP rate limit
  entirely for all real customer/internal traffic, with nothing else
  bounding concurrent expensive analyses from that trusted caller — not
  covered by wave 2
- [ ] **New, 2026-08-24 (full-stack complexity audit,
  `docs/SCALING-AND-COMPLEXITY-ANALYSIS.md`) — `check_cavities`
  (`cavity.py`) has an uncapped O(C²) pairwise component loop.** The one
  check in the whole DFM suite without an explicit ceiling on its
  dominant loop variable, unlike every sibling check's 20,000-edge cap. A
  real prior incident already saw the component count reach 479 on one
  bad file. Needs the same class of cap the other checks already have.
- [ ] **New, 2026-08-24 — `warping.py`'s `face_indices` field has no
  cap**, unlike every sibling check's explicit `MAX_FACE_INDICES` slice —
  on a large, legitimately flat-bottomed part (not pathological), this
  response field alone could be several MB. Quick, isolated fix.
- [ ] **New, 2026-08-24 — the real triangle-count ceiling G-3 has always
  called for is still genuinely unmitigated.** A legitimate sub-50MB STL
  is plausibly ~1M triangles and can plausibly exceed 512MB-2GB per
  request once DFM's derived structures populate — confirmed, not
  theoretical. See the OPEN DECISION section at the top of this doc — a
  triangle-count ceiling (reject/flag above N triangles, not silent
  decimate-then-score — decimating before the real checks run distorts
  the result the same way regardless of where it happens, see
  `docs/SCALING-AND-COMPLEXITY-ANALYSIS.md`'s 2026-08-25 correction) or a
  byte-bounded cache eviction on `analysis_cache.py` (currently bounded
  by entry count, not bytes) is needed regardless of the Render tier
  decision.
- [ ] **New, 2026-08-24 — `RLIMIT_AS` (slicer-service's 350MB memory cap)
  only protects the forked CuraEngine child**, not the Python/uvicorn
  parent process loading the mesh (`main.py`'s `load_mesh()`,
  `_rotate_stl`'s copy+transform+export) — a large mesh can OOM the
  container inside Python before CuraEngine ever runs. Narrower, cheaper
  fix than the triangle-count ceiling above — worth doing regardless.
- [x] **Issue #140 — G-code/pricing mismatch vs. Fracktory-5.9 — closed
  2026-08-27.** Re-verified all three findings against current code one
  more time before closing (nothing had moved since the 2026-08-25 split
  below, except the fix itself landing):
  - [x] `<machine>` override blocks in material XML — **fixed and
    shipped**, commit `e0cd1a4`. `load_material()`/`_parse_fdm_material()`
    take an optional `printer_id`; `_apply_machine_override()` merges a
    material's `<machine>` block (real example: `fracktal_cf-nylon_175`'s
    Volterra-300-ALF override) on top of its generic baseline. 143/143
    `apps/slicer-service` tests pass, including 3 new ones for this.
  - [ ] Intent profiles (`_eng`/`_visual`/`_quick`) — **re-investigated,
    corrected, moved to #151.** The files are already vendored in-repo
    (`resources/base-configs/...`), so "blocked on data" was imprecise —
    the real blocker is that those files' values use Cura relative-value
    formulas (`=default_material_print_temperature + 10`, etc.) that only
    Cura's own Python layer evaluates; this codebase calls `CuraEngine -s
    key=value` directly with no formula evaluator, so naively merging
    them would emit invalid settings, not a no-op. Needs a small formula
    resolver plus a new `intent` parameter end-to-end — a scoped feature.
    Tracked in #151, not left to rot inside a closed issue.
  - [ ] Quality-before-material inheritance order — confirmed unchanged
    (`cura_command.py`), confirmed still deliberate, confirmed still
    untested either way. Still needs the real-Fracktory ground-truth
    comparison re-run with the order flipped before anyone reverses it.
    Also tracked in #151.
- [x] **Issue #145 — PETG pricing rate + breakdown-sum question — closed
  2026-08-27.** Queried the live Supabase DB directly: PETG's
  `pricePerGram` is now ₹15.0/g (`updatedAt` 2026-08-25, a day after the
  post-incident reseed's `createdAt`) — someone already re-entered the
  correct business rate via Admin → Materials, exactly the fix this issue
  needed. Verified the ₹2.50/g the reporter saw really was the generic
  vendored default (PETG's own XML: `cost=2500`/`weight=1000`), not a
  seed-script bug. Did not set the number myself — only confirmed it's
  now correct live, since there's no `EngineConfigAudit` trail to
  independently confirm ₹15/g beyond the original report. The
  line-items-don't-sum-to-total half remains confirmed **not a bug** — 
  `InlinePartCard.tsx`'s "No 'Margin' row here, deliberately" comment is
  still in place, margin math still checks out to the cent.
- [ ] Post-deployment bug bash: `slicer-service` + `dfm` end to end
  against the deployed URLs

---

### Aniket (@aniketmukherjee-jpg)

**Invoice PDF generation is done** (agent-crew wave 2, 2026-08-24 —
real itemized PDFs via reportlab, attached to the order-confirmation
email, see `PROGRESS.md`). That closes out the entire P1-4 remainder.

- [ ] Post-deployment bug bash: re-run the internal portal checklist
  (already completed once on localhost) against the deployed staff
  dashboard specifically — confirm nothing broke crossing a real network
  boundary

---

### Naveen (@Naveenthesparrow)

**`useReferenceData.ts` adoption is now fully done** —
`InternalQuoteBuilder.tsx` was migrated in wave 2 (2026-08-24, with real
care taken around a few reads that need live, not stale, values — see
`PROGRESS.md`); the "Generic Materials" tab stays on `adminStore.ts`
permanently since no backend route exists for it to migrate to.

- [ ] **Own the product functional testing pass** (driver for the
  customer-journey checklist, coordinates the other three portal
  checklists) — still needs an actual browser-driven pass across all
  four checklists including the required cross-device/mobile check; this
  is now the single biggest remaining gap in the whole doc, more so than
  ever now that two full agent-crew waves have changed a lot of real
  behavior that's only been verified by tests, not a human driving the
  app
- [ ] Post-deployment bug bash: drive the full customer-journey checklist
  against the deployed frontend specifically, cross-device/mobile
  included
**All 5 of the "New, 2026-08-24" findings below are now fixed** — the first
4 closed 2026-08-26 while reviewing/resolving PRs #141/#142/#147/#148/#149
(full detail in `PROGRESS.md`); the IndexedDB eviction item closed
2026-08-27 via PR #150.

- [x] ~~**New, 2026-08-24 (full-stack complexity audit) — IndexedDB's file
  cache (`blobRegistry.ts`) has zero eviction anywhere in the codebase.**
  Confirmed by grep — every STL a customer has ever uploaded on that
  browser accumulates on disk permanently, no delete/clear path exists
  at all. The single highest-impact frontend finding — unbounded disk,
  not memory, invisible until someone notices site-data size.~~ —
  **fixed 2026-08-27**, PR #150 (Naveen): `LocalFileCache.saveFile` now
  runs `evictOldFiles` before every write (age cap 7 days, plus a
  20-entry/200MB size cap, oldest-first), stored entries carry a
  `timestamp` (with backward-compatible reads for old raw-`File`
  entries already on disk), and `removeFileFromJob` in
  `customerJobStore.ts` now calls `LocalFileCache.deleteFile` so
  removing an item from the job also clears its IndexedDB entry — the
  delete path that never existed before. Verified: eviction is invoked
  from a real write path (not dead code), `getFile` callers
  (`CheckoutPage.tsx`/`CustomerHomePage.tsx`'s rehydration) already
  fall back to the persisted backend URL when a cached file is missing
  so an eviction can't hard-break the flow, and both `tsc -b` and the
  full Vitest suite (45/45) pass unchanged.
- [x] ~~The customer-facing DFM material re-check re-uploads the full
  file on every wizard-step exit~~ — **fixed 2026-08-26**, PR #149
  (Naveen): `InlinePartCard.tsx` now also requires `materialId !==
  lastDfmMaterialIdRef.current` before re-running the report.
- [x] ~~`adminStore` and React Query both independently own the same
  materials/machines/processes data in the customer checkout path~~ —
  **fixed 2026-08-26**, extracted from PR #141 (Naveen) and reapplied
  fresh: `CheckoutPage.tsx`/`CustomerHomePage.tsx` now read via
  `useAllReferenceData()`, `App.tsx`'s prefetch replaced the old global
  `adminStore.fetchConfigurations()` call, and `adminStore.ts`'s
  mutations now call `queryClient.invalidateQueries(...)` so admin edits
  still propagate to the React Query cache.
- [x] ~~Two `createObjectURL` calls in `CustomerHomePage.tsx` have no
  matching `revokeObjectURL`~~ — **fixed 2026-08-26**, PR #148 (Naveen).
- [x] ~~`stlAnalyzer.ts`'s volume computation allocates three
  `new THREE.Vector3()` per triangle~~ — **fixed 2026-08-26**, PR #147
  (Naveen): both `stlAnalyzer.ts` and `ModelViewer.tsx` now use the
  scalar triple-product formula, allocation-free.

---

## 📋 Dependency map

```
Pavan: real pricing numbers ──► unblocks Sandhanam's D2/P4-7 tuning
                             ──► unblocks Reeban's material-coverage decision follow-through

Pavan: Razorpay test-mode key signup ──► unblocks Aniket exercising the real checkout-to-paid flow

Pavan: Render tier decision ──► unblocks sizing slicer-service/dfm's concurrency guard
                             ──► unblocks further infra spend decisions

Sandhanam: SliceCache hit-rate measurement ──► informs whether cache-key tuning is worth doing

Reeban: split-plan for oversize parts ──► needed before Phase 3's larger multi-process
                                           pricing work can assume every part fits one machine

Reeban: apps/dfm Phase 1 (process_family) ──► needed before per-process DFM rules mean anything
                                               in the customer-visible score, not just the pricing gate
```

---

## 🤖 Agent-crew execution — two waves done

Engineering/code-level items were executed directly via parallel coding
agents rather than queued for the human team — functional testing,
credential signups, the Render tier upgrade, and anything needing a real
product judgment call stayed with the team throughout every wave.

**Wave 1, 2026-08-20** (5 agents, `apps/backend`+`apps/frontend`): ~25
bugs/gaps fixed, pushed to `main`, verified (160/160 backend tests,
45/45 frontend tests). Full detail, including the git-worktree-isolation
failure and its shared-directory fallback, and a cross-agent API-contract
bug found at integration review, in `docs/PROGRESS.md`'s 2026-08-20
entry.

**Wave 2, 2026-08-24** (4 agents, one each in `apps/backend`,
`apps/frontend`, `apps/slicer-service`, and the `DFM-Engine` submodule —
naturally isolated by directory this time, no shared-checkout collisions
like wave 1 hit): closed out nearly the entire remaining backend/
observability backlog, the slicer-service audit findings, both DFM
priority fixes (with real measured before/after numbers, not just code
review), DFM per-process Phase 1, code-splitting, and invoice PDF
generation. Pushed to `main` and to `FracktalWorks/DFM-Engine` directly
(the submodule's own repo, per this doc's standard submodule mechanics).
Verified: 204/204 backend tests, 45/45 frontend tests, 140/140
slicer-service tests, 73/73 DFM-Engine tests. Full detail in
`docs/PROGRESS.md`'s 2026-08-24 entry — including one flagged finding (a
live Supabase credential `.env` found locally, confirmed never
committed) and one flaky-not-broken test caught and re-verified during
orchestrator review.

**What's left that a coding agent genuinely can't do**: real
per-variant quality profiles and PETG ground-truth testing (need
physical printer/hardware data), the oversize-parts split-plan (needs a
schema/UX decision), the `DFM_INTERNAL_KEY` rate-limit scoping and the
slicer-service concurrency guard (the latter waits on the Render tier
decision specifically), and everything under Product Functional Testing
— all listed under the relevant person above.

---

## 🔴 OPEN DECISION detail — Render reliability incidents

Both `slicer-service` and `dfm` crashed for real on Render's free 512MB
tier on 2026-08-19 — genuine memory-pressure OOMs, not hangs,
auto-recovering in under a minute each time.

`slicer-service`: `subprocess.run()` calling CuraEngine had no timeout at
all — fixed with a 180s timeout + clean 504 (commit `c52190ca`). A
second, different incident happened after that fix deployed: a genuine
memory spike during an actual slice, crashing the container in ~74s —
well under the new timeout, confirming a real memory-pressure crash on
the free tier, not a hang. Same day, `pricing.py`/`slicer.py`/
`dfm_engine.py` were fixed to parse a failed response for a real `detail`
field first, instead of dumping Render's raw HTML 502 page into the
customer-facing UI when a platform-level failure (not a real app error)
occurred.

`dfm`: hit the identical pattern the same day — surfaced in the browser
as a confusing CORS error plus a 502, confirmed **not** a CORS
misconfiguration (`apps/dfm/main.py` already sets `allow_origins=["*"]`)
— Render's own platform-level 502 page has no CORS headers since the
request never reached the app while it was down. This is the
already-known `RISKS-AND-GOTCHAS.md` G-3 risk (trimesh memory spikes on
complex parts, same 512MB ceiling), not a new bug — just the first time
it fired live.

**Pavan's decision on 2026-08-19 was to accept this risk for now during
test-mode QA** rather than upgrade immediately — now under active
reconsideration, see the OPEN DECISION section at the top of this doc.

---

## 🔴 Real incidents, 2026-08-17/18 — for the record, no open action

**Auth session hijacked across browser tabs (fixed `725bc36`,
2026-08-18)**: a single shared `localStorage` key across customer/
internal/admin portals meant logging into any one portal in one tab
silently hijacked every other open tab's session. Fixed with two
independently-persisted auth stores. **Still needs a live two-tab
browser re-test to fully close out** — not yet done as of the fix
landing, worth folding into the product functional testing pass.

**`default_margin_percent` sat at 0% in the live DB for ~5 days
(2026-08-12 to 2026-08-17)**: every real quote in that window priced at
bare cost, zero markup — root cause was almost certainly incidental live
testing of admin config earlier in a session. Fixed by resetting to the
documented 25% value. **No audit trail exists to confirm who/what was
affected** — if any real orders were placed in that window, they were
undercharged and worth a manual review. This is the exact gap an
`EngineConfigAudit` table (schema exists, nothing reads/writes it yet)
is meant to close.

**Near-miss, 2026-08-17**: a PR briefly reverted this entire file to a
much older state when merged, wiping several days of sections. Caught
and restored same-day — noted here as a reminder that a doc revert
inside a code PR is easy to miss during a code-focused review.

---

## 🧪 Product functional testing — the four checklists

Still the top stated priority (see Naveen's, Reeban's, Sandhanam's, and
Aniket's per-person sections above for who owns which checklist) — no
one has run a structured, browser-driven pass across all three portals
as a single deliberate exercise yet. What each checklist covers:

- **Customer journey** (Naveen, driver): upload → DFM analysis →
  material/infill/precision selection → price calculation → orientation
  apply/reset → DFM gate (pass and hard-block paths) → checkout (guest
  and logged-in) → order confirmation → order history/tracking.
  Cross-device/mobile viewport required.
- **Internal portal** (Aniket): quote builder overrides, quote lifecycle
  status transitions, order list/detail views, DFM fail-filter routing —
  already run once on localhost (see `PROGRESS.md`), needs a re-run
  against the deployed staff dashboard.
- **Admin console** (Sandhanam): materials/machines/processes CRUD,
  Pricing Engine tabs, engine config edits reflected in a real next
  quote, `MachineMaterial` CRUD.
- **Slicer/DFM correctness spot-check** (Reeban): mostly covered by the
  2026-08-18 QA sweep already (material/infill/precision/orientation/
  machine sensitivity confirmed live, ground-truth comparison 68/~128
  combos all under 1.1% divergence) — PETG is the one genuinely
  untested gap left.
- **Payment/checkout edge cases**: deferred until real Razorpay
  test-mode keys land (Pavan's signup, see above) — currently nothing
  to edge-case test since the flow can't be exercised beyond mocks yet.

---

## 🟡 Phase 2 — needs schema change + product sign-off, not started

From the 2026-08-13 quote/order lifecycle investigation. Phase 1 (no
schema change) is fully fixed — see `PROGRESS.md`. These four still need
Pavan's product call before anyone builds them (also listed in his
section above):

- **No parent `Quote` entity** — multi-part quotes fragment into
  unrelated `QuoteLineItem` rows with nothing linking them. Needs a real
  `Quote` header row + migration.
- **Quote email is a bare status ping, not an invoice** — no PDF, no
  itemized breakdown, no payment link. Needs real invoice generation
  (ties into Aniket's invoice-PDF item above) + a payment-request flow.
- **No payment-confirmation gate before production handoff** — founder
  wants a manual internal confirmation step, not automatic trust.
- **No "send to factory for manual price confirmation" escalation
  path** — net-new UI/workflow, doesn't exist at all today.

---

## 🟢 Deliberately deferred, listed for completeness only

Nothing here is urgent given the above isn't fully staffed: P1-5
notifications (bundle scoping with the send-to-production handoff
question, Pavan's section above), the P1-2 `ownerRef`/session-cookie
redesign (narrowed in scope now that guest-checkout account linkage is
fixed — the only remaining case is a guest who never registers at all
and clears `localStorage`), the Tier-1 estimator service (P2-1/2/3,
awaiting Pavan's ship-or-defer call), and the Phase 3/4 roadmap items
(SLA/DLP/SLS/MJF/DMLS volume-based pricing, STEP/IGES ingestion, etc. —
sequenced behind Phase 1/2 closing).

**Doc-staleness items found in the 2026-08-19 cross-cutting audit, no
owner yet** (small fixes, low urgency, listed here so they aren't lost):
`docs/AUDIT-2026-07-30.md` is stale on 4 of its own P0 findings with no
fix annotations; `docs/WORKFLOW.md` still describes the DFM gate as
UI-only/bypassable, contradicted by CLAUDE.md's own record of it being
fixed; `docs/PRICING-ENGINE-SPEC.md`'s stated launch scope contradicts
the actual FDM-only seeded DB; CLAUDE.md's PRICING-ENGINE-SPEC
reconciliation still claims `ParameterSet`/`EngineConfigAudit` don't
exist in the schema (they do, since 2026-08-11 — only the functional gap
it's really describing, that nothing reads/writes them yet, is still
real). No documented backup/disaster-recovery story for the single
Supabase instance backing all 4 services, despite real traffic now
flowing.
