"""
Reproduce a Fracktory 5.9.13 desktop slice headlessly.

Resolves the full Cura settings stack exactly as the app layers it
(definition chain -> extruder -> nozzle variant -> material -> quality,
top wins), evaluates every "value" formula with Fracktory's own
UM.Settings.SettingFunction, then slices with Fracktory's own
CuraEngine.exe, passing every resolved setting explicitly (what the
desktop app sends its engine over Arcus).

usage: python fracktory_resolve.py <stl> [machine=julia_250] [quality=normal]
       [infill=20] [support=0] [material=fracktal_pla_175] [variant=0.4] [dump=out.json]

FC-1 verification tool (docs/FDM-COSTING-RESEARCH.md Decision block: the
machine-class record is "confirmed against a Fracktory settings dump").
Not a runtime dependency: needs a local Fracktory 5.9.13 install (Windows).
dump= writes every resolved setting that differs from stock fdmprinter --
the reference the record is diffed against. Verified 2026-09-28: phone
stand, Julia Advanced, PLA+, 50 %, lying -> 9 h 57 min / 143.1 g vs the
desktop app's 9 h 54 min / 143 g. Fracktory's CuraEngine.exe can crash
(0xC0000005) on tree supports; run the dump through the Linux slicer image
instead -- identical output when it does run.
"""
from __future__ import annotations

import ast
import configparser
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import types
import xml.etree.ElementTree as ET

if sys.version_info[:2] != (3, 11):
    # Newer Pythons break UM.Settings.SettingFunction without raising: formulas
    # quietly evaluate to None/0 (e.g. initial_bottom_layers 0, no
    # speed_support). Run it from apps/estimator: `uv run python ...`.
    raise SystemExit(f"fracktory_resolve needs Python 3.11, not {sys.version.split()[0]}")

APP = r"C:/Program Files/Fracktory 5.9.13"
RES = APP + "/share/cura/resources"
sys.path.insert(0, APP)
_lg = types.ModuleType("UM.Logger")


class _Logger:
    @staticmethod
    def log(*a, **k):
        pass

    @staticmethod
    def logException(*a, **k):
        pass


_lg.Logger = _Logger
sys.modules["UM.Logger"] = _lg
_it = types.ModuleType("UM.Settings.Interfaces")
_it.ContainerInterface = object
sys.modules["UM.Settings.Interfaces"] = _it
from UM.Settings.SettingFunction import SettingFunction  # noqa: E402


def load_def(name: str, folder: str) -> list[dict]:
    """Definition chain, base first."""
    chain = []
    while name:
        path = f"{RES}/{folder}/{name}.def.json"
        if not os.path.isfile(path):
            path = f"{RES}/definitions/{name}.def.json"
        d = json.load(open(path, encoding="utf-8"))
        chain.append(d)
        name = d.get("inherits")
    return list(reversed(chain))


def flatten(settings: dict, out: dict) -> None:
    for key, node in settings.items():
        if node.get("type") != "category":
            out.setdefault(key, {}).update({k: v for k, v in node.items() if k != "children"})
        if "children" in node:
            flatten(node["children"], out)


def props_from(chain: list[dict]) -> dict:
    props: dict = {}
    for d in chain:
        if "settings" in d:
            flatten(d["settings"], props)
        for k, v in d.get("overrides", {}).items():
            props.setdefault(k, {}).update(v)
    return props


def read_cfg(path: str) -> dict:
    cp = configparser.ConfigParser(interpolation=None)
    cp.optionxform = str
    cp.read(path, encoding="utf-8")
    return dict(cp["values"]) if cp.has_section("values") else {}


MAT_MAP = {
    "print temperature": "default_material_print_temperature",
    "heated bed temperature": "default_material_bed_temperature",
    "standby temperature": "material_standby_temperature",
    "print cooling": "cool_fan_speed",
    "retraction amount": "retraction_amount",
    "retraction speed": "retraction_speed",
    "adhesion tendency": "material_adhesion_tendency",
    "surface energy": "material_surface_energy",
    "build volume temperature": "build_volume_temperature",
}


def read_material(path: str, machine: str) -> tuple[dict, dict]:
    ns = {"m": "http://www.ultimaker.com/material", "cura": "http://www.ultimaker.com/cura"}
    root = ET.parse(path).getroot()
    vals: dict = {}
    props = {p.tag.split("}")[1]: p.text for p in root.find("m:properties", ns)}
    if props.get("diameter"):
        vals["material_diameter"] = props["diameter"]

    def apply(node):
        for s in node.findall("m:setting", ns):
            if s.get("key") in MAT_MAP:
                vals[MAT_MAP[s.get("key")]] = s.text
        for s in node.findall("cura:setting", ns):
            vals[s.get("key")] = s.text

    settings = root.find("m:settings", ns)
    apply(settings)
    for m in settings.findall("m:machine", ns):
        if any(mi.get("product") == machine for mi in m.findall("m:machine_identifier", ns)):
            apply(m)
    return vals, props


def convert(value, typ):
    if not isinstance(value, str):
        return value
    v = value.strip()
    try:
        if typ == "float":
            return float(v)
        if typ == "int":
            return int(float(v))
        if typ == "bool":
            return v.lower() in ("true", "1", "yes")
        if typ in ("[int]", "polygon", "polygons"):
            return ast.literal_eval(v)
    except (ValueError, SyntaxError):
        return v
    return v


class Stack:
    """Layers high -> low: instance containers first, definitions last."""

    def __init__(self, props: dict, instance_layers: list[dict]):
        self.props = props
        self.layers = instance_layers
        self.cache: dict = {}
        self.busy: set = set()
        self.failed: dict = {}

    def raw(self, key):
        for layer in self.layers:
            if key in layer:
                v = layer[key]
                return v[1:] if isinstance(v, str) and v.startswith("=") else v, isinstance(v, str) and v.startswith("=")
        p = self.props.get(key, {})
        if "value" in p:
            return p["value"], True
        return p.get("default_value"), False

    def value(self, key):
        if key in self.cache:
            return self.cache[key]
        if key in self.busy:
            return self.props.get(key, {}).get("default_value")
        self.busy.add(key)
        raw, is_formula = self.raw(key)
        typ = self.props.get(key, {}).get("type")
        if is_formula and isinstance(raw, str):
            try:
                val = SettingFunction(raw)(self)
            except Exception as exc:
                self.failed[key] = f"{type(exc).__name__}: {exc}"[:120]
                val = self.props.get(key, {}).get("default_value")
        else:
            val = raw
        val = convert(val, typ)
        self.busy.discard(key)
        self.cache[key] = val
        return val

    def getProperty(self, key, prop, context=None):
        if prop == "value":
            return self.value(key)
        return self.props.get(key, {}).get(prop)


def fmt(v):
    if isinstance(v, bool):
        return "True" if v else "False"
    return str(v)


def resolve(machine="julia_250", quality="normal", infill="20", support=False,
            material="fracktal_pla_175", nozzle="0.4") -> dict:
    """Every setting Fracktory resolves for this job. Returns
    {"resolved": all values, "diff": values differing from stock fdmprinter,
    "failed": formulas that raised, "mat_props": material XML properties,
    "quality_file": the per-material quality file used (None if absent)}."""
    gchain = load_def(machine, "definitions")
    gdef = gchain[-1]
    trains = {}
    for d in gchain:
        trains.update(d.get("metadata", {}).get("machine_extruder_trains", {}))
    ext_name = trains.get("0")
    echain = load_def(ext_name, "extruders")
    props = props_from(gchain)
    for k, v in props_from(echain).items():
        props.setdefault(k, {}).update(v)

    qdef = next((d.get("metadata", {}).get("quality_definition") for d in reversed(gchain)
                 if d.get("metadata", {}).get("quality_definition")), machine)
    vdir = [d for d in os.listdir(f"{RES}/variants/fracktalworks")
            if d.lower().replace(" ", "_") == gdef["name"].lower().replace(" ", "_")
            or d.lower().replace(" ", "_") == machine]
    variant_file = f"{RES}/variants/fracktalworks/{vdir[0]}/{machine}_model_{nozzle}.inst.cfg"
    variant = read_cfg(variant_file)
    mat_path = next(os.path.join(dp, f) for dp, _, fs in os.walk(f"{RES}/materials")
                    for f in fs if f == f"{material}.xml.fdm_material")
    mat_vals, mat_props = read_material(mat_path, machine)
    mat_short = {"fracktal_pla_175": "PLA"}.get(material, re.sub(r"^fracktal_|_175$", "", material).upper())
    qdir = f"{RES}/quality/{qdef}"
    qfile = next((os.path.join(dp, f) for dp, _, fs in os.walk(qdir) for f in fs
                  if f.endswith(f"_model_{nozzle}_{mat_short.lower()}_{quality}.inst.cfg")), None)
    q_ext = read_cfg(qfile) if qfile else {}
    q_glob = read_cfg(f"{qdir}/{qdef}_global_{quality}.inst.cfg")
    user = {"infill_sparse_density": infill, "support_enable": "True" if support else "False"}

    layers = [user, q_ext, mat_vals, variant, q_glob]
    st = Stack(props, layers)

    # The operators CuraApplication registers at startup (cura/CuraApplication.py:442-450).
    # One extruder, so every per-extruder lookup is this stack's own value.
    SettingFunction.registerOperator("extruderValue", lambda pos, key: st.value(key))
    SettingFunction.registerOperator("extruderValues", lambda key: [st.value(key)])
    SettingFunction.registerOperator("resolveOrValue", lambda key: st.value(key))
    SettingFunction.registerOperator("defaultExtruderPosition", lambda: "0")
    SettingFunction.registerOperator("anyExtruderWithMaterial", lambda key: "0")
    SettingFunction.registerOperator("anyExtruderNrWithOrDefault", lambda key: "0")
    SettingFunction.registerOperator("valueFromContainer", lambda key, index=0: st.value(key))
    SettingFunction.registerOperator("extruderValueFromContainer", lambda pos, key, index=0: st.value(key))

    # Engine defaults it will load itself from the -j files (default_value only).
    base_props = props_from(load_def("fdmprinter", "definitions"))
    for k, v in props_from(load_def("fdmextruder", "extruders")).items():
        base_props.setdefault(k, {}).update(v)
    engine_default = {k: convert(v.get("default_value"), v.get("type")) for k, v in base_props.items()}
    resolved = {}
    for k, p in props.items():
        if p.get("type") in (None, "category"):
            continue
        resolved[k] = st.value(k)

    diff = {k: v for k, v in resolved.items()
            if (engine_default.get(k) is None or fmt(v) != fmt(engine_default.get(k))) and v is not None and not k.startswith("machine_start_gcode")
            and not k.startswith("machine_end_gcode") and k not in ("machine_extruder_start_code", "machine_extruder_end_code")}
    return {"resolved": resolved, "diff": diff, "failed": st.failed, "mat_props": mat_props,
            "quality_file": qfile}


def main():
    stl = sys.argv[1]
    kw = dict(a.split("=", 1) for a in sys.argv[2:])
    machine = kw.get("machine", "julia_250")
    quality = kw.get("quality", "normal")
    infill = kw.get("infill", "20")
    support = kw.get("support", "0") in ("1", "true", "True")
    material = kw.get("material", "fracktal_pla_175")
    nozzle = kw.get("variant", "0.4")
    r = resolve(machine, quality, infill, support, material, nozzle)
    resolved, diff, mat_props = r["resolved"], r["diff"], r["mat_props"]

    class st:  # noqa: N801 -- keeps the report below unchanged
        failed = r["failed"]

    if kw.get("dump"):
        json.dump({k: fmt(v) for k, v in diff.items()}, open(kw["dump"], "w"), indent=0)
    env = dict(os.environ, CURA_ENGINE_SEARCH_PATH=f"{RES}/definitions;{RES}/extruders")
    out_g = tempfile.mktemp(suffix=".gcode")
    args = [f"{APP}/CuraEngine.exe", "slice", "-v", "-j", f"{RES}/definitions/fdmprinter.def.json"]
    for k, v in diff.items():
        args += ["-s", f"{k}={fmt(v)}"]
    args += ["-e0", "-j", f"{RES}/definitions/fdmextruder.def.json"]
    for k, v in diff.items():
        args += ["-s", f"{k}={fmt(v)}"]
    args += ["-l", stl, "-o", out_g]
    t0 = time.time()
    p = subprocess.run(args, env=env, capture_output=True, text=True, errors="replace", cwd=APP)
    wall = time.time() - t0
    log = p.stdout + p.stderr
    tm = re.search(r"Print time \(s\):\s*([\d.]+)", log)
    fil = re.search(r"Filament \(mm\^3\):\s*([\d.]+)", log)
    dens = float(mat_props.get("density", 1.24))
    cost_kg = float(mat_props.get("cost", 0) or 0)
    weight_kg_spool = float(mat_props.get("weight", 1000) or 1000) / 1000.0
    if not (tm and fil):
        print("ENGINE FAILED rc", p.returncode, "cmdlen", len(" ".join(args)))
        print(log[-2500:])
        return
    vol = float(fil.group(1))
    grams = vol / 1000.0 * dens
    print(json.dumps({
        "machine": machine, "material": material, "quality": quality, "infill": infill, "support": support,
        "print_time_h": round(float(tm.group(1)) / 3600.0, 2), "filament_mm3": round(vol, 1), "grams": round(grams, 1),
        "fracktory_material_cost": round(grams / 1000.0 * cost_kg / weight_kg_spool, 2), "material_cost_per_kg": cost_kg,
        "settings_passed": len(diff), "formula_failures": len(st.failed), "failed_sample": dict(list(st.failed.items())[:8]), "engine_wall_s": round(wall, 1),
        "key_settings": {k: resolved.get(k) for k in (
            "layer_height", "layer_height_0", "line_width", "wall_line_count", "top_layers", "bottom_layers",
            "infill_pattern", "speed_print", "speed_wall_0", "speed_wall_x", "speed_topbottom", "speed_infill",
            "speed_travel", "speed_layer_0", "speed_support", "support_structure", "adhesion_type", "brim_line_count",
            "retraction_amount", "cool_min_layer_time", "cool_min_speed", "acceleration_enabled", "material_print_temperature")},
    }, indent=1, default=str))


if __name__ == "__main__":
    main()
