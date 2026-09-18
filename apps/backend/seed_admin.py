"""
Bootstrap the first admin account.

/api/auth/staff/register (formerly two separate endpoints,
/api/auth/admin/register and /api/auth/internal/register, consolidated
2026-09-12) correctly requires an EXISTING admin's JWT (CRIT-7, fixed
2026-08-06) — but that leaves no way to create the very first admin
account through the API on a database that has none. Found live
2026-08-08: the shared dev DB (reset 2026-08-07) has zero admin users, so
nobody could log into the admin or internal console at all.

Refuses to run if any admin already exists — this is a one-time bootstrap
for an empty table, not a general-purpose "add another admin" tool (use
the authenticated /auth/staff/register endpoint for that, once one admin
exists).

Usage:
  ADMIN_EMAIL=you@company.com ADMIN_PASSWORD=... ADMIN_NAME="Your Name" \
    uv run python seed_admin.py
"""

import asyncio
import os
import sys

import bcrypt
from prisma import Prisma


async def main():
    email = os.environ.get("ADMIN_EMAIL")
    password = os.environ.get("ADMIN_PASSWORD")
    name = os.environ.get("ADMIN_NAME", "Admin")

    if not email or not password:
        print("Set ADMIN_EMAIL and ADMIN_PASSWORD environment variables before running.")
        print('Example: ADMIN_EMAIL=you@company.com ADMIN_PASSWORD="a-real-password" uv run python seed_admin.py')
        sys.exit(1)

    if len(password) < 8:
        print("ADMIN_PASSWORD must be at least 8 characters.")
        sys.exit(1)

    db = Prisma()
    await db.connect()

    existing_admin_count = await db.user.count(where={"role": "admin"})
    if existing_admin_count > 0:
        print(f"Refusing to run: {existing_admin_count} admin account(s) already exist.")
        print("Use the authenticated POST /api/auth/staff/register endpoint to add more.")
        await db.disconnect()
        sys.exit(1)

    existing_email = await db.user.find_unique(where={"email": email})
    if existing_email:
        print(f"Refusing to run: a user with email '{email}' already exists (role={existing_email.role}).")
        print("Promote that account directly in the DB, or pick a different ADMIN_EMAIL.")
        await db.disconnect()
        sys.exit(1)

    password_hash = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
    user = await db.user.create(
        data={
            "name": name,
            "email": email,
            "passwordHash": password_hash,
            "role": "admin",
        }
    )
    print(f"Created admin account: {user.email} (id={user.id})")
    print("Log in at /admin/login with this email and the password you set.")
    await db.disconnect()


asyncio.run(main())
