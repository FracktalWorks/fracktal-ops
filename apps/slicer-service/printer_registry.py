"""
Printer registry
================
Scans profiles/definitions/ at import time, classifies every .def.json as
either a non-selectable *base* (abstract parent, stock Cura root, or known
orphan) or a concrete, orderable machine — and exposes a clean lookup
function for the rest of the application.

Classification rules (applied in order):
  1. Filename starts with "base_"              → excluded (abstract parent)
  2. Filename in EXCLUDED_IDS                   → excluded (stock Cura root
     or known non-machine file)
  3. Everything else                            → concrete machine

Startup validation:
  - Every file's "inherits" target must resolve to another file in the same
    directory.  A broken chain raises RuntimeError immediately so the service
    never starts with a known-bad definition set.
"""

import json
import logging
import os
from pathlib import Path
from fastapi import HTTPException

logger = logging.getLogger("uvicorn")

# ── Paths ────────────────────────────────────────────────────────────────────
_PROFILES_DIR = os.environ.get(
    "PROFILES_DIR", os.path.join(os.path.dirname(os.path.abspath(__file__)), "profiles")
)
DEFINITIONS_DIR = os.path.join(_PROFILES_DIR, "definitions")

# ── Denylist / prefix rules ─────────────────────────────────────────────────
# Files that are never selectable machines, regardless of inheritance.
EXCLUDED_IDS: frozenset[str] = frozenset({
    "fdmprinter",
    "fdmextruder",
    "penrose_pellet_quality",      # orphan quality-profile in wrong folder
})

EXCLUDED_PREFIXES: tuple[str, ...] = ("base_",)


def _is_base(stem: str) -> bool:
    """Return True if *stem* should be excluded from the printer registry."""
    if stem in EXCLUDED_IDS:
        return True
    return any(stem.startswith(prefix) for prefix in EXCLUDED_PREFIXES)


# ── Registry builder ────────────────────────────────────────────────────────

def _build_registry() -> dict[str, str]:
    """
    Scan every .def.json in DEFINITIONS_DIR and return a mapping of
    ``printer_id -> absolute path`` for all *concrete* machines.

    Raises RuntimeError if any file's ``"inherits"`` target cannot be
    resolved to another file in the directory — this catches broken
    chains at startup rather than mid-slice.
    """
    defs_path = Path(DEFINITIONS_DIR)
    if not defs_path.is_dir():
        raise RuntimeError(
            f"Definitions directory not found: {DEFINITIONS_DIR}\n"
            f"Set PROFILES_DIR or ensure profiles/definitions/ exists."
        )

    # First pass: collect all stems present in the folder.
    all_stems: dict[str, Path] = {}
    for fp in sorted(defs_path.glob("*.def.json")):
        stem = fp.name.removesuffix(".def.json")
        all_stems[stem] = fp

    # Second pass: validate every file's "inherits" target.
    for stem, fp in all_stems.items():
        try:
            with open(fp, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (json.JSONDecodeError, OSError) as exc:
            raise RuntimeError(
                f"Failed to parse {fp.name}: {exc}"
            ) from exc

        inherits = data.get("inherits")
        if inherits and inherits not in all_stems:
            raise RuntimeError(
                f"Broken inheritance chain: {fp.name} inherits '{inherits}' "
                f"but no file '{inherits}.def.json' exists in {DEFINITIONS_DIR}"
            )

    # Third pass: build the registry (bases excluded).
    registry: dict[str, str] = {}
    for stem, fp in all_stems.items():
        if _is_base(stem):
            logger.info("printer_registry: excluded %-40s (base/non-machine)", fp.name)
            continue
        registry[stem] = str(fp)
        logger.info("printer_registry: registered %-40s → %s", stem, fp.name)

    if not registry:
        raise RuntimeError(
            "Printer registry is empty — no concrete machines found in "
            f"{DEFINITIONS_DIR}. Check the denylist/prefix rules."
        )

    return registry


# Built once at import time — the rest of the app reads it as a constant.
PRINTER_REGISTRY: dict[str, str] = _build_registry()


# ── Public lookup ────────────────────────────────────────────────────────────

def get_printer_definition_path(printer_id: str) -> str:
    """
    Resolve a printer_id to the absolute path of its .def.json.

    Raises:
        HTTPException(404) with a descriptive message when the id is unknown,
        including a hint when the caller accidentally passes a base definition
        name like "fdmprinter" or "base_fracktal_printer".
    """
    path = PRINTER_REGISTRY.get(printer_id)
    if path is not None:
        return path

    # Build a helpful error.
    known = ", ".join(sorted(PRINTER_REGISTRY))
    if _is_base(printer_id):
        detail = (
            f"'{printer_id}' is a base/internal definition and cannot be "
            f"used as a printer_id.  Selectable machines: [{known}]"
        )
    else:
        detail = (
            f"Unknown printer_id '{printer_id}'.  "
            f"Selectable machines: [{known}]"
        )
    raise HTTPException(status_code=404, detail=detail)


# ── Utility: resolve full inheritance chain ──────────────────────────────────

def resolve_inheritance_chain(stem: str) -> list[str]:
    """
    Walk the "inherits" keys from *stem* all the way to the root (a file
    with no "inherits" key — typically fdmprinter).  Returns a list of stems
    starting with *stem* itself, e.g.::

        ["julia_200", "base_fracktal_printer", "fdmprinter"]
    """
    defs_path = Path(DEFINITIONS_DIR)
    chain: list[str] = []
    visited: set[str] = set()
    current = stem

    while current:
        if current in visited:
            raise RuntimeError(
                f"Circular inheritance detected: {' -> '.join(chain)} -> {current}"
            )
        visited.add(current)
        chain.append(current)

        fp = defs_path / f"{current}.def.json"
        if not fp.exists():
            raise RuntimeError(
                f"Broken chain while resolving '{stem}': "
                f"'{current}.def.json' not found in {DEFINITIONS_DIR}"
            )
        with open(fp, "r", encoding="utf-8") as f:
            data = json.load(f)
        current = data.get("inherits") or None

    return chain
