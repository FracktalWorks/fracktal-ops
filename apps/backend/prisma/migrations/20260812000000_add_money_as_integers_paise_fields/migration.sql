-- Retroactive migration for the *Paise integer-minor-unit columns
-- (P0-3, "money as integers") that b6bda1e8 (2026-08-11, direct push to
-- main, not through a reviewed PR -- see git log) added to schema.prisma
-- and applied to the shared dev DB directly, without ever generating a
-- migration file for it -- a real violation of this repo's own P0-1 rule
-- ("use prisma migrate, never bare db push"). Confirmed live 2026-08-12:
-- every column below already exists on the shared DB (`grep -rl "Paise"
-- prisma/migrations/*/migration.sql` returns nothing, yet
-- information_schema.columns shows all of them present), so this file is
-- purely a catch-up of migration HISTORY to match reality -- it does not
-- change the live schema. Apply via `prisma migrate resolve --applied`,
-- never `migrate dev` (which would try to re-run this DDL against
-- already-existing columns and fail).

-- AlterTable
ALTER TABLE "orders" ADD COLUMN     "deliveryCostPaise" INTEGER,
ADD COLUMN     "subtotalPaise" INTEGER,
ADD COLUMN     "taxAmountPaise" INTEGER,
ADD COLUMN     "totalAmountPaise" INTEGER;

-- AlterTable
ALTER TABLE "order_items" ADD COLUMN     "unitPricePaise" INTEGER,
ADD COLUMN     "totalPricePaise" INTEGER;

-- AlterTable
ALTER TABLE "quote_line_items" ADD COLUMN     "materialCostPaise" INTEGER,
ADD COLUMN     "machineTimeCostPaise" INTEGER,
ADD COLUMN     "supportCostPaise" INTEGER,
ADD COLUMN     "laborCostPaise" INTEGER,
ADD COLUMN     "calculatedPricePaise" INTEGER,
ADD COLUMN     "taxAmountPaise" INTEGER,
ADD COLUMN     "shippingPricePaise" INTEGER;

-- AlterTable
ALTER TABLE "projects" ADD COLUMN     "totalPricePaise" INTEGER;

-- AlterTable
ALTER TABLE "project_items" ADD COLUMN     "unitPricePaise" INTEGER,
ADD COLUMN     "totalPricePaise" INTEGER;
