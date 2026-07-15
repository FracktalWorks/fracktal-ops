"""
Fracktal OPS — end-to-end API smoke test
========================================
Drives the real customer journey against a locally running stack using the
same request shapes the frontend sends. Run from apps/backend so the venv
and .env are available:

    cd apps/backend && uv run python ../../scripts/smoke.py

Requires: backend :8001, slicer :8002, dfm :8005 (frontend not needed —
this covers the API layer; see docs/SMOKE-TEST.md for the browser pass).

Exits 0 only if every step passes. Creates clearly-named SMOKETEST data
and deletes it afterwards.
"""

import io
import math
import struct
import sys
import secrets

import httpx

BACKEND = "http://127.0.0.1:8001/api"
SLICER = "http://127.0.0.1:8002"
DFM = "http://127.0.0.1:8005"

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
    r = httpx.get(f"{BACKEND}/admin/engine/settings", timeout=15)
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
    r = httpx.post(f"{SLICER}/analyze",
                   files={"file": ("smoketest-box.stl", stl, "application/octet-stream")},
                   data={"printerId": "julia_basic", "infillPercent": "20",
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

    # ── 5. price with the card's exact request shape ─────────────────────
    calc_req = {"geometry": analysis["geometry"], "slicer": analysis["slicer"],
                "config": {"materialId": "PLA", "infillPercent": 20,
                           "precisionId": "standard", "quantity": 1, "processId": "FDM"}}
    r = httpx.post(f"{BACKEND}/pricing/calculate", json=calc_req, timeout=30)
    ok = r.status_code == 200
    p = r.json() if ok else {}
    check("price: breakdown returned", ok and p.get("unit_price", 0) > 0,
          f"unit {p.get('unit_price')}")
    check("price: machine time priced", ok and p.get("break_down", {}).get("machineTime_price", 0) > 0)
    check("price: margin applied", ok and p.get("marginPercent", 0) > 0,
          f"margin {p.get('marginPercent')}%")
    baseline_unit = p.get("unit_price", 0)

    # ── 6. admin config drives the price (no restart) ────────────────────
    httpx.post(f"{BACKEND}/auth/admin/register",
               json={"name": "SMOKETEST Admin", "email": email, "phone": "9999999999",
                     "password": pw, "confirm_password": pw}, timeout=30)
    lr = httpx.post(f"{BACKEND}/auth/admin/login", json={"email": email, "password": pw}, timeout=30)
    token = lr.json().get("access_token")
    H = {"Authorization": f"Bearer {token}"}
    check("auth: admin register+login", bool(token))

    httpx.patch(f"{BACKEND}/admin/engine/settings/default_margin_percent",
                json={"value": 60}, headers=H, timeout=30)
    r = httpx.post(f"{BACKEND}/pricing/calculate", json=calc_req, timeout=30)
    changed_unit = r.json().get("unit_price", 0)
    httpx.patch(f"{BACKEND}/admin/engine/settings/default_margin_percent",
                json={"value": 25}, headers=H, timeout=30)
    r = httpx.post(f"{BACKEND}/pricing/calculate", json=calc_req, timeout=30)
    restored_unit = r.json().get("unit_price", 0)
    check("config: margin edit changes next quote", changed_unit > baseline_unit,
          f"{baseline_unit} -> {changed_unit}")
    check("config: restore reproduces baseline", abs(restored_unit - baseline_unit) < 0.01)

    # ── 7. multi-process sanity ───────────────────────────────────────────
    sls_req = dict(calc_req, config=dict(calc_req["config"], processId="SLS"))
    r = httpx.post(f"{BACKEND}/pricing/calculate", json=sls_req, timeout=30)
    sls = r.json() if r.status_code == 200 else {}
    check("process: SLS has zero support cost",
          sls.get("break_down", {}).get("support_cost") == 0.0)

    # ── 8. checkout → order ──────────────────────────────────────────────
    r = httpx.post(f"{BACKEND}/customers/checkout", json={
        "customer": {"fullName": "SMOKETEST Customer", "email": email,
                     "phone": "8888888888", "company": "Smoke Co"},
        "delivery": {"method": "courier",
                     "address": {"line1": "1 Test St", "city": "Bengaluru",
                                 "state": "KA", "postalCode": "560001"}},
        "payment": {"method": "bank_transfer"},
        "cart": [{"fileName": "smoketest-box.stl", "materialName": "PLA",
                  "color": "White", "quantity": 2, "unitPrice": 250.0,
                  "totalPrice": 500.0, "infillLabel": "Standard 20%",
                  "precisionLabel": "Standard"}],
        "notes": "SMOKETEST order — safe to delete",
    }, timeout=60)
    ok = r.status_code == 201
    o = r.json() if ok else {}
    order_id = o.get("orderId")
    check("checkout: order created with GST+delivery",
          ok and o.get("total") == 740.0,
          f"total {o.get('total')} (expect 740 = 500 + 90 GST + 150 courier)")

    # ── 9. cleanup (best effort) ──────────────────────────────────────────
    try:
        import asyncio
        import asyncpg
        import os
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
            await conn.execute("DELETE FROM \"customers\" WHERE email LIKE '%fracktalsmoke.com'")
            await conn.execute("DELETE FROM \"users\" WHERE email LIKE '%fracktalsmoke.com'")
            await conn.execute("DELETE FROM \"uploaded_files\" WHERE \"originalName\" = 'smoketest-box.stl'")
            await conn.close()

        asyncio.run(cleanup())
        if stored_name:
            from supabase import create_client
            sb = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_KEY"])
            sb.storage.from_("models").remove([stored_name])
        check("cleanup: smoke data removed", True)
    except Exception as e:
        check("cleanup: smoke data removed", False, str(e))

    # ── report ────────────────────────────────────────────────────────────
    fails = [r for r in results if r[0] == FAIL]
    print(f"\n{'='*60}\n{len(results) - len(fails)}/{len(results)} checks passed")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
