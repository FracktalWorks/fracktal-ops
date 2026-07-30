# Fracktal Quotes Platform - Workflow Documentation

<<<<<<< HEAD
> Last refreshed 2026-07-08. The backend (FastAPI + Prisma/Postgres), slicer-service
> (CuraEngine), and DFM service are **live** — pricing and analysis are real API calls,
> not client-side mocks. For per-app run/test commands and the current architecture
> backlog, see the root `CLAUDE.md`.

=======
>>>>>>> 0e844a61 (first commit)
## Overview

The Fracktal Quotes Platform is a 3D printing quote management system with three distinct portals:

1. **Customer Portal** (`/`) - End-user facing for uploading parts and placing orders
2. **Internal Portal** (`/internal`) - For sales/operations team to manage quotes and orders
3. **Admin Portal** (`/admin`) - System configuration and settings

---

## Portal Architecture

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                           FRACKTAL QUOTES PLATFORM                          │
├─────────────────────┬─────────────────────┬─────────────────────────────────┤
│   CUSTOMER PORTAL   │   INTERNAL PORTAL   │         ADMIN PORTAL            │
│        (/)          │     (/internal)     │          (/admin)               │
├─────────────────────┼─────────────────────┼─────────────────────────────────┤
<<<<<<< HEAD
│ • Home (upload +    │ • Dashboard         │ • Dashboard                     │
│   configure parts)  │ • Quote Builder     │ • Materials                     │
│ • Checkout          │ • Quotes List       │ • Processes                     │
│ • Orders List       │ • Quote Detail      │ • Printers                      │
│ • Order Detail      │ • Orders List       │ • Infill & Precision            │
│ • Quotes List       │ • Order Detail      │ • Pricing Engine                │
│ • Quote Detail      │                     │ • Settings                      │
│ • Projects          │                     │                                 │
└─────────────────────┴─────────────────────┴─────────────────────────────────┘
``` 
=======
│ • Dashboard         │ • Dashboard         │ • Dashboard                     │
│ • Upload            │ • Quote Builder     │ • Materials                     │
│ • Job Config        │ • Quotes List       │ • Processes                     │
│ • Cart              │ • Quote Detail      │ • Printers                      │
│ • Checkout          │ • Orders List       │ • Infill & Precision            │
│ • Order Status      │                     │ • Pricing Engine                │
│ • Quotes List       │                     │ • Settings                      │
│ • Quote Detail      │                     │                                 │
└─────────────────────┴─────────────────────┴─────────────────────────────────┘
```
>>>>>>> 0e844a61 (first commit)

---

## Data Stores (Zustand)

Each portal has isolated state management:

| Store | File | Purpose |
|-------|------|---------|
| `useCustomerJobStore` | `customerJobStore.ts` | Customer jobs, cart, orders, quotes |
| `useInternalQuoteStore` | `internalQuoteStore.ts` | Internal quotes, orders, pricing |
<<<<<<< HEAD
| `useAdminStore` | `adminStore.ts` | Materials, printers, processes, settings (synced to backend) |
| `useAuthStore` | `authStore.ts` | JWT token + user/role (persisted) |
| `useProjectStore` | `projectStore.ts` | Saved project sessions (synced to backend) |
=======
| `useAdminStore` | `adminStore.ts` | Materials, printers, processes, settings |
>>>>>>> 0e844a61 (first commit)
| `useUIStore` | `uiStore.ts` | Drawers, modals, notifications, loading |

---

## Customer Portal Flow

### 1. File Upload Flow

```
┌──────────────┐     ┌──────────────┐     ┌──────────────┐     ┌──────────────┐
│   UPLOAD     │────▶│   ANALYZE    │────▶│   CREATE     │────▶│   REDIRECT   │
│   FILES      │     │   GEOMETRY   │     │   JOB        │     │   TO JOB     │
└──────────────┘     └──────────────┘     └──────────────┘     └──────────────┘
     │                     │                    │
     ▼                     ▼                    ▼
• Drag & drop        • Extract volume      • Generate Job ID
• File validation    • Bounding box        • Create JobItems
• Type check         • Surface area        • Default config
• Size check         • Triangle count      • Store in Zustand
• Duplicate detect   • Manifold check
```

<<<<<<< HEAD
**Customer Home Page (`/`)** — upload and part configuration live on one page (`CustomerHomePage.tsx`)
=======
**Upload Page (`/upload`)**
>>>>>>> 0e844a61 (first commit)
- Accepts: `.stl`, `.step`, `.stp`, `.3mf`, `.obj`, `.iges`, `.igs`
- Max file size: 40MB
- Max files: 50 per upload
- Duplicate detection via geometry hash

**Data Created:**
```typescript
interface AnalyzedFile {
  id: string;
  name: string;
  size: number;
  type: string;
  url: string;
  uploadedAt: Date;
  geometryHash: string;
  volumeMm3: number;
  surfaceAreaMm2: number;
  boundingBox: [number, number, number];
  triangleCount: number;
  isManifold: boolean;
  analysisStatus: 'pending' | 'analyzing' | 'ready' | 'error';
}
```

---

### 2. Job Configuration Flow

```
┌──────────────┐     ┌──────────────┐     ┌──────────────┐     ┌──────────────┐
│   VIEW       │────▶│   CONFIGURE  │────▶│   CALCULATE  │────▶│   ADD TO     │
│   JOB ITEMS  │     │   ITEM       │     │   PRICE      │     │   CART       │
└──────────────┘     └──────────────┘     └──────────────┘     └──────────────┘
     │                     │                    │                    │
     ▼                     ▼                    ▼                    ▼
• List all items     • Material           • Volume × rate       • Move to cart
• Show thumbnails    • Color              • Infill factor       • Update totals
• Display dims       • Infill %           • Precision factor    • Badge update
• Quick actions      • Precision          • Quantity discount
                     • Quantity
```

**Job Page (`/job`)**
- View all uploaded items
- Configure each item via drawer
- Real-time price calculation
- Select items for cart

**Configuration Options (Customer-facing - Simplified):**
```typescript
interface JobItemConfig {
  materialId: string;      // e.g., "PLA", "ABS", "PETG"
  color: string;           // e.g., "White", "Black"
  infillPercent: number;   // 10%, 20%, 50%, 100%
  precisionId: string;     // "draft", "standard", "high"
  quantity: number;        // 1-1000
}
```

<<<<<<< HEAD
**Pricing Calculation (real backend call):**

Pricing is computed server-side by the pricing engine
(`apps/backend/app/services/pricing_engine.py`) via `POST /api/pricing/calculate`.
The frontend sends geometry + slicer output + config and receives a full
breakdown (material / machine time / support / labor / margin, minimum-price
floor of ₹150, shipping). Both the customer flow (`customerJobStore`) and the
internal quote builder (`internalQuoteStore`) call the same endpoint — there is
no client-side pricing formula. Per-material overrides (margin %, price/area,
startup cost, printer ₹/hr) are configurable in Admin → Materials.
=======
**Pricing Calculation (Mock):**
```typescript
function calculatePrice(item: JobItem): number {
  const volumeCm3 = item.file.volumeMm3 / 1000;
  const materialRate = getMaterialRate(item.config.materialId);
  const infillFactor = item.config.infillPercent / 100;
  const precisionFactor = getPrecisionFactor(item.config.precisionId);
  
  const basePrice = volumeCm3 * materialRate * infillFactor * precisionFactor;
  const unitPrice = Math.max(basePrice, 150); // Minimum ₹150
  
  return unitPrice * item.config.quantity;
}
```
>>>>>>> 0e844a61 (first commit)

---

### 3. Cart Flow

```
┌──────────────┐     ┌──────────────┐     ┌──────────────┐
│   VIEW       │────▶│   ADJUST     │────▶│   PROCEED    │
│   CART       │     │   QUANTITIES │     │   CHECKOUT   │
└──────────────┘     └──────────────┘     └──────────────┘
     │                     │
     ▼                     ▼
• List cart items    • Update qty
• Show subtotal      • Remove items
• Show tax (18%)     • Recalculate
• Show total
```

**Cart Page (`/cart`)**
- View all cart items
- Adjust quantities
- Remove items
- See order summary

**Cart Data:**
```typescript
interface CartItem {
  jobItemId: string;
  quantity: number;
  unitPrice: number;
  totalPrice: number;
  addedAt: Date;
}
```

---

### 4. Checkout Flow

```
┌──────────────┐     ┌──────────────┐     ┌──────────────┐     ┌──────────────┐
│   CUSTOMER   │────▶│   DELIVERY   │────▶│   PAYMENT    │────▶│   PLACE     │
│   INFO       │     │   METHOD     │     │   METHOD     │     │   ORDER      │
└──────────────┘     └──────────────┘     └──────────────┘     └──────────────┘
     │                     │                    │                    │
     ▼                     ▼                    ▼                    ▼
• Name             • Standard (5-7d)    • Pay Later         • Validate form
• Email            • Express (2-3d)     • UPI               • Generate order #
• Phone            • Pickup (free)      • Card              • Clear cart
• Company                               • Bank Transfer     • Redirect to order
• Address
```

**Checkout Page (`/checkout`)**
- Customer information form
- Delivery method selection
- Payment method selection
- Order summary review

**Customer Info:**
```typescript
interface CustomerInfo {
  name: string;
  email: string;
  phone: string;
  company?: string;
  address?: string;
  city?: string;
  state?: string;
  pincode?: string;
}

interface DeliveryInfo {
  method: 'standard' | 'express' | 'pickup';
  cost: number;
  estimatedDays: number;
}
```

---

### 5. Order Confirmation Flow

```
┌──────────────┐     ┌──────────────┐     ┌──────────────┐
│   ORDER      │────▶│   STATUS     │────▶│   ACTIONS    │
│   DETAILS    │     │   TIMELINE   │     │              │
└──────────────┘     └──────────────┘     └──────────────┘
     │                     │                    │
     ▼                     ▼                    ▼
• Order number       • Placed ✓          • Download invoice
• Items list         • Confirmed         • Email confirmation
• Pricing summary    • In Production     • Start new order
• Delivery info      • Quality Check     • Contact support
• Contact info       • Ready
                     • Shipped
                     • Delivered
```

**Order Page (`/order/:id`)**
- Order confirmation details
- Status timeline
- Item list with pricing
- Delivery and contact info

**Order Data:**
```typescript
interface Order {
  id: string;
  orderNumber: string;           // Format: FW-<base36-timestamp>
  items: OrderItem[];
  customer: CustomerInfo;
  delivery: DeliveryInfo;
  subtotal: number;
  tax: number;
  total: number;
  status: OrderStatus;
  placedAt: Date;
  estimatedDelivery: Date;
}

type OrderStatus = 
  | 'placed'
  | 'confirmed'
  | 'in_production'
  | 'quality_check'
  | 'ready'
  | 'shipped'
  | 'delivered';
```

---

### 6. Customer Quotes Flow

```
┌──────────────┐     ┌──────────────┐     ┌──────────────┐
│   QUOTES     │────▶│   QUOTE      │────▶│   APPROVE/   │
│   LIST       │     │   DETAIL     │     │   REJECT     │
└──────────────┘     └──────────────┘     └──────────────┘
     │                     │                    │
     ▼                     ▼                    ▼
• View all quotes    • Quote items       • Approve quote
• Filter by status   • Pricing summary   • Reject quote
• See validity       • Validity date     • Download PDF
                     • Notes
```

**Quotes List (`/quotes`) & Quote Detail (`/quote/:id`)**
- View quotes sent by internal team
- Approve or reject quotes
- Download PDF

---

## Internal Portal Flow

### 1. Internal Dashboard

```
┌─────────────────────────────────────────────────────────────┐
│                    INTERNAL DASHBOARD                        │
├──────────────┬──────────────┬──────────────┬────────────────┤
│   STATS      │   PENDING    │   ACTIVE     │   QUICK        │
│              │   QUOTES     │   ORDERS     │   ACTIONS      │
├──────────────┼──────────────┼──────────────┼────────────────┤
│ • Total      │ • Draft      │ • In Prod    │ • New Quote    │
│ • Pending    │ • Review     │ • QC         │ • View Orders  │
│ • Revenue    │ • Sent       │ • Ready      │ • Customer     │
└──────────────┴──────────────┴──────────────┴────────────────┘
```

---

### 2. Internal Quote Builder Flow

```
┌──────────────┐     ┌──────────────┐     ┌──────────────┐     ┌──────────────┐
│   CUSTOMER   │────▶│   ADD        │────▶│   CONFIGURE  │────▶│   PRICING   │
│   INFO       │     │   PARTS      │     │   ITEMS      │     │   & SEND     │
└──────────────┘     └──────────────┘     └──────────────┘     └──────────────┘
     │                     │                    │                    │
     ▼                     ▼                    ▼                    ▼
• Name             • Upload files       • Material           • Set discount
• Email            • Analyze geometry   • Color              • Add line items
• Company          • Create items       • Infill             • Internal notes
                                        • Precision          • Customer notes
                                        • Quantity           • Save draft
                                        • PRINTER            • Send to customer
                                        • Support type
                                        • Internal notes
```

**Quote Builder (`/internal/quote/new`)**
- Full configuration options (including printer selection)
- Custom line items (design fees, assembly, etc.)
- Discount controls
- Internal and customer notes
- Slicer output preview

**Internal Item Config (Extended):**
```typescript
interface InternalJobItemConfig {
  materialId: string;
  color: string;
  infillPercent: number;
  precisionId: string;
  quantity: number;
  // Internal-only fields:
  printerId?: string;           // Specific printer assignment
  processId?: string;           // FDM, SLA, SLS, etc.
  supportType?: 'none' | 'normal' | 'tree' | 'organic';
  supportDensity?: number;
  internalNotes?: string;
  overridePrice?: number;       // Manual price override
}
```

**Slicer Output (Internal Debug):**
```typescript
interface SlicerOutput {
  printTimeSeconds: number;
  filamentGrams: number;
  filamentMeters: number;
  layers: number;
  supportVolumeMm3: number;
  infillVolumeMm3: number;
  shellVolumeMm3: number;
}
```

**Internal Pricing (Detailed):**
```typescript
interface InternalPricing {
  calculatedPrice: number;
  overridePrice?: number;
  finalPrice: number;
  breakdown: {
    materialCost: number;
    machineTimeCost: number;
    supportCost: number;
    laborCost: number;
    overheadCost: number;
  };
  margin: number;
  marginPercent: number;
}
```

---

### 3. Quote Lifecycle

```
┌─────────┐     ┌─────────┐     ┌─────────┐     ┌─────────┐     ┌─────────┐
│  DRAFT  │────▶│ PENDING │────▶│APPROVED │────▶│  SENT   │────▶│ACCEPTED │
│         │     │ REVIEW  │     │         │     │         │     │         │
└─────────┘     └─────────┘     └─────────┘     └─────────┘     └─────────┘
     │               │               │               │               │
     │               │               │               │               ▼
     │               │               │               │          ┌─────────┐
     │               │               │               └─────────▶│REJECTED │
     │               │               │                          └─────────┘
     │               │               │
     ▼               ▼               ▼
  Save as        Submit for      Manager
  work in        review          approves
  progress
```

**Quote Statuses:**
- `draft` - Work in progress
- `pending_review` - Submitted for manager review
- `approved` - Approved by manager
- `sent` - Sent to customer
- `accepted` - Customer accepted
- `rejected` - Customer rejected
- `expired` - Past validity date

---

### 4. Order Management

```
┌──────────────┐     ┌──────────────┐     ┌──────────────┐
│   ORDERS     │────▶│   ORDER      │────▶│   UPDATE     │
│   LIST       │     │   DETAIL     │     │   STATUS     │
└──────────────┘     └──────────────┘     └──────────────┘
     │                     │                    │
     ▼                     ▼                    ▼
• Filter status      • Customer info     • Mark in production
• Search             • Items             • Mark QC complete
• Sort by date       • Timeline          • Mark shipped
• Assign team        • Assign printer    • Add tracking
```

---

## Admin Portal Flow

### Configuration Management

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                           ADMIN CONFIGURATION                                │
├─────────────────┬─────────────────┬─────────────────┬───────────────────────┤
│   MATERIALS     │   PROCESSES     │   PRINTERS      │   INFILL/PRECISION    │
├─────────────────┼─────────────────┼─────────────────┼───────────────────────┤
│ • Name          │ • Name          │ • Name          │ • Infill options      │
│ • Colors        │ • Description   │ • Model         │   - 10% Light         │
│ • Price/gram    │ • Multiplier    │ • Build volume  │   - 20% Standard      │
│ • Description   │                 │ • Nozzle size   │   - 50% Strong        │
│                 │                 │ • Cost/hour     │   - 100% Solid        │
│                 │                 │ • Availability  │ • Precision options   │
│                 │                 │                 │   - Draft (0.3mm)     │
│                 │                 │                 │   - Standard (0.2mm)  │
│                 │                 │                 │   - High (0.1mm)      │
└─────────────────┴─────────────────┴─────────────────┴───────────────────────┘
```

**Admin Store Data:**
```typescript
interface AdminState {
  materials: Material[];
  infillOptions: InfillOption[];
  precisionOptions: PrecisionOption[];
  printers: PrinterOption[];
  processes: ProcessOption[];
  settings: SystemSettings;
}

interface SystemSettings {
  companyName: string;
  companyEmail: string;
  defaultTaxRate: number;      // 18%
  defaultMargin: number;       // 35%
  maxFileSize: number;         // 40MB
  maxFilesPerUpload: number;   // 50
  quoteValidityDays: number;   // 30
}
```

---

## Complete Data Flow Diagram

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                              USER ACTIONS                                    │
└─────────────────────────────────────────────────────────────────────────────┘
                                    │
                                    ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│                           REACT COMPONENTS                                   │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐        │
│  │   Pages     │  │  Components │  │   Layouts   │  │   Drawers   │        │
│  └─────────────┘  └─────────────┘  └─────────────┘  └─────────────┘        │
└─────────────────────────────────────────────────────────────────────────────┘
                                    │
                                    ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│                           ZUSTAND STORES                                     │
│  ┌───────────────┐  ┌───────────────┐  ┌───────────────┐  ┌─────────────┐  │
│  │ customerJob   │  │ internalQuote │  │    admin      │  │     ui      │  │
│  │    Store      │  │     Store     │  │    Store      │  │   Store     │  │
│  ├───────────────┤  ├───────────────┤  ├───────────────┤  ├─────────────┤  │
│  │ • currentJob  │  │ • quotes      │  │ • materials   │  │ • drawers   │  │
│  │ • cart        │  │ • orders      │  │ • printers    │  │ • modals    │  │
│  │ • orders      │  │ • currentQuote│  │ • processes   │  │ • notifs    │  │
│  │ • quotes      │  │               │  │ • settings    │  │ • loading   │  │
│  └───────────────┘  └───────────────┘  └───────────────┘  └─────────────┘  │
└─────────────────────────────────────────────────────────────────────────────┘
                                    │
                                    ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│                         LOCAL STORAGE (Persist)                              │
│  ┌───────────────────┐  ┌───────────────────┐  ┌───────────────────┐       │
│  │ fracktal-customer │  │ fracktal-internal │  │  fracktal-admin   │       │
│  │      -store       │  │      -store       │  │      -store       │       │
│  └───────────────────┘  └───────────────────┘  └───────────────────┘       │
└─────────────────────────────────────────────────────────────────────────────┘
                                    │
                                    ▼
┌─────────────────────────────────────────────────────────────────────────────┐
<<<<<<< HEAD
│                    BACKEND API (FastAPI, port 8001 — LIVE)                   │
│  /api/files (upload + proxy)   /api/pricing/calculate   /api/auth           │
│  /api/projects   /api/customers (orders/checkout)   /api/quotes             │
│  /api/admin/{materials,processes,printers,infill,precision}                 │
│                                                                              │
│  Storage: Supabase (files) + Postgres via Prisma (orders/projects/config)   │
│  Calls out to: slicer-service :8002 (CuraEngine)  ·  dfm-service :8006      │
=======
│                      FUTURE: BACKEND API (Not Implemented)                   │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐        │
│  │   /api/     │  │   /api/     │  │   /api/     │  │   /api/     │        │
│  │   files     │  │   quotes    │  │   orders    │  │   admin     │        │
│  └─────────────┘  └─────────────┘  └─────────────┘  └─────────────┘        │
>>>>>>> 0e844a61 (first commit)
└─────────────────────────────────────────────────────────────────────────────┘
```

---

## File Structure

```
apps/frontend/src/
├── components/
│   ├── layout/
<<<<<<< HEAD
│   │   ├── CustomerLayout.tsx    # Customer portal wrapper (sidebar = project mgmt)
│   │   ├── InternalLayout.tsx    # Internal portal wrapper
│   │   └── AdminLayout.tsx       # Admin portal wrapper
│   ├── auth/
│   │   └── ProtectedRoute.tsx    # Role-gated route guard
│   ├── customer/
│   │   └── JobItemDrawer.tsx     # Configuration drawer
│   ├── parts/
│   │   ├── InlinePartCard.tsx    # Per-part config card (main customer UI)
│   │   └── ...                   # 3D viewers (STLModel, ThreeModelViewer)
│   ├── quote/
│   │   ├── ModelViewer.tsx       # 3D model viewer
│   │   └── PricingBreakdown.tsx  # Price breakdown display
=======
│   │   ├── CustomerLayout.tsx    # Customer portal wrapper
│   │   ├── InternalLayout.tsx    # Internal portal wrapper
│   │   └── AdminLayout.tsx       # Admin portal wrapper
│   ├── customer/
│   │   ├── JobCard.tsx           # Job item display card
│   │   └── JobItemDrawer.tsx     # Configuration drawer
>>>>>>> 0e844a61 (first commit)
│   └── internal/
│       └── InternalJobCard.tsx   # Internal job card with debug
├── pages/
│   ├── customer/
<<<<<<< HEAD
│   │   ├── CustomerHomePage.tsx  # Upload + configure (route: /)
│   │   ├── CheckoutPage.tsx
│   │   ├── OrderPage.tsx
│   │   ├── OrdersListPage.tsx
│   │   ├── CustomerQuotesPage.tsx
│   │   ├── QuoteDetailPage.tsx
│   │   └── ProjectsPage.tsx
│   ├── internal/                 # + InternalLoginPage / InternalRegister
=======
│   │   ├── CustomerDashboard.tsx
│   │   ├── UploadPage.tsx
│   │   ├── JobPage.tsx
│   │   ├── CartPage.tsx
│   │   ├── CheckoutPage.tsx
│   │   ├── OrderPage.tsx
│   │   ├── QuoteDetailPage.tsx
│   │   └── QuotesListPage.tsx
│   ├── internal/
>>>>>>> 0e844a61 (first commit)
│   │   ├── InternalDashboard.tsx
│   │   ├── InternalQuoteBuilder.tsx
│   │   ├── InternalQuoteDetail.tsx
│   │   ├── InternalQuotesList.tsx
<<<<<<< HEAD
│   │   ├── InternalOrdersList.tsx
│   │   └── InternalOrderDetail.tsx
│   ├── admin/                    # + AdminLoginPage / AdminRegisterPage
│   │   ├── AdminDashboard.tsx
│   │   ├── AdminMaterials.tsx
│   │   ├── AdminProcesses.tsx
│   │   ├── AdminPrinters.tsx
│   │   ├── AdminInfill.tsx
│   │   ├── AdminPricing.tsx
│   │   └── AdminSettings.tsx
│   └── auth/                     # Customer LoginPage / RegisterPage
├── store/
│   ├── customerJobStore.ts       # Customer state
│   ├── internalQuoteStore.ts     # Internal state
│   ├── adminStore.ts             # Admin config state (backend-synced)
│   ├── authStore.ts              # JWT auth state
│   ├── projectStore.ts           # Project sessions (backend-synced)
│   └── uiStore.ts                # UI state
├── lib/
│   ├── api.ts                    # All backend/slicer/DFM API calls
│   └── blobRegistry.ts           # Blob-URL lifecycle for 3D previews
├── types/
│   ├── customer.ts               # Customer types (incl. SlicerData)
│   ├── internal.ts               # Internal types
│   └── index.ts                  # PricingBreakdown, SlicerAnalysisResult
=======
│   │   └── InternalOrdersList.tsx
│   └── admin/
│       ├── AdminDashboard.tsx
│       ├── AdminMaterials.tsx
│       ├── AdminProcesses.tsx
│       ├── AdminPrinters.tsx
│       ├── AdminInfill.tsx
│       ├── AdminPricing.tsx
│       └── AdminSettings.tsx
├── store/
│   ├── customerJobStore.ts       # Customer state
│   ├── internalQuoteStore.ts     # Internal state
│   ├── adminStore.ts             # Admin config state
│   └── uiStore.ts                # UI state
├── types/
│   ├── customer.ts               # Customer types
│   └── internal.ts               # Internal types
>>>>>>> 0e844a61 (first commit)
└── App.tsx                       # Router configuration
```

---

## URL Routes

<<<<<<< HEAD
### Customer Portal (open — no auth required until checkout)
| Route | Page | Description |
|-------|------|-------------|
| `/` | CustomerHomePage | Upload + configure parts (drag-drop, 3D preview, live pricing) |
| `/checkout` | CheckoutPage | Complete order |
| `/orders` | OrdersListPage | Order history |
| `/order/:id` | OrderPage | Order detail |
| `/quotes` | CustomerQuotesPage | View all quotes |
| `/quote/:id` | QuoteDetailPage | Quote details |
| `/projects` | ProjectsPage | Saved project sessions |
| `/login`, `/register` | Auth pages | Customer auth |

### Internal Portal (requires `internal` or `admin` role)
=======
### Customer Portal
| Route | Page | Description |
|-------|------|-------------|
| `/` | CustomerDashboard | Welcome, quick links, stats |
| `/upload` | UploadPage | File upload with drag-drop |
| `/job` | JobPage | Configure job items |
| `/cart` | CartPage | Review cart |
| `/checkout` | CheckoutPage | Complete order |
| `/order/:id` | OrderPage | Order confirmation |
| `/quotes` | QuotesListPage | View all quotes |
| `/quote/:id` | QuoteDetailPage | Quote details |

### Internal Portal
>>>>>>> 0e844a61 (first commit)
| Route | Page | Description |
|-------|------|-------------|
| `/internal` | InternalDashboard | Stats, pending items |
| `/internal/quote/new` | InternalQuoteBuilder | Create quote |
| `/internal/quote/:id` | InternalQuoteDetail | View quote |
| `/internal/quotes` | InternalQuotesList | All quotes |
| `/internal/orders` | InternalOrdersList | All orders |
<<<<<<< HEAD
| `/internal/orders/:id` | InternalOrderDetail | Order detail |
| `/internal/login`, `/internal/register` | Auth pages | Standalone (no layout) |

### Admin Portal (requires `admin` role)
=======

### Admin Portal
>>>>>>> 0e844a61 (first commit)
| Route | Page | Description |
|-------|------|-------------|
| `/admin` | AdminDashboard | Config overview |
| `/admin/materials` | AdminMaterials | Manage materials |
| `/admin/processes` | AdminProcesses | Manage processes |
| `/admin/printers` | AdminPrinters | Manage printers |
| `/admin/infill` | AdminInfill | Infill & precision |
| `/admin/pricing` | AdminPricing | Pricing equations |
| `/admin/settings` | AdminSettings | System settings |

---

## Tech Stack

- **Framework**: React 18 + TypeScript
- **Build Tool**: Vite
- **Styling**: Tailwind CSS
- **State Management**: Zustand (with persist)
- **Routing**: React Router v6
- **Icons**: Lucide React
- **UI Components**: shadcn/ui

---

## Future Enhancements

<<<<<<< HEAD
(Backend integration, auth, real slicer/pricing, and 3D preview are done — see
the header note. Remaining ideas:)

1. **Features**
   - Real-time notifications
   - Email notifications
   - PDF quote/invoice generation
   - Payment gateway integration
   - DFM rules for non-FDM processes (SLS / SLA / MJF / Vacuum Casting)

2. **Analytics**
=======
1. **Backend Integration**
   - REST API for file upload
   - Database for quotes/orders
   - User authentication
   - Real slicer integration

2. **Features**
   - 3D model preview
   - Real-time notifications
   - Email notifications
   - PDF generation
   - Payment gateway integration

3. **Analytics**
>>>>>>> 0e844a61 (first commit)
   - Quote conversion rates
   - Revenue tracking
   - Customer insights



