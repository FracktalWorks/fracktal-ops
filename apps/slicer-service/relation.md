# Fracktal Slicer Profile, Variant, Layer Height & Quality Relations Map

> **Generated:** 2026-08-04  
> **Target Service:** `apps/slicer-service`  
> **Scope:** Profiles (`resources/profiles`), Quality Profiles (`resources/quality`), Variants (`resources/profiles/*/Variants`)

---

## 1. System Architecture & Resolution Hierarchy

In the CuraEngine / Fracktal slicing pipeline, slicing parameters are resolved through a layered hierarchical inheritance model:

```mermaid
graph TD
    A["Base Definition<br/>(fdmprinter / base_fracktal_printer.def.json)"] --> B["Printer Machine Definition<br/>(resources/profiles/&lt;Family&gt;/Definition/&lt;machine&gt;.def.json)"]
    B --> C["Extruder Definition<br/>(resources/profiles/Extruders/&lt;extruder&gt;.def.json)"]
    C --> D["Variant Configuration<br/>(resources/profiles/&lt;Family&gt;/Variants/&lt;Model&gt;/*.inst.cfg)"]
    D --> E["Global Quality Profile<br/>(resources/quality/base_fracktal_printer/*.inst.cfg)"]
    E --> F["Material Quality Profile<br/>(resources/quality/base_fracktal_printer/&lt;Material&gt;/&lt;Variant&gt;/*.inst.cfg)"]
    F --> G["Material Definition Overrides<br/>(profiles/materials/*.xml.fdm_material)"]
    G --> H["User Request Overrides<br/>(API /analyze Form / JSON parameters)"]
```

### Inheritance & Override Rules:
1. **Base & Machine Definition (`.def.json`)**: Defines kinematics, bed shape, width/depth/height build volume, heated chamber, and extruder train references.
2. **Variant (`.inst.cfg`)**: Hardware-specific nozzle configuration (`machine_nozzle_size`), initial layer height (`layer_height_0`), nozzle tip diameter, skin overlap, and thermal zone characteristics.
3. **Global Quality (`.inst.cfg`)**: Sets the nominal `layer_height` and global quality tier metadata (`quality_type`).
4. **Material Quality (`.inst.cfg`)**: Links a specific material key + nozzle variant to the active quality tier.
5. **Material XML (`.xml.fdm_material`)**: Overrides physical properties (`density_g_cm3`, `diameter_mm`, print/bed temperatures, fan speeds).
6. **User Request (`API Form`)**: Direct user overrides (`infillPercent`, `layerHeight`, `speedPrint`, `supportEnabled`).

---

## 2. Printer Families, Definitions & Build Volumes

The slicer service currently maintains **18 machine definitions** grouped across **5 canonical families**:

| Printer Family | Definition File | Display / Machine Name | Build Volume $(W \times D \times H)$ | Quality Definition | Extruder Trains |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **`Julia`** | `julia_200.def.json` | Julia 200 | $200 \times 200 \times 200\text{ mm}$ | `base_fracktal_printer` | 1 Extruder (`base_fracktal_extruder_0`) |
| | `julia_250.def.json` | Julia 250 | $250 \times 250 \times 300\text{ mm}$ | `base_fracktal_printer` | 1 Extruder (`base_fracktal_extruder_0`) |
| | `julia_advanced.def.json` | Julia Advanced | $200 \times 200 \times 200\text{ mm}$ | `base_fracktal_printer` | 1 Extruder (`base_fracktal_extruder_0`) |
| | `julia_extended.def.json` | Julia Extended | $250 \times 250 \times 300\text{ mm}$ | `base_fracktal_printer` | 1 Extruder (`base_fracktal_extruder_0`) |
| | `julia_intermediate.def.json` | Julia Classic | $200 \times 200 \times 200\text{ mm}$ | `base_fracktal_printer` | 1 Extruder (`base_fracktal_extruder_0`) |
| | `julia_plus.def.json` | Julia Plus | $210 \times 250 \times 260\text{ mm}$ | `base_fracktal_printer` | 1 Extruder (`base_fracktal_extruder_0`) |
| | `julia_pro_dual.def.json` | Julia Pro Dual ABL | $370 \times 395 \times 400\text{ mm}$ | `base_fracktal_printer` | 2 Extruders (`..._extruder_0`, `..._extruder_1`) |
| | `julia_pro_single.def.json`| Julia Pro Single ABL | $400 \times 400 \times 400\text{ mm}$ | `base_fracktal_printer` | 1 Extruder (`base_fracktal_extruder_0`) |
| **`Dragon`** | `dragon_400.def.json` | Dragon 400 | $410 \times 300 \times 400\text{ mm}$ | `base_fracktal_printer` | 1 Extruder (`base_fracktal_extruder_0`) |
| | `dragon_500.def.json` | Dragon 500 | $510 \times 400 \times 400\text{ mm}$ | `base_fracktal_printer` | 1 Extruder (`base_fracktal_extruder_0`) |
| | `dragon_700.def.json` | Dragon 700 | $710 \times 600 \times 400\text{ mm}$ | `base_fracktal_printer` | 1 Extruder (`base_fracktal_extruder_0`) |
| **`Snowflake`** | `snowflake.def.json` | Snowflake | $200 \times 200 \times 200\text{ mm}$ | `base_fracktal_printer` | 1 Extruder (`base_fracktal_extruder_0`) |
| **`Twin-Dragon`** | `twin_dragon_300.def.json` | Twin Dragon 300 | $400 \times 300 \times 400\text{ mm}$ | `base_fracktal_printer` | 2 Extruders (IDEX) |
| | `twin_dragon_400.def.json` | Twin Dragon 400 | $500 \times 400 \times 400\text{ mm}$ | `base_fracktal_printer` | 2 Extruders (IDEX) |
| | `twin_dragon_600.def.json` | Twin Dragon 600 | $700 \times 600 \times 400\text{ mm}$ | `base_fracktal_printer` | 2 Extruders (IDEX) |
| | `twin_dragon_600x300.def.json` | Twin Dragon 600 x 300 | $600 \times 300 \times 400\text{ mm}$ | `base_fracktal_printer` | 2 Extruders (IDEX) |
| **`Volterra`** | `volterra_300_alf.def.json` | Volterra 300 ALF | $300 \times 300 \times 400\text{ mm}$ | `base_fracktal_printer` | 1 Extruder (`base_fracktal_extruder_0`) |
| | `volterra_dual.def.json` | Volterra 400 | $400 \times 400 \times 400\text{ mm}$ | `base_fracktal_printer` | 2 Extruders (Dual) |

---

## 3. Printer Variants & Nozzle Configuration Catalog

Each printer directory under `resources/profiles/<Family>/Variants/` contains dedicated `.inst.cfg` profiles for each supported nozzle diameter:

### 3.1 Julia Family

| Variant Subfolder | Variant File | Display Name | Nozzle Size (`machine_nozzle_size`) | Initial Layer Height (`layer_height_0`) | Skin Overlap (`skin_overlap`) | Heat Zone Length |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Julia 200** | `julia_200_model_0.25.inst.cfg` | Model 0.25 mm | $0.25\text{ mm}$ | $0.20\text{ mm}$ | $15\%$ | $12\text{ mm}$ |
| | `julia_200_model_0.4.inst.cfg` | Model 0.4 mm | $0.40\text{ mm}$ | $0.30\text{ mm}$ | $12\%$ | $12\text{ mm}$ |
| | `julia_200_model_0.6.inst.cfg` | Model 0.6 mm | $0.60\text{ mm}$ | $0.30\text{ mm}$ | $9\%$ | $12\text{ mm}$ |
| **Julia 250** | `julia_250_model_0.25.inst.cfg` | Model 0.25 mm | $0.25\text{ mm}$ | $0.20\text{ mm}$ | $15\%$ | $12\text{ mm}$ |
| | `julia_250_model_0.4.inst.cfg` | Model 0.4 mm | $0.40\text{ mm}$ | $0.30\text{ mm}$ | $12\%$ | $12\text{ mm}$ |
| | `julia_250_model_0.6.inst.cfg` | Model 0.6 mm | $0.60\text{ mm}$ | $0.30\text{ mm}$ | $9\%$ | $12\text{ mm}$ |
| **Julia Advanced** | `julia_advanced_model_0.25.inst.cfg` | Model 0.25 mm | $0.25\text{ mm}$ | $0.20\text{ mm}$ | $20\%$ | $12\text{ mm}$ |
| | `julia_advanced_model_0.4.inst.cfg` | Model 0.4 mm | $0.40\text{ mm}$ | $0.30\text{ mm}$ | $15\%$ | $12\text{ mm}$ |
| | `julia_advanced_model_0.6.inst.cfg` | Model 0.6 mm | $0.60\text{ mm}$ | $0.30\text{ mm}$ | $10\%$ | $12\text{ mm}$ |
| **Julia Extended** | `julia_extended_model_0.25.inst.cfg` | Model 0.25 mm | $0.25\text{ mm}$ | $0.20\text{ mm}$ | $20\%$ | $12\text{ mm}$ |
| | `julia_extended_model_0.4.inst.cfg` | Model 0.4 mm | $0.40\text{ mm}$ | $0.30\text{ mm}$ | $15\%$ | $12\text{ mm}$ |
| | `julia_extended_model_0.6.inst.cfg` | Model 0.6 mm | $0.60\text{ mm}$ | $0.30\text{ mm}$ | $10\%$ | $12\text{ mm}$ |
| **Julia Intermediate** | `julia_intermediate_model_0.25.inst.cfg` | Model 0.25 mm | $0.25\text{ mm}$ | $0.20\text{ mm}$ | $20\%$ | $12\text{ mm}$ |
| | `julia_intermediate_model_0.4.inst.cfg` | Model 0.4 mm | $0.40\text{ mm}$ | $0.30\text{ mm}$ | $15\%$ | $12\text{ mm}$ |
| | `julia_intermediate_model_0.6.inst.cfg` | Model 0.6 mm | $0.60\text{ mm}$ | $0.30\text{ mm}$ | $10\%$ | $12\text{ mm}$ |
| **Julia Plus** | `julia_plus_model_0.25.inst.cfg` | Model 0.25 mm | $0.25\text{ mm}$ | $0.20\text{ mm}$ | $20\%$ | $12\text{ mm}$ |
| | `julia_plus_model_0.4.inst.cfg` | Model 0.4 mm | $0.40\text{ mm}$ | $0.30\text{ mm}$ | $15\%$ | $12\text{ mm}$ |
| | `julia_plus_model_0.6.inst.cfg` | Model 0.6 mm | $0.60\text{ mm}$ | $0.30\text{ mm}$ | $10\%$ | $12\text{ mm}$ |
| **Julia Pro Dual** | `julia_pro_dual_model_0.4.inst.cfg` | Model 0.4 mm | $0.40\text{ mm}$ | $0.30\text{ mm}$ | $15\%$ | $20\text{ mm}$ |
| | `julia_pro_dual_model_0.6.inst.cfg` | Model 0.6 mm | $0.60\text{ mm}$ | $0.30\text{ mm}$ | $10\%$ | $20\text{ mm}$ |
| | `julia_pro_dual_model_0.8.inst.cfg` | Model 0.8 mm | $0.80\text{ mm}$ | $0.30\text{ mm}$ | $5\%$ | $20\text{ mm}$ |
| | `julia_pro_dual_model_1.0.inst.cfg` | Model 1.0 mm | $1.00\text{ mm}$ | $0.50\text{ mm}$ | $2\%$ | $20\text{ mm}$ |
| **Julia Pro Single** | `julia_pro_single_model_0.4.inst.cfg` | Model 0.4 mm | $0.40\text{ mm}$ | $0.30\text{ mm}$ | $15\%$ | $20\text{ mm}$ |
| | `julia_pro_single_model_0.6.inst.cfg` | Model 0.6 mm | $0.60\text{ mm}$ | $0.30\text{ mm}$ | $10\%$ | $20\text{ mm}$ |
| | `julia_pro_single_model_0.8.inst.cfg` | Model 0.8 mm | $0.80\text{ mm}$ | $0.30\text{ mm}$ | $5\%$ | $20\text{ mm}$ |
| | `julia_pro_single_model_1.0.inst.cfg` | Model 1.0 mm | $1.00\text{ mm}$ | $0.50\text{ mm}$ | $2\%$ | $20\text{ mm}$ |

---

### 3.2 Dragon Family

| Variant Subfolder | Variant File | Display Name | Nozzle Size (`machine_nozzle_size`) | Initial Layer Height (`layer_height_0`) | Skin Overlap (`skin_overlap`) | Heat Zone Length |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Dragon 400** | `dragon_400_model_0.4.inst.cfg` | Model 0.4 mm | $0.40\text{ mm}$ | $0.30\text{ mm}$ | $12\%$ | $20\text{ mm}$ |
| | `dragon_400_model_0.6.inst.cfg` | Model 0.6 mm | $0.60\text{ mm}$ | $0.30\text{ mm}$ | $9\%$ | $20\text{ mm}$ |
| | `dragon_400_model_0.8.inst.cfg` | Model 0.8 mm | $0.80\text{ mm}$ | $0.30\text{ mm}$ | $5\%$ | $20\text{ mm}$ |
| | `dragon_400_model_1.0.inst.cfg` | Model 1.0 mm | $1.00\text{ mm}$ | $0.30\text{ mm}$ | $2\%$ | $20\text{ mm}$ |
| **Dragon 500** | `dragon_500_model_0.4.inst.cfg` | Model 0.4 mm | $0.40\text{ mm}$ | $0.30\text{ mm}$ | $12\%$ | $20\text{ mm}$ |
| | `dragon_500_model_0.6.inst.cfg` | Model 0.6 mm | $0.60\text{ mm}$ | $0.30\text{ mm}$ | $9\%$ | $20\text{ mm}$ |
| | `dragon_500_model_0.8.inst.cfg` | Model 0.8 mm | $0.80\text{ mm}$ | $0.30\text{ mm}$ | $5\%$ | $20\text{ mm}$ |
| | `dragon_500_model_1.0.inst.cfg` | Model 1.0 mm | $1.00\text{ mm}$ | $0.30\text{ mm}$ | $2\%$ | $20\text{ mm}$ |
| **Dragon 700** | `dragon_700_model_0.4.inst.cfg` | Model 0.4 mm | $0.40\text{ mm}$ | $0.30\text{ mm}$ | $12\%$ | $20\text{ mm}$ |
| | `dragon_700_model_0.6.inst.cfg` | Model 0.6 mm | $0.60\text{ mm}$ | $0.30\text{ mm}$ | $9\%$ | $20\text{ mm}$ |
| | `dragon_700_model_0.8.inst.cfg` | Model 0.8 mm | $0.80\text{ mm}$ | $0.30\text{ mm}$ | $5\%$ | $20\text{ mm}$ |
| | `dragon_700_model_1.0.inst.cfg` | Model 1.0 mm | $1.00\text{ mm}$ | $0.30\text{ mm}$ | $2\%$ | $20\text{ mm}$ |

---

### 3.3 Snowflake Family

| Variant Subfolder | Variant File | Display Name | Nozzle Size (`machine_nozzle_size`) | Initial Layer Height (`layer_height_0`) | Skin Overlap (`skin_overlap`) | Heat Zone Length |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Snowflake** | `snowflake_model_0.25.inst.cfg` | Model 0.25 mm | $0.25\text{ mm}$ | $0.20\text{ mm}$ | $20\%$ | $12\text{ mm}$ |
| | `snowflake_model_0.4.inst.cfg` | Model 0.4 mm | $0.40\text{ mm}$ | $0.30\text{ mm}$ | $15\%$ | $12\text{ mm}$ |
| | `snowflake_model_0.6.inst.cfg` | Model 0.6 mm | $0.60\text{ mm}$ | $0.30\text{ mm}$ | $10\%$ | $12\text{ mm}$ |

---

### 3.4 Twin Dragon Family (IDEX)

| Variant Subfolder | Variant File | Display Name | Nozzle Size (`machine_nozzle_size`) | Initial Layer Height (`layer_height_0`) | Skin Overlap (`skin_overlap`) | Heat Zone Length |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Twin Dragon 300** | `twin_dragon_300_model_0.4.inst.cfg` | Model 0.4 mm | $0.40\text{ mm}$ | $0.30\text{ mm}$ | $12\%$ | $20\text{ mm}$ |
| | `twin_dragon_300_model_0.6.inst.cfg` | Model 0.6 mm | $0.60\text{ mm}$ | $0.30\text{ mm}$ | $9\%$ | $20\text{ mm}$ |
| | `twin_dragon_300_model_0.8.inst.cfg` | Model 0.8 mm | $0.80\text{ mm}$ | $0.30\text{ mm}$ | $5\%$ | $20\text{ mm}$ |
| | `twin_dragon_300_model_1.0.inst.cfg` | Model 1.0 mm | $1.00\text{ mm}$ | $0.30\text{ mm}$ | $2\%$ | $20\text{ mm}$ |
| **Twin Dragon 400** | `twin_dragon_400_model_0.4.inst.cfg` | Model 0.4 mm | $0.40\text{ mm}$ | $0.30\text{ mm}$ | $12\%$ | $20\text{ mm}$ |
| | `twin_dragon_400_model_0.6.inst.cfg` | Model 0.6 mm | $0.60\text{ mm}$ | $0.30\text{ mm}$ | $9\%$ | $20\text{ mm}$ |
| | `twin_dragon_400_model_0.8.inst.cfg` | Model 0.8 mm | $0.80\text{ mm}$ | $0.30\text{ mm}$ | $5\%$ | $20\text{ mm}$ |
| | `twin_dragon_400_model_1.0.inst.cfg` | Model 1.0 mm | $1.00\text{ mm}$ | $0.30\text{ mm}$ | $2\%$ | $20\text{ mm}$ |
| **Twin Dragon 600** | `twin_dragon_600_model_0.4.inst.cfg` | Model 0.4 mm | $0.40\text{ mm}$ | $0.30\text{ mm}$ | $12\%$ | $20\text{ mm}$ |
| | `twin_dragon_600_model_0.6.inst.cfg` | Model 0.6 mm | $0.60\text{ mm}$ | $0.30\text{ mm}$ | $9\%$ | $20\text{ mm}$ |
| | `twin_dragon_600_model_0.8.inst.cfg` | Model 0.8 mm | $0.80\text{ mm}$ | $0.30\text{ mm}$ | *None* | $20\text{ mm}$ |
| | `twin_dragon_600_model_1.0.inst.cfg` | Model 1.0 mm | $1.00\text{ mm}$ | $0.30\text{ mm}$ | $2\%$ | $20\text{ mm}$ |
| **Twin Dragon 600x300**| `twin_dragon_600x300_model_0.4.inst.cfg` | Model 0.4 mm | $0.40\text{ mm}$ | $0.30\text{ mm}$ | $15\%$ | $20\text{ mm}$ |
| | `twin_dragon_600x300_model_0.6.inst.cfg` | Model 0.6 mm | $0.60\text{ mm}$ | $0.30\text{ mm}$ | $10\%$ | $20\text{ mm}$ |
| | `twin_dragon_600x300_model_0.8.inst.cfg` | Model 0.8 mm | $0.80\text{ mm}$ | $0.30\text{ mm}$ | $5\%$ | $20\text{ mm}$ |
| | `twin_dragon_600x300_model_1.0.inst.cfg` | Model 1.0 mm | $1.00\text{ mm}$ | $0.50\text{ mm}$ | $2\%$ | $20\text{ mm}$ |

---

### 3.5 Volterra Family (High-Temp / ALF)

| Variant Subfolder | Variant File | Display Name | Nozzle Size (`machine_nozzle_size`) | Initial Layer Height (`layer_height_0`) | Skin Overlap (`skin_overlap`) | Heat Zone Length |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Volterra 300 Alf** | `volterra_300_alf_model_0.4.inst.cfg` | Model 0.4 mm | $0.40\text{ mm}$ | $0.30\text{ mm}$ | $12\%$ | $20\text{ mm}$ |
| | `volterra_300_alf_model_0.6.inst.cfg` | Model 0.6 mm | $0.60\text{ mm}$ | $0.30\text{ mm}$ | $9\%$ | $20\text{ mm}$ |
| | `volterra_300_alf_model_0.8.inst.cfg` | Model 0.8 mm | $0.80\text{ mm}$ | $0.30\text{ mm}$ | $5\%$ | $20\text{ mm}$ |
| | `volterra_300_alf_model_1.0.inst.cfg` | Model 1.0 mm | $1.00\text{ mm}$ | $0.30\text{ mm}$ | $2\%$ | $20\text{ mm}$ |
| **Volterra 400** | `volterra_dual_model_0.4.inst.cfg` | Model 0.4 mm | $0.40\text{ mm}$ | $0.30\text{ mm}$ | $15\%$ | $20\text{ mm}$ |
| | `volterra_dual_model_0.6.inst.cfg` | Model 0.6 mm | $0.60\text{ mm}$ | $0.30\text{ mm}$ | $10\%$ | $20\text{ mm}$ |
| | `volterra_dual_model_0.8.inst.cfg` | Model 0.8 mm | $0.80\text{ mm}$ | $0.30\text{ mm}$ | $5\%$ | $20\text{ mm}$ |
| | `volterra_dual_model_1.0.inst.cfg` | Model 1.0 mm | $1.00\text{ mm}$ | $0.50\text{ mm}$ | $2\%$ | $20\text{ mm}$ |

---

## 4. Global Quality Profiles & Layer Height

The base quality system (`resources/quality/base_fracktal_printer/`) defines **7 canonical global quality tiers**:

| Quality Key / Tier | Quality Display Name | Layer Height (`layer_height`) | Profile Weight (Sorting) | Definition Reference |
| :--- | :--- | :--- | :--- | :--- |
| **`micro`** | Micro | **$0.08\text{ mm}$** ($80\,\mu\text{m}$) | `3` | `base_fracktal_printer_global_micro.inst.cfg` |
| **`ultra`** | Ultra | **$0.10\text{ mm}$** ($100\,\mu\text{m}$) | `2` | `base_fracktal_printer_global_ultra.inst.cfg` |
| **`high`** | High | **$0.15\text{ mm}$** ($150\,\mu\text{m}$) | `1` | `base_fracktal_printer_global_high.inst.cfg` |
| **`normal`** | Normal | **$0.20\text{ mm}$** ($200\,\mu\text{m}$) | `0` (Default) | `base_fracktal_printer_global_normal.inst.cfg` |
| **`low`** | Low | **$0.30\text{ mm}$** ($300\,\mu\text{m}$) | `-1` | `base_fracktal_printer_global_low.inst.cfg` |
| **`coarse`** | Coarse | **$0.40\text{ mm}$** ($400\,\mu\text{m}$) | `-2` | `base_fracktal_printer_global_coarse.inst.cfg` |
| **`extra_coarse`** | Extra Coarse | **$0.50\text{ mm}$** ($500\,\mu\text{m}$) | `-3` | `base_fracktal_printer_global_extra_coarse.inst.cfg` |

---

## 5. Material Quality Profiles Matrix

Under `resources/quality/base_fracktal_printer/<Material>/<Nozzle_Variant>/`, the slicer contains dedicated quality bindings for **14 materials**:

| Material Name | Supported Nozzle Variants | Available Quality Tiers | Material Key in XML |
| :--- | :--- | :--- | :--- |
| **`ABS`** | $0.25,\,0.4,\,0.6,\,0.8,\,1.0\text{ mm}$ | `ultra`, `high`, `normal`, `low` | `fracktal_abs_175` |
| **`BVOH`** | $0.25,\,0.4,\,0.6,\,0.8,\,1.0\text{ mm}$ | `ultra`, `high`, `normal`, `low` | `fracktal_aquatek-bvoh_175` |
| **`Breakaway`** | $0.25,\,0.4,\,0.6,\,0.8,\,1.0\text{ mm}$ | `ultra`, `high`, `normal`, `low` | `fracktal_breakaway_175` |
| **`CF-Nylon`** | $0.25,\,0.4,\,0.6,\,0.8,\,1.0\text{ mm}$ | `ultra`, `high`, `normal`, `low` | `fracktal_cf-nylon_175` |
| **`HIPS`** | $0.25,\,0.4,\,0.6,\,0.8,\,1.0\text{ mm}$ | `ultra`, `high`, `normal`, `low` | `fracktal_hips_175` |
| **`Nylon`** | $0.25,\,0.4,\,0.6,\,0.8,\,1.0\text{ mm}$ | `ultra`, `high`, `normal`, `low` | `fracktal_nylon_175` |
| **`PC`** | $0.25,\,0.4,\,0.6,\,0.8,\,1.0\text{ mm}$ | `ultra`, `high`, `normal`, `low` | `fracktal_pc_175` |
| **`PEEK`** | $0.25,\,0.4,\,0.6,\,0.8,\,1.0\text{ mm}$ | `ultra`, `high`, `normal`, `low` | `fracktal_peek_175` |
| **`PETG`** | $0.25,\,0.4,\,0.6,\,0.8,\,1.0\text{ mm}$ | `ultra`, `high`, `normal`, `low` | `fracktal_petg_175` |
| **`PLA`** | $0.25\text{ mm}$ | `ultra`, `high`, `fine` (normal) | `fracktal_pla_175` |
| | $0.4\text{ mm}$ | `ultra`, `high`, `normal`, `low` | `fracktal_pla_175` |
| | $0.6,\,0.8,\,1.0\text{ mm}$ | `ultra`, `high`, `normal`, `low`, `coarse` | `fracktal_pla_175` |
| **`PVA`** | $0.25,\,0.4,\,0.6,\,0.8,\,1.0\text{ mm}$ | `ultra`, `high`, `normal`, `low` | `fracktal_pva_175` |
| **`TPU 85A`** | $0.25,\,0.4,\,0.6,\,0.8,\,1.0\text{ mm}$ | `ultra`, `high`, `normal`, `low` | `fracktal_tpu85a_175` |
| **`TPU 95A`** | $0.25,\,0.4,\,0.6,\,0.8,\,1.0\text{ mm}$ | `ultra`, `high`, `normal`, `low` | `fracktal_tpu95a_175` |
| **`ULTEM 9085`** | $0.25,\,0.4,\,0.6,\,0.8,\,1.0\text{ mm}$ | `ultra`, `high`, `normal`, `low` | `fracktal_ultem9085_175` |

---

## 6. Nozzle vs Layer Height Compatibility Matrix & Selection Rules

### Physical Slicing Rules (FDM Mechanics):
- **Minimum Safe Layer Height:** $h_{\min} \approx 0.20 \times d_{\text{nozzle}}$ (Prevents back-pressure & nozzle clogging).
- **Maximum Safe Layer Height:** $h_{\max} \approx 0.75 \times d_{\text{nozzle}}$ (Ensures inter-layer adhesion & bond strength).
- **Initial Layer Height (`layer_height_0`):** Typically set to $0.20\text{ mm}$ – $0.30\text{ mm}$ (or $0.50\text{ mm}$ for $\ge 1.0\text{ mm}$ nozzles) to absorb bed deviations.

### Compatibility Table:

| Nozzle Diameter | Valid Quality Tiers | Compatible Layer Heights | Default Layer Height | Recommended Usage |
| :---: | :--- | :--- | :---: | :--- |
| **$0.25\text{ mm}$** | `micro`, `ultra`, `high`, `normal` | $0.05\text{ mm} - 0.18\text{ mm}$ | **$0.10\text{ mm}$** | High-precision miniature features, text, dental |
| **$0.40\text{ mm}$** | `micro`, `ultra`, `high`, `normal`, `low` | $0.08\text{ mm} - 0.30\text{ mm}$ | **$0.20\text{ mm}$** | Standard engineering prototype, general FDM |
| **$0.60\text{ mm}$** | `high`, `normal`, `low`, `coarse` | $0.15\text{ mm} - 0.45\text{ mm}$ | **$0.30\text{ mm}$** | Balanced speed + structural strength, carbon fiber |
| **$0.80\text{ mm}$** | `normal`, `low`, `coarse`, `extra_coarse`| $0.20\text{ mm} - 0.60\text{ mm}$ | **$0.40\text{ mm}$** | Fast industrial enclosures, large functional jigs |
| **$1.00\text{ mm}$** | `low`, `coarse`, `extra_coarse` | $0.30\text{ mm} - 0.75\text{ mm}$ | **$0.50\text{ mm}$** | High-speed rapid prototyping, large build volumes |

---

## 7. Large-Format / Pellet Extrusion Matrix (`penrose_pellet_quality`)

For large-scale pellet extruders (`resources/quality/penrose_pellet_quality/`), quality profiles are calibrated directly by layer height steps:

| Profile Filename | Profile Display Name | Layer Height | Quality Type Identifier |
| :--- | :--- | :---: | :--- |
| `penrose_pellet_global_pellet_020.inst.cfg` | Ultra Fine - 0.2mm | $0.20\text{ mm}$ | `pellet_020` |
| `penrose_pellet_global_pellet_030.inst.cfg` | Extra Fine - 0.3mm | $0.30\text{ mm}$ | `pellet_030` |
| `penrose_pellet_global_pellet_040.inst.cfg` | Fine - 0.4mm | $0.40\text{ mm}$ | `pellet_040` |
| `penrose_pellet_global_pellet_050.inst.cfg` | Medium Fine - 0.5mm | $0.50\text{ mm}$ | `pellet_050` |
| `penrose_pellet_global_pellet_060.inst.cfg` | Medium - 0.6mm | $0.60\text{ mm}$ | `pellet_060` |
| `penrose_pellet_global_pellet_080.inst.cfg` | Standard - 0.8mm | $0.80\text{ mm}$ | `pellet_080` |
| `penrose_pellet_global_pellet_100.inst.cfg` | Coarse - 1.0mm | $1.00\text{ mm}$ | `pellet_100` |
| `penrose_pellet_global_pellet_120.inst.cfg` | Extra Coarse - 1.2mm | $1.20\text{ mm}$ | `pellet_120` |
| `penrose_pellet_global_pellet_160.inst.cfg` | Draft - 1.6mm | $1.60\text{ mm}$ | `pellet_160` |
| `penrose_pellet_global_pellet_200.inst.cfg` | Extra Draft - 2.0mm | $2.00\text{ mm}$ | `pellet_200` |
| `penrose_pellet_global_pellet_240.inst.cfg` | Rapid - 2.4mm | $2.40\text{ mm}$ | `pellet_240` |

---

## 8. Verified Anomalies & Resolved Discrepancies

During full-directory parsing, the following observations and fixes were recorded:

1. **Fixed Syntax Error in ABS 0.4 High Profile**:
   - `resources/quality/base_fracktal_printer/ABS/Model 0.4 mm/base_fracktal_printer_model_0.4_abs_high.inst.cfg` contained a stray character `N` on line 16, breaking `configparser` and CuraEngine.
   - **Status:** Resolved & cleaned.
2. **Naming Alignment (`Twin-Dragon` vs `Twin Dragon`)**:
   - Disk folder is `Twin-Dragon`, definitions are `twin_dragon_*.def.json`, and variant folders are `Twin Dragon 300`, etc.
   - Handled cleanly via the normalization layer in `profiles.py`.
3. **Julia Classic Definition**:
   - `julia_intermediate.def.json` has `name = "Julia Classic"`.
