"""
Fracktal OPS — end-to-end API smoke test
========================================
Drives the real customer journey against a locally running stack using the
same request shapes the frontend sends. Run from apps/backend so the venv
and .env are available:

    cd apps/backend && uv run python ../../scripts/smoke.py

Requires: backend :8001, slicer :8002, dfm :8006 (frontend not needed —
this covers the API layer; see docs/SMOKE-TEST.md for the browser pass).

Admin-gated checks (config, internal projects list, quotes, order status
update) need a real admin credential — POST /auth/staff/register itself
requires an existing admin token, so this script cannot mint its own.
Set SMOKE_ADMIN_EMAIL/SMOKE_ADMIN_PASSWORD to an account made via
`uv run python seed_admin.py` to run them; otherwise they're skipped,
not failed.

Exits 0 only if every step passes (skips don't count as failures). Creates
clearly-named SMOKETEST data and deletes it afterwards.
"""

import io
import math
import os
import struct
import sys
import secrets

import httpx

BACKEND = "http://127.0.0.1:8001/api"
SLICER = "http://127.0.0.1:8002"
DFM = "http://127.0.0.1:8006"

PASS = "PASS"
FAIL = "FAIL"
results: list[tuple[str, str, str]] = []


def check(name: str, ok: bool, detail: str = ""):
    results.append((PASS if ok else FAIL, name, detail))
    print(f"[{PASS if ok else FAIL}] {name}" + (f" — {detail}" if detail else ""))
    return ok


def make_box_stl(x=20.0, y=15.0, z=10.0) -> bytes:
    """Binary STL of an axis-aligned box — no external deps."""
    v = [
        (0, 0, 0), (x, 0, 0), (x, y, 0), (0, y, 0),
        (0, 0, z), (x, 0, z), (x, y, z), (0, y, z),
    ]
    # 12 triangles (outward winding)
    faces = [
        (0, 2, 1), (0, 3, 2),  # bottom  (normal -z)
        (4, 5, 6), (4, 6, 7),  # top     (+z)
        (0, 1, 5), (0, 5, 4),  # front   (-y)
        (1, 2, 6), (1, 6, 5),  # right   (+x)
        (2, 3, 7), (2, 7, 6),  # back    (+y)
        (3, 0, 4), (3, 4, 7),  # left    (-x)
    ]
    buf = io.BytesIO()
    buf.write(b"\0" * 80)
    buf.write(struct.pack("<I", len(faces)))
    for a, b, c in faces:
        pa, pb, pc = v[a], v[b], v[c]
        ux = (pb[0] - pa[0], pb[1] - pa[1], pb[2] - pa[2])
        vx = (pc[0] - pa[0], pc[1] - pa[1], pc[2] - pa[2])
        n = (ux[1] * vx[2] - ux[2] * vx[1],
             ux[2] * vx[0] - ux[0] * vx[2],
             ux[0] * vx[1] - ux[1] * vx[0])
        ln = math.sqrt(sum(k * k for k in n)) or 1.0
        buf.write(struct.pack("<3f", *(k / ln for k in n)))
        for p in (pa, pb, pc):
            buf.write(struct.pack("<3f", *p))
        buf.write(struct.pack("<H", 0))
    return buf.getvalue()


def main() -> int:
    stl = make_box_stl()
    email = f"smoketest-{secrets.token_hex(4)}@fracktalsmoke.com"
    pw = "SmokeTest#2026"
    order_id = None
    token = None

    # ── 0. health ────────────────────────────────────────────────────────
    for name, url in (("backend", f"{BACKEND.rsplit('/api', 1)[0]}/"),
                      ("slicer", f"{SLICER}/health"),
                      ("dfm", f"{DFM}/health")):
        try:
            r = httpx.get(url, timeout=10)
            check(f"health: {name}", r.status_code == 200)
        except Exception as e:
            check(f"health: {name}", False, str(e))

    if any(s == FAIL for s, *_ in results):
        print("\nServices down — aborting journey steps.")
        return 1

    # ── 1. security guards (unauthenticated) ────────────────────────────
    r = httpx.get(f"{BACKEND}/projects/", timeout=15)
    check("guard: unauth projects list is 401", r.status_code == 401, f"got {r.status_code}")
    r = httpx.get(f"{BACKEND}/internal/engine/settings", timeout=15)
    check("guard: unauth engine settings is 401", r.status_code == 401, f"got {r.status_code}")

    # ── 2. upload → slicer + dfm + audit row ─────────────────────────────
    r = httpx.post(f"{BACKEND}/files/upload",
                   files={"files": ("smoketest-box.stl", stl, "application/octet-stream")},
                   timeout=400)
    ok = r.status_code == 200
    f0 = r.json()["files"][0] if ok else {}
    check("upload: 200 with analysis", ok and f0.get("analysis") is not None,
          f0.get("analysisError") or "")
    check("upload: dfm attached", ok and f0.get("dfm") is not None, f0.get("dfmError") or "")
    check("upload: audit row id returned", bool(f0.get("uploadedFileId")))
    stored_name = f0.get("stored_name")

    # ── 3. direct slice with the card's payload (materialKey + quality) ──
    # printerId "julia_basic" was retired the same week julia_250 became
    # the real default (see CLAUDE.md's history) -- this test silently
    # 400'd on "Invalid Printer_id" ever since, cascading into a KeyError
    # a few lines below since `analysis` never got real geometry/slicer
    # keys. Found live 2026-08-19 running this against a real deploy.
    r = httpx.post(f"{SLICER}/analyze",
                   files={"file": ("smoketest-box.stl", stl, "application/octet-stream")},
                   data={"printerId": "julia_250", "infillPercent": "20",
                         "layerHeight": "0.2", "qualityType": "normal",
                         "supportEnabled": "true", "materialKey": "cf-nylon"},
                   timeout=400)
    ok = r.status_code == 200
    analysis = r.json() if ok else {}
    s = analysis.get("slicer", {})
    density = (s.get("massGrams", 0) / (s.get("filamentVolumeMm3", 1) / 1000)) if s.get("filamentVolumeMm3") else 0
    check("slice: cf-nylon density-correct mass", ok and abs(density - 1.14) < 0.01,
          f"implied density {density:.3f} (want 1.14)")
    check("slice: filamentVolumeMm3 present", s.get("filamentVolumeMm3", 0) > 0)

    # ── 4. dfm full analysis fast (geometry-only auto-orient) ────────────
    import time
    t0 = time.time()
    r = httpx.post(f"{DFM}/analyze",
                   files={"file": ("smoketest-box.stl", stl, "application/octet-stream")},
                   data={"overhangThreshold": "45", "thinWallLimit": "2", "autoOrient": "true"},
                   timeout=125)
    took = time.time() - t0
    check("dfm: analyze with auto-orient < 30s", r.status_code == 200 and took < 30,
          f"{took:.1f}s")

    # ── 5. price with the real /pricing/calculate contract ───────────────
    # PriceRequest is {uploadedFileId, config, dfmMeasurements?} — it does
    # NOT accept raw geometry/slicer blobs (that shape predates the
    # server-authoritative pricing rework). Reuses the uploadedFileId the
    # upload step in part 2 already got back. Found live 2026-08-19
    # running this against a real deploy.
    calc_req = {"uploadedFileId": f0.get("uploadedFileId"),
                "config": {"materialId": "PLA", "infillPercent": 20,
                           "precisionId": "standard", "quantity": 1, "processId": "FDM"}}
    r = httpx.post(f"{BACKEND}/pricing/calculate", json=calc_req, timeout=30)
    ok = r.status_code == 200
    p = r.json() if ok else {}
    check("price: breakdown returned", ok and p.get("unit_price", 0) > 0,
          f"unit {p.get('unit_price')}")
    check("price: machine time priced", ok and p.get("break_down", {}).get("machineTime_price", 0) > 0)
    # marginPercent/resolvedMachine are deliberately nulled for non-staff
    # callers (pricing.py's _is_staff_caller gate, ~line 743) so shop-floor
    # margin never leaks into a guest/customer pricing response — this
    # anonymous call can never see it. Margin's actual presence is verified
    # indirectly below (admin-gated "config: margin edit changes next
    # quote"). Found live 2026-08-19; the prior version of this check
    # crashed with a TypeError comparing None > 0.
    check("price: margin hidden from anonymous caller", ok and p.get("marginPercent") is None,
          f"margin {p.get('marginPercent')}")
    baseline_unit = p.get("unit_price", 0)

    # ── 6. admin config drives the price (no restart) ────────────────────
    # NOTE: POST /auth/staff/register is intentionally gated behind an
    # existing admin's bearer token (auth.py's require_role(["admin"])
    # dependency has no bootstrap exception) -- there is no open
    # self-registration this script can use to mint its own admin from
    # nothing. Set SMOKE_ADMIN_EMAIL/SMOKE_ADMIN_PASSWORD to a real admin
    # account (e.g. one made via `uv run python seed_admin.py`) to
    # exercise the admin-gated checks below; without them they're SKIPPED,
    # not failed -- this is the intended security model, not a bug.
    # Found live 2026-08-19 running this against a real deploy, where every
    # check below had silently cascaded to FAIL off a 401 on this step.
    # /auth/admin/login was removed 2026-09-12 (merged into the universal
    # /auth/login, which already returns the account's real role) -- see
    # auth.py's own comment at that spot.
    admin_email = os.environ.get("SMOKE_ADMIN_EMAIL")
    admin_password = os.environ.get("SMOKE_ADMIN_PASSWORD")
    if admin_email and admin_password:
        lr = httpx.post(f"{BACKEND}/auth/login",
                         json={"email": admin_email, "password": admin_password}, timeout=30)
        token = lr.json().get("access_token") if lr.status_code == 200 else None
        check("auth: admin login (SMOKE_ADMIN_EMAIL)", bool(token), f"got {lr.status_code}")
    else:
        print("[SKIP] admin-gated checks — set SMOKE_ADMIN_EMAIL/SMOKE_ADMIN_PASSWORD to run them")
    H = {"Authorization": f"Bearer {token}"} if token else {}

    if token:
        httpx.patch(f"{BACKEND}/internal/engine/settings/default_margin_percent",
                    json={"value": 60}, headers=H, timeout=30)
        r = httpx.post(f"{BACKEND}/pricing/calculate", json=calc_req, timeout=30)
        changed_unit = r.json().get("unit_price", 0)
        httpx.patch(f"{BACKEND}/internal/engine/settings/default_margin_percent",
                    json={"value": 25}, headers=H, timeout=30)
        r = httpx.post(f"{BACKEND}/pricing/calculate", json=calc_req, timeout=30)
        restored_unit = r.json().get("unit_price", 0)
        check("config: margin edit changes next quote", changed_unit > baseline_unit,
              f"{baseline_unit} -> {changed_unit}")
        check("config: restore reproduces baseline", abs(restored_unit - baseline_unit) < 0.01)

    # ── 7. multi-process sanity ───────────────────────────────────────────
    # seed_catalog.py deliberately seeds ONLY the FDM Process row ("SLA/DLP/
    # SLS/MJF/PolyJet/VacuumCasting deliberately [not seeded]", its own
    # comment) -- multi-process cost models exist in process_models.py but
    # aren't turned on with data anywhere the standard seed script has run.
    # A correctly-seeded environment 400s on processId="SLS" by design, so
    # this can only ever be a SKIP, not a real check, until process rows
    # for the other families are seeded. Found live 2026-08-19.
    sls_req = dict(calc_req, config=dict(calc_req["config"], processId="SLS"))
    r = httpx.post(f"{BACKEND}/pricing/calculate", json=sls_req, timeout=30)
    if r.status_code == 200:
        sls = r.json()
        check("process: SLS has zero support cost",
              sls.get("break_down", {}).get("support_cost") == 0.0)
    else:
        print(f"[SKIP] process: SLS has zero support cost — no active SLS Process row ({r.status_code})")

    # ── 8. checkout → order ──────────────────────────────────────────────
    # customers/checkout's cart items are ConfirmOrderItemPayload
    # (quoteLineId + quantity + ignoreDfm + overrideReason), not the old
    # fabricated unitPrice/totalPrice shape -- that was the exact
    # client-supplied-price hole the P0-1 server-authoritative-pricing fix
    # closed (CLAUDE.md), so a request in the old shape now 422s on a
    # missing quoteLineId. Reuses the real, already-persisted quote from
    # step 5 instead of a hand-typed price. Found live 2026-08-19 running
    # this against a real deploy.
    checkout_quantity = 2
    r = httpx.post(f"{BACKEND}/customers/checkout", json={
        "customer": {"fullName": "SMOKETEST Customer", "email": email,
                     "phone": "8888888888", "company": "Smoke Co"},
        "delivery": {"method": "courier",
                     "address": {"line1": "1 Test St", "city": "Bengaluru",
                                 "state": "KA", "postalCode": "560001"}},
        "payment": {"method": "bank_transfer"},
        "cart": [{"quoteLineId": p.get("quoteLineId"), "quantity": checkout_quantity}],
        "notes": "SMOKETEST order — safe to delete",
    }, timeout=60)
    ok = r.status_code == 201
    o = r.json() if ok else {}
    order_id = o.get("orderId")
    expected_subtotal = round(baseline_unit * checkout_quantity, 2)
    expected_total = round(expected_subtotal + round(expected_subtotal * 0.18, 2) + 150.0, 2)
    check("checkout: order created with GST+delivery",
          ok and abs(o.get("total", -1) - expected_total) < 0.01,
          f"total {o.get('total')} (expect {expected_total} = {expected_subtotal} + GST + 150 courier)"
          + ("" if ok else f", body={r.text[:200]}"))

    # ── 9. internal portal: projects, DFM lead-routing, quoting, factory ──
    project_id = None
    quote_item_id = None

    # Phase 1 — internal Projects list/detail (role-gated read + file link)
    r = httpx.post(f"{BACKEND}/projects/", json={
        "name": "SMOKETEST Project", "customerEmail": email, "status": "configuring",
        "items": [{"fileName": "smoketest-box.stl", "fileUrl": f"{BACKEND}/files/{stored_name}",
                   "quantity": 1}] if stored_name else
                 [{"fileName": "smoketest-box.stl", "quantity": 1}],
    }, timeout=30)
    ok = r.status_code == 201
    project_id = r.json().get("project", {}).get("id") if ok else None
    check("projects: create returns 201", ok, f"got {r.status_code}")

    if token:
        r = httpx.get(f"{BACKEND}/projects/", params={"customerEmail": email}, headers=H, timeout=30)
        found = any(p.get("id") == project_id for p in r.json().get("projects", [])) if r.status_code == 200 else False
        check("projects: internal list (role-gated) shows it", found, f"got {r.status_code}")
    else:
        print("[SKIP] projects: internal list (role-gated) shows it — no admin token")

    if stored_name:
        r = httpx.get(f"{BACKEND}/files/{stored_name}", timeout=30)
        check("projects: item fileUrl resolves via files proxy", r.status_code == 200,
              f"got {r.status_code}")

    # Phase 2 — DFM<30 force-rule (server-side, regardless of requested status)
    # projects.py's DFM_LEAD_THRESHOLD was lowered from 50 to 30 on
    # 2026-08-04; this test still used dfmScore=35, which clears 30 and
    # correctly stays "configuring" -- not a deploy bug, a stale threshold
    # assumption. Found live 2026-08-19 running this against a real deploy.
    r = httpx.post(f"{BACKEND}/projects/", json={
        "name": "SMOKETEST DFM Force-Rule", "customerEmail": email, "status": "configuring",
        "items": [{"fileName": "weak-part.stl", "quantity": 1, "dfmScore": 20, "dfmVerdict": "fail"}],
    }, timeout=30)
    force_rule_project_id = r.json().get("project", {}).get("id") if r.status_code == 201 else None
    r = httpx.get(f"{BACKEND}/projects/{force_rule_project_id}", timeout=30) if force_rule_project_id else None
    check("projects: dfmScore<30 forces needs_help server-side",
          bool(force_rule_project_id) and r is not None and r.status_code == 200
          and r.json().get("project", {}).get("status") == "needs_help",
          f"status={r.json().get('project', {}).get('status') if r else 'n/a'}")

    # Phase 4 — quoting against a Project (projectId/status on QuoteLineItem)
    if token:
        r = httpx.post(f"{BACKEND}/quotes/", json=[{
            "projectId": project_id, "status": "sent", "quantity": 1, "calculatedPrice": 100.0,
        }], headers=H, timeout=30)
        ok = r.status_code == 201
        items = r.json().get("items", []) if ok else []
        quote_item_id = items[0]["id"] if items else None
        check("quotes: create with projectId + status persists both",
              ok and items and items[0].get("projectId") == project_id and items[0].get("status") == "sent",
              f"got {items[0] if items else r.text}")

        r = httpx.get(f"{BACKEND}/quotes/", params={"project_id": project_id}, headers=H, timeout=30)
        check("quotes: project_id filter returns the line item",
              r.status_code == 200 and any(q.get("id") == quote_item_id for q in r.json().get("quotes", [])),
              f"got {r.status_code}")
    else:
        print("[SKIP] quotes: create with projectId + status persists both — no admin token")
        print("[SKIP] quotes: project_id filter returns the line item — no admin token")

    # Simulates saveQuoteToBackend's client-side auto-flip after a 'sent' save
    httpx.patch(f"{BACKEND}/projects/{project_id}", json={"status": "quoted"}, timeout=30)
    r = httpx.get(f"{BACKEND}/projects/{project_id}", timeout=30)
    check("quotes: project auto-flips to quoted after sent quote",
          r.status_code == 200 and r.json().get("project", {}).get("status") == "quoted",
          f"status={r.json().get('project', {}).get('status')}")

    # Phase 5 — auth gap fix on order status update
    r = httpx.patch(f"{BACKEND}/customers/orders/{order_id}/status",
                     json={"status": "in_production"}, timeout=30)
    check("orders: unauth status update is 401", r.status_code == 401, f"got {r.status_code}")
    if token:
        r = httpx.patch(f"{BACKEND}/customers/orders/{order_id}/status",
                         json={"status": "in_production"}, headers=H, timeout=30)
        check("orders: internal-token status update succeeds", r.status_code == 200,
              f"got {r.status_code}")
    else:
        print("[SKIP] orders: internal-token status update succeeds — no admin token")

    # ── 10. cleanup (best effort) ─────────────────────────────────────────
    try:
        import asyncio
        import asyncpg
        from dotenv import load_dotenv
        # find_dotenv searches from THIS file's dir — load cwd's .env explicitly
        # (the runner is `cd apps/backend && uv run python ../../scripts/smoke.py`)
        load_dotenv(os.path.join(os.getcwd(), ".env"))

        async def cleanup():
            db_url = os.environ.get("DIRECT_URL") or os.environ.get("DATABASE_URL")
            if not db_url:
                raise RuntimeError("DIRECT_URL or DATABASE_URL is required for cleanup")

            conn = await asyncpg.connect(db_url)
            if order_id:
                await conn.execute('DELETE FROM "order_items" WHERE "orderId" = $1', order_id)
                await conn.execute('DELETE FROM "orders" WHERE id = $1', order_id)
            if quote_item_id:
                await conn.execute('DELETE FROM "quote_line_items" WHERE id = $1', quote_item_id)
            for pid in (project_id, force_rule_project_id):
                if pid:
                    await conn.execute('DELETE FROM "project_items" WHERE "projectId" = $1', pid)
                    await conn.execute('DELETE FROM "projects" WHERE id = $1', pid)
            await conn.execute("DELETE FROM \"customers\" WHERE email LIKE '%fracktalsmoke.com'")
            await conn.execute("DELETE FROM \"users\" WHERE email LIKE '%fracktalsmoke.com'")
            await conn.execute("DELETE FROM \"uploaded_files\" WHERE \"originalName\" = 'smoketest-box.stl'")
            await conn.close()

        asyncio.run(cleanup())
        if stored_name:
            # The upload is content-addressed (quote/<sha256>.stl) and the box is
            # synthetic, so its object belongs to this smoke run alone.
            if os.environ.get("STORAGE_BACKEND", "").lower() == "gcs" and os.environ.get("GCS_BUCKET"):
                from google.cloud import storage
                storage.Client().bucket(os.environ["GCS_BUCKET"]).blob(stored_name).delete()
            else:
                local = os.path.join(os.getcwd(), "uploads", stored_name)
                if os.path.isfile(local):
                    os.remove(local)
        check("cleanup: smoke data removed", True)
    except Exception as e:
        check("cleanup: smoke data removed", False, str(e))

    # ── report ────────────────────────────────────────────────────────────
    fails = [r for r in results if r[0] == FAIL]
    print(f"\n{'='*60}\n{len(results) - len(fails)}/{len(results)} checks passed")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
