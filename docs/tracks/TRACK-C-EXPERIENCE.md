# Track C — Experience

**You own:** the customer flow, the admin console, and the internal portal.
**One-line mission:** make a correct price legible, and a failing part recoverable.

> **[Unreconciled conflict, `fix/architecture-beta`, 2026-07-31]** "The admin
> console" and "the internal portal" are listed here (and phased separately
> below — admin weeks 9–12, internal weeks 15–16) as if still two distinct
> surfaces to build. This branch already merged them into one role-gated
> `/dashboard` shell (`DashboardLayout.tsx`) — same conflict as
> `docs/TARGET-ARCHITECTURE.md` §9's "three-portal split... stays" line,
> raised with the founder verbally, relayed answer was to keep the merge.
> Whoever picks up this track's admin/internal tickets should treat them as
> "extend the existing merged `/dashboard`," not "build a separate portal."

> **Agent prompt:** read `docs/START-HERE.md`, then this file. Work the next
> unchecked ticket in order. Read every contract under *Contracts I consume*
> before writing code. Build against MSW mocks — never wait for a real endpoint.

---

## Paths I own

```
apps/frontend/**
```

## Paths I must not edit

```
apps/frontend/src/lib/api/generated/**   ← generated; run `npm run gen:api`
apps/backend/**, apps/estimator/**, apps/slicer-service/**   ← Tracks A and B
```

## Contracts

**I consume:** [`pricing-quote.md`](../contracts/pricing-quote.md) ·
[`orders.md`](../contracts/orders.md) ·
[`admin-config.md`](../contracts/admin-config.md)

**I produce:** nothing other tracks depend on — which means **you are never a
blocker and never blocked.** Build every screen against MSW handlers generated
from the contract examples, and swap to real endpoints at Friday checkpoints.

**My fakes:** `apps/frontend/src/mocks/` — MSW handlers per contract, committed.

---

## Read first

[`UX-SPEC.md`](../UX-SPEC.md) is your spec — wireframes and interaction rules for
every screen below. `PRICING-ENGINE-SPEC.md` §5 covers the admin console
structure.

---

## Tickets, in order

### Phase 0 — foundation *(weeks 1–2)*

- [ ] **C0-1 · Adopt React Query** · 3 d
  It is installed and mounted with **zero call sites**. Move all server state to
  `useQuery`/`useMutation` with typed keys; Zustand keeps client-only state.
  **Delete the localStorage ↔ backend debounce sync in `projectStore`** — a 1 s
  timer whose failure path is `console.warn` (audit P2-4).

- [ ] **C0-2 · Generated API client** · 1 d
  `npm run gen:api` from the backend's OpenAPI schema. Nobody hand-writes types
  that mirror the backend again. Wire it into CI so drift is a compile error.

- [ ] **C0-3 · Delete dead components** · 1 d
  `MainLayout`, `Sidebar` (it links to routes that no longer exist),
  `JobItemDrawer`, `PartConfigDrawer`, `ConfigSelector`, `StickyCartSummary`.
  ⚠️ `PartConfigDrawer` and `PartCard` are the **only** users of `UnitsSelect` —
  preserve that component, you need it for C1-2.

- [ ] **C0-4 · MSW mocks from the contracts** · 2 d
  Handlers for every endpoint in the three contracts you consume, using their
  documented examples. This is what unblocks the next 16 weeks.

### Phase 1 — the customer flow *(weeks 3–8)*

- [ ] **C1-1 · Part card state machine** · 4 d
  The five states from `UX-SPEC.md` §1.2 — uploading, analysing, needs-config,
  priced, blocked — visually unmistakable and independently async.
  **Surface `analysisError` / `dfmError`**: the upload response has carried them
  since the audit's P0-2 fix and the frontend has never read them. Inline error
  with **[Retry]**, never a silent `null`.

- [ ] **C1-2 · Units confirmation** · 2 d 🔒 **small ticket, enormous value**
  When the estimate returns `unitWarning`, ask: *"This part is 84 × 40 × 22 — is
  that millimetres or inches?"* with a live-updating preview. Send the resolved
  `scale` on every subsequent call.
  ⚠️ Today there is **no units handling in the live flow** — an inch-authored STL
  quotes 16,387× wrong on volume (`RISKS-AND-GOTCHAS.md` G-1).

- [ ] **C1-3 · Orientation choice** · 2 d 🔒
  Show DFM's recommendation with its **real** score delta and the price impact.
  Let the customer accept or decline; a decline re-estimates in their pose.
  Orientation is a priced parameter, not a suggestion (G-2).

- [ ] **C1-4 · Configurator polish** · 3 d
  Keep the stepper. Add: jump-back to any completed step (which **invalidates the
  price** rather than showing a stale one), a plain-language *why* on every option,
  process-filtered materials, and recommendations from
  `lib/applicationMapping.ts` — which already exists and is never surfaced.

- [ ] **C1-5 · Price breakdown** · 2 d
  Collapsed by default, one click to open. Render `breakdown[].basis` and
  **`resolvedFrom`** — that provenance is what makes a price explainable.
  Show the "sliced with CuraEngine on ⟨machine⟩" trust line, say so explicitly
  when `minimumApplied`, and show unit price dropping with quantity.

- [ ] **C1-6 · Estimate vs confirmed** · 2 d 🔒
  Label the live number **"estimate"** and the sliced one **"confirmed"**. When
  they differ beyond a threshold, say so rather than silently swapping the number.
  Render `status: provisional` as *"indicative — confirmed within 1 hour"* (G-6).

- [ ] **C1-7 · DFM failure & expert help** · 3 d 🔒
  `UX-SPEC.md` §1.5. Self-serve fixes first (auto-orient with the real delta,
  material switch), then the human hand-off rendering `gate.helpChannels` — chat,
  call, email, with the SLA. Use `checks[].faceIndices` for the **3D overlay
  highlighting failing geometry**; the data already exists and only the public
  tool uses it.

- [ ] **C1-8 · Checkout** · 4 d 🔒
  `UX-SPEC.md` §1.6. GSTIN capture, delivery, payment, account-creation opt-in.
  **The displayed total renders the server's numbers** — never a client
  computation. Handle payment failure, retry and abandonment states.

- [ ] **C1-9 · Quote accept / reject** · 2 d
  `/quote/:id` with accept → order and reject → reason capture.

- [ ] **C1-10 · Money-path test coverage** · 4 d 🔒
  Vitest + RTL + MSW across upload → configure → price → order. One Playwright
  E2E against the running stack. The frontend has **zero tests** today.

### Phase 2 — the admin console *(weeks 9–12)*

- [ ] **C2-1 · Console shell + Global tab** · 3 d
  Render settings **from the API description** — `unit`, `minValue`, `maxValue`,
  `description`, `lastChanged`. No hardcoded field lists.

- [ ] **C2-2 · Staged edits + impact preview** · 3 d
  Edits stage until Save; one atomic `apply`. Render the preview: sample-part
  delta and 30-day backtest **before** committing. This is what makes it a
  console rather than a settings form.

- [ ] **C2-3 · Technology tabs** · 5 d
  One tab per process, identical inner structure, generated from
  `ProcessParameter`. Machines, materials, parameter sets, post-processing, DFM
  gate. Adding a sixth technology must require **no frontend change**.
  Volume-based processes (SLA/SLS/MJF/DMLS) show the rate set in `UX-SPEC.md`
  §3.2b: **`costingMode` radio that disables the fields it doesn't use** (so
  machine cost can't be double-counted), billing-basis selector, ₹/kg → ₹/cc
  conversion at the form, and the **derived machine-time arithmetic shown live**
  — there is no "hours per part" input anywhere.

- [ ] **C2-4 · Machine & material editors** · 3 d
  Validated profile-key dropdowns from `GET /estimator/profiles` — never free
  text. Show derived `effectiveRatePerHour`, calibration status, and a visible
  warning on `qualityProfileIsBorrowed`.

- [ ] **C2-5 · Go-live checklist + audit log** · 2 d
  Readiness checks with blocking items and the `quote_on_request` waiver; audit
  log with old → new and one-click revert.

- [ ] **C2-6 · Exposure widget** · 1 d — live-quote value priced at superseded
  material rates (G-17).

### Phase 3 — internal portal & operations *(weeks 13–18)*

- [ ] **C3-1 · Internal dashboard with SLA clock** · 3 d — the work queue from
  `UX-SPEC.md` §2.2; overdue leads visible.
- [ ] **C3-2 · Lead detail & quote builder** · 4 d — margin override **requires a
  reason**; re-slice on parameter change.
- [ ] **C3-3 · Production board** · 5 d — the Kanban from `UX-SPEC.md` §2.5, with
  **the quoted orientation on every job card** (G-24) and actuals capture on
  completion.
- [ ] **C3-4 · Build economics & volume breakdown** · 2 d — for powder-bed:
  "this part occupies 6 % of a build costing ₹42,000", the **packing ratio** next
  to part vs bounding-box volume (0.13 explains why occupancy exceeds material
  cost), and the batch re-quote action (G-12).
- [ ] **C3-5 · Orders list + board + tracking** · 3 d
- [ ] **C3-6 · CRM UI** · 4 d
- [ ] **C3-7 · Component decomposition** · 5 d — `CustomerHomePage` (1641 lines)
  and `InlinePartCard` (1439) split per `TARGET-ARCHITECTURE.md` §8.2; no file
  over ~400 lines. **Do it alongside this feature work, never as a standalone
  big-bang refactor.**
- [ ] **C3-8 · Repair & split UX** · 3 d — before/after diff for repair; section
  preview and joining cost for splits.

---

## Watch out for

| | |
|---|---|
| **You are never blocked** | Every endpoint you need has a contract and a mock. If a real endpoint isn't ready, that is not a reason to stop. |
| **Never compute money** | Render what the server returns. If you find yourself multiplying a unit price by a quantity, stop — the server already did it, and rounding differs (G-15). |
| **Two God components** | 1641 and 1439 lines, zero tests, highest churn in the repo. Decompose as you touch them; don't schedule a refactor sprint. |
| **Don't hand-write API types** | Generated only. Drift should break the build, not production. |
| **Read the errors you're given** | `analysisError`, `dfmError`, `unitWarning`, `settingsEcho.divergences`, `fallback.reason` — all exist in the contracts specifically so you can tell the customer something true. |
