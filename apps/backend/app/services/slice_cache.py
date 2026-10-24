"""Reuse a CuraEngine slice for the same file and the same settings.

A slice takes from a second to three minutes of slicer CPU, and its result is
fully determined by the file's bytes, the settings sent to the slicer and the
slicer's own version. So it is stored once (slice_cache table) and served for
every identical request: a reused slice is still a real slice, never an
estimate.

Used by /pricing/calculate and /api/slicer/analyze. Pricing used to slice
every Calculate afresh, so a customer re-pricing a large part waited the full
slice again (found 2026-10-24).

Why the database and not process memory: a hit has to survive Cloud Run
scaling to zero and be shared by every instance, and a miss costs minutes.
Process memory loses everything on each cold start and keeps a separate copy
per instance. A row is a few hundred bytes; the lookup is one indexed read.

Two more things live here (2026-10-24):
- single_flight: identical requests that arrive while a slice is running
  wait for that slice instead of starting their own. Per instance only;
  two instances can still slice the same part once each.
- prune_if_due: rows nobody has used for SLICE_CACHE_KEEP_DAYS are deleted,
  at most once a day per instance. Old slicer versions' rows stop being
  used, so they age out the same way. Deleting a row only costs a re-slice.
"""

import asyncio
import hashlib
import json
import logging
import os
import time
import typing
from datetime import datetime, timedelta, timezone

from prisma import Json, types

from app.api.core.db import db

logger = logging.getLogger("uvicorn")

# Part of every key. BUMP THIS whenever slicer-service's output for the same
# input changes (machine-class settings / CLI scoping in cura_command.py, mesh
# grounding, material handling, ...): old rows are then simply never hit
# again. Without it a slicer change left every cached slice serving the OLD
# numbers while the same part uploaded fresh got the new ones (issue #246).
# Overridable per environment for an emergency invalidation.
#
# DEPLOY ORDER MATTERS: redeploy slicer-service FIRST, then ship the backend
# that carries the new version; the other way round, the new backend fills
# the cache under the NEW key with the OLD slicer's output.
#   fc1-v2 = FC-1 machine-class settings (#228/#243) + mesh grounding (#255)
SLICER_CACHE_VERSION = os.environ.get("SLICER_CACHE_VERSION", "fc1-v2")

# Longer than any quote stays open (30 days) or file stays stored (35 days),
# so a part being worked on never loses its slice.
SLICE_CACHE_KEEP_DAYS = int(os.environ.get("SLICE_CACHE_KEEP_DAYS", "90"))
PRUNE_EVERY_S = 24 * 3600


def file_hash(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def build_slice_cache_key(file_hash: str, config_json_str: str) -> str:
    """sha256 of slicer version + file hash + canonical config JSON."""
    raw = f"{SLICER_CACHE_VERSION}|{file_hash}|{config_json_str}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def key_for(content_hash: str, slicer_params: typing.Mapping[str, typing.Any]) -> str:
    """The key for exactly these slicer form parameters (canonical JSON)."""
    return build_slice_cache_key(content_hash, json.dumps(dict(slicer_params), sort_keys=True))


async def lookup(cache_key: str) -> typing.Optional[dict]:
    """The cached slice in slicer-service's own AnalyzeResponse shape
    ({geometry, slicer}), or None. Best effort: if the cache can't be read,
    the caller slices as if it were a miss, never fails."""
    try:
        cached = await db.slicecache.find_unique(where={"cacheKey": cache_key})
    except Exception as e:
        logger.error(f"Slice cache read failed, slicing instead: {e}")
        return None
    if not cached:
        return None
    try:
        await db.slicecache.update(where={"id": cached.id}, data={"hitCount": {"increment": 1}})
    except Exception as e:
        logger.error(f"Failed to update slice cache hit count: {e}")
    return {
        "geometry": {
            "volumeMm3": cached.volumeMm3,
            "surfaceAreaMm2": cached.surfaceAreaMm2,
            "boundingBox": [cached.boundingBoxX, cached.boundingBoxY, cached.boundingBoxZ],
            "triangleCount": cached.triangleCount,
            "isManifold": cached.isManifold,
        },
        "slicer": {
            "printTimeSeconds": cached.printTimeSeconds,
            "filamentGrams": cached.filamentGrams,
            "filamentMeters": cached.filamentMeters,
            "filamentVolumeMm3": cached.filamentVolumeMm3,
            # slicer-service sets filamentGrams = massGrams (geometry.py).
            "massGrams": cached.filamentGrams,
            "layers": cached.layers,
            "supportVolumeMm3": cached.supportVolumeMm3,
            "infillVolumeMm3": cached.infillVolumeMm3,
            "shellVolumeMm3": cached.shellVolumeMm3,
            "wallTimeS": cached.wallTimeS,
            "infillTimeS": cached.infillTimeS,
            "supportTimeS": cached.supportTimeS,
            "skirtTimeS": cached.skirtTimeS,
        },
    }


async def store(cache_key: str, content_hash: str, slicer_params: typing.Mapping[str, typing.Any], result: dict) -> None:
    """Save a successful slice. Best effort: a failed write (including two
    identical requests racing on the unique key) never fails the request.
    The caller must not pass a malformed result (no geometry and no slicer)."""
    geometry = result.get("geometry") or {}
    stats = result.get("slicer") or {}
    try:
        bounding_box = geometry.get("boundingBox") or [None, None, None]
        data: types.SliceCacheCreateInput = {
            "cacheKey": cache_key,
            "fileHash": content_hash,
            "configJson": Json(dict(slicer_params)),
            "volumeMm3": geometry.get("volumeMm3"),
            "surfaceAreaMm2": geometry.get("surfaceAreaMm2"),
            "boundingBoxX": bounding_box[0] if len(bounding_box) > 0 else None,
            "boundingBoxY": bounding_box[1] if len(bounding_box) > 1 else None,
            "boundingBoxZ": bounding_box[2] if len(bounding_box) > 2 else None,
            "triangleCount": geometry.get("triangleCount"),
            "isManifold": geometry.get("isManifold"),
            "printTimeSeconds": stats.get("printTimeSeconds", 0.0),
            "filamentGrams": stats.get("filamentGrams", 0.0),
            "filamentMeters": stats.get("filamentMeters", 0.0),
            "filamentVolumeMm3": stats.get("filamentVolumeMm3", 0.0),
            "layers": stats.get("layers", 0),
            "supportVolumeMm3": stats.get("supportVolumeMm3", 0.0),
            "infillVolumeMm3": stats.get("infillVolumeMm3", 0.0),
            "shellVolumeMm3": stats.get("shellVolumeMm3", 0.0),
            "wallTimeS": stats.get("wallTimeS", 0.0),
            "infillTimeS": stats.get("infillTimeS", 0.0),
            "supportTimeS": stats.get("supportTimeS", 0.0),
            "skirtTimeS": stats.get("skirtTimeS", 0.0),
        }
        await db.slicecache.create(data=data)
    except Exception as e:
        logger.error(f"Failed to save slice result to cache: {e}")
    # After a real slice: rare, and the request already waited seconds.
    await prune_if_due()


_in_flight: dict = {}


async def single_flight(cache_key: str, make: typing.Callable[[], typing.Awaitable[dict]]) -> dict:
    """Run make() once for every caller asking for cache_key at the same
    time on this instance; each gets its result or its exception.

    The shared run is shielded: a caller that disconnects (closed tab,
    client timeout) doesn't cancel the slice the others are waiting on, and
    the finished slice is still stored for the customer's retry."""
    task = _in_flight.get(cache_key)
    if task is None or task.get_loop() is not asyncio.get_running_loop():
        task = asyncio.ensure_future(make())
        _in_flight[cache_key] = task
        task.add_done_callback(lambda t: _finished(cache_key, t))
    return await asyncio.shield(task)


def _finished(cache_key: str, task: asyncio.Future) -> None:
    if _in_flight.get(cache_key) is task:
        del _in_flight[cache_key]
    if not task.cancelled():
        task.exception()  # retrieved: no "never retrieved" warning if every caller left


_last_prune: typing.Optional[float] = None


async def prune_if_due() -> None:
    """Delete rows unused for SLICE_CACHE_KEEP_DAYS, at most once a day per
    instance (an instance's first call always runs). Best effort.
    lastAccessedAt is refreshed on every hit (lookup's hitCount update)."""
    global _last_prune
    now = time.monotonic()
    if _last_prune is not None and now - _last_prune < PRUNE_EVERY_S:
        return
    _last_prune = now  # also on failure: a broken delete isn't retried on every slice
    cutoff = datetime.now(timezone.utc) - timedelta(days=SLICE_CACHE_KEEP_DAYS)
    try:
        deleted = await db.slicecache.delete_many(where={"lastAccessedAt": {"lt": cutoff}})
    except Exception as e:
        logger.error(f"Slice cache cleanup failed: {e}")
        return
    if deleted:
        logger.info(f"Slice cache cleanup: deleted {deleted} row(s) unused for {SLICE_CACHE_KEEP_DAYS} days")
