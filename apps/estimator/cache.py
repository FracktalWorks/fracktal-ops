"""
Result cache — contract §3.1.

    key = geometryHash + scale + orientation + all parameters + machine profile
        + material key + mode + backend/source + engineVersion

Two rules from the contract that are easy to get wrong and are therefore
enforced here rather than left to the caller:

  - **The key is the FULL tuple, not just the geometry** (G-20). Caching on
    `geometryHash` alone serves the 20 %-infill answer to an 80 %-infill
    request, which is the same class of bug as CuraEngine silently ignoring
    a setting.
  - **An `engineVersion` bump invalidates.** "A fixed bug must never keep
    serving its old answer from cache." `ENGINE_VERSION` is part of the key,
    so bumping it is sufficient — nothing has to be flushed.

**One addition to §3.1, flagged rather than made silently:** the calibration
block is part of the key here, and the contract's list does not mention it.
It has to be. `T_final = a*T_model + b` is applied before the response is
built, so two requests that differ only in their coefficients have different
answers; keying without it means the first caller's coefficients are served
to the second — and that the moment a pair crosses the 20-sample threshold,
every cached line silently keeps the uncalibrated number. That is the same
failure §3.1's own `engineVersion` rule exists to prevent, so it is treated
the same way. `contracts/estimate.md` §3.1 should pick this up.

Shape follows `apps/dfm/analysis_cache.py`: in-memory, TTL- and size-bounded,
LRU eviction. A process-local cache is the right scope — entries are pure
functions of their key, so two instances disagreeing is impossible, only
wasteful.
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
from collections import OrderedDict
from typing import Any, Optional

DEFAULT_TTL_SECONDS = 3600
DEFAULT_MAX_ENTRIES = 256


def cache_key(
    *,
    geometry_hash: str,
    scale: dict,
    orientation: dict,
    parameters: dict,
    machine: dict,
    material_key: str,
    process: str,
    mode: str,
    backend: str,
    engine_version: str,
    calibration: Optional[dict] = None,
    material_params: Optional[dict] = None,
) -> str:
    """Hash of the full contract §3.1 tuple, order-insensitive within each
    block (`sort_keys`) so two equivalent requests share an entry."""
    payload = json.dumps(
        {
            "g": geometry_hash,
            "scale": scale,
            "orientation": orientation,
            "parameters": parameters,
            "machine": machine,
            "material": material_key,
            # mass = volume x density x (1 + waste): two requests that differ only in
            # these must not share an entry (contract §3.1 "full tuple").
            "materialParams": material_params,
            "process": process,
            "mode": mode,
            "backend": backend,
            "engine": engine_version,
            "calibration": calibration,
        },
        sort_keys=True,
        default=str,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class ResultCache:
    def __init__(
        self,
        ttl_seconds: int = DEFAULT_TTL_SECONDS,
        max_entries: int = DEFAULT_MAX_ENTRIES,
    ):
        self.ttl = ttl_seconds
        self.max_entries = max_entries
        self._data: "OrderedDict[str, tuple[float, Any]]" = OrderedDict()
        self._lock = threading.Lock()
        self.hits = 0
        self.misses = 0

    def get(self, key: str) -> Optional[Any]:
        now = time.time()
        with self._lock:
            entry = self._data.get(key)
            if entry is None:
                self.misses += 1
                return None
            stored_at, value = entry
            if self.ttl and now - stored_at > self.ttl:
                del self._data[key]
                self.misses += 1
                return None
            self._data.move_to_end(key)
            self.hits += 1
            return value

    def put(self, key: str, value: Any) -> None:
        with self._lock:
            self._data[key] = (time.time(), value)
            self._data.move_to_end(key)
            while len(self._data) > self.max_entries:
                self._data.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._data.clear()
            self.hits = 0
            self.misses = 0

    def stats(self) -> dict:
        with self._lock:
            return {
                "entries": len(self._data),
                "maxEntries": self.max_entries,
                "ttlSeconds": self.ttl,
                "hits": self.hits,
                "misses": self.misses,
            }
