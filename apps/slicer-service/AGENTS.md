# apps/slicer-service — agent contract

Owns real FDM slicing: geometry summary (`geometry.py`), printer/extruder/quality/
material profile resolution (`profiles.py`, `materials.py`, `def_json_resolver.py`,
`machine_classes.py`), the CuraEngine command line (`cura_command.py`, `slicer.py`)
and parsing print time/mass/filament from its output. The backend prices from
these numbers, so a change here changes customer prices. Load the
`slicer-service` skill (`.claude/skills/slicer-service/SKILL.md`) before editing.

## Commands (from `apps/slicer-service`)

- Setup: `uv sync --frozen`
- One suite: `uv run python -m unittest test_geometry.py` (76 tests, ~8 s)
- All (what CI runs): `uv run python -m unittest discover -p "test_*.py"`
- Real slicing needs the CuraEngine binary under `bin/` (see `Dockerfile`);
  unit tests don't.

## Rules

- Don't edit `resources/` (vendored Cura definitions) or `bin/` (CuraEngine and
  extracted AppImage).
- Settings precedence is fixed: printer/extruder defs → quality profile →
  material `<cura:setting>` → explicit caller overrides. Keep it.
- Headless CuraEngine doesn't evaluate profile `"value"` formulas; set explicit
  values (see `docs/FDM-COSTING-RESEARCH.md`) instead of relying on them.
- Changing the Docker image or Cloud Run flags is a deploy change: say so in the
  PR. `deploy.yml` ships it on merge.
- `/analyze` takes the model as `file` (bytes) or as `storageKey` (the backend's
  `quote/<sha256>.stl` / `order/<sha256>.stl`, streamed from `GCS_BUCKET` by
  `storage_source.py`). Keep the key pattern strict: the service must never
  read any other object. The DFM engine has its own copy of that module. A
  failed key read answers with `error_code` `STORAGE_*` (`_storage_error`):
  the backend reads it to send the part to staff without counting a slicer
  outage, so don't change those codes without the backend's
  `engine_storage.py`.
