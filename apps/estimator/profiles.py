"""
`GET /estimator/profiles` — contract §7.

"Returns the printer, quality and material profile keys that actually
resolve, for both tiers. The admin machine/material forms are validated
dropdowns backed by this — it is what makes it impossible to save a
configuration the engines cannot run (audit P1-2)."

The keys come from the same on-disk records `apps/slicer-service` reads —
the FC-1 machine-class seeds under `resources/machine_classes/<class>/<tier>.json`
and the `.xml.fdm_material` library — rather than from a hardcoded list,
because a hardcoded list is exactly how a dropdown starts offering something
the engine cannot run.

Resolution order for the resources directory:

  1. `ESTIMATOR_RESOURCES_DIR` (what the container sets)
  2. `./resources` next to this file (if someone vendors a copy)
  3. `../slicer-service/resources` (the dev checkout — one repo, two apps)

Nothing here is used by `/estimate` itself: the estimate is stateless and
takes its `machine`/`material` blocks from the request (contract §2 /
`ESTIMATION-ENGINE.md` §2's design notes). These are catalogue reads only.
"""

from __future__ import annotations

import os
import re
from functools import lru_cache

_HERE = os.path.dirname(os.path.abspath(__file__))


def resources_dir() -> str:
    env = os.environ.get("ESTIMATOR_RESOURCES_DIR")
    if env and os.path.isdir(env):
        return env
    local = os.path.join(_HERE, "resources")
    if os.path.isdir(local):
        return local
    sibling = os.path.abspath(os.path.join(_HERE, "..", "slicer-service", "resources"))
    return sibling


def _listdir(path: str) -> list[str]:
    try:
        return sorted(os.listdir(path))
    except OSError:
        return []


@lru_cache(maxsize=1)
def machine_class_keys() -> tuple[tuple[str, ...], tuple[str, ...]]:
    """(machine class keys, quality tier keys) from the FC-1 seed tree."""
    root = os.path.join(resources_dir(), "machine_classes")
    classes: list[str] = []
    tiers: set[str] = set()
    for name in _listdir(root):
        d = os.path.join(root, name)
        if not os.path.isdir(d):
            continue
        tier_files = [f for f in _listdir(d) if f.endswith(".json")]
        if not tier_files:
            continue
        classes.append(name)
        for f in tier_files:
            tiers.add(f[: -len(".json")])
    return tuple(classes), tuple(sorted(tiers))


@lru_cache(maxsize=1)
def material_keys() -> tuple[str, ...]:
    """
    Normalised keys from the `.xml.fdm_material` library, matching
    `apps/slicer-service/materials.py`'s own lookup shape: a file named
    `fracktal_cf-nylon_175.xml.fdm_material` resolves for the key
    `cf-nylon`.
    """
    root = os.path.join(resources_dir(), "materials")
    keys: set[str] = set()
    for dirpath, _dirnames, filenames in os.walk(root):
        for f in filenames:
            if not f.endswith(".xml.fdm_material"):
                continue
            stem = f[: -len(".xml.fdm_material")]
            stem = re.sub(r"^(fracktal|generic|ultimaker)_", "", stem, flags=re.I)
            stem = re.sub(r"_\d{3}$", "", stem)  # filament diameter suffix (175/285)
            if stem:
                keys.add(stem.lower())
    return tuple(sorted(keys))


@lru_cache(maxsize=1)
def quality_profile_keys() -> tuple[str, ...]:
    """Quality profile names the slicer would resolve, read from its
    `resources/quality` tree when present."""
    root = os.path.join(resources_dir(), "quality")
    keys = [
        os.path.splitext(f)[0]
        for f in _listdir(root)
        if f.endswith((".cfg", ".inst.cfg", ".json"))
    ]
    if keys:
        return tuple(sorted(set(keys)))
    # Fall back to the machine-class tiers, which is what FC-1 made the real
    # quality axis.
    return machine_class_keys()[1]


def reset_cache() -> None:
    machine_class_keys.cache_clear()
    material_keys.cache_clear()
    quality_profile_keys.cache_clear()
