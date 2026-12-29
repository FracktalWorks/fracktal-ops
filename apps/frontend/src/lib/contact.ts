// The address customers are told to write to, on every screen and in every
// message that names one. Decided by the owner 2026-12-29: 3dprint@fracktal.in
// everywhere. The backend's copy is CONTACT_EMAIL in
// apps/backend/app/api/core/upload_limits.py (test_upload_limits.py fails if
// the two differ).
//
// Not the sender of system emails: that is configured in Admin → Settings →
// Email identities (email_support_address).
export const CONTACT_EMAIL = '3dprint@fracktal.in';
