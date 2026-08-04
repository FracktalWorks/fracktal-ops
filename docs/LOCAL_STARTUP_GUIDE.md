# Fracktal OPS — Terminal Startup Guide

This document provides step-by-step instructions for running the **Fracktal OPS** microservices locally from PowerShell / Terminal windows.

---

## 📌 Services Overview & Ports

| Microservice | Port | Description | Interactive API / URL |
| :--- | :--- | :--- | :--- |
| **Backend Server** | `8001` | FastAPI + Prisma ORM + Supabase PostgreSQL | [http://127.0.0.1:8001/docs](http://127.0.0.1:8001/docs) |
| **Slicer Service** | `8002` | Geometry extraction & CuraEngine slicer integration | [http://127.0.0.1:8002/docs](http://127.0.0.1:8002/docs) |
| **DFM Analysis Service** | `8006` | Design for Manufacturability (manifold, overhang, wall thickness) | [http://127.0.0.1:8006/docs](http://127.0.0.1:8006/docs) |
| **Frontend Web App** | `8080` / `8081` | React + Vite customer configurator UI | [http://localhost:8080](http://localhost:8080) |

---

## 🚀 Step-by-Step Terminal Startup (4 Separate Windows)

### 1. Backend Server (Port 8001)

Open a PowerShell window and run:

```powershell
cd "e:\Fracktal works\Fracktal-ops frontend\fracktal-ops\fracktal-ops\apps\backend"
& ".\.venv\Scripts\python.exe" -m uvicorn main:app --reload --port 8001
```

*Expected output:*
```text
INFO: Successfully connected with database
INFO: Application startup complete.
INFO: Uvicorn running on http://127.0.0.1:8001
```

---

### 2. Frontend Web UI (Port 8080 / 8081)

Open a second PowerShell window and run:

```powershell
cd "e:\Fracktal works\Fracktal-ops frontend\fracktal-ops\fracktal-ops\apps\frontend"
$env:PATH = "E:\Tools\nodejs;E:\Tools\python;E:\Tools\python\Scripts;" + $env:PATH
npm run dev
```

*Expected output:*
```text
  VITE v5.4.21  ready in 1074 ms
  ➜  Local:   http://localhost:8080/ (or http://localhost:8081/)
```

---

### 3. Slicer Service (Port 8002)

Open a third PowerShell window and run:

```powershell
cd "e:\Fracktal works\Fracktal-ops frontend\fracktal-ops\fracktal-ops\apps\slicer-service"
& ".\.venv\Scripts\python.exe" -m uvicorn main:app --port 8002
```

*Expected output:*
```text
INFO: Application startup complete.
INFO: Uvicorn running on http://127.0.0.1:8002
```

---

### 4. DFM Analysis Service (Port 8006)

Open a fourth PowerShell window and run:

```powershell
cd "e:\Fracktal works\Fracktal-ops frontend\fracktal-ops\fracktal-ops\apps\dfm"
& ".\.venv\Scripts\python.exe" -m uvicorn main:app --port 8006
```

*Expected output:*
```text
INFO: Application startup complete.
INFO: Uvicorn running on http://127.0.0.1:8006
```

---

## ⚡ One-Command Automatic Startup (All Services)

You can also start all four services automatically using the provided PowerShell script:

```powershell
cd "e:\Fracktal works\Fracktal-ops frontend\fracktal-ops\fracktal-ops"
Set-ExecutionPolicy -Scope Process Bypass
.\scripts\dev.ps1 -Force
```

---

## 🧪 Running E2E Automated Verification & Sensitivity Tests

To verify the entire flow programmatically (Upload STL → Geometry Analysis → DFM → Pricing Sensitivity → Order Creation → Guest Checkout):

```powershell
& "e:\Fracktal works\Fracktal-ops frontend\fracktal-ops\fracktal-ops\apps\backend\.venv\Scripts\python.exe" "C:\Users\mukhe\.gemini\antigravity-ide\brain\7dcff2f3-a0c3-4b0a-b6f4-cbfe1ab63b13\scratch\test_customer_flow.py"
```

---

## 🛠️ Common Troubleshooting

### `[WinError 10013]` / `[Errno 10048]` Socket Access / Address Already in Use
This means a service is already running on that port. To free the port in PowerShell:

```powershell
# Example: Find and kill process holding port 8001
Get-Process -Id (Get-NetTCPConnection -LocalPort 8001).OwningProcess | Stop-Process -Force
```
*(Replace `8001` with `8002`, `8006`, or `8080` as needed)*
