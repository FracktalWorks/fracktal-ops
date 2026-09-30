-- 1. Rows currently "sent" with a staff statusActorId → set sentAt to statusUpdatedAt
UPDATE "quote_line_items" q
SET
    "sentAt"   = COALESCE(q."statusUpdatedAt", q."createdAt"),
    "sentById" = q."statusActorId"
WHERE
    q.status = 'sent'
    AND q."statusActorId" IS NOT NULL
    AND EXISTS (
        SELECT 1 FROM "users" u
        WHERE u.id = q."statusActorId"
          AND u.role IN ('internal', 'admin')
    )
    AND q."sentAt" IS NULL;

-- 2. Rows "accepted" or "rejected" whose statusActorId is a staff user
UPDATE "quote_line_items" q
SET
    "sentAt"   = COALESCE(q."statusUpdatedAt", q."createdAt"),
    "sentById" = q."statusActorId"
WHERE
    q.status IN ('accepted', 'rejected')
    AND q."statusActorId" IS NOT NULL
    AND EXISTS (
        SELECT 1 FROM "users" u
        WHERE u.id = q."statusActorId"
          AND u.role IN ('internal', 'admin')
    )
    AND q."sentAt" IS NULL;
