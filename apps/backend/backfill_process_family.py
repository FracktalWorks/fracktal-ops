"""
One-time backfill for the per-process schema redesign's new `family` column
on Process/Printer/Material.

WHY THIS EXISTS: schema.prisma now declares `Process.family` as a required
ProcessFamily enum with no default. Postgres can't add a NOT NULL column
with no default to a table that already has rows — whoever applies this
migration against a real database (no local .env/DB credentials exist in
this environment to do it here, see CLAUDE.md P0 #1's standing gap) needs
to run the migration in two steps:

  1. Add `family` as a NULLABLE column first (temporarily, via a manual
     migration edit or `prisma db push` against a schema with `family
     ProcessFamily?`), then run this script.
  2. Once every Process row has a real value (this script prints any it
     couldn't resolve — those need manual admin assignment), alter the
     column to NOT NULL (matching schema.prisma as committed) and re-run
     `prisma db push`/`migrate deploy`.

Printer and Material are lower-risk: their `family` column has
`@default(fdm)` in the schema, so a straightforward `prisma db push` can add
it directly without a two-step dance — every existing row becomes `fdm`
automatically, which is honest today (every existing printer/material really
is FDM equipment). This script still updates them explicitly for auditability
(so "why is this fdm" has a clear log line) rather than relying silently on
the DB default.

Idempotent: only touches rows, doesn't re-run anything destructive. Run:
    uv run python backfill_process_family.py
"""

import asyncio

from prisma import Prisma
from prisma.enums import ProcessFamily

from app.services.process_models import resolve_process_family


async def main() -> None:
    db = Prisma()
    await db.connect()

    resolved = 0
    unresolved: list[str] = []

    processes = await db.process.find_many()
    for p in processes:
        family = resolve_process_family(p.name) or resolve_process_family(p.description)
        if family is None:
            unresolved.append(f"Process '{p.name}' (id={p.id}) — no keyword match in name/description")
            continue
        await db.process.update(where={"id": p.id}, data={"family": family})
        resolved += 1
        print(f"process '{p.name}' -> family={family}")

    printers = await db.printer.find_many()
    for pr in printers:
        # Every existing printer today is real FDM equipment (see module
        # docstring) — explicit for auditability, not relying on the DB default.
        await db.printer.update(where={"id": pr.id}, data={"family": ProcessFamily.fdm})
        print(f"printer '{pr.name}' -> family=fdm")

    materials = await db.material.find_many()
    for m in materials:
        await db.material.update(where={"id": m.id}, data={"family": ProcessFamily.fdm})
        print(f"material '{m.name}' -> family=fdm")

    await db.disconnect()

    print(f"\n{resolved}/{len(processes)} Process rows resolved automatically, "
          f"{len(printers)} printers and {len(materials)} materials set to fdm.")
    if unresolved:
        print(f"\n{len(unresolved)} Process row(s) need MANUAL family assignment before "
              f"the family column can be made NOT NULL:")
        for line in unresolved:
            print(f"  - {line}")


if __name__ == "__main__":
    asyncio.run(main())
