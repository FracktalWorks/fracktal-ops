# docs — agent contract

Owns product scope, specs, the work plan and runbooks. Start at `START-HERE.md`.

- `contracts/*.md`: frozen interfaces between tracks. Changing one needs all
  three track owners' approval; propose, don't edit.
- `tracks/TRACK-*.md`: per-engineer ticket lists that double as status boards.
- `TEAM-TASKS.md` (day-to-day board) and `PROGRESS.md` (log): add to these
  instead of creating a new `.md` per proposal.
- `GCP-CLOUD-RUN-DEPLOY.md`, `CLOUDFLARE-PAGES-DEPLOY.md`,
  `DATABASE-BACKUP-DISASTER-RECOVERY.md`: runbooks for humans. Agents may
  correct them but never run their commands.
- `research/`: measured corpora and prototypes; don't regenerate CSVs by hand.

No build or tests. Check that every `file:line` or command you cite still exists.
