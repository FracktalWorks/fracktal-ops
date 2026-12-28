# Fracktal Quotes Platform - Workflow Documentation

> Refreshed 2026-07-31 to match the merged-dashboard architecture (the old
> separate `/internal` and `/admin` portals were combined into one
> role-gated `/dashboard` shell — see `CLAUDE.md` for why and when). Backend
> (FastAPI + Prisma/Postgres), slicer-service (CuraEngine), and DFM (now a
> git submodule, `FracktalWorks/DFM-Engine`) are all **live** — pricing and
> analysis are real API calls, not client-side mocks. For per-app run/test
> commands and the current architecture backlog, see the root `CLAUDE.md`.

## Overview

The Fracktal Quotes Platform is a 3D printing quote/order management system
with **two** portals (not three — Internal and Admin were merged):

1. **Customer Portal** (`/`) — open to all, upload/configure/price/order,
   auth only required at checkout/order-history.
2. **Dashboard** (`/dashboard`, role-gated `internal`/`admin`) — sales/ops
   quote-and-order management plus system configuration in one shell.
   Admin-only screens (materials, processes, printers, engine settings) carry
   an extra nested role guard inside the same layout — there's no separate
   admin app or admin-only route prefix anymore.
3. A **standalone public tool**, `/dfm-check` (`DfmCheckPage.tsx`) — no auth,
   no portal layout, lets anyone run a DFM check without uploading through
   the quote flow.

---

## Portal Architecture

```
┌───────────────────────────────────────────────────────────────────┐
│                     FRACKTAL QUOTES PLATFORM                      │
├─────────────────────────────┬───────────────────────────────────┤
│        CUSTOMER PORTAL       │          DASHBOARD (merged)        │
│              (/)             │  (/dashboard, role: internal|admin)│
├─────────────────────────────┼───────────────────────────────────┤
│ • Home (upload + configure   │ • Overview (stats, pending items)  │
│   + inline cart + checkout)  │ • Quote Builder / Quote Detail     │
│ • Order history + detail     │ • Quotes List                      │
│ • Quotes list + detail       │ • Orders List + Detail             │
│ • Saved Projects             │ • Projects List + Detail            │
│                               │ • Materials / Processes / Printers │
│                               │   / Infill / Engine / Settings     │
│                               │   (admin-only, nested guard)       │
└─────────────────────────────┴───────────────────────────────────┘
        + standalone /dfm-check (no auth, no layout)
```

There is no `/job` or `/cart` route — upload, configuration, and the cart
are all inline on the Customer Home page (`CustomerHomePage.tsx`); checkout
reads directly from the in-memory cart in `customerJobStore`.

---

## Data Stores (Zustand)

| Store | File | Purpose |
|-------|------|---------|
| `useCustomerJobStore` | `customerJobStore.ts` | Customer jobs, inline cart, orders, quotes |
| `useInternalQuoteStore` | `internalQuoteStore.ts` | Dashboard quote builder state, orders, pricing |
| `useAdminStore` | `adminStore.ts` | Materials, printers, processes, engine config (backend-synced) |
| `useAuthStore` | `authStore.ts` | JWT token + user/role (persisted) |
| `useProjectStore` | `projectStore.ts` | Saved project sessions (backend-synced) |
| `useUIStore` | `uiStore.ts` | Drawers, modals, notifications, loading |

---

## Customer Portal Flow

### 1. Upload + Analyze

**Customer Home Page (`/`, `CustomerHomePage.tsx`)** — upload, configuration,
cart, and the entry point to checkout all live on this one page.

- Accepts: `.stl`, `.step`, `.stp`, `.3mf`, `.obj`, `.iges`, `.igs`
- Duplicate detection via geometry hash
- Each uploaded file is analyzed server-side: geometry summary
  (`slicer-service`'s `/analyze`, trimesh-based — volume, bounding box,
  surface area, triangle count, watertight check) and, separately, a DFM
  score/verdict (backend-mediated call into the DFM submodule service).

### 2. Configure + Price

Each uploaded part gets configured inline (`InlinePartCard.tsx` — material,
color, infill %, precision/layer height, quantity). Pricing is computed
server-side by `apps/backend/app/services/pricing_engine.py` via
`POST /api/pricing/calculate` — the frontend sends geometry + slicer output
+ config and gets back a full breakdown (material / machine time / support /
labor / margin, minimum-price floor, shipping). Both the customer flow
(`customerJobStore`) and the dashboard quote builder (`internalQuoteStore`)
call the same endpoint — there is no client-side pricing formula.
Per-material overrides (margin %, price/area, startup cost, printer ₹/hr)
are configurable under Dashboard → Materials/Engine.

The DFM score gates the UI: below the configured threshold, "Confirm" is
disabled and "Get Help" (lead routing) is promoted instead. **Known gap**
(tracked in `CLAUDE.md`'s DFM Engine section): this gate is UI-only today —
`POST /api/customers/confirm-order` doesn't itself check a DFM score, so
it's bypassable by calling the endpoint directly.

### 3. Cart → Checkout → Order

Configured parts get added to an in-memory cart (`customerJobStore.cart`);
there's no separate cart page. **Checkout Page (`/checkout`,
`CheckoutPage.tsx`)** collects customer info, delivery method, payment
method, and calls `placeOrderWithCheckout`/`placeOrder`, which POSTs the
order and clears the cart.

**Order pages**: `/orders` (`OrdersListPage.tsx`, history) and `/order/:id`
(`OrderPage.tsx`, detail — status timeline, items, pricing, delivery info).

### 4. Quotes (customer-facing)

`/quotes` (`CustomerQuotesPage.tsx`) and `/quote/:id`
(`QuoteDetailPage.tsx`) — view quotes sent by the dashboard team, approve/
reject, download PDF.

### 5. Saved Projects

`/projects` (`ProjectsPage.tsx`) — saved project sessions, backed by
`useProjectStore` (synced to backend `Project` rows, distinct from the
long-dead `Job`/`JobItem`/`CartItem` Prisma tables — see `CLAUDE.md`
P1 item 6).

---

## Dashboard Flow (`/dashboard`, merged Internal + Admin)

### 1. Overview

`InternalDashboard.tsx` (dashboard index route) — stats, pending quotes,
active orders, quick actions. Same page serves both `internal` and `admin`
roles; admin-only sub-pages are gated individually, not the whole shell.

### 2. Quote Builder

`/dashboard/quote/new` (`InternalQuoteBuilder.tsx`) → `/dashboard/quote/:id`
(`InternalQuoteDetail.tsx`). Every request, order or walk-in quote, is one row
on Orders & quotes, `/dashboard/orders` (`InternalOrdersList.tsx`, task 1537);
`/dashboard/quotes` redirects to its Needs a quote tab.
Full configuration including printer/process selection, custom line items,
discounts, internal + customer notes, and a slicer-output debug panel
(`InternalJobCard.tsx` — role-gated, so no `import.meta.env.DEV` guard
needed here, unlike the customer-facing `PricingBreakdown.tsx` debug panel).

### 3. Orders

`/dashboard/orders` (`InternalOrdersList.tsx`) → `/dashboard/orders/:id`
(`InternalOrderDetail.tsx`) — filter/search/assign, mark production/QC/
shipped stages, add tracking.

### 4. Projects (read side of the customer Saved Projects feature)

`/dashboard/projects` (`InternalProjectsList.tsx`) → `/dashboard/projects/:id`
(`InternalProjectDetail.tsx`).

### 5. Admin config pages (nested `admin`-only guard)

`/dashboard/materials` · `/dashboard/processes` · `/dashboard/printers` ·
`/dashboard/infill` · `/dashboard/engine` · `/dashboard/settings` —
`AdminMaterials.tsx`/`AdminProcesses.tsx`/`AdminPrinters.tsx`/
`AdminInfill.tsx`/`AdminEngine.tsx`/`AdminSettings.tsx`. `AdminEngine.tsx`
is the 4-tab Pricing Engine page (`EngineSetting`/`ProcessParameter`/
`DfmRule`/`PostProcessingCharge`, per `CLAUDE.md` backlog item 19).

### Old URLs still work

`/internal/*` and `/admin/*` redirect into the equivalent `/dashboard/*`
path via `App.tsx`'s `ParamRedirect`/`Navigate` routes — bookmarks and
any external links survive the merge. `/staff/login` is the one staff login
page for both roles. Adding a teammate is the admin-only **Add staff** screen
inside the dashboard (`/dashboard/staff/new`, #497), with an explicit
Internal/Admin choice; it returns no login for the new account. The old
`/internal/login` and `/admin/login` redirect to `/staff/login`;
`/staff/register`, `/internal/register` and `/admin/register` redirect to
Add staff.

---

## File Structure

```
apps/frontend/src/
├── components/
│   ├── layout/
│   │   ├── CustomerLayout.tsx    # Customer portal wrapper
│   │   ├── DashboardLayout.tsx   # Merged Internal+Admin shell (nav via config/navigation.ts)
│   │   └── TopNavbar.tsx
│   ├── auth/
│   │   └── ProtectedRoute.tsx    # Role-gated route guard
│   ├── shared/                   # Cross-portal primitives
│   │   ├── DataTable.tsx
│   │   ├── PageHeader.tsx
│   │   └── StatusBadge.tsx
│   ├── parts/
│   │   ├── InlinePartCard.tsx    # Per-part config card (main customer UI)
│   │   ├── STLModel.tsx / ThreeModelViewer.tsx / ModelThumbnail.tsx
│   │   └── SaveProjectDialog.tsx / UnitsSelect.tsx
│   ├── quote/
│   │   ├── ModelViewer.tsx
│   │   └── PricingBreakdown.tsx  # Customer price breakdown (debug panel is import.meta.env.DEV-gated)
│   ├── internal/
│   │   └── InternalJobCard.tsx   # Dashboard job card with debug panel
│   └── dashboard/
│       └── StatCard.tsx
├── pages/
│   ├── customer/
│   │   ├── CustomerHomePage.tsx  # Upload + configure + cart (route: /)
│   │   ├── CheckoutPage.tsx
│   │   ├── OrderPage.tsx / OrdersListPage.tsx
│   │   ├── CustomerQuotesPage.tsx / QuoteDetailPage.tsx
│   │   └── ProjectsPage.tsx
│   ├── internal/                 # dashboard pages, + InternalLoginPage/InternalRegister
│   │   ├── InternalDashboard.tsx
│   │   ├── InternalQuoteBuilder.tsx / InternalQuoteDetail.tsx
│   │   ├── InternalOrdersList.tsx / InternalOrderDetail.tsx
│   │   └── InternalProjectsList.tsx / InternalProjectDetail.tsx
│   ├── admin/                     # dashboard admin-only pages, + AdminLoginPage/AdminRegisterPage
│   │   ├── AdminMaterials.tsx / AdminProcesses.tsx / AdminPrinters.tsx
│   │   ├── AdminInfill.tsx / AdminEngine.tsx / AdminSettings.tsx
│   ├── auth/                     # Customer LoginPage / RegisterPage
│   ├── DfmCheckPage.tsx          # standalone public tool (route: /dfm-check)
│   └── NotFound.tsx
├── store/
│   ├── customerJobStore.ts / internalQuoteStore.ts / adminStore.ts
│   ├── authStore.ts / projectStore.ts / uiStore.ts
├── config/
│   ├── navigation.ts              # DashboardLayout nav items, role-filtered
│   └── processFamilies.ts         # ProcessFamily enum mirror for admin forms
├── lib/
│   ├── api.ts                     # All backend/slicer/DFM API calls
│   ├── dfmCheckerApi.ts           # /dfm-check standalone tool's API client
│   └── blobRegistry.ts            # Blob-URL lifecycle for 3D previews
├── types/
│   ├── customer.ts / internal.ts  # Portal-specific types (internal.ts re-exports customer's SlicerData)
│   └── index.ts                   # PricingBreakdown, SlicerAnalysisResult
└── App.tsx                        # Router configuration (source of truth for routes)
```

*Some files listed in earlier docs as dead — `JobItemDrawer.tsx`,
`PartConfigDrawer.tsx`, `ConfigSelector.tsx`, `StickyCartSummary.tsx` — still
exist on disk but aren't wired into any live route; see
`docs/AUDIT-2026-07-30.md` P2-2 for the up-to-date dead-component list.*

---

## URL Routes

Source of truth: `apps/frontend/src/App.tsx`.

### Customer Portal (open — no auth required until checkout)
| Route | Page | Description |
|-------|------|-------------|
| `/` | CustomerHomePage | Upload + configure + inline cart + live pricing |
| `/checkout` | CheckoutPage | Complete order |
| `/orders` | OrdersListPage | Order history |
| `/order/:id` | OrderPage | Order detail |
| `/quotes` | CustomerQuotesPage | View all quotes |
| `/quote/:id` | QuoteDetailPage | Quote details |
| `/projects` | ProjectsPage | Saved project sessions |
| `/login`, `/register` | Auth pages | Customer auth |

### Standalone public tool (no auth, no layout)
| Route | Page | Description |
|-------|------|-------------|
| `/dfm-check` | DfmCheckPage | Public DFM check, material-aware thresholds |

### Dashboard (requires `internal` or `admin` role; admin pages nest a further guard)
| Route | Page | Description |
|-------|------|-------------|
| `/dashboard` | InternalDashboard | Stats, pending items |
| `/dashboard/quote/new` | InternalQuoteBuilder | Create quote |
| `/dashboard/quote/:id` | InternalQuoteDetail | View quote |
| `/dashboard/quotes` | (redirect) | To `/dashboard/orders?stage=needs_quote` |
| `/dashboard/orders` | InternalOrdersList | Orders & quotes: one row per request, tabs by stage |
| `/dashboard/orders/:id` | InternalOrderDetail | Order detail |
| `/dashboard/projects` | InternalProjectsList | All saved projects |
| `/dashboard/projects/:id` | InternalProjectDetail | Project detail |
| `/dashboard/materials` (admin) | AdminMaterials | Manage materials |
| `/dashboard/processes` (admin) | AdminProcesses | Manage processes |
| `/dashboard/printers` (admin) | AdminPrinters | Manage printers |
| `/dashboard/infill` (admin) | AdminInfill | Infill & precision |
| `/dashboard/engine` (admin) | AdminEngine | Pricing Engine config (4 tabs) |
| `/dashboard/settings` (admin) | AdminSettings | System settings |
| `/dashboard/staff/new` (admin) | AddStaffPage | Add a teammate (Internal or Admin) |
| `/staff/login` | StaffLoginPage | Standalone (no layout), shared by internal + admin |

All other `/internal/*` and `/admin/*` paths redirect to their `/dashboard/*`
equivalent (see `App.tsx`'s `ParamRedirect` helper for param-carrying
redirects like `/internal/quote/:id` → `/dashboard/quote/:id`).

---

## Tech Stack

- **Framework**: React 18 + TypeScript
- **Build Tool**: Vite
- **Styling**: Tailwind CSS
- **State Management**: Zustand (with persist)
- **Routing**: React Router v6 (data router, `createBrowserRouter`)
- **Icons**: Lucide React
- **UI Components**: shadcn/ui

---

## Future Enhancements

(Backend integration, auth, real slicer/pricing/DFM, 3D preview, and the
Internal+Admin dashboard merge are all done — see the header note. Remaining
ideas — cross-reference `docs/ROADMAP.md`/`docs/TEAM-TASKS.md` for anything
already scheduled:)

1. **Features**
   - Real-time / email notifications
   - PDF quote/invoice generation
   - Payment gateway integration
   - DFM rules for non-FDM processes (SLS / SLA / MJF / Vacuum Casting —
     `CLAUDE.md` backlog item 8/23)
   - Server-side DFM-score enforcement on `confirm-order` (currently UI-only)

2. **Analytics**
   - Quote conversion rates
   - Revenue tracking
   - Customer insights
