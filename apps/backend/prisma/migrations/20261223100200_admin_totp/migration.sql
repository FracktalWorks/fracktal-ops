-- #657: two-factor login columns on users (#527 step 4).
-- Generated offline with prisma migrate diff (schema on main -> schema on the PR branch),
-- 2026-12-23. Only adds; touches no existing row. Not run against any database.

-- AlterTable
ALTER TABLE "users" ADD COLUMN     "totpEnabledAt" TIMESTAMP(3),
ADD COLUMN     "totpFailedCount" INTEGER NOT NULL DEFAULT 0,
ADD COLUMN     "totpLastStep" INTEGER,
ADD COLUMN     "totpLockedUntil" TIMESTAMP(3),
ADD COLUMN     "totpSecret" TEXT;

