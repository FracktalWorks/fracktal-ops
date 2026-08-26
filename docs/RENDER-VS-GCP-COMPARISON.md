# Render vs. GCP Cloud Run — `slicer-service` + `dfm` only

**Decided 2026-08-26: moving `slicer-service`+`dfm` to Cloud Run.** `frontend` (Cloudflare Pages) and `backend` (Render) are staying where they are. Migration execution tracked in `docs/TEAM-TASKS.md`'s OPEN DECISION section — not started yet.

| | Render Standard | GCP Cloud Run |
|---|---|---|
| Cost at current traffic | $50/mo flat (2 services × $25) | ~$0/mo — free tier (180K vCPU-s + 360K GiB-s/mo) covers an estimated ~100 req/day at 20s/4GB comfortably |
| Memory per request | Fixed 2GB ceiling | Configurable, 4-8GB+ at similar or lower cost — more headroom against the exact OOM already hit twice |
| Cold start | None on Standard | Real, mitigable with `min-instances=1` if needed |
| Migration effort | None (already there) | Real, one-time (gcloud/IAM/Artifact Registry, new runbook) |
| Doesn't fix either way | — | The triangle-count ceiling / byte-bounded cache from `SCALING-AND-COMPLEXITY-ANALYSIS.md` — still needed regardless of platform |

Cheaper and directly targets the actual failure mode (a hard memory wall), not just cheaper hosting. Worth revisiting if traffic grows enough that pay-per-use stops being cheaper than a flat fee.
