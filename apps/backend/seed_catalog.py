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
- Material density, print temp: REAL, parsed directly from our own vendored
  `apps/slicer-service/resources/materials/Fracktal Works/*.xml.fdm_material`
  files — confirmed byte-identical to the real Fracktory 5.9.13 desktop
  install (2026-08-10 cross-check, see docs/PROGRESS.md). **Fixed
  2026-08-10**: this used to point at `apps/slicer-service/profiles/
  materials/` — a stale, pre-PR-123 copy left behind by the resources
  restructure (still carrying the old `fracktal_aquatek-bvoh` key instead
  of the real `fracktal_bvoh`, among other drift) — silently seeding the
  DB's `slicerMaterialKey` from data slicer-service no longer actually
  reads at slice time. Repointed at the current real directory.
- PrecisionOption multipliers: REAL — pulled from the already-restored
  EngineSetting rows (precision_factor_draft/standard/high), not invented.
- Machine.costPerHour: still a **PLACEHOLDER** (100.0/hr) — no real
  per-machine shop economics exist anywhere in this repo or in
  Fracktory-5 (it's a slicing GUI, not a pricing/costing tool).
- Material.pricePerGram: **upgraded 2026-08-10 from a flat placeholder to
  real per-material spool cost**, parsed from the same vendored XML's
  `<properties><cost>`/`<weight>` tags (e.g. PLA `cost=1800`,
  `weight=1000` → ₹1.80/g) — this data exists in every material file and
  was never read before. **Assumption, not yet confirmed with Pavan/
  finance**: treated as ₹ per gram, matching this project's existing ₹
  pricing convention throughout (GST 18%, shipping ₹/kg, etc.) — the Cura
  material-XML format doesn't itself encode a currency, so if these were
  entered in a different currency this is wrong and needs correcting.
  Falls back to the old flat placeholder (3.5) only for a material with
  no `<cost>` in its XML. Run
  `uv run python seed_catalog.py --check-placeholders` any time to list
  every row still sitting on a placeholder rate.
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

# Real physics + cost, parsed from apps/slicer-service's current vendored
# tree — NOT apps/slicer-service/profiles/materials/, a stale pre-PR-123
# copy that still carries the retired fracktal_aquatek-bvoh key. This is
# the same directory slicer-service's own materials.py reads at slice time.
_MATERIALS_DIR = os.path.join(
    os.path.dirname(__file__), "..", "slicer-service", "resources", "materials", "Fracktal Works"
)


def _parse_vendored_materials() -> list[dict]:
    """Extract density/print-temp/cost straight from our own vendored XML
    profiles — real, confirmed byte-identical to the real Fracktory 5.9.13
    desktop install (2026-08-10 cross-check, docs/PROGRESS.md)."""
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
        weight_el = props.find(f"{ns}weight") if props is not None else None
        cost_el = props.find(f"{ns}cost") if props is not None else None
        weight_g = float(weight_el.text) if weight_el is not None else None
        cost = float(cost_el.text) if cost_el is not None else None
        # Real per-gram spool cost (₹, per this project's existing pricing
        # convention — see the module docstring's currency-assumption note).
        price_per_gram = round(cost / weight_g, 4) if (cost and weight_g) else None
        settings = root.find(f"{ns}settings")
        print_temp = None
        if settings is not None:
            for s in settings.findall(f"{ns}setting"):
                if s.get("key") == "print temperature":
                    print_temp = s.text
        key = re.sub(r"^fracktal_|_175$", "", os.path.basename(path).replace(".xml.fdm_material", ""))
        materials.append({
            "name": material_name or key,
            "slicerMaterialKey": key,
            "density": float(density) if density else None,
            "printTemperatureC": float(print_temp) if print_temp else None,
            "pricePerGram": price_per_gram,
        })

    # The XML <material> tag genuinely collapses multiple distinct materials
    # onto the same generic name — TPU 85A/95A both say "TPU", and all 4
    # carbon-fiber composites (cf-abs/cf-nylon/cf-pc/cf-petg) say "Carbon
    # Fiber". Material.name is @unique, so any duplicate here would silently
    # drop 3 of these 4 materials from the seed (found 2026-08-10 — this was
    # a latent bug even before the directory-path fix above, just never
    # triggered because the CF variants weren't being read at all). Fix:
    # any name shared by more than one row gets its slicerMaterialKey's own
    # distinguishing detail appended.
    from collections import Counter
    name_counts = Counter(m["name"] for m in materials)
    for m in materials:
        if name_counts[m["name"]] > 1:
            m["name"] = f"{m['name']} ({m['slicerMaterialKey'].upper()})"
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
                "name": mat["name"],
                "pricePerGram": mat["pricePerGram"] or PLACEHOLDER_RATE_PER_GRAM,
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
    # "High" was 0.12mm until 2026-09-17 -- wrong against both the real
    # Cura/Fracktory reference (0.15mm, confirmed against slicer-service's
    # own canonical QUALITY_TO_LAYER_HEIGHT table and a Fracktory desktop
    # screenshot) and, independently, against pricing.py's own
    # resolved_quality_type tier-classification threshold (< 0.15 -> "high"),
    # which only classified "High" correctly *because* of this wrong value --
    # see pricing.py's matching fix, same date.
    #
    # This script never overwrites an existing row (see the module
    # docstring -- an admin may have deliberately changed it), so correcting
    # this source value only fixes a *fresh* seed. A database that already
    # has a "High" row at 0.12mm needs a real, one-time, deliberately-run
    # correction against that live DB (not done here, and not something
    # this environment can run without real DB credentials):
    #   await db.precisionoption.update(
    #       where={"label": "High"}, data={"layerHeightMm": 0.15}
    #   )
    # -- run once, by hand, against the environment(s) that actually matter.
    for label, layer_height, setting_key in [
        ("Draft", 0.3, "precision_factor_draft"),
        ("Standard", 0.2, "precision_factor_standard"),
        ("High", 0.15, "precision_factor_high"),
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
    print(f"\nReminder: Machine.costPerHour is still a placeholder (Rs.{PLACEHOLDER_COST_PER_HOUR}/hr) "
          f"until real per-machine shop economics are supplied. Material.pricePerGram now seeds from "
          f"real per-material spool cost (parsed from the vendored XML's <cost>/<weight> tags) where "
          f"available — confirm the currency assumption with Pavan/finance before trusting it in "
          f"production (see this file's module docstring). Run with --check-placeholders any time to "
          f"list rows still sitting on the flat placeholder rate.")


if __name__ == "__main__":
    asyncio.run(main())
