# GCP Cloud Run — real per-request cost, `slicer-service` + `dfm`

Answers a direct founder question: how much compute does one request to
either service actually burn, and what does that project to at real
traffic? Pulled from Cloud Run's own metrics/logs on 2026-08-27 — not
guessed. Companion to `docs/GCP-CLOUD-RUN-DEPLOY.md` (the deploy runbook);
this doc is read-only observability, no config was touched to produce it.

## 0. Method and confidence

Two independent methods, cross-checked against each other:

1. **Cloud Monitoring, `run.googleapis.com/container/billable_instance_time`**
   (queried via the Cloud Monitoring REST API directly — `gcloud`'s stable
   CLI has no `time-series list` command; `alpha` isn't installed and can't
   be installed non-interactively in this environment). This is GCP's own
   billing-input metric: instance-seconds actually billed, DELTA per
   minute, summed across the query window. Cross-checked against
   `run.googleapis.com/container/cpu/utilizations` and
   `.../memory/utilizations` (both low, confirming these were small/simple
   test files, not stress tests) and `run.googleapis.com/request_count`
   (3 requests on `dfm`, 5 on `slicer-service` — matches the request logs
   exactly).
2. **`gcloud logging read` against Cloud Run request logs**
   (`httpRequest.latency` per request) — used to attribute the aggregate
   billable-instance-time to individual requests.

**Confidence: real numbers, small sample.** Only 2 real `/analyze` calls
per service exist in the data (plus health checks). Both were evidently
trivial test files — the slower `dfm` call still finished in 0.24s, and
`docs/RISKS-AND-GOTCHAS.md`/this repo's own `CLAUDE.md` already document
that a real customer STL can take vastly longer and use far more memory
(the whole reason this migration happened). **Treat every number below as
a floor, not a ceiling** — see §5.

## 1. Confirmed instance sizing (from `gcloud run services describe`)

Both services: **2 vCPU, 4Gi memory**, `--max-instances=2`, no
`--min-instances` set (scales to zero when idle — cold starts are real,
see §4).

## 2. Real pricing rates (Cloud Billing Catalog API, not guessed)

Looked up directly via `cloudbilling.googleapis.com` SKUs for the Cloud
Run service (`152E-C115-5142`), filtered to `asia-south1`:

| Resource | SKU | Rate |
|---|---|---|
| CPU | Services CPU (Request-based billing) | $0.000024 / vCPU-second |
| Memory | Services Memory (Request-based billing) | $0.0000025 / GiB-second |
| Requests | Requests | $0 up to 2,000,000/month, then $0.0000004/request ($0.40/million) |

**`asia-south1` is confirmed Tier 1 pricing** — its SKU is in the same
multi-region SKU as `us-central1`/`europe-west1`/etc., not a separate
higher-priced regional SKU (that pattern only shows up for the
*instance-based* billing SKUs, which apply to `--min-instances` idle time,
not used here since neither service sets a minimum).

**Free tier** (Google-published, aggregated per billing account per
month, applies across every Cloud Run service on the account —
confirmed via web search, not itself in the SKU catalog since it's
applied as an account-level credit): **180,000 vCPU-seconds, 360,000
GiB-seconds, 2,000,000 requests**.

Effective compute rate while both dimensions are billed together, at this
sizing (2 vCPU + 4Gi): **$0.000058 per instance-second** —
`(2 × $0.000024) + (4 × $0.0000025)`.

FX used throughout: **₹95/$1** (spot USD/INR was ~₹95.2 on 2026-08-26 per
market data; consistent with this repo's own budget doc already using
₹450 ≈ $4.73, i.e. ~₹95.1/$1).

## 3. Real observed data

### `slicer-service`

| Time (UTC) | Request | Status | Latency |
|---|---|---|---|
| 2026-08-26 12:34:33 | `GET /health` | 200 | 0.049s |
| 2026-08-26 12:39:40 | `GET /` | 404 | 0.003s |
| 2026-08-26 12:39:40 | `GET /favicon.ico` | 404 | 0.002s |
| 2026-08-27 03:51:46 | `POST /analyze` | 200 | **5.393s** |
| 2026-08-27 03:58:34 | `POST /analyze` | 200 | **0.272s** |

Total `billable_instance_time` over the window: **~13.1 instance-seconds**
— includes ~5.4s of cold-start/instance-creation overhead at first deploy
(12:34–12:36) plus the two real requests' billed time (~5.6s and ~0.3s,
each tracking its request's wall-clock latency almost exactly, since only
one request was in flight at a time).

### `dfm`

| Time (UTC) | Request | Status | Latency |
|---|---|---|---|
| 2026-08-27 03:50:29 | `GET /health` | 200 | 0.040s |
| 2026-08-27 03:52:08 | `POST /analyze` | 200 | **0.241s** |
| 2026-08-27 03:58:34 | `POST /analyze` | 200 | **0.011s** |

Total `billable_instance_time`: **10.9 instance-seconds** — but **10.4s of
that is the cold start** at 03:50 (first request after the instance had
scaled to zero: container start + Python/trimesh/scipy import). The two
actual `/analyze` calls only billed ~0.3s and ~0.1s respectively.

**Finding worth flagging on its own**: for `dfm` specifically, cold-start
overhead (10.4s) is over 40× the observed processing time of its slower
real request (0.24s). With `--min-instances` unset, any request arriving
after an idle scale-to-zero pays this cold-start tax in both latency *and*
billed compute — a bigger cost driver than analysis time itself at low,
spiky traffic. `docs/GCP-CLOUD-RUN-DEPLOY.md` §4 already names
`--min-instances=1` as the fix if cold starts become a QA annoyance; this
is the cost-side reason to consider it earlier than "QA annoyance" if real
traffic stays sparse and bursty.

## 4. Real per-request cost (Method: real measured duration × confirmed rate)

Cost per request = `duration_seconds × $0.000058` (both services, same
2vCPU/4Gi sizing). Using the two real `/analyze` calls per service as the
observed range:

| Service | Request | Duration | Cost (USD) | Cost (₹) |
|---|---|---|---|---|
| `slicer-service` | smaller real call | 0.272s | $0.0000158 | ₹0.0015 |
| `slicer-service` | larger real call | 5.393s | $0.0003128 | ₹0.0297 |
| `dfm` | smaller real call | 0.011s | $0.0000006 | ₹0.00006 |
| `dfm` | larger real call | 0.241s | $0.0000140 | ₹0.0013 |
| `dfm` | **cold-start tax** (one-time per scale-from-zero) | 10.4s | $0.0006032 | ₹0.0573 |
| `slicer-service` | cold-start tax | ~5.4s | $0.0003132 | ₹0.0298 |

**Headline numbers**: a real `slicer-service /analyze` call cost between
**~₹0.0015 and ~₹0.03** in this sample; a real `dfm /analyze` call cost
between **~₹0.00006 and ~₹0.0013** (plus a one-time ~₹0.057 cold-start tax
the first time an idle instance wakes up). All of this is individually
negligible — the real question is what it does at volume, §5.

Everything measured today (both services, all requests, cold starts
included: 13.1 + 10.9 = 24 instance-seconds) cost **≈$0.0014 (~₹0.13)**
total — deep inside the free tier (used 48 of 180,000 free vCPU-seconds
and 96 of 360,000 free GiB-seconds this month, so far).

## 5. Monthly projections at illustrative traffic levels

Assumption: each traffic unit below = **one `slicer-service /analyze` call
+ one `dfm /analyze` call** (a real customer flow hits both), using the
**larger observed real duration** for each service (5.39s slicer, 0.24s
dfm) as the per-request basis — i.e. this is still closer to a floor than
a ceiling, see caveat below. The 180,000 vCPU-s / 360,000 GiB-s / 2M
request free tier is **shared across both services** on this billing
account (confirmed: it's an account-level monthly credit, not per-service).

Per traffic unit: 11.26 vCPU-seconds, 22.52 GiB-seconds, 2 requests.

| Traffic | Units/month | vCPU-s/mo | GiB-s/mo | Requests/mo | Free tier? | Est. monthly cost |
|---|---|---|---|---|---|---|
| 50/day | 1,500 | 16,890 | 33,780 | 3,000 | Fully covered | **$0 (₹0)** |
| 200/day | 6,000 | 67,560 | 135,120 | 12,000 | Fully covered | **$0 (₹0)** |
| 1,000/day | 30,000 | 337,800 | 675,600 | 60,000 | **Exceeded** (vCPU-s by 157,800; GiB-s by 315,600) | **≈$4.58 (~₹435)** |

**The 1,000/day case is the number worth the founder's attention**: it
lands right next to the existing **$5 spend-guard cap**
(`fracktal-ops-5usd-cap`, 90% kill-switch at ~$4.25 — see
`docs/GCP-CLOUD-RUN-DEPLOY.md` §0). At that traffic level, Cloud Run
compute cost *alone*, using durations no worse than what's already been
observed, would sit close enough to the kill-switch threshold that other
usage that month (more/slower requests, `Requests` overage, any other
GCP usage on the same billing account) could trip it. This isn't a
prediction that 1,000/day is imminent — it's a concrete data point for
sizing the budget/kill-switch cap once real traffic exists, and for
deciding whether `--max-instances=2` (which bounds burst concurrency, not
monthly total) needs a companion monthly-volume conversation.

## 6. Caveats — read before treating any number above as a forecast

- **The test files were trivial.** A 0.01–5.4s request is nowhere near
  the "100MB-class STL that occupied several GB and OOM'd `dfm` twice on
  Render" scenario this whole migration was built to survive
  (`docs/RENDER-VS-GCP-COMPARISON.md`, `docs/GCP-CLOUD-RUN-DEPLOY.md` §1).
  A real, complex customer upload could plausibly run 10–100× longer per
  request than the durations used above — which scales the §5 projections
  linearly (a 1000/day traffic level with real 50-second slices instead of
  5.4-second ones would be ~10× the compute cost shown, i.e. comfortably
  past the $5 cap on compute alone).
- **No triangle-count ceiling exists on either service** (repeated from
  `docs/GCP-CLOUD-RUN-DEPLOY.md` §8) — so worst-case per-request duration
  today is unbounded, not just "larger than observed."
- **Cold starts recur** every time an instance scales from zero after an
  idle gap, since neither service sets `--min-instances`. Real traffic
  that arrives in a bursty pattern (most likely shape for early customer
  traffic) will pay the cold-start tax far more often than a steady-load
  model implies — §5's projections don't add extra cold-start events
  beyond the two already folded into the "larger observed duration" pick.
- **Sample size is 2 real `/analyze` calls per service.** This is Cloud
  Run's own ground-truth billing metric, not a simulation — but it is not
  a statistically meaningful sample. Re-run the same queries
  (`run.googleapis.com/container/billable_instance_time`,
  `.../cpu/utilizations`, `.../memory/utilizations`, `run.googleapis.com/
  request_count`) after a real QA/traffic window to replace floor
  estimates with real averages and a real p95/p99 tail.

## 7. Queries used (read-only, safe to re-run any time)

Cloud Monitoring (REST, since `gcloud`'s stable CLI has no time-series
list command and `alpha` can't install non-interactively):

```
GET https://monitoring.googleapis.com/v3/projects/calm-segment-184114/timeSeries
  ?filter=metric.type="run.googleapis.com/container/billable_instance_time"
          AND resource.labels.service_name="slicer-service"
  &interval.startTime=<RFC3339>&interval.endTime=<RFC3339>&view=FULL
Authorization: Bearer $(gcloud auth print-access-token)
```

(swap `service_name` for `dfm`, and the metric type for
`.../cpu/utilizations`, `.../memory/utilizations`, or
`run.googleapis.com/request_count` — note `request_count` is NOT under
`container/`, it's `run.googleapis.com/request_count` directly.)

Cloud Run request logs:

```
gcloud logging read 'resource.type="cloud_run_revision" AND resource.labels.service_name="slicer-service" AND httpRequest.latency:*' \
  --project=calm-segment-184114 --limit=100 --freshness=2d \
  --format="table(timestamp, httpRequest.requestMethod, httpRequest.requestUrl, httpRequest.status, httpRequest.latency)"
```

Pricing (Cloud Billing Catalog API — the authoritative source, not the
marketing pricing page which doesn't cleanly separate Tier 1/Tier 2 by
region in a fetchable way):

```
GET https://cloudbilling.googleapis.com/v1/services   # find "Cloud Run" -> 152E-C115-5142
GET https://cloudbilling.googleapis.com/v1/services/152E-C115-5142/skus?pageSize=5000
Authorization: Bearer $(gcloud auth print-access-token)
```
