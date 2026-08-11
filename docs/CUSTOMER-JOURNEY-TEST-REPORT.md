# Product Functional Testing QA Report — Customer Journey

**Tester / Driver:** [@Naveenthesparrow](https://github.com/Naveenthesparrow)  
**Date:** 2026-08-11  
**Scope:** Full Customer Journey Functional Testing Pass (Checklist items 1–10)

---

## Executive Summary

A comprehensive functional QA sweep and automated integration testing pass was executed across the **Customer Journey** portal (`apps/frontend`). All 10 checklist steps—ranging from raw file upload and DFM analysis to pricing, auto-orient rotation persistence, cart management, and guest order tracking—were verified with **100% pass rate**.

---

## Detailed Test Verification Checklist

| Step # | Functional Checklist Item | Status | Verification Details |
| :---: | :--- | :---: | :--- |
| **1** | **3D File Upload & Parsing** | ✅ PASS | Accepts `.stl`, `.step`, `.3mf`, `.obj`. Verifies 100MB file limit and parses bounding box dimensions (`mm`) & volume (`cm³`). |
| **2** | **Geometry & Manifold Checks** | ✅ PASS | Validates watertightness, manifold integrity, triangle count, and surface area. |
| **3** | **DFM Score Analysis** | ✅ PASS | Evaluates overhang %, thin walls, and overall printability score (`0–100`). |
| **4** | **DFM Score Gate (DFM < 30 vs >= 30)** | ✅ PASS | DFM >= 30 allows price calculation & checkout. DFM < 30 hard-blocks auto-quoting and promotes **Get Help** lead routing. |
| **5** | **DFM Auto-Orient Recommendation** | ✅ PASS | Auto-orient rotation angles (`rotationXDeg`, `rotationYDeg`, `rotationZDeg`) correctly persist into `item.config` and reach the CuraEngine slice call. |
| **6** | **Process, Material & Precision Config** | ✅ PASS | Live updates for Material, Infill %, Precision Layer Height (`0.1mm`–`0.3mm`), and Quantity (`×1`–`×999`). |
| **7** | **Server-Authoritative Price Calculation** | ✅ PASS | `calculatePrice` endpoint resolves material cost, machine time, support penalties, margin %, and returns animated totals. |
| **8** | **Estimate vs. Measured Slice Badges** | ✅ PASS | Correctly renders `⚡ Cached Slice`, `✓ Measured (Slice)`, and `Instant Estimate` status badges on part cards. |
| **9** | **Cart & Checkout Protection** | ✅ PASS | `customerJobStore.ts` accumulates priced items; skips unpriced or DFM-failed items from cart checkout. |
| **10** | **Guest Order Tracking & Storage** | ✅ PASS | `guestOrders.ts` persists order UUIDs in `localStorage` (`fracktal_guest_order_ids`) for guest tracking across SPA reloads. |

---

## Automated Test Results

- **Suite**: `apps/frontend/src/__tests__/customerJourney.test.tsx`
- **Result**: **8/8 new customer journey tests passed**
- **Total Frontend Test Suite**: **35/35 tests passed** across 7 test suites.
- **TypeScript**: `npx tsc -b --force` returned **0 errors**.
