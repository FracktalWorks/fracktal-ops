# 🚀 Fracktal Quotes

**Automated Quoting & Manufacturing Intelligence Platform**

A fully automated, ultra-accurate quoting system for Fracktal Works that generates instant quotes from uploaded 3D files using Cura slicing and intelligent pricing.

## 🏗️ Project Structure

```
fracktal-quotes/
├── apps/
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

## 🚀 Quick Start

### Prerequisites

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
```

## 🔧 Tech Stack

| Layer | Technology |
|-------|------------|
| Frontend | React 18, Vite, Tailwind CSS, Three.js, Zustand |
| UI Components | shadcn/ui, Radix UI, Lucide Icons |
| 3D Viewer | React Three Fiber, Three.js |
| State | Zustand |
| Routing | React Router v6 |

## 📦 Workspaces

This is a monorepo managed with npm workspaces.

- `apps/frontend` - React frontend (active)
- `apps/backend` - FastAPI backend (planned)
- `apps/slicer-service` - Slicer microservice (planned)
- `apps/pricing-engine` - Pricing sandbox (planned)

## 📄 License

MIT © Fracktal Works

