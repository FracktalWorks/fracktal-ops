import asyncio
import bcrypt
from prisma import Prisma

async def main():
    db = Prisma()
    await db.connect()
    
    email = "internal-test@fracktal.in"
    password = "Fracktal@Internal2026"
    password_hash = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
    
    user = await db.user.find_unique(where={"email": email})
    if user:
        await db.user.update(
            where={"email": email},
            data={"passwordHash": password_hash, "role": "internal", "name": "Internal Test Staff"}
        )
        print(f"Updated existing user '{email}' with role 'internal' and password.")
    else:
        user = await db.user.create(
            data={
                "name": "Internal Test Staff",
                "email": email,
                "passwordHash": password_hash,
                "role": "internal",
            }
        )
        print(f"Created new staff user '{email}' with role 'internal'.")
        
    await db.disconnect()

if __name__ == "__main__":
    asyncio.run(main())
