import asyncio
import os
import sys
import bcrypt
from prisma import Prisma

async def main():
    email = os.environ.get("INTERNAL_USER_EMAIL")
    password = os.environ.get("INTERNAL_USER_PASSWORD")
    name = os.environ.get("INTERNAL_USER_NAME", "Internal Test Staff")

    if not email or not password:
        print("Set INTERNAL_USER_EMAIL and INTERNAL_USER_PASSWORD environment variables before running.")
        print('Example: INTERNAL_USER_EMAIL=internal-test@fracktal.in INTERNAL_USER_PASSWORD="a-real-password" uv run python seed_internal_user.py')
        sys.exit(1)

    if len(password) < 8:
        print("INTERNAL_USER_PASSWORD must be at least 8 characters.")
        sys.exit(1)

    db = Prisma()
    await db.connect()
    
    user = await db.user.find_unique(where={"email": email})
    if user:
        if user.role != "internal":
            await db.user.update(
                where={"email": email},
                data={"role": "internal", "name": name}
            )
            print(f"Updated existing user '{email}' to have role 'internal'. Password was NOT reset.")
        else:
            print(f"User '{email}' already exists and is an internal user. Password was NOT reset.")
    else:
        password_hash = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
        user = await db.user.create(
            data={
                "name": name,
                "email": email,
                "passwordHash": password_hash,
                "role": "internal",
            }
        )
        print(f"Created new staff user '{email}' with role 'internal'.")
        
    await db.disconnect()

if __name__ == "__main__":
    asyncio.run(main())
