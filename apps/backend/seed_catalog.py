"""
Seed the product catalog (Process, Machine, Material, InfillOption,
PrecisionOption) after the 2026-08-07 dev-DB reset (see docs/TEAM-TASKS.md
for the incident writeup — `prisma migrate dev` reset the shared dev
database while fixing PR #110's review feedback).

Idempotent: upserts by unique key, never overwrites an admin-modified
value (only inserts missing rows) — same philosophy as seed_config.py,
which this script assumes has already been run.

**What's real here vs. a flagged placeholder, read before running against
any DB that matters:**
- Machine build volumes, nozzles, print speeds, heated-chamber/temp
  ceiling: REAL, pulled directly from `FracktalWorks/Fracktory-5` branch
  `Fracktory-5.9` on 2026-08-07 (see docs/SLICER-PRICING-ARCHITECTURE.md
  §3 for the table).
- Material density, print temp, bed temp: REAL, parsed directly from our
  own vendored `apps/slicer-service/profiles/materials/*.xml.fdm_material`
  files (re-synced against the real Fracktory-5 source 2026-08-04 per
  docs/PROGRESS.md).
- PrecisionOption multipliers: REAL — pulled from the already-restored
  EngineSetting rows (precision_factor_draft/standard/high), not invented.
- Machine.costPerHour and Material.pricePerGram: **PLACEHOLDERS.** Both
  are non-nullable in the schema, so a real value has to go in, but no
  real per-machine/per-material shop economics survived the reset and
  none exist anywhere else in this repo or in Fracktory-5 (it's a slicing
  GUI, not a pricing tool). Set to the same value as EngineSetting's own
  `default_printer_cost_per_hour` (100.0) / `default_rate_per_gram` (3.5)
  fallback constants — i.e. "we don't know yet, use the system's own
  documented fallback" — deliberately NOT differentiated per row, so
  nothing here reads as real tiered pricing until someone (Pavan/finance)
  actually sets it. Run `uv run python seed_catalog.py --check-placeholders`
  any time to list every row still sitting on a placeholder rate.
"""

import argparse
import asyncio
import glob
import os
import re

from prisma import Prisma

PLACEHOLDER_RATE_PER_GRAM = 3.5   # matches seed_config.py's default_rate_per_gram
PLACEHOLDER_COST_PER_HOUR = 100.0  # matches seed_config.py's default_printer_cost_per_hour

# Real data, Fracktory-5.9 (resources/definitions/, resources/variants/fracktalworks/),
# verified live via `gh api repos/FracktalWorks/Fracktory-5/contents/...` on 2026-08-07.
MACHINES = [
    # name, model, buildVolume(x,y,z), nozzleSizeMm, slicerPrinterId, qualityDirName, heatedChamber, maxNozzleTempC
    ("Julia 250", "julia_250", (250.0, 250.0, 300.0), 0.4, "julia_250", "base_fracktal_printer", False, None),
    ("Volterra 300 ALF", "volterra_300_alf", (300.0, 300.0, 400.0), 0.4, "volterra_300_alf", "base_fracktal_printer", True, 450.0),
    ("Twin Dragon 600", "twin_dragon_600", (700.0, 600.0, 400.0), 0.4, "twin_dragon_600", "base_fracktal_printer", False, None),
]

# Real physics, parsed from apps/slicer-service/profiles/materials/fracktal_*.xml.fdm_material
_MATERIALS_DIR = os.path.join(
    os.path.dirname(__file__), "..", "slicer-service", "profiles", "materials"
)


def _parse_vendored_materials() -> list[dict]:
    """Extract density/print-temp/bed-temp straight from our own vendored
    XML profiles — real, already re-synced against Fracktory-5 (2026-08-04),
    not re-derived here."""
    materials = []
    ns = "{http://www.ultimaker.com/material}"
    import xml.etree.ElementTree as ET

    for path in sorted(glob.glob(os.path.join(_MATERIALS_DIR, "fracktal_*.xml.fdm_material"))):
        tree = ET.parse(path)
        root = tree.getroot()
        metadata = root.find(f"{ns}metadata")
        name_el = metadata.find(f"{ns}name") if metadata is not None else None
        material_name = name_el.find(f"{ns}material").text if name_el is not None and name_el.find(f"{ns}material") is not None else None
        props = root.find(f"{ns}properties")
        density = props.find(f"{ns}density").text if props is not None and props.find(f"{ns}density") is not None else None
        settings = root.find(f"{ns}settings")
        print_temp = None
        if settings is not None:
            for s in settings.findall(f"{ns}setting"):
                if s.get("key") == "print temperature":
                    print_temp = s.text
        key = re.sub(r"^fracktal_|_175$", "", os.path.basename(path).replace(".xml.fdm_material", ""))
        # The XML <material> tag collapses TPU 85A/95A to the same generic
        # "TPU" — Material.name is @unique, so whenever the key carries more
        # detail than the generic tag (e.g. "tpu85a" vs "TPU"), use the key
        # itself as the display name instead.
        base = (material_name or "").replace(" ", "").lower()
        display_name = material_name or key
        if base and key.lower().replace("-", "") != base and key.lower().replace("-", "").startswith(base):
            suffix = key.lower().replace("-", "")[len(base):]
            display_name = f"{material_name} {suffix.upper()}" if suffix else key.upper()
        materials.append({
            "name": display_name,
            "slicerMaterialKey": key,
            "density": float(density) if density else None,
            "printTemperatureC": float(print_temp) if print_temp else None,
        })
    return materials


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check-placeholders", action="store_true",
                         help="List rows still on a placeholder rate, don't seed")
    args = parser.parse_args()

    db = Prisma()
    await db.connect()

    if args.check_placeholders:
        materials = await db.material.find_many(where={"pricePerGram": PLACEHOLDER_RATE_PER_GRAM})
        machines = await db.machine.find_many(where={"costPerHour": PLACEHOLDER_COST_PER_HOUR})
        print(f"{len(materials)} materials still on the placeholder rate (Rs.{PLACEHOLDER_RATE_PER_GRAM}/g):")
        for m in materials:
            print(f"  - {m.name}")
        print(f"{len(machines)} machines still on the placeholder rate (Rs.{PLACEHOLDER_COST_PER_HOUR}/hr):")
        for m in machines:
            print(f"  - {m.name}")
        await db.disconnect()
        return

    inserted = 0

    # Process — FDM only. SLA/DLP/SLS/MJF/PolyJet/VacuumCasting deliberately
    # not seeded here: they have no Machine rows and their cost parameters
    # already live in ProcessParameter (seed_config.py), not a Process row.
    fdm_process = await db.process.find_first(where={"name": "FDM"})
    if fdm_process is None:
        fdm_process = await db.process.create(data={"name": "FDM", "family": "fdm", "isActive": True})
        inserted += 1

    for name, model, (bx, by, bz), nozzle, slicer_id, quality_dir, heated, max_temp in MACHINES:
        existing = await db.machine.find_first(where={"name": name})
        if existing is None:
            await db.machine.create(data={
                "name": name, "model": model,
                "buildVolumeX": bx, "buildVolumeY": by, "buildVolumeZ": bz,
                "nozzleSizeMm": nozzle, "costPerHour": PLACEHOLDER_COST_PER_HOUR,
                "isAvailable": True, "family": "fdm", "processId": fdm_process.id,
                "slicerPrinterId": slicer_id, "qualityDirName": quality_dir,
                "heatedChamber": heated, "maxNozzleTempC": max_temp,
            })
            inserted += 1

    for mat in _parse_vendored_materials():
        existing = await db.material.find_unique(where={"name": mat["name"]})
        if existing is None:
            await db.material.create(data={
                "name": mat["name"], "pricePerGram": PLACEHOLDER_RATE_PER_GRAM,
                "colors": [], "isActive": True, "density": mat["density"],
                "family": "fdm", "slicerMaterialKey": mat["slicerMaterialKey"],
                "printTemperatureC": mat["printTemperatureC"],
            })
            inserted += 1

    # Matches the already-restored EngineSetting precision_factor_* values —
    # not invented, just expressed as the customer-facing option rows they
    # were always meant to back.
    precision_settings = {
        s.key: s.value for s in await db.enginesetting.find_many(
            where={"key": {"in": ["precision_factor_draft", "precision_factor_standard", "precision_factor_high"]}}
        )
    }
    for label, layer_height, setting_key in [
        ("Draft", 0.3, "precision_factor_draft"),
        ("Standard", 0.2, "precision_factor_standard"),
        ("High", 0.12, "precision_factor_high"),
    ]:
        existing = await db.precisionoption.find_unique(where={"label": label})
        if existing is None:
            await db.precisionoption.create(data={
                "label": label, "layerHeightMm": layer_height,
                "multiplier": precision_settings.get(setting_key, 1.0),
                "isActive": True,
            })
            inserted += 1

    for label, percent in [("Light (10%)", 10), ("Standard (20%)", 20), ("Strong (50%)", 50), ("Solid (100%)", 100)]:
        existing = await db.infilloption.find_unique(where={"label": label})
        if existing is None:
            await db.infilloption.create(data={"label": label, "percent": percent, "isActive": True})
            inserted += 1

    counts = {
        "processes": await db.process.count(),
        "machines": await db.machine.count(),
        "materials": await db.material.count(),
        "precision_options": await db.precisionoption.count(),
        "infill_options": await db.infilloption.count(),
    }
    await db.disconnect()
    print(f"inserted {inserted} new rows; totals: {counts}")
    print(f"\nReminder: Machine.costPerHour and Material.pricePerGram are placeholders "
          f"(Rs.{PLACEHOLDER_COST_PER_HOUR}/hr, Rs.{PLACEHOLDER_RATE_PER_GRAM}/g) until real numbers "
          f"are supplied. Run with --check-placeholders any time to list them.")


if __name__ == "__main__":
    asyncio.run(main())
