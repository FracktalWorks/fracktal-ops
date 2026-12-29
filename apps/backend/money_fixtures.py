"""Test-fixture helper for the database-backed tests (#449 M2).

Once the paise columns are NOT NULL, a fixture that creates an order, order
item or quote line with only its rupee prices is rejected by the database.
`paise_rows(data)` fills each paise twin from its rupee value, also inside
nested `{"create": ...}` relations (an order's items)."""

from typing import Any

from app.services.money import with_paise


def paise_rows(data: Any) -> Any:
    if isinstance(data, list):
        return [paise_rows(row) for row in data]
    if isinstance(data, dict):
        for value in data.values():
            if isinstance(value, dict) and "create" in value:
                value["create"] = paise_rows(value["create"])
        return with_paise(data)
    return data
