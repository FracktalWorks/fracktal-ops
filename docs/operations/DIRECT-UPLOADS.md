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
A part over 31 MiB (32,505,856 bytes) is not sent to the slicer or the DFM engine (they are
Cloud Run too and would refuse it): the price call answers "Large file:
priced by our team" and the part goes to review before payment, where staff
price it by hand. Code: `apps/backend/app/api/routes/direct_upload.py`,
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
   upload the part goes to "Our engineers will review" with "Large file:
   priced by our team".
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
   shows "Large file: priced by our team", a price can be typed by hand;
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
