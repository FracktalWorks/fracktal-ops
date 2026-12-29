// Upload size limits, in decimal bytes like the backend's.
//
// SMALL_UPLOAD_MAX_BYTES is today's single-request upload cap (PUT
// /files/upload). The fix/honest-upload-limit branch is changing it to
// 30 MB with its own shared constant; when the two meet, keep one constant
// and point this name at it.
export const SMALL_UPLOAD_MAX_BYTES = 50 * 1000 * 1000;

// Direct-to-bucket uploads (backend DIRECT_UPLOAD_ENABLED): the most the
// backend accepts (apps/backend/app/api/core/upload_limits.py).
export const DIRECT_UPLOAD_MAX_BYTES = 300 * 1000 * 1000;

// With direct uploads on, a file over this goes straight to the bucket;
// anything smaller keeps the single-request upload. The same number the
// backend uses as the most it sends to the slicer and DFM as bytes
// (FORWARD_MAX_BYTES), and under Cloud Run's 32 MiB request cap.
export const DIRECT_UPLOAD_THRESHOLD_BYTES = 30 * 1000 * 1000;

// Over this, the 3D viewer and thumbnail don't load the file in the browser.
export const LARGE_FILE_PREVIEW_BYTES = 50 * 1000 * 1000;

// The backend's own words for a part routed to manual review for its size.
export const LARGE_FILE_MESSAGE = 'Large file: priced by our team';

export interface UploadConfig {
  directUploadEnabled: boolean;
  maxDirectUploadBytes: number;
  forwardMaxBytes: number;
  chunkSizeBytes: number;
}

export const DIRECT_UPLOAD_DISABLED: UploadConfig = {
  directUploadEnabled: false,
  maxDirectUploadBytes: DIRECT_UPLOAD_MAX_BYTES,
  forwardMaxBytes: DIRECT_UPLOAD_THRESHOLD_BYTES,
  chunkSizeBytes: 8 * 1024 * 1024,
};

/** The largest file a customer or staff member may add. */
export function maxUploadBytes(config: UploadConfig): number {
  return config.directUploadEnabled ? config.maxDirectUploadBytes : SMALL_UPLOAD_MAX_BYTES;
}

/** True when the part is too big for the automatic slice and DFM check. */
export function isTooLargeForEngines(sizeBytes: number | undefined, config: UploadConfig): boolean {
  return Boolean(config.directUploadEnabled && sizeBytes && sizeBytes > config.forwardMaxBytes);
}

/** "50 MB", "31.3 MB", "312 MB" -- decimal, like every limit shown in the app. */
export function formatMegabytes(bytes: number): string {
  const mb = bytes / 1000 / 1000;
  return `${mb >= 100 ? Math.round(mb) : Math.round(mb * 10) / 10} MB`;
}
