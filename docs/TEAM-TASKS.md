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

**New option, 2026-08-25**: `docs/RENDER-VS-GCP-COMPARISON.md` — GCP
Cloud Run for `slicer-service`+`dfm` only, likely ~$0/mo at current
traffic vs. Render's $50/mo, with more memory headroom per request than
Render's fixed 2GB (directly targets the actual crash mechanism, not
just cheaper hosting). Real one-time migration cost. Recommended over
the Render upgrade above if Pavan's open to the migration effort —
folded into the same decision, not a separate one.

**What this blocks**: as of agent-crew wave 2 (2026-08-24), almost
everything that could proceed without this decision has — only the exact
sizing of a `max_concurrent_slices`-style guard on `slicer-service`
(needs to know the eventual RAM headroom) and any further infra spend
decisions remain gated on it.

**Update, 2026-08-24 — the tier upgrade alone won't fully close this.**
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
this was always G-3's own prescription and remains open regardless of
the $/mo decision. Also found: `RLIMIT_AS` (the
350MB memory cap added 2026-08-24) protects only the forked CuraEngine
child process, not the Python/uvicorn parent loading the mesh — a large
mesh can OOM the container inside Python before CuraEngine ever runs.
Narrower, cheaper fix than the full ceiling — worth doing regardless.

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

*(The single source of truth for "what do I still have to do." Detail/
evidence for each item lives in the topic sections further down, or in
`PROGRESS.md` for anything already fixed. Reeban's and Sandhanam's
technical backlog shrank a lot after agent-crew wave 2, 2026-08-24 — see
that section below for full detail on what landed.)*

**🟡 P2 — `.3mf` accepted at upload, always fails at pricing.** Both
the customer and internal file pickers list `.3mf` as accepted, and
`upload.py` stores it successfully — but `slicer-service`'s `/analyze`
hard-rejects anything that isn't `.stl` (`400 "Only STL files are
supported"`), which `pricing.py`'s `/calculate` turns into an
unconditional `500`. A customer can upload a `.3mf` and believe it
worked; it can never be priced. Also: `upload.py`'s DFM step silently
returns `(None, None)` on the same rejection with no error surfaced at
all (worse than the slicer path, which does report `analysisError`). —
*unassigned*

**Direct execution (founder-access-gated, not delegated):**
- [ ] Decide + execute the Render tier upgrade ($50 vs $75/mo, see above)
- [ ] Razorpay test-mode API key signup (free, no KYC) — unblocks
  Aniket's invoice/payment-exercise work
- [ ] Mailtrap SMTP sandbox signup (free, no KYC) — unblocks real email
  testing across the board
- [ ] Rotate the Supabase `service_role` key (flagged compromised since
  the original deploy plan) — Sandhanam can execute once you say go
- [ ] Run `prisma db push --accept-data-loss` to actually drop the dead
  `jobs`/`job_items`/`cart_items` tables and `order_items.jobItemId`
  column — confirmed live-safe already (all three tables are 0 rows,
  zero `order_items` reference a `jobItemId`), just needs DB write access
- [ ] Apply the `@@index` migration wave 2 generated (missing indexes on
  every grep-confirmed FK/lookup column) — the SQL is written and
  reviewed, just needs `prisma migrate deploy` run by someone with real
  DB credentials; bundle with the item above since both need the same
  access
- [ ] A local `apps/backend/.env` with real, live Supabase credentials
  was found sitting on this machine during wave 2 (contrary to what
  `CLAUDE.md` assumed) — confirmed it was never committed to git
  (properly `.gitignore`d), so no leak, but worth knowing it exists and
  deciding whether that's intentional/expected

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

**Most of your monitoring/observability and backend-correctness backlog
is done as of agent-crew wave 2, 2026-08-24** — Sentry, structured
logging, the two incident-alerting items, the circuit breaker, request-ID
correlation, `SliceCache` hit-rate logging (already existed), CDN/
`Cache-Control`, code-splitting, the sync-call offloads, the shared
resolver, and both the DFM-double-call and `get_current_user`
investigations (both correctly closed as "no change needed," with a real
reason each). Full detail in `PROGRESS.md`. What's left:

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
  review above, not a standalone task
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
- [ ] **New, 2026-08-24 (full-stack complexity audit) — the login rate
  limiter's dict keys are never cleaned up**, only each key's deque
  contents self-trim — a slow, confirmed, unbounded memory leak keyed by
  every unique (IP, email) pair a login attempt has ever seen. Low
  urgency (small per-entry cost) but genuinely unbounded — add a periodic
  sweep or cap.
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

## 🔴 HARD — reserved for Pavan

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
- [ ] `apps/slicer-service`'s concurrency-limit guard — deliberately not
  built yet, waits on the Render tier decision to know the real RAM
  headroom to size it against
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
- [ ] **Issue #140 — G-code/pricing mismatch vs. Fracktory-5.9, reviewed
  and split 2026-08-25.** Three real, distinct findings, all re-verified
  against current code (nothing has moved since the original 2026-08-18
  investigation):
  - [ ] **Ready to build now, no blockers**: `<machine>` override blocks
    in material XML are parsed-and-ignored (`materials.py:278`) — a
    deliberate scoping choice at the time, not a bug, but worth doing
    now. Parse `<machine>` blocks and merge them into the material
    profile when the `printer_id` matches.
  - [ ] **Blocked on data, not code**: intent profiles (`_eng`/`_visual`
    `.inst.cfg` files) are skipped by `material_quality.py`'s suffix
    regex — but fixing the regex alone won't help, since the actual
    intent-suffixed files live in a directory tree
    (`resources/base-configs/...`) the search path never scans
    (`QUALITY_ROOT_DIR` only covers `resources/quality/...`, which has
    zero intent variants). Needs the real files located/vendored into
    the right place first.
  - [ ] **Blocked on an empirical call, not code**: `cura_command.py`
    applies quality settings before material overrides — matches the
    issue's description, but this was a deliberate earlier choice (a
    vendor-tuned material value, e.g. CF-Nylon's hand-set print speed,
    was made to win over a generic quality tier's guess on purpose).
    Reversing it needs the same real-Fracktory ground-truth comparison
    methodology already used elsewhere this session, re-run with the
    order flipped, before committing to a change.
- [ ] **Issue #145 — PETG (and possibly other materials) lost its
  configured pricing rate in the 2026-08-24 database incident.**
  Reported as "Base Material shows ₹2.50/g, not the configured ₹15/g" —
  verified live: PETG's `pricePerGram` is genuinely ₹2.50 right now,
  the generic vendored default `seed_catalog.py` restores, not a
  business rate. ₹15/gram was very likely configured through Admin →
  Materials before this morning's DB wipe, and that override was lost
  along with everything else (the catalog reseed done to recover from
  the incident had no way to know about a since-deleted admin value).
  **Needs a real-data fix, not code**: re-enter PETG's real rate, and
  check whether any other materials had similar admin-configured
  overrides before today that also need re-entering. The
  line-items-don't-sum-to-total half of the same issue is confirmed
  **not a bug** — it's margin (25%), deliberately excluded from the
  customer-facing breakdown by an existing, intentional design decision
  in `InlinePartCard.tsx`. See the GitHub issue for the full verified
  math.
- [ ] Post-deployment bug bash: `slicer-service` + `dfm` end to end
  against the deployed URLs

---

**⚠️ Status change, 2026-08-07 (morning)**: all 7 PRs open overnight/this
morning were reviewed against their tasks, code quality, and
dependencies — **every single one got REQUEST CHANGES except PR #107**
(approved, verified live: 9/9 new integration tests pass, `tsc -b`
clean, 19/19 existing frontend tests still pass). Full detail is in each
person's section below; summary:

**Invoice PDF generation is done** (agent-crew wave 2, 2026-08-24 —
real itemized PDFs via reportlab, attached to the order-confirmation
email, see `PROGRESS.md`). That closes out the entire P1-4 remainder.

- [ ] Post-deployment bug bash: re-run the internal portal checklist
  (already completed once on localhost) against the deployed staff
  dashboard specifically — confirm nothing broke crossing a real network
  boundary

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
- [ ] **New, 2026-08-24 (full-stack complexity audit) — IndexedDB's file
  cache (`blobRegistry.ts`) has zero eviction anywhere in the codebase.**
  Confirmed by grep — every STL a customer has ever uploaded on that
  browser accumulates on disk permanently, no delete/clear path exists
  at all. The single highest-impact frontend finding — unbounded disk,
  not memory, invisible until someone notices site-data size.
- [ ] **New, 2026-08-24 — the customer-facing DFM material re-check
  re-uploads the full file on every wizard-step exit, not just when the
  material actually changes** (`InlinePartCard.tsx`'s trigger condition
  only checks the step was exited). A customer comparing 3-4 materials —
  completely ordinary behavior — uploads the same file 4-5× in one
  session. Tighten the condition to fire only on a real material change.
- [ ] **New, 2026-08-24 — `adminStore` and React Query both independently
  own the same materials/machines/processes data, live in the actual
  customer checkout path** (`CustomerHomePage.tsx`, `CheckoutPage.tsx`,
  `customerJobStore.ts`), not just admin tooling — `App.tsx`
  unconditionally fires the legacy `adminStore` fetch on every mount
  regardless of portal. Two independent copies with divergent staleness
  (indefinite `localStorage` persistence vs. React Query's 5-min
  `staleTime`) — a real stale-data risk, not just wasted requests. The
  earlier React Query migration covered `InternalQuoteBuilder.tsx` and 5
  admin pages but not this, the highest-traffic path.
- [ ] **New, 2026-08-24 — two `createObjectURL` calls in
  `CustomerHomePage.tsx` (lines ~339, ~1032) have no matching
  `revokeObjectURL`**, missed by the earlier blob-URL hardening pass
  which fixed `InlinePartCard.tsx`/`CheckoutPage.tsx` but not this file.
  `removeFileFromJob` also drops job items without revoking their blob
  URL first.
- [ ] **New, 2026-08-24 — `stlAnalyzer.ts`'s volume computation allocates
  three `new THREE.Vector3()` per triangle** (unlike its own surface-area
  loop two lines above, which correctly reuses pre-allocated vectors) —
  for a 500K-triangle part, 1.5M short-lived allocations in one
  synchronous pass. The identical pattern is duplicated in
  `ModelViewer.tsx`, which also independently re-parses the same STL and
  recomputes volume from scratch with no shared result cache between the
  two files. Low urgency, easy fix (mirror the area loop's own pattern).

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
  **Narrower sub-gap closed 2026-08-18** (`fd848f2f`): the specific
  `Customer.userId`-dependent quote-ownership bug (real customers 403'd
  on their own quotes) is fixed, via email-matching instead of a stored
  relation — see the Quote/order lifecycle section above. The bigger
  thing this ticket is actually about — a real `ownerRef`/session-cookie
  model spanning `Project`/`QuoteLine`/`Order` so a guest's work survives
  a cleared localStorage or a different device, per
  `docs/TARGET-ARCHITECTURE.md` §4 — is still fully open.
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
   (deploy env hardening, deploy-architecture review, CI gate, submodule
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
| 2 | Deploy env hardening + deploy-architecture review | Sandhanam |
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
