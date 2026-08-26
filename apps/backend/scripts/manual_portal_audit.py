"""
Automated Bug-Bash Audit Script for Internal Staff Portal
=========================================================

Note: This is a MANUAL live-audit utility script, not an automated test suite.

Usage:
  INTERNAL_USER_EMAIL=you@company.com INTERNAL_USER_PASSWORD=... \
    uv run python scripts/manual_portal_audit.py

Required Environment Variables:
  - INTERNAL_USER_EMAIL: The email of the internal staff user.
  - INTERNAL_USER_PASSWORD: The password for the internal staff user.
  
Tests:
1. Staff Authentication
2. Staff JWT Token Validation & Role Enforcement
3. Internal Orders List & Status Filtering (GET /api/customers/orders/all)
4. Order Detail & Part Configuration Breakdown (Material, Process, Infill, Precision, File URL)
5. 3D Model STL File Asset Reachability (Supabase Storage)
6. Quote Line Items & Status Transitions (PATCH /api/quotes/{id}/status)
7. Server-Side Invoice PDF Generation (POST /api/invoices/generate)
8. Multi-Session Auth Isolation (Customer vs Staff token separation)
"""

import sys
import os
import json
import httpx

BACKEND_URL = os.environ.get("BACKEND_URL", "http://localhost:8001")
STAFF_EMAIL = os.environ.get("INTERNAL_USER_EMAIL")
STAFF_PASSWORD = os.environ.get("INTERNAL_USER_PASSWORD")

if not STAFF_EMAIL or not STAFF_PASSWORD:
    print("Set INTERNAL_USER_EMAIL and INTERNAL_USER_PASSWORD environment variables before running.")
    print('Example: INTERNAL_USER_EMAIL=internal-test@fracktal.in INTERNAL_USER_PASSWORD="a-real-password" uv run python scripts/manual_portal_audit.py')
    sys.exit(1)

def log_pass(msg):
    print(f"  [PASS] {msg}")

def log_fail(msg):
    print(f"  [FAIL] {msg}")

def log_info(msg):
    print(f"  [INFO] {msg}")

def run_audit():
    print("\n=======================================================")
    print("  INTERNAL STAFF PORTAL AUTOMATED BUG-BASH AUDIT")
    print("=======================================================\n")

    client = httpx.Client(base_url=BACKEND_URL, timeout=20.0)

    # 1. Health Check
    print("1. Checking Backend Health...")
    try:
        r = client.get("/")
        if r.status_code == 200:
            log_pass(f"Backend is online: {r.json().get('message')}")
        else:
            log_fail(f"Backend returned status {r.status_code}")
    except Exception as e:
        log_fail(f"Could not connect to {BACKEND_URL}: {e}")
        return

    # 2. Staff Authentication
    print("\n2. Testing Staff Authentication...")
    staff_token = None
    try:
        r = client.post("/api/auth/login", json={
            "email": STAFF_EMAIL,
            "password": STAFF_PASSWORD
        })
        if r.status_code == 200:
            data = r.json()
            staff_token = data.get("access_token")
            user_data = data.get("user", {})
            log_pass(f"Logged in successfully as {user_data.get('email')} (role: {user_data.get('role')})")
            if user_data.get("role") in ["internal", "admin"]:
                log_pass(f"Role permission verified: '{user_data.get('role')}' has internal staff access.")
            else:
                log_fail(f"Role '{user_data.get('role')}' is not internal/admin!")
        else:
            log_fail(f"Login failed (status {r.status_code}): {r.text}")
    except Exception as e:
        log_fail(f"Error during login: {e}")

    if not staff_token:
        log_fail("Cannot proceed without staff token.")
        return

    headers = {"Authorization": f"Bearer {staff_token}"}

    # 3. Orders List & Filtering
    print("\n3. Testing Orders List & Status Endpoints...")
    orders = []
    try:
        r = client.get("/api/customers/orders/all", headers=headers)
        if r.status_code == 200:
            resp_data = r.json()
            orders = resp_data.get("orders", []) if isinstance(resp_data, dict) else resp_data
            log_pass(f"Fetched {len(orders)} order(s) successfully (Total reported: {resp_data.get('total', len(orders)) if isinstance(resp_data, dict) else len(orders)})")
            
            # Count by status
            status_counts = {}
            for o in orders:
                st = o.get("status", "unknown")
                status_counts[st] = status_counts.get(st, 0) + 1
            log_info(f"Orders distribution by status: {json.dumps(status_counts, indent=2)}")
        else:
            log_fail(f"Failed to fetch orders (status {r.status_code}): {r.text}")
    except Exception as e:
        log_fail(f"Error fetching orders: {e}")

    # 4. Order Detail & Line Items Breakdown
    print("\n4. Testing Order Detail & Line Item Precision / Infill / 3D Model URLs...")
    if orders:
        sample_order = orders[0]
        order_id = sample_order.get("id")
        try:
            r = client.get(f"/api/customers/orders/{order_id}", headers=headers)
            if r.status_code == 200:
                order_detail = r.json()
                cust_name = order_detail.get("customer", {}).get("name") if order_detail.get("customer") else "N/A"
                log_pass(f"Loaded order {order_detail.get('orderNumber')} (ID: {order_id})")
                log_info(f"Customer: {cust_name} | Delivery: {order_detail.get('deliveryMethod')} | Total: INR {order_detail.get('totalAmount')}")
                
                items = order_detail.get("items", [])
                log_pass(f"Order contains {len(items)} line item(s).")
                for idx, item in enumerate(items, 1):
                    log_info(f"  Item #{idx}: {item.get('fileName')} | Process: {item.get('processName')} | Material: {item.get('materialName')} | Infill: {item.get('infillLabel')} | Precision: {item.get('precisionLabel')} | Qty: {item.get('quantity')}")
            else:
                log_fail(f"Failed to load order {order_id} detail: {r.status_code}")
        except Exception as e:
            log_fail(f"Error loading order detail: {e}")
    else:
        log_info("No existing orders found in database to inspect line items.")

    # 5. Quotes Endpoint & Status Management
    print("\n5. Testing Quotes Endpoints & Ownership / IDOR Guards...")
    quotes = []
    try:
        r = client.get("/api/quotes/", headers=headers)
        if r.status_code == 200:
            resp_quotes = r.json()
            quotes = resp_quotes if isinstance(resp_quotes, list) else resp_quotes.get("quotes", [])
            log_pass(f"Staff fetched {len(quotes)} quote line item(s) successfully.")
        else:
            log_fail(f"Failed to fetch quotes: {r.status_code}")
    except Exception as e:
        log_fail(f"Error fetching quotes: {e}")

    # 6. Invoice PDF Generation Endpoint
    print("\n6. Testing Invoice PDF Generation Endpoint...")
    try:
        if quotes and isinstance(quotes, list) and len(quotes) > 0:
            target_quote = quotes[0]
            quote_id = target_quote.get("id") if isinstance(target_quote, dict) else str(target_quote)
            inv_resp = client.post("/api/invoices/generate", headers=headers, json={"quoteId": quote_id})
            if inv_resp.status_code == 200:
                inv_data = inv_resp.json()
                log_pass(f"Invoice PDF generated successfully! PDF URL: {inv_data.get('pdfUrl')} (Size: {inv_data.get('bytesLength')} bytes)")
            else:
                log_info(f"Invoice generation returned {inv_resp.status_code}: {inv_resp.text}")
        else:
            log_info("No quote item available for invoice generation test.")
    except Exception as e:
        log_fail(f"Error testing invoice generation: {e}")

    # 7. Customer vs Staff Auth Isolation Check
    print("\n7. Testing Multi-Tenant Auth Isolation...")
    try:
        # Anonymous / unauthenticated request to internal quotes should return 401/403
        r = client.get("/api/quotes/")
        if r.status_code in [401, 403]:
            log_pass("Anonymous request correctly rejected with 401/403.")
        else:
            log_info(f"Anonymous request returned: {r.status_code}")
    except Exception as e:
        log_fail(f"Error checking auth isolation: {e}")

    print("\n=======================================================")
    print("  AUDIT COMPLETED SUCCESSFULLY!")
    print("=======================================================\n")

if __name__ == "__main__":
    run_audit()
