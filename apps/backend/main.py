from dotenv import load_dotenv
load_dotenv(override=True) # reload check

from contextlib import asynccontextmanager
import logging
import os
import tempfile

# Force all temporary files to be created on E: drive workspace instead of C: drive
LOCAL_TMP_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tmp")
os.makedirs(LOCAL_TMP_DIR, exist_ok=True)
tempfile.tempdir = LOCAL_TMP_DIR
os.environ["TMPDIR"] = LOCAL_TMP_DIR
os.environ["TEMP"] = LOCAL_TMP_DIR
os.environ["TMP"] = LOCAL_TMP_DIR

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.api.core.db import db          # single shared Prisma instance
from app.api.routes import upload
from app.api.routes import materials
from app.api.routes import processes
from app.api.routes import machines
from app.api.routes import infill
from app.api.routes import precision
from app.api.routes.materials import public_router as materials_public_router
from app.api.routes.infill import public_router as infill_public_router
from app.api.routes.precision import public_router as precision_public_router
from app.api.routes import projects
from app.api.routes import customer
from app.api.routes import quotes
from app.api.routes import auth
from app.api.routes import pricing
from app.api.routes import engine_config
from app.api.routes import app_settings
from app.api.routes import dfm
from app.api.routes import slicer
from app.api.routes import payments
from app import invoices

logger = logging.getLogger("uvicorn")

@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        await db.connect()
        logger.info("Successfully connected with database")
    except Exception as e:
        logger.error(f"Failed to connect to database: {e}")
    yield
    if db.is_connected():
        await db.disconnect()

app = FastAPI(lifespan=lifespan)

_cors_env = os.getenv("CORS_ALLOWED_ORIGINS", "")
_cors_origins = [o.strip() for o in _cors_env.split(",") if o.strip()] or ["http://localhost:8080"]

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,  # set CORS_ALLOWED_ORIGINS (comma-separated) in .env for prod
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)

app.include_router(upload.router,     prefix="/api/files",             tags=["files"])
app.include_router(materials.router,  prefix="/api/admin/materials",   tags=["materials"])
app.include_router(processes.router,  prefix="/api/admin/processes",   tags=["processes"])
app.include_router(machines.router,   prefix="/api/admin/machines",    tags=["machines"])
app.include_router(infill.router,           prefix="/api/admin/infill",   tags=["infill"])
app.include_router(precision.router,        prefix="/api/admin/precision", tags=["precision"])
app.include_router(materials_public_router, prefix="/api/materials",       tags=["materials-public"])
app.include_router(infill_public_router,    prefix="/api/infill",          tags=["infill-public"])
app.include_router(precision_public_router, prefix="/api/precision",       tags=["precision-public"])
app.include_router(projects.router,         prefix="/api/projects",        tags=["projects"])
app.include_router(customer.router,         prefix="/api/customers",       tags=["customers"])
app.include_router(quotes.router,           prefix="/api/quotes",          tags=["quotes"])
app.include_router(auth.router,             prefix="/api/auth",            tags=["auth"])
app.include_router(pricing.router,          prefix="/api/pricing",         tags=["pricing"])
app.include_router(engine_config.router,    prefix="/api/admin/engine",    tags=["engine-config"])
app.include_router(app_settings.router,     prefix="/api/admin/app-settings", tags=["app-settings"])
app.include_router(dfm.router,              prefix="/api/dfm",             tags=["dfm"])
app.include_router(slicer.router,         prefix="/api/slicer",          tags=["slicer"])
app.include_router(payments.intent_router,  prefix="/api/orders",         tags=["payments"])
app.include_router(payments.webhook_router, prefix="/api/webhooks",       tags=["payments"])
app.include_router(invoices.router,         prefix="/api/invoices",       tags=["invoices"])

def main():
    print("Hello from Backend")

@app.get("/")
async def root():
    return {"message": "Hello, The backend successfully connected with database"}

if __name__ == "__main__":
    import uvicorn
    # Reload trigger comment to refresh CORS env configuration
    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=8001,
        reload=True
    )
# force reload
