"""
Cura .def.json Inheritance Resolver & Flattener
================================================
Resolves the full inheritance chain of Cura definition files, flattens all
nested settings into a single self-contained .def.json, and writes it to a
temporary file for headless CuraEngine execution.

Problem: CuraEngine's C++ loader sometimes drops deeply inherited settings
(e.g. roofing_layer_count) when running headless with a nested
CURA_ENGINE_SEARCH_PATH.  The Cura GUI works around this by building an
in-memory settings registry; this module replicates that resolution in Python.

Algorithm:
  1. Walk the ``inherits`` chain from child → base (e.g.
     julia_200 → base_fracktal_printer → fdmprinter).
  2. At each level, extract settings from two possible formats:
     a. Deeply nested ``settings → category → children → setting`` (base files)
     b. Flat ``overrides`` dict (child files)
  3. Merge using ``collections.ChainMap`` — child values override parents.
  4. Reconstruct valid Cura JSON with the original category nesting.
  5. Write to a temp file with **no** ``inherits`` key so CuraEngine never
     attempts upstream resolution.

Two independent runs are always performed: one for the printer definition chain
and one for each extruder definition chain.  Printer and extruder settings are
never mixed.
"""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import os
import tempfile
from collections import ChainMap
from functools import lru_cache
from typing import Any

logger = logging.getLogger("uvicorn")

# ---------------------------------------------------------------------------
# Critical settings that CuraEngine needs to have a resolvable value.
# A warning is emitted when any of these are completely absent after full
# chain resolution.
# ---------------------------------------------------------------------------
_MACHINE_CRITICAL_SETTINGS: frozenset[str] = frozenset({
    "roofing_layer_count",
    "top_layers",
    "bottom_layers",
    "wall_line_count",
    "infill_line_distance",
    "speed_print",
    "material_print_temperature",
    "material_bed_temperature",
    "layer_height",
    "layer_height_0",
    "machine_nozzle_size",
    "line_width",
    "infill_sparse_density",
    "wall_thickness",
    "top_bottom_thickness",
    "retraction_amount",
    "retraction_speed",
})

_EXTRUDER_CRITICAL_SETTINGS: frozenset[str] = frozenset({
    "extruder_nr",
    "material_diameter",
})


# ---------------------------------------------------------------------------
# Search-path helpers
# ---------------------------------------------------------------------------

def _base_resources_dir() -> str:
    """Locate the slicer-service resources directory."""
    current_dir = os.path.dirname(os.path.abspath(__file__))
    local = os.path.join(current_dir, "resources")
    if os.path.isdir(local):
        return local
    container = "/app/resources"
    if os.path.isdir(container):
        return container
    return local


def _build_search_dirs() -> list[str]:
    """
    Assemble the ordered list of directories in which ``inherits`` names are
    resolved to actual ``.def.json`` files.

    Sources:
      1. ``CURA_ENGINE_SEARCH_PATH`` environment variable (colon-separated).
      2. Hard-coded fallbacks covering all known definition locations.
    """
    dirs: list[str] = []
    env_paths = os.environ.get("CURA_ENGINE_SEARCH_PATH", "")
    if env_paths:
        dirs.extend(p.strip() for p in env_paths.split(":") if p.strip())

    res = _base_resources_dir()
    fallbacks = [
        os.path.join(res, "process", "FDM"),
        os.path.join(res, "base-configs", "Definitions"),
        os.path.join(res, "profiles", "Extruders"),
        os.path.join(res, "profiles", "Julia", "Definition"),
        os.path.join(res, "profiles", "Dragon", "Definition"),
        os.path.join(res, "profiles", "Twin-Dragon", "Definition"),
        os.path.join(res, "profiles", "Snowflake", "Definition"),
        os.path.join(res, "profiles", "Volterra", "Definition"),
    ]
    for fb in fallbacks:
        if fb not in dirs and os.path.isdir(fb):
            dirs.append(fb)
    return dirs


# Module-level search dirs — computed once on import.
_SEARCH_DIRS: list[str] = _build_search_dirs()


def _resolve_file(inherits_name: str) -> str:
    """
    Resolve a bare ``inherits`` value (e.g. ``"fdmprinter"``) to the absolute
    path of its ``.def.json`` file by scanning ``_SEARCH_DIRS``.

    Raises ``FileNotFoundError`` if no matching file is found in any directory.
    """
    target = f"{inherits_name}.def.json"
    for d in _SEARCH_DIRS:
        candidate = os.path.join(d, target)
        if os.path.isfile(candidate):
            return os.path.abspath(candidate)
    raise FileNotFoundError(
        f"Cannot resolve inherits '{inherits_name}': "
        f"'{target}' not found in search dirs: {_SEARCH_DIRS}"
    )


# ---------------------------------------------------------------------------
# Settings extraction & Deep Merging
# ---------------------------------------------------------------------------

def _flatten_nested_settings(node: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """
    Recursively flatten the deeply nested Cura ``settings`` tree into a flat
    ``{setting_key: {prop: val, ...}}`` dictionary.
    """
    flat: dict[str, dict[str, Any]] = {}
    for key, value in node.items():
        if not isinstance(value, dict):
            continue
        children = value.get("children")
        if children and isinstance(children, dict):
            flat.update(_flatten_nested_settings(children))
        setting_type = value.get("type")
        if setting_type == "category":
            continue
        props = {k: v for k, v in value.items() if k != "children"}
        if props:
            flat[key] = props
    return flat


def _extract_overrides(overrides: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """
    Extract the flat ``overrides`` dict used by child ``.def.json`` files.
    """
    flat: dict[str, dict[str, Any]] = {}
    for key, value in overrides.items():
        if isinstance(value, dict):
            flat[key] = value
    return flat


@lru_cache(maxsize=8)
def _load_and_parse_json(file_path: str) -> dict[str, Any]:
    """Load and parse a ``.def.json`` file with LRU caching."""
    with open(file_path, "r", encoding="utf-8") as f:
        return json.load(f)


def _collect_chain(file_path: str, _visited: set[str] | None = None) -> list[dict[str, dict[str, Any]]]:
    """
    Walk the ``inherits`` chain starting from *file_path* and collect a list
    of flat settings dictionaries, ordered **child-first → root-last**.
    """
    if _visited is None:
        _visited = set()

    abs_path = os.path.abspath(file_path)
    if abs_path in _visited:
        raise ValueError(f"Circular inheritance detected: {abs_path}")
    _visited.add(abs_path)

    data = _load_and_parse_json(abs_path)
    this_level: dict[str, dict[str, Any]] = {}

    settings_tree = data.get("settings")
    if settings_tree and isinstance(settings_tree, dict):
        this_level.update(_flatten_nested_settings(settings_tree))

    overrides = data.get("overrides")
    if overrides and isinstance(overrides, dict):
        override_flat = _extract_overrides(overrides)
        for key, props in override_flat.items():
            if key in this_level:
                merged = dict(this_level[key])
                merged.update(props)
                this_level[key] = merged
            else:
                this_level[key] = props

    chain: list[dict[str, dict[str, Any]]] = [this_level]

    inherits = data.get("inherits")
    if inherits and isinstance(inherits, str):
        parent_path = _resolve_file(inherits)
        chain.extend(_collect_chain(parent_path, _visited))

    return chain


def _deep_merge_settings(chain: list[dict[str, dict[str, Any]]]) -> dict[str, dict[str, Any]]:
    """
    Deep-merge setting properties across the inheritance chain from root/base (last)
    to child (first). Child property definitions override parent properties.

    Also converts concrete primitive 'value' expressions into 'default_value'
    so headless CuraEngine never encounters missing default_value warnings/errors.
    """
    result: dict[str, dict[str, Any]] = {}
    for layer in reversed(chain):
        for k, v in layer.items():
            if k not in result:
                result[k] = dict(v)
            else:
                result[k].update(v)

            cur = result[k]
            if "value" in cur:
                val = cur["value"]
                if isinstance(val, (int, float, bool)):
                    cur["default_value"] = val
                    del cur["value"]
                elif isinstance(val, str):
                    try:
                        if val.isdigit():
                            cur["default_value"] = int(val)
                            del cur["value"]
                        elif val.replace(".", "", 1).isdigit() and val.count(".") <= 1:
                            cur["default_value"] = float(val)
                            del cur["value"]
                        elif val.lower() in ("true", "false"):
                            cur["default_value"] = (val.lower() == "true")
                            del cur["value"]
                    except Exception:
                        pass
                # Ensure default_value exists if still not set
                if "default_value" not in cur and "value" in cur and isinstance(cur["value"], (int, float, bool)):
                    cur["default_value"] = cur["value"]
    return result


import re
from datetime import datetime

def _sanitize_gcode_template(
    gcode_str: str,
    nozzle_size: float = 0.4,
    machine_name: str = "3D Printer",
) -> str:
    """
    Pre-render template tokens in start/end gcode that headless CuraEngine cannot
    evaluate in C++ (such as date/time tokens or out-of-bounds extruder expressions).
    """
    if not isinstance(gcode_str, str) or not gcode_str:
        return gcode_str

    now = datetime.now()
    gcode_str = gcode_str.replace("{day}", now.strftime("%a"))
    gcode_str = gcode_str.replace("{date}", now.strftime("%d-%m-%Y"))
    gcode_str = gcode_str.replace("{time}", now.strftime("%H:%M:%S"))
    gcode_str = gcode_str.replace("{machine_name}", machine_name)

    # Substitute negative/invalid extruder index expressions like {str(extruderValue(-1, 'machine_nozzle_size'))}
    gcode_str = re.sub(
        r"\{str\(extruderValue\(-1,\s*[\x27\x22]machine_nozzle_size[\x27\x22]\)\)\}",
        str(nozzle_size),
        gcode_str,
    )
    gcode_str = re.sub(
        r"\{extruderValue\(-1,\s*[\x27\x22]machine_nozzle_size[\x27\x22]\)\}",
        str(nozzle_size),
        gcode_str,
    )
    return gcode_str


# ---------------------------------------------------------------------------
# Audit
# ---------------------------------------------------------------------------

def _audit_settings(merged: dict[str, dict[str, Any]], base_file: str) -> None:
    """
    Verify that critical CuraEngine settings are present in the fully merged
    chain. Missing settings are logged as warnings.
    """
    critical = (
        _EXTRUDER_CRITICAL_SETTINGS
        if "extruder" in os.path.basename(base_file).lower()
        else _MACHINE_CRITICAL_SETTINGS
    )
    for key in sorted(critical):
        if key not in merged:
            logger.warning(
                "Unresolved setting after full inheritance search: %s", key
            )


# ---------------------------------------------------------------------------
# Category re-nesting
# ---------------------------------------------------------------------------

@lru_cache(maxsize=4)
def _load_category_skeleton(base_file: str) -> dict[str, Any]:
    """Load the category nesting skeleton from a base file."""
    data = _load_and_parse_json(base_file)
    return data.get("settings", {})


def _build_setting_to_category_map(
    skeleton: dict[str, Any], path: tuple[str, ...] = ()
) -> dict[str, tuple[str, ...]]:
    """Build a mapping of {setting_key: (category_path...)} from the skeleton."""
    mapping: dict[str, tuple[str, ...]] = {}
    for key, value in skeleton.items():
        if not isinstance(value, dict):
            continue
        current_path = path + (key,)
        children = value.get("children")
        if children and isinstance(children, dict):
            mapping.update(_build_setting_to_category_map(children, current_path))
        setting_type = value.get("type")
        if setting_type != "category":
            mapping[key] = path
    return mapping


def _reconstruct_nested_settings(
    flat_settings: dict[str, dict[str, Any]],
    base_skeleton_path: str,
) -> dict[str, Any]:
    """
    Reconstruct valid Cura nested ``settings`` structure from flat merged
    settings using the category skeleton from the base file.
    """
    skeleton = _load_category_skeleton(base_skeleton_path)
    result = copy.deepcopy(skeleton)
    cat_map = _build_setting_to_category_map(skeleton)

    def _ensure_path(tree: dict[str, Any], path: tuple[str, ...]) -> dict[str, Any]:
        node = tree
        for segment in path:
            if segment not in node:
                node[segment] = {"label": segment, "type": "category", "children": {}}
            entry = node[segment]
            if "children" not in entry:
                entry["children"] = {}
            node = entry["children"]
        return node

    def _inject_into_tree(
        tree: dict[str, Any],
        path: tuple[str, ...],
        key: str,
        props: dict[str, Any],
    ) -> None:
        target = _ensure_path(tree, path)
        if key in target:
            existing = target[key]
            for pk, pv in props.items():
                if pk != "children":
                    existing[pk] = pv
        else:
            target[key] = dict(props)

    for key, props in flat_settings.items():
        if key in cat_map:
            _inject_into_tree(result, cat_map[key], key, props)
        else:
            _inject_into_tree(result, ("command_line_settings",), key, props)

    return result


def _find_base_file(chain_files: list[str]) -> str:
    """Return the root base file for a chain."""
    return chain_files[-1] if chain_files else ""


def _collect_chain_files(file_path: str, _visited: set[str] | None = None) -> list[str]:
    """Return ordered list of absolute file paths, child-first → root-last."""
    if _visited is None:
        _visited = set()

    abs_path = os.path.abspath(file_path)
    if abs_path in _visited:
        return []
    _visited.add(abs_path)

    result = [abs_path]
    data = _load_and_parse_json(abs_path)
    inherits = data.get("inherits")
    if inherits and isinstance(inherits, str):
        parent_path = _resolve_file(inherits)
        result.extend(_collect_chain_files(parent_path, _visited))
    return result


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

@lru_cache(maxsize=64)
def _resolve_flattened_definition(
    start_def_path: str,
    printer_def_path: str | None,
    nozzle_size_mm: float,
    is_extruder: bool,
) -> tuple[dict[str, Any], dict[str, Any], str, int, int]:
    """
    Cached equivalent of material_quality.py's resolve_fracktal_material_quality
    fix, applied here to this module's own heaviest step (steps 1-6 of what
    used to be generate_flattened_file, below): full inheritance-chain
    collection + deep-merge + gcode-template sanitization + nested-settings
    reconstruction for one printer or extruder definition. This was
    previously redone from scratch on every single /analyze call even
    though every input is a static vendored file that never changes at
    runtime — only the raw per-file JSON parse was cached
    (_load_and_parse_json, maxsize=8), not this much heavier reconstruction
    built on top of it.

    Deliberately does NOT include the temp-file write (the old steps 7-9,
    still in generate_flattened_file below) -- each caller owns and deletes
    its own returned temp file path after use (see slicer.py's finally
    block, which unlinks generated.temp_files after every request), so
    caching that part would hand a second caller a path the first caller
    has already unlinked. Everything returned here is freshly built on
    every cache miss (nested_settings comes from
    _reconstruct_nested_settings's own copy.deepcopy of the skeleton) and
    never mutated again once returned, so sharing it across many callers on
    a cache hit is safe.

    One accepted side effect: machine_start_gcode/machine_end_gcode's
    {date}/{time} template tokens are resolved to wall-clock time INSIDE
    this cached function (via _sanitize_gcode_template), so a cache hit
    reuses whatever timestamp was current on the first call for a given
    key, not the literal instant of each later call. That's cosmetic text
    shown on a printer's own LCD, not a slicing input, so it's the same
    category of tradeoff material_quality.py's cache already accepts for
    the vendored files it reads.
    """
    chain = list(_collect_chain(start_def_path))

    # If extruder and printer_def_path is supplied, append printer chain behind extruder definitions.
    if is_extruder and printer_def_path and os.path.isfile(printer_def_path):
        chain.extend(_collect_chain(printer_def_path))

    flat_settings = _deep_merge_settings(chain)

    # Skeleton resolution: extruders use fdmprinter skeleton when backed by printer chain.
    fdmprinter_path = _resolve_file("fdmprinter")
    base_file = fdmprinter_path if (is_extruder and printer_def_path) else _find_base_file(_collect_chain_files(start_def_path))

    _audit_settings(flat_settings, base_file)

    original_data = _load_and_parse_json(start_def_path)
    # Falls back to the file's own basename rather than the caller's
    # `label` — label isn't part of this function's cache key (it doesn't
    # affect the resolved settings, only the temp filename and log text),
    # so it must not leak into cached content either.
    orig_name = original_data.get("name", os.path.basename(start_def_path))

    for gcode_key in ("machine_start_gcode", "machine_end_gcode"):
        if gcode_key in flat_settings:
            gcode_entry = flat_settings[gcode_key]
            raw_val = gcode_entry.get("default_value") or gcode_entry.get("value", "")
            if isinstance(raw_val, str):
                gcode_entry["default_value"] = _sanitize_gcode_template(
                    raw_val, nozzle_size=nozzle_size_mm, machine_name=orig_name
                )
                gcode_entry.pop("value", None)

    skeleton_to_use = fdmprinter_path if (is_extruder and printer_def_path) else base_file
    nested_settings = _reconstruct_nested_settings(flat_settings, skeleton_to_use)

    original_metadata = original_data.get("metadata", {})
    clean_metadata = {
        k: v for k, v in original_metadata.items()
        if k not in ("quality_definition",)
    }

    return nested_settings, clean_metadata, orig_name, len(flat_settings), len(chain)


def generate_flattened_file(
    start_def_path: str,
    label: str = "definition",
    printer_def_path: str | None = None,
    nozzle_size_mm: float = 0.4,
) -> str:
    """
    Resolve the full inheritance chain starting from *start_def_path*, flatten
    all settings with child-takes-precedence semantics, audit for missing
    critical settings, and write a self-contained temporary ``.def.json`` file.

    The resolution/merge itself is cached (see _resolve_flattened_definition
    above) — this function still writes a brand-new temp file on every call,
    since each caller owns and deletes its own copy.

    Args:
        start_def_path:   Absolute path to starting ``.def.json`` (printer or extruder).
        label:            Human-readable label for the generated file.
        printer_def_path: Optional path to printer definition (used when flattening extruders).
        nozzle_size_mm:   Nozzle size for start gcode template substitution.

    Returns:
        Absolute path to the generated temporary ``.def.json`` file, under
        the OS temp dir (``/tmp`` in the deployed Linux container).
    """
    if not os.path.isfile(start_def_path):
        raise FileNotFoundError(
            f"Starting definition file not found: {start_def_path}"
        )

    is_extruder = "extruder" in os.path.basename(start_def_path).lower() or (
        "extruder" in label.lower()
    )

    nested_settings, clean_metadata, orig_name, n_flat_settings, chain_depth = _resolve_flattened_definition(
        start_def_path=start_def_path,
        printer_def_path=printer_def_path,
        nozzle_size_mm=nozzle_size_mm,
        is_extruder=is_extruder,
    )

    # Build output document — NO "inherits" key
    output: dict[str, Any] = {
        "version": 2,
        "name": f"Flattened {orig_name}",
        "metadata": clean_metadata,
        "settings": nested_settings,
    }

    # Write to temp file — always a fresh file, never shared across callers.
    content = json.dumps(output, indent=2, ensure_ascii=False)
    path_hash = hashlib.md5(start_def_path.encode()).hexdigest()[:8]
    safe_label = label.replace(" ", "_").replace("/", "_")

    fd, tmp_path = tempfile.mkstemp(
        suffix=".def.json",
        prefix=f"temp_{safe_label}_{path_hash}_",
        dir=tempfile.gettempdir(),
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(content)
    except Exception:
        try:
            os.close(fd)
        except OSError:
            pass
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise

    logger.info(
        "Generated flattened definition: %s (%d settings, chain depth %d)",
        tmp_path, n_flat_settings, chain_depth,
    )
    return tmp_path
