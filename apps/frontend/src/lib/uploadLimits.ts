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
export const MAX_UPLOAD_BYTES = 30_000_000;
export const MAX_UPLOAD_MB = MAX_UPLOAD_BYTES / 1_000_000;

// Files in one PUT /api/files/upload: the backend refuses more (400).
export const MAX_FILES_PER_UPLOAD = 50;

// Where the message sends people. One line here and one in upload_limits.py.
export const SUPPORT_EMAIL = 'quotes@fracktal.in';

export const FILE_TOO_LARGE_MESSAGE =
  `This file is larger than ${MAX_UPLOAD_MB} MB, the current limit. Larger uploads are coming soon. For now, reduce the file size or email us at ${SUPPORT_EMAIL}.`;

/** The same, for more than one file at once (frontend only). */
export const FILES_TOO_LARGE_MESSAGE =
  `These files are larger than ${MAX_UPLOAD_MB} MB, the current limit. Larger uploads are coming soon. For now, reduce the file sizes or email us at ${SUPPORT_EMAIL}.`;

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
