# Direct uploads up to 300 MB: turning them on

Metorite 1569, phase 2a. Runbook for a person; agents never run these commands.

## What it is

Cloud Run refuses an HTTP/1 request body over 32 MiB, so a model file bigger
than that can't come through the backend. With `DIRECT_UPLOAD_ENABLED=true`
on the backend, the browser instead:

1. asks the backend to start an upload (`POST /api/upload/direct/start`): the
   backend picks the object name (`quote/direct/<random>.stl`) and opens a
   GCS resumable upload session for exactly the declared size;
2. PUTs the file straight to the bucket, in 8 MiB chunks, resuming after a
   failed chunk;
3. asks the backend to finish (`POST /api/upload/direct/complete`): the
   backend reads the object once in 8 MiB pieces (STL check, SHA-256,
   bounding box), moves it to `quote/<sha256>.stl` like every other upload,
   and writes the same `UploadedFile` row.

Only files over 30 MB take this path; smaller ones keep the single request.
Until section 6 is done, a part over 31 MiB (32,505,856 bytes) is not sent to the slicer or the DFM engine (they are
Cloud Run too and would refuse it as bytes): the price call answers "This file is
large, so our team will price it and get back to you shortly." and the part goes
to review before payment, where staff price it by hand. Section 6 lets the slicer
and DFM read stored files themselves, so parts under 50 MB get an automatic price.
Code: `apps/backend/app/api/routes/direct_upload.py`,
`apps/backend/app/services/direct_upload.py`, `apps/frontend/src/lib/directUpload.ts`.

With the flag off (the default) the `/api/upload/direct/*` routes are 404,
`GET /api/upload/config` says `directUploadEnabled: false`, and uploads work
exactly as before. Turning the flag off again is the rollback; files already
uploaded stay readable.

The steps below must be done **in this order**, staging first. Each command
is for one bucket; the two buckets are:

| | Bucket | Backend service | Website |
|---|---|---|---|
| Staging | `gs://calm-segment-184114-uploads-staging` | `backend-staging` | `https://staging.fracktal-quotes.pages.dev` |
| Production | `gs://calm-segment-184114-uploads` | `backend` | `https://fracktal-quotes.appliedadditive.com` |

Project `calm-segment-184114`, region `asia-south1`.

## 1. Check the backend's storage permissions

The backend runs as `317797157742-compute@developer.gserviceaccount.com`
(check with the first command). It already writes uploads, so it should
already hold `roles/storage.objectAdmin` on each bucket (set up in
`docs/GCP-CLOUD-RUN-DEPLOY.md` §10). That role covers everything direct
uploads need: `storage.objects.create` (start the session, copy to the
content key), `storage.objects.get` (size check, chunked read),
`storage.objects.delete` (drop the session object). Nothing to add if the
binding is there. Direct uploads need no `signBlob` and no
`roles/iam.serviceAccountTokenCreator`: the backend opens the session with
its own credentials and the session URL is the browser's permission.

```
gcloud run services describe backend-staging --project=calm-segment-184114 --region=asia-south1 \
  --format="value(spec.template.spec.serviceAccountName)"
gcloud storage buckets get-iam-policy gs://calm-segment-184114-uploads-staging \
  --project=calm-segment-184114 --format=json
```

An empty service account name means the default compute account above. Look
for that account under `roles/storage.objectAdmin` (or `roles/storage.admin`).
Only if it is missing:

```
gcloud storage buckets add-iam-policy-binding gs://calm-segment-184114-uploads-staging \
  --project=calm-segment-184114 \
  --member=serviceAccount:317797157742-compute@developer.gserviceaccount.com \
  --role=roles/storage.objectAdmin
```

Repeat for `gs://calm-segment-184114-uploads` and the `backend` service
before step 5.

## 2. Bucket CORS

The browser PUTs to `storage.googleapis.com`, so each bucket must allow the
website's origin, for `PUT` only: the backend opens the session itself (the
`POST`), and GCS answers the browser's preflight `OPTIONS` from this same
rule, so neither needs listing. `Content-Range` is a request header the browser sends;
`Range` must be exposed or the browser can't see how much was received (the
upload then fails after three retries rather than finishing).

First look at what is set now. `buckets update --cors-file` **replaces** the
whole CORS setting, so merge any existing entries into the file below:

```
gcloud storage buckets describe gs://calm-segment-184114-uploads-staging \
  --project=calm-segment-184114 --format="default(cors_config)"
```

Staging, saved as `cors-staging.json` (localhost is there so a developer can
run the frontend locally against the staging backend):

```json
[
  {
    "origin": [
      "https://staging.fracktal-quotes.pages.dev",
      "http://localhost:8080",
      "http://localhost:5173"
    ],
    "method": ["PUT"],
    "responseHeader": ["Content-Type", "Content-Range", "Range", "Location", "X-Goog-Upload-Status"],
    "maxAgeSeconds": 3600
  }
]
```

```
gcloud storage buckets update gs://calm-segment-184114-uploads-staging \
  --project=calm-segment-184114 --cors-file=cors-staging.json
```

Production, saved as `cors-production.json` (no localhost on the production
bucket):

```json
[
  {
    "origin": [
      "https://fracktal-quotes.appliedadditive.com",
      "https://fracktal-quotes.pages.dev"
    ],
    "method": ["PUT"],
    "responseHeader": ["Content-Type", "Content-Range", "Range", "Location", "X-Goog-Upload-Status"],
    "maxAgeSeconds": 3600
  }
]
```

```
gcloud storage buckets update gs://calm-segment-184114-uploads \
  --project=calm-segment-184114 --cors-file=cors-production.json
```

GCS CORS origins are exact (or `*`): per-PR preview sites
(`https://pr-<n>.fracktal-quotes.pages.dev`) can't upload large files to the
staging bucket unless each is added. Small files still work there.

The backend also refuses to start a session for an origin that isn't in its
own `CORS_ALLOWED_ORIGINS` / `CORS_ALLOWED_ORIGIN_REGEX`, and passes the
origin to GCS when it opens the session, so the session only answers that
site.

## 3. Lifecycle rule for unclaimed uploads

A finished upload that was never completed (the tab closed between the last
chunk and `complete`, or `complete` refused it and the delete failed) stays
under `quote/direct/`. A completed upload is moved out of `quote/direct/`
straight away, so anything left there more than a day or two is unclaimed.
An upload that never finished is not an object at all; GCS drops the
session by itself after 7 days.

`buckets update --lifecycle-file` **replaces** the whole lifecycle setting,
so the new rule is added to the rules already on the bucket, never applied
on its own: that would silently drop the `quote/` and `order/` rules. Keep
whatever is there exactly as it is; `docs/GCP-CLOUD-RUN-DEPLOY.md` §10
explains why those rules may deliberately not be applied yet in production.

The rule to add:

```json
{
  "action": { "type": "Delete" },
  "condition": { "matchesPrefix": ["quote/direct/"], "age": 2 }
}
```

Merge it into the bucket's current rules (needs `jq`; Cloud Shell has it):

```
gcloud storage buckets describe gs://calm-segment-184114-uploads-staging \
  --project=calm-segment-184114 --format="json(lifecycle_config)" > lifecycle-current.json
jq '{rule: ((.lifecycle_config.rule // []) + [{"action": {"type": "Delete"}, "condition": {"matchesPrefix": ["quote/direct/"], "age": 2}}])}' \
  lifecycle-current.json > lifecycle-merged.json
cat lifecycle-merged.json
```

Check `lifecycle-merged.json` before applying it: every rule from
`lifecycle-current.json` is still there, plus the new one at the end. For
example, a bucket holding the rules in `scripts/gcs/lifecycle.json` gives:

```json
{
  "rule": [
    { "action": { "type": "Delete" }, "condition": { "matchesPrefix": ["quote/"], "daysSinceCustomTime": 90 } },
    { "action": { "type": "Delete" }, "condition": { "matchesPrefix": ["order/"], "daysSinceCustomTime": 365 } },
    { "action": { "type": "Delete" }, "condition": { "matchesPrefix": ["quote/direct/"], "age": 2 } }
  ]
}
```

and a bucket with no lifecycle at all gives just the new rule. Then apply the
merged file and read it back:

```
gcloud storage buckets update gs://calm-segment-184114-uploads-staging \
  --project=calm-segment-184114 --lifecycle-file=lifecycle-merged.json
gcloud storage buckets describe gs://calm-segment-184114-uploads-staging \
  --project=calm-segment-184114 --format="default(lifecycle_config)"
```

Same for `gs://calm-segment-184114-uploads` before step 5.

A session object also carries `customTime` from the moment the session
opened, so if the `quote/` rule is applied it removes them too, after 35 days.
Also update `scripts/gcs/lifecycle.json` in a PR if that file is meant to
stay the source of truth (agents don't edit `scripts/gcs/`).

## 4. Turn it on in staging, then test

```
gcloud run services update backend-staging --project=calm-segment-184114 --region=asia-south1 \
  --update-env-vars=DIRECT_UPLOAD_ENABLED=true
```

`--update-env-vars`, never `--set-env-vars` (that replaces every variable and
the backend stops at its JWT startup check). The deploy pipeline doesn't
reset it: `deploy.yml` only changes the image.

Check, on `https://staging.fracktal-quotes.pages.dev`:

1. `curl https://backend-staging-317797157742.asia-south1.run.app/api/upload/config`
   shows `"directUploadEnabled": true`.
2. The upload box says "Maximum file size: 300MB".
3. Upload a 100-300 MB STL on the customer page and click Calculate: a
   progress bar with a percentage and Cancel shows; the part card shows the
   file name, size and box with "Large file: preview not shown"; after the
   upload the part goes to "Our engineers will review" with "This file is
   large, so our team will price it and get back to you shortly."
4. In the browser's network tab: chunked `PUT`s to `storage.googleapis.com`
   answered `308` with a `Range` header, the last one `200`; then
   `POST /api/upload/direct/complete` `200`.
5. Cancel halfway: the upload stops, no `complete` call.
6. Turn the network off for a few seconds during an upload: it resumes.
7. In the bucket, the file is at `quote/<sha256>.stl` and nothing is left
   under `quote/direct/`:
   `gcloud storage ls gs://calm-segment-184114-uploads-staging/quote/direct/`
8. A small STL (under 30 MB) still uploads and prices as before.
9. The same large file in the staff quote builder: progress bar, the part
   shows "This file is large, so our team will price it and get back to you
   shortly.", a price can be typed by hand;
   staff can download the file from the order.

## 5. Production

Only after staging passes, and after steps 1-3 for the production bucket:

```
gcloud run services update backend --project=calm-segment-184114 --region=asia-south1 \
  --update-env-vars=DIRECT_UPLOAD_ENABLED=true
```

Repeat checks 1, 3, 4 and 7 on `https://fracktal-quotes.appliedadditive.com`
with one real large file.

Rollback: the same command with `DIRECT_UPLOAD_ENABLED=false`. Uploads in
progress fail. Files already stored stay readable and still stream in chunks,
and the 31 MiB "priced by our team" cut-off doesn't depend on the flag, so a
stored large file goes to manual review either way. A file between 30 MB and
31 MiB (an old single-request upload, or a direct one) is sliced, as on main.

## 6. Automatic prices up to 50 MB (Metorite 1588)

### What it is

Cloud Run refuses a request body over 32 MiB, so the backend can't send a
31-50 MB file to slicer-service or the DFM engine as bytes. With
`ENGINES_READ_FROM_STORAGE=true` on the backend (and `STORAGE_BACKEND=gcs`),
it sends them the file's storage key instead (`storageKey`,
`quote/<sha256>.stl` or `order/<sha256>.stl`, nothing else is accepted) and
each reads the object from the uploads bucket itself, streamed to a temp
file. Only files over 31 MiB go by key: at or under it the bytes go in one
request as they always have, flag or not. Bytes are also sent when storage
is local (dev) or for an old flat key.

A file that goes by key is never downloaded into the backend (a 50 MB file
plus its bounding-box parse took up to ~375 MB per request). The backend
uses what the direct upload stored on its `UploadedFile` row (bounding box
and triangle count, from the streaming check), the hash in its key (slice
and DFM caches) and the stored object's size. A row from before that is
read once in 8 MiB pieces to measure it, and the result is saved.

If an engine can't read the key (`GCS_BUCKET` or bucket access missing on
that service, the object gone, the internal key refused, or an engine from
before storageKey), it answers with an `error_code` (`STORAGE_UNAVAILABLE`,
`STORAGE_OBJECT_MISSING`, `STORAGE_KEY_INVALID`, `STORAGE_KEY_FORBIDDEN`)
or FastAPI's "Field required" for `file`. Neither circuit breaker counts
these: the engine is up, it just can't read the bucket. What happens next
depends on the engine:

- slicer-service: no slice means no price, so the part goes to our team
  (422 `LARGE_FILE`); it is too big to resend as bytes.
- DFM: a DFM error like any other. The part keeps its real slice and
  price, with verdict `consult` (code `DFM_STORAGE_UNAVAILABLE`), and goes
  to review as today.

| File size | Flag off (default) | Flag on |
|---|---|---|
| up to 31 MiB | sliced + DFM, bytes (as on main) | sliced + DFM, bytes (as on main) |
| over 31 MiB, under `AUTO_PRICE_MAX_BYTES` | priced by our team | sliced + DFM, by key |
| `AUTO_PRICE_MAX_BYTES` (50,000,000) and over | priced by our team | priced by our team |

"Priced by our team" is a 422 `LARGE_FILE` with the message "This file is
large, so our team will price it and get back to you shortly."; the file is
not downloaded, sliced or DFM-checked, and the part goes to review before
payment. `GET /api/upload/config` reports the limit that applies now as
`autoPriceMaxBytes`; the upload box and the part card read it from there.

DFM and the slice still run at the same time, as on main: a part DFM blocks
keeps its price, score and block, and goes to engineers as before.

Settings (backend unless noted):

| Setting | Default | Meaning |
|---|---|---|
| `ENGINES_READ_FROM_STORAGE` | off | send the storage key instead of bytes |
| `AUTO_PRICE_MAX_BYTES` | `50000000` | files this size and over are priced by our team |
| `DFM_MAX_LOAD_TRIANGLES` | unset (250,000 via `DFM_MAX_TRIANGLES`) | the most triangles the backend sends DFM; see step 4 |
| `GCS_BUCKET` (slicer-service, dfm) | unset | the bucket they read keys from; unset, a key read is a 503 |
| `SLICER_MAX_FILE_SIZE_BYTES` (slicer-service) | `50000000` | the slicer's own cap; set it at or above 55,000,000 |

The DFM engine's own cap is 50 MB in code (`MAX_UPLOAD_BYTES` in its
`main.py`): raising `AUTO_PRICE_MAX_BYTES` above 50,000,000 also needs a
DFM-Engine change.

### Steps, in this order, staging first

**1. Merge DFM-Engine and bump the pin.** Merge `feat/storage-key` in
`FracktalWorks/DFM-Engine`. Then, in a fracktal-ops branch off `main`:

```
git submodule update --init apps/dfm
git -C apps/dfm fetch origin
git -C apps/dfm checkout <the merge commit on DFM-Engine main>
git add apps/dfm
git commit -m "dfm: bump pin for storageKey reads (DFM-Engine feat/storage-key)"
```

Open a PR; it touches `apps/dfm`, so a person merges it. Until the pin is
bumped and deployed, DFM answers a key with 422 ("Field required"): files
over 31 MiB are still sliced and priced, but go to review as `consult`
without a DFM score; smaller ones are unaffected (they go as bytes). The backend never sends more than 31 MiB of bytes.

**2. Let the engines read the bucket.** Find each service's account (an
empty answer means the default compute account,
`317797157742-compute@developer.gserviceaccount.com`):

```
gcloud run services describe slicer-service-staging --project=calm-segment-184114 --region=asia-south1 \
  --format="value(spec.template.spec.serviceAccountName)"
gcloud run services describe dfm-staging --project=calm-segment-184114 --region=asia-south1 \
  --format="value(spec.template.spec.serviceAccountName)"
```

If it is the default compute account and section 1 found it holding
`roles/storage.objectAdmin` on the bucket, nothing to add. Otherwise give
that account read access, nothing more:

```
gcloud storage buckets add-iam-policy-binding gs://calm-segment-184114-uploads-staging \
  --project=calm-segment-184114 \
  --member=serviceAccount:<that account> --role=roles/storage.objectViewer
```

Then set the bucket and the slicer's cap (`--update-env-vars`, never
`--set-env-vars`):

```
gcloud run services update slicer-service-staging --project=calm-segment-184114 --region=asia-south1 \
  --update-env-vars=GCS_BUCKET=calm-segment-184114-uploads-staging,SLICER_MAX_FILE_SIZE_BYTES=55000000
gcloud run services update dfm-staging --project=calm-segment-184114 --region=asia-south1 \
  --update-env-vars=GCS_BUCKET=calm-segment-184114-uploads-staging
```

Steps 3, 4 and 5 must be done in that order: dfm memory 8 GiB, then
`DFM_MAX_LOAD_TRIANGLES`, then the flag. Raising the triangle cap before
the memory can OOM the dfm service; turning the flag on before the cap
slices files over 31 MiB but skips DFM for most of them (they go to manual
review). While the flag is on and the cap is unset or under 1,000,000, the
backend logs a WARNING at startup saying so.

**3. Give DFM the memory.** A clean 50 MB, 1M-triangle mesh takes DFM about
1.6 GiB; with `--concurrency=3` that is about 4.8 GiB, over today's 4 GiB:

```
gcloud run services update dfm-staging --project=calm-segment-184114 --region=asia-south1 --memory=8Gi
```

(2 CPUs allow up to 8 GiB.) The slicer's 4 GiB is enough: the same mesh
slices in about 0.66 GiB.

**4. Let the backend send DFM detailed meshes.** The backend still refuses
to send DFM a mesh over 250,000 triangles (about 12 MB of binary STL); such a
part is priced but goes to manual review ("too detailed for our automatic
printability check"). DFM-Engine checks a mesh over 250k on a simplified
copy and refuses only above 1.5M, so once step 3 is done:

```
gcloud run services update backend-staging --project=calm-segment-184114 --region=asia-south1 \
  --update-env-vars=DFM_MAX_LOAD_TRIANGLES=1500000
```

Set it on the backend only. On the dfm service `DFM_MAX_TRIANGLES` is the
full-resolution analysis budget and must stay 250,000.

**5. Turn it on.**

```
gcloud run services update backend-staging --project=calm-segment-184114 --region=asia-south1 \
  --update-env-vars=ENGINES_READ_FROM_STORAGE=true
```

`AUTO_PRICE_MAX_BYTES` needs setting only to change the 50 MB default.

**6. Check, on staging:**

1. `curl https://backend-staging-317797157742.asia-south1.run.app/api/upload/config`
   shows `"autoPriceMaxBytes": 50000000`.
2. With direct uploads on, the upload box says "Maximum file size: 300 MB"
   and "Files over 50 MB are priced by our team."
3. A 35-49 MB clean STL: Calculate gives a real price (print time, mass) in
   about a minute; the slicer and dfm logs show a `storageKey` read, not an
   upload.
4. A 50 MB or bigger STL: "This file is large, so our team will price it and
   get back to you shortly."; no slicer or dfm log line for it.
5. A small STL prices as before.
6. A part that fails DFM (very thin walls) still shows its price with the
   block, and goes to engineers.

Then repeat steps 2-6 for `slicer-service`, `dfm`, `backend` and
`gs://calm-segment-184114-uploads`.

Rollback: `ENGINES_READ_FROM_STORAGE=false` on the backend. Everything over
31 MiB goes back to our team; nothing else changes. The engine settings can
stay.
