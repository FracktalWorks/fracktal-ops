# Local Developer Setup & Dependencies Guide

This document outlines environment requirements and local setup instructions for the Fracktal Works Backend services.

---

## Server-Side Invoice PDF Generation (WeasyPrint)

The backend includes a server-side HTML-to-PDF invoice generator (`POST /api/invoices/generate`) using Jinja2 templates and WeasyPrint.

### System Dependencies

#### Linux (Debian / Ubuntu / Docker)
System packages required for WeasyPrint HTML→PDF conversion:
```bash
sudo apt-get update && sudo apt-get install -y \
  libcairo2 \
  libpango-1.0-0 \
  libgdk-pixbuf2.0-0 \
  libffi-dev \
  shared-mime-info
```

#### macOS
```bash
brew install cairo pango gdk-pixbuf libffi shared-mime-info
```

#### Windows (Local Development)
- **Docker (Recommended)**: The backend `Dockerfile` automatically installs all system dependencies.
- **Native Windows**: If GTK/Cairo libraries are not installed locally, `generate_pdf_bytes_from_html` automatically uses fallback converters (`xhtml2pdf` / PDF builder) so local execution works seamlessly without requiring GTK installation.

---

## Python Package Installation

Install backend Python dependencies using `pip` or `uv`:
```bash
cd apps/backend
.\.venv\Scripts\python.exe -m pip install -e .
```
Or with `uv`:
```bash
cd apps/backend
uv sync
```

---

## Running Backend Tests

Run all unit tests:
```bash
cd apps/backend
.\.venv\Scripts\python.exe -m pytest
```

Run Invoice Generation Unit Tests:
```bash
cd apps/backend
.\.venv\Scripts\python.exe -m pytest test_invoice_generate.py
```
