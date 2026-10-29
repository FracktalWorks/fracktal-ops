-- ==============================================================================
-- 07_l4_timestamptz.sql — Convert Naive Timestamps to TIMESTAMPTZ (Issue #449 L4)
-- ==============================================================================
-- Interprets existing UTC naive timestamps as UTC and converts to TIMESTAMPTZ(3).

BEGIN;

-- orders
ALTER TABLE orders
  ALTER COLUMN "createdAt" TYPE TIMESTAMPTZ(3) USING "createdAt" AT TIME ZONE 'UTC',
  ALTER COLUMN "updatedAt" TYPE TIMESTAMPTZ(3) USING "updatedAt" AT TIME ZONE 'UTC',
  ALTER COLUMN "estimatedDelivery" TYPE TIMESTAMPTZ(3) USING "estimatedDelivery" AT TIME ZONE 'UTC',
  ALTER COLUMN "sentToProductionAt" TYPE TIMESTAMPTZ(3) USING "sentToProductionAt" AT TIME ZONE 'UTC',
  ALTER COLUMN "deliveredAt" TYPE TIMESTAMPTZ(3) USING "deliveredAt" AT TIME ZONE 'UTC',
  ALTER COLUMN "paidAt" TYPE TIMESTAMPTZ(3) USING "paidAt" AT TIME ZONE 'UTC';

-- payments
ALTER TABLE payments
  ALTER COLUMN "createdAt" TYPE TIMESTAMPTZ(3) USING "createdAt" AT TIME ZONE 'UTC',
  ALTER COLUMN "updatedAt" TYPE TIMESTAMPTZ(3) USING "updatedAt" AT TIME ZONE 'UTC';

-- quote_line_items
ALTER TABLE quote_line_items
  ALTER COLUMN "createdAt" TYPE TIMESTAMPTZ(3) USING "createdAt" AT TIME ZONE 'UTC',
  ALTER COLUMN "statusUpdatedAt" TYPE TIMESTAMPTZ(3) USING "statusUpdatedAt" AT TIME ZONE 'UTC',
  ALTER COLUMN "sentAt" TYPE TIMESTAMPTZ(3) USING "sentAt" AT TIME ZONE 'UTC',
  ALTER COLUMN "expiresAt" TYPE TIMESTAMPTZ(3) USING "expiresAt" AT TIME ZONE 'UTC';

-- projects
ALTER TABLE projects
  ALTER COLUMN "createdAt" TYPE TIMESTAMPTZ(3) USING "createdAt" AT TIME ZONE 'UTC',
  ALTER COLUMN "updatedAt" TYPE TIMESTAMPTZ(3) USING "updatedAt" AT TIME ZONE 'UTC';

-- project_items
ALTER TABLE project_items
  ALTER COLUMN "dfmCheckedAt" TYPE TIMESTAMPTZ(3) USING "dfmCheckedAt" AT TIME ZONE 'UTC',
  ALTER COLUMN "helpRequestedAt" TYPE TIMESTAMPTZ(3) USING "helpRequestedAt" AT TIME ZONE 'UTC';

-- uploaded_files
ALTER TABLE uploaded_files
  ALTER COLUMN "uploadedAt" TYPE TIMESTAMPTZ(3) USING "uploadedAt" AT TIME ZONE 'UTC',
  ALTER COLUMN "retentionCheckedAt" TYPE TIMESTAMPTZ(3) USING "retentionCheckedAt" AT TIME ZONE 'UTC';

-- activity_logs
ALTER TABLE activity_logs
  ALTER COLUMN "createdAt" TYPE TIMESTAMPTZ(3) USING "createdAt" AT TIME ZONE 'UTC';

-- users & customers
ALTER TABLE users
  ALTER COLUMN "createdAt" TYPE TIMESTAMPTZ(3) USING "createdAt" AT TIME ZONE 'UTC',
  ALTER COLUMN "updatedAt" TYPE TIMESTAMPTZ(3) USING "updatedAt" AT TIME ZONE 'UTC';

ALTER TABLE customers
  ALTER COLUMN "createdAt" TYPE TIMESTAMPTZ(3) USING "createdAt" AT TIME ZONE 'UTC',
  ALTER COLUMN "updatedAt" TYPE TIMESTAMPTZ(3) USING "updatedAt" AT TIME ZONE 'UTC';

COMMIT;

