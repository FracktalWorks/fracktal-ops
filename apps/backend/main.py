from dotenv import load_dotenv
load_dotenv()

from contextlib import asynccontextmanager
import logging
import os
from fastapi import FastAPI, HTTPException
import asyncio
from fastapi.middleware.cors import CORSMiddleware
from app.api.core.db import db          # single shared Prisma instance
from app.api.core.request_context import RequestIDMiddleware, install_request_id_logging
from app.api.core.signed_file_urls import SignedFileUrlMiddleware
from app.services.email_config_check import check_email_config
from app.services.engine_storage import warn_on_half_on_config

# ── Sentry (error tracking) ─────────────────────────────────────────────
# Safe no-op when SENTRY_DSN is unset (the common case: local dev, tests,
# and any environment where a DSN hasn't been provisioned yet) — no
# import-time or startup-time failure either way, no real DSN required to
# run the app or the test suite. Initialized before the FastAPI app is
# constructed so sentry-sdk's FastAPI/Starlette integrations (bundled with
# the base sentry-sdk package, auto-detected from the installed packages)
# attach cleanly and capture unhandled exceptions from every route.
_sentry_dsn = os.getenv("SENTRY_DSN")
if _sentry_dsn:
    import sentry_sdk
    from sentry_sdk.integrations.logging import LoggingIntegration
    from app.services.sentry_scrub import scrub_event

    sentry_sdk.init(
        dsn=_sentry_dsn,
        environment=os.getenv("SENTRY_ENVIRONMENT", "development"),
        # Cloud Run sets K_REVISION per deploy, so each release is told apart.
        release=os.getenv("SENTRY_RELEASE") or os.getenv("K_REVISION"),
        # Off by default — tracing/perf sampling is a separate, deliberate
        # opt-in (SENTRY_TRACES_SAMPLE_RATE), not something this task asked
        # for. Unhandled-exception capture (the actual requirement) doesn't
        # depend on this being nonzero.
        traces_sample_rate=float(os.getenv("SENTRY_TRACES_SAMPLE_RATE", "0.0")),
        # Every ERROR-level (or above) logging.* call across this backend
        # (logger = logging.getLogger("uvicorn"), the convention every
        # module here already follows) becomes a Sentry event, not just
        # raised exceptions — this is what makes Task 6's storage_service.py
        # ERROR log line, and every other logger.error() call already in
        # this codebase, actually page/alert once a DSN is configured.
        integrations=[LoggingIntegration(level=logging.INFO, event_level=logging.ERROR)],
        # No login, reset or quote-link token in a report: frame variables,
        # messages and breadcrumbs carry them otherwise (sentry_scrub.py).
        before_send=scrub_event,
    )
    sentry_sdk.set_tag("service", os.getenv("K_SERVICE", "backend"))
from app.api.routes import upload
from app.api.routes import direct_upload
from app.api.routes import rotate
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
from app.api.routes import support
# engine_config.py was split 2026-09-12 (752-line "God router" flagged in
# the API surface audit) into 4 files by real resource, all still mounted
# at /api/internal/engine below — plus machine_materials.py, which moved
# to its own /api/internal/machine-materials prefix since it was never
# actually an "engine" concern, just filed there for convenience.
from app.api.routes import engine_settings
from app.api.routes import engine_pricing_rules
from app.api.routes import engine_parameter_sets
from app.api.routes import engine_ops
from app.api.routes import machine_materials
from app.api.routes import app_settings
from app.api.routes import follow_ups
from app.api.routes import dfm
from app.api.routes import slicer
from app.api.routes import payments
from app.api.routes import rotate

logger = logging.getLogger("uvicorn")
install_request_id_logging()
if _sentry_dsn:
    logger.info("Sentry error tracking initialized")
else:
    logger.info("SENTRY_DSN not set — Sentry error tracking disabled (safe no-op)")

@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        await db.connect()
        logger.info("Successfully connected with database")
    except Exception as e:
        logger.error(f"Failed to connect to database: {e}")
    # ERROR (so Sentry alerts) when production can't send email (#395).
    # Never blocks startup.
    try:
        check_email_config()
    except Exception as e:  # a check must never stop the app from serving
        logger.warning(f"Email config check failed: {type(e).__name__}")
    # WARNING when automatic pricing over 31 MiB is on but DFM would skip
    # most of those files (Metorite 1588). Never blocks startup.
    try:
        warn_on_half_on_config(logger)
    except Exception as e:
        logger.warning(f"Engine storage config check failed: {type(e).__name__}")
    yield
    if db.is_connected():
        await db.disconnect()

app = FastAPI(lifespan=lifespan)

_cors_env = os.getenv("CORS_ALLOWED_ORIGINS", "")
_cors_origins = [o.strip() for o in _cors_env.split(",") if o.strip()] or ["http://localhost:8080"]
# Optional pattern on top of the exact list. Set on backend-staging only, so
# per-PR preview sites (https://pr-<n>.fracktal-quotes.pages.dev, see
# .github/workflows/frontend-preview.yml) can call it. Unset in production.
_cors_origin_regex = os.getenv("CORS_ALLOWED_ORIGIN_REGEX") or None

# Innermost: signs every stored-file link in JSON responses, so a link only
# reaches callers a route already lets see the record (services/file_links.py).
app.add_middleware(SignedFileUrlMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,  # set CORS_ALLOWED_ORIGINS (comma-separated) in .env for prod
    allow_origin_regex=_cors_origin_regex,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
    # X-Project-Token: a guest's proof of ownership of one project
    # (routes/projects.py, _assert_project_access).
    # Content-Range / Range: the chunked PUT to the local direct-upload
    # stand-in (routes/direct_upload.py); production PUTs go to the bucket.
    allow_headers=["Authorization", "Content-Type", "X-Request-ID", "X-Project-Token", "Content-Range"],
    expose_headers=["Range"],
)
# Added after CORS so it's the outermost layer (Starlette builds the
# middleware stack in reverse add-order) — every request gets a
# correlation id, including ones CORS itself short-circuits.
app.add_middleware(RequestIDMiddleware)

# CRUD prefixes were "/api/admin/*" until 2026-09-12 -- renamed to
# "/api/internal/*" because the role gate on every one of them (checked
# directly in each route file) has only ever been require_role(["internal",
# "admin"]) -- internal already had full access, so naming them "admin"
# was never accurate, just historical. app_settings is the one genuine
# exception (require_role(["admin"]) only) -- it still moves to the same
# "/api/internal/*" URL namespace since there is only one staff portal now,
# but its own route-level dependency (unchanged) is what actually keeps it
# admin-only, not the URL.
app.include_router(upload.router,     prefix="/api/files",             tags=["files"])
app.include_router(rotate.router,     prefix="/api/files",             tags=["files"])
# Direct-to-bucket uploads up to 300 MB; 404 unless DIRECT_UPLOAD_ENABLED=true.
app.include_router(direct_upload.router, prefix="/api/upload",          tags=["files"])
app.include_router(materials.router,  prefix="/api/internal/materials",   tags=["materials"])
app.include_router(processes.router,  prefix="/api/internal/processes",   tags=["processes"])
app.include_router(machines.router,   prefix="/api/internal/machines",    tags=["machines"])
app.include_router(infill.router,           prefix="/api/internal/infill",   tags=["infill"])
app.include_router(precision.router,        prefix="/api/internal/precision", tags=["precision"])
app.include_router(materials_public_router, prefix="/api/materials",       tags=["materials-public"])
app.include_router(infill_public_router,    prefix="/api/infill",          tags=["infill-public"])
app.include_router(precision_public_router, prefix="/api/precision",       tags=["precision-public"])
app.include_router(projects.router,         prefix="/api/projects",        tags=["projects"])
app.include_router(customer.router,         prefix="/api/customers",       tags=["customers"])
app.include_router(quotes.router,           prefix="/api/quotes",          tags=["quotes"])
app.include_router(auth.router,             prefix="/api/auth",            tags=["auth"])
app.include_router(pricing.router,          prefix="/api/pricing",         tags=["pricing"])
app.include_router(engine_settings.router,       prefix="/api/internal/engine",    tags=["engine-settings"])
app.include_router(engine_pricing_rules.router,  prefix="/api/internal/engine",    tags=["engine-pricing-rules"])
app.include_router(engine_parameter_sets.router, prefix="/api/internal/engine",    tags=["engine-parameter-sets"])
app.include_router(engine_ops.router,            prefix="/api/internal/engine",    tags=["engine-ops"])
app.include_router(machine_materials.router,     prefix="/api/internal/machine-materials", tags=["machine-materials"])
app.include_router(app_settings.router,     prefix="/api/internal/app-settings", tags=["app-settings"])
app.include_router(follow_ups.router,       prefix="/api/internal/follow-ups", tags=["follow-ups"])
app.include_router(dfm.router,              prefix="/api/dfm",             tags=["dfm"])
app.include_router(slicer.router,         prefix="/api/slicer",          tags=["slicer"])
# Contract §4 item 4 retry-and-reconcile for provisional (fallback) quotes;
app.include_router(payments.intent_router,  prefix="/api/orders",         tags=["payments"])
app.include_router(payments.webhook_router, prefix="/api/webhooks",       tags=["payments"])
app.include_router(support.router,          prefix="/api/support-requests", tags=["support-requests"])

def main():
    print("Hello from Backend")

HEALTH_DB_TIMEOUT_S = 4.0


@app.get("/health")
async def health():
    try:
        if hasattr(db, "is_connected") and not db.is_connected():
            await asyncio.wait_for(db.connect(), timeout=HEALTH_DB_TIMEOUT_S)
        await asyncio.wait_for(db.execute_raw("SELECT 1"), timeout=HEALTH_DB_TIMEOUT_S)
        return {"status": "ok", "database": "connected"}
    except Exception as e:
        logger.error(f"Health check failed: {type(e).__name__}: {e}")
        raise HTTPException(status_code=503, detail={"status": "unhealthy", "database": "disconnected"})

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
