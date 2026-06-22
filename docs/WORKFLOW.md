# Fracktal Quotes Platform - Workflow Documentation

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

---

## Data Stores (Zustand)

Each portal has isolated state management:

| Store | File | Purpose |
|-------|------|---------|
| `useCustomerJobStore` | `customerJobStore.ts` | Customer jobs, cart, orders, quotes |
| `useInternalQuoteStore` | `internalQuoteStore.ts` | Internal quotes, orders, pricing |
| `useAdminStore` | `adminStore.ts` | Materials, printers, processes, settings |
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

**Upload Page (`/upload`)**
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
│                      FUTURE: BACKEND API (Not Implemented)                   │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐        │
│  │   /api/     │  │   /api/     │  │   /api/     │  │   /api/     │        │
│  │   files     │  │   quotes    │  │   orders    │  │   admin     │        │
│  └─────────────┘  └─────────────┘  └─────────────┘  └─────────────┘        │
└─────────────────────────────────────────────────────────────────────────────┘
```

---

## File Structure

```
apps/frontend/src/
├── components/
│   ├── layout/
│   │   ├── CustomerLayout.tsx    # Customer portal wrapper
│   │   ├── InternalLayout.tsx    # Internal portal wrapper
│   │   └── AdminLayout.tsx       # Admin portal wrapper
│   ├── customer/
│   │   ├── JobCard.tsx           # Job item display card
│   │   └── JobItemDrawer.tsx     # Configuration drawer
│   └── internal/
│       └── InternalJobCard.tsx   # Internal job card with debug
├── pages/
│   ├── customer/
│   │   ├── CustomerDashboard.tsx
│   │   ├── UploadPage.tsx
│   │   ├── JobPage.tsx
│   │   ├── CartPage.tsx
│   │   ├── CheckoutPage.tsx
│   │   ├── OrderPage.tsx
│   │   ├── QuoteDetailPage.tsx
│   │   └── QuotesListPage.tsx
│   ├── internal/
│   │   ├── InternalDashboard.tsx
│   │   ├── InternalQuoteBuilder.tsx
│   │   ├── InternalQuoteDetail.tsx
│   │   ├── InternalQuotesList.tsx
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
└── App.tsx                       # Router configuration
```

---

## URL Routes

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
| Route | Page | Description |
|-------|------|-------------|
| `/internal` | InternalDashboard | Stats, pending items |
| `/internal/quote/new` | InternalQuoteBuilder | Create quote |
| `/internal/quote/:id` | InternalQuoteDetail | View quote |
| `/internal/quotes` | InternalQuotesList | All quotes |
| `/internal/orders` | InternalOrdersList | All orders |

### Admin Portal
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
   - Quote conversion rates
   - Revenue tracking
   - Customer insights



