-- #321: split the overloaded OrderStatus 'confirmed'. Additive only;
-- 'confirmed' stays (it now means staff confirmed a placed order).
ALTER TYPE "OrderStatus" ADD VALUE IF NOT EXISTS 'model_confirmed';
ALTER TYPE "OrderStatus" ADD VALUE IF NOT EXISTS 'quote_approved';
