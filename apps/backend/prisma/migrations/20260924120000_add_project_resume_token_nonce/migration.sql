-- Guest session resume-by-email (#209): one-time nonce for the emailed
-- resume link. Nullable, additive: existing rows and code are unaffected.
ALTER TABLE "projects" ADD COLUMN "resumeTokenNonce" TEXT;
