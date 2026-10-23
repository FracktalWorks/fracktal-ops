"""
Reference/catalog data cache
=============================
Read-through cache over the near-static catalog tables (Material/Machine/
Process/PrecisionOption/InfillOption/MachineMaterial/ParameterSet) — the
same TTL + write-invalidation shape config.py already uses for the Pricing
Engine V2 config tables, applied to the tables docs/BACKEND-CACHING-
ARCHITECTURE.md's audit found being re-fetched from scratch on every single
call: `/pricing/calculate` alone did 5-7 separate find_many() round trips
per request, most fetching the *entire* active-rows table and filtering in
Python (resolve_by_id_or_label) rather than in SQL.

Deliberately in-process, not Redis — `backend` is a single Cloud Run
service with no `--min-instances`/`--max-instances` spread configured
today, so there's no replica-sharing problem yet to justify a shared
external cache. Revisit when backend goes multi-instance, not before
(see docs/BACKEND-CACHING-ARCHITECTURE.md).

Caches the real Prisma model objects (not converted to dicts, unlike
config.py) so every existing call site's attribute access
(`material.pricePerGram`, `machine.family`, etc.) keeps working completely
unchanged — this is a swap-the-fetch-call change, not a data-shape change.
"""

import time
import logging
from typing import Any, Callable, Awaitable

from app.api.core.db import db

logger = logging.getLogger("uvicorn")

_TTL_SECONDS = 60.0

_CacheEntry = dict[str, Any]
_cache: dict[str, _CacheEntry] = {
    "materials": {"data": None, "fetched_at": 0.0},
    "machines": {"data": None, "fetched_at": 0.0},
    "processes": {"data": None, "fetched_at": 0.0},
    "precision_options": {"data": None, "fetched_at": 0.0},
    "infill_options": {"data": None, "fetched_at": 0.0},
    "machine_materials": {"data": None, "fetched_at": 0.0},
    "parameter_sets": {"data": None, "fetched_at": 0.0},
}


async def _get_cached(key: str, loader: Callable[[], Awaitable[Any]]) -> Any:
    now = time.monotonic()
    entry = _cache[key]
    if entry["data"] is not None and (now - entry["fetched_at"]) < _TTL_SECONDS:
        return entry["data"]
    try:
        entry["data"] = await loader()
        entry["fetched_at"] = now
    except Exception as e:
        logger.error(f"Reference cache load failed for '{key}': {e}")
        if entry["data"] is None:
            raise
    return entry["data"]


async def get_active_materials() -> list:
    return await _get_cached("materials", lambda: db.material.find_many(where={"isActive": True}, order={"name": "asc"}))


async def get_available_machines() -> list:
    return await _get_cached("machines", lambda: db.machine.find_many(where={"isAvailable": True}))


async def get_active_processes() -> list:
    return await _get_cached("processes", lambda: db.process.find_many(where={"isActive": True}))


async def get_active_precision_options() -> list:
    return await _get_cached("precision_options", lambda: db.precisionoption.find_many(where={"isActive": True}))


async def get_active_infill_options() -> list:
    return await _get_cached("infill_options", lambda: db.infilloption.find_many(where={"isActive": True}))


async def get_active_machine_materials() -> list:
    return await _get_cached("machine_materials", lambda: db.machinematerial.find_many(where={"isActive": True}))


async def get_active_parameter_sets() -> list:
    return await _get_cached("parameter_sets", lambda: db.parameterset.find_many(where={"isActive": True}))


def invalidate(key: str | None = None) -> None:
    """Called by admin/internal CRUD routes after any write to the
    corresponding table. Pass a specific key ("materials"/"machines"/etc.)
    to invalidate just that table's cache, or omit to clear everything."""
    keys = [key] if key else list(_cache.keys())
    for k in keys:
        _cache[k] = {"data": None, "fetched_at": 0.0}
