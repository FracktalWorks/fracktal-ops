# DB schema review + file-storage architecture proposal (2026-09-02)

Written in direct response to: "check where... how the customer .stl files
were storing in the DB, is that file path can be rendered for 3D preview
at the internal portal... clearly analyse the DB schema, and come up with
your real consideration as a proposal."

This is not a bug list — `docs/ORDER-QUOTE-FLOW-AUDIT-2026-09-02.md`
already is one, and its Finding 3 addendum (added alongside this doc)
covers the newest live report. This document is the requested synthesis:
how file storage actually works, what's live-broken about it right now
(a regression from today's own Render→Cloud Run cutover, already fixed),
and a holistic read of the schema's shape with an opinionated
recommendation on where it should go next.

---

## Part 1 — How a customer's STL actually gets stored, and whether it
renders in the internal portal

**Storage**: `upload.py` writes the raw file bytes to a Supabase Storage
bucket (`storage_service.store_file`, threadpool-offloaded since
supabase-py's client is synchronous). That's the only place file bytes
live — there's no local disk, no CDN, nothing else.

**The URL that gets persisted is the problem.** `upload.py` does this:

```python
proxy_url = str(request.url_for("get_file", filename=unique_filename))
# ... later:
"fileUrl": proxy_url
```

`request.url_for` builds an **absolute URL from whatever host served that
specific upload request** — e.g. `https://backend-317797157742.
asia-south1.run.app/api/files/<uuid>.stl` today, or
`https://fracktal-backend.onrender.com/api/files/<uuid>.stl` for anything
uploaded before this session's cutover. That string is then stored
verbatim in `UploadedFile.fileUrl`, and copied forward unchanged into
`QuoteLineItem.folderPath` and `OrderItem.folderPath` whenever a quote or
order is created from it (`pricing.py:791`, and `orders.py`'s
order-creation copies `folderPath` straight from the `QuoteLineItem`).

**This is fine right up until the backend's host changes** — which is
exactly what happened today. I verified this live, not theoretically:
my own test order's file, uploaded earlier this session before the
cutover, has `https://fracktal-backend.onrender.com/api/files/
d08713cd-3cfe-4b57-9525-8b5fa2fb6bbe.stl` baked into its `folderPath`.
Render is now suspended:

```
curl https://fracktal-backend.onrender.com/api/files/d08713cd-...stl
→ HTTP 503
```

So the answer to "can that file path be rendered for 3D preview at the
internal portal" was, as of finding this: **no, not for anything
uploaded before today** — a direct, self-inflicted side effect of the
cutover, not a pre-existing bug.

**Correction — this doc originally said "anything uploaded from now on
is fine by construction." That was wrong, and live testing caught it the
same day.** Cloud Run terminates TLS at its own edge and forwards plain
HTTP to the container; Uvicorn wasn't told to trust `X-Forwarded-Proto`
(no `--proxy-headers`), so `request.url.scheme` inside FastAPI always
read `http`, not `https`, regardless of the real public scheme. Every
file uploaded since the cutover — not just pre-cutover ones — was being
stored with an `http://` URL, which the `https://` frontend then blocked
as mixed content. Found via a real customer's checkout console error the
same day this doc was written, root-caused in `apps/backend/Dockerfile`
(`CMD uv run uvicorn ...` missing `--proxy-headers
--forwarded-allow-ips='*'`), fixed, redeployed, and verified: a fresh
upload against the new revision now returns `https://` and the file
fetches `200`. `getCleanModelUrl`'s fix (below) already masked this for
any consumer routing through it, since it rebuilds the URL from scratch
against `VITE_BACKEND_URL` regardless of the stored scheme — but this
closes it at the actual source instead of relying on that mitigation
alone.

**Why the frontend didn't already save this.** `apps/frontend/src/lib/
blobRegistry.ts`'s `getCleanModelUrl` — the one function every real model
viewer in the app routes through (`ModelThumbnail`, `ModelViewer`,
`InlinePartCard`, `InternalJobCard`, `InternalOrderDetail`,
`InternalProjectDetail`, `CheckoutPage`) — already had defensive
URL-rewriting logic, but only for one specific case: a *raw* Supabase
storage URL (matched by `url.includes('supabase.co')`) gets rewritten to
go through the backend proxy at the **current** `VITE_BACKEND_URL`. A
URL that was *already* a backend-proxy URL, just pointing at an
*old* backend host, doesn't match that check at all and fell through
unchanged to `return url` — the frontend would genuinely attempt to
fetch the dead host and fail.

**Fix applied** (`blobRegistry.ts`, this session): generalized the same
rewrite to also match the `/api/files/` path shape regardless of host,
not just the `supabase.co` domain:

```ts
if (url.includes('supabase.co') || url.includes('/api/files/')) {
  const filename = url.split('/').pop();
  if (filename) {
    const BACKEND = import.meta.env.VITE_BACKEND_URL || 'http://localhost:8001';
    return `${BACKEND}/api/files/${filename}`;
  }
}
```

Since the storage key (the UUID filename) never changes even when the
serving host does, extracting just the filename and re-resolving it
against whatever `VITE_BACKEND_URL` the *current* frontend build was
compiled with is enough to repair this — **retroactively, for every
already-stored pre-cutover URL, with no DB migration needed.** This one
frontend fix makes every existing customer/internal 3D preview
self-healing across this migration and any future one, since the
resolution now happens at *read* time against the current host instead
of trusting whatever was baked in at *write* time. Type-checked clean
(`tsc -b`, 0 errors); not yet redeployed — see Next steps.

**What this does not fix**: anything that reads `fileUrl`/`folderPath`
directly rather than through `getCleanModelUrl` (I checked — nothing
does, all 9 real consumers already route through it) would still be
broken. And this is a mitigation, not a root-cause fix — see the
proposal below for what actually closes the gap at the source.

---

## Part 2 — The DB schema, read as one connected system

Individual gaps here have surfaced piecemeal across this session (P0-P3
in `CLAUDE.md`, the flow audit's 6 findings, this doc's Part 1). Reading
them together, they're mostly one pattern repeated in different places:

### Pattern: every write path is insert-only, snapshot-only, with no
supersede/versioning concept

- `QuoteLineItem` — a new row on **every** `/pricing/calculate` call,
  unconditionally (Part 1 of the flow audit's Finding 3, and its
  addendum added today). No FK or flag ever marks a row as "replaced by
  a later one." A part recalculated 5 times leaves 4 permanently orphaned
  rows.
- `Project`/`ProjectItem` — similarly re-derived from scratch on every
  internal "open," because nothing on `ProjectItem` remembers the last
  real slice/DFM run (`docs/TEAM-TASKS.md`'s already-scoped fix).
- `Order`/`OrderItem` — the one place that *does* get this closer to
  right: `OrderItem.quoteLineId` is `@unique`, so at least an Order's own
  items can't double-claim the same `QuoteLineItem`. But nothing stops
  the *same customer session* from producing 5 different `QuoteLineItem`
  rows for what's conceptually one part getting priced 5 times before
  the customer ever hits checkout.

**Why this matters as one thing, not five**: the fix is the same shape
in every case — a real "this supersedes that" relationship, or a
"reuse an existing row if the input hash is unchanged" short-circuit, or
both. Fixing `QuoteLineItem` alone (Finding 3's originally-scoped fix)
would leave the identical pattern live in `Project`/`ProjectItem`.
Worth deciding once, as a schema-level convention, rather than
patching each model separately as its own symptom gets reported.

### Pattern: two disconnected "session" entities feeding one identity gap

`User` (login identity) and `Customer` (billing/business record) have
**no FK relation at all** — deliberately removed 2026-08-18 because
nothing populated it. Ownership is matched by email string at
authorization-check time instead (`quotes.py::_assert_quote_owner`,
`orders.py::create_order_from_quote_lines`). This works today only
because email is treated as a reliable join key — it silently breaks the
moment a customer signs up with a different email than the one on a
guest order, or changes their account email. `Project.userId` now links
directly to `User` (fixed this session, Finding 2), but `Customer` still
doesn't link to `User` at all — the fix this session closed one of two
identity gaps, not both.

### Pattern: no parent "Quote" entity

There is no `Quote` model — `QuoteLineItem` rows are the entire
representation of a quote, grouped only implicitly by shared
`orderId`/`projectId`/`customerId`. This is why "Quote ID splitting"
(Finding 5) reads as fragmentation in the internal UI: there's no single
row to say "these 3 QuoteLineItems are one logical quote sent to one
customer on one date," only inference from shared foreign keys. A dead
`Quote` header model *did* exist in this schema once and was removed as
unused dead code (P1 item 7 in `CLAUDE.md`) — removing it was correct at
the time (nothing referenced it), but the underlying need it would have
served (a real parent-quote grouping) never got rebuilt, and the
QuoteLineItem-per-recalculation problem above makes the gap sharper than
it was when that removal happened.

### Pattern: absolute URLs stored where a stable key belongs

Covered in depth in Part 1 — `UploadedFile.fileUrl`,
`QuoteLineItem.folderPath`, `OrderItem.folderPath`, `ProjectItem.fileUrl`
all store a full absolute URL rather than a storage key. This is the
same design smell in four different columns; Part 1's frontend fix
mitigates all four at once because they all eventually flow through
`getCleanModelUrl`, but the schema itself still bakes in a
host-dependent value at every one of those four points.

---

## Part 3 — Proposal

Presented as a recommendation for your call, not something I've started
implementing — consistent with how the rest of this session's
architecture questions have worked (plan → discuss → decide →
implement).

**1. Fix file-URL storage at the source, not just at read time (do this
soon, low risk).** Store the storage key/filename only —
`UploadedFile.storageKey` — and have every consumer (`upload.py`'s own
response, `pricing.py:791`, `orders.py`'s copy-forward,
`ProjectItem.fileUrl`) resolve the actual URL from that key plus
whatever the *current* backend host is, at write time on the backend
side (mirroring what `getCleanModelUrl` now does client-side). This is
an additive column + a resolver function, not a breaking change — old
rows keep their absolute `fileUrl` as a fallback until backfilled. Once
in place, `getCleanModelUrl`'s pattern-matching becomes a defensive
belt-and-suspenders layer instead of the *only* thing standing between a
host migration and a broken preview. I'd frame this as a same-week
follow-up, not urgent-tonight — today's actual break is already
mitigated by the frontend fix above.

**2. Give `QuoteLineItem` (and eventually `Project`/`ProjectItem`) a real
supersede concept.** Two independent, complementary changes:
   - **Client-side**: don't call `/pricing/calculate` again if nothing
     that affects price actually changed since the last successful call
     for this part (hash the relevant config fields, compare before
     firing). This alone kills most of the auto-triggered duplicate
     calls from the orientation-apply effect, and removes the visible
     "wipe and refigure" flash for a no-op recalculation.
   - **Server-side**: add `supersedesId` (self-relation) to
     `QuoteLineItem`, or upsert-by-(session/customer + geometryHash +
     configJson hash) instead of unconditional create. This is the part
     that actually fixes "duplicate/invalid order shows up in internal
     portal" — internal-facing lists can then filter to "latest per
     part" instead of showing every historical draft as if it were live.
   I'd sequence these together: the client-side change reduces volume
   immediately and is low-risk; the server-side change is the real fix
   and touches more surface area (list endpoints, order-creation logic
   that currently assumes one `QuoteLineItem` = one real quote attempt).

**3. Decide whether a real `Quote` parent entity is worth rebuilding.**
   Not urgent on its own, but item 2's server-side fix is a natural place
   to reintroduce it — if `QuoteLineItem` rows start getting explicitly
   superseded/grouped, a thin `Quote { id, customerId, sentAt, status }`
   header with `QuoteLineItem.quoteId` FK turns "Quote ID splitting"
   from an inferred pattern into an actual, correct one-to-many
   relationship. I'd only build this alongside item 2, not before it —
   building the header without also fixing the insert-only problem just
   gives duplicate rows a parent to duplicate under.

**4. Link `Customer` to `User`.** Lower urgency than the above (email
   matching hasn't caused a reported incident yet), but worth doing
   opportunistically the next time either model is touched, since it's
   the other half of the identity gap Finding 2's fix only partially
   closed.

**Not recommending right now**: a full versioning/audit-log layer across
every model (`EngineConfigAudit`-style history for `QuoteLineItem`,
`Project`, etc.) — real gap per `docs/PRICING-ENGINE-SPEC.md`'s
reconciliation notes for *admin config* specifically, but extending that
pattern to every customer-facing quoting entity is a much bigger lift
than what's actually being asked for here (stop the duplicates, keep the
preview working), and would be over-building ahead of a concrete need.

---

## Next steps (my read, awaiting your call)

1. ~~Redeploy the frontend with the `blobRegistry.ts` fix~~ — **done.**
   Built, deployed to Cloudflare Pages, verified live on both the
   `.pages.dev` domain and the custom domain (zero Render references,
   Cloud Run host present in the shipped bundle).
2. ~~Fix the Cloud Run scheme bug at the source~~ — **done.** Added
   `--proxy-headers --forwarded-allow-ips='*'` to the backend's Dockerfile,
   redeployed (revision `backend-00002-knf`), verified a fresh upload now
   returns `https://` and the file is fetchable.
3. A minor, non-blocking side finding while verifying this live: the
   customer checkout page fired two 403s against `/api/admin/machines/`
   and `/api/admin/processes/` — `useMachinesQuery`/`useProcessesQuery`
   (`apps/frontend/src/hooks/useReferenceData.ts`) gate on
   `useStaffAuthStore`'s cached `role` field, not on whether a valid
   staff token is actually present. Testing both the internal and
   customer logins in the same browser this session left a stale
   `internal`/`admin` role cached, so the customer session's checkout
   page believed it was staff and called the staff-only endpoint. Didn't
   affect the actual order (it saved successfully) — cosmetic console
   noise, not fixed, needs the auth-store shape confirmed before touching
   the gate condition.
4. Everything in Part 3 is a real proposal awaiting prioritization, not
   started — same posture as the rest of this session's findings.
