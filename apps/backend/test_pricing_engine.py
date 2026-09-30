"""
Pricing Engine — Unit Tests
=============================
Tests for app/services/pricing_engine.py's calculate_price().

This is the one piece of the backend that's a pure function (no DB, no
network), so it's the highest-value place to have real tests — it's also
exactly the code where a real bug was found and fixed: per-material pricing
overrides (marginPercent, pricePerArea, startupCostBase, machineCostPerHour)
were being silently ignored because the Prisma Material model didn't have
those columns. These tests pin down the expected behavior so a regression
like that would show up as a failing test, not a silent no-op.
"""

import unittest

from app.services.pricing_engine import (
    calculate_price,
    compute_startup_cost,
    DEFAULT_MARGIN_PERCENT,
    DEFAULT_STARTUP_COST_BASE,
    MINIMUM_UNIT_PRICE,
    PRECISION_FACTORS,
)


def make_payload(**overrides):
    """A baseline payload with reasonable geometry/slicer/config values."""
    payload = {
        "geometry": {"surfaceAreaMm2": 5000.0},
        "slicer": {
            "filamentGrams": 50.0,
            "printTimeSeconds": 7200.0,  # 2 hours
            "supportVolumeMm3": 1000.0,
        },
        "config": {"precisionId": "standard", "quantity": 1},
    }
    payload.update(overrides)
    return payload


class TestDefaults(unittest.TestCase):
    """When no resolvedMaterial is supplied, global defaults should apply."""

    def test_uses_default_margin_when_no_material(self):
        result = calculate_price(make_payload())
        self.assertEqual(result["marginPercent"], DEFAULT_MARGIN_PERCENT)

    def test_returns_all_expected_keys(self):
        result = calculate_price(make_payload())
        for key in (
            "total_price", "unit_price", "shipping_price", "break_down",
            "margin_price", "marginPercent", "calculatedPrice", "minimumApplied",
            "total_price_paise", "unit_price_paise", "shipping_price_paise",
            "margin_price_paise", "calculated_price_paise",
        ):
            self.assertIn(key, result)
        for key in ("material_cost", "machineTime_price", "support_cost", "post_processing_cost",
                    "material_cost_paise", "machineTime_price_paise", "support_cost_paise", "post_processing_cost_paise"):
            self.assertIn(key, result["break_down"])
        
        self.assertIsInstance(result["total_price_paise"], int)
        self.assertIsInstance(result["unit_price_paise"], int)
        self.assertIsInstance(result["break_down"]["material_cost_paise"], int)
        self.assertEqual(result["total_price_paise"], round(result["total_price"] * 100))


class TestMaterialOverrides(unittest.TestCase):
    """
    The actual bug this pins down: per-material pricing overrides must be
    used when present on resolvedMaterial, not silently ignored.
    """

    def test_margin_percent_override_changes_price(self):
        low_margin = calculate_price(make_payload(resolvedMaterial={"marginPercent": 5.0}))
        high_margin = calculate_price(make_payload(resolvedMaterial={"marginPercent": 80.0}))
        self.assertLess(low_margin["calculatedPrice"], high_margin["calculatedPrice"])
        self.assertEqual(low_margin["marginPercent"], 5.0)
        self.assertEqual(high_margin["marginPercent"], 80.0)

    def test_price_per_area_override_changes_post_processing_cost(self):
        cheap = calculate_price(make_payload(resolvedMaterial={"pricePerArea": 0.001}))
        expensive = calculate_price(make_payload(resolvedMaterial={"pricePerArea": 1.0}))
        self.assertLess(
            cheap["break_down"]["post_processing_cost"],
            expensive["break_down"]["post_processing_cost"],
        )

    def test_printer_cost_per_hour_override_changes_machine_cost(self):
        cheap = calculate_price(make_payload(resolvedMaterial={"machineCostPerHour": 10.0}))
        expensive = calculate_price(make_payload(resolvedMaterial={"machineCostPerHour": 1000.0}))
        self.assertLess(
            cheap["break_down"]["machineTime_price"],
            expensive["break_down"]["machineTime_price"],
        )

    def test_rate_per_gram_override_changes_material_cost(self):
        cheap = calculate_price(make_payload(resolvedMaterial={"ratePerGram": 0.5}))
        expensive = calculate_price(make_payload(resolvedMaterial={"ratePerGram": 50.0}))
        self.assertLess(
            cheap["break_down"]["material_cost"],
            expensive["break_down"]["material_cost"],
        )

    def test_missing_override_fields_fall_back_to_defaults(self):
        """A material dict with only some fields set shouldn't crash or zero out the rest."""
        result = calculate_price(make_payload(resolvedMaterial={"marginPercent": 10.0}))
        self.assertEqual(result["marginPercent"], 10.0)
        self.assertGreater(result["break_down"]["machineTime_price"], 0)


class TestPrecisionMultiplier(unittest.TestCase):
    def test_high_precision_costs_more_than_draft(self):
        # FDM: the finer tier's longer print time is already in the slice, so
        # the same slice costs the same machine time; the precision factor
        # only scales the startup cost (it used to double-charge machine time).
        draft = calculate_price(make_payload(config={"precisionId": "draft", "quantity": 1}))
        high = calculate_price(make_payload(config={"precisionId": "high", "quantity": 1}))
        self.assertEqual(draft["break_down"]["machineTime_price"], high["break_down"]["machineTime_price"])
        self.assertLess(draft["break_down"]["post_processing_cost"], high["break_down"]["post_processing_cost"])

    def test_unknown_precision_id_defaults_to_multiplier_one(self):
        result = calculate_price(make_payload(config={"precisionId": "nonexistent", "quantity": 1}))
        standard = calculate_price(make_payload(config={"precisionId": "standard", "quantity": 1}))
        self.assertEqual(result["break_down"]["machineTime_price"], standard["break_down"]["machineTime_price"])
        self.assertEqual(PRECISION_FACTORS["standard"], 1.0)


class TestMinimumPriceFloor(unittest.TestCase):
    def test_tiny_job_gets_floored_to_minimum(self):
        tiny_payload = make_payload(
            geometry={"surfaceAreaMm2": 1.0},
            slicer={"filamentGrams": 0.1, "printTimeSeconds": 10.0, "supportVolumeMm3": 0.0},
        )
        result = calculate_price(tiny_payload)
        self.assertTrue(result["minimumApplied"])
        self.assertEqual(result["unit_price"], MINIMUM_UNIT_PRICE)

    def test_large_job_is_not_floored(self):
        big_payload = make_payload(
            slicer={"filamentGrams": 5000.0, "printTimeSeconds": 360000.0, "supportVolumeMm3": 50000.0},
        )
        result = calculate_price(big_payload)
        self.assertFalse(result["minimumApplied"])
        self.assertGreater(result["unit_price"], MINIMUM_UNIT_PRICE)


class TestQuantityScaling(unittest.TestCase):
    def test_total_price_increases_with_quantity(self):
        one = calculate_price(make_payload(config={"precisionId": "standard", "quantity": 1}))
        five = calculate_price(make_payload(config={"precisionId": "standard", "quantity": 5}))
        self.assertGreater(five["total_price"], one["total_price"])

    def test_unit_price_benefits_from_startup_cost_amortization(self):
        """The per-job startup cost is divided by quantity, so higher quantity
        should mean a lower (or equal) per-unit price, not a constant one."""
        one = calculate_price(make_payload(config={"precisionId": "standard", "quantity": 1}))
        five = calculate_price(make_payload(config={"precisionId": "standard", "quantity": 5}))
        self.assertLessEqual(five["unit_price"], one["unit_price"])

    def test_quantity_below_one_is_clamped(self):
        result = calculate_price(make_payload(config={"precisionId": "standard", "quantity": 0}))
        one = calculate_price(make_payload(config={"precisionId": "standard", "quantity": 1}))
        self.assertEqual(result["unit_price"], one["unit_price"])


class TestShipping(unittest.TestCase):
    def test_shipping_has_a_minimum(self):
        result = calculate_price(make_payload(slicer={"filamentGrams": 0.01, "printTimeSeconds": 10.0, "supportVolumeMm3": 0.0}))
        self.assertGreaterEqual(result["shipping_price"], 40.0)

    def test_heavier_job_ships_for_more(self):
        light = calculate_price(make_payload(slicer={"filamentGrams": 10.0, "printTimeSeconds": 600.0, "supportVolumeMm3": 0.0}))
        heavy = calculate_price(make_payload(slicer={"filamentGrams": 5000.0, "printTimeSeconds": 600.0, "supportVolumeMm3": 0.0}))
        self.assertLess(light["shipping_price"], heavy["shipping_price"])


class TestComputeShippingPriceDirect(unittest.TestCase):
    """Regression tests for the 2026-09-18 shipping-cost fix: money.py's
    compute_shipping_price() is now the one real formula shared by
    pricing_engine.py's preview AND customer.py's real checkout, instead
    of the checkout path hardcoding an unrelated flat ₹150. These pin the
    real ₹80/kg, ₹40-floor behavior in isolation from calculate_price()'s
    other terms."""

    def test_floor_applies_to_a_light_part(self):
        from app.services.money import compute_shipping_price
        # 10g, well under the floor -- (10 * 1.2 / 1000) * 80 = 0.96, floored to 40.
        self.assertEqual(compute_shipping_price(10.0), 40.0)

    def test_real_formula_above_the_floor(self):
        from app.services.money import compute_shipping_price
        # 1000g * 1.2 buffer / 1000 = 1.2kg * ₹80/kg = ₹96.
        self.assertEqual(compute_shipping_price(1000.0), 96.0)

    def test_negative_weight_treated_as_zero_not_an_error(self):
        from app.services.money import compute_shipping_price
        self.assertEqual(compute_shipping_price(-500.0), 40.0)

    def test_overrides_are_honored(self):
        from app.services.money import compute_shipping_price
        result = compute_shipping_price(1000.0, weight_buffer=1.0, rate_per_kg=100.0, minimum=10.0)
        self.assertEqual(result, 100.0)


class TestPrinterResolution(unittest.TestCase):
    """
    Machine cost belongs to the machine: resolvedMachine.costPerHour drives
    machine time cost, with a per-material machineCostPerHour kept only as an
    explicit admin exception, and the global default as last resort.
    """

    def test_printer_cost_per_hour_drives_machine_cost(self):
        cheap = calculate_price(make_payload(resolvedMachine={"costPerHour": 50.0}))
        pricey = calculate_price(make_payload(resolvedMachine={"costPerHour": 500.0}))
        # 2h print: machine cost 100 vs 1000
        self.assertAlmostEqual(
            pricey["break_down"]["machineTime_price"] - cheap["break_down"]["machineTime_price"],
            2.0 * 450.0, delta=0.01,
        )

    def test_material_override_beats_printer_rate(self):
        result = calculate_price(make_payload(
            resolvedMaterial={"ratePerGram": 3.5, "machineCostPerHour": 999.0},
            resolvedMachine={"costPerHour": 50.0},
        ))
        self.assertAlmostEqual(result["break_down"]["machineTime_price"], 2.0 * 999.0, delta=0.01)

    def test_no_printer_no_override_falls_back_to_default(self):
        with_default = calculate_price(make_payload())
        explicit_default = calculate_price(make_payload(resolvedMachine={"costPerHour": 100.0}))
        self.assertEqual(
            with_default["break_down"]["machineTime_price"],
            explicit_default["break_down"]["machineTime_price"],
        )


class TestDensityCorrectMass(unittest.TestCase):
    """
    Mass must come from extruded VOLUME × the selected material's density —
    not from the slicer's PLA-normalized grams. Same part, denser material
    → more grams → higher material cost.
    """

    def test_mass_recomputed_from_volume_and_density(self):
        # 40,322.6 mm³ of extruded PLA ≈ 50 g; as TPU-95A (1.23) it's ~49.6g... use ABS 1.04 vs PLA 1.24
        base_slicer = {
            "filamentGrams": 50.0,            # legacy PLA-normalized value (should be ignored)
            "filamentVolumeMm3": 40322.58,    # the density-independent truth
            "printTimeSeconds": 7200.0,
            "supportVolumeMm3": 0.0,
        }
        pla = calculate_price(make_payload(
            slicer=base_slicer, resolvedMaterial={"ratePerGram": 1.0, "density": 1.24}))
        abs_ = calculate_price(make_payload(
            slicer=base_slicer, resolvedMaterial={"ratePerGram": 1.0, "density": 1.04}))
        # material_cost == grams here (rate 1.0): PLA ≈ 50g, ABS ≈ 41.9g
        self.assertAlmostEqual(pla["break_down"]["material_cost"], 50.0, delta=0.1)
        self.assertAlmostEqual(abs_["break_down"]["material_cost"], 41.94, delta=0.1)
        self.assertGreater(pla["break_down"]["material_cost"], abs_["break_down"]["material_cost"])

    def test_falls_back_to_filament_grams_when_volume_missing(self):
        result = calculate_price(make_payload(
            slicer={"filamentGrams": 50.0, "printTimeSeconds": 7200.0, "supportVolumeMm3": 0.0},
            resolvedMaterial={"ratePerGram": 1.0, "density": 1.04},
        ))
        # No volume field → legacy grams used as-is
        self.assertAlmostEqual(result["break_down"]["material_cost"], 50.0, delta=0.01)


def make_process_payload(family, multiplier=1.0, quantity=1, geometry=None, material=None):
    """Payload for a non-FDM process — geometry-driven, no slicer output."""
    payload = {
        "geometry": geometry or {
            "volumeMm3": 20000.0,           # 20 cm³ part
            "surfaceAreaMm2": 6000.0,
            "boundingBox": [40.0, 30.0, 50.0],
        },
        "slicer": {"filamentGrams": 0.0, "printTimeSeconds": 0.0, "supportVolumeMm3": 0.0},
        "config": {"precisionId": "standard", "quantity": quantity},
        "resolvedProcess": {"family": family, "multiplier": multiplier},
    }
    if material:
        payload["resolvedMaterial"] = material
    return payload


class TestMultiProcessModels(unittest.TestCase):
    """Each process family must exhibit its own cost physics — these pin the
    distinctive behavior, not exact rupee values (params are shop-tunable)."""

    def test_all_families_produce_positive_price(self):
        for family in ("sla", "dlp", "sls", "mjf", "polyjet", "vacuum_casting"):
            result = calculate_price(make_process_payload(family))
            self.assertGreater(result["unit_price"], 0, family)
            self.assertGreaterEqual(result["shipping_price"], 40.0, family)

    def test_powder_bed_has_no_support_cost(self):
        """The powder bed IS the support — SLS/MJF must never charge for supports."""
        for family in ("sls", "mjf"):
            result = calculate_price(make_process_payload(family))
            self.assertEqual(result["break_down"]["support_cost"], 0.0, family)

    def test_vat_processes_do_charge_supports(self):
        for family in ("sla", "dlp"):
            result = calculate_price(make_process_payload(family))
            self.assertGreater(result["break_down"]["support_cost"], 0.0, family)

    def test_dlp_time_depends_on_height_not_footprint(self):
        """A projector cures the whole layer at once: same height, 4x the XY
        footprint → machine cost must be identical for DLP."""
        tall_thin = make_process_payload("dlp", geometry={
            "volumeMm3": 10000.0, "surfaceAreaMm2": 4000.0, "boundingBox": [20.0, 20.0, 50.0]})
        tall_wide = make_process_payload("dlp", geometry={
            "volumeMm3": 40000.0, "surfaceAreaMm2": 4000.0, "boundingBox": [40.0, 40.0, 50.0]})
        a = calculate_price(tall_thin)["break_down"]["machineTime_price"]
        b = calculate_price(tall_wide)["break_down"]["machineTime_price"]
        self.assertAlmostEqual(a, b, delta=0.01)

    def test_sla_time_grows_with_layer_area(self):
        """A laser must trace each layer: bigger average layer area → more time."""
        small = make_process_payload("sla", geometry={
            "volumeMm3": 10000.0, "surfaceAreaMm2": 4000.0, "boundingBox": [20.0, 20.0, 50.0]})
        big = make_process_payload("sla", geometry={
            "volumeMm3": 40000.0, "surfaceAreaMm2": 4000.0, "boundingBox": [40.0, 40.0, 50.0]})
        self.assertGreater(
            calculate_price(big)["break_down"]["machineTime_price"],
            calculate_price(small)["break_down"]["machineTime_price"],
        )

    def test_vacuum_casting_unit_price_drops_with_mold_amortization(self):
        """One silicone mold serves ~20 casts: 10 units amortize the mold far
        better than 1, so unit price must fall sharply."""
        one = calculate_price(make_process_payload("vacuum_casting", quantity=1))
        ten = calculate_price(make_process_payload("vacuum_casting", quantity=10))
        self.assertLess(ten["unit_price"], one["unit_price"] * 0.5)

    def test_process_multiplier_scales_price(self):
        base = calculate_price(make_process_payload("sls", multiplier=1.0))
        scaled = calculate_price(make_process_payload("sls", multiplier=2.0))
        self.assertGreater(scaled["unit_price"], base["unit_price"] * 1.5)

    def test_db_material_overrides_process_defaults(self):
        cheap = calculate_price(make_process_payload("sla", material={"ratePerGram": 1.0, "density": 1.12}))
        pricey = calculate_price(make_process_payload("sla", material={"ratePerGram": 20.0, "density": 1.12}))
        self.assertGreater(
            pricey["break_down"]["material_cost"],
            cheap["break_down"]["material_cost"] * 10,
        )

    def test_fdm_unaffected_by_dispatch(self):
        """resolvedProcess family 'fdm' must take the slicer-backed path."""
        plain = calculate_price(make_payload())
        explicit = calculate_price(make_payload(resolvedProcess={"family": "fdm", "multiplier": 1.0}))
        self.assertEqual(plain["unit_price"], explicit["unit_price"])


class TestProcessBreakdown(unittest.TestCase):
    """Per-process schema redesign: processBreakdown is additive detail on
    top of the untouched flat break_down shape — null for FDM, populated
    with the family's real model output for everything else."""

    def test_fdm_has_no_process_breakdown(self):
        result = calculate_price(make_payload())
        self.assertIsNone(result["processBreakdown"])

    def test_non_fdm_process_breakdown_has_real_model_output(self):
        result = calculate_price(make_process_payload("vacuum_casting"))
        self.assertIsNotNone(result["processBreakdown"])
        self.assertEqual(result["processBreakdown"]["family"], "vacuum_casting")
        model_output = result["processBreakdown"]["modelOutput"]
        # These come straight from process_models.py's vacuum casting model —
        # confirms the raw per-family detail survived pricing_engine.py's
        # precision/finishing layering on top, not just the generic buckets.
        self.assertIn("mass_grams", model_output)
        self.assertIn("print_time_hours", model_output)


class TestTypedProcessParams(unittest.TestCase):
    """process_models.py's per-family Pydantic models must catch a bad
    ProcessParameter override instead of silently producing a wrong number
    or crashing deep inside a cost function with a bare KeyError."""

    def test_unknown_param_key_raises_validation_error(self):
        """Regression: an extra/misspelled key ALONE (no other type error to
        mask it) must raise. Before the fix, pydantic v2's default
        extra="ignore" silently DROPPED an unrecognized key instead of
        raising — an admin fixing a typo'd ProcessParameter key (e.g.
        "machine_cost_per_hr" instead of "machine_cost_per_hour") would see
        the write succeed with no error, but the quote would keep silently
        using the OLD default forever, exactly the "wrong number from a
        stray extra key" failure this module's docstring claims is
        prevented."""
        from pydantic import ValidationError
        from app.services.process_models import compute_process_costs

        with self.assertRaises(ValidationError):
            compute_process_costs(
                "sla",
                geometry={"volumeMm3": 10000.0, "boundingBox": [20.0, 20.0, 50.0]},
                quantity=1,
                material={},
                params_override={"totally_made_up_key": 1.0},
            )

    def test_typo_d_override_does_not_silently_keep_old_default(self):
        """Concrete instance of the same bug: an admin intends to override
        machine_cost_per_hour but typos the key. This must fail loudly, not
        return a result computed with the untouched code-default rate."""
        from pydantic import ValidationError
        from app.services.process_models import compute_process_costs

        with self.assertRaises(ValidationError):
            compute_process_costs(
                "sla",
                geometry={"volumeMm3": 10000.0, "boundingBox": [20.0, 20.0, 50.0]},
                quantity=1,
                material={},
                params_override={"machine_cost_per_hr": 99999.0},
            )

    def test_null_required_field_still_raises_validation_error(self):
        """A required field explicitly nulled out (e.g. a bad DB row) must
        also still be rejected — distinct code path from the extra-key case
        above, kept as its own regression so neither can mask the other."""
        from pydantic import ValidationError
        from app.services.process_models import compute_process_costs

        with self.assertRaises(ValidationError):
            compute_process_costs(
                "sla",
                geometry={"volumeMm3": 10000.0, "boundingBox": [20.0, 20.0, 50.0]},
                quantity=1,
                material={},
                params_override={"layer_height_mm": None},
            )

    def test_valid_override_still_works(self):
        from app.services.process_models import compute_process_costs

        result = compute_process_costs(
            "sla",
            geometry={"volumeMm3": 10000.0, "boundingBox": [20.0, 20.0, 50.0]},
            quantity=1,
            material={},
            params_override={"machine_cost_per_hour": 4000.0},
        )
        self.assertIsNotNone(result)
        self.assertGreater(result["machine_cost"], 0)


class TestResolvedConfigOverrides(unittest.TestCase):
    """
    Phase 1 (Pricing Engine V2): DB-configured values arrive via
    payload['resolvedConfig'] and override code constants; absent config
    must leave behavior byte-identical to the constants.
    """

    def test_no_config_is_identical_to_defaults(self):
        plain = calculate_price(make_payload())
        empty = calculate_price(make_payload(resolvedConfig={"settings": {}, "processParams": {}}))
        self.assertEqual(plain, empty)

    def test_engine_setting_overrides_margin(self):
        result = calculate_price(make_payload(
            resolvedConfig={"settings": {"default_margin_percent": 60.0}}))
        self.assertEqual(result["marginPercent"], 60.0)

    def test_material_override_still_beats_engine_setting(self):
        result = calculate_price(make_payload(
            resolvedMaterial={"ratePerGram": 3.5, "marginPercent": 10.0},
            resolvedConfig={"settings": {"default_margin_percent": 60.0}}))
        self.assertEqual(result["marginPercent"], 10.0)

    def test_minimum_price_floor_is_configurable(self):
        tiny = make_payload(slicer={"filamentGrams": 0.1, "printTimeSeconds": 10.0, "supportVolumeMm3": 0.0},
                            geometry={"surfaceAreaMm2": 10.0})
        tiny["resolvedConfig"] = {"settings": {"minimum_unit_price": 500.0}}
        result = calculate_price(tiny)
        self.assertEqual(result["unit_price"], 500.0)
        self.assertTrue(result["minimumApplied"])

    def test_precision_factor_is_configurable(self):
        # Scales the FDM startup cost (100 -> 200), not the sliced machine time.
        zero_area = {"price_per_area": 0.0}
        base = calculate_price(make_payload(resolvedConfig={"settings": dict(zero_area)}))
        doubled = calculate_price(make_payload(
            resolvedConfig={"settings": {**zero_area, "precision_factor_standard": 2.0}}))
        self.assertAlmostEqual(doubled["break_down"]["post_processing_cost"],
                               base["break_down"]["post_processing_cost"] * 2.0, delta=0.01)
        self.assertEqual(doubled["break_down"]["machineTime_price"], base["break_down"]["machineTime_price"])

    def test_process_param_override_changes_non_fdm_price(self):
        base = calculate_price(make_process_payload("sls"))
        tuned = make_process_payload("sls")
        tuned["resolvedConfig"] = {"settings": {}, "processParams": {
            "sls": [{"key": "machine_cost_per_hour", "value": 4000.0, "processId": None}]}}
        result = calculate_price(tuned)
        self.assertGreater(result["break_down"]["machineTime_price"],
                           base["break_down"]["machineTime_price"] * 5)


class TestProcessFamilyResolution(unittest.TestCase):
    def test_resolves_phasio_style_names(self):
        from app.services.process_models import resolve_process_family
        cases = {
            "Fused Deposition Modeling (FDM)": "fdm",
            "Stereolithography (SLA)": "sla",
            "Digital Light Processing (DLP)": "dlp",
            "Multi Jet Fusion (MJF)": "mjf",
            "Selective Laser Sintering (SLS)": "sls",
            "PolyJet Printing (PolyJet)": "polyjet",
            "Vacuum Casting": "vacuum_casting",
            "SLA": "sla",
            "mjf": "mjf",
        }
        for text, want in cases.items():
            self.assertEqual(resolve_process_family(text), want, text)

    def test_unknown_returns_none(self):
        from app.services.process_models import resolve_process_family
        self.assertIsNone(resolve_process_family("CNC Machining"))
        self.assertIsNone(resolve_process_family(None))


class TestQualityTypeResolution(unittest.TestCase):
    """_resolve_quality_type() lives in app/api/routes/pricing.py (not
    pricing_engine.py), but it's pure and pricing-adjacent enough to belong
    here. Regression test for the 2026-09-17 fix: this used to be a
    magic-number threshold on the raw layerHeightMm value that only
    classified "High" correctly because the DB's "High" PrecisionOption was
    itself wrong (0.12mm instead of the real 0.15mm) -- fixing the seed
    data alone would have silently flipped "High" to classify as "normal"
    tier. These pin the real precision labels to their real tiers
    independent of whatever mm value happens to be seeded."""

    def test_high_precision_classifies_as_high_at_the_correct_015mm_value(self):
        from app.api.routes.pricing import _resolve_quality_type
        # The exact case that broke under the old threshold: correcting
        # "High" to the real 0.15mm value must NOT reclassify it as "normal".
        result = _resolve_quality_type({"label": "High", "layerHeightMm": 0.15, "multiplier": 1.0, "id": "x"})
        self.assertEqual(result, "high")

    def test_draft_and_standard_classify_correctly(self):
        from app.api.routes.pricing import _resolve_quality_type
        self.assertEqual(
            _resolve_quality_type({"label": "Draft", "layerHeightMm": 0.3, "multiplier": 1.0, "id": "x"}),
            "draft",
        )
        self.assertEqual(
            _resolve_quality_type({"label": "Standard", "layerHeightMm": 0.2, "multiplier": 1.0, "id": "x"}),
            "standard",
        )

    def test_no_resolved_precision_falls_back_to_normal(self):
        from app.api.routes.pricing import _resolve_quality_type
        self.assertEqual(_resolve_quality_type(None), "normal")


class TestComputeStartupCostDirect(unittest.TestCase):
    """
    compute_startup_cost() -- the Phase A helper extracted (PR #178) so
    pricing.py can compute the startup-cost portion of post_processing_cost
    before the slicer call runs, since it needs no geometry. Formula:
    (startup_cost_base x precision_mul) / quantity.
    """

    def _payload(self, **overrides):
        payload = {
            "config": {"precisionId": "standard", "quantity": 1},
            "resolvedMaterial": None,
            "resolvedPrecision": None,
            "resolvedConfig": {"settings": {}},
        }
        payload.update(overrides)
        return payload

    def test_default_base_and_standard_precision(self):
        result = compute_startup_cost(self._payload())
        self.assertEqual(result["startup_cost"], DEFAULT_STARTUP_COST_BASE * 1.0)
        self.assertEqual(result["precision_mul"], 1.0)
        self.assertEqual(result["quantity"], 1)

    def test_quantity_amortizes_the_cost(self):
        result = compute_startup_cost(self._payload(config={"precisionId": "standard", "quantity": 4}))
        self.assertEqual(result["startup_cost"], (DEFAULT_STARTUP_COST_BASE * 1.0) / 4)
        self.assertEqual(result["quantity"], 4)

    def test_quantity_floored_at_one(self):
        result = compute_startup_cost(self._payload(config={"precisionId": "standard", "quantity": 0}))
        self.assertEqual(result["quantity"], 1)

    def test_resolved_precision_multiplier_takes_precedence_over_config_id(self):
        result = compute_startup_cost(self._payload(
            resolvedPrecision={"label": "High", "multiplier": 2.5, "id": "x"},
        ))
        self.assertEqual(result["precision_mul"], 2.5)
        self.assertEqual(result["startup_cost"], DEFAULT_STARTUP_COST_BASE * 2.5)

    def test_material_startup_cost_base_override(self):
        result = compute_startup_cost(self._payload(
            resolvedMaterial={"startupCostBase": 250.0},
        ))
        self.assertEqual(result["startup_cost"], 250.0 * 1.0)

    def test_engine_setting_overrides_code_default_when_no_material_override(self):
        result = compute_startup_cost(self._payload(
            resolvedConfig={"settings": {"startup_cost_base": 300.0}},
        ))
        self.assertEqual(result["startup_cost"], 300.0 * 1.0)

    def test_material_override_wins_over_engine_setting(self):
        result = compute_startup_cost(self._payload(
            resolvedMaterial={"startupCostBase": 250.0},
            resolvedConfig={"settings": {"startup_cost_base": 300.0}},
        ))
        self.assertEqual(result["startup_cost"], 250.0)


class TestCalculatePricePhaseAConsistency(unittest.TestCase):
    """
    calculate_price() accepts a pre-computed payload["phaseA"] (from
    compute_startup_cost(), run by the route before the slicer call) and
    must reuse it verbatim instead of recomputing -- but falls back to
    computing it inline when phaseA is absent (tests/scripts/older callers).
    The real risk in this refactor is the two paths silently drifting
    apart; these tests pin that they always agree for the same inputs.
    """

    def test_with_and_without_phase_a_produce_identical_startup_cost(self):
        base_payload = make_payload(
            config={"precisionId": "high", "quantity": 3},
            resolvedPrecision={"label": "High", "multiplier": 1.5, "id": "x"},
        )

        without_phase_a = calculate_price(dict(base_payload))

        phase_a = compute_startup_cost({
            "config": base_payload["config"],
            "resolvedMaterial": base_payload.get("resolvedMaterial"),
            "resolvedPrecision": base_payload.get("resolvedPrecision"),
            "resolvedConfig": {"settings": {}},
        })
        with_phase_a = calculate_price({**base_payload, "phaseA": phase_a})

        self.assertEqual(
            without_phase_a["break_down"]["post_processing_cost"],
            with_phase_a["break_down"]["post_processing_cost"],
        )
        self.assertEqual(without_phase_a["total_price"], with_phase_a["total_price"])

    def test_phase_a_quantity_is_actually_used_not_recomputed_from_config(self):
        # Deliberately mismatched config quantity vs phaseA quantity -- proves
        # calculate_price() trusts phaseA's quantity/precision_mul rather than
        # silently re-deriving its own when phaseA is present.
        payload = make_payload(config={"precisionId": "standard", "quantity": 99})
        phase_a = {"startup_cost": 10.0, "precision_mul": 1.0, "quantity": 2}

        result = calculate_price({**payload, "phaseA": phase_a})
        # quantity=2 (from phaseA) means unit_price is total/2, not total/99.
        self.assertAlmostEqual(result["total_price"] / result["unit_price"], 2, places=6)


if __name__ == "__main__":
    unittest.main()


class TestSupportLine(unittest.TestCase):
    """Supports are their own line and never double-counted (2026-09-29)."""

    ZERO = {"default_margin_percent": 0, "startup_cost_base": 0, "price_per_area": 0,
            "minimum_unit_price": 0}

    def _price(self, slicer):
        return calculate_price({
            "geometry": {"surfaceAreaMm2": 1000.0}, "config": {"precisionId": "standard", "quantity": 1},
            "slicer": slicer, "resolvedMaterial": {"ratePerGram": 1.8, "density": 1.24},
            "resolvedMachine": {"costPerHour": 100.0}, "resolvedConfig": {"settings": dict(self.ZERO)}})

    def test_every_extruded_gram_and_second_is_charged_once(self):
        # 10,000 mm3 total of which 2,000 support; 3 h total of which 0.5 h support.
        r = self._price({"filamentVolumeMm3": 10000.0, "supportVolumeMm3": 2000.0,
                         "printTimeSeconds": 10800.0, "supportTimeS": 1800.0})
        bd = r["break_down"]
        self.assertAlmostEqual(bd["material_cost"], 8.0 * 1.24 * 1.8, places=2)          # part grams only
        self.assertAlmostEqual(bd["machineTime_price"], 2.5 * 100.0, places=2)            # part time only
        self.assertAlmostEqual(bd["support_cost"], 2.0 * 1.24 * 1.8 + 0.5 * 100.0, places=2)
        # Total = Fracktory's filament cost (all grams x spool price) + all hours x rate.
        self.assertAlmostEqual(r["unit_price"], 10.0 * 1.24 * 1.8 + 3.0 * 100.0, places=1)

    def test_no_supports_means_no_support_line(self):
        r = self._price({"filamentVolumeMm3": 10000.0, "supportVolumeMm3": 0.0,
                         "printTimeSeconds": 10800.0, "supportTimeS": 0.0})
        self.assertEqual(r["break_down"]["support_cost"], 0.0)
        self.assertAlmostEqual(r["unit_price"], 10.0 * 1.24 * 1.8 + 3.0 * 100.0, places=1)

    def test_support_figures_are_clamped_to_the_totals(self):
        r = self._price({"filamentVolumeMm3": 1000.0, "supportVolumeMm3": 5000.0,
                         "printTimeSeconds": 600.0, "supportTimeS": 9000.0})
        self.assertGreaterEqual(r["break_down"]["material_cost"], 0.0)
        self.assertGreaterEqual(r["break_down"]["machineTime_price"], 0.0)
