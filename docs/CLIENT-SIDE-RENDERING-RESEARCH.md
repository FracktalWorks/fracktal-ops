# Client-side rendering research — DFM/slicing compute off the server?

**Status: researched and closed 2026-08-20. Recommendation: don't pursue —
upgrade the Render tier instead.** Written up here because the question
came from a real founder conversation about compute cost and deserves a
recorded answer, not just a chat reply.

> **Platform note, 2026-09-09**: "upgrade the Render tier" was superseded
> by a full platform migration — `slicer-service`/`dfm`/`backend` all
> since moved to GCP Cloud Run. A decision was made to decommission
> Render (delete every service), but actual deletion is pending manual verification.
> This doc's actual conclusion — don't move DFM/slicing
> compute into the browser, pricing must stay server-authoritative — is
> unaffected by which platform the server runs on and still holds; only
> the specific "which tier to buy" recommendation below is stale.

## The question

`slicer-service` and `dfm` both genuine-OOM-crashed on Render's free
512MB tier on 2026-08-19 (see `TEAM-TASKS.md`'s "Slicer-service
reliability incidents"). In the founder discussion about compute cost
that followed, moving some or all of that compute into the customer's
own browser came up as a possible way to cut server cost and sidestep
the memory ceiling entirely. This doc is the research pass on whether
that's actually a good idea.

## Why this isn't a free win: the server-authoritative pricing rule

`docs/ESTIMATION-ENGINE.md` and this repo's P0-1 founding rule are blunt
about this: **a customer can never supply their own price.** The dollar
amount a customer is charged has to come from a slice this app ran
itself, on hardware it controls — otherwise a customer (or a browser
extension, or a modified request) could simply report a smaller,
cheaper-sounding print time and pay less for the same part. This is the
same reason the founder rejected Phasio's parametric-formula approach
before starting this company (documented in `CLAUDE.md`) — a spoofable
or approximate number in the pricing path is treated as a correctness
bug, not a performance tradeoff.

Two tiers exist in the design for a reason:
- **Tier 1** (in-house geometry estimator, not yet built) — fast,
  approximate, meant for live in-UI feedback while a customer is
  configuring a part.
- **Tier 2** (the real CuraEngine slice) — slower, exact, and is
  permanently the only source of the *binding* price. `ESTIMATION-ENGINE.md`
  already designs Tier 2 as staying server-side regardless of what Tier 1
  becomes.

**Conclusion: pricing-determining slicing cannot move to the browser,
full stop.** This isn't a cost/speed tradeoff to weigh — it's the same
category of thing as "don't let the client set its own price," which
this codebase already treats as non-negotiable.

## DFM is a narrower case, and still doesn't fix today's problem

DFM's score gates a *routing* decision (force-to-manual-review below
`DFM_LEAD_THRESHOLD`, block-checkout below `EngineSetting.DFM_MIN_SCORE`)
— not a dollar figure directly. That makes client-side DFM computation a
meaningfully lower-stakes idea than client-side pricing: a spoofed DFM
score risks a badly-manufacturable part slipping through, which is bad,
but it isn't the same as a customer picking their own price.

Even so, it doesn't solve the actual problem this research was triggered
by:
- The DFM *gate* still has to be enforced server-side at checkout time
  (same non-spoofable logic as pricing) — so a client-side DFM check
  would be **additive** (instant feedback while configuring), not a
  **replacement** for the server-side call. The exact request that
  crashed DFM on 2026-08-19 (a real `/analyze` call at checkout-adjacent
  time) still has to happen regardless of what also runs in the browser.
- Porting `apps/dfm`'s actual checks (trimesh + rtree/embreex ray-casting,
  10 checks, the whole hardened scoring model documented in
  `apps/dfm/HOW_IT_WORKS.md`) to run client-side would mean either a WASM
  port of that exact stack or a from-scratch JS reimplementation kept in
  sync with the Python original forever — real, ongoing engineering cost,
  not a quick fix.
- CuraEngine itself is a vendored native binary with a large profile
  library (`apps/slicer-service/profiles/`) — there is no realistic
  browser-side equivalent; a WASM slicing engine would be a different,
  much larger project, not an adaptation of what exists today.

## What actually fixes the crash

The crash is a hosting-tier problem, not an architecture problem: Render
free tier gives 512MB RAM per service; a complex real customer STL run
through DFM's ray-casting checks (worst case per `RISKS-AND-GOTCHAS.md`
G-3: "several GB" for a 100MB/~2M-triangle mesh) or through CuraEngine's
verbose-output-buffering (a newly-identified likely contributor, see the
full-codebase audit's `apps/slicer-service` findings) can exceed that
ceiling on ordinary, not-malicious input. Render Standard raises the
ceiling to 2GB per service for $25/mo each. That's the actual fix for the
actual problem — everything above is about why moving compute to the
browser wouldn't have been a substitute for it, only a much larger,
riskier project that still wouldn't remove the server-side crash risk.

Checked against the alternative of moving off Render entirely (AWS): the
Render tier upgrade is also the cheaper and faster option at this traffic
level — no migration, no new ops surface, live within minutes of the
decision being made.

## Recommendation

**Upgrade `slicer-service` and `dfm` to Render Standard (2GB, $25/mo
each = $50/mo total).** Leave `backend` on the free tier: zero real
crashes to date, and the full-codebase audit's `apps/backend` findings
are latency/scaling-shaped (blocking sync Supabase calls, missing
indexes, sequential-not-parallel DFM/slicer calls) — real issues worth
fixing in code, but not memory-pressure issues the way the other two
services' trimesh/CuraEngine work is. A uniform $75/mo (all three
upgraded) is a legitimate alternative if the team prefers not to
special-case one service, but the evidence doesn't require it.

Building a client-side DFM pre-check remains a real, worthwhile *product*
idea on its own merits (instant feedback before a slow server round-trip)
— but it's a UX project for later, explicitly not a fix for this
incident, and shouldn't be scoped or staffed as one.

## What was NOT researched here

Tier 1 of `ESTIMATION-ENGINE.md` (the in-house geometry estimator) is a
separate, already-scoped, already-large piece of work (P2-1/2/3 in
`TEAM-TASKS.md`, "largest unstarted chunk of engineering in the
codebase"). This research doesn't change its priority either way — it
was never going to fix today's crash regardless of when it ships, since
Tier 2 (the real slice) stays server-side under either design.
