-- CreateEnum
CREATE TYPE "QuoteStatus" AS ENUM ('draft', 'sent', 'accepted', 'rejected');

-- AlterTable
ALTER TABLE "quote_line_items" ADD COLUMN "statusUpdatedAt" TIMESTAMP(3);
ALTER TABLE "quote_line_items" ADD COLUMN "statusActorId" UUID;

-- Update existing status values to conform if they don't already (safety)
UPDATE "quote_line_items" SET "status" = 'draft' WHERE "status" IS NULL OR "status" NOT IN ('draft', 'sent', 'accepted', 'rejected');

-- AlterTable column type change
ALTER TABLE "quote_line_items" ALTER COLUMN "status" DROP DEFAULT;
ALTER TABLE "quote_line_items" ALTER COLUMN "status" TYPE "QuoteStatus" USING "status"::"QuoteStatus";
ALTER TABLE "quote_line_items" ALTER COLUMN "status" SET DEFAULT 'draft';
