#!/usr/bin/env python
"""
safe_prisma_migrate.py — pre-flight guard in front of `prisma migrate dev`.

Why this exists: on 2026-08-07, a `prisma migrate dev` run landed directly
against this team's shared dev DB host and caused a full reset (see
CLAUDE.md's migration-workflow section, and docs/PROGRESS.md's references
to "the 2026-08-07 full reset"). `migrate dev` is designed to freely
drop/recreate objects to keep a dev database in sync with the schema —
exactly the behavior you want against a throwaway local database, and
exactly the behavior that destroys everyone else's data when it's
accidentally pointed at the one shared Postgres instance the whole team
uses for staging/dev.

This backend's real DATABASE_URL/DIRECT_URL are always Supabase pooler/
direct connection strings (see .env.example, docs/RENDER-DEPLOY.md) —
there is no per-engineer local Postgres in this project's normal workflow.
That means, unlike a typical setup where "localhost" is safe and any
remote host is suspect, here EVERY configured DATABASE_URL is inherently
"the shared instance" unless it explicitly points at localhost/127.0.0.1
(a deliberately-provisioned personal/ephemeral Postgres, e.g. a local
`docker run postgres` for a solo experiment). So the rule is simple and
conservative: any non-localhost host requires an explicit, typed
confirmation before `migrate dev` is allowed to run at all.

Usage (from apps/backend, same as the real command):
    uv run python scripts/safe_prisma_migrate.py --name <description>
    uv run python scripts/safe_prisma_migrate.py --create-only --name <description>

Anything after the script name is forwarded verbatim to
`prisma migrate dev` — this is a thin guard in front of the real command,
not a reimplementation of it.

Non-interactive environments (no TTY — CI, a piped/backgrounded shell):
fails closed. Set SAFE_MIGRATE_CONFIRM=<the exact host printed in the
warning> to pass the check non-interactively (e.g. a deliberate, reviewed
CI migration job) — the same value a human would otherwise be prompted to
type.
"""

import os
import sys
from urllib.parse import urlparse

from dotenv import load_dotenv

_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "0.0.0.0"}


def _extract_host(database_url: str) -> str:
    """Prisma connection strings use postgres(ql)://user:pass@host:port/db
    — urlparse handles this scheme fine despite the ambiguous postgres://
    prefix (it's treated as a generic netloc-bearing scheme)."""
    parsed = urlparse(database_url)
    return parsed.hostname or ""


def _is_shared_host(host: str) -> bool:
    if not host:
        # No host at all (malformed/empty DATABASE_URL) — treat as unsafe
        # rather than silently letting an unparseable URL through.
        return True
    return host.lower() not in _LOCAL_HOSTS


def main() -> int:
    load_dotenv(override=True)  # same convention main.py uses

    database_url = os.environ.get("DATABASE_URL", "")
    host = _extract_host(database_url)

    if not database_url:
        print(
            "safe_prisma_migrate: DATABASE_URL is not set — nothing to guard "
            "against, but `prisma migrate dev` will fail on its own without it. "
            "Set DATABASE_URL first (see .env.example).",
            file=sys.stderr,
        )
        return 1

    if _is_shared_host(host):
        banner = "!" * 78
        print(banner)
        print("!! WARNING: DATABASE_URL points at a NON-LOCAL host:")
        print(f"!!     {host}")
        print("!!")
        print("!! `prisma migrate dev` can DROP AND RECREATE objects to keep the")
        print("!! database in sync with schema.prisma. This backend's real")
        print("!! DATABASE_URL is always the team's shared Supabase dev/staging")
        print("!! instance — there is no per-engineer local Postgres here. Running")
        print("!! this against that host risks a repeat of the 2026-08-07 full")
        print("!! reset incident (see CLAUDE.md).")
        print("!!")
        print("!! If you actually intend a LOCAL/personal Postgres, its host must")
        print("!! be localhost/127.0.0.1, not a remote hostname.")
        print(banner)

        expected = host
        confirm_env = os.environ.get("SAFE_MIGRATE_CONFIRM", "")
        if confirm_env:
            typed = confirm_env
            source = "SAFE_MIGRATE_CONFIRM env var"
        elif sys.stdin.isatty():
            print(f"\nType the host above ({expected}) exactly to proceed, anything else aborts:")
            try:
                typed = input("> ").strip()
            except (EOFError, KeyboardInterrupt):
                typed = ""
            source = "interactive prompt"
        else:
            print(
                "\nNo TTY available and SAFE_MIGRATE_CONFIRM is unset — failing "
                "closed. Re-run interactively, or set SAFE_MIGRATE_CONFIRM="
                f"{expected!r} if this is a deliberate, reviewed non-interactive run.",
                file=sys.stderr,
            )
            return 1

        if typed != expected:
            print(f"\nAborted — typed value did not match host ({source}). No migration was run.", file=sys.stderr)
            return 1

        print(f"\nConfirmed via {source}. Proceeding against {host}.\n")
    else:
        print(f"safe_prisma_migrate: DATABASE_URL host is local ({host!r}) — proceeding without confirmation.")

    forwarded_args = sys.argv[1:]
    cmd = [sys.executable, "-m", "prisma", "migrate", "dev", *forwarded_args]
    print(f"Running: {' '.join(cmd)}")

    import subprocess

    result = subprocess.run(cmd)
    return result.returncode


if __name__ == "__main__":
    sys.exit(main())
