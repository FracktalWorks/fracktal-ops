-- Add columns to projects table
ALTER TABLE "projects" ADD COLUMN IF NOT EXISTS "internalNotes" TEXT;
ALTER TABLE "projects" ADD COLUMN IF NOT EXISTS "assignedToId" UUID;

-- Create activity_logs table
CREATE TABLE IF NOT EXISTS "activity_logs" (
    "id" UUID NOT NULL DEFAULT gen_random_uuid(),
    "projectId" UUID,
    "quoteLineId" UUID,
    "orderId" UUID,
    "userId" UUID,
    "action" TEXT NOT NULL,
    "details" JSONB,
    "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT "activity_logs_pkey" PRIMARY KEY ("id")
);

-- Foreign keys and indexes
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'projects_assignedToId_fkey') THEN
        ALTER TABLE "projects" ADD CONSTRAINT "projects_assignedToId_fkey" FOREIGN KEY ("assignedToId") REFERENCES "users"("id") ON DELETE SET NULL ON UPDATE CASCADE;
    END IF;

    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'activity_logs_projectId_fkey') THEN
        ALTER TABLE "activity_logs" ADD CONSTRAINT "activity_logs_projectId_fkey" FOREIGN KEY ("projectId") REFERENCES "projects"("id") ON DELETE SET NULL ON UPDATE CASCADE;
    END IF;

    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'activity_logs_userId_fkey') THEN
        ALTER TABLE "activity_logs" ADD CONSTRAINT "activity_logs_userId_fkey" FOREIGN KEY ("userId") REFERENCES "users"("id") ON DELETE SET NULL ON UPDATE CASCADE;
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS "projects_assignedToId_idx" ON "projects"("assignedToId");
CREATE INDEX IF NOT EXISTS "activity_logs_projectId_idx" ON "activity_logs"("projectId");
CREATE INDEX IF NOT EXISTS "activity_logs_quoteLineId_idx" ON "activity_logs"("quoteLineId");
CREATE INDEX IF NOT EXISTS "activity_logs_orderId_idx" ON "activity_logs"("orderId");
