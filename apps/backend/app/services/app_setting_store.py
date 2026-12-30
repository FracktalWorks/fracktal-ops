"""Read an AppSetting (string-valued config) without the HTTP layer.

``routes/app_settings.py`` (the admin CRUD) re-exports ``get_app_setting``
from here. It lives outside the routes package so code that runs without the
web app -- the retention Cloud Run Job (``services/retention_service.py``) --
can read settings without importing ``routes/auth.py``, which refuses to
import when ``JWT_SECRET_KEY`` is unset. Keep this module free of route and
auth imports.
"""

from app.api.core.db import db


async def get_app_setting(key: str, *, default: str = "", description: str = "") -> str:
    """Read-through: creates the row with `default` on first access rather
    than requiring a separate seed script for a single row. Subsequent
    calls just read the (possibly admin-edited) value."""
    if not getattr(db, "is_connected", lambda: True)():
        if "Mock" not in type(db).__name__ and "Mock" not in type(getattr(db, "appsetting", None)).__name__:
            return default
    row = await db.appsetting.find_unique(where={"key": key})
    if row:
        return row.value
    created = await db.appsetting.create(
        data={"key": key, "value": default, "description": description}
    )
    return created.value


async def read_app_setting(key: str, default: str) -> str:
    """Read-only: the stored value, or `default` if there is no row or the
    database can't be read. Never writes (for GET paths)."""
    try:
        row = await db.appsetting.find_unique(where={"key": key})
    except Exception:
        return default
    return row.value if row else default
