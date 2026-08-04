import unittest

from materials import load_material, PLA_DEFAULT, normalize_key


class TestSupportAngleFallback(unittest.TestCase):
    """
    Regression tests for material-aware support generation (2026-08-04):
    slicer.py's support_enable was previously a flat on/off toggle with no
    material-specific bridging threshold, even though PLA (cools fast,
    bridges well) and ABS (needs an enclosure, sags without support)
    genuinely tolerate different amounts of overhang before needing
    support. None of the real vendored material XML files carry a
    support_angle <cura:setting> override, so this fallback table injects
    one into extra_settings — which slicer.py already forwards via the
    existing "material overrides quality" mechanism, so no changes were
    needed there.
    """

    def test_pla_and_abs_get_different_support_angles(self):
        pla = load_material('PLA')
        abs_ = load_material('ABS')
        self.assertNotEqual(
            pla.extra_settings['support_angle'],
            abs_.extra_settings['support_angle'],
        )

    def test_unknown_material_gets_generic_default(self):
        profile = load_material('SomeMaterialWithNoTableEntry')
        self.assertIn('support_angle', profile.extra_settings)

    def test_no_key_falls_back_to_pla_support_angle(self):
        profile = load_material(None)
        pla = load_material('PLA')
        self.assertEqual(
            profile.extra_settings['support_angle'],
            pla.extra_settings['support_angle'],
        )

    def test_pla_default_singleton_is_never_mutated(self):
        # load_material(None) and unmatched keys both return data derived
        # from PLA_DEFAULT — must never mutate that shared module-level
        # singleton in place, or state would leak across unrelated requests.
        load_material(None)
        load_material('AnotherUnknownMaterial')
        self.assertEqual(PLA_DEFAULT.extra_settings, {})

    def test_polypropylene_resolves_via_pp_alias(self):
        # DB material is named "PolyPropylene" (normalizes to
        # "polypropylene"), but the real file is generic_pp.xml.fdm_material
        # — no naming variant of "polypropylene" itself would ever match.
        profile = load_material('PolyPropylene')
        self.assertEqual(profile.source, 'generic_pp.xml.fdm_material')
        self.assertNotEqual(profile.source, 'default')

    def test_tpu_resolves_to_fracktal_branded_file_not_generic(self):
        # "tpu" alone already resolves via generic_tpu_175.xml.fdm_material
        # (a real, valid match) — the alias must still win so the real
        # Fracktal-branded tpu85a profile is preferred over the generic one.
        profile = load_material('TPU')
        self.assertEqual(profile.source, 'fracktal_tpu85a_175.xml.fdm_material')

    def test_alias_target_still_resolves_directly(self):
        # A caller passing the underlying key directly ("tpu85a") must
        # still work, not just the DB material's own display name ("TPU").
        profile = load_material('tpu85a')
        self.assertEqual(profile.source, 'fracktal_tpu85a_175.xml.fdm_material')

    def test_genuinely_missing_materials_are_not_fabricated(self):
        # PA6/PEEK/ULTEM/ULTEM-9085 have no real vendor profile as of this
        # writing — must honestly fall back to PLA defaults (source=
        # 'default'), never silently invent plausible-looking data.
        for name in ['PA6', 'PEEK', 'ULTEM', 'ULTEM-9085']:
            profile = load_material(name)
            self.assertEqual(profile.source, 'default', f"{name} should not have a fabricated profile")

    def test_real_xml_vendor_value_would_win_if_present(self):
        # cf-nylon resolves to a real fracktal_cf-nylon_175.xml.fdm_material
        # file with real <cura:setting> overrides (speed_print, cooling) —
        # confirm those still come through untouched alongside the fallback.
        profile = load_material('cf-nylon')
        self.assertEqual(profile.source, 'fracktal_cf-nylon_175.xml.fdm_material')
        self.assertIn('support_angle', profile.extra_settings)
        # Real speed override from the XML must still be present — the
        # fallback only fills in what's missing, never overwrites.
        self.assertIn('speed_print', profile.extra_settings)


if __name__ == '__main__':
    unittest.main()
