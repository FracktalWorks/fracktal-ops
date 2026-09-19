"""
Dumps the live FastAPI app's OpenAPI schema to openapi.json.

Added 2026-09-12 as the source-of-truth step for the frontend's generated
TypeScript types (apps/frontend/src/types/api-schema.d.ts, via
`npm run generate:api-types`). Deliberately does NOT start a server or hit
the database — app.openapi() only introspects the already-registered
routes/Pydantic models, so this runs the same way in CI or a laptop with no
.env/DATABASE_URL configured.

Run from apps/backend: `uv run python export_openapi.py`
"""
import json
from main import app

if __name__ == "__main__":
    with open("openapi.json", "w") as f:
        json.dump(app.openapi(), f, indent=2)
    print("Wrote openapi.json")
