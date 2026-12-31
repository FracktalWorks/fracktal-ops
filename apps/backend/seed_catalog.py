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
- Machine.costPerHour: differentiated tiered rates (INR/hour) defined per
  machine class (Issue #198). Can be overridden via environment variables
  (e.g., `MACHINE_RATE_JULIA_250`, `MACHINE_RATE_VOLTERRA_300_ALF`,
  `MACHINE_RATE_TWIN_DRAGON_600`). Seeding enforces positive, finite,
  differentiated rates and rejects the old placeholder rate (100.0/hr).
  Run `uv run python seed_catalog.py --backfill-placeholders` to backfill
  existing database rows on the placeholder rate without altering admin rates.
  Note: Final production machine rates must be reviewed and confirmed with
  shop/finance owners before production deployment.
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

import math
from typing import Any, Optional

from prisma import Prisma

PLACEHOLDER_RATE_PER_GRAM = 3.5   # matches seed_config.py's default_rate_per_gram
PLACEHOLDER_COST_PER_HOUR = 100.0  # matches seed_config.py's default_printer_cost_per_hour

# Structured FDM machine catalog.
# Physical machine metadata verified from Fracktory-5.9 definitions (2026-08-07).
# Machine.costPerHour is expressed in INR / hour.
#
# NOTE ON MACHINE RATES (Issue #198):
# Prior to issue #198, every seeded machine was assigned PLACEHOLDER_COST_PER_HOUR (100.0/hr).
# The default rates below provide tiered staging rates based on build volume and hardware
# capability (basic desktop vs high-temp heated chamber vs large-format dual extruder).
# Environment variables (e.g. MACHINE_RATE_JULIA_250) can override these defaults.
# Final production shop rates must be reviewed and confirmed with shop/finance owners.
MACHINES: list[dict[str, Any]] = [
    {
        "name": "Julia 250",
        "model": "julia_250",
        "build_volume": (250.0, 250.0, 300.0),
        "nozzle_size_mm": 0.4,
        "slicer_printer_id": "julia_250",
        "quality_dir_name": "base_fracktal_printer",
        "heated_chamber": False,
        "max_nozzle_temp_c": None,
        "default_cost_per_hour": 120.0,
    },
    {
        "name": "Volterra 300 ALF",
        "model": "volterra_300_alf",
        "build_volume": (300.0, 300.0, 400.0),
        "nozzle_size_mm": 0.4,
        "slicer_printer_id": "volterra_300_alf",
        "quality_dir_name": "base_fracktal_printer",
        "heated_chamber": True,
        "max_nozzle_temp_c": 450.0,
        "default_cost_per_hour": 220.0,
    },
    {
        "name": "Twin Dragon 600",
        "model": "twin_dragon_600",
        "build_volume": (700.0, 600.0, 400.0),
        "nozzle_size_mm": 0.4,
        "slicer_printer_id": "twin_dragon_600",
        "quality_dir_name": "base_fracktal_printer",
        "heated_chamber": False,
        "max_nozzle_temp_c": None,
        "default_cost_per_hour": 320.0,
    },
]


def validate_machine_rates(machines: list[dict[str, Any]]) -> dict[str, float]:
    """
    Validates that every machine in the catalog has an explicit, valid,
    positive, finite, differentiated hourly cost that is not the placeholder rate.
    Returns a mapping of model -> validated float rate.
    """
    if not machines:
        raise ValueError("Machine catalog is empty.")

    resolved_rates: dict[str, float] = {}
    for m in machines:
        name = m.get("name", "Unknown")
        model = m.get("model", "unknown")

        env_key = f"MACHINE_RATE_{model.upper()}"
        env_val = os.environ.get(env_key)
        if env_val is not None and env_val.strip() != "":
            try:
                rate = float(env_val.strip())
            except ValueError:
                raise ValueError(
                    f"Invalid rate for machine '{name}' ({model}) from environment variable {env_key}: '{env_val}'. Must be a valid number."
                )
        else:
            rate = m.get("cost_per_hour") if "cost_per_hour" in m else m.get("default_cost_per_hour")

        if rate is None:
            raise ValueError(
                f"Missing costPerHour for machine '{name}' ({model}). A positive, finite hourly rate must be configured."
            )
        if not isinstance(rate, (int, float)) or not math.isfinite(rate):
            raise ValueError(
                f"Invalid non-finite costPerHour for machine '{name}' ({model}): {rate}. Rate must be a finite number."
            )
        if rate <= 0:
            raise ValueError(
                f"Non-positive costPerHour for machine '{name}' ({model}): {rate}. Rate must be strictly greater than 0."
            )
        if math.isclose(rate, PLACEHOLDER_COST_PER_HOUR, rel_tol=1e-5):
            raise ValueError(
                f"Machine '{name}' ({model}) is configured with the placeholder rate ({PLACEHOLDER_COST_PER_HOUR} INR/hr). "
                f"A differentiated shop rate must be provided."
            )

        resolved_rates[model] = float(rate)

    unique_rates = set(resolved_rates.values())
    if len(resolved_rates) > 1 and len(unique_rates) <= 1:
        raise ValueError(
            f"All machine rates are identical ({next(iter(unique_rates))} INR/hr). "
            f"Machine rates must be differentiated across machine tiers to enable cost optimization."
        )

    return resolved_rates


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
        label_el = name_el.find(f"{ns}label") if name_el is not None else None
        material_label = label_el.text.strip() if label_el is not None and label_el.text else None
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
            "label": material_label,
            "slicerMaterialKey": key,
            "density": float(density) if density else None,
            "printTemperatureC": float(print_temp) if print_temp else None,
            "pricePerGram": price_per_gram,
        })

    # The XML <material> tag genuinely collapses multiple distinct materials
    # onto the same generic name — TPU 85A/95A both say "TPU", and all 4
    # carbon-fiber composites (cf-abs/cf-nylon/cf-pc/cf-petg) say "Carbon
    # Fiber". Material.name is @unique, so any duplicate here would silently
    # drop variants from the seed (found 2026-08-10). Prefer the XML's own
    # human-friendly <label> when present (e.g. "PLA+", "ULTEM 9085" instead
    # of "PLA (PLAPLUSS)" / "ULTEM (ULTEM9085)"); keep bare base names when
    # no <label> is set and only one row lacks a label.
    from collections import Counter
    name_counts = Counter(m["name"] for m in materials)
    for m in materials:
        if name_counts[m["name"]] > 1:
            if m["label"] and m["label"].lower() != m["name"].lower():
                m["name"] = m["label"]
            elif m["slicerMaterialKey"].lower() != m["name"].lower():
                m["name"] = f"{m['name']} ({m['slicerMaterialKey'].upper()})"
    # Final uniqueness safety guard in case two rows still collide.
    resolved_counts = Counter(m["name"] for m in materials)
    for m in materials:
        if resolved_counts[m["name"]] > 1:
            m["name"] = f"{m['name']} ({m['slicerMaterialKey'].upper()})"
        m.pop("label", None)
    return materials


async def main() -> None:
    parser = argparse.ArgumentParser(description="Seed the product catalog with materials, machines, options, and processes.")
    parser.add_argument("--check-placeholders", action="store_true",
                         help="List database rows still sitting on a placeholder rate without modifying data")
    parser.add_argument("--backfill-placeholders", action="store_true",
                         help="Backfill existing machine rows still on placeholder rate (100.0/hr) to configured rates, strictly preserving admin rates")
    args = parser.parse_args()

    # Validate that all configured machine rates are positive, finite, differentiated,
    # and not left on the placeholder rate.
    validated_rates = validate_machine_rates(MACHINES)

    db = Prisma()
    await db.connect()

    if args.check_placeholders:
        materials = await db.material.find_many(where={"pricePerGram": PLACEHOLDER_RATE_PER_GRAM})
        machines = await db.machine.find_many(where={"costPerHour": PLACEHOLDER_COST_PER_HOUR})
        print(f"{len(materials)} materials still on the placeholder rate (Rs.{PLACEHOLDER_RATE_PER_GRAM}/g):")
        for m in materials:
            print(f"  - {m.name}")
        print(f"\n{len(machines)} machines in database still on the placeholder rate (Rs.{PLACEHOLDER_COST_PER_HOUR}/hr):")
        for m in machines:
            cfg_rate = validated_rates.get(m.model, "N/A")
            print(f"  - {m.name} (model: {m.model}, current in DB: Rs.{m.costPerHour}/hr, configured in seed: Rs.{cfg_rate}/hr)")
        print("\nConfigured seed machine rates (INR/hour):")
        for m in MACHINES:
            print(f"  - {m['name']} ({m['model']}): Rs.{validated_rates[m['model']]}/hr")
        await db.disconnect()
        return

    inserted = 0
    backfilled = 0
    preserved = 0

    # Process — FDM only. SLA/DLP/SLS/MJF/PolyJet/VacuumCasting deliberately
    # not seeded here: they have no Machine rows and their cost parameters
    # already live in ProcessParameter (seed_config.py), not a Process row.
    fdm_process = await db.process.find_first(where={"name": "FDM"})
    if fdm_process is None:
        fdm_process = await db.process.create(data={"name": "FDM", "family": "fdm", "isActive": True})
        inserted += 1

    for m in MACHINES:
        name = m["name"]
        model = m["model"]
        bx, by, bz = m["build_volume"]
        nozzle = m["nozzle_size_mm"]
        slicer_id = m["slicer_printer_id"]
        quality_dir = m["quality_dir_name"]
        heated = m["heated_chamber"]
        max_temp = m["max_nozzle_temp_c"]
        rate = validated_rates[model]

        existing = await db.machine.find_first(where={"name": name})
        if existing is None:
            await db.machine.create(data={
                "name": name, "model": model,
                "buildVolumeX": bx, "buildVolumeY": by, "buildVolumeZ": bz,
                "nozzleSizeMm": nozzle, "costPerHour": rate,
                "isAvailable": True, "family": "fdm", "processId": fdm_process.id,
                "slicerPrinterId": slicer_id, "qualityDirName": quality_dir,
                "heatedChamber": heated, "maxNozzleTempC": max_temp,
            })
            inserted += 1
            print(f"  [INSERT] Created machine '{name}' with rate Rs.{rate}/hr")
        else:
            if args.backfill_placeholders:
                if math.isclose(existing.costPerHour, PLACEHOLDER_COST_PER_HOUR, rel_tol=1e-5):
                    await db.machine.update(
                        where={"id": existing.id},
                        data={"costPerHour": rate},
                    )
                    backfilled += 1
                    print(f"  [BACKFILL] Updated machine '{name}' from placeholder (Rs.{existing.costPerHour}/hr) to Rs.{rate}/hr")
                else:
                    preserved += 1
                    print(f"  [PRESERVED] Preserved admin-configured rate for machine '{name}': Rs.{existing.costPerHour}/hr (seed rate: Rs.{rate}/hr)")
            else:
                if math.isclose(existing.costPerHour, PLACEHOLDER_COST_PER_HOUR, rel_tol=1e-5):
                    print(f"  [NOTE] Machine '{name}' exists with placeholder rate (Rs.{existing.costPerHour}/hr). Pass --backfill-placeholders to update.")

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
    print(f"inserted {inserted} new rows; backfilled {backfilled} placeholder machine rows; preserved {preserved} admin machine rows; totals: {counts}")
    rates_summary = ", ".join(f"{m['name']}: Rs.{validated_rates[m['model']]}/hr" for m in MACHINES)
    print(f"\nMachine rates configured: {rates_summary} (INR/hour).\n"
          f"Run with --check-placeholders to verify rows in the database, "
          f"or --backfill-placeholders to update placeholder rows while preserving admin edits.")


if __name__ == "__main__":
    asyncio.run(main())

