// The one upload limit for every screen that takes a file. 30 MB, decimal.
//
// The backend runs on Cloud Run over HTTP/1, which refuses a request body over
// 32 MiB before the app sees it (checked on staging 2026-12-29). The old 50 MB
// limit was never reachable: a 40 MB file got Google's own 413, with no JSON
// body and, cross-origin, no CORS headers, so the browser often reports it as
// a network error rather than a 413. That is why files are checked here,
// before they are sent, and why uploadFiles() never puts more than this many
// bytes in one request. Larger files (up to 300 MB, direct upload to storage):
// Metorite 1569.
//
// Must match apps/backend/app/api/core/upload_limits.py: the backend test
// test_upload_limits.py reads this file and fails if the number or the
// message differ.
import { CONTACT_EMAIL } from '@/lib/contact';

export const MAX_UPLOAD_BYTES = 30_000_000;
export const MAX_UPLOAD_MB = MAX_UPLOAD_BYTES / 1_000_000;

// Files in one PUT /api/files/upload: the backend refuses more (400).
export const MAX_FILES_PER_UPLOAD = 50;

export const FILE_TOO_LARGE_MESSAGE =
  `This file is larger than ${MAX_UPLOAD_MB} MB, the current limit. Larger uploads are coming soon. For now, reduce the file size or email us at ${CONTACT_EMAIL}.`;

/** The same, for more than one file at once (frontend only). */
export const FILES_TOO_LARGE_MESSAGE =
  `These files are larger than ${MAX_UPLOAD_MB} MB, the current limit. Larger uploads are coming soon. For now, reduce the file sizes or email us at ${CONTACT_EMAIL}.`;

/** Thrown before a request is sent, so callers' extractErrorMessage() shows the message. */
export class FileTooLargeError extends Error {
  readonly fileName?: string;

  constructor(fileName?: string) {
    super(FILE_TOO_LARGE_MESSAGE);
    this.name = 'FileTooLargeError';
    this.fileName = fileName;
  }
}

export function isTooLarge(file: { size: number }): boolean {
  return file.size > MAX_UPLOAD_BYTES;
}

/** Throws FileTooLargeError if the file is over the limit. */
export function assertUploadable(file: { size: number; name?: string }): void {
  if (isTooLarge(file)) throw new FileTooLargeError(file.name);
}

/**
 * Splits files into groups, one per request, keeping their order: each group
 * stays within the byte limit (it applies to the whole request, so ten 5 MB
 * files can't go in one upload) and holds at most maxFiles files (the
 * backend's per-request cap). A group holds at least one file.
 */
export function batchBySize<T extends { size: number }>(
  files: T[],
  maxBytes = MAX_UPLOAD_BYTES,
  maxFiles = MAX_FILES_PER_UPLOAD,
): T[][] {
  const batches: T[][] = [];
  let current: T[] = [];
  let currentBytes = 0;
  for (const file of files) {
    if (current.length > 0 && (currentBytes + file.size > maxBytes || current.length >= maxFiles)) {
      batches.push(current);
      current = [];
      currentBytes = 0;
    }
    current.push(file);
    currentBytes += file.size;
  }
  if (current.length > 0) batches.push(current);
  return batches;
}

// ── Direct-to-bucket uploads (backend DIRECT_UPLOAD_ENABLED, Metorite 1569) ─
// With the flag on, a file over MAX_UPLOAD_BYTES goes straight to the bucket
// in resumable chunks (lib/directUpload.ts), up to DIRECT_UPLOAD_MAX_BYTES.
// With it off, everything above applies unchanged.

/** The single-request upload cap (PUT /files/upload): the one limit above. */
export const SMALL_UPLOAD_MAX_BYTES = MAX_UPLOAD_BYTES;

// The most the backend accepts as a direct upload
// (apps/backend/app/api/core/upload_limits.py MAX_DIRECT_UPLOAD_BYTES).
export const DIRECT_UPLOAD_MAX_BYTES = 300 * 1000 * 1000;

// With direct uploads on, a file over this goes straight to the bucket;
// anything smaller keeps the single request.
export const DIRECT_UPLOAD_THRESHOLD_BYTES = MAX_UPLOAD_BYTES;

// The most the backend sends to the slicer and DFM as bytes (backend
// FORWARD_MAX_BYTES: 31 MiB, Cloud Run's 32 MiB request cap less 1 MiB of
// multipart framing). Above it a part is priced by our team. The backend's
// GET /upload/config says the real number; this is the default until then.
export const FORWARD_MAX_BYTES = 31 * 1024 * 1024;

// A browser-rendering limit, unrelated to any upload limit: over this the 3D
// viewer and thumbnail don't load the file (a few hundred MB of STL stalls or
// crashes the tab). Applies whatever the flag says, to the file's own size or
// the server's stored fileSizeBytes for a reloaded part.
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
  forwardMaxBytes: FORWARD_MAX_BYTES,
  chunkSizeBytes: 8 * 1024 * 1024,
};

/** The largest file a customer or staff member may add: 300 MB with direct
 *  uploads on, MAX_UPLOAD_BYTES otherwise. */
export function maxUploadBytes(config: UploadConfig): number {
  return config.directUploadEnabled ? config.maxDirectUploadBytes : MAX_UPLOAD_BYTES;
}

/** What to say about one file over maxUploadBytes(config): #696's message
 *  with direct uploads off. */
export function fileTooLargeMessage(config: UploadConfig): string {
  return config.directUploadEnabled
    ? `This file is larger than ${config.maxDirectUploadBytes / 1_000_000} MB, the largest we take. Reduce the file size or email us at ${CONTACT_EMAIL}.`
    : FILE_TOO_LARGE_MESSAGE;
}

/** The same for several files at once. */
export function filesTooLargeMessage(config: UploadConfig): string {
  return config.directUploadEnabled
    ? `These files are larger than ${config.maxDirectUploadBytes / 1_000_000} MB, the largest we take. Reduce the file sizes or email us at ${CONTACT_EMAIL}.`
    : FILES_TOO_LARGE_MESSAGE;
}

/** True when the part is too big for the automatic slice and DFM check. */
export function isTooLargeForEngines(sizeBytes: number | undefined, config: UploadConfig): boolean {
  return Boolean(config.directUploadEnabled && sizeBytes && sizeBytes > config.forwardMaxBytes);
}

/** "30 MB", "31.3 MB", "312 MB" -- decimal, like every limit shown in the app. */
export function formatMegabytes(bytes: number): string {
  const mb = bytes / 1000 / 1000;
  return `${mb >= 100 ? Math.round(mb) : Math.round(mb * 10) / 10} MB`;
}
