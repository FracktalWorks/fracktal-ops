# Compute Scaling Architecture — bulk concurrent uploads

**Status:** PROPOSAL — for founder review before any implementation work
starts. No infrastructure was changed to produce this doc (no
`--max-instances`/`--concurrency`/`--memory`/`--cpu` edits, no new GCP
resources provisioned) and no application code was changed — per this
repo's established discipline (plan → audit → doc → human sign-off →
build; see the `slicer-pricing-architecture` skill for the same pattern
applied to the pricing engine).

**Author:** Engineering (with Claude), 2026-08-27
**Reviewers:** _add yourselves_
**Companion docs:** `docs/GCP-CLOUD-RUN-DEPLOY.md` (the migration this
audit follows on from), `docs/GCP-CLOUD-RUN-COST-ANALYSIS.md` (pricing
methodology reused here), `docs/SCALING-AND-COMPLEXITY-ANALYSIS.md` (the
triangle-ceiling/cache-eviction findings this doc turns into a concrete
proposal).

> **Platform note, 2026-09-09**: written when `backend` still ran on
> Render (this doc's own "not moving" framing was accurate then —
> `slicer-service`/`dfm` had just migrated to Cloud Run, `backend` hadn't
> yet). `backend` has since fully migrated to Cloud Run too. A decision was made
> to decommission Render (delete every service), but actual deletion is pending manual
> verification. That makes this doc's
> **"Render tier bump" option (§3.8 and elsewhere) moot** — `backend`
> already got a full platform migration instead of a tier bump on the old
> platform. The doc's actual recommendation — async ingestion (`backend`
> returns 202 immediately) + a Cloud Tasks queue in front of
> `slicer-service`/`dfm` — is unaffected by which platform `backend` runs
> on and remains the live, unimplemented proposal (see `docs/TEAM-TASKS.md`).
> `docs/RENDER-DEPLOY.md`/`docs/RENDER-VS-GCP-COMPARISON.md`, cited
> throughout below, are themselves deleted — read every Render mention as
> historical context for the numbers/decisions at the time, not current state.

**The question this doc answers:** what does the architecture need to
look like to handle 50-100 users uploading mid-to-large STL files
concurrently/in bulk, without stalling or crashing — and what should
change now vs. later.

---

## Top-line recommendation

**Don't scale today's synchronous request-response pipeline — replace it
with async ingestion + queued processing, and fix `apps/backend` first,
not `apps/slicer-service`/`apps/dfm`.** The single biggest bottleneck
found in this audit is not on Cloud Run at all: `apps/backend` already
supports up to 50 files in one upload call
(`apps/backend/app/api/routes/upload.py:24`), fans every one of them out
**unthrottled** via `asyncio.gather` (`upload.py:195`), reads each file's
full bytes into memory before forwarding them anywhere
(`upload.py:100`), and runs as a **single Render Free instance — 512MB
RAM** (`docs/RENDER-DEPLOY.md:11-12,68`, confirmed still the deployed
tier, not upgraded by the Cloud Run migration which explicitly left
`backend` in place). A handful of concurrent users each uploading a
normal-sized batch will exhaust that 512MB before either downstream
Cloud Run service is ever meaningfully stressed. Fixing `slicer-service`/
`dfm` capacity alone, as the question is framed, solves the wrong end of
the pipe first.

The right shape is: **`backend` accepts a bulk upload immediately (202),
stores the files, and returns** — real slicer/DFM processing moves to a
background worker triggered off a rate-limited GCP-native queue (Cloud
Tasks, recommended over Pub/Sub — see §3), which is also the mechanism
that finally builds the "concurrency-limit guard" `slicer-service` has
been waiting on since it was deliberately deferred
(`docs/TEAM-TASKS.md:310-312`). This reframes "handle 100 concurrent
users" from "process everything synchronously, fast enough that nobody
notices" (expensive, and still risks Cloud Run 180s timeouts on genuinely
heavy files — see §1.5) into "accept everything immediately, drain the
queue at a sustainable, cost-bounded rate, show progress" (cheap, and
matches how `UploadedFile.analysisStatus` was already modeled —
`pending → analyzing → ready/error`, `schema.prisma:350,589-594` — years
before this audit, just never wired to reflect real async progress
because nothing has ever taken long enough on the request path for
"analyzing" to be observable).

**Biggest single risk found**: `apps/backend`'s 512MB Render Free
instance, not Cloud Run capacity. Even the queue proposal in §3 doesn't
fully neutralize this — enqueueing is cheap, but `backend` still buffers
full file bytes per upload today (§1.4) — so a Render tier bump and a
streaming-read fix for `upload.py` are both **prerequisites**, not
optional polish, for any real increase in concurrent bulk traffic. This
is flagged as day-one work in §6, ahead of the queue build itself.

---

## 1. Current architecture, verified against real code

### 1.1 Request path for one file, today

```
Browser (apps/frontend/src/lib/api.ts:130 uploadFiles())
  --POST /files/upload, awaits full response-->
Backend (apps/backend/app/api/routes/upload.py, Render, single instance, 512MB)
  --await asyncio.gather(analyze_slicer(), analyze_dfm())  [upload.py:133-136]
  --httpx.AsyncClient, 300s timeout each-->
     slicer-service /analyze  (Cloud Run, 2vCPU/4Gi, max-instances=2)
     dfm /analyze             (Cloud Run, 2vCPU/4Gi, max-instances=2)
  <--JSON response--
  --response only returned to browser once BOTH finish--
```

The customer's browser blocks on the full round trip: upload → backend
buffers the file → backend calls both Cloud Run services → both finish →
backend responds. Nothing in this path is async from the *user's*
perspective, even though the two downstream calls run concurrently with
each other.

### 1.2 Bulk upload already exists, and already fans out unthrottled

This is the most consequential code-reading finding in this audit, and
it directly reframes the question — the founder's "50-100 users
uploading in bulk" is not a hypothetical new load pattern the app has
never seen; it's a stress **multiplier** on a batch primitive that
already ships:

- `MAX_FILES_PER_UPLOAD = 50` (`upload.py:24`) — a single `/files/upload`
  call already accepts up to 50 files.
- `results = await asyncio.gather(*(process_single_file(f, request) for f
  in files))` (`upload.py:195`) — every file in that batch is processed
  **concurrently, with no cap**, and each `process_single_file` internally
  fires its own concurrent slicer+DFM pair (`upload.py:133-136`).

So one user submitting a 20-file batch today generates **20 concurrent
`slicer-service` requests and 20 concurrent `dfm` requests** the instant
the request lands — not 1. At 50-100 *users* doing this simultaneously
with even modest batch sizes (5-10 files, well under the 50-file cap),
the real concurrent request count against two `--max-instances=2`
Cloud Run services is plausibly in the **hundreds to low thousands**, not
50-100. Any capacity model for this question has to use "concurrent
files," not "concurrent users," as the real unit — see §2.

### 1.3 Concurrency handling verified per service — the good news

The prompt asked to verify directly whether each service's `async def`
handler blocks the event loop on real subprocess/trimesh work. Read both
`main.py` files line by line:

**`apps/slicer-service/main.py:211`** —
`slice_result = await asyncio.to_thread(slice_object, temp_path, config,
mesh)`. `slice_object` is a genuinely blocking `subprocess.run()` against
CuraEngine (`slicer.py:237-247`, `timeout=180`) — it is correctly
offloaded. The comment at `main.py:199-210` documents that this was a
real, previously-fixed bug (inline slicing on the event loop blocked
`/health` for the full slice duration, causing Render to force-restart
the container on 2026-08-19 per `slicer.py:224-235`'s own incident
writeup) — this is not a stale comment, `test_main.py:110-142` has a
dedicated regression test asserting the offload actually happens (`"slice_object()
ran on the caller's own thread -- asyncio.to_thread offload isn't
happening"`).

**`apps/dfm/main.py`** — every check function (`check_mesh_integrity`,
`check_cavities`, `check_sharp_corners`, `auto_orient`,
`analyze_overhangs`, `check_thin_walls`, `check_support_risk`,
`check_warping_risk`, `check_build_volume`) is called via
`await run_in_threadpool(...)` (e.g. `main.py:161-166`, `192-201`) —
consistently, across all 10 endpoints, not just `/analyze`. This is
correctly offloaded.

**A real, partial gap found, not previously documented**:
`apps/slicer-service/main.py:179-180` —

```python
mesh = load_mesh(temp_path)
geometry_data = analyze_geometry_from_mesh(mesh)
```

These two calls run **directly on the event loop**, not wrapped in
`asyncio.to_thread`, unlike the `slice_object()` call three lines later.
`load_mesh` is `trimesh.load(stl_path, force='mesh')`
(`geometry.py:19`) and `analyze_geometry_from_mesh` computes
`mesh.volume`/`mesh.area`/`mesh.extents`/`len(mesh.faces)`/
`mesh.is_watertight` (`geometry.py:40-49`) — real parsing and geometry
work on whatever the uploaded mesh turns out to be, before the offloaded
slice even starts. For the measured 112,402-triangle Bunny STL this is
almost certainly a small fraction of the 47.9s total (CuraEngine
dominates), but for a legitimately large file near the
`docs/SCALING-AND-COMPLEXITY-ANALYSIS.md`-flagged ~1,000,000-triangle
range, `trimesh.load` + `.volume`/`.area`/`.is_watertight` (the last one
requires real topology analysis, not just a field read) is not
guaranteed to be cheap, and every millisecond of it blocks `/health` and
every other concurrent request on that same instance, exactly the
failure mode `slice_object()`'s own offload was built to prevent three
lines below it. **This is a real, currently-live gap** — not present in
`apps/dfm`, which offloads its equivalent step
(`check_mesh_integrity`) consistently. Recommended fix (illustrative,
not applied here): wrap both calls in `asyncio.to_thread`, mirroring the
existing `slice_object()` pattern one function down — a small, low-risk
change, flagged in §6 as a "fix now" item precisely because it's cheap
and because bulk/concurrent traffic is exactly the scenario that turns a
theoretical gap into a real one.

### 1.4 The real single point of failure: `apps/backend` itself

Three separate, compounding facts about `backend`, all confirmed in code
or docs, none fixed by the Cloud Run migration (which explicitly left
`backend` on Render — `docs/GCP-CLOUD-RUN-DEPLOY.md:3-7`,
`docs/TEAM-TASKS.md:25-27`):

1. **512MB RAM, single instance, on the free tier.**
   `docs/RENDER-DEPLOY.md:11-12` ("Render's free tier stays genuinely
   $0... fixed 512MB RAM per instance") and `:68` ("Select Free instance
   type for all three") — nothing in any later doc records `backend`
   being moved off this tier; `docs/RENDER-DEPLOY.md:170-174`'s own
   upgrade path still frames `backend`'s only documented concern as cold
   starts (`Starter`, $7/mo, still 512MB), not memory pressure, because
   memory pressure from bulk concurrent uploads was never analyzed
   before this audit.
2. **Full-buffer reads, not streaming.** `upload.py:100`:
   `content = await file.read()` — the entire file (up to `MAX_FILE_SIZE
   = 50 * 1000 * 1000`, `upload.py:23`) is read into a single `bytes`
   object before being forwarded to Supabase storage, `slicer-service`,
   and `dfm`. There is no streaming multipart forward.
3. **Everything above is single-instance, in-memory, un-pooled.**
   `apps/backend/app/services/circuit_breaker.py:11-13` states this
   explicitly in its own docstring — the shared `SLICER_SERVICE_BREAKER`/
   `DFM_SERVICE_BREAKER` are process-wide, in-memory counters, correct
   only because `backend` runs as one process. `docs/
   SCALING-AND-COMPLEXITY-ANALYSIS.md`'s "Space/memory complexity"
   section independently confirms the login rate limiter carries the
   same single-instance assumption.

**The arithmetic**: one request with a 5-file batch at a realistic
~10MB/file average holds ~50MB of raw file bytes in `backend`'s process
memory at once (before Python object/dict/multipart-encoding overhead,
which is not free either). A **512MB** instance has room for maybe
6-8 such requests in flight simultaneously before OOM, in the best case
where nothing else in the process is using memory — for 50-100
*concurrent users* each mid-upload, this ceiling is reached by roughly
the 7th-8th user regardless of anything Cloud Run does. This is worse,
not better, once §1.2's unthrottled per-request fan-out is folded in:
a single 20-file batch at 10MB/file is already ~200MB on its own,
40% of the whole instance's memory, from *one* user's *one* request.

**Consequence**: `slicer-service`/`dfm` capacity planning (§2) is
necessary but not sufficient. `backend` needs its own fix — a Render
tier bump (§6) and, ideally, a streaming-forward rewrite of
`process_single_file` — before 50-100 concurrent bulk uploads are
survivable at all, independent of anything this doc proposes for the two
Cloud Run services.

### 1.5 Real measured numbers (recap — verified still current, not re-derived)

From `docs/GCP-CLOUD-RUN-DEPLOY.md` §6 and `docs/
GCP-CLOUD-RUN-COST-ANALYSIS.md` (2026-08-27, same day as this audit —
current):

| Test file | Service | Result | Duration | vCPU busy | Memory |
|---|---|---|---|---|---|
| 112,402-tri Stanford Bunny (real STL) | `slicer-service` | 200 | 47.9s | ~0.93 of 2 vCPU | ~324MB of 4Gi |
| 112,402-tri Stanford Bunny (real STL) | `dfm` | 200 (cold) / 200 (cached) | 14.2s cold / 1.3s cached | ~0.33 of 2 vCPU | ~740MB of 4Gi |
| 81,920-tri noisy icosphere (synthetic stress test, support-heavy) | `slicer-service` | **504** | ~181s (hit `--timeout=180s`) | n/a — still slicing when killed | n/a |
| 81,920-tri noisy icosphere | `dfm` | 200 | 6.89s | low, no OOM signal | no memory pressure logged |
| trivial box (smoke-test shape) | `slicer-service` | 200 | 0.23-0.50s (5 runs) | negligible | negligible |
| trivial box | `dfm` | 200 | 0.12-0.43s (5 runs) | negligible | negligible |

Two things worth stating precisely, because they change how §2's
capacity model should be read:

- **The 504 was CPU-time, not memory** — confirmed via Cloud Run logs,
  no OOM/memory-kill entries, CuraEngine was still genuinely computing
  support structures when the 180s proxy timeout fired
  (`docs/GCP-CLOUD-RUN-DEPLOY.md:226-256`). A triangle-count ceiling
  (§4) would **not** have prevented this specific case — 81,920
  triangles is well under any triangle ceiling this doc would recommend
  (§4.1) — because the pathology here is support-generation complexity
  on an all-overhang surface, not raw triangle count. This is a
  genuinely open gap a triangle ceiling alone does not close; see §4.1's
  explicit caveat.
- **The Bunny numbers, not the trivial-box numbers, are the right basis
  for a "mid-to-large STL" capacity/cost model** — `docs/
  GCP-CLOUD-RUN-COST-ANALYSIS.md` itself flags its own trivial-file
  numbers as "a floor, not a ceiling" (§6 of that doc). This audit uses
  the Bunny numbers (47.9s slicer / 14.2s dfm cold) as the representative
  per-file basis throughout §2 and §5, not the sub-second smoke-test
  numbers the cost-analysis doc used for its own illustrative table.

---

## 2. Capacity model: what today's architecture can actually handle

### 2.1 Per-instance concurrency — reasoning, not assumption

Cloud Run's default `--concurrency=80` was **not set explicitly** on
either service (`docs/GCP-CLOUD-RUN-DEPLOY.md`'s deploy commands, §4,
have no `--concurrency` flag) — so 80 is what's live today. That number
is wrong for both services, for different reasons:

**`slicer-service`**: single uvicorn worker (`Dockerfile:83`, `CMD uv run
uvicorn main:app --host 0.0.0.0 --port ${PORT:-8002}` — no `--workers`
flag, defaults to 1). `slice_object()`'s actual CPU work happens in a
**separate OS process** (the CuraEngine subprocess), not in Python, so
it isn't limited by Python's GIL or by `asyncio.to_thread`'s default
executor size — but it **is** limited by the instance's 2 vCPU cgroup
allocation, which every concurrent CuraEngine child process on that
instance shares. The Bunny measurement (~0.93 of 2 vCPU sustained for
47.9s) is close to one full core. Two concurrent slices on one 2-vCPU
instance can each plausibly get close to a full core; a third forces
three processes to share two cores, degrading all three roughly
proportionally and pushing already-borderline complex files (like the
81,920-tri stress case, which was CPU-time-bound already at 100% of one
service's compute) meaningfully closer to the 180s timeout. **Recommended
`--concurrency` for `slicer-service`: 2** — matching vCPU count, not
Cloud Run's default of 80. Setting a high concurrency here doesn't add
real throughput (CuraEngine doesn't parallelize within the cgroup); it
only adds contention and timeout risk.

**`dfm`**: also single uvicorn worker, but `run_in_threadpool` uses
anyio's default thread limiter (capacity 40), a much larger pool than
`slicer-service`'s CPU-bound-subprocess model needs to consider — thread
count isn't the binding constraint here, **memory is**. The Bunny
measurement was ~740MB for one request; `docs/
SCALING-AND-COMPLEXITY-ANALYSIS.md`'s own top finding is that a
legitimate ~1,000,000-triangle file (a plausible ~50MB STL) can reach
"several hundred MB to low-single-digit GB" **per request**, and
`analysis_cache.py` retains full parsed `trimesh.Trimesh` objects for up
to 50 entries / 15 minutes on top of whatever's in flight
(`analysis_cache.py:58-59`), so cached memory and in-flight memory are
additive on the same 4Gi budget. At the Bunny's ~740MB, 4Gi comfortably
fits 4-5 concurrent requests; at the documented worst case, a single
request could occupy most of the instance alone. **Recommended
`--concurrency` for `dfm`: 4**, explicitly conditioned on §4.2's
byte-bounded cache fix landing first — without it, `dfm`'s effective
safe concurrency is unknowable, because the cache's own footprint isn't
bounded and isn't accounted for in this number.

Both recommendations are meaningfully below Cloud Run's default of 80 —
the prompt's instinct that "high in-instance concurrency means
contention, not real throughput, for this workload" is correct and
confirmed by the code, not just the general CuraEngine/trimesh
characterization given in the prompt.

### 2.2 Backend's ceiling dominates the model (see §1.4)

Restating the arithmetic in capacity terms: `backend`'s 512MB instance
plausibly saturates around **6-8 concurrent normal-sized upload
requests**, or as few as **2-3 concurrent large-batch (10-20 file)
requests**, well before either Cloud Run service's own concurrency
limits become the binding constraint. Any capacity number below this
line describes what Cloud Run *could* do if `backend` could actually
sustain feeding it that much concurrent traffic — which, today, it
cannot.

### 2.3 Bottom line: the gap vs. 50-100 concurrent users

Combining §1.2 (bulk fan-out multiplies concurrent request count by
batch size), §2.1 (safe per-instance concurrency is ~2 for
`slicer-service`, ~4 for `dfm`, not 80), and §2.2 (`backend` saturates
around single-digit concurrent *requests*, not *users*):

**Today's architecture, run exactly as deployed, realistically handles a
low single-digit number of concurrent bulk-upload users before something
falls over — and it falls over at `backend`, on Render, before either
Cloud Run service is meaningfully stressed.** This is a large gap from
50-100 concurrent users, and closing it by simply raising
`--max-instances` on the two Cloud Run services (the naive read of the
founder's question) would not close it — `backend` would OOM first,
possibly while Cloud Run sits idle. §3 and §6 are built around closing
the actual bottleneck first.

---

## 3. Proposed architecture: async ingestion + queued processing

### 3.1 The reframing insight

"Handle 50-100 concurrent users without stalling or crashing" does not
require processing every file synchronously fast enough that nobody
notices — it requires the *upload* to never stall, and for background
processing to be visibly, reliably making progress. Decoupling these two
concerns is the core architectural move: `backend` accepts and stores
the file, then returns control to the browser (and its own memory)
immediately; the actual slicer/DFM work happens on its own schedule,
throttled to whatever `slicer-service`/`dfm` can safely sustain (§2.1),
with the frontend showing progress instead of a blocked spinner. This is
also, not coincidentally, exactly what `slicer-service`'s deferred
"concurrency-limit guard" (`docs/TEAM-TASKS.md:310-312`) was always
going to need to be enforced *somewhere* — a queue with a dispatch-rate
cap is a more natural home for that guard than an in-process semaphore
inside a service that's supposed to stay stateless.

### 3.2 GCP-native queue options, compared

| Option | Fit for this problem | Trade-off |
|---|---|---|
| **Cloud Tasks** | Purpose-built for exactly this: HTTP push delivery to a target endpoint, with **native per-queue `max-concurrent-dispatches` and `max-dispatches-per-second`** — this is the mechanism that directly implements the "concurrency-limit guard" without any new application-level rate-limiting code. Built-in retry/backoff on failure (matters when Cloud Run scales down mid-processing or the circuit breaker trips). Per-task deduplication and scheduling also available if needed later (e.g. staggering a huge batch). | Requires a reachable HTTP endpoint for the queue to call (either back into `backend` or a new small worker) — needs OIDC auth wiring for that endpoint, standard but non-trivial setup. |
| **Pub/Sub + a Cloud Run worker service** | Also viable; decouples publisher from consumer cleanly, and a pull-subscription worker can implement its own flow control. More GCP-idiomatic for very high fan-out or multi-consumer scenarios. | Flow control on a **push** subscription is weaker than Cloud Tasks' native dispatch-rate cap; a **pull** subscription gets real flow control but means running and scaling a dedicated worker process yourself (Cloud Run *service*, always want ≥1 instance polling, or a Cloud Run *Job*) rather than letting the queue push work in at a controlled rate. More moving parts for the same outcome. |
| **Cloud Run Jobs** (batch-oriented, not request-triggered) | Good fit for a *scheduled* bulk-reprocessing sweep, not for "a user just uploaded 20 files and wants to see progress soon." Jobs are triggered explicitly (manually, on a schedule, or via API), not naturally suited to being the direct target of "a request just landed." | Wrong shape for the live/interactive part of this problem; could be a fit later for background maintenance (e.g. re-running DFM after a checks update), out of scope here. |

**Recommendation: Cloud Tasks.** Its native `max-concurrent-dispatches`
setting is a direct, no-new-code implementation of the exact "concurrency
guard" already flagged as needed, and it pushes into a plain HTTP
endpoint — no new long-running worker process to operate, which matters
given `backend` is already a single small Render instance and the team
has no spare capacity to babysit a second service class. Two queues
(`slicer-tasks`, `dfm-tasks`), each with its own dispatch-rate cap tuned
to §2.1's per-service numbers (e.g. `slicer-tasks`: max-concurrent ≈ 4
[2 instances × concurrency 2]; `dfm-tasks`: max-concurrent ≈ 8 [2
instances × concurrency 4]) — these caps are exactly what turns "backend
fans out unboundedly" (§1.2) into "backend enqueues instantly, the queue
drains at a rate Cloud Run can actually sustain."

### 3.3 Concrete flow

```mermaid
flowchart LR
    U["Browser: bulk upload\n(N files)"] -->|"POST /files/upload"| B["backend (Render)"]
    B -->|"1. store each file\n(Supabase, unchanged)"| S[("Supabase storage")]
    B -->|"2. write UploadedFile rows,\nanalysisStatus=pending"| DB[("Postgres")]
    B -->|"3. enqueue one Cloud Task\nper file, per queue"| CT1["Cloud Tasks:\nslicer-tasks queue\n(max-concurrent≈4)"]
    B -->|"3."| CT2["Cloud Tasks:\ndfm-tasks queue\n(max-concurrent≈8)"]
    B -->|"4. respond 202\nimmediately"| U
    CT1 -->|"HTTP push,\nrate-limited"| W["backend: POST\n/internal/process-slicer\n(OIDC-verified)"]
    CT2 -->|"HTTP push,\nrate-limited"| W2["backend: POST\n/internal/process-dfm\n(OIDC-verified)"]
    W -->|"unchanged httpx call"| SS["slicer-service\n(Cloud Run)"]
    W2 -->|"unchanged httpx call"| DFM["dfm\n(Cloud Run)"]
    W -->|"analysisStatus=ready/error"| DB
    W2 -->|"analysisStatus=ready/error"| DB
    U -.->|"poll GET /files/{id}/status"| B
```

### 3.4 What changes in `apps/backend`

- `POST /files/upload` (`upload.py`) stops awaiting
  `analyze_slicer`/`analyze_dfm` inline. It still does the (streaming —
  see §3.8) storage upload, writes the `UploadedFile` row with
  `analysisStatus=pending` (the field and default already exist,
  `schema.prisma:350`), enqueues one Cloud Task per file per queue, and
  returns `202` with the created `UploadedFile` id(s) immediately.
- Two new small internal endpoints (illustrative names:
  `/internal/process-slicer`, `/internal/process-dfm`) — each receives
  one Cloud Tasks push, does exactly the `httpx` call `analyze_slicer`/
  `analyze_dfm` already do today, and writes the result to the
  `UploadedFile` row (`analysisStatus` → `analyzing` on receipt, then
  `ready`/`error`). Protected by Cloud Tasks' standard OIDC
  service-account token verification — not open to the public internet.
- A new `GET /files/{id}/status` (or reuse an existing project/file
  fetch route) for the frontend to poll.
- The existing `SLICER_SERVICE_BREAKER`/`DFM_SERVICE_BREAKER`
  (`circuit_breaker.py`) keep working unmodified — they still wrap the
  same `httpx` calls, just from inside the new internal endpoints instead
  of from `process_single_file`. Cloud Tasks' own retry-with-backoff on a
  failed push is a second, complementary layer above the breaker, not a
  replacement — worth confirming the two don't fight each other (e.g. a
  breaker-open fast-fail should probably return a 5xx that Cloud Tasks
  retries later, not a 4xx that Cloud Tasks treats as permanent failure)
  when this is actually built.

### 3.5 What changes in `apps/frontend`

- `uploadFiles()` (`apps/frontend/src/lib/api.ts:130`) changes from
  "await the full analysis result" to "await the 202 + file id(s), then
  poll (or subscribe, if a later phase adds SSE/websockets)
  `/files/{id}/status` until `ready`/`error`." The three real call sites
  (`CustomerHomePage.tsx`, `InternalQuoteBuilder.tsx`,
  `InlinePartCard.tsx`'s DFM re-check) need this same shape change —
  each already has *some* loading-state UI to adapt into a real
  progress indicator (e.g. "3 of 8 files analyzed").
- Recommend plain polling (e.g. every 2-3s per pending file, or one
  batched status-check call for the whole upload) for the first phase,
  not WebSockets/SSE — cheaper to build and reason about, and Cloud
  Tasks' own processing latency (§5) means polling overhead is
  negligible next to it. Revisit push-based updates only if polling
  volume itself becomes a real cost/scale concern later.

### 3.6 What does NOT change

- `apps/slicer-service` and `apps/dfm` themselves need **zero code
  changes** for this proposal — they remain plain, stateless,
  one-request-per-file HTTP services. They don't need to know a queue
  exists. (The event-loop-blocking fix in §1.3 and the guardrails in §4
  are separate, complementary changes to these services, not required by
  the queue architecture itself.)
- The `/pricing/calculate` path (`apps/backend/app/api/routes/
  pricing.py:172`) is a separate, already-single-file, user-initiated
  call (customer confirms a material/quality choice for one part) — it
  is not part of the bulk-upload fan-out problem this doc addresses and
  does not need to move behind the queue. It's a smaller, separate source
  of concurrent load (a customer with many cart items triggering several
  calculates in a row) worth keeping in mind but out of scope here.

### 3.7 Job status storage — reusing what already exists

`UploadedFile.analysisStatus` (`schema.prisma:350`, enum at `:589-594`:
`pending | analyzing | ready | error`) is precisely the state machine
this needs, and it's already in production schema — this proposal
activates a state (`analyzing`) that exists today but is never actually
observable (`upload.py:164` sets the *final* status directly, because
the whole call is synchronous — there's no window where a row is
genuinely "analyzing" from another request's point of view). No new
migration is required for the state machine itself; a new
`errorMessage`/`queuedAt` field or two would be reasonable additions
when this is actually implemented, but that's a normal `prisma migrate
dev`, not a new modeling exercise.

### 3.8 Backend's own capacity — still required, queue or not

The queue does not, by itself, fix §1.4's memory problem — `backend`
still has to receive and buffer each file's bytes at upload time before
it can store them to Supabase and enqueue the processing task. Two
concrete, independent fixes are needed regardless of the queue proposal
landing:

1. **Render tier bump.** Render **Standard** ($25/mo, 2GB —
   `docs/RENDER-DEPLOY.md:170-172`, the same tier `slicer-service`/`dfm`
   used before their own Cloud Run migration) gives real headroom;
   **Starter** ($7/mo) does not — it keeps the same 512MB, only removing
   the idle-sleep, which doesn't address memory pressure at all.
2. **Stream, don't buffer, in `process_single_file`.** Replace
   `content = await file.read()` (`upload.py:100`) with a streaming
   forward to Supabase/Cloud Tasks so `backend` never holds more than one
   file's chunk in memory at a time, rather than the whole file. This is
   the same class of fix `slicer-service`/`dfm` already apply to their
   own uploads (chunked `while chunk := await file.read(1024*1024)` —
   `apps/slicer-service/main.py:170`, `apps/dfm/main.py:84` — `backend`'s
   own upload path is the one place in the stack that still reads a
   whole file at once).

Even with the queue, `backend` staying single-instance is a reasonable
choice for now (`circuit_breaker.py`/the login rate limiter both assume
it, and re-architecting for horizontal scaling is a bigger, separate
project) — but 512MB with full-buffer reads is not survivable at the
target concurrency regardless of what Cloud Run does downstream.

---

## 4. Guardrails needed regardless of everything above

Both of these were already flagged as open, real gaps before this audit
(`docs/SCALING-AND-COMPLEXITY-ANALYSIS.md`, `docs/GCP-CLOUD-RUN-DEPLOY.md`
§1/§8) — this section turns them into a concrete proposal, since bulk
concurrent traffic is exactly the scenario that turns "a legitimate
large file might be a problem" into "a legitimate large file will
routinely be in the mix."

### 4.1 Triangle-count ceiling

**Proposal**: reject (not silently decimate — decimation distorts DFM's
real checks regardless of where it happens, per `docs/
SCALING-AND-COMPLEXITY-ANALYSIS.md`'s 2026-08-25 correction, already
settled) or flag-for-manual-review any upload whose parsed triangle
count exceeds a threshold, checked **immediately after `trimesh.load`**
in both services, before any of the expensive derived-structure work
(BVH, face adjacency, ray-casting, CuraEngine slicing) runs.

**Where to set the number**: the two real data points available are
112,402 triangles (Bunny, ~324MB slicer-side / ~740MB dfm-side, both
comfortably fine) and `docs/SCALING-AND-COMPLEXITY-ANALYSIS.md`'s
estimate that a **legitimate** ~50MB STL is plausibly ~1,000,000
triangles and can plausibly reach "several hundred MB to low-single-digit
GB." Between those two points, a first threshold in the **300,000-
500,000 triangle** range is a defensible, conservative starting point —
comfortably above the only real measured-safe data point, comfortably
below the range flagged as risky — but this is an estimate extrapolated
from two data points, not a measured cliff edge; **flagged as genuinely
uncertain**, worth tightening with real distribution data once the queue
(§3) is generating a steady stream of real triangle-count/memory pairs to
log and review.

**Explicit caveat, already noted in §1.5**: this ceiling does **not**
address the 81,920-triangle stress-test 504 — that failure was
CPU-time/support-complexity-bound, not triangle-count-bound, and
81,920 is below even a conservative 300,000 ceiling. A triangle ceiling
protects against the memory-blowup failure mode; the CPU-time failure
mode needs a separate mitigation (a softer geometric complexity signal —
e.g. overhang-surface fraction — is a plausible future direction, but
unproven and out of scope for this pass; the more immediately practical
mitigation is that the queue architecture in §3 makes a slow/borderline
file's failure mode "retry later or flag for a human," not "the customer's
whole browser session hangs for 3 minutes then errors").

### 4.2 Byte-bounded cache eviction (`apps/dfm/analysis_cache.py`)

Today: `MAX_CACHE_ENTRIES = 50` (`analysis_cache.py:59`), an entry-count
bound with no relationship to actual memory used — 50 trivial box meshes
and 50 near-ceiling meshes occupy wildly different amounts of RAM for
the "same" cache limit.

**Proposal**: track an approximate byte size per `CachedAnalysis` entry
(a reasonable proxy: `mesh.vertices.nbytes + mesh.faces.nbytes`, cheap to
compute at `put()` time, already-loaded numpy arrays) and evict
least-recently-inserted entries until total tracked bytes are back under
a fixed budget — sized conservatively relative to the 4Gi instance
budget, leaving real headroom for concurrent in-flight request memory on
top of the cache (e.g. a cache budget in the 500MB-1GB range, leaving
3-3.5GB for whatever `--concurrency` from §2.1 allows to run
simultaneously). The existing TTL (15 min) and lock-protected dict
structure don't need to change — this is a change to the eviction
*trigger* (bytes vs. count), not the cache's overall design, which
`docs/SCALING-AND-COMPLEXITY-ANALYSIS.md`'s "Caching" section already
confirmed is the *correct* design for its threat model (untrusted
anonymous uploads).

### 4.3 Interaction with the queue architecture

Both guardrails matter *more*, not less, once §3 lands — a queue that
successfully absorbs a 50-100-user burst is, by design, going to put a
sustained stream of real files (not a synchronously-throttled trickle)
through `slicer-service`/`dfm` over the following minutes. Recommend
landing §4.1/§4.2 **before or alongside** the queue build, not after —
otherwise the queue's own success (successfully accepting and forwarding
a big burst) is what finally supplies the sustained concurrent load
needed to hit the memory ceiling these guardrails exist to prevent.

---

## 5. Cost reconciliation

### 5.1 Methodology (same as `docs/GCP-CLOUD-RUN-COST-ANALYSIS.md`)

Confirmed rates, `asia-south1`, unchanged since 2026-08-27: $0.000024 /
vCPU-second, $0.0000025 / GiB-second, requests free up to 2,000,000/mo
then $0.40/million. Free tier (account-level, shared across both
services): 180,000 vCPU-seconds, 360,000 GiB-seconds, 2,000,000
requests/month. Blended rate at this 2vCPU/4Gi sizing: **$0.000058 per
instance-second**. FX ₹95/$1.

**This audit uses the Bunny numbers (47.9s slicer, 14.2s dfm cold), not
the trivial-file numbers `GCP-CLOUD-RUN-COST-ANALYSIS.md`'s own table
used** — see §1.5's rationale. Per "unit" (one file, both services):

- Duration: 47.9 + 14.2 = 62.1s combined
- vCPU-seconds/file: 62.1 × 2 = **124.2**
- GiB-seconds/file: 62.1 × 4 = **248.4**
- Requests/file: 2 (one slicer, one dfm)

Free-tier vCPU-s and GiB-s exhaust at the same file count (the 1:2 ratio
of vCPU-s:GiB-s per file exactly matches the free tier's own 180,000:
360,000 ratio): **N = 180,000 / 124.2 ≈ 1,449 files/month fully free**.
Beyond that, marginal cost ≈ **$0.0036/file** (~₹0.34/file) — verified
two ways (direct rate calc and blended-rate calc both land at the same
number).

Monthly cost formula: **cost ≈ max(0, files/month − 1,449) × $0.0036.**
Requests stay negligible at any realistic volume here (2M/month free
tier vs. ~2 requests/file — a 15,000-file month is only 30,000
requests, 1.5% of the free allowance).

### 5.2 Three scenarios

These translate "N concurrent users" into a monthly file-volume estimate
using an explicit, labeled assumption (batch size and burst frequency)
— adjust freely, the formula above is what matters, not these specific
numbers:

| Scenario | Assumption | Files/month | Monthly cost (compute only) |
|---|---|---|---|
| **A — "50 concurrent, occasional"** | ~50 peak-concurrent users, ~5-file average batch, a few bulk sessions/week | ~3,000 | (3,000−1,449)×$0.0036 ≈ **$5.58 (~₹530)** |
| **B — "100 concurrent, occasional"** | ~100 peak-concurrent users, same cadence | ~6,000 | (6,000−1,449)×$0.0036 ≈ **$16.38 (~₹1,556)** |
| **C — "100 concurrent, daily-ish"** | ~100 peak-concurrent users, heavier/near-daily real usage | ~15,000 | (15,000−1,449)×$0.0036 ≈ **$48.78 (~₹4,633)** |

Add, not folded into the table above: repeated cold-start tax if traffic
stays bursty with `--min-instances=0` (each cold start costs ~₹0.03-0.06
per `docs/GCP-CLOUD-RUN-COST-ANALYSIS.md` §4 — materially adds up only
if bursts are frequent and spread out; negligible if traffic clusters);
`backend`'s own Render Standard bump (**+$25/mo flat**, §3.8 — not a
Cloud Run cost but a real added monthly cost this proposal requires);
Cloud Tasks itself (free up to 1 million operations/month per queue,
per GCP's published Cloud Tasks pricing — not independently verified via
the Catalog API in this pass the way the Cloud Run rates were, flagged as
an open confirmation item before this is priced for real, but Cloud
Tasks operations at any of the volumes above are 1-2 orders of magnitude
under that free allowance and vanishingly unlikely to matter).

### 5.3 Reconciling with the existing $5 spend-guard

**Direct answer to the tension the prompt asked about**: the guard needs
to move, and it needs to move for **Scenario A already** — even the
lighter "50 concurrent, occasional" case (~₹530/mo) sits above the
existing kill-switch's ~$4.25 (90%-of-₹450) trigger point purely on
`slicer-service`+`dfm` compute, before `backend`'s Render bump or
anything else on the billing account is counted. This is expected and
correct, not a flaw in the original guard — that guard was explicitly
sized for "light test-mode traffic" (`docs/GCP-CLOUD-RUN-DEPLOY.md`'s own
framing), and this doc's whole premise is that test-mode traffic is
about to become real traffic.

**A genuinely useful, non-obvious point for sizing the new cap**:
monthly *compute* cost (§5.1's formula) is driven almost entirely by
total file volume, **not** by `--max-instances`/`--concurrency` —
Cloud Run's request-based billing only charges for time actually spent
handling requests, so raising `--max-instances` to absorb a burst faster
(§2.1, §3) does not, by itself, raise the monthly total for the same
volume of files — it only changes *how quickly* a given burst drains,
and it does raise the **worst-case burn rate** (dollars per hour if
every instance were pegged simultaneously), which is what the
kill-switch's reaction-time lag (`docs/GCP-CLOUD-RUN-DEPLOY.md` — the
90%-threshold fires on cost data that "lags real usage by hours") is
actually protecting against. Recommend keeping the kill-switch pattern
(it's good, cheap insurance) but resizing its budget to match whichever
scenario above is the real target (e.g. a **$25-30/mo cap** comfortably
covers Scenario B with margin; **$60-75/mo** for Scenario C), and
treating `--max-instances` as a separate UX/burst-absorption knob, not
the same lever as the monthly budget.

---

## 6. Phased rollout recommendation

Not a single big-bang change — ordered by (a) what's cheapest/lowest-risk
and (b) what blocks what:

**Now (do before inviting any real bulk-traffic test, independent of
the queue build):**
1. Fix `apps/slicer-service/main.py:179-180`'s event-loop-blocking gap
   (§1.3) — small, isolated, low-risk change.
2. `backend`'s Render tier bump to Standard ($25/mo, 2GB) — a config
   change, not code, and the single highest-leverage fix in this whole
   doc relative to effort (§1.4, §3.8).
3. Resize the GCP spend-guard budget off the ~$5 test-mode number to
   match whichever scenario in §5.2 is the real near-term target — a
   config change on the existing, already-built kill-switch pattern.
4. Set `--concurrency=2` on `slicer-service` and `--concurrency=4` on
   `dfm` explicitly (§2.1) — currently silently defaulted to 80, which
   this audit found to be actively wrong for both services' workload
   shape, independent of anything else in this doc.

**Next (the real architecture change, do together — the queue's value is
limited without the guardrails, and vice versa per §4.3):**
5. Build the Cloud Tasks queue architecture (§3) — `backend`'s new
   internal endpoints, the two queues with dispatch-rate caps, the
   frontend's poll-based UX.
6. Land the triangle-count ceiling (§4.1) and `analysis_cache.py`'s
   byte-bounded eviction (§4.2) — both are real, already-flagged gaps
   this doc did not invent, and both matter specifically because the
   queue is about to supply the sustained real traffic that turns them
   from theoretical into load-bearing.
7. `backend`'s streaming-read rewrite of `process_single_file` (§3.8) —
   pairs naturally with the queue rewrite since both touch the same
   upload code path.

**Later (safe to defer until real traffic data justifies the investment):**
8. Raising `slicer-service`/`dfm`'s `--max-instances` beyond 2 — do this
   only once the queue (step 5) exists to actually rate-limit what
   reaches them; raising it against today's unthrottled `asyncio.gather`
   fan-out (§1.2) just moves the failure point, it doesn't remove it.
9. A softer geometric-complexity signal to catch the CPU-time failure
   mode (§4.1's caveat) beyond a plain triangle ceiling — unproven,
   needs real data from steps 5-7 running first.
10. Push-based (SSE/WebSocket) status updates instead of polling (§3.5)
    — only worth it if polling volume itself becomes a measurable cost
    or latency problem, which is unlikely at the volumes in §5.2.
11. Revisiting `backend`'s single-instance assumption (horizontal
    scaling) — a materially bigger project (the circuit breaker and
    login rate limiter both need a shared-state redesign first per
    `docs/SCALING-AND-COMPLEXITY-ANALYSIS.md`) — only pursue if real
    traffic exceeds what a single upgraded Render instance can sustain
    even with the streaming fix.

---

## 7. Open questions / honest uncertainty

- **No concurrent-load test has been run against either Cloud Run
  service** — every number in §2.1 is reasoned from single-request
  measurements (§1.5) plus documented resource-sizing (2vCPU/4Gi), not
  observed under real concurrency. Treat the `--concurrency=2`/`4`
  recommendations as a starting point to validate with a real load test
  once the queue exists to safely generate one, not a guaranteed-correct
  number.
- **The triangle-count threshold (§4.1) is extrapolated from two data
  points**, not a measured cliff edge — genuinely uncertain, flagged as
  such, worth tightening with real production data.
- **Cloud Tasks' own pricing was not independently verified via the
  Cloud Billing Catalog API** the way Cloud Run's rates were in `docs/
  GCP-CLOUD-RUN-COST-ANALYSIS.md` — the "negligible" conclusion in §5.2
  rests on GCP's published free-tier figure, not a Catalog API lookup
  cross-check the way this repo's own established practice does
  elsewhere. Worth doing before treating it as final.
- **The §5.2 scenarios' file-volume assumptions (batch size, burst
  frequency) are illustrative, not derived from any real usage data** —
  there is no production traffic history for this app yet. The formula
  in §5.1 is the reusable part; the specific numbers plugged into it
  should be revisited once real signup/usage patterns exist.
- **The 81,920-triangle stress-test's CPU-time failure mode (§1.5, §4.1)
  has no proposed fix in this doc beyond "the queue makes its failure
  mode less bad"** — a real mitigation (raising `slicer-service`'s
  `--timeout`, a support-complexity pre-check, or something else) is a
  genuinely open design question, not resolved here.

---

## Appendix — evidence index

| Claim | Evidence |
|---|---|
| Bulk upload already exists, unthrottled | `apps/backend/app/api/routes/upload.py:24` (`MAX_FILES_PER_UPLOAD=50`), `:195` (`asyncio.gather`), `:133-136` (per-file concurrent slicer+dfm) |
| `backend` reads full file into memory | `upload.py:100` |
| `backend` on Render Free, 512MB, single instance | `docs/RENDER-DEPLOY.md:11-12,68,170-174` |
| `backend`/Cloud Run migration explicitly excluded `backend` | `docs/GCP-CLOUD-RUN-DEPLOY.md:3-7`, `docs/TEAM-TASKS.md:25-27` |
| Circuit breaker single-instance assumption | `apps/backend/app/services/circuit_breaker.py:11-13`, `:106-114` |
| `slicer-service` correctly offloads CuraEngine subprocess | `apps/slicer-service/main.py:199-211`, `slicer.py:156-165`, `test_main.py:110-142` |
| `slicer-service` does NOT offload mesh load/geometry analysis | `apps/slicer-service/main.py:179-180`, `geometry.py:11-58` |
| `dfm` consistently offloads all check functions | `apps/dfm/main.py:161-166,192-201,272-393` (all 10 endpoints via `run_in_threadpool`) |
| `dfm` cache is entry-bounded, not byte-bounded | `apps/dfm/analysis_cache.py:58-59` |
| `UploadedFile.analysisStatus` already models the needed state machine | `apps/backend/prisma/schema.prisma:350,589-594`; set synchronously today at `upload.py:164` |
| Cloud Run deploy config (no explicit `--concurrency`, single uvicorn worker) | `docs/GCP-CLOUD-RUN-DEPLOY.md:121-141`, `apps/slicer-service/Dockerfile:83`, `apps/dfm/Dockerfile:24` |
| Real measured latency/memory/CPU numbers | `docs/GCP-CLOUD-RUN-DEPLOY.md` §6, `docs/GCP-CLOUD-RUN-COST-ANALYSIS.md` §3-4 |
| Triangle-count/cache-eviction gaps pre-date this audit | `docs/SCALING-AND-COMPLEXITY-ANALYSIS.md` (whole doc, esp. "The one finding that changes an open decision") |
| `slicer-service` concurrency guard deliberately deferred | `docs/TEAM-TASKS.md:310-312` |
| Cloud Run pricing rates/free tier | `docs/GCP-CLOUD-RUN-COST-ANALYSIS.md` §2 |
| Render Standard/Starter pricing | `docs/RENDER-DEPLOY.md:170-174` |
