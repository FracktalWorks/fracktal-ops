# PR Review Rubric — fracktal-ops

The standard every PR is reviewed against — by humans and by the Claude
review agent (`.github/workflows/claude-pr-review.yml`, local
`pr-reviewer` subagent). The agent reads this file first; keep it current.

## Verdicts

- **APPROVE** — no blocking findings; nits allowed as comments.
- **REQUEST CHANGES** — one or more blocking findings, each with
  file:line evidence and a concrete failure scenario. Never block on
  style-only opinions.

## Blocking findings (any one blocks)

1. **Fake numbers in a customer path.** Any price, time, or mass shown to a
   user that did not come from `/pricing/calculate` or a real slicer
   response. (Precedent: a `setTimeout` mock shipped ₹50.42 for every part.)
2. **Hardcoded business values.** New margins, rates, thresholds, factors,
   or charges as literals in code. They belong in `EngineSetting` /
   `ProcessParameter` / `DfmRule` / `PostProcessingCharge` (admin-editable);
   code constants are only the documented fallback layer in
   `pricing_engine.py` / `process_models.py`.
3. **Missing required tests** (see test matrix below) for changed logic.
4. **Physics regressions.** The behavioral invariants pinned in the test
   suites must hold: FDM priced from slicer output only; mass = extruded
   volume × material density (never PLA-normalized); DLP machine time is
   height-only; SLS/MJF support cost is exactly 0; vacuum-casting unit price
   amortizes the mold; material override → printer rate → default precedence.
5. **Schema drift risk.** As of 2026-08-05 this repo has real migration
   history (`apps/backend/prisma/migrations/`, baselined `0_init`) — a
   `schema.prisma` edit **must** come with a matching migration file
   generated via `uv run prisma migrate dev --name <description>`, not a
   bare `uv run prisma db push`. Reject a PR that changes `schema.prisma`
   without a new file under `prisma/migrations/`. For a rename (table or
   column): `migrate dev` diffs by structure, not name, and *will*
   generate a drop+create for a rename exactly like `db push` used to —
   the safe order is still SQL first (`ALTER TABLE ... RENAME`) against
   the real DB, then `prisma migrate resolve --applied <name>` to mark a
   hand-written migration as already-applied, never let migrate generate
   and auto-run a rename. Also flag: additive-only changes without an
   explicit, verified-empty data-loss note, and no divergence between
   `prisma/migrations/`'s latest state and the live DB (`uv run prisma
   migrate status` should say "up to date" — a real check, not a
   claim, per the H2 incident 2026-08-04 where "verified live" turned out
   to mean nobody had actually checked).
6. **Security regressions.** New unauthenticated route touching PII/pricing;
   secrets in code or committed `.env`; widening CORS; weakening the
   JWT-required startup check.
7. **Forbidden zones touched.** Anything under
   `apps/slicer-service/bin/squashfs-root/**` (vendored Cura AppImage);
   deleting quality profiles without replacement.
8. **Tooling violations.** `pip install` instead of `uv` in Python services;
   frontend deps added to the wrong workspace; new service ports conflicting
   with 8001/8002/8006/8080.

## Required tests by area (the test matrix)

| Changed area | Required |
|---|---|
| `apps/backend/app/services/pricing_engine.py`, `process_models.py` | New/updated cases in `test_pricing_engine.py`; pure-function style (no DB); pin the *behavioral invariant*, not exact rupees |
| `apps/backend` routes | Route-level test or documented live verification (curl/httpx transcript in PR) incl. auth-guard check for new endpoints |
| `apps/slicer-service/geometry.py`, `materials.py` | Cases in `test_geometry.py`; synthetic G-code fixtures with exact expected values; material XML loads against the real vendored files |
| `apps/slicer-service/slicer.py` | Mock-subprocess test asserting the CuraEngine CLI args changed as intended |
| `apps/dfm` (`main.py`, `checks/*.py`) | **Not reachable from a `fracktal-ops` PR diff** — `apps/dfm` is a git submodule pinned to `FracktalWorks/DFM-Engine`; a `fracktal-ops` PR can only bump the pinned SHA (`git add apps/dfm`), never edit the code directly. Review the submodule bump like a dependency upgrade: check what changed in `FracktalWorks/DFM-Engine` between old/new SHA, confirm its own `test_dfm.py` passed there, and re-run the local integration smoke test (upload → DFM panel) against the new pin. Actual DFM checks/scoring changes get reviewed as PRs in the DFM-Engine repo itself. |
| `apps/frontend` money path (stores, `api.ts`, `InlinePartCard`) | `npx tsc --noEmit` clean always; Vitest cases once E4 lands — until then, a manual verification transcript in the PR description |
| `schema.prisma` | Regenerated client committed implication noted; seed updated if new config keys |

**What "best-level" test cases look like here:**
- Test the *invariant*, not the constant: `assert dlp_wide == dlp_thin`
  (height-only law) survives retuning; `assert price == 1130.42` breaks the
  moment finance edits a dial.
- One test per failure mode you fixed — every bug gets a regression pin
  (the ₹50.42 mock would have been caught by "Calculate calls /pricing/calculate").
- Fixtures over mocks where physics is involved (synthetic G-code, trimesh
  primitives, real vendored material XMLs).
- Edge rows: quantity 0/1, empty geometry, unknown material/process/printer,
  missing optional fields (old cached slicer responses without
  `filamentVolumeMm3`).

## Review method (for the agent and humans)

1. Read this file + `CLAUDE.md` (known backlog/landmines) before the diff.
2. Read the full files around changed hunks — not the diff alone; most real
   bugs live in the interaction with unchanged code.
3. For each candidate finding, try to refute it first; report only findings
   that survive with file:line + a concrete failure scenario.
4. Check the PR description contains verification evidence (test run output
   or a live transcript). "Tests pass" without which tests is not evidence.
5. Summarize: verdict, blocking findings (ranked), non-blocking suggestions
   (max 5, deduplicated), and missing-test list mapped to the matrix.
