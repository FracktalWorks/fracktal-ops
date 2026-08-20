# DFM pipeline: sequencing + per-process standardization plan

**Status: researched 2026-08-20, ready to implement.** Two questions the
founder asked together, researched together because they turned out to
be tightly coupled: (1) *when* in the customer flow should DFM run —
before or after process/material selection, relative to the Calculate
button and the real slicer-service call — and (2) what does DFM need
architecturally to give correct, standardized results for SLA/SLS/MJF,
not just FDM. Both were traced against live code (two independent
research passes, cross-checked against each other), not assumed from
docs — several existing doc claims turned out to be stale and are
corrected inline below.

## Part 1 — the current pipeline has four separate DFM calls, and two of them disagree

Traced end to end, live code:

| # | Trigger | Thresholds used | Material-aware? | Gates anything? |
|---|---|---|---|---|
| Upload quick badge | automatic, the instant a file is uploaded, before any config step | hardcoded 45°/2mm | No — the shared backend helper has no `materialKey` parameter at all | Drives the Confirm-button gate (see the bug below) |
| Upload audit call | automatic, same time, backend-only | hardcoded 45°/2mm | No | Nothing — frontend never reads this response (known, already-documented gap) |
| Calculate-time (the real, binding one) | customer clicks Calculate, after every wizard step including material is complete | DB-configured `DfmRule` rows, scoped by process family + material id | Yes, via DB config (not `apps/dfm`'s own material-physics table) | Hard 400 block below score 30, price surcharges, snapshotted onto the quote |
| "Full DFM Report" | opt-in, customer clicks a separate button | `apps/dfm`'s own real material-physics thresholds | Yes, directly | Nothing — display-only |

**The live bug**: `InlinePartCard.tsx`'s Confirm button is disabled by
`isDfmFail` (the stale upload-time badge, computed once and never
refreshed when material changes) **AND** the Calculate-time verdict,
combined. Since the two use different threshold sources and the
upload-time one never updates, a part can genuinely pass the real,
material-aware Calculate-time check and still be blocked from Confirm by
a wrong number computed before the customer had picked a material. This
is not a multi-process-launch problem — it can happen today, on ordinary
FDM orders, whenever a material's real wall-thickness/overhang threshold
differs from the generic 2mm/45° badge default.

**Also corrects a stale doc claim**: `CLAUDE.md` backlog item #22 says
`materialKey` "never reaches" the customer-portal DFM call. That's now
only half true — the opt-in "Full DFM Report" path was fixed at some
point and does pass it correctly. The automatic badge and the
Calculate-time gate still don't use `apps/dfm`'s own material-physics
table (Calculate-time gets material-awareness a different way, through
DB `DfmRule` config) — the structural gap is real, just narrower than
documented.

## Part 2 — recommended sequencing: keep the eager check, stop trusting it for gating

Four designs were weighed against real scenarios (non-manifold mesh
found early vs. late, a part later ordered under a different process,
upload latency on a slow connection, and the live trust bug above).
**Recommendation: keep the eager upload-time check for what it's
actually good at (instant, non-blocking mesh-integrity feedback — this
doesn't depend on material/process anyway), add a real re-check once
material is selected, and make that re-check — not the stale badge —
the only thing gating Confirm.**

This isn't a rebuild. The infrastructure already exists for a different
reason: `apps/dfm/analysis_cache.py` caches by file SHA-256 with a
15-minute TTL, so a second `/analyze` call on the same file after
material selection is cheap (skips mesh parsing and the expensive
auto-orient search). It was built for "customer toggles between
materials" — reusing it for "re-check after material is chosen" is the
same mechanism, not new cost.

**Implementation, four small changes, no new infrastructure:**
1. `apps/backend/app/services/dfm_engine.py` — add an optional
   `material_key` parameter to `analyze_with_dfm_engine()`, forwarded to
   `apps/dfm`'s `/analyze` as `materialKey` (the opt-in Full Report path
   already proves this call shape works). Closes the structural gap for
   every caller at once.
2. `InlinePartCard.tsx` — on completing the material wizard step, fire a
   background re-check using the same call the "Full DFM Report" button
   already uses, with the real `materialKey`. This becomes the
   authoritative badge, superseding the upload-time one.
3. `InlinePartCard.tsx`'s Confirm-disable condition — drop the stale
   upload-time `isDfmFail` from the check entirely; gate only on the
   Calculate-time verdict (already correct) or the new post-material
   re-check.
4. Leave the eager upload-time call exactly as it is today — it's
   already non-blocking (confirmed: it runs concurrently with the
   upload, doesn't add latency) and still useful for what it catches
   (mesh integrity) before the customer invests time configuring.

## Part 3 — DFM per-process standardization (SLA/SLS/MJF, when they launch)

**Corrects the standing backlog assumption.** The existing plan ("wire
per-process thresholds through the already-existing `DfmRule` table, no
new schema needed") is only half right. `DfmRule` is real and already
scoped by process family — but it only gates a *pricing decision made
after* a measurement happens. `apps/dfm` itself (the service that
produces the customer-visible 0–100 score) has **zero process concept
anywhere in its API or schema** — wiring `DfmRule` alone would leave the
customer-facing score FDM-shaped for every process forever, visibly
disagreeing with whatever the backend pricing gate decides behind it.

**A genuinely dead field, found in the same trace**: `dfm_policy.py`'s
`clearance` check is hardcoded to `999.0` in `pricing.py` and nothing
ever overwrites it — any `DfmRule` configured against `clearance` can
never fire, for any process, today. Related: `dfm_engine.py` sends
`clearanceLimit`/`powderEscapeLimit` to `apps/dfm`'s `/analyze`, but that
endpoint's real signature doesn't declare those parameters — FastAPI
silently drops them. There is no live SLS-clearance computation anywhere
in the stack; this should be fixed or the check removed, not left
half-wired.

**Per-check verdict, FDM baseline vs. SLA/SLS/MJF** (full detail and
file:line evidence available on request — summarized here):
- **Keep unchanged for every process**: Mesh Integrity, Build Volume,
  Sharp Corners.
- **Same check, different threshold numbers only**: Wall Thickness
  (FDM ~0.8–1.2mm, SLA ~0.5mm, SLS/MJF ~0.7–1mm), Cavity Access
  (different diameter/depth ratio), Bridge Span/Overhang for SLA
  (different angle, no strict FDM convention).
- **Disable/zero-weight for powder-bed processes (SLS/MJF)**: Overhang,
  Trapped Overhang, Bridge Span, Warping Risk — none of these mechanisms
  apply when loose powder supports every surface and the bed is
  thermally uniform.
- **Needs genuinely new logic, not just new numbers**: a real
  powder-escape check for SLS/MJF Cavity Access — today's
  diameter/depth≥5 heuristic is a crude proxy, not derived from powder
  angle-of-repose or vibration-assisted drainage. This is the one item
  that's real engineering work, not configuration.

**A real scoring-model trap, worked through the actual formula**:
severity per category is an unweighted sum with no normalization —
disabling FDM-only checks for SLS silently shrinks Support Risk's
effective ceiling from 30 points to roughly 18 (since only Cavity Access
remains, capped at 0.6 of the category max), not because SLS parts are
actually safer, but because fewer checks remain to accumulate severity.
Left unflagged, this would quietly loosen the `DFM_LEAD_THRESHOLD` gate
for SLS/MJF parts relative to FDM. **Do not ship "just disable the
FDM-only checks" without also surfacing the shrunk ceiling in the report**
(an explicit `"applicable": false` per check, not silent).

**Phased plan:**
- **Phase 1** (low effort — numbers only): add a `process_family`
  parameter to `apps/dfm`'s `/analyze`, extend `material_thresholds.py`'s
  lookup to be process-aware, thread `Process.family` (already a real DB
  column) through from the backend. Covers Wall Thickness, Build Volume,
  Sharp Corners, and the numeric side of Overhang/Bridge Span.
- **Phase 1.5** (low-medium effort): properly disable the FDM-only
  checks for powder-bed processes with explicit "N/A" reporting, not
  silent omission — this is what prevents the scoring trap above.
- **Phase 2** (real engineering, higher effort): the actual powder-escape
  geometry logic for SLS/MJF Cavity Access, and fix or remove the dead
  `clearance` field.

**Connection between Part 2 and Part 3**: once the Part-2 sequencing fix
lands, the post-material re-check becomes the single authoritative DFM
call point in the customer flow — the natural place to dispatch
process-family-specific check logic from, instead of today's four
scattered call sites. Sequencing should land first; process-awareness
builds on top of it, not in parallel with a moving target.

## What this doesn't cover

FDM is still the only live orderable process — none of Part 3 is urgent
today. Part 2's Confirm-gate bug **is** live today and should be treated
as a real, standalone bug fix, independent of when Part 3 gets staffed.

