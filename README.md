# 🚀 Fracktal Quotes

**Automated Quoting & Manufacturing Intelligence Platform**

A fully automated, ultra-accurate quoting system for Fracktal Works that generates instant quotes from uploaded 3D files using Cura slicing and intelligent pricing.

## 🏗️ Project Structure

```
fracktal-quotes/
├── apps/
<<<<<<< HEAD
│   ├── frontend/          # React + Vite + Tailwind
│   ├── backend/           # FastAPI (Python) + Prisma/Postgres
│   ├── slicer-service/    # CuraEngine microservice
│   └── dfm/               # Design-for-Manufacturing analysis service
├── docs/                  # WORKFLOW.md
└── docker-compose.yml     # wires backend + slicer-service
```

Each app manages its own dependencies independently (no root npm workspace) —
`apps/frontend` via npm, `apps/backend`/`apps/dfm`/`apps/slicer-service` via
`uv`. See `CLAUDE.md` for per-app run/test commands.

=======
│   ├── frontend/          # React + Vite + Tailwind (ACTIVE)
│   ├── backend/           # FastAPI (Python) - TODO
│   ├── slicer-service/    # CuraEngine microservice - TODO
│   └── pricing-engine/    # TypeScript pricing sandbox - TODO
├── packages/
│   ├── types/             # Shared TypeScript types - TODO
│   └── utils/             # Shared utilities - TODO
├── infra/
│   └── docker/            # Docker configs - TODO
└── scripts/               # Dev automation - TODO
```

>>>>>>> 0e844a61 (first commit)
## 🚀 Quick Start

### Prerequisites

<<<<<<< HEAD
- Node.js >= 18, npm >= 9 (frontend)
- Python >= 3.11, [uv](https://docs.astral.sh/uv/) (backend, dfm, slicer-service)

### Frontend

```bash
cd apps/frontend
npm install
npm run dev      # dev server
npm run build    # production build
```

### Backend / DFM / Slicer-service

Each is a `uv`-managed Python project:

```bash
cd apps/backend   # or apps/dfm, apps/slicer-service
uv sync
uv run uvicorn main:app --reload --port 8001   # port varies per service, see CLAUDE.md
=======
- Node.js >= 18
- npm >= 9

### Development

```bash
# Install dependencies
npm install

# Start frontend dev server
npm run dev

# Build for production
npm run build
```

### Frontend Only

```bash
# Navigate to frontend
cd apps/frontend

# Install and run
npm install
npm run dev
>>>>>>> 0e844a61 (first commit)
```

## 🔧 Tech Stack

| Layer | Technology |
|-------|------------|
| Frontend | React 18, Vite, Tailwind CSS, Three.js, Zustand |
| UI Components | shadcn/ui, Radix UI, Lucide Icons |
| 3D Viewer | React Three Fiber, Three.js |
| State | Zustand |
| Routing | React Router v6 |

<<<<<<< HEAD
## 📦 Apps

- `apps/frontend` - React frontend
- `apps/backend` - FastAPI backend
- `apps/slicer-service` - CuraEngine slicer microservice
- `apps/dfm` - Design-for-Manufacturing analysis service
=======
## 📦 Workspaces

This is a monorepo managed with npm workspaces.

- `apps/frontend` - React frontend (active)
- `apps/backend` - FastAPI backend (planned)
- `apps/slicer-service` - Slicer microservice (planned)
- `apps/pricing-engine` - Pricing sandbox (planned)
>>>>>>> 0e844a61 (first commit)

## 📄 License

MIT © Fracktal Works

<<<<<<< HEAD
---

## 📋 Product Requirements Document (PRD)

### Fracktal OPS — Automated 3D Printing Quoting & Manufacturing Intelligence Platform

---

### Frontend

#### User Portal

**1. Upload & Cart Page**
- Multiple file upload support
- Accepted formats: `.stl`, `.step`, `.stp`, `.3mf`, `.obj`, `.iges`, `.igs` (max 40MB)
- 3D model viewer
- DFM analysis results display (errors, warnings, recommendations)
- "Calculate" button for price preview
- Redirect to helpline if DFM fails
- Order placement once configuration is complete

**2. Projects Page**
- View and modify existing projects
- Post-consultation updates from internal team
- Transition to My Orders on placement

**3. Quote Page**
- Final quotation confirmation workflow
- Approve → moves to active order
- Reject → triggers internal consultation

**4. My Orders Page**
- List view and Kanban board view
- Real-time status updates

**5. User Profile Page**
- Profile information management (feeds CRM)

#### Admin Portal
- Pricing configuration
- Material management
- Machine management (future)

#### Internal Portal
- View pending and approved orders
- Consultation interface
- Status update controls
- Quotation proposal

---

### Backend

#### APIs & Services

**1. File Upload Service**
- Receive and validate uploaded files
- Store in Supabase storage
- Trigger Slicer API on upload
- Trigger DFM analysis on upload

**2. Slicer Service**
- Run CuraEngine analysis on uploaded file
- Return slicer output (volume, dimensions, layer data, etc.)
- Feed output to Pricing Engine

**3. DFM Engine**
- Rule-based automated testing on file
- Classify results as: error / warning / suggestion
- Per-process rules (FDM, SLS, SLA, MJF, Vacuum Casting)
- Block pricing flow if errors exist

**4. Pricing Engine**
- Run post DFM validation
- Variables based on: process type, material, machine, support material
- Processes: FDM, SLS, SLA 3D, HP MJF, Vacuum Casting
- Return price breakdown to frontend

**5. Quote & Order Service**
- Manage quote states (pending → approved / rejected)
- On approval: update final pricing in DB
- On rejection: trigger internal consultation flow

**6. Process Configuration Service**
- Define applications, materials, machines per process
- Admin-configurable

**7. Storage**
- Supabase storage for all uploaded files
- Supabase PostgreSQL for project, order, quote, pricing data

**8. CRM**
- Receives information fed from profile page
- Tracking system enabled for CRM

---

### Data Flow Summary

1. User uploads files
2. Slicer API and DFM Engine are called
3. DFM pass?
   - **No** → Redirect to helpline
   - **Yes** → Pricing Engine runs
4. Quote generation
5. Internal team provides final quotation
6. User decision:
   - **Approves** → Active orders
   - **Rejects** → Redirect to helpline
7. Final updated quotation is updated in DB
=======
>>>>>>> 0e844a61 (first commit)
