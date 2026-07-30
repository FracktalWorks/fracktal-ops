#!/usr/bin/env python3
"""
validate_definitions.py
=======================
Startup self-test / stand-alone diagnostic for the printer definition set.

What it checks:
  1. Every concrete machine in PRINTER_REGISTRY has a fully resolvable
     inheritance chain ending at fdmprinter (the stock Cura root).
  2. Prints the resolved chain for every printer_id.
  3. Flags any .def.json in profiles/definitions/ that isn't reachable from
     the registry AND isn't a known base — these are orphaned / dead files.

Usage:
    python scripts/validate_definitions.py          (from apps/slicer-service/)
    python -m scripts.validate_definitions          (alternative)

Exit codes:
    0 — all checks passed
    1 — at least one warning or error
"""

import os
import sys

# Allow running from apps/slicer-service/ or from the repo root.
_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE_DIR = os.path.dirname(_HERE)  # apps/slicer-service/
if _SERVICE_DIR not in sys.path:
    sys.path.insert(0, _SERVICE_DIR)

from pathlib import Path
from printer_registry import (
    PRINTER_REGISTRY,
    DEFINITIONS_DIR,
    _is_base,
    resolve_inheritance_chain,
)

# ── ANSI colors (disabled when not a TTY) ────────────────────────────────────
_USE_COLOR = hasattr(sys.stdout, "isatty") and sys.stdout.isatty()

def _green(s: str) -> str:
    return f"\033[32m{s}\033[0m" if _USE_COLOR else s

def _yellow(s: str) -> str:
    return f"\033[33m{s}\033[0m" if _USE_COLOR else s

def _red(s: str) -> str:
    return f"\033[31m{s}\033[0m" if _USE_COLOR else s

def _bold(s: str) -> str:
    return f"\033[1m{s}\033[0m" if _USE_COLOR else s


# ── Main ─────────────────────────────────────────────────────────────────────

def main() -> int:
    warnings: list[str] = []
    errors: list[str] = []

    defs_path = Path(DEFINITIONS_DIR)
    all_def_files = {fp.name.removesuffix(".def.json") for fp in defs_path.glob("*.def.json")}

    # Track which stems are "accounted for" (either in the registry or a known base).
    accounted: set[str] = set()

    # ── 1. Validate inheritance chains for all registered printers ────────
    print(_bold("\n=== Printer Registry: Inheritance Chains ===\n"))

    for printer_id in sorted(PRINTER_REGISTRY):
        try:
            chain = resolve_inheritance_chain(printer_id)
        except RuntimeError as exc:
            errors.append(f"{printer_id}: {exc}")
            print(f"  {_red('ERROR')}  {printer_id}: {exc}")
            continue

        # Mark every stem in the chain as accounted for.
        accounted.update(chain)

        # Check that the chain ends at fdmprinter (the ultimate Cura root).
        if chain[-1] != "fdmprinter":
            msg = (
                f"{printer_id}: chain does NOT end at fdmprinter — "
                f"ends at '{chain[-1]}' instead"
            )
            warnings.append(msg)
            chain_str = " → ".join(chain)
            print(f"  {_yellow('WARN')}   {chain_str}")
        else:
            chain_str = " → ".join(chain)
            print(f"  {_green('OK')}     {chain_str}")

    # ── 2. Account for known bases ────────────────────────────────────────
    for stem in all_def_files:
        if _is_base(stem):
            accounted.add(stem)

    # ── 3. Flag orphaned / unaccounted files ──────────────────────────────
    orphans = sorted(all_def_files - accounted)
    if orphans:
        print(_bold("\n=== Orphaned / Unaccounted Files ===\n"))
        for stem in orphans:
            msg = f"{stem}.def.json is not in the registry and not a known base"
            warnings.append(msg)
            print(f"  {_yellow('WARN')}   {msg}")
    else:
        print(_bold("\n=== No Orphaned Files ==="))
        print(f"  {_green('OK')}     All files are accounted for.\n")

    # ── Summary ───────────────────────────────────────────────────────────
    print(_bold("\n=== Summary ===\n"))
    print(f"  Definitions directory : {DEFINITIONS_DIR}")
    print(f"  Total .def.json files : {len(all_def_files)}")
    print(f"  Registered machines   : {len(PRINTER_REGISTRY)}")
    print(f"  Excluded bases        : {len(all_def_files) - len(PRINTER_REGISTRY) - len(orphans)}")
    print(f"  Orphaned files        : {len(orphans)}")
    print(f"  Errors                : {len(errors)}")
    print(f"  Warnings              : {len(warnings)}")
    print()

    if errors:
        print(_red("FAILED — see errors above.\n"))
        return 1
    if warnings:
        print(_yellow("PASSED with warnings — review the items above.\n"))
        return 1
    print(_green("ALL CHECKS PASSED.\n"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
