-- Additive enum values for Support Request and Quotation workflow (#307, #315, #343)
-- Postgres requires enum ADD VALUE to run outside transactions or in its own migration step.

-- ProjectStatus additions
ALTER TYPE "ProjectStatus" ADD VALUE IF NOT EXISTS 'waiting_for_customer';
ALTER TYPE "ProjectStatus" ADD VALUE IF NOT EXISTS 'quote_accepted';
ALTER TYPE "ProjectStatus" ADD VALUE IF NOT EXISTS 'quote_rejected';
ALTER TYPE "ProjectStatus" ADD VALUE IF NOT EXISTS 'closed';
ALTER TYPE "ProjectStatus" ADD VALUE IF NOT EXISTS 'cancelled';

-- QuoteStatus additions
ALTER TYPE "QuoteStatus" ADD VALUE IF NOT EXISTS 'viewed';
ALTER TYPE "QuoteStatus" ADD VALUE IF NOT EXISTS 'expired';
ALTER TYPE "QuoteStatus" ADD VALUE IF NOT EXISTS 'cancelled';
