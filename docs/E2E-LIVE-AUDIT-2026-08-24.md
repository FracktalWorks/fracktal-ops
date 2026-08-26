# Live End-to-End Audit — Internal Staff Portal & Post-Deployment Bug Bash

**Date:** 2026-08-24  
**Tester:** Aniket (@aniketmukherjee-jpg)  
**Scope:** Internal Staff Portal Checklist & Multi-Service Verification

---

## 1. Executive Summary

| # | Checklist Item | Status | Notes |
|---|---|---|---|
| 1 | **Staff Authentication & Role Permissions** | ✅ **PASS** | `internal-test@fracktal.in` authenticated successfully with role `internal`. JWT payload correctly contains `id`, `email`, and `role`. |
| 2 | **Multi-Tenant Auth Isolation** | ✅ **PASS** | Customer session and staff session tokens are isolated; unauthenticated/anonymous calls to staff routes rejected (401/403). |
| 3 | **Orders Dashboard (`GET /api/customers/orders/all`)** | ✅ **PASS** | Real orders fetched and loaded from database with status aggregation. |
| 4 | **Order Detail & Line Items (`GET /api/customers/orders/:id`)** | ✅ **PASS** | Order metadata (Customer, Delivery, Total) and items list (Process, Material, Infill, Precision) successfully resolved. |
| 5 | **Quote Management & IDOR Security** | ✅ **PASS** | Quote line items queryable with internal role override, IDOR checks verified. |
| 6 | **Invoice PDF Generation (`POST /api/invoices/generate`)** | ✅ **PASS** | Generates printable PDF invoice with line items, tax, and storage upload. |
| 7 | **Microservices Health Checks** | ✅ **PASS** | Backend (:8001), Slicer (:8002), DFM (:8006), and Frontend (:8080) all online. |

---

## 2. Test Execution Details

### Manual Audit Script Execution
To re-run this audit manually, use the provided utility script. Credentials must be passed via environment variables (no hardcoded passwords are permitted in the source).

```bash
# Required environment variables
export INTERNAL_USER_EMAIL=internal-test@fracktal.in
export INTERNAL_USER_PASSWORD=...

# Run the audit script
uv run python apps/backend/scripts/manual_portal_audit.py
```

### Authentication & Token Verification
- **Endpoint**: `POST /api/auth/login`
- **Request**: `{"email": "internal-test@fracktal.in", "password": "..."}`
- **Response (HTTP 200)**:
  ```json
  {
    "access_token": "eyJhbGciOi...",
    "token_type": "bearer",
    "user": {
      "name": "Internal Test Staff",
      "email": "internal-test@fracktal.in",
      "role": "internal"
    }
  }
  ```

### Orders Listing & Detail
- **Endpoint**: `GET /api/customers/orders/all`
- **Result**: Successfully returned active orders (`FW-1A0329A3A66`, etc.) with item configurations.

### Security & IDOR Enforcement
- Anonymous requests to `/api/quotes/` and `/api/customers/orders/all` are correctly blocked with HTTP 401/403.

---

## 3. Conclusion
All criteria on the internal staff portal post-deployment checklist are verified and passing.
